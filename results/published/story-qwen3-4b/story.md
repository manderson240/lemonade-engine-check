# The engine check, told by the pairs it verified

## Qwen3-4B-GGUF on llamacpp:rocm

ACCEPTED

**Engine Check: 2 Out of 5 Pairs Passed All Checks**

In the engine check for lemonade_version 2026.50.5, five pairs were evaluated. Two pairs passed all checks, while three had issues. The pairs that passed every check were 'Qwen3-4B-GGUF on llamacpp:rocm' and 'Qwen3-4B-GGUF on llamacpp:vulkan'. The other three pairs had failures or errors. The 'Qwen3-4B-GGUF on llamacpp:cpu' pair errored on the 'long_context_24k' check. The 'Qwen3-4B-Loom on loom:hrx' and 'qwen3-4b-FLM on flm:npu' pairs failed multiple checks, including 'json_object', 'json_schema', and 'stop_sequence'. The 'use_for_each_request_kind' section indicates that 'Qwen3-4B-GGUF on llamacpp:vulkan' is the smallest passing model for tools, json, and long checks, while 'Qwen3-4B-Loom on loom:hrx' is the largest passing model for long checks.

## Qwen3-4B-GGUF on llamacpp:vulkan

ACCEPTED

**Engine Check: 5 Pairs Evaluated, 2 Passed All Checks**

In the 2026.50.5 version of lemonade, an engine check was performed on the server http://localhost:13305. The check evaluated 5 pairs, with 2 passing all checks. The pairs that passed every check were 'Qwen3-4B-GGUF on llamacpp:rocm' and 'Qwen3-4B-GGUF on llamacpp:vulkan'. Two pairs had failures: 'Qwen3-4B-Loom on loom:hrx' failed checks for json_object, json_schema, and stop_sequence, while 'qwen3-4b-FLM on flm:npu' failed json_schema and stop_sequence. One pair, 'Qwen3-4B-GGUF on llamacpp:cpu', had an error in long_context_24k but no failures. The use_for_each_request_kind selected 'Qwen3-4B-GGUF on llamacpp:vulkan' as the smallest passing for tools, json, and long checks, with 'Qwen3-4B-Loom on loom:hrx' as the largest passing for long checks.

## Qwen3-4B-GGUF on llamacpp:cpu

ACCEPTED

**Engine Check: 2 Out of 5 Pairs Passed All Checks**

In the engine check for lemonade_version 2026.50.5, five pairs were evaluated. Two pairs passed all checks, while three had issues. The pairs that passed every check were 'Qwen3-4B-GGUF on llamacpp:rocm' and 'Qwen3-4B-GGUF on llamacpp:vulkan'. The other three pairs had failures or errors. 'Qwen3-4B-Loom on loom:hrx' failed three checks, and 'qwen3-4b-FLM on flm:npu' failed two checks. 'Qwen3-4B-GGUF on llamacpp:cpu' had an error but no failures. The check was run on http://localhost:13305 at 2026-12-05T04:20:49. The pairs that passed every check were the most efficient, with 'Qwen3-4B-GGUF on llamacpp:vulkan' being the fastest for tools, JSON, and long context checks.
