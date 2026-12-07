# lemonade-engine-check

lemonade-engine-check checks whether a model and engine pair on your own Lemonade server works with
coding agent harnesses, and tells you and your agent which pair to use for each kind of request.

It exists because one Lemonade server runs every engine on one AMD box (llama.cpp on CPU, ROCm,
Vulkan and HRX, Loom, and FastFlowLM on the NPU), so the same checks run on every pair.

![The report: one card per engine with the pick for tools, JSON and chat, and which coding agent works on each pair](docs/img/report.png)

*The report from one run on my machine ([`report.html`](results/published/try-it-latest/report.html)):
one card per engine with the pick for tools, JSON and chat, and which client works on each pair.*

Demo video, 3 minutes 47 seconds: [docs/demo.mp4](https://github.com/manderson240/lemonade-engine-check/raw/main/docs/demo.mp4), with captions in
[docs/demo.srt](docs/demo.srt). The voice, art and captions were made on the same Lemonade server it tests.

## Try it

You need a running Lemonade server and [uv](https://docs.astral.sh/uv/). I have tested it on Linux
only. If your shell then cannot find `enginecheck`, run `uv tool update-shell` and open a new shell.

```
uv tool install git+https://github.com/manderson240/lemonade-engine-check   # install
enginecheck check                                   # plan: your models and engines, loads nothing
enginecheck check --models qwen3-0.6b --run         # run: check those pairs, write report.html, print the picks
```

The plan comes first because loading models may unload others on the same server. With `--run` it
loads each pair in turn, runs 14 of the 18 agent checks (`--full` adds the other 4, which send long
requests), unloads it, and writes `enginecheck-out/report.html`. `enginecheck serve` shows the same
run as a live page in your browser. More commands and options:
[details](docs/DETAILS.md#check-your-own-models-in-one-command).

## What Lemonade makes possible

Everything below ran on one AMD Ryzen AI Max+ 395 (Strix Halo, 128 GB) through official Lemonade
releases, and each item links to the committed evidence.

**Local solved as many coding tasks as cloud, in both runs.** Through Lemonade 2026.50.3, a local Qwen4-35B-A3B
on llama.cpp Vulkan solved 113 and 112 of 124 HumanEval+ tasks and the cloud model
`deepseek-v4.1-flash` solved 113 and 112, two runs each, with zero cloud calls allowed for the
local runs. Paired on the same tasks, the difference is 0 points with a 95% interval of 5 to 6
points either way ([paired_stats.txt](results/humaneval-eval/paired_stats.txt)), so this rules out a
large gap, not a small one ([Coding agent evaluation](docs/DETAILS.md#coding-agent-evaluation)).
The pass conditions were written down before the final runs, in [EVAL.md](EVAL.md).

**Which coding agent will work on which pair.** The checker turns its results into a ready or not
ready call per agent harness, from the API each one speaks (Codex `/v1/responses`, Claude Code
`/v1/messages`, pi, opencode and Hermes Agent `/v1/chat/completions`). I committed its calls for
three pairs before any agent ran, then ran Codex, pi and opencode on each pair with the same small
shell task:

| Pair | Codex | pi | opencode |
|---|---|---|---|
| Qwen3-4B, llama.cpp Vulkan, ctx 32768 | ready, worked | ready, worked | ready, worked |
| Qwen3-4B, Loom, ctx 32768 | not ready, failed | ready, worked | ready, worked |
| Qwen3-0.6B, llama.cpp Vulkan, ctx 8192 | not ready, failed | not ready, worked | not ready, worked |

The first pair was my setup control, so it is not an independent test. On the other two, 4 of 6
calls held: both ready calls worked, and Codex failed on both pairs where it was called not ready.
On Loom, Codex failed on the route the checker flagged: Loom answered its Responses requests with
"model not found". On Qwen3-0.6B in this study, Codex sent a request of 8218 tokens into an 8192
context. The two misses were cautious: pi and opencode on Qwen3-0.6B were called not ready and
worked, because the large request check sends about 20k tokens, and on this small task they used at
most 1884 and 7513. Every cell, the server log and what was not run:
[AGREEMENT.md](results/published/harness-study/AGREEMENT.md).

**One server, every engine, the same checks.** One Lemonade server loaded Qwen3-4B on llama.cpp
CPU, ROCm and Vulkan, on Loom and on FastFlowLM on the NPU
([report](results/published/engine-matrix-lemonade-2026.50.5/report.html)), and Qwen3-0.6B on
llama.cpp HRX ([report](results/published/try-it-latest/report.html)), and the same suite ran on
every pair. The same model passes on one engine and fails on another, and
because Lemonade reports the engine process behind each model, `enginecheck bisect` can tell which
layer to fix ([how](docs/DETAILS.md#which-layer-to-fix)).

[![Engine cards and agent chips for 10 model and engine pairs on Lemonade 2026.50.5](docs/img/matrix.png)](results/published/engine-matrix-lemonade-2026.50.5/report.html)

*Three models on five engines through one Lemonade 2026.50.5 server, every check on every pair
([report page](results/published/engine-matrix-lemonade-2026.50.5/report.html),
[grid](results/published/engine-matrix-lemonade-2026.50.5.grid.md)).*

**Every modality on that same server**, each with a round trip that a program scores, not a model
([how each check scores](docs/DETAILS.md#every-modality-how-each-check-scores)):

| Modality | Model (engine) | Result | Evidence |
|---|---|---|---|
| speech | kokoro-v1 speaks, Whisper-Large-v3-Turbo (whispercpp) and Moonshine-Medium-Streaming (moonshine) transcribe | PASS, word error rate 0.14 | [console](results/published/media/speech_roundtrip.console.txt), [speech.wav](results/published/media/speech_roundtrip/speech.wav) |
| embeddings | nomic-embed-text-v2-moe-GGUF, Qwen3-Embedding-0.6B-GGUF and its Q8_0 build (llamacpp) | PASS, paraphrase closer in 4 of 4 sets | [console](results/published/media/embeddings_semantic.console.txt) |
| vision | Qwen3.5-4B-GGUF, Gemma-4-E2B-it-GGUF (llamacpp), Qwen3.5-4B-Loom (loom) | PASS, named 3 of 3 colours | [console](results/published/media/vision_describe.console.txt) |
| image generation | SD-Turbo-GGUF (sd-cpp) | PASS, asked 512x512, got 512x512 in 5.19 s | [image.png](results/published/media/image_generate/image.png) |
| image to text | Gemma-4-E2B-it-GGUF (llamacpp) | PASS, said "Apple" for the apple and did not say apple for a blank control | [console](results/published/media/image_to_text.console.txt) |
| image to text | Qwen3.5-4B-GGUF (llamacpp), Qwen3.5-4B-Loom (loom) | FAIL, also said apple for the blank control | [media.jsonl](results/published/media/image_to_text/media.jsonl) |
| sound generation | ThinkSound-SFX (thinksound) | PASS, asked 5 s, got 5.0 s | [audio.wav](results/published/media/audio_generate/audio.wav) |
| 3D | TRELLIS-3D (trellis) | PASS, 1 mesh in a 4448176 byte GLB | [model.glb](results/published/media/model3d_generate/model.glb) |

**A pick per kind of request, compiled into Lemonade's router.** Lemonade's own `/routing/validate`
passed all 9 routes on the server and inside an Embeddable Lemonade bundle
([READY-50.5.md](results/published/READY-50.5.md)). The policy sends each kind of request to a pair
that passed its checks, and does not rank answer quality: for a coding agent my evidence says
Qwen4-35B-A3B on llama.cpp Vulkan.

**An MCP server for coding agents.** `enginecheck mcp` lets a coding agent ask which local model and
engine passed before it picks one. The official MCP Python SDK 2.3.0 connected to it and listed its
3 tools ([mcp-sdk-2.3.0.txt](results/published/mcp-sdk-2.3.0.txt),
[setup](docs/DETAILS.md#the-mcp-server-in-detail)).

**A summary of each run, checked.** `enginecheck story` has Lemonade write a short summary of each
run, and two checks reject any number or pass or fail claim that is not in the results
([how](docs/DETAILS.md#the-app-tells-its-own-story)).

## Limits

- One machine (Strix Halo), Linux only. Other hardware may differ.
- The checks test what the server returns (tool calls, JSON, streaming), not how well the model
  answers. A FAIL means "this model on this engine, as Lemonade serves it".
- Each published engine and media verdict comes from one or two runs of each check, so it is an
  observation, not a rate. Only the coding evaluation has a statistical test, and it has two runs
  per arm on one benchmark.
- The checks themselves are not new. What is new is running them on every engine of one server,
  bisecting a failure to its layer, and compiling the picks into Lemonade's router
  ([Related work](docs/DETAILS.md#related-work)). Every other limit:
  [All limits](docs/DETAILS.md#all-limits).

## Feedback for the Lemonade team

- **A hidden context overflow.** `lemonade launch codex` on Qwen3-0.6B loaded at 8192 showed only
  "stream disconnected". In that launcher run Codex's first request was 8666 tokens, and the server
  log said so ([run](results/published/launch-codex-qwen3-0.6b-2026.50.5.json), replay with
  `scripts/cold_open.sh`). Through lemond the overflow is HTTP 200 and one bare `data:` line, where
  llama-server itself returns HTTP 400. My ask: pass the HTTP 400 through.
- **Messages stream index gap.** A streamed Messages tool call through lemond starts at block index
  1, and the official Messages API Python SDK 1.4.0 raises IndexError on it
  ([raw stream and SDK run](results/published/messages-index-qwen3-0.6b-2026.50.5.json)). Open PR
  [lemonade-sdk/lemonade#4334](https://github.com/lemonade-sdk/lemonade/pull/4334), by its code,
  numbers that call from 0. Its author asked for a test, so I wrote one that fails 4 checks on the old
  numbering ([test PR](https://github.com/Izayauh/lemonade/pull/1)).
- **HRX code fence.** The HRX build hrx-b129 wraps `json_object` replies in a code fence, `enginecheck
  bisect` pinned it to the engine, and hrx-b148 run directly returns valid JSON
  ([bisect](results/published/bisect/), [hrx-b148](results/published/hrx-b148/)).

The stream checks ran on 15 models in one sweep through the same server:

[![Agent stream checks across 15 models: Responses stream, Responses errors and Messages stream per model and engine](docs/img/sweep.png)](results/published/stream-sweep-2026.50.5/report.html)

Every capture, control and ask in full: [what the checker
caught](docs/DETAILS.md#what-the-checker-caught-in-full). Reproduce each one:
[REPRODUCE.md](docs/REPRODUCE.md).

## License

MIT. See `LICENSE`.
