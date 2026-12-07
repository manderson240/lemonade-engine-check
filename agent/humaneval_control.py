"""Control run for the HumanEval+ harness, with no model involved.

The canonical solutions must (1) pass their own visible doctests in the sandbox,
and (2) score full marks in EvalPlus. Any canonical solution the AST guard blocks
is a measured false positive of the guard. If these numbers are off, the harness is
broken and no model result from it means anything.

    uv run --no-project --python 3.12 --with evalplus python -m agent.humaneval_control
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from .guard import check
from .humaneval import SKIP_FILE, load_problems, visible_tests
from .sandbox import run_tests


def main() -> None:
    out = Path("results/humaneval/control")
    out.mkdir(parents=True, exist_ok=True)
    problems = load_problems()
    blocked, visible_fail, skip = [], [], {}
    with (out / "samples_canonical.jsonl").open("w") as f:
        for p in problems.values():
            code = p["prompt"] + p["canonical_solution"]
            f.write(json.dumps({"task_id": p["task_id"], "solution": code}) + "\n")
            v = check(code)
            if v:
                blocked.append({"task_id": p["task_id"], "violations": [str(x) for x in v]})
            # Prompt examples the reference solution itself fails are docstring errors:
            # they are recorded and skipped from the visible tests.
            first = run_tests(code, visible_tests(p, skip=[]))
            m = re.search(r"EXAMPLE_FAILS=(\[[^\]]*\])", first.output)
            if m and m.group(1) != "[]":
                skip[p["task_id"]] = json.loads(m.group(1))
            r = run_tests(code, visible_tests(p, skip=skip.get(p["task_id"], [])))
            if not r.passed:
                visible_fail.append({"task_id": p["task_id"], "output": r.output[-400:]})
    SKIP_FILE.write_text(json.dumps(skip, indent=1, sort_keys=True) + "\n")
    summary = {
        "tasks": len(problems),
        "guard_blocked_canonical": len(blocked),
        "guard_blocked": blocked,
        "examples_skipped": skip,
        "visible_doctests_failed_canonical": len(visible_fail),
        "visible_failed": visible_fail,
    }
    (out / "control.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"guard blocks {len(blocked)}/{len(problems)} canonical solutions:")
    for b in blocked:
        print("  ", b["task_id"], b["violations"][:2])
    print(f"prompt examples the reference fails (skipped): {skip}")
    print(f"visible doctests fail on {len(visible_fail)}/{len(problems)} canonical solutions:")
    for v in visible_fail:
        print("  ", v["task_id"], v["output"][-160:].replace("\n", " | "))
    print("\nEvalPlus on the canonical solutions:")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "evalplus.evaluate",
            "--dataset",
            "humaneval",
            "--samples",
            str(out / "samples_canonical.jsonl"),
        ],
        check=False,
    )


if __name__ == "__main__":
    main()
