"""Grade one arm's samples with EvalPlus, counting only the tasks the arm ran.

EvalPlus refuses a samples file that does not cover all 164 problems, and our arms
run a split (0-39 calibration, 40-163 eval). The missing tasks are padded with an
empty solution, EvalPlus grades the padded file, and the score counts only the
tasks present in the arm's own file. Run it with evalplus available:

  uv run --no-project --python 3.12 --with evalplus python scripts/grade.py results/.../ARM
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from evalplus.data import get_human_eval_plus, get_mbpp_plus


def grade(samples: Path, dataset: str = "humaneval") -> dict:
    ran = [json.loads(line) for line in samples.read_text().splitlines() if line.strip()]
    ids = {r["task_id"] for r in ran}
    padded = samples.with_name(samples.stem + ".padded.jsonl")
    with padded.open("w") as f:
        for r in ran:
            f.write(json.dumps(r) + "\n")
        for tid in get_mbpp_plus() if dataset == "mbpp" else get_human_eval_plus():
            if tid not in ids:
                f.write(json.dumps({"task_id": tid, "solution": ""}) + "\n")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "evalplus.evaluate",
            "--dataset",
            dataset,
            "--samples",
            str(padded),
            "--i-just-wanna-run",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    results = json.loads(padded.with_name(padded.stem + "_eval_results.json").read_text())["eval"]
    base = plus = 0
    for tid in ids:
        row = results[tid][0]
        base += row["base_status"] == "pass"
        plus += row["base_status"] == "pass" and row["plus_status"] == "pass"
    expected = {"humaneval-cal": 40, "humaneval-eval": 124, "mbpp-eval": 378}.get(
        samples.parent.parent.name
    )
    if expected and len(ids) != expected:
        print(
            f"WARNING {samples}: {len(ids)} tasks graded, the split has {expected}", file=sys.stderr
        )
    return {"tasks": len(ids), "base": base, "plus": plus}


def main() -> None:
    arm = Path(sys.argv[1])
    meta = arm / "meta.json"
    dataset = (
        json.loads(meta.read_text()).get("dataset", "humaneval") if meta.is_file() else "humaneval"
    )
    out = {"dataset": dataset}
    for kind in ("first", "final"):
        out[kind] = grade(arm / f"samples_{kind}.jsonl", dataset)
    (arm / "grade.json").write_text(json.dumps(out, indent=2) + "\n")
    print(arm.name, json.dumps(out))


if __name__ == "__main__":
    main()
