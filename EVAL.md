# How I evaluate this project

Written before the final runs, so the pass conditions cannot be fitted to the results.
Everything runs on the official Lemonade release v2026.50.3 (the `.deb` from the project's
GitHub release, sha256 checked) with its default engines installed through
`lemonade backends install`: llama.cpp b12973 (ROCm, Vulkan, CPU), FastFlowLM v1.0.14 (NPU),
Loom v0.3.0. The agent talks to Lemonade through AMD's GAIA SDK (`amd-gaia` 0.27.1) and
HumanEval+ is graded by EvalPlus 0.3.1; both are pinned in `pyproject.toml` and `uv.lock`.
The 2026.50.2 Qwen3-4B matrix in `results/published/` is kept as the earlier-release
comparison for row A1.

## What the AMD judges score (challenge form)

Community impact (docs, clarity, usefulness), technical depth and quality, creativity.
Recorded demos earn bonus points. Each layer below maps to one of those.

## Layer 1: do the instruments work? (technical quality)

- `tests/test_checks_can_fail.py`: every engine check runs against a fake server with a
  planted fault and must FAIL on it. A check that cannot fail measures nothing.
- `tests/test_guardrails.py`: 12 known escape patterns must be blocked by the AST guard;
  clean code must pass; the sandbox must kill infinite loops and start with an empty env.
- Mutation checks: disabling the fleet's pick, the step model, the guard, or switching the
  streak rule back to an operator Lemonade rejects must turn a test red.
- Live boundary check: every compiled policy goes through Lemonade's own
  `/v1/routing/validate` before it is registered.

## Layer 2: which engine can be trusted with which request? (technical depth)

11 behaviour checks (chat, streaming, tool calls streamed and not, tool round trip, JSON
object and schema, stop sequences, token usage, 8k and 24k context) per model and engine
(llama.cpp ROCm, Vulkan and CPU; FLM on the NPU; Loom), each repeated. Only PASS and FAIL
count. A timeout is ERROR, which means "not measured", never a failure.

## Layer 3: does the verified fleet beat simpler setups? (the headline result)

The same coding tasks, with hidden tests, run in five arms:

| Arm | Every request goes to |
|---|---|
| A small | the smallest verified local model |
| B strong | the strongest local model |
| C cloud | the Ollama cloud model |
| D fleet | `user.Verified-Fleet`, the router compiled from layers 1 and 2, cloud allowed (at most 2 cloud calls per task) |
| E local fleet | the same router with `--max-cloud-calls 0`: every request carries `consent=denied`, so only the local ladder runs |

Per arm: tasks solved (hidden tests pass), joules per task, seconds per task, requests that
left the machine, prompt injection attempts the AST guard had to block, and transport retries
and server errors (reported, never silently retried away).

Energy is measured on the device only. The amdgpu sensor sees this chip, not Ollama's
servers, so a request sent to the cloud costs nearly nothing in my numbers. Every joules
figure is labelled "on device, cloud not measured", and energy is never compared between an
arm that uses the cloud and one that does not.

The box is shared with other work, which shows up in whole chip watts. Before each arm I
record 30 seconds of idle power and report joules with that baseline subtracted, next to the
raw figure. Pass rates are not affected by this.

Pass conditions, fixed now:

1. Many small models against the best single model (the energy claim): E solves at least
   as many tasks as B and uses fewer on-device joules per solved task than B.
2. Local first with cloud as a backstop (the privacy claim): D solves at least as many tasks
   as B and sends fewer requests off the machine than C.

If an arm misses any part, the README says so with the numbers.

Fixed settings, the same in every arm: `enable_thinking` false (the setting the engine checks
were verified under), temperature 0.2, at most 2048 tokens per reply, at most 4 steps per
task, no JSON report call during benchmark runs.

Task set: public benchmarks with their own hidden tests, so results compare with published
numbers and are not tasks I wrote to suit the fleet:

- HumanEval+ (164 tasks) and MBPP+ (378 tasks), EvalPlus, Apache-2.0, run through the agent
  loop with the AST guard and sandbox. The guard's false positive rate on these benign
  solutions (any correct solution it blocks) is reported too.
- My 5 tasks stay as a smoke set: the long log task (long context route) and the injection
  task.

Split, fixed before any model run: HumanEval/0 to HumanEval/39 are calibration only (the
pilot, and the per-model solve rates the fleet compiler uses to pick its step model).
HumanEval/40 to HumanEval/163 (124 tasks) are the evaluation set; nothing is tuned on them.
Two scores per arm: pass@1, the code from the model's very first turn whatever happened to
it (blocked by the guard, failed its examples, or no code at all, which is written as an empty
solution and scores as a failure), graded without the guard as EvalPlus does; and the final
score after the agent's retries. pass@1 therefore measures the model, never the harness's
retries. Both are computed by `evalplus.evaluate`. The model
only ever sees the prompt's own examples run as doctests; the plus tests never reach it.

Harness control (no model): the canonical solutions pass their visible doctests 164/164
after skipping prompt examples the reference itself fails (HumanEval/47, 65, 113 and 116,
known docstring errors, listed in `agent/humaneval_skip.json`). EvalPlus 0.3.1 scores the
canonical solutions 163/164: HumanEval/32 is marked failed by its special-case grader even
though the reference returns roots with poly(x) near 0, so 163 is the ceiling for every arm.
The AST guard blocks 3 of 164 canonical solutions (HumanEval/39 `random`, 160 `eval`,
162 `hashlib`): a 1.8% false positive rate on benign code.

Published HumanEval numbers for Qwen3 may be inflated by training data overlap, so I compare
arms with each other on the same tasks, never with leaderboard scores. Results are counts with
the spread across repeats, not a single best run.

## Layer 2b: public tool calling and JSON benchmarks

- BFCL (Berkeley Function Calling Leaderboard, Apache-2.0), simple, multiple and parallel
  categories, scored by its own AST match of the produced calls, per engine.
- JSONSchemaBench (MIT), a fixed sample of schemas, per engine, through `json_schema`
  response format.

These widen layer 2 from my 11 checks to thousands of public cases, and feed the fleet
compiler the same way.

## Layer 4: would a stranger get value from it? (community impact)

- Fresh clone test: on a clean checkout, one documented command reproduces the tables.
- An independent reviewer, who did not build it, scores the repo against the three judging
  criteria and tries to falsify each README claim before I submit.
- Issue drafts for real engine bugs found in layer 2, with curl repros, for the Lemonade
  maintainers.

## Amendment, 2026-12-04, written before any run on the eval set (HumanEval/40 to 163)

Qwen3 is replaced by Qwen4-35B-A3B (released 2026-12-03, one size only, about 3B active
parameters). Calibration on HumanEval/0 to 39 is done; nothing below was chosen from eval
set results, because none exist yet.

Models behind each arm, as compiled before the eval started (`fleet/verified-fleet-qwen4.json`; private commit e36e680, which predates the single-commit public release):

| Arm | Router | Model |
|---|---|---|
| A small | `user.Qwen3.5-4B-flm-npu` | Qwen3.5-4B on FLM (NPU), the smallest verified model |
| B strong | `user.Qwen4-35B-A3B-llamacpp-vulkan` | Qwen4-35B-A3B on llama.cpp Vulkan |
| C cloud | `ollama.deepseek-v4.1-flash:cloud` | deepseek-v4.1-flash through Lemonade's Ollama cloud recipe |
| D fleet | `user.Verified-Fleet`, at most 2 cloud calls per task | NPU first, Qwen4 after a failed step, cloud after 3 |
| E local fleet | `user.Verified-Fleet`, `--max-cloud-calls 0` | same ladder, consent denied, never leaves the machine |

The fleet is kept exactly as registered. Calibration already shows its first pick, FLM on the
NPU, is the slowest arm (93.5 s per task against 4.6 s for Qwen4), so condition 1 (E uses fewer
on-device joules per solved task than B) is expected to fail. I considered changing the first
pick rule and did not: a rule chosen after seeing calibration would be fitted, and an
outcome-blind rule (most solves per joule) picks Qwen4 itself, which makes E the same as B and
can only tie. Condition 2 (D solves at least as many as B and sends fewer requests off the
machine than C) is the claim this design can win.

Energy: calibration recorded whole-chip average power between 116 and 139 W for every arm,
the NPU arm included (116 W). The shared box sets the floor, so on-device joules mostly track
run time, not the engine's efficiency. Every arm now measures 30 s of idle power first
(`--idle-seconds 30`) and reports average watts next to raw and idle-subtracted joules.
Background timers and a local chat gateway stay stopped during the runs, and a CLAIM is posted
on the session bus.

Repeats: B and C run twice, A, D and E once (each of those is several hours at the NPU's
rate). Order: B, C, D, E, A, serially, one server, direct to lemond.

Not run for this submission, for lack of time before 2026-12-07: MBPP+, BFCL and
JSONSchemaBench. They stay in this plan as future work and the README says they were not run.

## Clarification, 2026-12-04 22:50, before any fleet (D or E) result exists

Written after arm B's first repeat finished (its score was seen: 113/124 final plus) and
before arms C, D, E or A produced anything. An independent audit found the conditions
underspecified; this fixes the reading without moving any threshold.

- "Solves" means the final EvalPlus plus result (hidden base and plus tests both pass) on
  HumanEval/40 to 163. pass@1 is reported next to it, never used for the conditions.
- Arm B runs twice. The conditions compare against B's better repeat, the harder bar for the
  fleet. Both repeats are reported.
- "Requests that left the machine" counts every request whose model is a cloud model
  (`ollama.` prefix or `:cloud`), read from the router's decision for fleet arms and from the
  arm's model for direct arms, where every step is a cloud request. The harness's own
  `cloud_calls` field reads 0 for direct arms, so it is not used for this.
- The privacy half of condition 2 is true by construction: D may use at most 2 cloud calls
  per task, while every request in C goes to the cloud. It is reported, but the claim that
  can fail is the first half, that D solves at least as many tasks as B.
- "Guard blocks" in calibration were all syntax errors from truncated output, not blocked
  attacks. Results split guard rejections into syntax and policy, and make no prompt
  injection claim from this benchmark.
- Energy is reported as time, average watts and joules with the measured idle subtracted,
  as a secondary, caveated result. No claim is made about NPU efficiency.

## Amendment, 2026-12-05, before arm A has run on the eval set

Arm A (Qwen3.5-4B on the NPU) moves from last to after the Lemonade 50.5 engine matrix. Reason:
time. It takes about 3 hours at the NPU's measured rate (93.5 s per task), it sits in front of the
50.5 upgrade and the engine matrix, and neither condition uses it. Nothing else changes: same
router, range, harness and grading, the same server release (50.3 for every other arm). The rerun
records its own server version; if that is 50.5, the result is reported with that note, not
compared as if both ran on 50.3. Results seen when this was written: B (both repeats), C (both
repeats), and D through task 54 of 124. A has produced nothing.

## Amendment, 2026-12-06 23:05 ET, before any model run on MBPP+

HumanEval+ gave 124 evaluation tasks, so the B against C interval is about 5 to 6 points wide.
To narrow it I add MBPP+, which this plan already listed (378 tasks, EvalPlus 0.2.0 dataset,
`MbppPlus-v0.2.0.jsonl`). No model has run on any MBPP+ task when this is written.

- Task set: all 378 MBPP+ tasks are evaluation tasks. Nothing is calibrated on them. Every
  setting is the HumanEval+ one: temperature 0.2, at most 2048 tokens per reply, at most 4
  steps per task, thinking off, no JSON report call, the same AST guard and sandbox.
- Prompt: the MBPP+ prompt (task sentence and one example assert), with the function name
  stated. Visible tests: that one example assert, run in the sandbox. The hidden base and plus
  tests never reach the model.
- Arms, in this order: B-strong-r1 (local Qwen4-35B-A3B on llama.cpp Vulkan, 0 cloud calls),
  C-cloud-r1 (ollama deepseek-v4.1-flash:cloud), then B-strong-r2 and C-cloud-r2 if time
  allows before the submission. Every run that finishes is reported. No run is dropped or
  repeated because of its score. A run stopped by the deadline is reported as unfinished and
  is not scored.
- Server: Lemonade 2026.50.5 through lemond direct (:13315), not the 2026.50.3 of the
  HumanEval+ arms. The two benchmarks are reported separately, never pooled into one score.
- Score: the final EvalPlus plus result (base and plus tests both pass), graded by
  `evalplus.evaluate --dataset mbpp`. pass@1 on the first turn is reported next to it.
- Test: exact McNemar on the paired final results, B-r1 against C-r1 (and r2 against r2),
  with the 95% interval of the difference in points. No threshold is set: this measures the
  gap, it does not test a claim that local wins.
- Harness control before any model run: the canonical solutions through the same visible
  test and guard, reported as the ceiling and the guard's false positive rate on MBPP+.

## Withdrawal, 2026-12-06 23:40 ET, before any model run on MBPP+

The MBPP+ amendment above is withdrawn. No model has run on any MBPP+ task. Reason: MBPP+
measures how well a model writes code, local against cloud. It does not test what this tool
claims, which is whether a check verdict predicts that a coding agent works on a model and
engine pair. The harness support and its no model control (`results/mbpp/control/control.json`:
378 of 378 visible examples pass, the guard blocks 5 of 378 canonical solutions) stay in the repo
for anyone who wants to run it.
