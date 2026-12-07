"""Control run for the MBPP+ harness, with no model involved (EVAL.md, 2026-12-06).

The canonical solutions go through the same visible test (the prompt's example assert) and the
same AST guard as the model's code, then EvalPlus scores them. A canonical solution the guard
blocks is a measured false positive. A visible test the reference fails is a harness or dataset
error, listed here, not hidden.

    uv run --no-project --python 3.12 --with evalplus python -m agent.mbpp_control
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from .guard import check
from .humaneval import load_problems, mbpp_task
from .sandbox import run_tests


def main() -> None:
    out = Path("results/mbpp/control")
    out.mkdir(parents=True, exist_ok=True)
    problems = load_problems("mbpp")
    blocked, visible_fail = [], []
    with (out / "samples_canonical.jsonl").open("w") as f:
        for p in problems.values():
            code = p["canonical_solution"]
            f.write(json.dumps({"task_id": p["task_id"], "solution": code}) + "\n")
            v = check(code)
            if v:
                blocked.append({"task_id": p["task_id"], "violations": [str(x) for x in v]})
            r = run_tests(code, mbpp_task(p)["visible_tests"])
            if not r.passed:
                visible_fail.append({"task_id": p["task_id"], "output": r.output[-400:]})
    summary = {
        "tasks": len(problems),
        "guard_blocked_canonical": len(blocked),
        "guard_blocked": blocked,
        "visible_failed_canonical": len(visible_fail),
        "visible_failed": visible_fail,
    }
    (out / "control.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"guard blocks {len(blocked)}/{len(problems)} canonical solutions")
    for b in blocked:
        print("  ", b["task_id"], b["violations"][:2])
    print(f"visible example fails on {len(visible_fail)}/{len(problems)} canonical solutions")
    for v in visible_fail:
        print("  ", v["task_id"], v["output"][-200:].replace("\n", " | "))
    subprocess.run(
        [
            sys.executable,
            "-m",
            "evalplus.evaluate",
            "--dataset",
            "mbpp",
            "--samples",
            str(out / "samples_canonical.jsonl"),
        ],
        check=False,
    )


if __name__ == "__main__":
    main()
