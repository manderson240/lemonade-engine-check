## Qwen3-4B

| check | llamacpp:rocm | llamacpp:vulkan | llamacpp:cpu | loom:hrx | flm:npu | verdict |
|---|---|---|---|---|---|---|
| chat_basic | PASS 2/2 0.08s | PASS 2/2 0.06s | PASS 2/2 0.5s | PASS 2/2 0.49s | PASS 2/2 1.38s | ok |
| stream_matches | PASS 2/2 0.17s | PASS 2/2 0.15s | PASS 2/2 1.44s | PASS 2/2 0.1s | PASS 2/2 1.82s | ok |
| tool_call | PASS 2/2 1.34s | PASS 2/2 0.44s | PASS 2/2 4.55s | PASS 2/2 0.24s | PASS 2/2 2.82s | ok |
| tool_call_stream | PASS 2/2 0.42s | PASS 2/2 0.39s | PASS 2/2 4.5s | PASS 2/2 0.23s | PASS 2/2 2.64s | ok |
| tool_roundtrip | PASS 2/2 0.84s | PASS 2/2 0.7s | PASS 2/2 7.1s | PASS 2/2 0.45s | PASS 2/2 4.96s | ok |
| json_object | PASS 2/2 0.39s | PASS 2/2 0.36s | PASS 2/2 3.31s | FAIL 0/2 0.21s | PASS 2/2 2.34s | divergence: cross-build |
| json_schema | PASS 2/2 1.69s | PASS 2/2 1.42s | PASS 2/2 11.24s | FAIL 0/2 7.25s | FAIL 0/2 106.99s | divergence: cross-build |
| stop_sequence | PASS 2/2 0.19s | PASS 2/2 0.17s | PASS 2/2 1.46s | FAIL 0/2 0.16s | FAIL 0/2 2.37s | divergence: cross-build |
| max_tokens_usage | PASS 2/2 0.52s | PASS 2/2 0.46s | PASS 2/2 4.3s | PASS 2/2 0.37s | PASS 2/2 2.82s | ok |
| long_context_8k | PASS 2/2 3.86s | PASS 2/2 3.74s | PASS 2/2 120.79s | PASS 2/2 2.5s | PASS 2/2 12.98s | ok |
| long_context_24k | PASS 2/2 19.69s | PASS 2/2 16.45s | ERROR 0/2 | PASS 2/2 11.08s | PASS 2/2 49.89s | ok |

Binaries:
- llamacpp:rocm: `/var/cache/lemonade/bin/llamacpp/rocm-stable/llama-b12973/llama-server`
- llamacpp:vulkan: `/var/cache/lemonade/bin/llamacpp/vulkan/llama-server`
- llamacpp:cpu: `/var/cache/lemonade/bin/llamacpp/cpu/llama-server`
- loom:hrx: `/var/cache/lemonade/bin/loom/releases/v0.3.0/loom-serve`
- flm:npu: `flm`

## Qwen3.5-4B

| check | llamacpp:vulkan | flm:npu | verdict |
|---|---|---|---|
| chat_basic | PASS 2/2 0.08s | PASS 2/2 1.17s | ok |
| stream_matches | PASS 2/2 0.28s | PASS 2/2 1.89s | ok |
| tool_call | PASS 2/2 0.78s | PASS 2/2 3.79s | ok |
| tool_call_stream | PASS 2/2 0.67s | PASS 2/2 3.55s | ok |
| tool_roundtrip | PASS 2/2 1.02s | PASS 2/2 5.61s | ok |
| json_object | PASS 2/2 0.43s | PASS 2/2 2.39s | ok |
| json_schema | PASS 2/2 1.62s | PASS 2/2 7.4s | ok |
| stop_sequence | PASS 2/2 0.23s | FAIL 0/2 2.43s | divergence: cross-build |
| max_tokens_usage | PASS 2/2 0.57s | PASS 2/2 2.9s | ok |
| long_context_8k | PASS 2/2 3.39s | PASS 2/2 11.31s | ok |
| long_context_24k | PASS 2/2 11.52s | PASS 2/2 34.41s | ok |

Binaries:
- llamacpp:vulkan: `/var/cache/lemonade/bin/llamacpp/vulkan/llama-server`
- flm:npu: `flm`

## Qwen4-35B-A3B

| check | llamacpp:vulkan | llamacpp:rocm | loom:hrx | verdict |
|---|---|---|---|---|
| chat_basic | PASS 2/2 0.25s | PASS 2/2 0.64s | PASS 2/2 4.84s | ok |
| stream_matches | PASS 2/2 0.29s | PASS 2/2 0.48s | PASS 2/2 0.21s | ok |
| tool_call | PASS 2/2 0.88s | PASS 2/2 1.31s | PASS 2/2 0.88s | ok |
| tool_call_stream | PASS 2/2 0.67s | PASS 2/2 0.66s | PASS 2/2 0.83s | ok |
| tool_roundtrip | PASS 2/2 1.19s | PASS 2/2 1.78s | PASS 2/2 1.4s | ok |
| json_object | PASS 2/2 0.43s | PASS 2/2 0.41s | FAIL 0/2 0.4s | divergence: cross-build |
| json_schema | PASS 2/2 2.19s | PASS 2/2 1.74s | FAIL 0/2 6.49s | divergence: cross-build |
| stop_sequence | PASS 2/2 0.27s | PASS 2/2 0.29s | FAIL 0/2 0.33s | divergence: cross-build |
| max_tokens_usage | PASS 2/2 0.93s | PASS 2/2 0.89s | PASS 2/2 0.62s | ok |
| long_context_8k | PASS 2/2 6.81s | PASS 2/2 6.32s | PASS 2/2 2.92s | ok |
| long_context_24k | PASS 2/2 22.1s | PASS 2/2 19.57s | PASS 2/2 8.54s | ok |

Binaries:
- llamacpp:vulkan: `/var/cache/lemonade/bin/llamacpp/vulkan/llama-server`
- llamacpp:rocm: `/var/cache/lemonade/bin/llamacpp/rocm-stable/llama-b12973/llama-server`
- loom:hrx: `/var/cache/lemonade/bin/loom/releases/v0.3.0/loom-serve`
