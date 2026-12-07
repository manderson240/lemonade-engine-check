"""Which coding agent harness should work on a model and engine pair, from check statuses only.

Each harness speaks one API to Lemonade. The API comes from the harness's own config, not from a
guess (stories/harnesses-and-inference-types.md, story 1):

- codex: `/v1/responses` (what `lemonade launch codex` points Codex at)
- claude code: `/v1/messages` (what `lemonade launch claude` points Claude Code at)
- pi: `/v1/chat/completions` (pi models.json, provider api `openai-completions`)
- opencode: `/v1/chat/completions` (opencode.json, `@ai-sdk/openai-compatible`)
- hermes agent: `/v1/chat/completions` (Hermes Agent config, provider `custom` with a /v1 base URL)

Every harness needs a streamed tool call on its API and must survive a large request: their
system prompts and tool lists are long, and `harness_request` sends one of about 20k tokens.
A required check that failed means not ready. One that was not run, or could not be measured
(ERROR), means unknown, never ready.
"""

from __future__ import annotations

CHAT = ("tool_call_stream", "tool_roundtrip", "harness_request")
HARNESSES: dict[str, tuple[str, tuple[str, ...]]] = {
    "codex": ("/v1/responses", ("responses_api", "responses_stream", "harness_request")),
    "claude code": ("/v1/messages", ("messages_api", "messages_stream", "harness_request")),
    "pi": ("/v1/chat/completions", CHAT),
    "opencode": ("/v1/chat/completions", CHAT),
    "hermes agent": ("/v1/chat/completions", CHAT),
}


def agents(checks: dict[str, list[str]]) -> dict[str, dict]:
    """Per harness: ready, not ready (with the failed checks) or unknown (with the missing ones)."""
    out = {}
    for name, (api, needs) in HARNESSES.items():
        failed = [c for c in needs if any(s not in ("PASS", "ERROR") for s in checks.get(c, []))]
        unknown = [c for c in needs if not checks.get(c) or "ERROR" in checks[c]]
        status = "not ready" if failed else "unknown" if unknown else "ready"
        out[name] = {"api": api, "status": status, "failed": failed, "unknown": unknown}
    return out


def agents_line(a: dict[str, dict]) -> str:
    """One console line: the ready harnesses, then each other one with its reason."""
    ready = [n for n, v in a.items() if v["status"] == "ready"]
    rest = [
        f"{n} {v['status']} ({', '.join(v['failed'] or v['unknown'])})"
        for n, v in a.items()
        if v["status"] != "ready"
    ]
    return "; ".join(([("ready: " + ", ".join(ready))] if ready else []) + rest)
