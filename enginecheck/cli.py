"""`enginecheck`: check the models on your own Lemonade server, then route to what passed.

    enginecheck check                 # show which models and engines would be checked
    enginecheck check --run           # load each one, run the quick checks, write a report
    enginecheck check --run --json    # the same verdicts as JSON, for scripts and agents
    enginecheck bisect enginecheck-out/results.jsonl   # which layer broke each failed check
    enginecheck story enginecheck-out/results.jsonl    # the verified pairs write the report's story
    enginecheck media --out-dir media-out                # speech, vision, embeddings, image, 3D, audio round trips
    enginecheck mcp                   # an MCP server, so coding agents can ask the same

The other commands wrap the modules used to build the published results:
run, report, fleet and compare.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

from .checks import CHECKS, PASS
from .client import LemonadeClient, ServerError, default_server
from .discover import plan
from .fleet import KINDS, candidates, caveat, pick
from .harnesses import agents, agents_line
from .report import html_page, markdown, summarize
from .run import run_target

# Each of these sends 7k to 20k prompt tokens, which takes minutes on CPU, so only --full runs them.
HEAVY = ("long_context_8k", "long_context_24k", "harness_request", "responses_stream_error")
QUICK = tuple(c for c in CHECKS if c not in HEAVY)


# Total check time differences up to this many seconds are treated as noise: by default each check
# runs once, and a single run on a shared machine moves by more than this between engines.
NOISE_S = 1.0


def within_noise(best: dict, ok: list[dict]) -> list[dict]:
    """Other passing pairs the timing cannot tell apart from the pick: same size, same number of
    kinds passed, and a total check time within NOISE_S seconds."""
    t = sum(best["secs"].values())
    return [
        {
            "model": c["model"],
            "engine": c["target"],
            "check_seconds": round(sum(c["secs"].values()), 2),
        }
        for c in ok
        if c is not best
        and c["size_gb"] == best["size_gb"]
        and len(c["kinds"]) == len(best["kinds"])
        and abs(sum(c["secs"].values()) - t) <= NOISE_S
    ]


def verdicts(rows: list[dict], models: list[dict], server: str = "", goal: str = "speed") -> dict:
    """Per model and engine: each check's statuses, and the engine to use for each request kind.

    Each pick says how to use it: the OpenAI base URL, the model id, and the Lemonade load
    request that puts that model on that engine.
    """
    summary = summarize(rows)
    out: dict = {"targets": [], "use": {}, "goal": goal, "would_change": {}}
    # A pair that failed to load on every engine has no check rows, so summarize() drops it.
    seen = {(i.get("model") or f, t) for f, d in summary.items() for t, i in d["targets"].items()}
    for r in rows:
        if r["check"] == "_load" and (r["model"], r["target"]) not in seen:
            seen.add((r["model"], r["target"]))
            out["targets"].append(
                {
                    "model": r["model"],
                    "engine": r["target"],
                    "load_error": r["detail"],
                    "checks": {},
                    "all_passed": False,
                }
            )
    for fam, data in summary.items():
        for tgt, info in data["targets"].items():
            checks = {c: row[tgt]["statuses"] for c, row in data["checks"].items() if tgt in row}
            problems = {
                c: f"{row[tgt]['first_fail']['status']}: {row[tgt]['first_fail'].get('detail', '')}"[
                    :200
                ]
                for c, row in data["checks"].items()
                if tgt in row and row[tgt]["first_fail"]
            }
            out["targets"].append(
                {
                    "model": info.get("model") or fam,
                    "engine": tgt,
                    "load_error": info.get("load_error"),
                    "checks": checks,
                    "problems": problems,
                    "all_passed": bool(checks)
                    and all(s == PASS for v in checks.values() for s in v),
                    "agents": agents(checks),
                }
            )
    info = {m.get("id"): m for m in models}
    cands = candidates(summary, info)
    checked = {r["check"] for r in rows}
    run_kinds = [k for k, names in KINDS.items() if all(n in checked for n in names)]

    def how(c: dict, rank: str) -> dict:
        secs = sum(c["secs"].values())
        return {
            "model": c["model"],
            "engine": c["target"],
            "base_url": server.rstrip("/") + "/v1",
            "load": {
                "method": "POST",
                "url": server.rstrip("/") + "/api/v1/load",
                "body": {"model_name": c["model"], **c["load_options"]},
            },
            "check_seconds": round(secs, 2),
            "load_first": "send the load request once before the first chat request. Without it "
            "Lemonade loads the model with its default engine, which may not be the one checked",
            "because": f"passed {sum(k in c['kinds'] for k in run_kinds)} of the "
            f"{len(run_kinds)} kinds checked. {rank}, then the most kinds passed, then "
            f"the lowest total check time ({round(secs, 1)} s, load time not counted)",
        }

    for kind, names in KINDS.items():
        # Only kinds the run actually checked can have a route.
        if not all(n in checked for n in names):
            continue
        best = pick(cands, kind, goal=goal)
        if best:
            rank = (
                f"Goal {goal}: smallest such model"
                if goal == "speed"
                else "Goal capability: largest such model (size stands in for quality "
                "because no capability was measured for this kind)"
            )
        else:
            rank = ""
        out["use"][kind] = how(best, rank) if best else None
        out["would_change"][kind] = []
        other_goal = "capability" if goal == "speed" else "speed"
        other = pick(cands, kind, goal=other_goal)
        if other and (best is None or other["alias"] != best["alias"]):
            out["would_change"][kind].append(
                f"with goal {other_goal}: {other['model']} on {other['target']}"
            )
        if best:
            ok = [c for c in cands if kind in c["kinds"]]
            out["use"][kind]["within_noise_of"] = within_noise(best, ok)
            big = max(ok, key=lambda c: (c["size_gb"], len(c["kinds"]), -sum(c["secs"].values())))
            out["use"][kind]["largest_passing"] = (
                "same" if big is best else how(big, "largest such model")
            )
    versions = {r.get("server_version") for r in rows if r.get("server_version")}
    out["lemonade_version"] = ", ".join(sorted(versions)) or None
    return out


def _largest(u: dict) -> str:
    big = u.get("largest_passing")
    return "the same" if big == "same" else f"{big['model']} on {big['engine']}" if big else ""


def use_markdown(v: dict) -> str:
    """The recommendation, for the top of report.md and report.html."""
    lines = [
        f"Lemonade {v.get('lemonade_version') or '?'} at {v['server']}, checked {v['checked_at']}.",
        "",
        "| request kind | use | largest that passed | why |",
        "|---|---|---|---|",
    ]
    for kind, u in v["use"].items():
        lines.append(
            f"| {kind} | {u['model']} on {u['engine']} | {_largest(u)} | {u['because']}"
            + (f". Within noise of: {_noise(u)}" if _noise(u) else "")
            + " |"
            if u
            else f"| {kind} | nothing passed | | |"
        )
    changes = [
        (kind, sentence)
        for kind, sentences in v.get("would_change", {}).items()
        for sentence in sentences
    ]
    lines += ["", f"Goal: {v.get('goal', 'speed')}.", ""]
    if changes:
        lines.append("What would change the pick:")
        for kind, sentence in changes:
            lines.append(f"- {kind}: {sentence}")
        lines.append("")
    return "\n".join(lines) + "\n" + caveat(v.get("goal", "speed")) + "\n\n"


def earlier_rows(out_dir: Path, server: str, targets: list[dict], models: list[dict]) -> list[str]:
    """Rows from the last run in out_dir for pairs this run does not check again, so a second
    check of one model does not erase the others. Kept only when the last run used the same
    server and the model is still downloaded."""
    try:
        prev = json.loads((out_dir / "verdicts.json").read_text(encoding="utf-8"))
        lines = (out_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return []
    if not isinstance(prev, dict) or str(prev.get("server", "")).rstrip("/") != server.rstrip("/"):
        return []
    fresh = {(t["model"], t["label"]) for t in targets}
    have = {m.get("id") for m in models if m.get("downloaded")}
    kept = []
    for x in lines:
        try:
            r = json.loads(x)
        except ValueError:
            continue
        if (
            isinstance(r, dict)
            and r.get("model") in have
            and (r.get("model"), r.get("target")) not in fresh
        ):
            kept.append(x)
    return kept


def _noise(u: dict) -> str:
    near = u.get("within_noise_of") or []
    return ", ".join(f"{n['model']} on {n['engine']} ({n['check_seconds']} s)" for n in near)


def check(args: argparse.Namespace, client: LemonadeClient, models=None, system_info=None) -> int:
    models = models if models is not None else client.models()
    system_info = system_info if system_info is not None else client.get_json("/api/v1/system-info")
    include = [s for s in args.models.split(",") if s] if args.models else None
    targets, skipped = plan(models, system_info, args.max_gb, include)
    if getattr(args, "engines", ""):
        want = [e.lower() for e in args.engines.split(",") if e]
        targets = [t for t in targets if any(e in t["label"].lower() for e in want)]
    log = sys.stderr if args.json else sys.stdout

    on_disk = [s for s in skipped if s["reason"] != "not downloaded"]
    big = [s for s in on_disk if "above --max-gb" in s["reason"]]
    hint = ""
    if big:
        # Rounded up so the printed value really includes the largest one.
        top = math.ceil(max(float(s["reason"].split(" GB")[0]) for s in big) * 100) / 100
        n = len(big)
        hint = (
            f"{n} downloaded {'model is' if n == 1 else 'models are'} larger than --max-gb "
            f"{args.max_gb:g} (up to {top:g} GB), and coding models usually are. "
            f"Add --max-gb {top:g} to check {'it' if n == 1 else 'them'} too."
        )
        print(f"Note: {hint}", file=log)
        on_disk = [s for s in on_disk if s not in big] if not args.verbose else on_disk
    print(f"{len(targets)} model and engine pairs to check on {client.base}:", file=log)
    for t in targets:
        print(f"   {t['model']:40s} {t['label']}", file=log)
    if args.verbose:
        for s in on_disk:
            print(f"   skipped {s['model']}: {s['reason']}", file=log)
    elif on_disk:
        print(
            f"   ({len(on_disk)} other downloaded models skipped: not chat models, no installed "
            "engine, or size unknown; --verbose lists which)",
            file=log,
        )
    if include and not targets and not [s for s in on_disk if s not in big]:
        ids = sorted(m.get("id", "") for m in models if m.get("downloaded"))[:20]
        print(
            f"No downloaded model matches --models {args.models}. Downloaded: {', '.join(ids)}",
            file=log,
        )
        return 1
    if not args.run:
        print(
            "\nNothing was loaded. Add --run to check them. Each pair is loaded, checked and",
            file=log,
        )
        print(
            "unloaded in turn, so other models on this server may be unloaded too.",
            file=log,
        )
        return 0
    if not targets:
        print("Nothing to check. Try --max-gb or --models.", file=log)
        return 1

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    results = out_dir / "results.jsonl"
    names = list(CHECKS) if args.full else list(QUICK)
    kept = earlier_rows(out_dir, client.base, targets, models)
    if kept:
        print(f"Keeping {len(kept)} earlier results for pairs not checked this time.", file=log)
    with results.open("w", encoding="utf-8") as f:
        f.writelines(x + "\n" for x in kept)
        for t in targets:
            stdout, sys.stdout = sys.stdout, log  # run_target prints progress
            try:
                run_target(client, t, names, args.repeats, f)
            finally:
                sys.stdout = stdout
    rows = [json.loads(x) for x in results.read_text(encoding="utf-8").splitlines() if x.strip()]
    summary = summarize(rows)
    goal = getattr(args, "goal", "speed")
    v = {
        "server": client.base,
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        **verdicts(rows, models, client.base, goal=goal),
        # So a reader can tell later whether the server's models changed since this check.
        "downloaded_models": sorted(m.get("id") or "" for m in models if m.get("downloaded")),
    }
    v["not_checked"] = [{"model": s["model"], "reason": s["reason"]} for s in big]
    extra = len(plan(models, system_info, top, include)[0]) - len(targets) if big else 0
    if extra > 0:
        for kind, u in v["use"].items():
            # A larger model can never become the smallest pick, so under goal speed this only
            # changes kinds that have no pick yet.
            if goal == "capability" or u is None:
                v["would_change"].setdefault(kind, []).append(
                    f"with --max-gb {top:g}, {extra} more "
                    f"{'pair' if extra == 1 else 'pairs'} would be checked"
                )
    for kind, u in v["use"].items():
        if u is None:
            v.setdefault("why_none", {})[kind] = (
                f"no checked pair passed {', '.join(KINDS[kind])}"
                + (
                    f"; {len(big)} larger {'model was' if len(big) == 1 else 'models were'} not checked"
                    f" (raise max_gb)"
                    if big
                    else ""
                )
            )
    (out_dir / "verdicts.json").write_text(json.dumps(v, indent=1) + "\n", encoding="utf-8")
    (out_dir / "report.html").write_text(
        html_page(
            summary,
            "Lemonade engine check",
            intro_md=use_markdown(v),
            verdicts=v,
            caveat=caveat(v["goal"]),
        ),
        encoding="utf-8",
    )
    (out_dir / "report.md").write_text(
        "# Lemonade engine check\n\n" + use_markdown(v) + markdown(summary), encoding="utf-8"
    )
    checked = any(t["checks"] for t in v["targets"])
    if args.json:
        print(json.dumps(v, indent=1))
    else:
        print(f"\nGoal: {v['goal']}")
        print("Use for each kind of request (pick; largest that passed):")
        for kind, pickd in v["use"].items():
            print(
                f"   {kind:6s} "
                f"{pickd['model'] + ' on ' + pickd['engine'] + '; largest passing: ' + _largest(pickd) if pickd else 'nothing passed: ' + v['why_none'][kind]}"
            )
            if pickd:
                for sentence in v["would_change"].get(kind, []):
                    print(f"          would change: {sentence}")
            if pickd and _noise(pickd):
                print(f"          within noise, so as good: {_noise(pickd)}")
        first = next((u for u in v["use"].values() if u), None)
        if first:
            print(f"   why: {first['because']}")
            print(f"   {caveat(v['goal'])}")
        if hint:  # repeated here: the note above has scrolled away behind the progress lines
            print(f"   Not checked: {hint}")
        if any(s == "ERROR" for t in v["targets"] for st in t["checks"].values() for s in st):
            print(
                "   ERROR means a check could not be measured (server or connection problem), not\n"
                "   that it failed. Those pairs get no route for it. Run again, or add --repeats 3."
            )
        if any(t.get("agents") for t in v["targets"]):
            print("Which coding agent should work on each pair (from the checks above):")
            for t in v["targets"]:
                if t.get("agents"):
                    print(f"   {t['model']} on {t['engine']}: {agents_line(t['agents'])}")
        for t in v["targets"]:
            if t["load_error"]:
                print(f"   could not load {t['model']} on {t['engine']}: {t['load_error'][:120]}")
        print(f"\nReport: {out_dir / 'report.html'}   Raw results: {results}")
        print(
            f"Router policy: enginecheck fleet {results} --server {client.base}"
            + (" --goal capability" if goal == "capability" else "")
        )
    if not checked:
        print("No pair could be loaded, so nothing was checked.", file=log)
    return 0 if checked else 2


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    sub = {
        n: n
        for n in ("run", "report", "fleet", "compare", "bisect", "story", "media", "mcp", "serve")
    }
    if argv and argv[0] in sub:
        import importlib

        importlib.import_module(f"enginecheck.{sub[argv[0]]}").main(argv[1:])
        return
    ap = argparse.ArgumentParser(
        prog="enginecheck",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser(
        "check",
        help="check the models on your Lemonade server",
        description="Check each downloaded chat model on each installed Lemonade engine with "
        "agent checks: " + ", ".join(QUICK) + " (--full adds long_context_8k, "
        "long_context_24k, harness_request and responses_stream_error, about 7k, 20k, 20k and "
        "40k prompt tokens). Then print which model and engine "
        "to use for tool calls, JSON and chat.",
        epilog="examples:\n  enginecheck check                      show the plan, load nothing\n"
        "  enginecheck check --models qwen3-0.6b --run\n"
        "  enginecheck check --models qwen,gemma --run --json > verdicts.json",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    c.add_argument(
        "--server",
        default=default_server(),
        help="Lemonade address (default: %(default)s, from LEMONADE_HOST and LEMONADE_PORT)",
    )
    c.add_argument(
        "--run",
        action="store_true",
        help="load and check (default: only show the plan)",
    )
    c.add_argument(
        "--engines",
        default="",
        help="only engines whose label contains one of these comma separated parts, e.g. vulkan,loom",
    )
    c.add_argument(
        "--models",
        default="",
        help="only models whose name contains one of these comma separated parts (case insensitive; default: all)",
    )
    c.add_argument(
        "--max-gb",
        type=float,
        default=8.0,
        help="skip models larger than this many GB (default: %(default)s)",
    )
    c.add_argument(
        "--goal",
        choices=("speed", "capability"),
        default="speed",
        help="pick the smallest passing model for speed, or the largest for capability "
        "(default: %(default)s)",
    )
    c.add_argument("--full", action="store_true", help="all checks, including long context")
    c.add_argument(
        "--repeats",
        type=int,
        default=1,
        help="run each check this many times (default: %(default)s)",
    )
    c.add_argument(
        "--out-dir",
        default="enginecheck-out",
        help="where results, verdicts and reports go (default: %(default)s)",
    )
    c.add_argument("--json", action="store_true", help="print verdicts as JSON on stdout")
    c.add_argument(
        "--verbose", action="store_true", help="list the downloaded models skipped, and why"
    )
    about = {
        "run": "check model and engine pairs listed in a targets file",
        "report": "turn results.jsonl into report.html and report.md",
        "fleet": "compile results into a Lemonade collection.router policy",
        "compare": "diff two runs and label what changed underneath each verdict",
        "bisect": "for each failed check, test it through Lemonade and on the engine process directly, to say which layer broke",
        "media": "speech, transcription, embeddings, vision, image, 3D and audio generation, each checked by a round trip",
        "story": "each pair that passed json_schema writes a short account of the check, and a story with a number not in the facts is rejected",
        "mcp": "serve plan, check and verdicts as an MCP server for coding agents",
        "serve": "a live local web page that plans, runs and reports the engine check",
    }
    for name in sub:
        sp.add_parser(name, help=f"{about[name]} (see enginecheck {name} --help)")
    args = ap.parse_args(argv)
    try:
        raise SystemExit(check(args, LemonadeClient(args.server)))
    except OSError as e:
        raise SystemExit(
            f"Could not reach Lemonade at {args.server}: {e}\n"
            "Is Lemonade running? Pass --server http://HOST:PORT, or set LEMONADE_HOST and LEMONADE_PORT."
        ) from None
    except ServerError as e:
        raise SystemExit(f"Lemonade at {args.server} answered with an error: {e}") from None
    except (ValueError, KeyError, TypeError) as e:
        raise SystemExit(
            f"Lemonade at {args.server} sent data this version does not understand: "
            f"{type(e).__name__}: {e}"
        ) from None


if __name__ == "__main__":
    main()
