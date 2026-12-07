# Lemonade engine check

Lemonade 2026.50.5 at http://localhost:13305, checked 2026-12-05T22:46:14.

| request kind | use | largest that passed | why |
|---|---|---|---|
| tools | Qwen3-0.6B-GGUF on llamacpp:vulkan | the same | passed 3 of the 3 kinds checked. Goal speed: smallest such model, then the most kinds passed, then the lowest total check time (1.2 s, load time not counted). Within noise of: Qwen3-0.6B-GGUF on llamacpp:rocm (1.42 s) |
| json | Qwen3-0.6B-GGUF on llamacpp:vulkan | the same | passed 3 of the 3 kinds checked. Goal speed: smallest such model, then the most kinds passed, then the lowest total check time (1.2 s, load time not counted). Within noise of: Qwen3-0.6B-GGUF on llamacpp:rocm (1.42 s) |
| chat | Qwen3-0.6B-GGUF on llamacpp:vulkan | the same | passed 3 of the 3 kinds checked. Goal speed: smallest such model, then the most kinds passed, then the lowest total check time (1.2 s, load time not counted). Within noise of: Qwen3-0.6B-GGUF on llamacpp:rocm (1.42 s) |

Goal: speed.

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

## Qwen3-0.6B-GGUF

| check | llamacpp:cpu | llamacpp:rocm | llamacpp:vulkan | verdict |
|---|---|---|---|---|
| chat_basic | PASS 1/1 0.03s | PASS 1/1 0.04s | PASS 1/1 0.03s | ok |
| stream_matches | PASS 1/1 0.38s | PASS 1/1 0.06s | PASS 1/1 0.05s | ok |
| tool_call | PASS 1/1 0.9s | PASS 1/1 0.1s | PASS 1/1 0.11s | ok |
| tool_call_stream | PASS 1/1 0.6s | PASS 1/1 0.08s | PASS 1/1 0.07s | ok |
| tool_roundtrip | PASS 1/1 1.39s | PASS 1/1 0.18s | PASS 1/1 0.15s | ok |
| json_object | PASS 1/1 0.71s | PASS 1/1 0.11s | PASS 1/1 0.1s | ok |
| json_schema | PASS 1/1 3.69s | PASS 1/1 0.66s | PASS 1/1 0.5s | ok |
| stop_sequence | PASS 1/1 0.31s | PASS 1/1 0.06s | PASS 1/1 0.05s | ok |
| max_tokens_usage | PASS 1/1 0.87s | PASS 1/1 0.13s | PASS 1/1 0.11s | ok |

Binaries:
- llamacpp:cpu: `/var/cache/lemonade/bin/llamacpp/cpu/llama-server`
- llamacpp:rocm: `/var/cache/lemonade/bin/llamacpp/rocm-stable/llama-b12973/llama-server`
- llamacpp:vulkan: `/var/cache/lemonade/bin/llamacpp/vulkan/llama-server`

## Qwen3-0.6B-HRX

| check | llamacpp-hrx:hrx | verdict |
|---|---|---|
| chat_basic | PASS 1/1 3.54s | ok |
| stream_matches | PASS 1/1 0.19s | ok |
| tool_call | PASS 1/1 0.22s | ok |
| tool_call_stream | PASS 1/1 0.08s | ok |
| tool_roundtrip | PASS 1/1 0.36s | ok |
| json_object | FAIL 0/1 0.25s | fails here, but the same weights file passes on llamacpp:cpu, llamacpp:rocm, llamacpp:vulkan (Qwen3-0.6B-GGUF) |
| json_schema | PASS 1/1 0.76s | ok |
| stop_sequence | PASS 1/1 0.19s | ok |
| max_tokens_usage | PASS 1/1 0.26s | ok |

Binaries:
- llamacpp-hrx:hrx: `/var/cache/lemonade/bin/llamacpp-hrx/hrx/bin/llama-server`
