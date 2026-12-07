# lemonade-engine-check: the full details

The [README](../README.md) is the short version. This page holds everything else, moved from it
mostly word for word. Every number names or links a committed file.

- [How Lemonade's design makes this work](#how-lemonades-design-makes-this-work)
- [Check your own models in one command](#check-your-own-models-in-one-command)
- [Agent harness request shapes](#agent-harness-request-shapes)
- [Streamed requests, and one real `lemonade launch codex` run](#streamed-requests-and-one-real-lemonade-launch-codex-run)
- [The MCP server in detail](#the-mcp-server-in-detail)
- [Which layer to fix](#which-layer-to-fix)
- [The app tells its own story](#the-app-tells-its-own-story)
- [Every modality, how each check scores](#every-modality-how-each-check-scores)
- [What I measured on one Strix Halo machine](#what-i-measured-on-one-strix-halo-machine)
- [How it works](#how-it-works)
- [What changed between Lemonade releases](#what-changed-between-lemonade-releases)
- [What the checks found](#what-the-checks-found)
- [What the fleet looks like](#what-the-fleet-looks-like)
- [Coding agent evaluation](#coding-agent-evaluation)
- [Reproduce my published results](#reproduce-my-published-results)
- [How I know the checks can fail](#how-i-know-the-checks-can-fail)
- [All limits](#all-limits)
- [Related work](#related-work)
- [Future work](#future-work)

## What the checker caught, in full

These paragraphs were the opening of the README until 2026-12-07. They moved here unchanged.

**The failure.** Another client had loaded Qwen3-0.6B at 8192, and `lemonade launch codex` on it
showed only "stream disconnected". Codex's first request was 8666 tokens, and the server knew why
([Codex run and server log](../results/published/launch-codex-qwen3-0.6b-2026.50.5.json)):

```
$ scripts/cold_open.sh
replayed from results/published/launch-codex-qwen3-0.6b-2026.50.5.json
Lemonade 2026.50.5  Qwen3-0.6B-GGUF on llamacpp:vulkan  ctx 8192

Codex saw:
  Reconnecting... 5/5 (stream disconnected before completion: stream closed before response.completed)
  stream disconnected before completion: stream closed before response.completed
The server log said:
  HTTP 400: request (8666 tokens) exceeds the available context size (8192 tokens), try increasing it
```

**Where the shape comes from.** I sent the same overflow (a separate 40015 token request) both ways
([control captures](../results/published/direct-captures-qwen3-0.6b-2026.50.5.json)). llama-server
direct, the process lemond itself started, returns HTTP 400 with a JSON error body. Through lemond it
is HTTP 200 and one bare `data: {"error":...}` line, with no `event:` line and no top-level `type`, on
Llama-3.2-1B too ([control](../results/published/direct-captures-llama-3.2-1b-2026.50.5.json)). So
lemond's streaming layer makes that shape, and Codex, on the same path (server log), showed only a
disconnect. The OpenAI Python SDK does raise the message. My ask: pass the HTTP 400 through, as
llama-server itself does, since nothing has streamed yet. A typed `error` event, as Lemonade's Messages
stream sends, is a second option ([Messages error event](../results/published/messages-overflow-qwen3-0.6b-2026.50.5.json)).
The context was a configuration choice (8192 loaded, 8666 sent) and the hidden error is the defect,
so `lemonade launch` should also warn when the loaded context is smaller than the first request.

**The success.** On Qwen3-4B loaded at 32768, a manual `lemonade launch codex` run finished the
same task: 4 shell commands, answered 3, exit 0. On that pair `responses_stream` PASS and
`messages_stream` FAIL. Model and context both changed, so this shows a working pair, not which
change fixed it. Codex sent a `namespace` tool that llama.cpp's server skipped, and the run still
worked ([run](../results/published/launch-codex-qwen3-4b-2026.50.5.json)). Replay with `scripts/cold_open.sh --success`.

**What to use.** For a coding agent, my evidence says Qwen4-35B-A3B on llama.cpp Vulkan
([Coding agent evaluation](#coding-agent-evaluation)). Quick start report: [report.md](../results/published/try-it-latest/report.md).

- **Messages stream index gap.** A streamed Messages tool call through lemond starts at block
  index 1, and the official Messages API Python SDK 1.4.0 raises IndexError on it
  ([raw stream and SDK run](../results/published/messages-index-qwen3-0.6b-2026.50.5.json)). On
  Qwen3-0.6B the engine sends a thinking block at 0 and the tool at 1, and lemond passes only the tool
  at 1 ([control](../results/published/direct-captures-qwen3-0.6b-2026.50.5.json)). On Llama-3.2-1B,
  which sends no thinking, the engine sends the tool at 0 and lemond renumbers it to 1
  ([control](../results/published/direct-captures-llama-3.2-1b-2026.50.5.json)). On both controls lemond sends the tool block at index 1, whether or not the engine sent a thinking block first. The sweep shows it is not every model: DeepSeek-Qwen3-8B passes. The
  [sweep](../results/published/stream-sweep-2026.50.5.json) shows the same gap on 13 of 15 model and
  engine pairs across 4 engines, including pairs whose Responses stream opened with the function
  call (Llama-3.2-1B, Bonsai-8B, Qwen3-Coder-30B) and qwen3-4b on FastFlowLM, which has no llama.cpp.
  DeepSeek-Qwen3-8B passes. My ask: number content blocks from 0. Open PR
  [lemonade-sdk/lemonade#4334](https://github.com/lemonade-sdk/lemonade/pull/4334) adds thinking
  blocks. By its code it also numbers a tool call with no thinking from 0: [a test I added on its branch](../results/published/pr4334-tool-only-test.patch) passes there and fails when the old numbering is put back. That is a code test, not a live server run.
- **Stream checks on 15 pairs.** One model at a time on lemond direct, 8192 requested
  ([sweep JSON](../results/published/stream-sweep-2026.50.5.json)): `responses_stream_error` FAIL on 15
  of 15 (the overflow as a bare data line on all 12 llama.cpp pairs, and on Loom and FastFlowLM a
  "not found" error as a bare data line), `messages_stream` FAIL on 14 of 15 (13 the index gap), and
  `responses_stream` PASS on 11 of 15. vLLM did not load (HTTP 500), so 16 models were tried and 15 ran
  ([sweep page](../results/published/stream-sweep-2026.50.5/report.html), [image](../README.md#what-lemonade-makes-possible)).
- **HRX code fence.** The HRX llama.cpp build hrx-b129 wraps `json_object` replies in a code fence,
  and `enginecheck bisect` pinned it to the engine, not Lemonade ([bisect](../results/published/bisect/)).
  A later build, hrx-b148, run directly, returns valid JSON ([hrx-b148](../results/published/hrx-b148/)).
  My ask: bump the HRX pin from b129 to b148. That rests on one prompt and 3 runs, and b148 used 337
  completion tokens on each run against 206 to 208 for b129, for a shorter reply.
- **The coding evaluation.** Through Lemonade, a local Qwen4-35B-A3B solved 113 and 112 of 124
  HumanEval+ tasks and the cloud model solved 113 and 112, two runs each, with zero cloud calls
  allowed for the local runs. A paired test finds no difference, so this rules out a large gap, not
  a small one ([Coding agent evaluation](#coding-agent-evaluation)).

## Quick start options

### Watch the check in a browser

`enginecheck serve` starts a local web page that shows the same plan as
`enginecheck check`, then runs the checks when you click Run and updates a live
grid as each pair finishes. It binds only 127.0.0.1, checks the Host header, and
uses a per page token to guard the run button. When the run finishes it loads
`enginecheck-out/report.html` so you can read the picks and the full tables
without leaving the page.

```
enginecheck serve
enginecheck serve --port 8765 --max-gb 16
```

The plan comes first because loading models may unload others on the same server. With `--run` it
loads each pair in turn, runs 14 of the 18 agent checks (`--full` adds the other 4, which send long requests), unloads it, and writes `enginecheck-out/report.html`.
`responses_stream` and `messages_stream` run by default. The headline overflow check,
`responses_stream_error`, needs `--full`: `enginecheck check --models qwen3-0.6b --full --run`.
Add `--json` for a script. Four more commands read or extend that run: `enginecheck bisect`,
`enginecheck story`, `enginecheck media` and `enginecheck mcp`
([details](#check-your-own-models-in-one-command)).

### Two goals

By default `enginecheck check` picks the smallest passing model for speed. Add `--goal capability`
to pick the largest passing model instead, with size standing in for quality. `enginecheck fleet`
takes the same `--goal`, and with `--capability` it ranks by measured solve rates instead of size.
`report.md` and the report page show the ordered rules for every pick, and what would change it.

## README limits, in full

- One machine (Strix Halo), Linux only. Other hardware may differ.
- The server is the official Lemonade release (2026.50.2 to 2026.50.5), and on my shared machine a
  small local memory guard sat in front of it and refused loads when memory was short, and those
  refusals are reported as not measured, never as failures. Each run records its address: the coding
  evaluation and the 2026.50.5 engine matrices record `http://localhost:13315`, which
  [`EVAL.md`](../EVAL.md) calls direct to lemond, and the quick start runs, stories and HRX repeats
  record `http://localhost:13305`, where the guard sat.
- The shipped router policy is a demonstration of the mechanism, not my advice for a coding agent.
  It sends tools, JSON and long context to Qwen3.5-4B on the NPU
  ([`fleet/verified-fleet-qwen4.json`](../fleet/verified-fleet-qwen4.json),
  [READY-50.5.md](../results/published/READY-50.5.md)), which passed the checks for those kinds, but
  the evaluation arms that used it lost (64 alone, 96 and 99 as a fleet, against 113 and 112). On this
  evidence a coding agent should send tools to Qwen4-35B-A3B on Vulkan.
- The checks test what the server returns (tool calls, JSON, streaming), not how well the model
  answers. A FAIL means "this model on this engine, as Lemonade serves it".
- The picks come from one run by default, and a gap of a fraction of a second between two engines is
  within noise. Each pick lists the pairs within noise of it. Use `--repeats 3` before trusting a
  timing difference.
- Each published engine and media verdict comes from one or two runs of each check (the 2026.50.5
  engine grid ran each check twice, the HRX fence three times), so it is an observation, not a rate. Only the coding evaluation has a statistical test, and it
  has two runs per arm on one benchmark.
- The checks themselves are not new: see [Related work](#related-work). Every other
  limit is in [All limits](#all-limits).

## How Lemonade's design makes this work

One Lemonade install serves the same model on several engines: llama.cpp on ROCm, Vulkan or CPU,
llama.cpp HRX, FastFlowLM on the NPU, and Loom. On the llama.cpp engines and HRX it loads one GGUF
file, a load request puts the model on the engine I name, and `GET /api/v1/health` reports the
engine process and launch command behind each loaded model. That gives an agent the right model and
engine for each kind of request (I check every pair for tool calls, JSON and chat and hand the agent
the pair that passed, with its load request). It also tells me which layer to fix: with the same
weights file on several engines and the serving process on record, Lemonade's design lets me pin a
failure to the model, to Lemonade or to one engine build. The failures below are that design at
work. The verdicts then compile into Lemonade's own router, which checks and ships them. Everything
here ran on one AMD Ryzen AI Max+ 395 (Strix Halo, 128 GB) with the official Lemonade release.

### Lemonade features this uses

- [`GET /api/v1/models`, `GET /api/v1/system-info`](https://github.com/lemonade-sdk/lemonade/blob/main/docs/api/lemonade.md): downloaded chat models and installed engines (`enginecheck/discover.py`)
- [`POST /api/v1/load`](https://github.com/lemonade-sdk/lemonade/blob/main/docs/api/lemonade.md) with `ctx_size` and `llamacpp_backend`: one model on one chosen engine (`enginecheck/client.py`)
- [`GET /api/v1/health`](https://github.com/lemonade-sdk/lemonade/blob/main/docs/api/lemonade.md), `all_models_loaded[].launch_command` and `backend_url`: the binary, build, device and weights behind every check, and the process `bisect` talks to (`enginecheck/run.py`, `enginecheck/bisect.py`)
- the [`enable_thinking`](https://github.com/lemonade-sdk/lemonade/blob/main/docs/api/openai.md) request extension: thinking off for every check (`enginecheck/checks.py`)
- [`collection.router` with request metadata and `POST /api/v1/routing/validate`](https://github.com/lemonade-sdk/lemonade/blob/main/docs/api/router.md): the fleet and its rule checks (`enginecheck/fleet.py`, `enginecheck/ready.py`)
- [`POST /api/v1/models/register`](https://github.com/lemonade-sdk/lemonade/blob/main/docs/api/lemonade.md) and [a generic cloud provider](https://github.com/lemonade-sdk/lemonade/blob/main/docs/guide/configuration/cloud.md): aliases with no downloads, and the last step up (`enginecheck/ready.py`)
- [Embeddable Lemonade](https://github.com/lemonade-sdk/lemonade/blob/main/docs/embeddable/README.md) and its `backend_versions.json`: the shipped bundle, and whether it pins the builds that were checked (`enginecheck/ready.py`)
- [`lemonade backends install`, `lemonade bench`](https://github.com/lemonade-sdk/lemonade/blob/main/docs/guide/cli.md) and the [`*_bin` build setting](https://github.com/lemonade-sdk/lemonade/blob/main/docs/guide/configuration/README.md) (`scripts/matrix_after_upgrade.sh`, `scripts/bench_alone.sh`)
- [`LEMONADE_HOST`, `LEMONADE_PORT`, `LEMONADE_API_KEY`](https://github.com/lemonade-sdk/lemonade/blob/main/docs/guide/cli.md), read the way Lemonade's CLI reads them (`enginecheck/client.py`)

## Check your own models in one command

You do not need my machine or my models. `enginecheck` asks your Lemonade server which chat models
you have downloaded and which engines are installed, then checks each pair. The plan command only
shows the plan and loads nothing. With `--run` it loads each pair in turn, runs 14 agent checks (tool
calls, streaming tool calls, a tool round trip, JSON, JSON schema, stop sequences, usage, streaming,
plain chat, and five harness request shapes: a system message after the first turn, and a tool
call through the Responses API and through the Messages API, each sent once whole and once
streamed), unloads it. `--full` adds two long context checks, a 21 tool 77.7 KB first request, and
a streamed Responses request past the context that checks the error arrives in a shape Codex can
read. Each of those sends 7k to 40k prompt tokens. Then it writes `report.html`, and prints which model and engine to use for tool
calls, JSON and chat. Add `--json` to get the same verdicts for a script. Loading models may unload
others on the same server, which is why the plan comes first. A load the server refuses with HTTP
503 (busy) is retried twice, 15 seconds apart.

Four more commands. The first two read the results of that run:

```
enginecheck bisect enginecheck-out/results.jsonl   # which layer broke each failed check
enginecheck story enginecheck-out/results.jsonl    # the pairs that passed write the run's story
enginecheck media --out-dir media-out              # speech, embeddings, vision, image, audio, 3D round trips
enginecheck mcp                                    # the same checks as an MCP server
```

A run on my machine ([`try-it-latest/console.txt`](../results/published/try-it-latest/console.txt)):

```
$ enginecheck check --models qwen3-0.6b --run
4 model and engine pairs to check on http://localhost:13305:
   Qwen3-0.6B-GGUF                          llamacpp:cpu
   Qwen3-0.6B-GGUF                          llamacpp:rocm
   Qwen3-0.6B-GGUF                          llamacpp:vulkan
   Qwen3-0.6B-HRX                           llamacpp-hrx:hrx
...
== llamacpp-hrx:hrx  (Qwen3-0.6B-HRX {'ctx_size': 32768})
   json_object        FAIL          0.25s  content is not JSON (Expecting value): '```json\n{\n  "name": "Python", ...
...
Use for each kind of request (smallest that passed; largest that passed):
   tools  Qwen3-0.6B-GGUF on llamacpp:vulkan; the same
   json   Qwen3-0.6B-GGUF on llamacpp:vulkan; the same
   chat   Qwen3-0.6B-GGUF on llamacpp:vulkan; the same
   why: passed 3 of the 3 kinds checked; smallest such model, then the lowest total check time (1.2 s, load time not counted)
   The checks test what the server returns (tool calls, JSON, streaming), not how well the model answers. The first pick is the smallest model that passed, for speed; a coding agent usually wants the largest one that passed. Check your larger models too.

Report: enginecheck-out/report.html   Raw results: enginecheck-out/results.jsonl
```

That console is from the code at the time of the run. The current code, run offline on the same
committed rows, also lists Qwen3-0.6B on llama.cpp ROCm (1.42 s) as within noise of the Vulkan pick
(1.2 s) and words the caveat as two sentences. The `load_first` text in try-it-latest's
`verdicts.json` was reworded after the run (two sentences, same meaning), and the committed
[`report.md`](../results/published/try-it-latest/report.md), `report.html` and the README screenshot
are re-rendered from `results.jsonl` and that file with `python3 scripts/render_pages.py`.

The same recommendation, with the reason, heads `report.md` and `report.html`. Only one model was
checked here, so both picks are the same. With several sizes, the second column names the largest
model that passed, which is usually the one a coding agent wants. The report also marks the HRX
row `fails here, but the same weights file passes on llamacpp:cpu, llamacpp:rocm, llamacpp:vulkan`,
because both model ids load one GGUF file.

With `--json` each pick also carries `base_url`, the model id, the Lemonade load request
(`POST /api/v1/load` with `{"model_name": "Qwen3-0.6B-GGUF", "ctx_size": 32768, "llamacpp_backend": "vulkan"}`)
and why it was chosen. Each kind also has `largest_passing`, in the same shape. `load_first` says to
send the load request once, since without it Lemonade picks its default engine. `engine_verdicts`
returns only the picks, failures and freshness unless asked for `detail`. The MCP tool
`engine_check` takes `full` and `repeats`, and `engine_verdicts` adds `matches_this_server` and
`age_hours`, so an agent can tell when saved verdicts are stale.

In an earlier run ([`try-it-rerun/`](../results/published/try-it-rerun/)) one tool call on CPU got an
HTTP 502 (upstream disconnected). The tool records that as ERROR, not FAIL, and still does not route
tool calls to a pair it could not confirm.

The first time I ran it, the checks took 34 seconds by the row timestamps and showed what one
weights file on many engines is good for. Qwen3-0.6B passed all 9 checks (the default then, 18 exist now) on llama.cpp ROCm, Vulkan
and CPU, and its HRX build returned `json_object` replies wrapped in a code fence. I ran
Qwen3-0.6B-HRX and Qwen3-4B-HRX with 3 repeats each: 3 of 3 failed for both, and the runs above
failed the same way (Lemonade 2026.50.5, backend `hrx-b129`, recorded in every row). Lemonade reports
the engine process it started, so I sent the same request straight to that llama-server and got the
same fence. That pins it to the HRX build Lemonade ran (llama-server 10237), and Lemonade has a
`*_bin` setting to swap a build. A later HRX release, `hrx-b148`, run side by side with b129 on the
same GGUF and device, returns JSON that parses 3 of 3 where b129 fails 3 of 3. I ran b148 directly,
not yet through Lemonade or the other checks. My ask is to bump the HRX pin from b129 to b148, with
that caveat: it rests on one prompt and 3 runs. b148 also used 337 completion tokens on each run
against 206 to 208 for b129, for a shorter reply (38 characters against 50), and I have not looked
into why. Runs: [`try-it-qwen3-0.6b/`](../results/published/try-it-qwen3-0.6b/),
[`try-it-rerun/`](../results/published/try-it-rerun/), [`hrx-repeats/`](../results/published/hrx-repeats/)
and [`hrx-b148/`](../results/published/hrx-b148/).

## Agent harness request shapes

I first read about these shapes in an XDA Developers article. Some requests break a coding agent
harness before the model does any work: a system message after the first
turn, a first request of 21 tools and 77.7 KB, and harnesses that speak only the Responses API or
only the Messages API. Four checks send those shapes, and the large request runs with `--full`
because it takes minutes on CPU. On Lemonade 2026.50.5 with Qwen3-0.6B on
llama.cpp Vulkan, both API tool calls passed and the late system message was accepted. The large
request did not fit the 8192 token context that model happened to be loaded with
([results](../results/published/harness-shapes-qwen3-0.6b-2026.50.5.json)). The server counted it
at 20324 tokens, under the 32768 token context `enginecheck check` loads with. A pass means the server accepts the shape, not
that a model will finish the task.

## Streamed requests, and one real `lemonade launch codex` run

Codex streams every request through the Responses API and Claude Code streams the Messages API.
Two more checks stream a tool call through each and rebuild it the way the client does. The
arguments have to join into one JSON object, the block indexes have to count 0, 1, 2 in order
(the official Messages API SDKs look each block up by its index), and the stream has to end with its
final event. The Responses check passes on the Qwen3-0.6B pair above. The Messages check fails:
Lemonade 2026.50.5 starts the only block, the tool call, at index 1, and the official Messages API
Python SDK (1.4.0) raises IndexError on that stream
([raw stream and SDK run](../results/published/messages-index-qwen3-0.6b-2026.50.5.json)). By its code,
the TypeScript SDK would drop the tool input instead. I have not tested `lemonade launch claude` on
it. My first version of this check passed the same stream, until a review read the SDK source.

Which layer starts at 1? I sent the same request to lemond and straight to the llama-server
process lemond started, at 8192 on Vulkan, for two models. On Qwen3-0.6B
([control](../results/published/direct-captures-qwen3-0.6b-2026.50.5.json)) the engine sends a
thinking block at 0 and the tool at 1, and lemond passes only the tool at 1. On Llama-3.2-1B, which
sends no thinking ([control](../results/published/direct-captures-llama-3.2-1b-2026.50.5.json)), the
engine sends the tool at 0 and lemond renumbers it to 1. With `/no_think` appended, the stream
through lemond is the same on both. On both controls lemond sends the tool block at index 1, whether or not the engine sent a thinking block first. The sweep shows it is not every model: DeepSeek-Qwen3-8B passes.

So it is not one model: a sweep on lemond direct, one model at a time at 8192
([sweep](../results/published/stream-sweep-2026.50.5.json)), shows the same gap on 13 of 15 model
and engine pairs across 4 engines (llama.cpp Vulkan, the HRX llama.cpp build, Loom and FastFlowLM).
That includes Llama-3.2-1B (on Vulkan and HRX), Bonsai-8B and Qwen3-Coder-30B-A3B, whose Responses
stream opened with the function call, and qwen3-4b-FLM on FastFlowLM,
which has no llama.cpp. DeepSeek-Qwen3-8B passes. The TypeScript SDK detail strings in the sweep
JSON predate the check's hedged wording. That part is by code read only, the TypeScript SDK was not
run. llama3.2-1b-FLM fails differently: its stream had
no `tool_use` block. My ask: number content blocks from 0. Open PR
[lemonade-sdk/lemonade#4334](https://github.com/lemonade-sdk/lemonade/pull/4334) adds thinking
blocks ("emit thinking blocks for reasoning_content in /v1/messages", opened 2 December 2026, [source](../results/published/external-sources.json)). By its code it also numbers a tool call with no thinking from 0: [a test I added on its branch](../results/published/pr4334-tool-only-test.patch) passes there and fails when the old numbering is put back. That is a code test, not a live server run.

The same sweep, read row by row:

- `responses_stream_error` fails on all 15 pairs that ran. On the 12 llama.cpp pairs (10 on Vulkan,
  2 on HRX) it is the context overflow as a bare `data:` line. On Loom and FastFlowLM the bare line
  carries a different error: "model 'Qwen3-4B-Loom' was not found" on Loom, and "Not Found" on both
  FastFlowLM models. The Loom body carries `"type": "loom_route_error"`, `"code": "model_not_found"`
  and `"status_code": 404`, and the FastFlowLM body is the string "Not Found". The `responses_stream`
  check on those 3 pairs fails with the same errors. The file does not say why, and I do not guess.
- `responses_stream` passes on 11 of 15. Besides those 3, Qwen3-4B-HRX fails with two output items
  that both have `output_index` None.
- Qwen3.5-4B-FP16-vLLM did not load (HTTP 500), so 16 models were tried and 15 ran.
- Each row records its `recipe` and `ctx_size`. Every row that ran records 8192, except Loom, which
  records `ctx_size` None. The HRX, Loom and FastFlowLM rows record an empty `backend`.

Where these captures ran: both files come from lemond direct on `http://localhost:13315`, with no
memory guard in front. In the control captures every request records its own address, the lemond
one and the engine one (`http://127.0.0.1:8002`, the port in lemond's own launch command for that
process). The sweep records the one `base_url` it used.

A third check, with `--full`,
sends a streamed Responses request larger than the context and asks whether the server says so in
a way Codex can read. An issue opened
[ollama/ollama#20180](https://github.com/ollama/ollama/issues/20180) on 4 December 2026 ([source](../results/published/external-sources.json)) about the
same kind of break, found there one endpoint at a time.

Then I ran `lemonade launch codex` by hand on that pair with a one line task in a scratch folder.
Another client had already loaded Qwen3-0.6B at 8192, so `lemonade launch codex` did not choose that
context (the `note` field in the file says so). Codex retried five times after "stream disconnected
before completion" and gave up. The server log excerpt in the file (3 errors, from Codex's 6
attempts) shows why. Codex's first request was 8666 tokens and the model was loaded with 8192. llama-server answered
HTTP 400 with a clear message. Codex's request went through the same lemond streaming path (server
log), and Codex showed only a disconnect. The control captures show what that path does to the
error: the same overflow, a separate 40015 token curl request, sent straight to the llama-server
process returns HTTP 400 with a JSON error body, and through lemond it is HTTP 200 and one `data:`
line, with no `event:` line and no top-level `type`
([control captures](../results/published/direct-captures-qwen3-0.6b-2026.50.5.json),
[raw capture](../results/published/responses-overflow-qwen3-0.6b-2026.50.5.json)). The same
control on Llama-3.2-1B, a 40042 token request, gives the same pair: engine HTTP 400, lemond HTTP 200
and the bare line ([control](../results/published/direct-captures-llama-3.2-1b-2026.50.5.json)). The OpenAI
Python SDK does raise the message, so this is about Codex, not every Responses client. Lemonade's own
Messages stream sends the same error as a typed `error` event. The first fix I would ask for is to
pass the HTTP 400 through, as llama-server itself does, since nothing has streamed yet. A typed
`error` event like the Messages one is a second option. The new check fails on this pair because of that shape
([check](../results/published/stream-shapes-qwen3-0.6b-2026.50.5.json),
[Codex run and server log](../results/published/launch-codex-qwen3-0.6b-2026.50.5.json)). A larger context
might avoid this overflow for Codex (`enginecheck check` loads every model with 32768). I have not
rerun Qwen3-0.6B at 32768. I did run `lemonade launch codex` on a larger pair, Qwen3-4B loaded at
32768 on llama.cpp Vulkan, with the same task in a scratch folder with three .txt files. Codex ran
4 shell commands, `find . -type f -name '*.txt' | wc -l` and an `ls` count twice each, got 3 each time, answered 3 and exited 0.
The turn used 17854 input tokens
([Codex run and server log](../results/published/launch-codex-qwen3-4b-2026.50.5.json)). Model and
context both changed, so this shows a pair that works, not which change fixed it. The server log
also shows "unsupported Responses tool type 'namespace' skipped": Codex sends a tool type that
llama.cpp's server does not support, and the engine process skips it (the line comes from
`(Process) ... srv server_chat_`, not from Lemonade). The run still worked. The overflow check fails at any
context, because it tests how the error is sent.

Both Codex runs were manual `lemonade launch codex` runs. Only the `checks` field in the Qwen3-4B
file came from enginecheck. The steps for the Qwen3-4B run, from that file:

1. Load Qwen3-4B-GGUF at `ctx_size` 32768 on llama.cpp Vulkan:
   `POST /api/v1/load` with `{"model_name": "Qwen3-4B-GGUF", "ctx_size": 32768, "llamacpp_backend": "vulkan"}`.
2. In a scratch folder with `a.txt`, `b.txt` and `c.txt`, run
   `lemonade launch codex -m Qwen3-4B-GGUF --agent-args "exec --skip-git-repo-check -s read-only --json '<task>'"`,
   where `<task>` is "How many .txt files are in the current directory? Use a shell command to
   check, then answer with the number."

## The MCP server in detail

`enginecheck mcp` is an MCP server, so any MCP client can ask before it picks a local model. Its
tools are `engine_plan`, `engine_check` and `engine_verdicts`. Each pick comes with what an agent
needs to use it: the `base_url`, the model id, and the Lemonade load request that puts that
model on that engine. Failed checks come with their reason.

I tested the server with the official MCP Python SDK as the client. With SDK 2.3.0 it connects both
the old way (2025-11-25) and the 2026-07-28 way with no handshake
([`mcp-sdk-2.3.0.txt`](../results/published/mcp-sdk-2.3.0.txt)). An earlier run negotiated the
protocol, listed the three tools, and ran `engine_check` on Qwen3-0.6B-HRX in 12.8 s
([`mcp-sdk-client.txt`](../results/published/mcp-sdk-client.txt)). It also follows
`LEMONADE_HOST`, `LEMONADE_PORT` and `LEMONADE_API_KEY` the way Lemonade's own CLI does.

It uses only the Python standard library and Lemonade's HTTP API, so it should run wherever
Lemonade and Python 3.12 do. I have run it only on Linux with Lemonade 2026.50.5, and
`.github/workflows/ci.yml` is set up to run its tests on Linux, Windows and macOS (the story, media
and bisect tests on Linux only). I have not run it against Ryzen AI NPU models on Windows (`ryzenai-llm`).

## Which layer to fix

Conformance suites such as conform-bench run the same checks against different serving stacks,
usually with different model builds, so a failure cannot be pinned to the engine, the model or the
chat template. Lemonade loads one GGUF file on llama.cpp CPU, ROCm, Vulkan and HRX, so a check across
those engines is a controlled experiment. For the HRX `json_object` result I changed one layer at a
time:

| layer | how it was held fixed or swapped | result | evidence |
|---|---|---|---|
| model | same GGUF file on llama.cpp CPU, ROCm and Vulkan | passes on all three | [`try-it-latest/console.txt`](../results/published/try-it-latest/console.txt) |
| Lemonade | same request sent to the `llama-server` process Lemonade started, with Lemonade's own flags, skipping lemond | same fence | [`hrx-repeats/direct-llama-server.txt`](../results/published/hrx-repeats/direct-llama-server.txt) |
| engine build | `hrx-b148` beside `hrx-b129`, the build Lemonade ran, same GGUF and device | b148 parses 3 of 3, b129 fails 3 of 3 | [`hrx-b148/result.txt`](../results/published/hrx-b148/result.txt) |
| request contract | `json_schema` against `json_object` on the same b129 build | schema passes, bare `json_object` fails | [`try-it-latest/console.txt`](../results/published/try-it-latest/console.txt) |

So the layer to fix is the b129 HRX build, in how it handles a bare `json_object` request, and b148
parses it. Lemonade's documented health fields make the Lemonade row automatic.
`enginecheck bisect results.jsonl` does it for every failed check: it reads the engine process
Lemonade started from `GET /api/v1/health` (`backend_url` and `launch_command`), runs the check 5
times through Lemonade and 5 times straight against that process, interleaved, and blames a layer
only when both sides are consistent and a check that had passed for that pair (the control) passes
on the process. Mixed results are reported with their rates, not blamed. It never loads over or
unloads a model it did not load. On the HRX failure it says "engine": 5 of 5 failed each way
([`bisect/console.txt`](../results/published/bisect/console.txt)). An independent review caught two
flaws in my first version (it counted a request that never completed against Lemonade, and it judged
on one sample), and I fixed both before this run.

That run had one more flaw in my tool, and it shows Lemonade's `enable_thinking` extension doing
its job. At temperature 0 the fenced reply said 2001 through Lemonade and 1991 direct
([`bisect/bisect.jsonl`](../results/published/bisect/bisect.jsonl)). I asked `llama-server` what it
used for each request (`GET /slots`). The only difference was the generation prompt. Lemonade
renders `enable_thinking: false` into the chat template argument for you, which gives an empty
`<think></think>` block. Raw `llama-server` ignores that field and needs
`chat_template_kwargs: {"enable_thinking": false}` instead, and my `bisect` had sent the Lemonade
field to the raw process. Sent the `llama-server` way, no parameter differed and the reply was the
same, 2001, still fenced
([`slots-diff/slots_diff.txt`](../results/published/slots-diff/slots_diff.txt)). So the engine verdict
holds, and `bisect` now translates the field for the direct side, with a test that fails if it does
not. Rerun after that fix, it still says "engine", 5 of 5 failed each way, and both sides return the
same reply, 2001
([`bisect/after-fix/bisect.jsonl`](../results/published/bisect/after-fix/bisect.jsonl)).
This is the same idea as differential debugging against a reference implementation
([Ekka](https://arxiv.org/abs/2606.04594), 2026, which compares internal states with a reference
framework to find silent numerical errors), applied one level up, to the API contract an agent
depends on, with the other engines on the same file as the reference.

## The app tells its own story

`enginecheck story results.jsonl` hands the run back to Lemonade. Every model and engine pair that
passed `json_schema` is loaded with the options it was checked with and writes a headline and a
short account of the run, in JSON, from a fact sheet built from the results. Two deterministic gates
read each story. Every number in it must be in the fact sheet, and any clause that says a pair
"passed all checks" or "failed" must match that pair's results. A rejected story gets one repair
turn that shows the writer the gate's reasons, and every attempt is kept in `story.json`.

On my machine Qwen3-4B-GGUF wrote the story of its own check on llama.cpp ROCm, Vulkan and CPU, and
all three stories passed both gates with no repair turn
([`console.txt`](../results/published/story-qwen3-4b/console.txt),
[`story.md`](../results/published/story-qwen3-4b/story.md),
[`story.json`](../results/published/story-qwen3-4b/story.json)). The gates check numbers and pass or
fail claims, not every inference: the CPU story also calls the passing pairs "the most efficient",
which no gate checks. In an earlier run I did not publish, every story said Qwen3-4B-Loom passed all
checks when it had failed `json_object`, `json_schema` and `stop_sequence`, and that is why the claim
gate exists.

A writer can be a pair that failed a check, as long as it passed `json_schema`. On the NPU,
qwen3.5-4b-FLM on FastFlowLM wrote the story of a Qwen3.5-4B check that it was part of, including its
own `stop_sequence` failure, and the story passed both gates with no repair turn
([`story.json`](../results/published/story-npu/story.json),
[`story.md`](../results/published/story-npu/story.md)). On llama.cpp HRX, Qwen3-4B-HRX wrote the story of
a 6 pair Qwen3-4B check from Lemonade 2026.50.2
([run](../results/published/qwen3-4b-lemonade-2026.50.2.jsonl)), including its own `json_object`
failure, and that story also passed both gates with no repair turn
([`story.json`](../results/published/story-hrx/story.json),
[`story.md`](../results/published/story-hrx/story.md)).

## Every modality, how each check scores

`enginecheck media` checks each kind of model Lemonade serves with a round trip that a program
scores, not a model. kokoro speaks a sentence and the transcriber must hear it back. An embedding
model must rank the paraphrase above the unrelated sentence in each of 4 fixed sentence sets. A
vision model must name a red, a green and a blue square in turn. SD-Turbo's picture must be the size
I asked for, and a vision model must say apple for SD-Turbo's picture of an apple and must not say
apple for a blank control picture. ThinkSound's audio must last as long as I asked, and TRELLIS must
return a GLB with a mesh in it. It uses models that are already loaded first, tries at most 3 per
check, never loads an NPU model that is not loaded (that would evict the NPU's resident model), and
waits out a passing memory spike from the memory guard instead of failing. My run went one modality
at a time, all through one Lemonade server. The results table is in the
[README](../README.md#what-lemonade-makes-possible).

The blank control is what makes the image to text check mean something: two of the three vision
models answered apple for both pictures, and only Gemma-4-E2B-it-GGUF passed. Several loads waited
20 s for a memory spike to pass, and each row records it. The vision and image to text checks
skipped 11 NPU models that were not loaded and 8 more downloaded models (`--all` tries every one).

## What I measured on one Strix Halo machine

- **Local solved as many tasks as cloud, after up to 4 agent steps.** Through Lemonade, Qwen4-35B-A3B on llama.cpp
  Vulkan solved 113 and 112 of 124 HumanEval+ tasks over two runs, the same as the cloud model I routed
  through Lemonade. On the first try it solved fewer: 107 and 110, against 112 and 112 for cloud.
- **Lemonade shows which engine each model is ready on.** Qwen3-4B passes every agent check I could
  measure on llama.cpp and fails JSON schema and stop checks on FastFlowLM and JSON object, JSON schema and stop checks on Loom, measured through
  Lemonade. Qwen4-35B-A3B on Loom fails the same three checks that it passes on llama.cpp Vulkan and
  ROCm. With the checks, an agent uses the engines that passed.
- **Lemonade's own router can keep it off them.** The checks compile into a `collection.router`
  policy, Lemonade's `/routing/validate` confirms every rule, and an Embeddable Lemonade ships it.
- **Honest negative, pre-registered:** routing the agent through a small NPU model first lost. The
  fleet solved 96 of 124 with cloud help and 99 without, against 113 and 112 for Qwen4 alone, at about
  63 s per task against 9 s. My own pre-registered condition (fleet solves at least as many as
  Qwen4 alone) failed. The cause is the escalation gate: when the small model passed the visible
  tests, the agent stopped, and 12 and 16 of those answers then failed the hidden tests.

## How it works

An agent needs tool calls, JSON output, stop sequences and long context to work. Lemonade's choice
of engines means I can find, on my own machine, the engine that does all of that for each model,
and act on the result with Lemonade's own features:

```
engine checks ──> collection.router ──> /routing/validate ──> Embeddable Lemonade bundle
(18 behaviours,     (compiled from        (Lemonade's own        (registered with no downloads,
 every engine)       what passed)          router checks          routes checked again inside)
                                           every route)
```

1. **Check** every model on every engine with 18 agent behaviour checks (14 by default, plus 4 long
   request checks with `--full`). A route needs every repeat of its checks to PASS. One FAIL or
   ERROR keeps an engine off that route.
2. **Compile** the engines that passed into a Lemonade `collection.router` policy. After repeated tool
   errors a request steps up to a stronger local model, and only then to the cloud. Requests marked
   private never leave the machine.
3. **Verify** every rule with Lemonade's routing engine, before the bundle is built and again inside it.
4. **Ship** an Embeddable Lemonade that only routes to engines that passed, with no API key on disk.

It works for any model Lemonade can serve, including one released today.

## What changed between Lemonade releases

I ran the same checks on 2026.50.3 and again after upgrading to 2026.50.5, then a third time on 50.5
with llama.cpp b13002 instead of the pinned b12973 (switched with Lemonade's own `*_bin` setting and
confirmed by each engine's `version.txt` and the build recorded in every row).
`python -m enginecheck.compare` lists every cell whose verdict changed and what changed underneath it.

| Comparison | Measured on both sides, unchanged | Changed | Measured on neither side | Only in the newer run | Only in the older run |
|---|---|---|---|---|---|
| 2026.50.3 to 2026.50.5 | 87 | 0 | 1 | 22 (Qwen4 on ROCm and Loom) | 22 (Qwen3-0.6B, not rerun) |
| 50.5 pinned b12973 to llama.cpp b13002 | 65 | 0 | 1 | 0 | 44 (Loom and FastFlowLM, not llama.cpp) |

Nothing changed, in either direction. The llama.cpp (b12973) and Loom (v0.3.0) builds were the same
in both releases. The 50.3 rows do not record the FastFlowLM build, so that one is unknown. The cell
measured on neither side is Qwen3-4B `long_context_24k` on llama.cpp CPU, which timed out every time.
On 50.3 some FastFlowLM requests were refused by the memory guard (HTTP 503, `admission_refused`)
and were measured in a rerun ([rerun](../results/published/engine-matrix-lemonade-2026.50.3-direct-rerun.jsonl)).
Refused rows count as not measured and do not hide the measured ones. An independent audit caught
that the first version of this comparison counted those cells as unmeasured, and `compare` now
handles it, with a test. Details:
[`compare-2026.50.3-to-50.5.md`](../results/published/compare-2026.50.3-to-50.5.md) and
[`compare-50.5-to-llamacpp-b13002.md`](../results/published/compare-50.5-to-llamacpp-b13002.md).

Lemonade's own `lemonade bench` (coding scenarios, 1 warmup and 3 runs, median request time) on
Qwen4-35B-A3B:

| Engine | code-short | code-explain | code-debug |
|---|---|---|---|
| llama.cpp Vulkan b12973 | 1.31 s | 2.55 s | 2.09 s |
| llama.cpp Vulkan b13002 | 1.31 s | 2.56 s | 2.13 s |
| llama.cpp ROCm b12973 | 1.44 s | 2.99 s | 2.47 s |
| llama.cpp ROCm b13002 | 1.52 s | 3.11 s | 2.43 s |
| Loom v0.3.0 | 11.39 s | 10.53 s | 10.11 s |

b13002 moved each median by 6% or less here (one bench run each, median of 3 requests). The first Loom run may have shared the machine with the
GGUF model, so I reran bench with every other model unloaded first (`scripts/bench_alone.sh`):

| Engine, nothing else loaded | code-short | code-explain | code-debug |
|---|---|---|---|
| llama.cpp Vulkan b12973 | 1.33 s | 4.33 s | 2.64 s |
| Loom v0.3.0 | 9.53 s | 10.74 s | 10.52 s |

Alone, Loom was 16% faster on code-short than in the first run and within about 4% on the other two, so
sharing explains little of it. On these short coding requests it was 2.5 to 8.7 times slower than
llama.cpp Vulkan on this machine: 2.5 to 7.2 times within the alone run and 4.1 to 8.7 times within
the first run. The low end is code-explain, where Vulkan's own time varied between runs (2.55 s and
4.33 s). Three limits on that: Loom uses its own weights (`loom-fun/Qwen-Qwen4-35B-A3B-loom` against
unsloth UD-Q4_K_XL), bench reports no time to first token for Loom, and the shared machine moves
single numbers. Bench's peak memory figure is for the whole machine, not the model, so it says
nothing about what was loaded. The speed picture also depends on the request: in the check matrix
Loom answered the long context checks faster than llama.cpp (8k: 2.9 s against 6.8 s on Vulkan).
Raw files: `results/published/bench-qwen4-*.json`.

## What the checks found

From [`engine-matrix-lemonade-2026.50.5.grid.md`](../results/published/engine-matrix-lemonade-2026.50.5.grid.md)
(Lemonade 2026.50.5. On every cell both releases measured, 50.3 gave the same verdict). Each check
runs twice. A timeout is ERROR, meaning "not measured", never a failure.

| Model | Engine | Failed checks |
|---|---|---|
| Qwen3-4B | llama.cpp Vulkan, ROCm | none |
| Qwen3-4B | llama.cpp CPU | none (`long_context_24k` timed out, not measured) |
| Qwen3-4B | FastFlowLM (NPU) | `json_schema` (broken JSON), `stop_sequence` (ran past the stop string) |
| Qwen3-4B | Loom | `json_object` (JSON wrapped in a code fence), `json_schema`, `stop_sequence` |
| Qwen3.5-4B | llama.cpp Vulkan | none |
| Qwen3.5-4B | FastFlowLM (NPU) | `stop_sequence` |
| Qwen4-35B-A3B | llama.cpp Vulkan, ROCm | none (22/22 each) |
| Qwen4-35B-A3B | Loom | `json_object` (code fence), `json_schema` (answered in prose), `stop_sequence` |

[![Engine cards and the agent strip for the 10 model and engine pairs of the 2026.50.5 matrix](img/matrix.png)](../results/published/engine-matrix-lemonade-2026.50.5/report.html)

*The same matrix as a report page ([`report.html`](../results/published/engine-matrix-lemonade-2026.50.5/report.html)), rendered offline from the three committed results files.*

The same model passes on one engine and fails on another, and Lemonade's router can use that
evidence before it sends an agent anywhere.

## What the fleet looks like

Compiled from the checks plus a 40 task calibration on HumanEval
([`fleet/verified-fleet-qwen4.json`](../fleet/verified-fleet-qwen4.json), routes in
[`fleet/route-probe-2026-12-04.txt`](../fleet/route-probe-2026-12-04.txt)):

| Request | Goes to |
|---|---|
| plain chat | Qwen3.5-4B on Vulkan |
| tools, JSON, long context | Qwen3.5-4B on the NPU |
| after a tool error | Qwen4-35B-A3B on Vulkan |
| after 3 tool errors | cloud (`ollama.deepseek-v4.1-flash:cloud`) |
| marked `consent=denied` | always local |

This is the policy that the coding agent evaluation then measured, and it lost to Qwen4 alone (see
[Coding agent evaluation](#coding-agent-evaluation)). I have not recompiled it since, so the shipped
bundle still sends tools, JSON and long context to Qwen3.5-4B on the NPU. Treat it as a demonstration
of the mechanism. For a coding agent, the evidence here favours sending tools to Qwen4-35B-A3B on
Vulkan.

Calibration on HumanEval tasks 0 to 39:

| Model | Solved | Seconds per task | Joules per solved task |
|---|---|---|---|
| Qwen4-35B-A3B, Vulkan | 37/40 | 4.6 | 663 |
| Qwen3.5-4B, Vulkan | 36/40 | 5.5 | 727 |
| Qwen3.5-4B, NPU | 29/40 | 93.5 | 14,972 |

Every arm drew 116 to 139 W on average, so energy here tracks run time. I make no NPU efficiency
claim from these numbers.

## Coding agent evaluation

The pre-registered evaluation is in [`EVAL.md`](../EVAL.md). It was written before the runs, and its
amendments are dated. HumanEval+ tasks 40 to 163 (124 tasks), graded by EvalPlus. Through Lemonade,
the local Qwen4-35B-A3B solved as many tasks as the cloud model on the final answer: 113 and 112 for both, over two
runs each. On the first answer, before any test feedback, local solved 107 and 110 and cloud 112 and
112. The local arm could not call the cloud: each B-strong `meta.json` names the router
`user.Qwen4-35B-A3B-llamacpp-vulkan` and sets `max_cloud_calls: 0`. The per task `cloud_calls`
counter in `runs.jsonl` is not that proof, because it reads 0 for every direct arm, the cloud arm
included (EVAL.md, clarification of 2026-12-04).

Every request from this agent carries a tool, so the fleet's first step always takes its tool route,
which is Qwen3.5-4B on the NPU (see [All limits](#all-limits)). The fleet arms measure that choice.

| Arm | Every request goes to | First answer (plus tests) | Final answer (plus tests) |
|---|---|---|---|
| A-small (1 run) | Qwen3.5-4B on the NPU | 46 | 64 |
| B-strong | Qwen4-35B-A3B on Vulkan | 107, 110 | 113, 112 |
| C-cloud | `ollama.deepseek-v4.1-flash:cloud` | 112, 112 | 113, 112 |
| D-fleet (1 run) | the verified fleet, 2 cloud calls allowed | 51 | 96 |
| E-local-fleet (1 run) | the verified fleet, no cloud | 46 | 99 |

Two runs per arm except A-small, D and E, out of 124. Mean time per task: B 8.8 and 9.6 s, D 62.3 s,
E 64.6 s, A-small 123.5 s. D used 3 cloud calls in total and never more than 1 per task. E and
A-small used none. A-small ran after the engine matrix (EVAL.md amendment 2026-12-05), with the same
settings as the other arms. Files: `results/humaneval-eval/<arm>/grade.json`.

Why the fleet lost: the agent only escalates when the visible tests fail. In E, 61 tasks never left
the NPU model, all 61 passed the visible tests, and 16 of them failed the hidden plus tests (D: 60
tasks, 12 failed). The 63 tasks that escalated to Qwen4 passed 54. Visible tests are too weak a gate
to decide that a small model's answer is good enough. That is the next thing to fix in my agent, and
Lemonade's router already does its part.

A-small, the NPU model with no escalation at all, shows both halves of this. It passed the visible
tests on 92 tasks and 28 of those failed the hidden tests. On the 32 tasks where it never passed the
visible tests, the hidden tests passed on none, so the visible tests do catch real failures. The
fleet's escalation turned A-small's 64 into E's 99: escalation works when it is triggered, the gate
just triggers it too rarely.

## Reproduce my published results

To check your own models, use `enginecheck check` from the [README](../README.md#try-it). These
commands rebuild the tables and the router bundle published here.

```bash
uv sync --extra agent --extra bench
# the evaluation numbers were measured with amd-gaia 0.27.1. For an exact rerun:
# uv pip install amd-gaia==0.27.1

# 1. check engines (targets/*.json lists model + backend pairs)
uv run python -m enginecheck.run targets/qwen3.5-4b.json --server http://localhost:13305 --out results/mine.jsonl

# 2. readable report
uv run python -m enginecheck.report results/mine.jsonl --outdir report

# 3. compile, verify routes, build the embeddable bundle
uv run python -m enginecheck.ready results/mine.jsonl --embeddable path/to/lemonade-embeddable-2026.50.5-ubuntu-x64 \
  --cloud ollama.deepseek-v4.1-flash:cloud --cloud-url http://127.0.0.1:11434/v1 \
  --capability fleet/capability-humaneval-cal.json
```

`scripts/build_ready.sh` is the exact command behind the bundle in this repo.

To check a llama.cpp build other than the one Lemonade pins, use Lemonade's own setting, then switch
back: `lemonade config set llamacpp.vulkan_bin=b13002` and later `llamacpp.vulkan_bin=builtin`
(`scripts/matrix_after_upgrade.sh` does this for Vulkan, ROCm and CPU).

`scripts/build_ready.sh` writes a `READY.md` and the bundle into its output folder (by default
`build/ready-50.5/`, which is not committed). The copy from my run is
[`results/published/READY-50.5.md`](../results/published/READY-50.5.md). It lists every route, the
rule Lemonade matched for it, and whether the bundle pins the same engine builds that were checked.
Start the bundle with `<out>/bundle/lemond <out>/bundle/cache <out>/bundle/config --port 13305`.
No API key is written into the bundle.

## How I know the checks can fail

- `tests/test_checks_can_fail.py`, `tests/test_harness_checks.py` and `tests/test_stream_checks.py`
  run 17 of the 18 checks against a fake server with a planted fault. Each must FAIL. `long_context_24k` shares its code with `long_context_8k` and is not planted
  separately.
- `scripts/route_probe.sh` and `enginecheck.ready` send one request per rule to
  `POST /api/v1/routing/validate` and require the exact rule and model.

## All limits

- `enginecheck check` and `enginecheck mcp` are tested on Linux only. They trust Lemonade's model
  labels: a model without the `chat` label, an unknown size, or an engine whose `state` is not
  `installed` is skipped (`--verbose` says why). The MCP server answers nothing else while
  `engine_check` runs, so a client with a short timeout may give up on a long check. A load refused
  with 503 adds up to 30 s per pair.
- The picks come from one run. `enginecheck check` runs each check once by default, it does not
  count load time, and a gap of a fraction of a second between two engines is within noise. The
  pick still takes the faster one, so each pick lists in `within_noise_of` every other pair of the
  same size that passed as many kinds within 1 s of it. Any of those is as good on this evidence.
  Use `--repeats 3` before trusting a timing difference.
- Lemonade's docs say the `chat` label is what makes a model a chat model, and that `vision` is a
  trait of one. FastFlowLM's OCR and vision models such as `minicpm-ocr-1.0-FLM` and
  `qwen3vl-it-4b-FLM` carry `chat`, so I plan them like any other chat model. No label marks a model
  as OCR only, so their check results are what tell you they do not answer text requests well.
- When `bisect` loads a model, it compares the `recipe_options` that `/api/v1/health` reports with
  the load options that failed and blames nothing on a mismatch. An option health does not report
  is not compared. Lemonade documents that a load with different options reloads the model, and I
  measured it on 2026.50.5 ([reload_probe.json](../results/published/reload-probe/reload_probe.json)):
  loading Qwen3-0.6B-GGUF again with a new context size and backend started a new process with the
  new options, and loading it again with the same options kept that process. `bisect` never loads
  over a model that is already loaded.
- The server is the official Lemonade release. On my shared machine a small local memory guard sat
  in front of it and refused loads when memory was short (HTTP 503 `admission_refused`). Those
  refusals are reported as not measured, never as failures. Each run records the address it used.
  The coding evaluation and the 2026.50.5 engine matrices record `http://localhost:13315` in their
  `meta.json`, and EVAL.md says the evaluation ran direct to lemond. The refusals in the 2026.50.3
  matrix came from the guard. The quick start runs, the stories and the HRX
  repeats record `http://localhost:13305`, where the guard sat. The HRX fence also shows up against
  that build's llama-server directly, and the b148 comparison ran the same way: no guard and no
  Lemonade in between. The control captures and the stream sweep hit lemond direct on
  `http://localhost:13315` with no guard, and every request in the control captures records its
  address ([control captures](../results/published/direct-captures-qwen3-0.6b-2026.50.5.json),
  [sweep](../results/published/stream-sweep-2026.50.5.json)).
- One machine. Other hardware may differ. The evaluation files do not record the Lemonade version.
  B and C ran on 2026.50.3, before `scripts/upgrade_after_eval.sh`, which waits for the evaluation
  to finish.
- The "8k" and "24k" context checks actually send about 6.7k and 20k tokens.
- Every check runs through Lemonade, so a FAIL means "this model on this engine, as Lemonade
  serves it". `enginecheck bisect` separates the engine from Lemonade, and so far I have run it on
  the HRX failure only. Before filing an engine bug I repeat it against the engine directly.
- Routing is per kind of request. Each route goes to an engine that passed the checks for that
  kind, not every check: the tool route uses Qwen3.5-4B on FastFlowLM, which passes the tool checks
  and fails `stop_sequence`, and no stop requests go there.
- The shipped policy sends tools, JSON and long context to Qwen3.5-4B on the NPU. That passed the
  checks for those kinds, but in the coding agent evaluation the arms that used it (A-small 64,
  D 96, E 99) lost to Qwen4-35B-A3B alone (113, 112). The bundle shows the mechanism. It is not the
  policy I would give a coding agent today.
- FastFlowLM `json_schema` (Qwen3-4B on 2026.50.5) ran about 107 s against a 2048 token limit, so it
  may have hit the limit rather than broken the schema. The check does not yet record
  `finish_reason`.
- My agent resends a tool call whose arguments are not valid JSON. On HumanEval/130 (B-strong run 2)
  llama-server answered that history with HTTP 500 on steps 1 to 3, and my `server_errors` counter
  missed it. The task still counts as attempted. Across the seven graded runs this hit 3 tasks
  (B run 2: HumanEval/130, D: /132 and /162, none in A-small). The fix is `--repair-replay` (replays
  the cut-off arguments as `{}`), tested in `tests/test_agent_loop.py`. It is off in every
  pre-registered arm, and any run with it on records `repair_replay: true` in its `meta.json`.
- The agent's code guard has false positives, measured two ways (pre-registered in EVAL.md). On the
  164 HumanEval reference solutions it blocks 3 (1.8%: `random` in /39, `eval` in /160, `hashlib`
  in /162, `results/humaneval/control/control.json`). In the eval itself
  (`results/humaneval-eval/guard-blocks.md`, from `scripts/guard_blocks.py`), most blocks are code
  that does not parse at all (98 of A-small's 103), which would fail anyway. The rest are policy
  blocks of `eval`, `hashlib`, `struct` or `doctest`, and every one of those blocked on the first step
  (15 of 15 across the 7 runs) was code that passed the hidden tests. Four times the agent never
  recovered: B run 1 lost /160, and D, E and A-small each lost /162. So the guard cost 4 tasks
  across 7 runs, all on the two tasks whose own reference solution needs a blocked call.
- The agent's code guard and sandbox stop accidents, not attackers. An independent audit found a
  guard escape and the sandbox has no filesystem isolation.
- The fleet's first pick uses a size tiebreak, and the step model was chosen on a one task
  difference in calibration.
- The routing ladder is close to the one in the SWARM-LLM paper (2026). The new part here is
  compiling it from engine evidence and verifying it inside Lemonade, not the ladder itself.

## Related work

Checking an OpenAI compatible server for tool calls and structured output is not new.
[conform-bench](https://github.com/JBurrell999/conform-bench) (October 2026) runs the same battery
against vLLM, SGLang, llama.cpp and Ollama and publishes a matrix.
[llm-compat](https://github.com/Cog241/llm-compat) tests API compatibility across providers, and a
[DEV post](https://dev.to/seven7763/openai-compatible-is-a-spectrum-not-a-boolean-heres-an-11-check-conformance-suite-2mhj)
(September 2026) describes an 11 check conformance suite. Ollama's
[issue 20180](https://github.com/ollama/ollama/issues/20180) and draft
[PR 20183](https://github.com/ollama/ollama/pull/20183) (December 2026) replay scripted model
output through Ollama's own Chat Completions, Responses and Messages code, streamed and not. That
tests one server's conversion code from the inside. enginecheck sends real requests to a running
Lemonade server, on every engine it can load, so the two find different things. Lemonade's CI test `test/server_llm.py`
checks tool calls and stop per backend on AMD's machines. PXD2's Test My Stand, `swarmmind doctor`
and the `pts/lemonade` benchmark check a setup or measure speed. The Lemonade Python SDK reads
declared capabilities. What I did not find (searched 2026-12-05): a tool that checks every engine
Lemonade can load on the user's own machine with the same weights file, pins each engine through
the load request, hands a coding agent the result over MCP, and compiles it into Lemonade's own
router policy verified by AMD's validator. The checks are the means. The new part is that path.

## Future work

- A CPU tier, so the fleet uses the NPU, iGPU and CPU at once.
- Remote OpenAI compatible tiers (vLLM or TPU VMs) through Lemonade's generic cloud providers.
- Routing on embeddings and on live resource use.
