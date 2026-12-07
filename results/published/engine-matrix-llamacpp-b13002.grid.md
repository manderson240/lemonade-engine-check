## Qwen3-4B

| check | llamacpp:rocm | llamacpp:vulkan | llamacpp:cpu | verdict |
|---|---|---|---|---|
| chat_basic | PASS 2/2 0.07s | PASS 2/2 0.05s | PASS 2/2 0.49s | ok |
| stream_matches | PASS 2/2 0.15s | PASS 2/2 0.13s | PASS 2/2 1.25s | ok |
| tool_call | PASS 2/2 0.4s | PASS 2/2 0.41s | PASS 2/2 3.91s | ok |
| tool_call_stream | PASS 2/2 0.36s | PASS 2/2 0.34s | PASS 2/2 3.0s | ok |
| tool_roundtrip | PASS 2/2 0.64s | PASS 2/2 0.64s | PASS 2/2 5.7s | ok |
| json_object | PASS 2/2 0.34s | PASS 2/2 0.33s | PASS 2/2 2.74s | ok |
| json_schema | PASS 2/2 1.41s | PASS 2/2 1.26s | PASS 2/2 9.59s | ok |
| stop_sequence | PASS 2/2 0.16s | PASS 2/2 0.15s | PASS 2/2 1.3s | ok |
| max_tokens_usage | PASS 2/2 0.44s | PASS 2/2 0.41s | PASS 2/2 3.41s | ok |
| long_context_8k | PASS 2/2 3.44s | PASS 2/2 3.46s | PASS 2/2 100.99s | ok |
| long_context_24k | PASS 2/2 18.13s | PASS 2/2 15.59s | ERROR 0/2 | ok |

Binaries:
- llamacpp:rocm: `/var/cache/lemonade/bin/llamacpp/rocm-stable/llama-b13002/llama-server`
- llamacpp:vulkan: `/var/cache/lemonade/bin/llamacpp/vulkan/llama-server`
- llamacpp:cpu: `/var/cache/lemonade/bin/llamacpp/cpu/llama-server`

## Qwen3.5-4B

| check | llamacpp:vulkan | verdict |
|---|---|---|
| chat_basic | PASS 2/2 0.09s | ok |
| stream_matches | PASS 2/2 0.33s | ok |
| tool_call | PASS 2/2 1.01s | ok |
| tool_call_stream | PASS 2/2 0.82s | ok |
| tool_roundtrip | PASS 2/2 1.28s | ok |
| json_object | PASS 2/2 0.53s | ok |
| json_schema | PASS 2/2 2.0s | ok |
| stop_sequence | PASS 2/2 0.28s | ok |
| max_tokens_usage | PASS 2/2 0.74s | ok |
| long_context_8k | PASS 2/2 3.7s | ok |
| long_context_24k | PASS 2/2 195.94s | ok |

Binaries:
- llamacpp:vulkan: `/var/cache/lemonade/bin/llamacpp/vulkan/llama-server`

## Qwen4-35B-A3B

| check | llamacpp:vulkan | llamacpp:rocm | verdict |
|---|---|---|---|
| chat_basic | PASS 2/2 0.41s | PASS 2/2 0.32s | ok |
| stream_matches | PASS 2/2 0.49s | PASS 2/2 0.34s | ok |
| tool_call | PASS 2/2 1.56s | PASS 2/2 0.96s | ok |
| tool_call_stream | PASS 2/2 1.16s | PASS 2/2 0.8s | ok |
| tool_roundtrip | PASS 2/2 2.07s | PASS 2/2 2.02s | ok |
| json_object | PASS 2/2 0.77s | PASS 2/2 0.46s | ok |
| json_schema | PASS 2/2 2.78s | PASS 2/2 1.96s | ok |
| stop_sequence | PASS 2/2 0.29s | PASS 2/2 0.33s | ok |
| max_tokens_usage | PASS 2/2 1.04s | PASS 2/2 1.0s | ok |
| long_context_8k | PASS 2/2 7.2s | PASS 2/2 6.4s | ok |
| long_context_24k | PASS 2/2 23.67s | PASS 2/2 20.6s | ok |

Binaries:
- llamacpp:vulkan: `/var/cache/lemonade/bin/llamacpp/vulkan/llama-server`
- llamacpp:rocm: `/var/cache/lemonade/bin/llamacpp/rocm-stable/llama-b13002/llama-server`
