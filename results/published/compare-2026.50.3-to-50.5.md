Unchanged cells: 87. Changed: 0. Measured on one side only: 0. Measured on neither side: 1. Only in the new run: 22. Only in the old run: 22.


New coverage:

- Qwen4-35B-A3B on llamacpp:rocm: `chat_basic` PASS
- Qwen4-35B-A3B on loom:hrx: `chat_basic` PASS
- Qwen4-35B-A3B on llamacpp:rocm: `stream_matches` PASS
- Qwen4-35B-A3B on loom:hrx: `stream_matches` PASS
- Qwen4-35B-A3B on llamacpp:rocm: `tool_call` PASS
- Qwen4-35B-A3B on loom:hrx: `tool_call` PASS
- Qwen4-35B-A3B on llamacpp:rocm: `tool_call_stream` PASS
- Qwen4-35B-A3B on loom:hrx: `tool_call_stream` PASS
- Qwen4-35B-A3B on llamacpp:rocm: `tool_roundtrip` PASS
- Qwen4-35B-A3B on loom:hrx: `tool_roundtrip` PASS
- Qwen4-35B-A3B on llamacpp:rocm: `json_object` PASS
- Qwen4-35B-A3B on loom:hrx: `json_object` FAIL
- Qwen4-35B-A3B on llamacpp:rocm: `json_schema` PASS
- Qwen4-35B-A3B on loom:hrx: `json_schema` FAIL
- Qwen4-35B-A3B on llamacpp:rocm: `stop_sequence` PASS
- Qwen4-35B-A3B on loom:hrx: `stop_sequence` FAIL
- Qwen4-35B-A3B on llamacpp:rocm: `max_tokens_usage` PASS
- Qwen4-35B-A3B on loom:hrx: `max_tokens_usage` PASS
- Qwen4-35B-A3B on llamacpp:rocm: `long_context_8k` PASS
- Qwen4-35B-A3B on loom:hrx: `long_context_8k` PASS
- Qwen4-35B-A3B on llamacpp:rocm: `long_context_24k` PASS
- Qwen4-35B-A3B on loom:hrx: `long_context_24k` PASS

Measured on neither side:

- Qwen3-4B on llamacpp:cpu: `long_context_24k` not measured

Only in the old run:

- Qwen3-0.6B on llamacpp:vulkan: `chat_basic` PASS
- Qwen3-0.6B on llamacpp:cpu: `chat_basic` PASS
- Qwen3-0.6B on llamacpp:vulkan: `stream_matches` PASS
- Qwen3-0.6B on llamacpp:cpu: `stream_matches` PASS
- Qwen3-0.6B on llamacpp:vulkan: `tool_call` PASS
- Qwen3-0.6B on llamacpp:cpu: `tool_call` PASS
- Qwen3-0.6B on llamacpp:vulkan: `tool_call_stream` PASS
- Qwen3-0.6B on llamacpp:cpu: `tool_call_stream` PASS
- Qwen3-0.6B on llamacpp:vulkan: `tool_roundtrip` PASS
- Qwen3-0.6B on llamacpp:cpu: `tool_roundtrip` PASS
- Qwen3-0.6B on llamacpp:vulkan: `json_object` PASS
- Qwen3-0.6B on llamacpp:cpu: `json_object` PASS
- Qwen3-0.6B on llamacpp:vulkan: `json_schema` PASS
- Qwen3-0.6B on llamacpp:cpu: `json_schema` PASS
- Qwen3-0.6B on llamacpp:vulkan: `stop_sequence` PASS
- Qwen3-0.6B on llamacpp:cpu: `stop_sequence` PASS
- Qwen3-0.6B on llamacpp:vulkan: `max_tokens_usage` PASS
- Qwen3-0.6B on llamacpp:cpu: `max_tokens_usage` PASS
- Qwen3-0.6B on llamacpp:vulkan: `long_context_8k` PASS
- Qwen3-0.6B on llamacpp:cpu: `long_context_8k` PASS
- Qwen3-0.6B on llamacpp:vulkan: `long_context_24k` PASS
- Qwen3-0.6B on llamacpp:cpu: `long_context_24k` PASS
