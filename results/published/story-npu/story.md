# The engine check, told by the pairs it verified

## qwen3.5-4b-FLM on flm:npu

ACCEPTED

**Qwen3.5-4B-GGUF on llamacpp:vulkan passes all checks; qwen3.5-4b-FLM fails stop_sequence**

An engine check ran at http://localhost:13305 on December 5, 2026, using version 2026.50.5 of the testing suite. The system evaluated two model-engine pairs across eleven checks per pair.

The first configuration, Qwen3.5-4B-GGUF running on llamacpp:vulkan with a context size of 32768, passed every check without failure or error conditions.

The second configuration, qwen3.5-4b-FLM running on flm:npu with a context size of 32768, failed the stop_sequence check. The failure detail indicates that generation output continued past the intended stop string ('1\n2\n...\nDONE'). All other checks for this pair passed.

No models were unable to load during this run.
