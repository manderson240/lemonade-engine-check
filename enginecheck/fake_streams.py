"""Streamed Responses and Messages answers for the fake server, as (event name, data) pairs."""

from __future__ import annotations

import json

ARGS = json.dumps({"city": "Paris", "unit": "celsius"})
# A request this large stands for one past the model's context.
OVERFLOW_CHARS = 100_000
_OVERFLOW = "request exceeds the available context size"


def responses_events(body: dict, faults: set[str]) -> list[tuple[str | None, dict]]:
    if len(json.dumps(body.get("input"))) > OVERFLOW_CHARS:
        if "stream_error_untyped" in faults:  # the llama.cpp shape Codex shows as a disconnect
            return [(None, {"error": {"code": 400, "message": _OVERFLOW}})]
        return [
            (
                "error",
                {
                    "type": "error",
                    "code": "context_length_exceeded",
                    "message": _OVERFLOW,
                    "param": None,
                },
            )
        ]
    item = {
        "id": "fc_1",
        "type": "function_call",
        "call_id": "call_1",
        "name": "get_weather",
        "arguments": "",
        "status": "in_progress",
    }
    out = [
        {"type": "response.created"},
        {"type": "response.in_progress"},
        {"type": "response.output_item.added", "output_index": 0, "item": item},
    ]
    for i in range(0, len(ARGS), 7):
        out.append(
            {
                "type": "response.function_call_arguments.delta",
                "output_index": 0,
                "item_id": "fc_1",
                "delta": ARGS[i : i + 7],
            }
        )
    done = {**item, "arguments": ARGS, "status": "completed"}
    out.append({"type": "response.output_item.done", "output_index": 0, "item": done})
    if "responses_stream_no_completed" not in faults:
        out.append({"type": "response.completed"})
    return [(e["type"], e) for e in out]


def messages_events(body: dict, faults: set[str]) -> list[tuple[str | None, dict]]:
    tool_index = 0 if "messages_stream_index_reused" in faults else 1
    use = {"type": "tool_use", "id": "toolu_1", "name": "get_weather", "input": {}}
    out = [{"type": "message_start", "message": {"role": "assistant", "content": []}}]
    # The Lemonade 2026.50.5 shape: the tool block at index 1 with no block 0 before it.
    if "messages_stream_index_gap" not in faults:
        out += [
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": "Checking."},
            },
            {"type": "content_block_stop", "index": 0},
        ]
    out.append({"type": "content_block_start", "index": tool_index, "content_block": use})
    for i in range(0, len(ARGS), 7):
        out.append(
            {
                "type": "content_block_delta",
                "index": tool_index,
                "delta": {"type": "input_json_delta", "partial_json": ARGS[i : i + 7]},
            }
        )
    out += [
        {"type": "content_block_stop", "index": tool_index},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use"}},
        {"type": "message_stop"},
    ]
    return [(e["type"], e) for e in out]
