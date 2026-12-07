## Qwen3-0.6B-GGUF

| check | llamacpp:cpu | llamacpp:rocm | llamacpp:vulkan | verdict |
|---|---|---|---|---|
| chat_basic | PASS 1/1 0.08s | PASS 1/1 0.05s | PASS 1/1 0.05s | ok |
| stream_matches | PASS 1/1 0.4s | PASS 1/1 0.06s | PASS 1/1 0.05s | ok |
| tool_call | PASS 1/1 0.9s | PASS 1/1 0.1s | PASS 1/1 0.1s | ok |
| tool_call_stream | PASS 1/1 0.51s | PASS 1/1 0.08s | PASS 1/1 0.07s | ok |
| tool_roundtrip | PASS 1/1 1.31s | PASS 1/1 0.17s | PASS 1/1 0.15s | ok |
| json_object | PASS 1/1 0.69s | PASS 1/1 0.11s | PASS 1/1 0.1s | ok |
| json_schema | PASS 1/1 3.81s | PASS 1/1 1.17s | PASS 1/1 0.49s | ok |
| stop_sequence | PASS 1/1 1.1s | PASS 1/1 0.06s | PASS 1/1 0.05s | ok |
| max_tokens_usage | PASS 1/1 0.88s | PASS 1/1 0.13s | PASS 1/1 0.1s | ok |

Binaries:
- llamacpp:cpu: `/var/cache/lemonade/bin/llamacpp/cpu/llama-server`
- llamacpp:rocm: `/var/cache/lemonade/bin/llamacpp/rocm-stable/llama-b12973/llama-server`
- llamacpp:vulkan: `/var/cache/lemonade/bin/llamacpp/vulkan/llama-server`

## Qwen3-0.6B-HRX

| check | llamacpp-hrx:hrx | verdict |
|---|---|---|
| chat_basic | PASS 1/1 3.5s | ok |
| stream_matches | PASS 1/1 0.23s | ok |
| tool_call | PASS 1/1 0.25s | ok |
| tool_call_stream | PASS 1/1 0.08s | ok |
| tool_roundtrip | PASS 1/1 0.49s | ok |
| json_object | FAIL 0/1 0.24s | model_limit |
| json_schema | PASS 1/1 0.75s | ok |
| stop_sequence | PASS 1/1 0.2s | ok |
| max_tokens_usage | PASS 1/1 0.28s | ok |

Binaries:
- llamacpp-hrx:hrx: `/var/cache/lemonade/bin/llamacpp-hrx/hrx/bin/llama-server`
