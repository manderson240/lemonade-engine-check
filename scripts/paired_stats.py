"""Paired comparison of the local and cloud HumanEval+ arms, task by task.

A task counts as solved when both the base and the plus tests pass. Prints, per run, how many
tasks only one arm solved, an exact two sided McNemar p value, and a 95% interval on the
difference in solve rate. Usage: python scripts/paired_stats.py > results/humaneval-eval/paired_stats.txt
"""

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "results" / "humaneval-eval"


def solved(arm: str) -> dict[str, bool]:
    """Solved status for the tasks this arm was graded on. The evaluator needs every HumanEval+
    task, so the samples were padded with stubs; the stubs are dropped here, and the count must
    match grade.json or the script stops."""
    lines = (ROOT / arm / "samples_final.jsonl").read_text().splitlines()
    real = {json.loads(x)["task_id"] for x in lines if x.strip()}
    data = json.loads((ROOT / arm / "samples_final.padded_eval_results.json").read_text())
    out = {
        task: rows[0].get("base_status") == "pass" and rows[0].get("plus_status") == "pass"
        for task, rows in data["eval"].items()
        if task in real
    }
    grade = json.loads((ROOT / arm / "grade.json").read_text())["final"]
    assert len(out) == grade["tasks"] and sum(out.values()) == grade["plus"], arm
    return out


def graded_tasks(arm: str) -> int:
    return json.loads((ROOT / arm / "grade.json").read_text())["final"]["tasks"]


def compare(a: str, b: str) -> str:
    x, y = solved(a), solved(b)
    assert x.keys() == y.keys(), (a, b)  # a paired test needs the same tasks
    n = graded_tasks(a)
    only_a = sum(x[t] and not y[t] for t in x)
    only_b = sum(y[t] and not x[t] for t in x)
    d = only_a + only_b
    p = (
        min(1.0, 2 * sum(math.comb(d, k) for k in range(min(only_a, only_b) + 1)) / 2**d)
        if d
        else 1.0
    )
    diff = (only_a - only_b) / n
    half = 1.96 * math.sqrt(d - (only_a - only_b) ** 2 / n) / n
    return (
        f"{a} vs {b}: {sum(x.values())} and {sum(y.values())} of {n} solved, "
        f"{only_a} only by {a}, {only_b} only by {b}, exact McNemar p = {p:.2f}, "
        f"difference {100 * diff:+.1f} points, 95% interval {100 * (diff - half):+.1f} to {100 * (diff + half):+.1f}"
    )


if __name__ == "__main__":
    for pair in [
        ("B-strong-r1", "C-cloud-r1"),
        ("B-strong-r2", "C-cloud-r2"),
        ("B-strong-r1", "B-strong-r2"),
        ("C-cloud-r1", "C-cloud-r2"),
    ]:
        print(compare(*pair))
