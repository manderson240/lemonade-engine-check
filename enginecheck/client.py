"""Small stdlib HTTP client for a Lemonade server (OpenAI compatible).

No third party packages, so the checker runs anywhere Lemonade runs.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

# Lemonade's own CLI reads LEMONADE_API_KEY; send it when the server requires a key.
_HEADERS = {"Content-Type": "application/json"}
if os.environ.get("LEMONADE_API_KEY"):
    _HEADERS["Authorization"] = "Bearer " + os.environ["LEMONADE_API_KEY"]


def safe_console() -> None:
    """Model replies can hold any character. A console that cannot show one (cp1252 on Windows)
    prints a replacement mark instead of stopping the run with UnicodeEncodeError."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")


def default_server() -> str:
    """Lemonade's default address, or LEMONADE_HOST and LEMONADE_PORT as its CLI reads them."""
    host = os.environ.get("LEMONADE_HOST") or "localhost"
    if host in ("0.0.0.0", "::"):  # a bind-all address; connect locally
        host = "localhost"
    return f"http://{host}:{os.environ.get('LEMONADE_PORT') or 13305}"


class ServerError(Exception):
    """The server answered with an HTTP error or a body we could not read."""

    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status = status
        self.body = body


@dataclass
class StreamResult:
    """Everything a streamed chat completion sent, reassembled."""

    content: str = ""
    reasoning: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    finish_reason: str | None = None
    usage: dict | None = None
    chunks: int = 0
    saw_done: bool = False
    bad_lines: list[str] = field(default_factory=list)
    ttft_s: float | None = None
    total_s: float = 0.0


class LemonadeClient:
    def __init__(self, base_url: str = "http://localhost:13305", timeout: float = 600.0):
        self.base = base_url.rstrip("/")
        self.timeout = timeout

    def _request(
        self, method: str, path: str, payload: dict | None = None, timeout: float | None = None
    ):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers=_HEADERS,
        )
        try:
            return urllib.request.urlopen(req, timeout=timeout or self.timeout)
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            raise ServerError(e.code, body) from None

    def get_json(self, path: str) -> dict:
        with self._request("GET", path, timeout=30) as r:
            return json.loads(r.read())

    def post_json(self, path: str, payload: dict, timeout: float | None = None) -> dict:
        with self._request("POST", path, payload, timeout) as r:
            raw = r.read()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            raise ServerError(200, raw.decode(errors="replace")) from None

    # Lemonade management endpoints
    def health(self) -> dict:
        return self.get_json("/api/v1/health")

    def models(self, show_all: bool = True) -> list[dict]:
        q = "?show_all=true" if show_all else ""
        return self.get_json(f"/api/v1/models{q}")["data"]

    load_retry_wait_s: float = 15.0

    def load(self, model: str, **options) -> dict:
        # 503 means the server is busy now (for example a memory guard in front of it): wait, retry.
        for attempt in range(3):
            try:
                return self.post_json(
                    "/api/v1/load", {"model_name": model, **options}, timeout=1800
                )
            except ServerError as e:
                if e.status != 503 or attempt == 2:
                    raise
                time.sleep(self.load_retry_wait_s)
        raise AssertionError("unreachable")

    def unload(self, model: str | None = None) -> dict:
        payload = {"model_name": model} if model else {}
        return self.post_json("/api/v1/unload", payload, timeout=120)

    # OpenAI compatible inference
    def chat(self, payload: dict) -> tuple[dict, float]:
        t0 = time.perf_counter()
        body = self.post_json("/v1/chat/completions", {**payload, "stream": False})
        return body, time.perf_counter() - t0

    # The socket timeout bounds each read, not the whole stream, so a server that keeps sending
    # keepalive lines could hold a check forever. This bounds the stream in total. It matches the
    # load timeout, so a long context check on CPU still has room. The worst case is this plus
    # one socket read timeout.
    stream_deadline_s: float = 1800.0

    def post_sse(self, path: str, payload: dict) -> tuple[list[dict], float]:
        """POST with stream on and return each server sent event as a dict, plus the seconds it
        took. The `event:` line name is kept under "_event". A data line that is not a JSON
        object is kept as {"_raw": text}, so a check can see exactly what a client would."""
        events: list[dict] = []
        name, data = None, []

        def dispatch() -> None:
            # One event per blank line. Its data lines are joined with a newline, as the SSE
            # spec says, and an event with no data is skipped.
            text = "\n".join(data)
            if not text:
                return
            try:
                obj = json.loads(text)
            except json.JSONDecodeError:
                obj = None
            if not isinstance(obj, dict):
                obj = {"_raw": text[:300]}
            events.append({**obj, "_event": name})

        t0 = time.perf_counter()
        with self._request("POST", path, {**payload, "stream": True}) as r:
            for raw in r:
                if time.perf_counter() - t0 > self.stream_deadline_s:
                    raise TimeoutError(
                        f"the stream did not finish within {self.stream_deadline_s:g} s"
                    )
                line = raw.decode(errors="replace").rstrip("\r\n")
                if not line:
                    dispatch()
                    name, data = None, []
                elif line.startswith("event:"):
                    name = line[6:].strip()
                elif line.startswith("data:"):
                    data.append(line[5:].removeprefix(" "))
            dispatch()
        return events, time.perf_counter() - t0

    def chat_stream(self, payload: dict) -> StreamResult:
        """Stream a chat completion and rebuild it the way an agent client would."""
        res = StreamResult()
        calls: dict[int, dict] = {}
        t0 = time.perf_counter()
        with self._request("POST", "/v1/chat/completions", {**payload, "stream": True}) as r:
            for raw in r:
                if time.perf_counter() - t0 > self.stream_deadline_s:
                    raise TimeoutError(
                        f"the stream did not finish within {self.stream_deadline_s:g} s"
                    )
                line = raw.decode(errors="replace").strip()
                if not line or line.startswith(":"):
                    continue
                if not line.startswith("data:"):
                    res.bad_lines.append(line[:200])
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    res.saw_done = True
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    res.bad_lines.append(data[:200])
                    continue
                res.chunks += 1
                if chunk.get("usage"):
                    res.usage = chunk["usage"]
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    piece = delta.get("content") or ""
                    think = delta.get("reasoning_content") or delta.get("reasoning") or ""
                    if (piece or think or delta.get("tool_calls")) and res.ttft_s is None:
                        res.ttft_s = time.perf_counter() - t0
                    res.content += piece
                    res.reasoning += think
                    for tc in delta.get("tool_calls") or []:
                        idx = tc.get("index", 0)
                        slot = calls.setdefault(idx, {"id": None, "name": "", "arguments": ""})
                        if tc.get("id"):
                            slot["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["name"] += fn["name"]
                        if fn.get("arguments"):
                            slot["arguments"] += fn["arguments"]
                    if choice.get("finish_reason"):
                        res.finish_reason = choice["finish_reason"]
        res.total_s = time.perf_counter() - t0
        res.tool_calls = [calls[i] for i in sorted(calls)]
        return res


def loaded_models(client: LemonadeClient) -> list[dict]:
    """The models Lemonade has loaded now, from its documented health fields."""
    return client.health().get("all_models_loaded") or []
