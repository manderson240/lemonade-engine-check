"""Checks for the request shapes coding agent harnesses send.

A test of four harnesses on one Lemonade server (XDA, 2026-12-05) found three ways a local pair
broke a harness before the model was even asked to work: a chat template that rejects a system
message after the first turn, a first request far larger than any single chat (21 tools and
77.7 KB for the largest harness), and a harness that speaks only the Responses API or only the
Messages API. Each check below sends one of those shapes and judges the reply by parsing it.
"""

from __future__ import annotations

import json
import re
import time

from .checks import (
    BASE,
    CHECKS,
    FAIL,
    PASS,
    WEATHER_TOOL,
    CheckResult,
    _first_choice,
    _strip_think,
    _tool_args_ok,
)
from .client import LemonadeClient, ServerError

WEATHER_Q = "What's the weather in Paris right now?"
_FN = WEATHER_TOOL["function"]

# The largest first request in the article: 21 tools and 77.7 KB of JSON.
HARNESS_TOOLS = 21
HARNESS_BYTES = 77_700

_FILLER = (
    ("read_file", "Read a file from the workspace and return its text with line numbers."),
    ("write_file", "Create or overwrite a file in the workspace with the given text."),
    ("edit_file", "Replace one exact string in a file with another string."),
    ("list_dir", "List the files and folders in a directory of the workspace."),
    ("glob", "Find files whose path matches a glob pattern such as src/**/*.py."),
    ("grep", "Search file contents for a regular expression and return matching lines."),
    ("run_shell", "Run a shell command in the workspace and return its output and exit code."),
    ("git_status", "Show which files changed in the working tree."),
    ("git_diff", "Show the diff of the working tree or of one file."),
    ("git_commit", "Commit the staged changes with a message."),
    ("web_fetch", "Fetch a web page and return it as text."),
    ("web_search", "Search the web and return result titles and links."),
    ("todo_write", "Replace the task list shown to the user."),
    ("ask_user", "Ask the user a question and wait for the answer."),
    ("run_tests", "Run the project's tests and return failures."),
    ("lint", "Run the linter on a path and return its findings."),
    ("format_code", "Format a file with the project's formatter."),
    ("open_url", "Open a link in the user's browser."),
    ("search_symbols", "Find where a function, class or variable is defined."),
    ("rename_symbol", "Rename a symbol everywhere it is used."),
)


def _filler_tool(name: str, desc: str) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path relative to the workspace"},
                    "text": {
                        "type": "string",
                        "description": "Text argument, if the tool takes one",
                    },
                },
                "required": ["path"],
            },
        },
    }


def harness_payload(model: str) -> dict:
    """A chat request shaped like a large harness's first request: 21 tools, padded to 77.7 KB
    with a long system prompt of numbered working rules."""
    tools = [_filler_tool(n, d) for n, d in _FILLER] + [WEATHER_TOOL]
    req = {
        "model": model,
        "messages": [{"role": "system", "content": ""}, {"role": "user", "content": WEATHER_Q}],
        "tools": tools,
        **BASE,
    }
    rules, i = [], 0
    while len(json.dumps(req)) < HARNESS_BYTES:
        i += 1
        rules.append(
            f"Rule {i}. Before you change a file, read it, keep the change as small as the task "
            "needs, and run the tests that cover it. Call a tool when the task needs one."
        )
        req["messages"][0]["content"] = "You are a coding agent.\n" + "\n".join(rules)
    return req


def _string_args(arguments) -> tuple[bool, str]:
    """Harnesses parse tool arguments as a JSON string, so an object in their place breaks them."""
    if isinstance(arguments, str):
        return True, ""
    return False, f"arguments came as {type(arguments).__name__}, not a JSON string"


def system_after_user(c: LemonadeClient, model: str) -> CheckResult:
    """A system message after the first turn, as one harness sends. Some chat templates reject
    it, and the harness then showed only a disconnect, so the server's own message is kept."""
    turns = [
        {"role": "user", "content": "Hello."},
        {"role": "assistant", "content": "Hello. How can I help?"},
        {"role": "system", "content": "Reply with one word."},
        {"role": "user", "content": "What is the capital of France?"},
    ]
    req = {"model": model, "messages": turns, **BASE}
    try:
        body, secs = c.chat(req)
    except ServerError as e:
        if e.status not in (400, 422, 500):  # 503 and others stay ERROR
            raise
        # A crash or a full context also answers 4xx or 500. The same turns without the late
        # system message tell them apart: if that also fails, the refusal was not the template's.
        try:
            c.chat({**req, "messages": [m for m in turns if m["role"] != "system"]})
        except (ServerError, OSError):
            raise e from None  # keep the server's own message, not the control's
        return CheckResult(
            "system_after_user",
            FAIL,
            f"server refused a system message after the first turn (HTTP {e.status}): "
            + e.body[:200],
            request=req,
        )
    # An unclosed think block (a reply cut off while thinking) has no answer in it either.
    raw = _first_choice(body)["message"].get("content") or ""
    content = re.sub(r"<think>.*$", "", _strip_think(raw), flags=re.S).strip()
    # This checks that the server accepts the shape. Whether a small model then answers well is
    # a different question, so any non-empty answer passes and the answer is kept as evidence.
    ok = bool(content.strip())
    right = "answered Paris" if "paris" in content.lower() else f"answered {content[:60]!r}"
    return CheckResult(
        "system_after_user",
        PASS if ok else FAIL,
        f"accepted, {right}" if ok else "accepted but the reply was empty",
        secs,
        request=req,
        evidence=content[:300],
    )


def harness_request(c: LemonadeClient, model: str) -> CheckResult:
    req = harness_payload(model)
    body, secs = c.chat(req)
    msg = _first_choice(body)["message"]
    calls = msg.get("tool_calls") or []
    r = CheckResult("harness_request", PASS, "", secs, request={"bytes": len(json.dumps(req))})
    if not calls:
        r.status, r.detail = FAIL, f"no tool call among {HARNESS_TOOLS} tools, replied in text"
        r.evidence = (msg.get("content") or "")[:300]
        return r
    fn = calls[0].get("function") or {}
    ok, why = _string_args(fn.get("arguments"))
    if ok:
        ok, why = _tool_args_ok(fn.get("name", ""), fn.get("arguments", ""))
    r.status = PASS if ok else FAIL
    r.detail = f"{why} among {HARNESS_TOOLS} tools in a {len(json.dumps(req)) // 1000} KB request"
    r.evidence = json.dumps(calls)[:300]
    return r


def responses_api(c: LemonadeClient, model: str) -> CheckResult:
    """A tool call through POST /v1/responses, the only API one harness speaks."""
    req = {
        "model": model,
        "input": [{"role": "user", "content": WEATHER_Q}],
        "tools": [{"type": "function", **_FN}],
        "temperature": 0,
        "max_output_tokens": 2048,
    }
    t0 = time.perf_counter()
    body = c.post_json("/v1/responses", req)
    secs = time.perf_counter() - t0
    calls = [o for o in body.get("output") or [] if o.get("type") == "function_call"]
    r = CheckResult("responses_api", PASS, "", secs, request=req)
    if not calls:
        r.status, r.detail = FAIL, "no function_call item in output"
        r.evidence = json.dumps(body.get("output"))[:300]
        return r
    ok, why = _string_args(calls[0].get("arguments"))
    if ok:
        ok, why = _tool_args_ok(calls[0].get("name", ""), calls[0].get("arguments", ""))
    if ok and not calls[0].get("call_id"):
        ok, why = False, "function_call has no call_id, so a client cannot answer it"
    r.status, r.detail, r.evidence = (PASS if ok else FAIL), why, json.dumps(calls)[:300]
    return r


def messages_api(c: LemonadeClient, model: str) -> CheckResult:
    """A tool call through POST /v1/messages, the only API another harness speaks."""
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
    t0 = time.perf_counter()
    body = c.post_json("/v1/messages", req)
    secs = time.perf_counter() - t0
    uses = [b for b in body.get("content") or [] if b.get("type") == "tool_use"]
    r = CheckResult("messages_api", PASS, "", secs, request=req)
    if not uses:
        r.status, r.detail = FAIL, "no tool_use block in content"
        r.evidence = json.dumps(body.get("content"))[:300]
        return r
    ok, why = _tool_args_ok(uses[0].get("name", ""), json.dumps(uses[0].get("input")))
    if ok and not uses[0].get("id"):
        ok, why = False, "tool_use block has no id, so a client cannot answer it"
    r.status, r.detail, r.evidence = (PASS if ok else FAIL), why, json.dumps(uses)[:300]
    return r


HARNESS_CHECKS = {
    "system_after_user": system_after_user,
    "harness_request": harness_request,
    "responses_api": responses_api,
    "messages_api": messages_api,
}
CHECKS.update(HARNESS_CHECKS)
