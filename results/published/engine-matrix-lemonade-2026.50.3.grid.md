## Qwen3-0.6B

| check | llamacpp:vulkan | llamacpp:cpu | verdict |
|---|---|---|---|
| chat_basic | PASS 2/2 0.02s | PASS 2/2 0.03s | ok |
| stream_matches | PASS 2/2 0.05s | PASS 2/2 0.4s | ok |
| tool_call | PASS 2/2 0.09s | PASS 2/2 0.85s | ok |
| tool_call_stream | PASS 2/2 0.07s | PASS 2/2 0.65s | ok |
| tool_roundtrip | PASS 2/2 0.15s | PASS 2/2 2.5s | ok |
| json_object | PASS 2/2 0.09s | PASS 2/2 0.65s | ok |
| json_schema | PASS 2/2 1.86s | PASS 2/2 3.71s | ok |
| stop_sequence | PASS 2/2 0.06s | PASS 2/2 0.35s | ok |
| max_tokens_usage | PASS 2/2 0.11s | PASS 2/2 0.95s | ok |
| long_context_8k | PASS 2/2 1.25s | PASS 2/2 31.1s | ok |
| long_context_24k | PASS 2/2 5.8s | PASS 2/2 235.6s | ok |

Binaries:
- llamacpp:vulkan: `/var/cache/lemonade/bin/llamacpp/vulkan/llama-server`
- llamacpp:cpu: `/var/cache/lemonade/bin/llamacpp/cpu/llama-server`

## Qwen3-4B

| check | llamacpp:vulkan | llamacpp:rocm | llamacpp:cpu | flm:npu | loom:hrx | verdict |
|---|---|---|---|---|---|---|
| chat_basic | PASS 2/2 0.06s | PASS 2/2 0.27s | PASS 2/2 0.45s | PASS 4/4 1.46s | PASS 2/2 0.62s | ok |
| stream_matches | PASS 2/2 0.15s | PASS 2/2 0.2s | PASS 2/2 1.2s | PASS 4/4 1.85s | PASS 2/2 0.11s | ok |
| tool_call | PASS 2/2 0.42s | PASS 2/2 0.45s | PASS 2/2 4.24s | PASS 4/4 2.96s | PASS 2/2 0.25s | ok |
| tool_call_stream | PASS 2/2 0.38s | PASS 2/2 0.39s | PASS 2/2 3.36s | PASS 4/4 2.79s | PASS 2/2 0.24s | ok |
| tool_roundtrip | PASS 2/2 0.67s | PASS 2/2 0.68s | PASS 2/2 6.25s | PASS 4/4 5.25s | PASS 2/2 0.48s | ok |
| json_object | PASS 2/2 0.35s | PASS 2/2 0.37s | PASS 2/2 2.94s | PASS 4/4 2.47s | FAIL 0/2 0.22s | divergence: cross-build |
| json_schema | PASS 2/2 1.34s | PASS 2/2 1.51s | PASS 2/2 10.11s | FAIL 0/4 111.02s | FAIL 0/2 7.94s | divergence: cross-build |
| stop_sequence | PASS 2/2 0.18s | PASS 2/2 0.18s | PASS 2/2 1.39s | FAIL 0/4 2.57s | FAIL 0/2 0.19s | divergence: cross-build |
| max_tokens_usage | PASS 2/2 0.48s | PASS 2/2 0.48s | PASS 2/2 3.65s | PASS+ERROR 2/4 2.96s | PASS 2/2 0.42s | ok |
| long_context_8k | PASS 2/2 4.26s | PASS 2/2 3.65s | PASS 2/2 118.5s | PASS+ERROR 2/4 13.39s | PASS 2/2 3.04s | ok |
| long_context_24k | PASS 2/2 16.2s | PASS 2/2 19.27s | ERROR 0/2 | PASS+ERROR 2/4 52.08s | PASS 2/2 13.25s | ok |

Binaries:
- llamacpp:vulkan: `/var/cache/lemonade/bin/llamacpp/vulkan/llama-server`
- llamacpp:rocm: `/var/cache/lemonade/bin/llamacpp/rocm-stable/llama-b12973/llama-server`
- llamacpp:cpu: `/var/cache/lemonade/bin/llamacpp/cpu/llama-server`
- flm:npu: `flm`
- loom:hrx: `/var/cache/lemonade/bin/loom/releases/v0.3.0/loom-serve`

## Qwen3.5-4B

| check | llamacpp:vulkan | flm:npu | verdict |
|---|---|---|---|
| chat_basic | PASS 2/2 0.15s | PASS 2/2 1.8s | ok |
| stream_matches | PASS 2/2 0.35s | PASS 2/2 2.5s | ok |
| tool_call | PASS 2/2 0.92s | PASS 2/2 4.83s | ok |
| tool_call_stream | PASS 2/2 0.77s | PASS 2/2 4.44s | ok |
| tool_roundtrip | PASS 2/2 1.23s | PASS 2/2 7.43s | ok |
| json_object | PASS 2/2 0.54s | PASS 2/2 3.17s | ok |
| json_schema | PASS 2/2 1.97s | PASS 2/2 8.42s | ok |
| stop_sequence | PASS 2/2 0.28s | FAIL 0/2 3.5s | divergence: cross-build |
| max_tokens_usage | PASS 2/2 0.67s | PASS 2/2 3.88s | ok |
| long_context_8k | PASS 2/2 4.35s | PASS 2/2 14.15s | ok |
| long_context_24k | PASS 2/2 14.84s | PASS 2/2 41.65s | ok |

Binaries:
- llamacpp:vulkan: `/var/cache/lemonade/bin/llamacpp/vulkan/llama-server`
- flm:npu: `flm`
