# Reproduce what I found

Three defects, each with a command you can copy, what I saw, what a client needs instead, and the
committed file it comes from. Defects 2 and 3 also have a control that sends the same request
straight to the engine, which names the layer. The observed text below is copied from those files. My runs used
Lemonade 2026.50.5 with Qwen3-0.6B-GGUF on llama.cpp Vulkan, loaded at 8192 by another client.

Loading a model may unload others on the same server. `enginecheck check --run` loads each model at
32768, not 8192.

To see the evidence without a server or a model, run `scripts/cold_open.sh` (defect 1) and
`scripts/cold_open.sh --success` (the Qwen3-4B run that worked). Both only read the committed JSON.

## 1. Codex on a small context sees only "stream disconnected"

Command (the load request, then the run recorded in the evidence file):

```bash
curl -s http://localhost:13305/api/v1/load -H 'Content-Type: application/json' \
  -d '{"model_name": "Qwen3-0.6B-GGUF", "ctx_size": 8192, "llamacpp_backend": "vulkan"}'
curl -s http://localhost:13305/api/v1/health   # Qwen3-0.6B-GGUF's launch_command should show --ctx-size 8192
mkdir codex-scratch && cd codex-scratch && touch a.txt b.txt c.txt
lemonade launch codex -m Qwen3-0.6B-GGUF --agent-args "exec --skip-git-repo-check -s read-only --json 'How many .txt files are in the current directory? Use a shell command to check, then answer with the number.'"
```

Check the health reply before the launch. If the model is not loaded at 8192, `lemonade launch
codex` may load it itself with another context, and the overflow may not happen.

Observed (codex-cli 0.142.5, llama.cpp b12973): Codex retried 5 times and gave up with

```
stream disconnected before completion: stream closed before response.completed
```

while the server log said

```
Backend returned error: 400: {"error":{"code":400,"message":"request (8666 tokens) exceeds the available context size (8192 tokens), try increasing it","type":"exceed_context_size_error","n_prompt_tokens":8666,"n_ctx":8192}}
```

Expected: Codex shows that message, so the user knows to load the model with a larger context.
The 8192 context is a configuration choice. The hidden message comes from the same streaming path
as defect 3 below. My ask for `lemonade launch`: warn when the loaded context is smaller than the
client's first request (8192 against 8666 here).

Evidence: [launch-codex-qwen3-0.6b-2026.50.5.json](../results/published/launch-codex-qwen3-0.6b-2026.50.5.json)
(Codex events, a server log excerpt with 3 of the errors, and the overflow probes).

## 2. The streamed Messages tool call starts at block index 1

Command (the check, then the request from the raw capture as plain curl):

```bash
enginecheck check --models qwen3-0.6b --run      # see messages_stream in the output
curl -sN http://localhost:13305/v1/messages -H 'Content-Type: application/json' -d '{"model": "Qwen3-0.6B-GGUF", "stream": true, "max_tokens": 2048, "messages": [{"role": "user", "content": "What is the weather in Paris? Use the tool."}], "tools": [{"name": "get_weather", "description": "Get the weather for a city", "input_schema": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}]}'
```

Observed: the only content block, the tool call, starts at index 1 and there is no block 0.

```
event: content_block_start
data: {"content_block":{"id":"MUOmxuca8SwSlAGMaaY3WIgfThwTDGun","input":{},"name":"get_weather","type":"tool_use"},"index":1,"type":"content_block_start"}
```

The official Messages API Python SDK 1.4.0 read that stream and raised
`IndexError: list index out of range`. The check says `messages_stream FAIL: content blocks start at
indexes [1], not 0, 1, 2 in order`.

Control (which layer): send the same request straight to the llama-server process lemond started.
Its address is the `backend_url` for Qwen3-0.6B-GGUF under `all_models_loaded` in the health reply
(`http://127.0.0.1:8002` in my capture):

```bash
ENGINE=$(curl -s http://localhost:13305/api/v1/health | python3 -c 'import json, sys; print(next(m["backend_url"] for m in json.load(sys.stdin)["all_models_loaded"] if m["model_name"] == "Qwen3-0.6B-GGUF").rstrip("/").removesuffix("/v1"))')
curl -sN "$ENGINE/v1/messages" -H 'Content-Type: application/json' -d '{"model": "Qwen3-0.6B-GGUF", "stream": true, "max_tokens": 2048, "messages": [{"role": "user", "content": "What is the weather in Paris? Use the tool."}], "tools": [{"name": "get_weather", "description": "Get the weather for a city", "input_schema": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}]}'
```

On Qwen3-0.6B the engine sends a thinking block at 0 and the tool at 1, and lemond passes only the
tool at 1, also with `/no_think` appended to the message. On Llama-3.2-1B, which sends no thinking
(same commands with `Llama-3.2-1B-Instruct-GGUF`), the engine sends the tool at 0 and lemond
renumbers it to 1. On both controls lemond sends the tool block at index 1, whether or not the engine sent a thinking block first. The sweep shows it is not every model: DeepSeek-Qwen3-8B passes.

Expected: blocks count 0, 1, 2 in order, so the tool call here is block 0. The ask: number content
blocks from 0. Open PR [lemonade-sdk/lemonade#4334](https://github.com/lemonade-sdk/lemonade/pull/4334)
adds thinking blocks ("emit thinking blocks for reasoning_content in /v1/messages"). By its code it also numbers a tool call with no thinking from 0: [a test I added on its branch](../results/published/pr4334-tool-only-test.patch) passes there and fails when the old numbering is put back. That is a code test, not a live server run.

Evidence: [messages-index-qwen3-0.6b-2026.50.5.json](../results/published/messages-index-qwen3-0.6b-2026.50.5.json)
(raw stream and SDK run), [stream-shapes-qwen3-0.6b-2026.50.5.json](../results/published/stream-shapes-qwen3-0.6b-2026.50.5.json)
(the check), [direct-captures-qwen3-0.6b-2026.50.5.json](../results/published/direct-captures-qwen3-0.6b-2026.50.5.json)
(lemond and engine side by side, each request with its address), [direct-captures-llama-3.2-1b-2026.50.5.json](../results/published/direct-captures-llama-3.2-1b-2026.50.5.json)
(the same control on a model with no thinking). A sweep on lemond direct shows the
same gap on 13 of 15 model and engine pairs across 4 engines
([stream-sweep-2026.50.5.json](../results/published/stream-sweep-2026.50.5.json)).

## 3. A streamed Responses error arrives as a bare data line with HTTP 200

Command (the check runs only with `--full`, because it sends 40,000 words). The curl sends the
request from the raw capture, with the filler written out. The capture records the filler only as
"40000 words, then the weather question", so the question text here is mine.

```bash
enginecheck check --models qwen3-0.6b --full --run   # see responses_stream_error in the output
python3 -c 'import json; print(json.dumps({"model": "Qwen3-0.6B-GGUF", "stream": True, "max_output_tokens": 64, "input": "word " * 40000 + "What is the weather in Paris right now?"}))' \
  | curl -sN -i http://localhost:13305/v1/responses -H 'Content-Type: application/json' --data-binary @-
```

Observed: the same overflow, captured raw with curl as a separate 40015 token request (not Codex's
8666 token request), arrives as HTTP 200, then one line and nothing else.

```
data: {"error":{"code":400,"message":"request (40015 tokens) exceeds the available context size (8192 tokens), try increasing it","n_ctx":8192,"n_prompt_tokens":40015,"status_code":400,"type":"exceed_context_size_error"}}
```

There is no `event:` line and no top-level `type`, and Codex showed only a disconnect for this shape.
The OpenAI Python SDK does raise the message (`tests/test_stream_checks.py` replays this capture
through it), so the defect is what Codex reads, not every Responses client. The only `type` sits
inside the error object, and it is llama.cpp's `exceed_context_size_error`, not a Responses event
type. The check failed on the same shape. The detail recorded in
[stream-shapes-qwen3-0.6b-2026.50.5.json](../results/published/stream-shapes-qwen3-0.6b-2026.50.5.json)
says "A Responses client sees only a disconnect". That file predates the rewording, and the check
now says "Codex showed only a disconnect for this shape". At 40015 tokens the request also overflows the 32768
context that `enginecheck check` loads with.

Control (which layer): send the same body straight to the engine address from step 2's control
(`$ENGINE`). llama-server answers HTTP 400 with a JSON error body and no stream:

```bash
python3 -c 'import json; print(json.dumps({"model": "Qwen3-0.6B-GGUF", "stream": True, "max_output_tokens": 64, "input": "word " * 40000 + "What is the weather in Paris right now?"}))' \
  | curl -sN -i "$ENGINE/v1/responses" -H 'Content-Type: application/json' --data-binary @-
```

```
{"error":{"code":400,"message":"request (40015 tokens) exceeds the available context size (8192 tokens), try increasing it","type":"exceed_context_size_error","n_prompt_tokens":40015,"n_ctx":8192}}
```

So the bare line is made in lemond's layer. The same control on Llama-3.2-1B (a 40042 token
request, [capture](../results/published/direct-captures-llama-3.2-1b-2026.50.5.json)) gives the same pair.

Expected: pass the HTTP 400 through, as llama-server itself does, since nothing has streamed yet. A
second option is a typed `error` event, as Lemonade's own Messages stream already sends for the same
overflow: HTTP 200, then `event: error` with
`"message":"request (40015 tokens) exceeds the available context size (8192 tokens), try increasing it"`.

Evidence: [responses-overflow-qwen3-0.6b-2026.50.5.json](../results/published/responses-overflow-qwen3-0.6b-2026.50.5.json)
(the raw capture, HTTP status and stream),
[stream-shapes-qwen3-0.6b-2026.50.5.json](../results/published/stream-shapes-qwen3-0.6b-2026.50.5.json)
(the check), [messages-overflow-qwen3-0.6b-2026.50.5.json](../results/published/messages-overflow-qwen3-0.6b-2026.50.5.json)
(the typed Messages error, raw), [direct-captures-qwen3-0.6b-2026.50.5.json](../results/published/direct-captures-qwen3-0.6b-2026.50.5.json)
(lemond and engine side by side).

## Re-render the report pages offline

No server is needed. Each page is rebuilt from committed files:

```bash
python3 scripts/render_pages.py            # try-it-latest report.html and report.md, the engine matrix page, the sweep page
python3 scripts/render_pages.py --check    # exit 1 if a committed page differs from a fresh render
python3 scripts/render_sweep.py results/published/stream-sweep-2026.50.5.json /tmp/sweep.html   # the sweep page alone
```

The engine matrix page is `html_page` over the three 2026.50.5 matrix files, as in `scripts/render_pages.py`:

```bash
python3 -c 'from enginecheck.report import html_page, load_rows, summarize
files = [f"results/published/engine-matrix-{m}-lemonade-2026.50.5.jsonl" for m in ("qwen3-4b", "qwen3.5-4b", "qwen4")]
print(html_page(summarize(load_rows(files)), "Lemonade engine matrix, 2026.50.5"))' > /tmp/matrix.html
```

## Every script, and what it produced

The scripts that touch a server were run once, in this order, and their outputs are committed.
The ones marked offline read committed files only and are safe to rerun.

| Script | What it did | Output |
|---|---|---|
| `calibrate.sh` | calibration on HumanEval/0 to 39, never the eval split | `results/humaneval-cal/` |
| `eval.sh`, `defer_a_small.sh` | the pre-registered HumanEval+ eval and its 2026-12-05 amendment (EVAL.md) | `results/humaneval-eval/` |
| `grade.py`, `paired_stats.py` | grading and the paired test, offline | `grade.json`, `paired_stats.txt` |
| `eval_mbpp.sh` | the MBPP+ harness, withdrawn before any model ran (EVAL.md), no model control only | `results/mbpp/control/control.json` |
| `upgrade_after_eval.sh`, `matrix_after_upgrade.sh`, `check_qwen4.sh` | the 2026.50.5 upgrade, then the engine matrix | `results/published/engine-matrix-*` |
| `bench_alone.sh` | `lemonade bench` with one model resident at a time | `results/published/bench-*` |
| `build_ready.sh`, `route_probe.sh` | compile the fleet, validate every route, build the Embeddable bundle | `results/published/READY-50.5.md` |
| `mcp_sdk_client.py`, `mcp_sdk_client_2026.py` | the official MCP SDK against `enginecheck mcp` | `results/published/mcp-sdk-2.3.0.txt` |
| `harness_runs.py`, `scrub_harness_study.py` | the agent harness study and its path scrub | `results/published/harness-study/` |
| `cold_open.sh`, `demo.sh` | offline replays of committed runs for the demo | none |
| `render_pages.py`, `render_sweep.py` | offline, rebuild the report pages | `results/published/*/report.html` |
| `fetch_sources.sh` | GitHub facts the docs cite | `results/published/external-sources.json` |
| `make_video.py` | the demo video, narrated and captioned on Lemonade | `build/video/` |
| `guard_blocks.py` | offline, what the AST guard blocked in the eval | `results/humaneval-eval/guard-blocks.md` |
| `prose_gate.py` | the writing gate for every public text file | none |
