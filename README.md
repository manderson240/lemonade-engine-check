# lemonade-engine-check

lemonade-engine-check checks whether a model and engine pair on your own Lemonade server works with
coding agent harnesses, and tells you and your agent which pair to use for each kind of request.

It exists because one Lemonade server runs every engine on one AMD box (llama.cpp on CPU, ROCm,
Vulkan and HRX, Loom, and FastFlowLM on the NPU), so the same checks run on every pair. The
[sweep](results/published/stream-sweep-2026.50.5/report.html) ran them on 15 models through that one
server ([more below](#what-lemonade-makes-possible)).

**The failure.** Another client had loaded Qwen3-0.6B at 8192, and `lemonade launch codex` on it
showed only "stream disconnected". Codex's first request was 8666 tokens, and the server knew why
([Codex run and server log](results/published/launch-codex-qwen3-0.6b-2026.50.5.json)):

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
([control captures](results/published/direct-captures-qwen3-0.6b-2026.50.5.json)). llama-server
direct, the process lemond itself started, returns HTTP 400 with a JSON error body. Through lemond it
is HTTP 200 and one bare `data: {"error":...}` line, with no `event:` line and no top-level `type`, on
Llama-3.2-1B too ([control](results/published/direct-captures-llama-3.2-1b-2026.50.5.json)). So
lemond's streaming layer makes that shape, and Codex, on the same path (server log), showed only a
disconnect. The OpenAI Python SDK does raise the message. My ask: pass the HTTP 400 through, as
llama-server itself does, since nothing has streamed yet. A typed `error` event, as Lemonade's Messages
stream sends, is a second option ([Messages error event](results/published/messages-overflow-qwen3-0.6b-2026.50.5.json)).
The context was a configuration choice (8192 loaded, 8666 sent) and the hidden error is the defect,
so `lemonade launch` should also warn when the loaded context is smaller than the first request.

**The success.** On Qwen3-4B loaded at 32768, a manual `lemonade launch codex` run finished the
same task: 4 shell commands, answered 3, exit 0. On that pair `responses_stream` PASS and
`messages_stream` FAIL. Model and context both changed, so this shows a working pair, not which
change fixed it. Codex sent a `namespace` tool that llama.cpp's server skipped, and the run still
worked ([run](results/published/launch-codex-qwen3-4b-2026.50.5.json)). Replay with `scripts/cold_open.sh --success`.

**What to use.** For a coding agent, my evidence says Qwen4-35B-A3B on llama.cpp Vulkan
([Coding agent evaluation](#coding-agent-evaluation)). Quick start report: [report.md](results/published/try-it-latest/report.md).

[Also caught](#also-caught) · [Reproduce what I found](docs/REPRODUCE.md) · Evidence with no model: `scripts/cold_open.sh`, [report.html](results/published/try-it-latest/report.html) · [Try it](#try-it) · [What Lemonade makes possible](#what-lemonade-makes-possible) ·
[Coding agent evaluation](#coding-agent-evaluation) · [Every modality](#every-modality-on-one-lemonade-server) · [Its own story](#the-app-tells-its-own-story) · [MCP](#mcp-for-coding-agents) · [Limits](#limits) · [Full details](docs/DETAILS.md)

## Also caught

- **Messages stream index gap.** A streamed Messages tool call through lemond starts at block
  index 1, and the official Messages API Python SDK 1.4.0 raises IndexError on it
  ([raw stream and SDK run](results/published/messages-index-qwen3-0.6b-2026.50.5.json)). On
  Qwen3-0.6B the engine sends a thinking block at 0 and the tool at 1, and lemond passes only the tool
  at 1 ([control](results/published/direct-captures-qwen3-0.6b-2026.50.5.json)). On Llama-3.2-1B,
  which sends no thinking, the engine sends the tool at 0 and lemond renumbers it to 1
  ([control](results/published/direct-captures-llama-3.2-1b-2026.50.5.json)). On both controls lemond sends the tool block at index 1, whether or not the engine sent a thinking block first. The sweep shows it is not every model: DeepSeek-Qwen3-8B passes. The
  [sweep](results/published/stream-sweep-2026.50.5.json) shows the same gap on 13 of 15 model and
  engine pairs across 4 engines, including pairs whose Responses stream opened with the function
  call (Llama-3.2-1B, Bonsai-8B, Qwen3-Coder-30B) and qwen3-4b on FastFlowLM, which has no llama.cpp.
  DeepSeek-Qwen3-8B passes. My ask: number content blocks from 0. Open PR
  [lemonade-sdk/lemonade#4334](https://github.com/lemonade-sdk/lemonade/pull/4334) adds thinking
  blocks. By its code it also numbers a tool call with no thinking from 0: [a test I added on its branch](results/published/pr4334-tool-only-test.patch) passes there and fails when the old numbering is put back. That is a code test, not a live server run.
- **Stream checks on 15 pairs.** One model at a time on lemond direct, 8192 requested
  ([sweep JSON](results/published/stream-sweep-2026.50.5.json)): `responses_stream_error` FAIL on 15
  of 15 (the overflow as a bare data line on all 12 llama.cpp pairs, and on Loom and FastFlowLM a
  "not found" error as a bare data line), `messages_stream` FAIL on 14 of 15 (13 the index gap), and
  `responses_stream` PASS on 11 of 15. vLLM did not load (HTTP 500), so 16 models were tried and 15 ran
  ([sweep page](results/published/stream-sweep-2026.50.5/report.html), [image](#what-lemonade-makes-possible)).
- **HRX code fence.** The HRX llama.cpp build hrx-b129 wraps `json_object` replies in a code fence,
  and `enginecheck bisect` pinned it to the engine, not Lemonade ([bisect](results/published/bisect/)).
  A later build, hrx-b148, run directly, returns valid JSON ([hrx-b148](results/published/hrx-b148/)).
  My ask: bump the HRX pin from b129 to b148. That rests on one prompt and 3 runs, and b148 used 337
  completion tokens on each run against 206 to 208 for b129, for a shorter reply.
- **The coding evaluation.** Through Lemonade, a local Qwen4-35B-A3B solved 113 and 112 of 124
  HumanEval+ tasks and the cloud model solved 113 and 112, two runs each, with zero cloud calls
  allowed for the local runs. A paired test finds no difference, so this rules out a large gap, not
  a small one ([Coding agent evaluation](#coding-agent-evaluation)).

## Try it

You need a running Lemonade server and [uv](https://docs.astral.sh/uv/). I have tested it on Linux
only.

```
uv tool install git+https://github.com/manderson240/lemonade-engine-check   # install
enginecheck check                                   # plan: your models and engines, loads nothing
enginecheck check --models qwen3-0.6b --run         # run: check those pairs, write report.html, print the picks
```

![The top of the report: engine cards with the pick and a tie, and the agent strip with the HRX engine failing JSON](docs/img/report.png)

*The report from one run on my machine ([`report.html`](results/published/try-it-latest/report.html)):
one card per engine with the pick for tools, JSON and chat, and which client works on each pair.
The reasons and every check follow below it on the page.*

From a local clone instead:

```
git clone https://github.com/manderson240/lemonade-engine-check && cd lemonade-engine-check
uv run enginecheck check
uv run enginecheck check --models qwen3-0.6b --run
uv run python -m unittest discover -s tests -t .    # the tests, against a fake Lemonade server
```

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
([details](docs/DETAILS.md#check-your-own-models-in-one-command)).

### Two goals

By default `enginecheck check` picks the smallest passing model for speed. Add `--goal capability`
to pick the largest passing model instead, with size standing in for quality. `enginecheck fleet`
takes the same `--goal`, and with `--capability` it ranks by measured solve rates instead of size.
`report.md` and the report page show the ordered rules for every pick, and what would change it.

## What Lemonade makes possible

Everything below ran on one AMD Ryzen AI Max+ 395 (Strix Halo, 128 GB) through one official Lemonade
server, and each item links to the committed evidence.

- **One server, every engine, the same checks.** One Lemonade server loaded Qwen3-4B on llama.cpp
  CPU, ROCm and Vulkan, on Loom and on FastFlowLM on the NPU, and Qwen3-0.6B on llama.cpp HRX, and
  the same suite ran on every pair. The
  [engine grid](results/published/engine-matrix-lemonade-2026.50.5.grid.md) ran the 11 checks that
  existed then, and the [HRX run](results/published/try-it-latest/console.txt) ran the 9 that were
  the default then (18 exist now). The same model passes on one engine and
  fails on another, and because Lemonade reports the engine process behind each model,
  `enginecheck bisect` can tell which layer to fix ([how](docs/DETAILS.md#which-layer-to-fix)).
  For the HRX failure it sent the same request straight to the engine process Lemonade started
  ([console.txt](results/published/bisect/console.txt)):

  ```
  Qwen3-0.6B-HRX on llamacpp-hrx:hrx, json_object:
     engine: fails every time on the engine process Lemonade started, same launch flags
  ```

  [![Engine cards and agent chips for 10 model and engine pairs on Lemonade 2026.50.5](docs/img/matrix.png)](results/published/engine-matrix-lemonade-2026.50.5/report.html)

  *Three models on five engines through one Lemonade 2026.50.5 server, every check on every pair
  ([report page](results/published/engine-matrix-lemonade-2026.50.5/report.html)).*
- **15 models through one server in one sweep.** The stream checks ran on 15
  models across llama.cpp Vulkan, HRX, Loom and FastFlowLM, one at a time on lemond direct.

  [![Agent stream checks across 15 models: Responses stream, Responses errors and Messages stream per model and engine](docs/img/sweep.png)](results/published/stream-sweep-2026.50.5/report.html)

  *Agent stream checks across 15 models on Lemonade 2026.50.5 (rendered from the committed sweep JSON).*
- **Every modality on that same server**, each scored by a program, not a model
  ([table](#every-modality-on-one-lemonade-server)).
- **A pick per kind of request, compiled into Lemonade's router.** Lemonade's own `/routing/validate`
  passed all 9 routes on the server and inside an Embeddable Lemonade bundle
  ([READY-50.5.md](results/published/READY-50.5.md)).
- **The app tells its own story**, gated against its own facts ([how](#the-app-tells-its-own-story)).
- **An MCP server for coding agents** ([how](#mcp-for-coding-agents)).

## Coding agent evaluation

Through Lemonade, a local Qwen4-35B-A3B on llama.cpp Vulkan solved 113 of 124 HumanEval+ tasks in
run 1 and 112 in run 2, and the cloud model `deepseek-v4.1-flash` also solved 113 and 112, after up
to 4 agent steps, graded by EvalPlus. Grades: local [run 1](results/humaneval-eval/B-strong-r1/grade.json)
and [run 2](results/humaneval-eval/B-strong-r2/grade.json), cloud
[run 1](results/humaneval-eval/C-cloud-r1/grade.json) and
[run 2](results/humaneval-eval/C-cloud-r2/grade.json). Matching totals do not mean the same tasks:
each arm solved 5 tasks the other missed in run 1 and 7 in run 2. A paired test finds no
difference (exact McNemar p = 1.00), and the 95% interval on the difference is about 5 points
either way in run 1 and 6 in run 2 ([paired_stats.txt](results/humaneval-eval/paired_stats.txt),
from [paired_stats.py](scripts/paired_stats.py)). So the data rule out a large gap on this
benchmark, not a small one, and one benchmark of 124 tasks says nothing about other coding work.
Run to run, the same arm also moved: local solved 7 tasks in only one of its two runs, cloud 1,
so in these two runs local varied more than cloud. The local arm could not reach the cloud: each
B-strong `meta.json` names the router `user.Qwen4-35B-A3B-llamacpp-vulkan` and sets
`max_cloud_calls: 0`. On the first answer, before any test feedback, local solved 107 and 110 and
cloud 112 and 112. B and C ran on Lemonade 2026.50.3. The evaluation files do not record the
version, so that comes from the run order in [`EVAL.md`](EVAL.md) and the
[limits](docs/DETAILS.md#all-limits). The NPU model alone (A-small) ran later, after the upgrade to
2026.50.5, so comparing it with B or C crosses versions.

The evaluation was pre-registered in [`EVAL.md`](EVAL.md), with dated amendments, one of them
written after B and C had run, and one part of it lost.
Routing the agent through a small NPU model first solved 96 with cloud help and 99 without, against
113 and 112 for Qwen4 alone, at about 63 s per task against 9 s. The agent stopped whenever the small
model passed the visible tests, and too many of those answers failed the hidden ones. All arms,
times and the reason: [Coding agent evaluation in full](docs/DETAILS.md#coding-agent-evaluation).

## Which coding agent will work on which pair

The checker turns its results into a ready or not ready call per agent harness, from the API each
one speaks (Codex `/v1/responses`, Claude Code `/v1/messages`, pi, opencode and Hermes Agent
`/v1/chat/completions`). I committed its calls for three pairs, then ran Codex, pi and opencode on
each pair with the same small shell task:

| Pair | Codex | pi | opencode |
|---|---|---|---|
| Qwen3-4B, llama.cpp Vulkan, ctx 32768 | ready, worked | ready, worked | ready, worked |
| Qwen3-4B, Loom, ctx 32768 | not ready, failed | ready, worked | ready, worked |
| Qwen3-0.6B, llama.cpp Vulkan, ctx 8192 | not ready, failed | not ready, worked | not ready, worked |

On the two pairs tested after I fixed my setup on the first one, 4 of 6 calls held. On Loom, Codex
failed for the reason the checker gave: Loom does not serve the Responses route. On Qwen3-0.6B,
Codex sent a request of 8218 tokens into an 8192 context. The two misses are pi and opencode on Qwen3-0.6B: the
large request check sends about 20k tokens, and on this small task they used at most 1884 and 7513,
so pi fit easily and opencode fit with 679 tokens to spare. Every cell,
its raw output, the server log, the two failed setup attempts and what was not run:
[AGREEMENT.md](results/published/harness-study/AGREEMENT.md).

## Every modality on one Lemonade server

`enginecheck media` checks each kind of model Lemonade serves with a round trip that a program
scores. For image to text, a vision model must say apple for SD-Turbo's apple and must not say apple
for a blank control picture. It never loads an NPU model that is not already loaded. How each check
scores: [details](docs/DETAILS.md#every-modality-how-each-check-scores).

| Modality | Model | Engine (recipe) | Result | Evidence |
|---|---|---|---|---|
| speech | kokoro-v1 speaks, Whisper-Large-v3-Turbo transcribes | whispercpp | PASS, word error rate 0.14 | [console](results/published/media/speech_roundtrip.console.txt), [speech.wav](results/published/media/speech_roundtrip/speech.wav) |
| speech | kokoro-v1 speaks, Moonshine-Medium-Streaming transcribes | moonshine | PASS, word error rate 0.14 | [media.jsonl](results/published/media/speech_roundtrip/media.jsonl) |
| embeddings | nomic-embed-text-v2-moe-GGUF | llamacpp | PASS, paraphrase closer in 4 of 4 sets | [console](results/published/media/embeddings_semantic.console.txt) |
| embeddings | Qwen3-Embedding-0.6B-GGUF and its Q8_0 build | llamacpp | PASS, paraphrase closer in 4 of 4 sets | [media.jsonl](results/published/media/embeddings_semantic/media.jsonl) |
| vision | Qwen3.5-4B-GGUF, Gemma-4-E2B-it-GGUF | llamacpp | PASS, named 3 of 3 colours | [console](results/published/media/vision_describe.console.txt) |
| vision | Qwen3.5-4B-Loom | loom | PASS, named 3 of 3 colours | [media.jsonl](results/published/media/vision_describe/media.jsonl) |
| image generation | SD-Turbo-GGUF | sd-cpp | PASS, asked 512x512, got 512x512 in 5.19 s | [image.png](results/published/media/image_generate/image.png), [console](results/published/media/image_generate.console.txt) |
| image to text | Gemma-4-E2B-it-GGUF | llamacpp | PASS, said "Apple" for the apple and did not say apple for the blank control | [image.png](results/published/media/image_to_text/image.png), [console](results/published/media/image_to_text.console.txt) |
| image to text | Qwen3.5-4B-GGUF (llamacpp), Qwen3.5-4B-Loom (loom) | llamacpp, loom | FAIL, said "Apple" for the apple but also said apple for the blank control | [media.jsonl](results/published/media/image_to_text/media.jsonl) |
| sound generation | ThinkSound-SFX | thinksound | PASS, asked 5 s, got 5.0 s | [audio.wav](results/published/media/audio_generate/audio.wav), [console](results/published/media/audio_generate.console.txt) |
| 3D | TRELLIS-3D | trellis | PASS, 1 mesh in a 4448176 byte GLB | [model.glb](results/published/media/model3d_generate/model.glb), [console](results/published/media/model3d_generate.console.txt) |
| chat, tool calls and agent APIs | Qwen3-4B, and Qwen3-0.6B on HRX | llamacpp (CPU, ROCm, Vulkan), llamacpp-hrx, loom, flm | per check and pair, see the grid | [engine grid](results/published/engine-matrix-lemonade-2026.50.5.grid.md), [report page](results/published/engine-matrix-lemonade-2026.50.5/report.html) |
| decision (classification) | d3-edge-FLM is downloaded | flm | UNKNOWN, not run. No check exists for it yet, and loading it would displace the NPU model another client is using | none |
| reranking | no reranker is downloaded | llamacpp | UNKNOWN, not run | none |

The blank control is what makes the image to text check mean something: two of the three vision
models answered apple for both pictures, and only Gemma-4-E2B-it-GGUF passed.

## The app tells its own story

`enginecheck story results.jsonl` hands the run back to Lemonade. Every pair that passed
`json_schema` writes a headline and a short account of the run from a fact sheet built from the
results. Two deterministic gates read each story: every number must be in the fact sheet, and a
"passed all checks" or "failed" clause must match that pair's results. A rejected story gets one
repair turn.

Qwen3-4B wrote 3 stories on llama.cpp ROCm, Vulkan and CPU, and all 3 passed with no repair turn
([console.txt](results/published/story-qwen3-4b/console.txt)). qwen3.5-4b-FLM on the NPU and
Qwen3-4B-HRX each wrote one that reported its own failed check and passed too
([story-npu](results/published/story-npu/story.md), [story-hrx](results/published/story-hrx/story.md)).
In an earlier run I did not publish, every story said Qwen3-4B-Loom passed all checks when it had
failed three, and that is why the claim gate exists
([more](docs/DETAILS.md#the-app-tells-its-own-story)). The gates check numbers and pass or fail
claims only. They do not check names, versions or adjectives, so the NPU story calls 2026.50.5 the
version of "the testing suite" and a Qwen3-4B story calls an engine "fastest", and both got through.

## MCP for coding agents

`enginecheck mcp` is an MCP server, so a coding agent can ask which local model and engine passed
before it picks one. Its tools are `engine_plan`, `engine_check` and `engine_verdicts`. Each pick
comes with the `base_url`, the model id, and the Lemonade load request that puts that model on
that engine. Add it to any MCP client's `mcp.json`:

```json
{"mcpServers": {"enginecheck": {"command": "uvx", "args": ["--from",
  "git+https://github.com/manderson240/lemonade-engine-check", "enginecheck", "mcp"]}}}
```

The official MCP Python SDK 2.3.0 connected to it and listed its 3 tools
([mcp-sdk-2.3.0.txt](results/published/mcp-sdk-2.3.0.txt)). It follows `LEMONADE_HOST`,
`LEMONADE_PORT` and `LEMONADE_API_KEY` the way Lemonade's own CLI does
([details](docs/DETAILS.md#the-mcp-server-in-detail)).

## Limits

- One machine (Strix Halo), Linux only. Other hardware may differ.
- The server is the official Lemonade release (2026.50.2 to 2026.50.5), and on my shared machine a
  small local memory guard sat in front of it and refused loads when memory was short, and those
  refusals are reported as not measured, never as failures. Each run records its address: the coding
  evaluation and the 2026.50.5 engine matrices record `http://localhost:13315`, which
  [`EVAL.md`](EVAL.md) calls direct to lemond, and the quick start runs, stories and HRX repeats
  record `http://localhost:13305`, where the guard sat.
- The shipped router policy is a demonstration of the mechanism, not my advice for a coding agent.
  It sends tools, JSON and long context to Qwen3.5-4B on the NPU
  ([`fleet/verified-fleet-qwen4.json`](fleet/verified-fleet-qwen4.json),
  [READY-50.5.md](results/published/READY-50.5.md)), which passed the checks for those kinds, but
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
- The checks themselves are not new: see [Related work](docs/DETAILS.md#related-work). Every other
  limit is in [All limits](docs/DETAILS.md#all-limits).

## License

MIT. See `LICENSE`.
