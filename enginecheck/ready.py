"""Day-zero agent readiness: from engine checks to a verified Embeddable Lemonade bundle.

  python -m enginecheck.ready RESULTS.jsonl... --embeddable DIR [--targets T.json] ...

1. Checks (optional): run the engine checks for new targets, e.g. a model released today.
2. Fleet: compile every verified engine into aliases and a collection.router policy.
3. Routes: send one simulated request per rule to Lemonade's own routing engine
   (POST /v1/routing/validate) and require each to land on the rule the compiler meant.
4. Bundle: copy an Embeddable Lemonade release, start its private lemond, register the
   aliases and the policy through POST /v1/models/register (no downloads), re-run the
   route checks against that lemond, and stop it. Lemonade writes its own state files.
5. Report: READY.md says what passed, what was routed where and why, and what was refused.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import time
from pathlib import Path

from . import run as run_checks
from .client import LemonadeClient, ServerError
from .fleet import LONG_CHARS, STREAK_CAP, compile_fleet, model_info_from
from .report import load_rows, markdown, summarize


def route_scenarios(policy: dict) -> list[dict]:
    """One simulated request per rule, with the rule id it must match."""
    top = str(STREAK_CAP)
    cases = [
        ("default", {"prompt": "hello"}),
        (
            "tools",
            {
                "prompt": "weather?",
                "has_tools": True,
                "metadata": {"tool_error_streak": "0"},
            },
        ),
        (
            "local-step",
            {"prompt": "x", "has_tools": True, "metadata": {"tool_error_streak": "1"}},
        ),
        (
            "escalate-after-tool-errors",
            {"prompt": "x", "metadata": {"tool_error_streak": top}},
        ),
        (
            "private-step",
            {
                "prompt": "x",
                "metadata": {"consent": "denied", "tool_error_streak": top},
            },
        ),
        (
            "private-tools",
            {"prompt": "x", "has_tools": True, "metadata": {"consent": "denied"}},
        ),
        ("private", {"prompt": "x", "metadata": {"consent": "denied"}}),
        ("long-context", {"prompt": "a" * (LONG_CHARS + 1)}),
        ("json", {"prompt": "x", "metadata": {"kind": "json"}}),
    ]
    present = {r["id"] for r in policy["routing"]["rules"]} | {"default"}
    return [{"expect": rid, "request": req} for rid, req in cases if rid in present]


def check_routes(client: LemonadeClient, policy: dict) -> list[dict]:
    """Ask Lemonade's routing engine where each scenario goes; PASS only on the meant rule."""
    by_id = {r["id"]: r["route_to"] for r in policy["routing"]["rules"]}
    by_id["default"] = policy["routing"]["default_model"]
    out = []
    for case in route_scenarios(policy):
        try:
            d = client.post_json("/api/v1/routing/validate", {"policy": policy, **case["request"]})
            dec = d.get("decision", d)
            got_rule = dec.get("matched_rule") or ("default" if dec.get("default_used") else "")
            ok = got_rule == case["expect"] and dec.get("route_to") == by_id[case["expect"]]
            out.append(
                {
                    **case,
                    "status": "PASS" if ok else "FAIL",
                    "got_rule": got_rule,
                    "route_to": dec.get("route_to"),
                }
            )
        except (OSError, ServerError) as e:
            out.append({**case, "status": "ERROR", "detail": str(e)[:200]})
    return out


def _wait_up(client: LemonadeClient, seconds: float = 60) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            client.health()
            return
        except (OSError, ServerError):
            time.sleep(1)
    raise SystemExit("bundle lemond did not come up")


def build_bundle(
    embeddable: Path, out: Path, fleet: dict, port: int, cloud_url: str | None = None
) -> dict:
    """Copy the release, register the fleet in its private lemond, verify, stop."""
    bundle = out / "bundle"
    if bundle.exists():
        shutil.rmtree(bundle)
    shutil.copytree(embeddable, bundle, symlinks=True)
    cache, config = bundle / "cache", bundle / "config"
    log = (out / "bundle-lemond.log").open("w")
    proc = subprocess.Popen(
        [
            str(bundle / "lemond"),
            str(cache),
            str(config),
            "--port",
            str(port),
            "--no-broadcast",
        ],
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    client = LemonadeClient(f"http://localhost:{port}", timeout=60)
    result: dict = {"port": port, "registered": [], "errors": []}
    try:
        _wait_up(client)
        result["version"] = client.health().get("version")
        if cloud_url:
            # Only the provider's URL goes into the bundle; its key stays in the user's environment.
            provider = fleet["policy"]["components"][-1].split(".", 1)[0]
            body = {
                "backend": "cloud",
                "provider": provider,
                "base_url": cloud_url,
                "allow_insecure_http": cloud_url.startswith("http://"),
            }
            if "127.0.0.1" in cloud_url or "localhost" in cloud_url:
                # Lemonade only discovers providers that have a key. A local Ollama daemon
                # ignores it, so a placeholder is sent; lemond keeps it in memory, never on disk.
                body["api_key"] = "ollama"
            client.post_json("/api/v1/install", body)
            result["cloud_provider"] = {"name": provider, "base_url": cloud_url}
        for body in [*fleet["aliases"], fleet["policy"]]:
            for attempt in range(
                10
            ):  # a new cloud provider's models are discovered shortly after install
                try:
                    client.post_json("/api/v1/models/register", body)
                    result["registered"].append(body["model_name"])
                    break
                except (OSError, ServerError) as e:
                    if attempt == 9 or "not registered" not in str(e):
                        result["errors"].append(f"{body['model_name']}: {str(e)[:200]}")
                        break
                    time.sleep(2)
        result["routes"] = check_routes(client, fleet["policy"])
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
    result["files"] = sorted(str(p.relative_to(bundle)) for p in config.rglob("*.json"))
    return result


def pins(embeddable: Path, summaries: dict) -> list[dict]:
    """Does the bundle download the engine builds that were verified?"""
    bv = json.loads((embeddable / "resources" / "backend_versions.json").read_text())
    rows = []
    for fam, data in summaries.items():
        for tgt, info in data["targets"].items():
            if "load_error" in info or not info.get("engine_build"):
                continue
            recipe, _, backend = tgt.partition(":")
            pinned = (bv.get(recipe) or {}).get(backend)
            if pinned is None and recipe == "flm":
                pinned = (bv.get("flm") or {}).get("npu")
            rows.append(
                {
                    "family": fam,
                    "target": tgt,
                    "verified": info["engine_build"],
                    "pinned": pinned,
                }
            )
    return rows


def report(
    out: Path,
    summaries: dict,
    fleet: dict,
    routes: list[dict],
    bundle: dict | None,
    pin_rows: list[dict],
) -> str:
    L = ["# Agent readiness report", ""]
    L += [
        "## Routes compiled from the evidence",
        "",
        "| Request | Goes to | Why |",
        "|---|---|---|",
    ]
    for r in fleet["policy"]["routing"]["rules"]:
        L.append(f"| {r['id']} | `{r['route_to']}` | {r.get('outputs', {}).get('reason', '')} |")
    L.append(
        f"| anything else | `{fleet['policy']['routing']['default_model']}` | default: verified for plain chat |"
    )
    L += [
        "",
        "## Each route checked by Lemonade's routing engine",
        "",
        "| Scenario | Result | Rule matched | Model |",
        "|---|---|---|---|",
    ]
    for r in routes:
        L.append(
            f"| {r['expect']} | {r['status']} | {r.get('got_rule', '')} | `{r.get('route_to', '')}` |"
        )
    if bundle:
        L += [
            "",
            "## Embeddable Lemonade bundle",
            "",
            f"lemond {bundle.get('version')} in `bundle/`, registered: "
            + ", ".join(f"`{n}`" for n in bundle["registered"])
            + ".",
        ]
        if bundle["errors"]:
            L += ["", "Registration errors:", *[f"- {e}" for e in bundle["errors"]]]
        L += [
            "",
            "Each route checked again by the bundle's own lemond:",
            "",
            "| Scenario | Result | Rule matched | Model |",
            "|---|---|---|---|",
        ]
        for r in bundle.get("routes", []):
            L.append(
                f"| {r['expect']} | {r['status']} | {r.get('got_rule', '')} | `{r.get('route_to', '')}` |"
            )
        L += [
            "",
            "| Engine | Verified build | Bundle downloads | Match |",
            "|---|---|---|---|",
        ]
        for p in pin_rows:
            L.append(
                f"| {p['family']} on {p['target']} | {p['verified']} | {p['pinned']} | {'yes' if p['verified'] == p['pinned'] else 'NO'} |"
            )
        L += [
            "",
            "Start it with `bundle/lemond bundle/cache bundle/config --port 13305`. Weights download on first load.",
        ]
    refused = [c for c in fleet["candidates"] if not c["kinds"]]
    if refused:
        L += [
            "",
            "## Refused (passed no request kind)",
            *[f"- `{c['alias']}`" for c in refused],
        ]
    L += ["", "## Engine check matrix", "", markdown(summaries)]
    text = "\n".join(L) + "\n"
    (out / "READY.md").write_text(text)
    return text


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description="Engine checks to a verified Embeddable Lemonade bundle."
    )
    ap.add_argument("results", nargs="*", help="existing engine check results (jsonl)")
    ap.add_argument("--targets", help="run the engine checks for these targets first")
    ap.add_argument("--server", default="http://localhost:13305")
    ap.add_argument("--cloud", default=None)
    ap.add_argument("--capability", default=None)
    ap.add_argument("--name", default="user.Verified-Fleet")
    ap.add_argument("--embeddable", type=Path, help="extracted Embeddable Lemonade release")
    ap.add_argument("--bundle-port", type=int, default=13399)
    ap.add_argument(
        "--cloud-url",
        help="the cloud provider's base URL to register in the bundle (no key)",
    )
    ap.add_argument("--out", type=Path, default=Path("build/ready"))
    args = ap.parse_args(argv)

    args.out.mkdir(parents=True, exist_ok=True)
    results = list(args.results)
    if args.targets:
        checks_out = args.out / "checks.jsonl"
        run_checks.main([args.targets, "--server", args.server, "--out", str(checks_out)])
        results.append(str(checks_out))
    if not results:
        raise SystemExit("no engine check results: pass result files or --targets")

    summaries = summarize(load_rows(results))
    client = LemonadeClient(args.server)
    models = {
        i["model"] for d in summaries.values() for i in d["targets"].values() if i.get("model")
    }
    capability = json.loads(Path(args.capability).read_text()) if args.capability else None
    fleet = compile_fleet(
        summaries, model_info_from(client, models), args.cloud, 3, args.name, capability
    )
    (args.out / "fleet.json").write_text(json.dumps(fleet, indent=2) + "\n")
    if any(i["severity"] == "error" for i in fleet["amd_validator"]):
        raise SystemExit("the AMD offline validator found errors; see fleet.json")

    routes = check_routes(client, fleet["policy"])
    bundle = pin_rows = None
    if args.embeddable:
        bundle = build_bundle(
            args.embeddable,
            args.out,
            fleet,
            args.bundle_port,
            args.cloud_url if args.cloud else None,
        )
        pin_rows = pins(args.embeddable, summaries)
    report(args.out, summaries, fleet, routes, bundle, pin_rows or [])
    (args.out / "ready.json").write_text(
        json.dumps({"routes": routes, "bundle": bundle, "pins": pin_rows}, indent=2) + "\n"
    )

    bad = [r for r in routes + ((bundle or {}).get("routes") or []) if r["status"] != "PASS"]
    print(
        f"routes: {len(routes) - len([r for r in routes if r['status'] != 'PASS'])}/{len(routes)} PASS on {args.server}"
    )
    if bundle:
        br = bundle.get("routes") or []
        print(
            f"bundle: registered {len(bundle['registered'])}, errors {len(bundle['errors'])}, routes {sum(r['status'] == 'PASS' for r in br)}/{len(br)} PASS"
        )
    print(f"report: {args.out / 'READY.md'}")
    if bad or (bundle and bundle["errors"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
