"""What the AST guard blocked during the HumanEval+ eval, and whether the blocked code was correct.

    python scripts/guard_blocks.py > results/humaneval-eval/guard-blocks.md

A block is either a syntax block (the code does not parse, so it would fail anyway) or a policy
block (an import or call outside the allowlist). For a policy block on step 0 the blocked code is
kept as the pass@1 sample and EvalPlus graded it without the guard, so its correctness is known.
"""

import json
from pathlib import Path

EVAL = Path(__file__).resolve().parent.parent / "results" / "humaneval-eval"


def passed(ev: dict, task: str) -> bool:
    e = ev[task][0]
    return e["base_status"] == "pass" and e["plus_status"] == "pass"


def main() -> None:
    print("| Arm | Blocked steps | Syntax | Policy | Policy, step 0, code correct | Tasks lost |")
    print("|---|---|---|---|---|---|")
    lost_all = []
    for d in sorted(p for p in EVAL.iterdir() if (p / "steps.jsonl").exists()):
        steps = [json.loads(line) for line in (d / "steps.jsonl").open()]
        first = json.loads((d / "samples_first.padded_eval_results.json").read_text())["eval"]
        final = json.loads((d / "samples_final.padded_eval_results.json").read_text())["eval"]
        blocked = [s for s in steps if s["outcome"] == "guard_blocked"]
        policy = [s for s in blocked if ": syntax:" not in s["detail"].split(";")[0]]
        step0 = [s for s in policy if s["step"] == 0]
        correct = [s for s in step0 if passed(first, s["task"])]
        lost = sorted({s["task"] for s in correct if not passed(final, s["task"])})
        lost_all += [f"{d.name} {t}" for t in lost]
        print(
            f"| {d.name} | {len(blocked)} | {len(blocked) - len(policy)} | {len(policy)} "
            f"| {len(correct)} of {len(step0)} | {len(lost)} |"
        )
    print("\nTasks whose correct first answer was blocked and never solved: " + ", ".join(lost_all))


if __name__ == "__main__":
    main()
