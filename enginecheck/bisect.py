"""`enginecheck bisect`: say which layer broke a failed check.

    enginecheck bisect enginecheck-out/results.jsonl

For each check that FAILED in a results file, load that model on that engine through Lemonade
with the same load options, then ask Lemonade (GET /api/v1/health) for the engine process it
started: `backend_url` and the exact `launch_command`. Run the check twice, through Lemonade and
straight against that process, so both runs use the same binary, weights and launch flags. The
only difference is Lemonade's request handling.

Each side runs the check 5 times, interleaved. A layer is blamed only when both sides are
consistent (all FAIL, or all PASS); mixed results are reported as inconclusive with the rates. A
control (a check that passed for this pair in the same results file) must pass on the process
directly, or the verdict is ERROR and nothing is blamed. A model that is already loaded is left
alone. Long context checks are skipped because each call uses a new random prompt.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .checks import FAIL, PASS, run_check
from .client import LemonadeClient, ServerError, default_server

ENGINE = "engine: fails every time on the engine process Lemonade started, same launch flags"
LEMONADE = (
    "lemonade: passes every time on the engine process directly, fails every time through Lemonade"
)
GONE = "not reproduced: passes every time through Lemonade now"
SAMPLES = 5
# These draw a new random prompt on every call, so the two sides would not get the same request.
NOT_COMPARABLE = ("long_context_8k", "long_context_24k")


def failures(rows: list[dict]) -> list[dict]:
    """One entry per (model, engine, check) that FAILED at least once, with a control: a check
    that passed every time for that pair in the same file."""
    passed: dict = {}
    for r in rows:
        k = (r["model"], r["target"])
        passed.setdefault(k, {}).setdefault(r["check"], True)
        passed[k][r["check"]] &= r.get("status") == PASS
    seen, out = set(), []
    for r in rows:
        key = (r["model"], r["target"], r["check"])
        if r.get("status") == FAIL and key not in seen and r["check"] not in NOT_COMPARABLE:
            seen.add(key)
            ok = [
                c
                for c, v in passed[(r["model"], r["target"])].items()
                if v and c not in NOT_COMPARABLE
            ]
            out.append(
                {
                    "model": r["model"],
                    "engine": r["target"],
                    "check": r["check"],
                    "load_options": r.get("load_options") or {},
                    "control": "chat_basic" if "chat_basic" in ok else (ok[0] if ok else None),
                }
            )
    return out


class Direct(LemonadeClient):
    """The engine process itself. `enable_thinking` is a Lemonade extension that llama-server
    ignores; Lemonade passes it on as the chat template argument, so send it that way here,
    or the two sides would get different prompts (measured: results/published/slots-diff)."""

    def _request(self, method, path, payload=None, timeout=None):
        if payload is not None and "enable_thinking" in payload:
            payload = dict(payload)
            kw = {**payload.get("chat_template_kwargs", {})}
            kw.setdefault("enable_thinking", payload.pop("enable_thinking"))
            payload["chat_template_kwargs"] = kw
        return super()._request(method, path, payload, timeout)


def _loaded(client: LemonadeClient) -> list[dict]:
    return client.health().get("all_models_loaded") or []


def backend(client: LemonadeClient, model: str) -> dict | None:
    """The process Lemonade started for this model, from its documented health fields."""
    for m in _loaded(client):
        if m.get("model_name") == model and m.get("backend_url"):
            return {
                "backend_url": m["backend_url"],
                "launch_command": m.get("launch_command"),
                "recipe_options": m.get("recipe_options"),
            }
    return None


def option_mismatch(requested: dict, loaded: dict | None) -> dict:
    """Requested load options that health reports with a different value. Lemonade documents that
    a load with different options reloads the model; this checks the process I probe is the one I
    asked for. An option health does not report is not counted as a mismatch."""
    loaded = loaded if isinstance(loaded, dict) else {}
    return {
        k: {"requested": v, "loaded": loaded[k]}
        for k, v in requested.items()
        if k in loaded and loaded[k] != v
    }


def verdict(via: list[str], direct: list[str], control: str) -> str:
    """Blame a layer only when both sides are consistent; anything else is reported, not blamed."""
    if control != PASS:
        return f"ERROR: the control check did not pass on the process directly ({control})"
    bad = sorted({s for s in via + direct if s not in (PASS, FAIL)})
    if bad:
        return f"ERROR: a request did not complete ({', '.join(bad)}), so nothing is blamed"
    if all(s == PASS for s in via):
        return GONE
    if all(s == FAIL for s in via) and all(s == FAIL for s in direct):
        return ENGINE
    if all(s == FAIL for s in via) and all(s == PASS for s in direct):
        return LEMONADE
    return (
        f"inconclusive: fails {via.count(FAIL)} of {len(via)} through Lemonade and "
        f"{direct.count(FAIL)} of {len(direct)} directly"
    )


def bisect_one(client: LemonadeClient, f: dict, samples: int = SAMPLES) -> dict:
    out = {**f}
    if not f.get("control"):
        return {**out, "verdict": "ERROR: no check passed for this pair, so there is no control"}
    if any(m.get("model_name") == f["model"] for m in _loaded(client)):
        return {
            **out,
            "verdict": "ERROR: this model is already loaded, possibly by someone else; "
            "bisect does not load over or unload a model it did not load",
        }
    res: dict = {}
    try:
        client.load(f["model"], **f["load_options"])
        b = backend(client, f["model"])
        bad = option_mismatch(f["load_options"], b.get("recipe_options")) if b else {}
        if not b:
            res = {**out, "verdict": "ERROR: Lemonade reports no backend_url for this model"}
        elif bad:
            res = {
                **out,
                **b,
                "option_mismatch": bad,
                "verdict": "ERROR: the loaded process does not have the load options that failed "
                f"({', '.join(sorted(bad))}), so nothing is blamed",
            }
        else:
            direct = Direct(b["backend_url"].rstrip("/").removesuffix("/v1"), timeout=300)
            control = run_check(f["control"], direct, f["model"])
            via, d, details = [], [], {}
            for _ in range(samples):  # interleaved, so drift over time hits both sides alike
                a = run_check(f["check"], client, f["model"])
                z = run_check(f["check"], direct, f["model"])
                via.append(a.status)
                d.append(z.status)
                details.setdefault("through_lemonade", a.detail[:200])
                details.setdefault("direct", z.detail[:200])
            res = {
                **out,
                **b,
                "through_lemonade": via,
                "direct": d,
                "control_status": control.status,
                "first_detail": details,
                "verdict": verdict(via, d, control.status),
            }
    except (OSError, ServerError) as e:
        res = {**out, "verdict": f"ERROR: {type(e).__name__}: {str(e)[:200]}"}
    finally:
        try:
            client.unload(f["model"])
        except (OSError, ServerError) as e:
            res["unload_error"] = str(e)[:200]
    return res


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="enginecheck bisect",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("results", help="results.jsonl from enginecheck check")
    ap.add_argument(
        "--server", default=default_server(), help="Lemonade address (default: %(default)s)"
    )
    ap.add_argument(
        "--out",
        default=None,
        help="where to write bisect.jsonl (default: next to the results file)",
    )
    a = ap.parse_args(argv)
    rows = [
        json.loads(x) for x in Path(a.results).read_text(encoding="utf-8").splitlines() if x.strip()
    ]
    todo = failures(rows)
    if not todo:
        print("No FAIL rows in that file, so there is nothing to bisect.")
        return
    client = LemonadeClient(a.server)
    out = Path(a.out or Path(a.results).with_name("bisect.jsonl"))
    # Results go to a temporary file that replaces the old bisect.jsonl only once it holds at
    # least one result, so a run that cannot reach the server leaves the earlier file as it was.
    tmp = out.with_name(out.name + ".tmp")
    written = 0
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            for f in todo:
                r = bisect_one(client, f)
                fh.write(json.dumps(r) + "\n")
                fh.flush()
                written += 1
                print(f"{f['model']} on {f['engine']}, {f['check']}:\n   {r['verdict']}")
                if r.get("launch_command"):
                    print(f"   process: {' '.join(r['launch_command'])}")
    except OSError as e:
        raise SystemExit(
            f"Could not reach Lemonade at {a.server}: {' '.join(str(e).split())[:300]}"
        ) from None
    except ServerError as e:
        raise SystemExit(
            f"Lemonade at {a.server} answered with an error: {' '.join(str(e).split())[:300]}"
        ) from None
    finally:
        if written:
            os.replace(tmp, out)
        else:
            tmp.unlink(missing_ok=True)
    print(f"\nDetails: {out}")


if __name__ == "__main__":
    main()
