# Did the checker predict which coding agent would work?

Lemonade 2026.50.5. The checker ran first, and its prediction for every pair was committed in
[predictions.json](predictions.json) (commit 066e5ca) before the runner existed. Its only later change, in 31e2765,
was a key rename to `hermes agent` from the bare name. The pass rule was
committed (22fb0f7) before any outcome and has not changed since. The setup was fixed twice after
control runs on the 4B Vulkan pair (76d31ea, f2d0424), both times before any Loom or Qwen3-0.6B cell. Each harness then got the same task in a
scratch folder of three .txt files: "How many .txt files are in the current directory? Use a shell
command to check, then answer with the number." Worked means exit 0, at least one shell command
run, and a final answer of 3. I read every cell's raw output against the judge's result. The commands run and the final
answer are in each cell's JSON.

| Pair | Codex (`/v1/responses`) | pi (`/v1/chat/completions`) | opencode (`/v1/chat/completions`) |
|---|---|---|---|
| Qwen3-4B-GGUF, llama.cpp Vulkan, ctx 32768 (control) | ready, worked | ready, worked | ready, worked |
| Qwen3-4B-Loom, Loom, ctx 32768 | not ready, failed | ready, worked | ready, worked |
| Qwen3-0.6B-GGUF, llama.cpp Vulkan, ctx 8192 | not ready, failed | **not ready, worked** | **not ready, worked** |

On the two pairs tested after the setup was fixed, 4 of 6 calls held: Loom 3 of 3, Qwen3-0.6B 1 of
3. The control pair was 3 of 3 once the setup worked, but I used it to find the setup bugs, so it is
not an independent test. Files: [runs/](runs/), one JSON and one raw file per cell, with the lemond log
lines from that cell's window.

Why each failure happened, from the server log:

- Codex on Loom: in the Codex cell's log, Loom answered its Responses requests with "model
  'Qwen3-4B-Loom' was not found" (`model_not_found`, `loom_route_error`). The checker had flagged
  the same route (`responses_api`, `responses_stream`).
- Codex on Qwen3-0.6B: in this run Codex sent one request of 8218 tokens and retried it, six
  rejections in all (the last one logged just after its cell ended, in pi's window), and lemond answered "exceeds the available
  context size (8192 tokens)". On both pairs Codex showed only "stream disconnected before completion", so only the server log
  tells the two causes apart.

## The two disagreements

The checker said not ready for pi and opencode on Qwen3-0.6B at ctx 8192, and both worked. The
reason is `harness_request`: it sends one request of about 20k tokens, the size of a large agent
prompt, and every harness needs it to pass. On this task the most context any request used, prompt
plus answer, was 1884 tokens for pi and 7513 for opencode, both under 8192 (lemond `n_tokens` at
the end of each request). Qwen3-0.6B was loaded by another client the whole time, so a log line in a cell's window could come from their request, not the harness. Codex's request was 8218 tokens and failed. So on this task the
check was right about Codex, pi fit easily, and opencode fit with 679 tokens to spare. These misses may come from the small task as much as from
the check: a longer task would send more. A fix is a request size per harness, measured from
each harness's own first request. I have not built it, because a rule written after seeing these
outcomes would not be a prediction.

## Not run

- Claude Code (`/v1/messages`): predicted not ready on all three pairs: on the two 4B pairs the
  streamed tool call starts at content block 1 (`messages_stream`), and on Qwen3-0.6B the large
  request did not fit (`harness_request`). Not run, because this project does not run
  Claude Code headless.
- Hermes Agent (`/v1/chat/completions`, read from its config): predicted like pi and opencode. Not
  run, because it runs from its own home folder, which on this machine belongs to a live bot.
- DeepSeek's coding agent: not installed here, not run.

## How the runs were set up, and what went wrong first

Each cell ran with a fresh scratch HOME, so no harness wrote to my real config, and with a 300 s
cap. Two control attempts failed because of my setup, not the pair. Both are kept:

1. [control-attempt1](control-attempt1/): the scratch folder was under /tmp, and Codex refuses to
   put its sandbox helper in a temp folder, so every command it tried was rejected. opencode ran
   its command outside the work folder and counted 0.
2. [control-attempt2](control-attempt2/): through `lemonade launch codex`, Lemonade reloaded the
   pinned pair at ctx 16384, not the checked 32768. And Codex's own sandbox could not start inside
   my agent's sandbox ("nesting depth ... exceeded").

The final runs call codex directly with the exact arguments `lemonade launch codex` logged, and
ran from a normal terminal. The context stayed at 32768 on the 4B Vulkan pair and at 8192 on
Qwen3-0.6B, before and after every cell. Loom was loaded at 32768, but health reports no recipe
options for Loom, so its context during the runs is not recorded. Through the launcher (attempt 2),
health showed the 4B Vulkan pair at ctx 32768 before the Codex run and 16384 after it, so someone
who uses `lemonade launch codex` may not get the context the checker checked. Codex's first request
was 8666 tokens in the earlier launcher run ([launch-codex-qwen3-0.6b](../launch-codex-qwen3-0.6b-2026.50.5.json))
and 8218 in this direct run with a scratch HOME. The raw files were cleaned of private paths
and other clients' log lines by [scrub_harness_study.py](../../../scripts/scrub_harness_study.py),
which changes no status, count or answer. I did not load or unload Qwen3-0.6B, another client's model.
Harnesses talked to the router on port 13305, which is what users hit. The checks ran against
lemond directly on 13315.
