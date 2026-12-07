## Qwen3-0.6B-HRX

| check | llamacpp-hrx:hrx | verdict |
|---|---|---|
| chat_basic | PASS 3/3 0.02s | ok |
| stream_matches | PASS 3/3 0.06s | ok |
| tool_call | PASS 3/3 0.08s | ok |
| tool_call_stream | PASS 3/3 0.08s | ok |
| tool_roundtrip | PASS 3/3 0.36s | ok |
| json_object | FAIL 0/3 0.1s | model_limit |
| json_schema | PASS 3/3 0.61s | ok |
| stop_sequence | PASS 3/3 0.05s | ok |
| max_tokens_usage | PASS 3/3 0.12s | ok |

Binaries:
- llamacpp-hrx:hrx: `/var/cache/lemonade/bin/llamacpp-hrx/hrx/bin/llama-server`

## Qwen3-4B-HRX

| check | llamacpp-hrx:hrx | verdict |
|---|---|---|
| chat_basic | PASS 3/3 0.05s | ok |
| stream_matches | PASS 3/3 0.15s | ok |
| tool_call | PASS 3/3 0.39s | ok |
| tool_call_stream | PASS 3/3 0.38s | ok |
| tool_roundtrip | PASS 3/3 0.91s | ok |
| json_object | FAIL 0/3 0.36s | model_limit |
| json_schema | PASS 3/3 1.36s | ok |
| stop_sequence | PASS 3/3 0.16s | ok |
| max_tokens_usage | PASS 3/3 0.47s | ok |

Binaries:
- llamacpp-hrx:hrx: `/var/cache/lemonade/bin/llamacpp-hrx/hrx/bin/llama-server`
