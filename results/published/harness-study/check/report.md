# Lemonade engine check

Lemonade 2026.50.5 at http://localhost:13315, checked 2026-12-06T23:18:13.

| request kind | use | largest that passed | why |
|---|---|---|---|
| tools | Qwen3-4B-GGUF on llamacpp:vulkan | Qwen3-4B-Loom on loom:hrx | passed 4 of the 4 kinds checked. Goal speed: smallest such model, then the most kinds passed, then the lowest total check time (23.9 s, load time not counted) |
| json | Qwen3-4B-GGUF on llamacpp:vulkan | the same | passed 4 of the 4 kinds checked. Goal speed: smallest such model, then the most kinds passed, then the lowest total check time (23.9 s, load time not counted) |
| long | Qwen3-4B-GGUF on llamacpp:vulkan | Qwen3-4B-Loom on loom:hrx | passed 4 of the 4 kinds checked. Goal speed: smallest such model, then the most kinds passed, then the lowest total check time (23.9 s, load time not counted) |
| chat | Qwen3-4B-GGUF on llamacpp:vulkan | the same | passed 4 of the 4 kinds checked. Goal speed: smallest such model, then the most kinds passed, then the lowest total check time (23.9 s, load time not counted) |

Goal: speed.

What would change the pick:
- tools: with goal capability: Qwen3-4B-Loom on loom:hrx
- long: with goal capability: Qwen3-4B-Loom on loom:hrx

The checks test what the server returns (tool calls, JSON, streaming), not how well the model answers. The first pick is the smallest model that passed, for speed. A coding agent usually wants the largest one that passed. Check your larger models too.

How to read the tables:

- PASS n/m or FAIL n/m: passed or failed in n of m repeats.
- ERROR: not measured (a server or connection problem). Never counted against an engine.
- ok: every engine that was measured passed.
- model_limit: failed on every engine measured (two or more).
- fails (no other engine to compare): only one engine was measured, and it failed.
- fails here, but the same weights file passes on ...: another model id that loads the very same weights file (for example -GGUF beside -HRX) passed this check, so suspect the engine.
- divergence: engines disagree. engine suspect when a passing engine ran the same weights file, cross-build when the weights differ.
- json_object and json_schema are separate checks: an engine can enforce a schema and still wrap free-form JSON in a code fence.
- system_after_user, harness_request, responses_api and messages_api send the request shapes coding agent harnesses send: a system message after the first turn, a first request with 21 tools and 77.7 KB, and a tool call through the Responses and the Messages API. A FAIL there breaks the harness that sends that shape, whatever the model can do.
- responses_stream and messages_stream stream a tool call the way Codex and the official Messages API SDKs read it. responses_stream_error (with --full) asks whether a request past the context is reported in a shape Codex can read: an HTTP error that names the context, or a typed error or response.failed event.

## Qwen3-4B-GGUF

| check | llamacpp:vulkan | verdict |
|---|---|---|
| chat_basic | PASS 1/1 0.07s | ok |
| stream_matches | PASS 1/1 0.16s | ok |
| tool_call | PASS 1/1 0.47s | ok |
| tool_call_stream | PASS 1/1 0.38s | ok |
| tool_roundtrip | PASS 1/1 0.67s | ok |
| json_object | PASS 1/1 0.38s | ok |
| json_schema | PASS 1/1 1.38s | ok |
| stop_sequence | PASS 1/1 0.17s | ok |
| max_tokens_usage | PASS 1/1 0.46s | ok |
| long_context_8k | PASS 1/1 3.64s | ok |
| long_context_24k | PASS 1/1 16.17s | ok |
| system_after_user | PASS 1/1 1.14s | ok |
| harness_request | PASS 1/1 17.84s | ok |
| responses_api | PASS 1/1 2.27s | ok |
| messages_api | PASS 1/1 2.26s | ok |
| responses_stream | PASS 1/1 1.56s | ok |
| messages_stream | FAIL 0/1 1.82s | fails (no other engine to compare) |
| responses_stream_error | FAIL 0/1 0.04s | fails (no other engine to compare) |

Binaries:
- llamacpp:vulkan: `/var/cache/lemonade/bin/llamacpp/vulkan/llama-server`

## Qwen3-4B-Loom

| check | loom:hrx | verdict |
|---|---|---|
| chat_basic | PASS 1/1 0.94s | ok |
| stream_matches | PASS 1/1 0.11s | ok |
| tool_call | PASS 1/1 0.26s | ok |
| tool_call_stream | PASS 1/1 0.24s | ok |
| tool_roundtrip | PASS 1/1 1.08s | ok |
| json_object | FAIL 0/1 0.23s | fails (no other engine to compare) |
| json_schema | FAIL 0/1 8.86s | fails (no other engine to compare) |
| stop_sequence | FAIL 0/1 0.19s | fails (no other engine to compare) |
| max_tokens_usage | PASS 1/1 0.59s | ok |
| long_context_8k | PASS 1/1 3.16s | ok |
| long_context_24k | PASS 1/1 11.89s | ok |
| system_after_user | PASS 1/1 0.06s | ok |
| harness_request | PASS 1/1 12.58s | ok |
| responses_api | unsupported | unsupported |
| messages_api | PASS 1/1 2.77s | ok |
| responses_stream | FAIL 0/1 0.0s | fails (no other engine to compare) |
| messages_stream | FAIL 0/1 1.74s | fails (no other engine to compare) |
| responses_stream_error | FAIL 0/1 0.01s | fails (no other engine to compare) |

Binaries:
- loom:hrx: `/var/cache/lemonade/bin/loom/releases/v0.3.0/loom-serve`
