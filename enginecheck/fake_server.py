"""A tiny fake engine used to prove each check can actually fail.

It answers the checker's prompts correctly by default. Each named fault
reproduces one way real engines have broken agents, so the self test can show
that the matching check turns red when the fault is on and green when it is off.
"""

from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .fake_streams import messages_events, responses_events

FAULTS = {
    "fenced_json": "json_object",  # JSON mode not enforced, reply wrapped in a code fence
    "schema_extra_key": "json_schema",  # json_schema not enforced
    "tool_call_as_content": "tool_call",  # call text returned in content (non streaming)
    "stream_tool_call_as_content": "tool_call_stream",  # lemonade #4362 shape
    "stream_tool_args_broken": "tool_call_stream",  # argument deltas lose a brace
    "no_done": "stream_matches",  # stream ends without data: [DONE]
    "ignore_tool_result": "tool_roundtrip",  # final answer ignores the tool message
    "ignore_stop": "stop_sequence",
    "ignore_max_tokens": "max_tokens_usage",
    "think_in_content": "chat_basic",  # raw <think> block leaked into content
    "lose_long_context": "long_context_8k",  # wrong output past a few thousand tokens (#3610 shape)
    "system_must_be_first": "system_after_user",  # chat template rejects a later system message
    "many_tools_wrong_pick": "harness_request",  # with many tools the wrong one is called
    "responses_tool_as_text": "responses_api",  # /v1/responses answers in text, no function_call
    "messages_tool_as_text": "messages_api",  # /v1/messages answers in text, no tool_use
    "responses_no_call_id": "responses_api",  # function_call a client cannot answer
    "responses_args_object": "responses_api",  # arguments as an object, not a JSON string
    "messages_no_tool_id": "messages_api",  # tool_use block a client cannot answer
    "responses_stream_no_completed": "responses_stream",  # stream ends without its last event
    "messages_stream_index_reused": "messages_stream",  # two content blocks with one index
    "messages_stream_index_gap": "messages_stream",  # first block at index 1 (Lemonade 50.5)
    "stream_error_untyped": "responses_stream_error",  # error as a bare data line (llama.cpp)
}


def _bad_request(path: str, body: dict) -> str | None:
    """Refuse a request whose shape the real API would refuse, so a check that sends the chat
    shape to the other APIs fails here too."""
    tools = body.get("tools") or []
    if path == "/v1/responses":
        if "input" not in body or any("function" in t or "name" not in t for t in tools):
            return "Responses tools are flat: type, name, description, parameters"
    elif "max_tokens" not in body or any("input_schema" not in t for t in tools):
        return "Messages needs max_tokens and tools with input_schema"
    return None


def _answer(messages: list[dict], body: dict, faults: set[str]) -> tuple[dict, str, dict]:
    """Return a non streaming style message dict plus finish_reason and usage."""
    user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
    last = messages[-1]
    prompt_tokens = max(1, sum(len(str(m.get("content", ""))) for m in messages) // 4)

    def done(msg, finish="stop", ct=8):
        return (
            msg,
            finish,
            {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": ct,
                "total_tokens": prompt_tokens + ct,
            },
        )

    if last["role"] == "tool":
        temp = json.loads(last["content"]).get("temp_c")
        text = (
            "It is mild in Paris."
            if "ignore_tool_result" in faults
            else f"It is {temp} C with light rain in Paris."
        )
        return done({"role": "assistant", "content": text})
    if body.get("tools"):
        args = json.dumps({"city": "Paris", "unit": "celsius"})
        if "many_tools_wrong_pick" in faults and len(body["tools"]) > 10:
            wrong = {"id": "call_1", "type": "function"}
            wrong["function"] = {"name": "read_file", "arguments": json.dumps({"path": "x"})}
            return done({"role": "assistant", "content": None, "tool_calls": [wrong]}, "tool_calls")
        if "tool_call_as_content" in faults:
            return done(
                {"role": "assistant", "content": f"<tool_call>get_weather {args}</tool_call>"}
            )
        call = {
            "id": "call_1",
            "type": "function",
            "function": {"name": "get_weather", "arguments": args},
        }
        return done({"role": "assistant", "content": None, "tool_calls": [call]}, "tool_calls")
    m = re.search(r"passcode is (\d+)", user)
    if m:
        long = len(user) > 20000
        code = "000000" if (long and "lose_long_context" in faults) else m.group(1)
        return done({"role": "assistant", "content": code})
    if "capital of France" in user:
        text = "<think>easy</think>Paris" if "think_in_content" in faults else "Paris"
        return done({"role": "assistant", "content": text})
    if "Count from 1 to 5" in user:
        return done({"role": "assistant", "content": "1, 2, 3, 4, 5"})
    if "Count from 1 to 10" in user:
        full = "\n".join(str(i) for i in range(1, 11)) + "\nDONE"
        stops = body.get("stop") or []
        if stops and "ignore_stop" not in faults:
            cut = min((full.find(s) for s in stops if s in full), default=-1)
            if cut >= 0:
                return done({"role": "assistant", "content": full[:cut]})
        return done({"role": "assistant", "content": full})
    if "lighthouse" in user:
        mt = body.get("max_tokens") or 4096
        n = 200 if "ignore_max_tokens" in faults else min(mt, 200)
        return done({"role": "assistant", "content": "word " * n}, "length", n)
    if "describing the programming language Python" in user:
        obj = json.dumps({"name": "Python", "year": 1991})
        text = f"```json\n{obj}\n```" if "fenced_json" in faults else obj
        return done({"role": "assistant", "content": text})
    if "Describe Paris" in user:
        obj = {"city": "Paris", "population_millions": 2.1, "landmarks": ["Eiffel Tower", "Louvre"]}
        if "schema_extra_key" in faults:
            obj["mayor"] = "unknown"
        return done({"role": "assistant", "content": json.dumps(obj)})
    return done({"role": "assistant", "content": "ok"})


def _sse_chunks(msg: dict, finish: str, usage: dict, faults: set[str], include_usage: bool):
    base = {"id": "x", "object": "chat.completion.chunk", "choices": []}
    yield {**base, "choices": [{"index": 0, "delta": {"role": "assistant"}}]}
    calls = msg.get("tool_calls")
    if calls and "stream_tool_call_as_content" in faults:
        fn = calls[0]["function"]
        msg = {"content": f"<function_calls>{fn['name']} {fn['arguments']}</function_calls>"}
        calls, finish = None, "stop"
    if calls:
        fn = calls[0]["function"]
        args = fn["arguments"]
        if "stream_tool_args_broken" in faults:
            args = args[:-1]
        head = {
            "index": 0,
            "id": calls[0]["id"],
            "type": "function",
            "function": {"name": fn["name"], "arguments": ""},
        }
        yield {**base, "choices": [{"index": 0, "delta": {"tool_calls": [head]}}]}
        for i in range(0, len(args), 7):
            piece = {"index": 0, "function": {"arguments": args[i : i + 7]}}
            yield {**base, "choices": [{"index": 0, "delta": {"tool_calls": [piece]}}]}
    else:
        text = msg.get("content") or ""
        for i in range(0, len(text), 3):
            yield {**base, "choices": [{"index": 0, "delta": {"content": text[i : i + 3]}}]}
    yield {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}
    if include_usage:
        yield {**base, "usage": usage}


def _other_api(path: str, body: dict, faults: set[str]) -> dict:
    """A tool call answer in the Responses or Messages shape Lemonade documents."""
    args = {"city": "Paris", "unit": "celsius"}
    if path == "/v1/responses":
        if "responses_tool_as_text" in faults or not body.get("tools"):
            text = {"type": "output_text", "text": "get_weather Paris"}
            return {"object": "response", "output": [{"type": "message", "content": [text]}]}
        call = {"type": "function_call", "call_id": "call_1", "name": "get_weather"}
        if "responses_no_call_id" in faults:
            del call["call_id"]
        a = args if "responses_args_object" in faults else json.dumps(args)
        return {"object": "response", "output": [{**call, "arguments": a}]}
    if "messages_tool_as_text" in faults or not body.get("tools"):
        return {"type": "message", "content": [{"type": "text", "text": "get_weather Paris"}]}
    use = {"type": "tool_use", "id": "toolu_1", "name": "get_weather", "input": args}
    if "messages_no_tool_id" in faults:
        del use["id"]
    return {"type": "message", "content": [use], "stop_reason": "tool_use"}


def make_handler(faults: set[str], reply=None):
    """`reply`, if given, is called with each request body sent with a json_schema
    response_format; a string it returns becomes the reply content."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # keep test output quiet
            pass

        def _json(self, code: int, obj: dict):
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path.startswith("/api/v1/health"):
                self._json(200, {"version": "fake", "all_models_loaded": []})
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if self.path in ("/api/v1/load", "/api/v1/unload"):
                return self._json(200, {"status": "success"})
            if self.path in ("/v1/responses", "/v1/messages"):
                bad = _bad_request(self.path, body)
                if bad:
                    return self._json(400, {"error": {"message": bad}})
                if body.get("stream"):
                    gen = responses_events if self.path == "/v1/responses" else messages_events
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    for name, data in gen(body, faults):
                        head = f"event: {name}\n" if name else ""
                        self.wfile.write(f"{head}data: {json.dumps(data)}\n\n".encode())
                    return None
                return self._json(200, _other_api(self.path, body, faults))
            msgs = body.get("messages") or []
            if "system_must_be_first" in faults and any(
                m.get("role") == "system" for m in msgs[1:]
            ):
                return self._json(
                    500, {"error": {"message": "System message must be at the beginning."}}
                )
            if self.path != "/v1/chat/completions":
                return self._json(404, {"error": "not found"})
            msg, finish, usage = _answer(body["messages"], body, faults)
            schema = ((body.get("response_format") or {}).get("json_schema") or {}).get("name")
            text = reply(body) if reply and schema else None
            if text is not None:
                msg = {"role": "assistant", "content": text}
            if not body.get("stream"):
                return self._json(
                    200,
                    {
                        "id": "x",
                        "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
                        "usage": usage,
                    },
                )
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            include = bool((body.get("stream_options") or {}).get("include_usage"))
            for chunk in _sse_chunks(msg, finish, usage, faults, include):
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            if "no_done" not in faults:
                self.wfile.write(b"data: [DONE]\n\n")

    return Handler


class FakeEngine:
    """Context manager that serves a fake engine on a free local port."""

    def __init__(self, faults: set[str] | None = None, reply=None):
        self.faults = set(faults or ())
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.faults, reply))

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
