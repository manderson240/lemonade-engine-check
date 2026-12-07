"""Agent critical behaviour checks.

Each check sends one or two requests and judges the reply the way an agent
client would use it. A check never asks a model to grade another model: every
verdict comes from parsing, exact values or JSON validation, so a FAIL always
has a concrete reason you can reproduce with the saved request.
"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from .client import LemonadeClient, ServerError

PASS, FAIL, ERROR, UNSUPPORTED = "PASS", "FAIL", "ERROR", "UNSUPPORTED"

# Lemonade and FastFlowLM answer a feature a backend does not offer with a
# 4xx and a message like these. That is a documented limit, not a bug.
_UNSUPPORTED_HINTS = (
    "context_length_exceeded",
    "not support",
    "unsupported",
    "does not support",
    "not available",
    "not implemented",
)


@dataclass
class CheckResult:
    check: str
    status: str
    detail: str
    seconds: float = 0.0
    ttft_s: float | None = None
    completion_tokens: int | None = None
    request: dict = field(default_factory=dict)
    evidence: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


WEATHER_TOOL = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Get the current weather for a city.",
        "parameters": {
            "type": "object",
            "properties": {
                "city": {"type": "string", "description": "City name, for example Paris"},
                "unit": {"type": "string", "enum": ["celsius", "fahrenheit"]},
            },
            "required": ["city"],
        },
    },
}

BASE = {"temperature": 0, "max_tokens": 2048, "enable_thinking": False}


def _msgs(text: str, system: str | None = None) -> list[dict]:
    out = [{"role": "system", "content": system}] if system else []
    return out + [{"role": "user", "content": text}]


def _strip_think(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


def _first_choice(body: dict) -> dict:
    choices = body.get("choices") or []
    if not choices:
        raise ValueError("response has no choices")
    return choices[0]


def _tool_args_ok(name: str, arguments: str) -> tuple[bool, str]:
    if name != "get_weather":
        return False, f"tool name was {name!r}, expected 'get_weather'"
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else arguments
    except json.JSONDecodeError as e:
        return False, f"arguments are not valid JSON ({e.msg}): {arguments[:160]!r}"
    if not isinstance(args, dict):
        return False, f"arguments are not an object: {arguments[:160]!r}"
    city = str(args.get("city", ""))
    if "paris" not in city.lower():
        return False, f"city argument was {city!r}, expected Paris"
    return True, f"get_weather({json.dumps(args)})"


# --- the checks ---------------------------------------------------------


def chat_basic(c: LemonadeClient, model: str) -> CheckResult:
    req = {
        "model": model,
        "messages": _msgs("What is the capital of France? Reply with one word."),
        **BASE,
    }
    body, secs = c.chat(req)
    ch = _first_choice(body)
    content = ch["message"].get("content") or ""
    usage = body.get("usage") or {}
    r = CheckResult(
        "chat_basic", PASS, "", secs, completion_tokens=usage.get("completion_tokens"), request=req
    )
    if "paris" not in _strip_think(content).lower():
        if "paris" in (ch["message"].get("reasoning_content") or "").lower():
            r.status, r.detail = (
                FAIL,
                "answer appears only in reasoning_content, content is " + repr(content[:80]),
            )
        else:
            r.status, r.detail = FAIL, f"expected Paris, got {content[:120]!r}"
    elif "<think>" in content:
        r.status, r.detail = FAIL, "raw <think> block leaked into content"
    else:
        r.detail = "answered Paris in content"
    r.evidence = content[:300]
    return r


def stream_matches(c: LemonadeClient, model: str) -> CheckResult:
    """Streaming must carry the same answer and a well formed SSE stream."""
    req = {
        "model": model,
        "messages": _msgs("Count from 1 to 5, separated by commas. Nothing else."),
        **BASE,
        "stream_options": {"include_usage": True},
    }
    s = c.chat_stream(req)
    r = CheckResult("stream_matches", PASS, "", s.total_s, ttft_s=s.ttft_s, request=req)
    r.completion_tokens = (s.usage or {}).get("completion_tokens")
    problems = []
    nums = re.findall(r"\d+", _strip_think(s.content))
    if nums[:5] != ["1", "2", "3", "4", "5"]:
        problems.append(f"streamed answer {s.content[:100]!r}")
    if s.bad_lines:
        problems.append(f"{len(s.bad_lines)} unparseable SSE lines, first {s.bad_lines[0]!r}")
    if not s.saw_done:
        problems.append("stream ended without data: [DONE]")
    if not s.finish_reason:
        problems.append("no finish_reason in any chunk")
    if problems:
        r.status, r.detail = FAIL, "; ".join(problems)
    else:
        r.detail = f"{s.chunks} chunks, finish_reason={s.finish_reason}"
    r.evidence = s.content[:300]
    return r


def tool_call(c: LemonadeClient, model: str) -> CheckResult:
    req = {
        "model": model,
        "messages": _msgs("What's the weather in Paris right now?"),
        "tools": [WEATHER_TOOL],
        **BASE,
    }
    body, secs = c.chat(req)
    msg = _first_choice(body)["message"]
    r = CheckResult("tool_call", PASS, "", secs, request=req)
    calls = msg.get("tool_calls") or []
    if not calls:
        r.status = FAIL
        r.detail = "no tool_calls returned"
        content = msg.get("content") or ""
        if "get_weather" in content or "<tool_call>" in content or "<function" in content:
            r.detail += "; the call text leaked into content instead"
        r.evidence = content[:300]
        return r
    fn = calls[0].get("function") or {}
    ok, why = _tool_args_ok(fn.get("name", ""), fn.get("arguments", ""))
    r.status, r.detail = (PASS if ok else FAIL), why
    if ok and not calls[0].get("id"):
        r.status, r.detail = FAIL, "tool call has no id, so a client cannot answer it"
    r.evidence = json.dumps(calls)[:300]
    return r


def tool_call_stream(c: LemonadeClient, model: str) -> CheckResult:
    """The streamed tool call path that broke an agent on Loom (lemonade #4362)."""
    req = {
        "model": model,
        "messages": _msgs("What's the weather in Paris right now?"),
        "tools": [WEATHER_TOOL],
        **BASE,
    }
    s = c.chat_stream(req)
    r = CheckResult("tool_call_stream", PASS, "", s.total_s, ttft_s=s.ttft_s, request=req)
    if not s.tool_calls:
        r.status = FAIL
        r.detail = "no tool_calls deltas in the stream"
        if "get_weather" in s.content or "<tool_call>" in s.content or "<function" in s.content:
            r.detail += "; the call text leaked into content instead"
        r.evidence = s.content[:300]
        return r
    tc = s.tool_calls[0]
    ok, why = _tool_args_ok(tc["name"], tc["arguments"])
    r.status, r.detail = (PASS if ok else FAIL), why
    if ok and s.finish_reason != "tool_calls":
        r.status, r.detail = FAIL, f"finish_reason was {s.finish_reason!r}, expected 'tool_calls'"
    r.evidence = json.dumps(s.tool_calls)[:300]
    return r


def tool_roundtrip(c: LemonadeClient, model: str) -> CheckResult:
    """Send the tool result back and check the model uses it."""
    first = {
        "model": model,
        "messages": _msgs("What's the weather in Paris right now?"),
        "tools": [WEATHER_TOOL],
        **BASE,
    }
    body, s1 = c.chat(first)
    msg = _first_choice(body)["message"]
    calls = msg.get("tool_calls") or []
    if not calls:
        return CheckResult(
            "tool_roundtrip", FAIL, "first turn made no tool call", s1, request=first
        )
    call = calls[0]
    marker = "23.7"
    second = {
        **first,
        "messages": first["messages"]
        + [
            {"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls},
            {
                "role": "tool",
                "tool_call_id": call.get("id") or "call_0",
                "content": json.dumps(
                    {"city": "Paris", "temp_c": float(marker), "sky": "light rain"}
                ),
            },
        ],
    }
    body2, s2 = c.chat(second)
    content = _first_choice(body2)["message"].get("content") or ""
    r = CheckResult("tool_roundtrip", PASS, "", s1 + s2, request=second, evidence=content[:300])
    if marker not in content:
        r.status, r.detail = (
            FAIL,
            f"final answer does not use the tool result {marker}: {content[:120]!r}",
        )
    else:
        r.detail = "final answer quotes the tool result"
    return r


def json_object(c: LemonadeClient, model: str) -> CheckResult:
    req = {
        "model": model,
        "messages": _msgs(
            'Return a JSON object with keys "name" (string) and "year" (integer) '
            "describing the programming language Python."
        ),
        "response_format": {"type": "json_object"},
        **BASE,
    }
    body, secs = c.chat(req)
    content = _strip_think(_first_choice(body)["message"].get("content") or "")
    r = CheckResult("json_object", PASS, "", secs, request=req, evidence=content[:300])
    try:
        obj = json.loads(content)
    except json.JSONDecodeError as e:
        r.status, r.detail = FAIL, f"content is not JSON ({e.msg}): {content[:120]!r}"
        return r
    if not isinstance(obj, dict) or not isinstance(obj.get("year"), int) or "name" not in obj:
        r.status, r.detail = FAIL, f"JSON lacks name/integer year: {content[:120]!r}"
    else:
        r.detail = "valid JSON object"
    return r


def json_schema(c: LemonadeClient, model: str) -> CheckResult:
    schema = {
        "type": "object",
        "properties": {
            "city": {"type": "string"},
            "population_millions": {"type": "number"},
            "landmarks": {"type": "array", "items": {"type": "string"}, "minItems": 2},
        },
        "required": ["city", "population_millions", "landmarks"],
        "additionalProperties": False,
    }
    req = {
        "model": model,
        "messages": _msgs("Describe Paris."),
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "city", "schema": schema, "strict": True},
        },
        **BASE,
    }
    body, secs = c.chat(req)
    content = _strip_think(_first_choice(body)["message"].get("content") or "")
    r = CheckResult("json_schema", PASS, "", secs, request=req, evidence=content[:300])
    try:
        obj = json.loads(content)
    except json.JSONDecodeError as e:
        r.status, r.detail = FAIL, f"content is not JSON ({e.msg}): {content[:120]!r}"
        return r
    errs = []
    if not isinstance(obj, dict):
        errs.append("not an object")
    else:
        extra = set(obj) - set(schema["properties"])
        missing = set(schema["required"]) - set(obj)
        if missing:
            errs.append(f"missing {sorted(missing)}")
        if extra:
            errs.append(f"extra keys {sorted(extra)}")
        if "population_millions" in obj and not isinstance(
            obj["population_millions"], (int, float)
        ):
            errs.append("population_millions not a number")
        lm = obj.get("landmarks")
        if "landmarks" in obj and (
            not isinstance(lm, list) or len(lm) < 2 or not all(isinstance(x, str) for x in lm)
        ):
            errs.append("landmarks not a list of 2+ strings")
    r.status, r.detail = (FAIL, "; ".join(errs)) if errs else (PASS, "matches the schema")
    return r


def stop_sequence(c: LemonadeClient, model: str) -> CheckResult:
    req = {
        "model": model,
        "messages": _msgs("Count from 1 to 10, one number per line, then write the word DONE."),
        "stop": ["6"],
        **BASE,
    }
    body, secs = c.chat(req)
    ch = _first_choice(body)
    content = _strip_think(ch["message"].get("content") or "")
    r = CheckResult("stop_sequence", PASS, "", secs, request=req, evidence=content[:300])
    nums = re.findall(r"\d+", content)
    if "6" in nums or "7" in nums or "DONE" in content:
        r.status, r.detail = FAIL, f"generation ran past the stop string: {content[:120]!r}"
    elif nums[:5] != ["1", "2", "3", "4", "5"]:
        r.status, r.detail = FAIL, f"unexpected text before stop: {content[:120]!r}"
    elif ch.get("finish_reason") != "stop":
        r.status, r.detail = FAIL, f"finish_reason was {ch.get('finish_reason')!r}, expected 'stop'"
    else:
        r.detail = "stopped before 6"
    return r


def max_tokens_and_usage(c: LemonadeClient, model: str) -> CheckResult:
    req = {
        **BASE,
        "model": model,
        "messages": _msgs("Write a long story about a lighthouse keeper."),
        "max_tokens": 32,
    }
    body, secs = c.chat(req)
    ch = _first_choice(body)
    usage = body.get("usage") or {}
    ct, pt = usage.get("completion_tokens"), usage.get("prompt_tokens")
    r = CheckResult("max_tokens_usage", PASS, "", secs, completion_tokens=ct, request=req)
    errs = []
    if not isinstance(ct, int) or not isinstance(pt, int) or pt <= 0:
        errs.append(f"usage missing or zero: {usage}")
    elif ct > 32:
        errs.append(f"completion_tokens {ct} exceeds max_tokens 32")
    if ch.get("finish_reason") != "length":
        errs.append(f"finish_reason was {ch.get('finish_reason')!r}, expected 'length'")
    r.status, r.detail = (
        (FAIL, "; ".join(errs)) if errs else (PASS, f"{ct} tokens, finish_reason=length")
    )
    return r


def _needle_prompt(approx_tokens: int, seed: int) -> tuple[str, str]:
    rng = random.Random(seed)
    code = f"{rng.randint(100000, 999999)}"
    words = [
        "the",
        "river",
        "bends",
        "past",
        "old",
        "mills",
        "where",
        "farmers",
        "trade",
        "grain",
        "and",
        "stories",
        "each",
        "autumn",
    ]
    filler_sentences = []
    # about 1.3 tokens per word for this filler on common tokenizers
    for _ in range(int(approx_tokens / 1.3 / 12)):
        filler_sentences.append(" ".join(rng.choice(words) for _ in range(12)).capitalize() + ".")
    pos = int(len(filler_sentences) * 0.35)
    filler_sentences.insert(pos, f"Remember this: the vault passcode is {code}.")
    text = " ".join(filler_sentences)
    return text + "\n\nWhat is the vault passcode? Reply with only the number.", code


def _long_context(c: LemonadeClient, model: str, tokens: int, name: str) -> CheckResult:
    # A fresh needle and filler each call, so repeats are not prompt cache hits.
    prompt, code = _needle_prompt(tokens, seed=random.randrange(1 << 30))
    req = {**BASE, "model": model, "messages": _msgs(prompt), "max_tokens": 256}
    body, secs = c.chat(req)
    content = _strip_think(_first_choice(body)["message"].get("content") or "")
    pt = (body.get("usage") or {}).get("prompt_tokens")
    short = {
        **req,
        "messages": [
            {"role": "user", "content": f"<{len(prompt)} chars of filler with passcode {code}>"}
        ],
    }
    r = CheckResult(name, PASS, "", secs, request=short, evidence=content[:200])
    if code not in content:
        r.status, r.detail = (
            FAIL,
            f"did not recall {code} at {pt} prompt tokens; said {content[:80]!r}",
        )
    else:
        r.detail = f"recalled the passcode at {pt} prompt tokens"
    return r


def long_context_8k(c: LemonadeClient, model: str) -> CheckResult:
    """Past the ~5K token point where lemonade #3610 reports wrong ROCm output."""
    return _long_context(c, model, 8000, "long_context_8k")


def long_context_24k(c: LemonadeClient, model: str) -> CheckResult:
    return _long_context(c, model, 24000, "long_context_24k")


CHECKS: dict[str, Callable[[LemonadeClient, str], CheckResult]] = {
    "chat_basic": chat_basic,
    "stream_matches": stream_matches,
    "tool_call": tool_call,
    "tool_call_stream": tool_call_stream,
    "tool_roundtrip": tool_roundtrip,
    "json_object": json_object,
    "json_schema": json_schema,
    "stop_sequence": stop_sequence,
    "max_tokens_usage": max_tokens_and_usage,
    "long_context_8k": long_context_8k,
    "long_context_24k": long_context_24k,
}

# The harness shape checks live in their own module and use the helpers above. That module adds
# them to CHECKS at its end, so the merge works whichever of the two modules is imported first.
from . import harness_checks, stream_checks  # noqa: E402, F401


def run_check(name: str, client: LemonadeClient, model: str) -> CheckResult:
    """Run one check and turn transport failures into ERROR or UNSUPPORTED."""
    try:
        return CHECKS[name](client, model)
    except ServerError as e:
        low = e.body.lower()
        if 400 <= e.status < 500 and any(h in low for h in _UNSUPPORTED_HINTS):
            return CheckResult(name, UNSUPPORTED, f"HTTP {e.status}: {e.body[:200]}")
        return CheckResult(name, ERROR, f"HTTP {e.status}: {e.body[:200]}")
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return CheckResult(name, ERROR, f"malformed response: {type(e).__name__}: {e}")
    except OSError as e:
        return CheckResult(name, ERROR, f"connection failed: {e}")
