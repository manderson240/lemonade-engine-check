"""Checks for the streamed Responses and Messages requests coding agents send.

Codex streams the Responses API and Claude Code streams the Messages API. A stream can break in
ways a single reply cannot: an error sent in a shape the client cannot read, a stream that ends
without its final event, two blocks with the same index, or tool arguments that do not join into
one JSON object. Ollama's issue 20180 (December 2026) lists these as the failures that kept
coming back one endpoint at a time.
"""

from __future__ import annotations

import json

from .checks import CHECKS, FAIL, PASS, UNSUPPORTED, CheckResult, _tool_args_ok
from .client import LemonadeClient, ServerError
from .harness_checks import _FN, WEATHER_Q, _string_args

# Enough words to pass the 32768 token context enginecheck loads every model with.
OVERFLOW_WORDS = 40_000


def _responses_req(model: str) -> dict:
    return {
        "model": model,
        "input": [{"role": "user", "content": WEATHER_Q}],
        "tools": [{"type": "function", **_FN}],
        "temperature": 0,
        "max_output_tokens": 2048,
    }


def _stream_error(events: list[dict]) -> str | None:
    """The first error in a stream, described the way a client sees it, or None."""
    for e in events:
        if e.get("type") in ("error", "response.failed"):
            err = e.get("error") or (e.get("response") or {}).get("error") or e
            msg = err.get("message", err) if isinstance(err, dict) else err
            return f"the stream reported an error: {str(msg)[:200]}"
        if "_raw" in e and e["_raw"] != "[DONE]":
            return f"the server sent a data line that is not JSON: {e['_raw'][:200]}"
        if e.get("error"):
            err = e["error"]
            msg = err.get("message", err) if isinstance(err, dict) else err
            # Name what the frame lacks. An empty event name is the SSE default, so it counts
            # as no `event:` line.
            if "type" in e:
                shape = (
                    f"under top-level `type` {e['type']!r}, which is not error or response.failed"
                )
            elif not e.get("_event"):
                shape = "as a data line with no `event:` line and no top-level `type`"
            else:
                shape = f"under `event: {e['_event']}` with no top-level `type`"
            return f"the server sent an error {shape}: {str(msg)[:200]}"
    return None


def _evidence(events: list[dict]) -> str:
    """Each event with its `event:` name first, so truncation cannot drop it."""
    return json.dumps(
        [
            {"_event": e.get("_event"), **{k: v for k, v in e.items() if k != "_event"}}
            for e in events
        ]
    )[:300]


def responses_stream(c: LemonadeClient, model: str) -> CheckResult:
    """A streamed tool call through POST /v1/responses, the way Codex sends every request."""
    req = _responses_req(model)
    events, secs = c.post_sse("/v1/responses", req)
    r = CheckResult("responses_stream", FAIL, "", secs, request=req)
    r.evidence = json.dumps([e.get("type") or e.get("_event") for e in events])[:300]
    err = _stream_error(events)
    if err:
        r.detail = err
        return r
    added = [e for e in events if e.get("type") == "response.output_item.added"]
    indexes = [e.get("output_index") for e in added]
    if len(set(indexes)) != len(indexes):
        r.detail = f"two output items share an output_index: {indexes}"
        return r
    calls = [e for e in added if (e.get("item") or {}).get("type") == "function_call"]
    if not calls:
        r.detail = "no function_call item in the stream"
        return r
    idx, item = calls[0].get("output_index"), calls[0]["item"]
    deltas = "".join(
        str(e.get("delta", ""))
        for e in events
        if e.get("type") == "response.function_call_arguments.delta"
        and e.get("output_index") == idx
    )
    done = [
        (e.get("item") or {})
        for e in events
        if e.get("type") == "response.output_item.done" and e.get("output_index") == idx
    ]
    final = done[0].get("arguments") if done else None
    if deltas and final is not None and deltas != final:
        r.detail = f"argument deltas {deltas[:80]!r} differ from the final {str(final)[:80]!r}"
        return r
    args = deltas or final or ""
    ok, why = _string_args(args)
    if ok:
        ok, why = _tool_args_ok(item.get("name", ""), args)
    if ok and not (item.get("call_id") or (done and done[0].get("call_id"))):
        ok, why = False, "function_call has no call_id, so a client cannot answer it"
    if ok and not any(e.get("type") == "response.completed" for e in events):
        ok, why = False, "the stream ended without response.completed"
    r.status, r.detail = (PASS if ok else FAIL), why
    return r


def messages_stream(c: LemonadeClient, model: str) -> CheckResult:
    """A streamed tool call through POST /v1/messages, the way Claude Code sends every request."""
    req = {
        "model": model,
        "system": "You are a coding agent. Call a tool when the task needs one.",
        "messages": [{"role": "user", "content": WEATHER_Q}],
        "tools": [
            {
                "name": _FN["name"],
                "description": _FN["description"],
                "input_schema": _FN["parameters"],
            }
        ],
        "temperature": 0,
        "max_tokens": 2048,
    }
    events, secs = c.post_sse("/v1/messages", req)
    r = CheckResult("messages_stream", FAIL, "", secs, request=req)
    r.evidence = json.dumps([e.get("type") or e.get("_event") for e in events])[:300]
    err = _stream_error(events)
    if err:
        r.detail = err
        return r
    starts = [e for e in events if e.get("type") == "content_block_start"]
    indexes = [e.get("index") for e in starts]
    if len(set(indexes)) != len(indexes):
        r.detail = f"two content blocks share an index: {indexes}"
        return r
    # Both official Messages API SDKs (Python and TypeScript) append each new block to a list and
    # then look it up by its index, so block indexes must count 0, 1, 2 in order. The Python SDK
    # raised IndexError on a recorded stream. The TypeScript SDK was only read, not run.
    if indexes != list(range(len(indexes))):
        r.detail = (
            f"content blocks start at indexes {indexes}, not 0, 1, 2 in order. The official "
            "Messages API SDKs look a block up by its index, so the Python SDK raises IndexError, "
            "and by its code the TypeScript SDK would lose the tool input"
        )
        return r
    uses = [e for e in starts if (e.get("content_block") or {}).get("type") == "tool_use"]
    if not uses:
        r.detail = "no tool_use block in the stream"
        return r
    idx, block = uses[0].get("index"), uses[0]["content_block"]
    partial = "".join(
        str((e.get("delta") or {}).get("partial_json", ""))
        for e in events
        if e.get("type") == "content_block_delta" and e.get("index") == idx
    )
    ok, why = _tool_args_ok(block.get("name", ""), partial or json.dumps(block.get("input")))
    if ok and not block.get("id"):
        ok, why = False, "tool_use block has no id, so a client cannot answer it"
    if ok and not any(e.get("type") == "message_stop" for e in events):
        ok, why = False, "the stream ended without message_stop"
    r.status, r.detail = (PASS if ok else FAIL), why
    return r


def responses_stream_error(c: LemonadeClient, model: str) -> CheckResult:
    """A streamed Responses request larger than the context. The server has to say so in a way
    a Responses client can read: an HTTP error, or an error or response.failed event. Codex
    showed only "stream disconnected" when the error came any other way."""
    req = _responses_req(model)
    req["input"][0]["content"] = "word " * OVERFLOW_WORDS + WEATHER_Q
    shown = {**req, "input": f"<{OVERFLOW_WORDS} words, then the weather question>"}
    name = "responses_stream_error"
    try:
        events, secs = c.post_sse("/v1/responses", req)
    except ServerError as e:
        if not 400 <= e.status < 500:
            raise
        # Only a request error that names the cause counts. A 404 or 401 says nothing about
        # overflow, and neither does a 400 about a header or a token used as a credential.
        said = e.body.lower()
        ok = e.status in (400, 413, 422) and any(
            w in said for w in ("context", "too long", "exceed", "maximum context")
        )
        return CheckResult(
            name,
            PASS if ok else UNSUPPORTED,
            f"refused before the stream with HTTP {e.status}: {e.body[:160]}"
            + ("" if ok else ". The reply does not name the context, so the error path is unknown"),
            request=shown,
        )
    r = CheckResult(name, FAIL, "", secs, request=shown)
    # `_event` is kept: whether the stream had an `event:` line is half of what this check judges.
    r.evidence = _evidence(events)
    typed = [e for e in events if e.get("type") in ("error", "response.failed")]
    if typed:
        r.status, r.detail = PASS, "reported as a typed error event in the stream"
        return r
    err = _stream_error(events)
    if err:
        # Measured with Codex. The OpenAI Python SDK raises any data line with an `error` key,
        # so this is about Codex, not every Responses client.
        r.detail = (
            err + ". Codex showed only a disconnect for this shape. The OpenAI Python SDK "
            "does raise the message"
        )
        return r
    if any(e.get("type") == "response.completed" for e in events):
        r.status = UNSUPPORTED
        r.detail = "the request fit in this pair's context, so the error path was not reached"
        return r
    r.detail = "the stream ended with no error event and no response.completed"
    return r


STREAM_CHECKS = {
    "responses_stream": responses_stream,
    "messages_stream": messages_stream,
    "responses_stream_error": responses_stream_error,
}
CHECKS.update(STREAM_CHECKS)
