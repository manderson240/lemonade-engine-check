"""HumanEval+ through the agent loop, graded by EvalPlus's own evaluator.

The model sees the HumanEval prompt (signature and docstring). Its visible tests
are the docstring examples, run as doctests in the sandbox. The plus tests are
never shown: the first and the final submission of every task are written as
EvalPlus sample files and scored with `evalplus.evaluate`, so the numbers come
from the community grader, not from this repo.

The dataset loads through the evalplus package (optional: `uv run --with evalplus`).
"""

from __future__ import annotations

import argparse
import ast
import json
import time
from dataclasses import asdict
from pathlib import Path

from enginecheck.power import PowerSampler

from .loop import Agent, Step
from .transport import make_transport

INSTRUCTION = (
    "Complete this Python function. Submit the full module with submit_code: any imports, "
    "helper functions, and the function itself with the same signature.\n\n```python\n{prompt}```"
)

# Runs each prompt example separately; examples listed in SKIP are known docstring
# errors (the canonical solution fails them) and are not used as feedback.
DOCTEST_BODY = """
import doctest, io, unittest
import solution


class Examples(unittest.TestCase):
    def test_docstring_examples(self):
        self.assertTrue(callable(getattr(solution, ENTRY, None)), ENTRY + " is not defined")
        try:
            test = doctest.DocTestParser().get_doctest(DOC, dict(vars(solution)), ENTRY, None, 0)
        except ValueError:  # malformed examples in the docstring: treat as none
            return
        failed, reports = [], []
        flags = doctest.ELLIPSIS | doctest.NORMALIZE_WHITESPACE
        for i, ex in enumerate(test.examples):
            if i in SKIP:
                continue
            if not ex.want and "==" in ex.source:
                ex.want = "True\\n"  # written as `>>> f(x) == y` with no output line
            runner = doctest.DocTestRunner(optionflags=flags)
            buf = io.StringIO()
            runner.run(doctest.DocTest([ex], test.globs, test.name, None, 0, None), out=buf.write)
            if runner.failures:
                failed.append(i)
                # The example, then the end of its report: "Expected/Got" or the exception line.
                reports.append(">>> " + ex.source.strip() + "\\n" + buf.getvalue().strip()[-300:])
        print("EXAMPLE_FAILS=" + repr(failed))
        # The expected-vs-got report goes last, where the agent's feedback tail reads it.
        self.assertEqual(failed, [], "docstring examples failed:\\n" + "\\n---\\n".join(reports))
"""
SKIP_FILE = Path(__file__).with_name("humaneval_skip.json")


def docstring_of(prompt: str, entry: str) -> str:
    """The entry point's docstring from the prompt, or '' if it has none."""
    for node in ast.walk(ast.parse(prompt)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == entry:
            return ast.get_docstring(node) or ""
    return ""


def _skip_map() -> dict:
    return json.loads(SKIP_FILE.read_text()) if SKIP_FILE.is_file() else {}


def visible_tests(problem: dict, skip: list[int] | None = None) -> str:
    """Doctests built from the prompt's own examples, minus known docstring errors."""
    used: list[int] = skip if skip is not None else _skip_map().get(problem["task_id"], [])
    doc = docstring_of(problem["prompt"], problem["entry_point"])
    header = f"DOC = {doc!r}\nENTRY = {problem['entry_point']!r}\nSKIP = {sorted(used)!r}\n"
    return header + DOCTEST_BODY


def to_task(problem: dict) -> dict:
    return {
        "id": problem["task_id"],
        "prompt": INSTRUCTION.format(prompt=problem["prompt"]),
        "visible_tests": visible_tests(problem),
        # no hidden_tests: EvalPlus grades the sample files after the run
    }


def load_problems(dataset: str = "humaneval") -> dict:
    if dataset == "mbpp":
        from evalplus.data import get_mbpp_plus  # optional dependency

        return get_mbpp_plus()
    from evalplus.data import get_human_eval_plus  # optional dependency

    return get_human_eval_plus()


MBPP_INSTRUCTION = (
    "Write this Python function, named `{entry}`. Submit the full module with submit_code: any "
    "imports, helper functions, and the function itself. It must pass the example below.\n\n{text}"
)

# The prompt's own example assert. An `a == b` assert is split so a failure reports what the
# function returned against what was expected; any other assert runs as written.
MBPP_BODY = """
import ast, math, unittest
import solution


class Examples(unittest.TestCase):
    def test_prompt_example(self):
        self.assertTrue(callable(getattr(solution, ENTRY, None)), ENTRY + " is not defined")
        g = dict(vars(solution))
        g["math"] = math
        for ex in EXAMPLES:
            test = ast.parse(ex).body[0].test
            if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq):
                side = lambda n: eval(compile(ast.Expression(n), "<example>", "eval"), g)
                self.assertEqual(side(test.left), side(test.comparators[0]), "example failed: " + ex)
            else:
                exec(compile(ex, "<example>", "exec"), g)
"""


def mbpp_examples(prompt: str) -> list[str]:
    return [ln.strip() for ln in prompt.splitlines() if ln.strip().startswith("assert ")]


def mbpp_task(problem: dict) -> dict:
    text = problem["prompt"].strip().strip('"').strip()
    header = (
        f"ENTRY = {problem['entry_point']!r}\nEXAMPLES = {mbpp_examples(problem['prompt'])!r}\n"
    )
    return {
        "id": problem["task_id"],
        "prompt": MBPP_INSTRUCTION.format(entry=problem["entry_point"], text=text),
        "visible_tests": header + MBPP_BODY,
    }


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Run HumanEval+ through the agent and a router.")
    ap.add_argument("--server", default="http://localhost:13305")
    ap.add_argument(
        "--transport",
        default="auto",
        choices=["auto", "gaia", "http"],
        help="gaia = AMD GAIA SDK LemonadeClient (default when installed)",
    )
    ap.add_argument("--router", required=True, help="router collection or a single model alias")
    ap.add_argument("--arm", required=True, help="label for this arm, e.g. fleet, small, cloud")
    ap.add_argument(
        "--range",
        default="40-163",
        help="task numbers, inclusive: 0-39 is calibration, 40-163 the pre-registered eval set",
    )
    ap.add_argument("--dataset", default="humaneval", choices=["humaneval", "mbpp"])
    ap.add_argument("--max-steps", type=int, default=4)
    ap.add_argument("--max-cloud-calls", type=int, default=2)
    ap.add_argument("--outdir", default="results/humaneval")
    ap.add_argument(
        "--thinking",
        action="store_true",
        help="enable_thinking=True (default off, as in the engine checks; same in every arm)",
    )
    ap.add_argument("--no-report", action="store_true", help="skip the JSON run report call")
    ap.add_argument(
        "--repair-replay",
        action="store_true",
        help="replay non-JSON tool call arguments as {} (off in the pre-registered arms)",
    )
    ap.add_argument(
        "--idle-seconds",
        type=float,
        default=30,
        help="idle power measured before the arm; joules_net subtracts it (0 = skip)",
    )
    args = ap.parse_args(argv)

    problems = list(load_problems(args.dataset).values())
    make_task = mbpp_task if args.dataset == "mbpp" else to_task
    if args.dataset == "humaneval":  # MBPP+ is all evaluation tasks (EVAL.md, 2026-12-06)
        lo, hi = (int(x) for x in args.range.split("-"))
        problems = [p for p in problems if lo <= int(p["task_id"].split("/")[1]) <= hi]
    out = Path(args.outdir) / args.arm
    out.mkdir(parents=True, exist_ok=True)
    steps_f = (out / "steps.jsonl").open("w")
    first_f = (out / "samples_first.jsonl").open("w")
    final_f = (out / "samples_final.jsonl").open("w")
    runs_f = (out / "runs.jsonl").open("w")
    transport = make_transport(args.server, args.transport)
    power = PowerSampler().__enter__()
    idle_w = None
    if args.idle_seconds > 0 and power.available:
        t0 = time.monotonic()
        time.sleep(args.idle_seconds)
        idle_w = power.window(t0, time.monotonic()).get("avg_w")
    (out / "meta.json").write_text(
        json.dumps(
            {
                "arm": args.arm,
                "dataset": args.dataset,
                "router": args.router,
                "server": args.server,
                "tasks": len(problems),
                "max_steps": args.max_steps,
                "max_cloud_calls": args.max_cloud_calls,
                "enable_thinking": args.thinking,
                "repair_replay": args.repair_replay,
                "report": not args.no_report,
                "transport": transport.name,
                "idle_w_before": idle_w,
                "energy_note": "on device only (amdgpu power1_average); cloud not measured",
                "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
            },
            indent=2,
        )
    )
    try:

        def log(step: Step) -> None:
            steps_f.write(json.dumps(asdict(step)) + "\n")
            steps_f.flush()

        agent = Agent(
            transport,
            args.router,
            power,
            args.max_steps,
            args.max_cloud_calls,
            enable_thinking=args.thinking,
            report=not args.no_report,
            repair_replay=args.repair_replay,
        )
        for n, prob in enumerate(problems, 1):
            run = agent.solve(make_task(prob), log)
            # An empty solution scores as a failure in EvalPlus, which is what it is.
            first_f.write(
                json.dumps({"task_id": prob["task_id"], "solution": run.first_code or ""}) + "\n"
            )
            final_f.write(
                json.dumps({"task_id": prob["task_id"], "solution": run.final_code or ""}) + "\n"
            )
            work = [
                s
                for s in run.steps
                if s.outcome not in ("report_ok", "report_bad_shape")
                and not s.outcome.startswith("report_error")
            ]
            row = {
                "task_id": prob["task_id"],
                "steps": len(work),
                "visible_passed": any(s.outcome == "tests_passed" for s in work),
                "guard_blocks": run.guard_blocks,
                "cloud_calls": run.cloud_calls,
                "seconds": round(sum(s.seconds for s in work), 2),
                "joules": round(sum(s.joules or 0 for s in work), 1),
                "joules_net": (
                    round(sum((s.joules or 0) - idle_w * s.seconds for s in work), 1)
                    if idle_w is not None
                    else None
                ),
                "routes": sorted({s.route_to for s in work if s.route_to}),
                "retries": sum(s.retries or 0 for s in work),
                "server_errors": sum(s.outcome == "server_error" for s in work),
            }
            runs_f.write(json.dumps(row) + "\n")
            for f in (first_f, final_f, runs_f):
                f.flush()
            print(
                f"[{args.arm}] {n}/{len(problems)} {prob['task_id']:15s} steps={row['steps']} "
                f"visible={'ok' if row['visible_passed'] else 'no'} {row['seconds']:6.1f}s "
                f"{row['joules']:7.1f}J cloud={row['cloud_calls']} {','.join(row['routes'])}",
                flush=True,
            )
    finally:
        power.__exit__(None, None, None)
    for f in (steps_f, first_f, final_f, runs_f):
        f.close()
    print(
        f"\nscore with: uv run --no-project --python 3.12 --with evalplus evalplus.evaluate "
        f"--dataset {args.dataset} --samples {out}/samples_final.jsonl  (and samples_first.jsonl)"
    )


if __name__ == "__main__":
    main()
