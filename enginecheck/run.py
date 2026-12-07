"""Run the checks across engines and save one JSON line per check run.

A target is one model loaded on one backend, for example Qwen3-4B-GGUF on
llamacpp:rocm. Targets come from a small JSON file (see targets/*.json).
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import time
from pathlib import Path

from .checks import CHECKS, run_check
from .client import LemonadeClient, ServerError
from .power import PowerSampler


def _engine_build(binary: str | None) -> str | None:
    """Backend build tag from Lemonade's version.txt beside (or above) the binary."""
    if not binary:
        return None
    for d in Path(binary).parents[:3]:
        v = d / "version.txt"
        if v.is_file():
            return v.read_text(encoding="utf-8").strip() or None
    return None


def _reported_build(client: LemonadeClient, binary: str | None) -> str | None:
    """Backend version as the server reports it, for a binary at .../bin/<recipe>/<backend>/."""
    parts = Path(binary).parts if binary else ()
    if "bin" not in parts or len(parts) < parts.index("bin") + 3:
        return None
    i = parts.index("bin")
    recipe, backend = parts[i + 1], parts[i + 2].split("-")[0]
    # Versioned install dirs (rocm-stable/llama-b12973, loom/releases/v0.3.0) name the build.
    for seg in parts[i + 2 : -1]:
        m = re.search(r"(b\d{4,}|v\d+\.\d+\.\d+)$", seg)
        if m:
            return m.group(1)
    try:
        info = client.get_json("/api/v1/system-info")
    except (OSError, ServerError):
        return None
    be = ((info.get("recipes") or {}).get(recipe) or {}).get("backends", {}).get(backend) or {}
    return be.get("version")


def _recipe_build(client: LemonadeClient, recipe: str | None) -> str | None:
    """Build of a recipe launched by name (e.g. system FLM): only if one backend is installed."""
    if not recipe:
        return None
    try:
        info = client.get_json("/api/v1/system-info")
    except (OSError, ServerError):
        return None
    backends = ((info.get("recipes") or {}).get(recipe) or {}).get("backends") or {}
    installed = [b for b in backends.values() if b.get("state") == "installed" and b.get("version")]
    return installed[0]["version"] if len(installed) == 1 else None


def _provenance(client: LemonadeClient, model: str) -> dict:
    """Which binary, device and build actually served this model."""
    try:
        health = client.health()
    except (OSError, ServerError):
        return {}
    server_version = health.get("version")
    for m in health.get("all_models_loaded") or []:
        if m.get("model_name") == model:
            cmd = m.get("launch_command") or []
            weights = None
            for flag in ("-m", "--model"):
                if flag in cmd and cmd.index(flag) + 1 < len(cmd):
                    p = Path(cmd[cmd.index(flag) + 1])
                    try:
                        weights = str(p.resolve()) if p.exists() else str(p)
                    except PermissionError:  # the store is readable only by the lemonade user
                        weights = str(p)
            return {
                "server_version": server_version,
                "engine_build": _engine_build(cmd[0] if cmd else None)
                or _reported_build(client, cmd[0] if cmd else None)
                or _recipe_build(client, m.get("recipe")),
                "recipe": m.get("recipe"),
                "device": m.get("device"),
                "binary": cmd[0] if cmd else None,
                "checkpoint": m.get("checkpoint"),
                "weights": weights,
            }
    return {"server_version": server_version}


def run_target(
    client: LemonadeClient,
    target: dict,
    checks: list[str],
    repeats: int,
    out,
    power: PowerSampler | None = None,
) -> None:
    label, model = target["label"], target["model"]
    opts = target.get("load_options", {})
    print(f"\n== {label}  ({model} {opts})", flush=True)
    t0 = time.perf_counter()
    try:
        client.load(model, **opts)
    except (OSError, ServerError) as e:
        print(f"   load failed: {e}", flush=True)
        out.write(
            json.dumps(
                {
                    "target": label,
                    "model": model,
                    "check": "_load",
                    "status": "ERROR",
                    "detail": str(e)[:300],
                    "repeat": 0,
                }
            )
            + "\n"
        )
        out.flush()
        return
    load_s = time.perf_counter() - t0
    # From here the model is ours: unload it however the checks end, Ctrl-C and crashes included.
    try:
        _check_loaded(client, target, checks, repeats, out, power, load_s)
    finally:
        if target.get("unload", True):
            try:
                client.unload(model)
            except (OSError, ServerError) as e:
                print(f"   unload failed: {e}", flush=True)


def _check_loaded(client, target, checks, repeats, out, power, load_s) -> None:
    label, model = target["label"], target["model"]
    opts = target.get("load_options", {})
    prov = _provenance(client, model)
    print(f"   loaded in {load_s:.1f}s via {prov.get('binary')}", flush=True)
    for name in checks:
        for i in range(repeats):
            w0 = time.monotonic()
            r = run_check(name, client, model)
            energy = power.window(w0, time.monotonic()) if power else {}
            row = {
                "target": label,
                "model": model,
                "family": target.get("family", model),
                "repeat": i,
                "load_s": round(load_s, 2),
                "load_options": opts,
                **prov,
                **r.to_dict(),
                **energy,
                "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
            out.write(json.dumps(row) + "\n")
            out.flush()
            print(f"   {name:18s} {r.status:11s} {r.seconds:6.2f}s  {r.detail[:90]}", flush=True)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Check agent critical behaviour of Lemonade engines.")
    ap.add_argument("targets", help="JSON file with a list of targets")
    ap.add_argument("--server", default="http://localhost:13305")
    ap.add_argument("--out", default="results/results.jsonl")
    ap.add_argument("--checks", default=",".join(CHECKS), help="comma separated subset of checks")
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--only", default="", help="comma separated target labels to run")
    args = ap.parse_args(argv)

    targets = json.loads(Path(args.targets).read_text(encoding="utf-8"))
    if args.only:
        keep = set(args.only.split(","))
        targets = [t for t in targets if t["label"] in keep]
    checks = [c for c in args.checks.split(",") if c]
    unknown = set(checks) - set(CHECKS)
    if unknown:
        raise SystemExit(f"unknown checks: {sorted(unknown)}")

    client = LemonadeClient(args.server)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    meta = out_path.with_suffix(".meta.json")
    meta.write_text(
        json.dumps(
            {
                "host": platform.node(),
                "machine": platform.machine(),
                "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "server": args.server,
                "checks": checks,
                "repeats": args.repeats,
                "power_sensor": str(PowerSampler().sensor),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    with out_path.open("a", encoding="utf-8") as out, PowerSampler() as power:
        if not power.available:
            print("   no amdgpu power sensor found, energy columns left empty", flush=True)
        for t in targets:
            run_target(client, t, checks, args.repeats, out, power)


if __name__ == "__main__":
    main()
