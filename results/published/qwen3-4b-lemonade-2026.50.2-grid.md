## Qwen3-4B

| check | llamacpp:rocm | llamacpp:vulkan | llamacpp:cpu | llamacpp-hrx | loom:hrx | flm:npu | verdict |
|---|---|---|---|---|---|---|---|
| chat_basic | PASS 3/3 0.09s | PASS 3/3 0.09s | PASS 3/3 1.21s | PASS 3/3 0.13s | PASS 3/3 0.12s | PASS 3/3 1.32s | ok |
| stream_matches | PASS 3/3 0.3s | PASS 3/3 0.15s | PASS 3/3 3.0s | PASS 3/3 0.26s | PASS 3/3 0.1s | PASS 3/3 1.68s | ok |
| tool_call | PASS 3/3 0.46s | PASS 3/3 0.44s | PASS 3/3 3.44s | PASS 3/3 0.78s | PASS 3/3 0.26s | PASS 3/3 2.58s | ok |
| tool_call_stream | PASS 3/3 0.41s | PASS 3/3 0.4s | PASS 3/3 3.44s | PASS 3/3 0.73s | PASS 3/3 0.22s | PASS 3/3 2.51s | ok |
| tool_roundtrip | PASS 3/3 0.8s | PASS 3/3 0.81s | PASS 3/3 5.91s | PASS 3/3 1.97s | PASS 3/3 0.5s | PASS 3/3 4.88s | ok |
| json_object | PASS 3/3 0.41s | PASS 3/3 0.4s | PASS 3/3 2.8s | FAIL 0/3 0.4s | FAIL 0/3 0.24s | PASS 3/3 2.21s | divergence: cross-build |
| json_schema | PASS 3/3 1.54s | PASS 3/3 1.5s | PASS 3/3 10.09s | PASS 3/3 1.44s | FAIL 0/3 7.0s | FAIL 0/3 106.17s | divergence: cross-build |
| stop_sequence | PASS 3/3 0.22s | PASS 3/3 0.21s | PASS 3/3 1.2s | PASS 3/3 0.21s | FAIL 0/3 0.2s | FAIL 0/3 2.35s | divergence: cross-build |
| max_tokens_usage | PASS 3/3 0.53s | PASS 3/3 0.5s | PASS 3/3 3.5s | PASS 3/3 0.52s | PASS 3/3 0.39s | PASS 3/3 2.71s | ok |
| long_context_8k | PASS 3/3 3.79s | PASS 3/3 4.29s | PASS 3/3 105.7s | PASS 3/3 7.24s | PASS 3/3 2.49s | PASS 3/3 12.62s | ok |
| long_context_24k | PASS 3/3 19.23s | PASS 3/3 17.5s | ERROR 0/3 | PASS 3/3 29.7s | PASS 3/3 10.97s | PASS 3/3 50.46s | ok |

Binaries:
- llamacpp:rocm: `/var/cache/lemonade/bin/llamacpp/rocm-stable/llama-b12900/llama-server`
- llamacpp:vulkan: `/var/cache/lemonade/bin/llamacpp/vulkan/llama-server`
- llamacpp:cpu: `/var/cache/lemonade/bin/llamacpp/cpu/llama-server`
- llamacpp-hrx: `/var/cache/lemonade/bin/llamacpp-hrx/hrx/bin/llama-server`
- loom:hrx: `/var/cache/lemonade/bin/loom/releases/v0.3.0/loom-serve`
- flm:npu: `flm`
