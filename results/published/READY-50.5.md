# Agent readiness report

## Routes compiled from the evidence

| Request | Goes to | Why |
|---|---|---|
| private-step | `user.Qwen4-35B-A3B-llamacpp-vulkan` | consent denied, local step model |
| private-tools | `user.Qwen3.5-4B-flm-npu` | consent denied, stays local |
| private | `user.Qwen3.5-4B-llamacpp-vulkan` | consent denied, stays local |
| escalate-after-tool-errors | `ollama.deepseek-v4.1-flash:cloud` | 3 tool errors in a row on local engines |
| local-step | `user.Qwen4-35B-A3B-llamacpp-vulkan` | tool error on the first local model |
| tools | `user.Qwen3.5-4B-flm-npu` |  |
| long-context | `user.Qwen3.5-4B-flm-npu` |  |
| json | `user.Qwen3.5-4B-flm-npu` |  |
| anything else | `user.Qwen3.5-4B-llamacpp-vulkan` | default: verified for plain chat |

## Each route checked by Lemonade's routing engine

| Scenario | Result | Rule matched | Model |
|---|---|---|---|
| default | PASS | default | `user.Qwen3.5-4B-llamacpp-vulkan` |
| tools | PASS | tools | `user.Qwen3.5-4B-flm-npu` |
| local-step | PASS | local-step | `user.Qwen4-35B-A3B-llamacpp-vulkan` |
| escalate-after-tool-errors | PASS | escalate-after-tool-errors | `ollama.deepseek-v4.1-flash:cloud` |
| private-step | PASS | private-step | `user.Qwen4-35B-A3B-llamacpp-vulkan` |
| private-tools | PASS | private-tools | `user.Qwen3.5-4B-flm-npu` |
| private | PASS | private | `user.Qwen3.5-4B-llamacpp-vulkan` |
| long-context | PASS | long-context | `user.Qwen3.5-4B-flm-npu` |
| json | PASS | json | `user.Qwen3.5-4B-flm-npu` |

## Embeddable Lemonade bundle

lemond 2026.50.5 in `bundle/`, registered: `user.Qwen3.5-4B-flm-npu`, `user.Qwen3.5-4B-llamacpp-vulkan`, `user.Qwen4-35B-A3B-llamacpp-vulkan`, `user.Verified-Fleet`.

Each route checked again by the bundle's own lemond:

| Scenario | Result | Rule matched | Model |
|---|---|---|---|
| default | PASS | default | `user.Qwen3.5-4B-llamacpp-vulkan` |
| tools | PASS | tools | `user.Qwen3.5-4B-flm-npu` |
| local-step | PASS | local-step | `user.Qwen4-35B-A3B-llamacpp-vulkan` |
| escalate-after-tool-errors | PASS | escalate-after-tool-errors | `ollama.deepseek-v4.1-flash:cloud` |
| private-step | PASS | private-step | `user.Qwen4-35B-A3B-llamacpp-vulkan` |
| private-tools | PASS | private-tools | `user.Qwen3.5-4B-flm-npu` |
| private | PASS | private | `user.Qwen3.5-4B-llamacpp-vulkan` |
| long-context | PASS | long-context | `user.Qwen3.5-4B-flm-npu` |
| json | PASS | json | `user.Qwen3.5-4B-flm-npu` |

| Engine | Verified build | Bundle downloads | Match |
|---|---|---|---|
| Qwen3.5-4B on llamacpp:vulkan | b12973 | b12973 | yes |
| Qwen4-35B-A3B on llamacpp:vulkan | b12973 | b12973 | yes |

Start it with `bundle/lemond bundle/cache bundle/config --port 13305`. Weights download on first load.

## Engine check matrix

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

## Qwen4-35B-A3B

| check | llamacpp:vulkan | verdict |
|---|---|---|
| chat_basic | PASS 2/2 0.34s | ok |
| stream_matches | PASS 2/2 0.31s | ok |
| tool_call | PASS 2/2 0.92s | ok |
| tool_call_stream | PASS 2/2 0.69s | ok |
| tool_roundtrip | PASS 2/2 1.24s | ok |
| json_object | PASS 2/2 0.46s | ok |
| json_schema | PASS 2/2 2.4s | ok |
| stop_sequence | PASS 2/2 0.29s | ok |
| max_tokens_usage | PASS 2/2 1.07s | ok |
| long_context_8k | PASS 2/2 7.19s | ok |
| long_context_24k | PASS 2/2 22.85s | ok |

Binaries:
- llamacpp:vulkan: `/var/cache/lemonade/bin/llamacpp/vulkan/llama-server`

