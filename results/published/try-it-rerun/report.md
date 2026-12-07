## Qwen3-0.6B-GGUF

| check | llamacpp:cpu | llamacpp:rocm | llamacpp:vulkan | verdict |
|---|---|---|---|---|
| chat_basic | PASS 1/1 0.03s | PASS 1/1 0.04s | PASS 1/1 2.26s | ok |
| stream_matches | PASS 1/1 0.36s | PASS 1/1 0.06s | PASS 1/1 0.06s | ok |
| tool_call | ERROR 0/1 | PASS 1/1 0.1s | PASS 1/1 0.09s | ok |
| tool_call_stream | PASS 1/1 1.08s | PASS 1/1 0.08s | PASS 1/1 0.07s | ok |
| tool_roundtrip | PASS 1/1 1.4s | PASS 1/1 0.17s | PASS 1/1 0.15s | ok |
| json_object | PASS 1/1 0.7s | PASS 1/1 0.11s | PASS 1/1 0.1s | ok |
| json_schema | PASS 1/1 3.72s | PASS 1/1 1.03s | PASS 1/1 3.13s | ok |
| stop_sequence | PASS 1/1 0.38s | PASS 1/1 0.06s | PASS 1/1 0.08s | ok |
| max_tokens_usage | PASS 1/1 0.82s | PASS 1/1 0.13s | PASS 1/1 0.11s | ok |

Binaries:
- llamacpp:cpu: `/var/cache/lemonade/bin/llamacpp/cpu/llama-server`
- llamacpp:rocm: `/var/cache/lemonade/bin/llamacpp/rocm-stable/llama-b12973/llama-server`
- llamacpp:vulkan: `/var/cache/lemonade/bin/llamacpp/vulkan/llama-server`

## Qwen3-0.6B-HRX

| check | llamacpp-hrx:hrx | verdict |
|---|---|---|
| chat_basic | PASS 1/1 3.84s | ok |
| stream_matches | PASS 1/1 0.26s | ok |
| tool_call | PASS 1/1 0.23s | ok |
| tool_call_stream | PASS 1/1 0.08s | ok |
| tool_roundtrip | PASS 1/1 0.36s | ok |
| json_object | FAIL 0/1 0.3s | model_limit |
| json_schema | PASS 1/1 0.76s | ok |
| stop_sequence | PASS 1/1 0.23s | ok |
| max_tokens_usage | PASS 1/1 0.27s | ok |

Binaries:
- llamacpp-hrx:hrx: `/var/cache/lemonade/bin/llamacpp-hrx/hrx/bin/llama-server`
