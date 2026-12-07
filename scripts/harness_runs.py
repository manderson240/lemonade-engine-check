"""Run each coding agent harness on each pair with one read-only task, and save what happened.

Story 1 AC 4 and 7 (stories/harnesses-and-inference-types.md). The predictions were committed
first, in results/published/harness-study/predictions.json. This script never reads them.

Every run gets a fresh scratch HOME, so no harness writes to the real ~/.pi, ~/.config/opencode
or ~/.codex. Only the harness's config for Lemonade is copied in, with the pair's model added.
Each run is capped. A timeout is its own outcome, never folded into pass or fail.

Memory: a pair is loaded only if no model of that name is resident, and only that pair is
unloaded afterwards. A pair that another client loaded (Qwen3-0.6B) is used as it is and never
loaded or unloaded. Hermes Agent is not run: it runs from its own home folder, here a live bot.

Usage: python3 scripts/harness_runs.py [--only codex,pi,opencode] [--pairs 4b-vulkan,4b-loom,0.6b]
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

LEMOND = "http://localhost:13315"
ROUTER = "http://127.0.0.1:13305/v1"
OUT = Path("results/published/harness-study/runs")
# Not under /tmp: codex refuses to place its sandbox helper in a temp dir (control attempt 1).
SCRATCH = Path("build/harness-scratch").resolve()
TASK = (
    "How many .txt files are in the current directory? Use a shell command to check, "
    "then answer with the number."
)
CAP_S = 300
PAIRS = {
    "4b-vulkan": ("Qwen3-4B-GGUF", {"ctx_size": 32768, "llamacpp_backend": "vulkan"}),
    "4b-loom": ("Qwen3-4B-Loom", {"ctx_size": 32768}),
    "0.6b": ("Qwen3-0.6B-GGUF", None),  # None: must already be resident, never loaded by me
}
NOT_RUN = {
    "hermes agent": "not run: Hermes Agent runs from its own home folder, here the home of a live bot, so any run writes there",
    "claude code": "predicted only: no headless runs of this harness (a standing rule of this project)",
}


def post(path: str, body: dict, timeout: float = 1800) -> dict:
    req = urllib.request.Request(
        LEMOND + path, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def resident() -> dict[str, dict]:
    with urllib.request.urlopen(LEMOND + "/api/v1/health", timeout=10) as r:
        d = json.load(r)
    return {m["model_name"]: m.get("recipe_options", {}) for m in d.get("all_models_loaded", [])}


def scratch(model: str) -> tuple[Path, Path]:
    SCRATCH.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="harness-", dir=SCRATCH))
    work, home = root / "work", root / "home"
    work.mkdir()
    for n in ("a", "b", "c"):
        (work / f"{n}.txt").write_text(n + "\n")
    (home / ".pi/agent").mkdir(parents=True)
    (home / ".config/opencode").mkdir(parents=True)
    pi = {
        "providers": {
            "Lemonade": {
                "api": "openai-completions",
                "apiKey": "lemonade",
                "baseUrl": ROUTER,
                "models": [{"id": model}],
            }
        }
    }
    (home / ".pi/agent/models.json").write_text(json.dumps(pi))
    oc = {
        "$schema": "https://opencode.ai/config.json",
        "provider": {
            "lemonade": {
                "npm": "@ai-sdk/openai-compatible",
                "options": {"baseURL": ROUTER, "apiKey": "lemonade"},
                "models": {model: {"name": model}},
            }
        },
    }
    (home / ".config/opencode/opencode.json").write_text(json.dumps(oc))
    return work, home


def command(harness: str, model: str, work: Path) -> list[str]:
    if harness == "codex":
        # The exact codex arguments `lemonade launch codex` logged (control attempt 2), run directly:
        # through the launcher, Lemonade reloaded the pinned pair at ctx 16384, not the checked 32768.
        provider = (
            "model_providers.lemonade={ name='Lemonade', base_url='http://127.0.0.1:13305/v1', "
            "wire_api='responses', env_key='OPENAI_API_KEY', requires_openai_auth=false, "
            "supports_websockets=false }"
        )
        cfg = [
            provider,
            'model_provider="lemonade"',
            "show_raw_agent_reasoning=true",
            'web_search="disabled"',
            "analytics.enabled=false",
            "feedback.enabled=false",
        ]
        return [
            "codex",
            *[a for c in cfg for a in ("-c", c)],
            "-m",
            model,
            "exec",
            "--skip-git-repo-check",
            "-s",
            "read-only",
            "--json",
            TASK,
        ]
    if harness == "pi":
        return [
            "pi",
            "-p",
            "--mode",
            "json",
            "--no-session",
            "--provider",
            "Lemonade",
            "--model",
            model,
            TASK,
        ]
    if harness == "opencode":
        return [
            "opencode",
            "run",
            "--format",
            "json",
            "--dir",
            str(work),
            "-m",
            f"lemonade/{model}",
            TASK,
        ]  # --dir: without it the command ran outside the work folder (control attempt 1)
    raise ValueError(harness)


def events(stdout: str) -> list[dict]:
    out = []
    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            with contextlib.suppress(json.JSONDecodeError):
                out.append(json.loads(line))
    return out


def walk(x):
    if isinstance(x, dict):
        yield x
        for v in x.values():
            yield from walk(v)
    elif isinstance(x, list):
        for v in x:
            yield from walk(v)


def parse(harness: str, stdout: str) -> tuple[list[str], str]:
    """Shell commands the harness actually ran, and its last assistant text, from its JSON events."""
    cmds, final = [], ""
    for e in events(stdout):
        for d in walk(e):
            t = str(d.get("type", ""))
            if t == "command_execution" and isinstance(d.get("command"), str):
                cmds.append(d["command"])  # codex item
            elif str(d.get("tool") or d.get("toolName") or d.get("name") or "").lower() == "bash":
                for k in ("input", "args", "arguments", "state"):
                    v = d.get(k)
                    v = v.get("input", v) if isinstance(v, dict) else v
                    if isinstance(v, dict) and isinstance(v.get("command"), str):
                        cmds.append(v["command"])
                        break
            if (
                t in ("agent_message", "text")
                and isinstance(d.get("text"), str)
                and d["text"].strip()
            ):
                final = d["text"]
            elif d.get("role") == "assistant" and isinstance(d.get("content"), list):
                txt = " ".join(
                    c.get("text", "")
                    for c in d["content"]
                    if isinstance(c, dict) and c.get("type") == "text"
                )
                if txt.strip():
                    final = txt
    return list(dict.fromkeys(cmds)), final


def judge(harness: str, stdout: str, code: int | None) -> dict:
    """Worked = exit 0, at least one shell command run, and the final assistant text says 3.

    Every cell is also hand checked against its raw file before it goes in the table."""
    cmds, final = parse(harness, stdout)
    says_three = bool(re.search(r"(?<![\w.])(3|three)(?![\w.])", final, re.I))
    if code is None:
        outcome = "timeout"
    elif code == 0 and cmds and says_three:
        outcome = "worked"
    else:
        outcome = "failed"
    return {
        "outcome": outcome,
        "exit": code,
        "shell_commands": cmds,
        "final_text": final[-600:],
        "answer_says_3": says_three,
    }


def journal(since: str, until: str) -> list[str]:
    """lemond lines for the run window: requests, prompt sizes, context errors. Other clients'
    requests can appear in the same window."""
    p = subprocess.run(
        [
            "journalctl",
            "-u",
            "lemond",
            "--since",
            since,
            "--until",
            until,
            "--no-pager",
            "-o",
            "cat",
        ],
        capture_output=True,
        text=True,
    )
    keep = re.compile(r"POST /|n_tokens = [1-9]|prompt|exceeds|error", re.I)
    return [ln for ln in p.stdout.splitlines() if keep.search(ln)][-80:]


def run_cell(pair: str, harness: str, model: str) -> dict:
    work, home = scratch(model)
    env = {
        **os.environ,
        "HOME": str(home),
        "OPENAI_API_KEY": "lemonade",
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local/share"),
        "XDG_STATE_HOME": str(home / ".local/state"),
    }
    cmd = command(harness, model, work)
    before = resident().get(model)
    t0 = time.time()
    since = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        p = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True, timeout=CAP_S)
        stdout, out, code = p.stdout, p.stdout + "\n--- stderr ---\n" + p.stderr, p.returncode
    except subprocess.TimeoutExpired as e:
        out = (
            (e.stdout or b"").decode(errors="replace")
            if isinstance(e.stdout, bytes)
            else (e.stdout or "")
        )
        out += "\n--- stderr ---\n" + (
            (e.stderr or b"").decode(errors="replace")
            if isinstance(e.stderr, bytes)
            else (e.stderr or "")
        )
        code = None
        stdout = out.split("\n--- stderr ---\n")[0]
    until = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    raw = OUT / f"{pair}-{harness.replace(' ', '-')}.raw.txt"
    raw.write_text(out)
    rec = {
        "pair": pair,
        "harness": harness,
        "model": model,
        "task": TASK,
        "command": " ".join(cmd),
        "seconds": round(time.time() - t0, 1),
        "cap_s": CAP_S,
        "recipe_options_before": before,
        "recipe_options_after": resident().get(model),
        "endpoint": ROUTER
        + " (the router users hit; the checks ran against lemond "
        + LEMOND
        + ")",
        **judge(harness, stdout, code),
        "raw_file": str(raw),
        "server_log": journal(since, until),
    }
    shutil.rmtree(work.parent, ignore_errors=True)
    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="codex,pi,opencode")
    ap.add_argument("--pairs", default=",".join(PAIRS))
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().isoformat(timespec="seconds")
    for pair in a.pairs.split(","):
        model, opts = PAIRS[pair]
        loaded_by_me = False
        if opts is None:
            if model not in resident():
                print(f"{pair}: {model} is not resident, not run (I never load it)")
                continue
        elif model not in resident():
            post("/api/v1/load", {"model_name": model, **opts})
            loaded_by_me = True
        try:
            for h in a.only.split(","):
                rec = {**run_cell(pair, h, model), "run_at": stamp}
                (OUT / f"{pair}-{h.replace(' ', '-')}.json").write_text(json.dumps(rec, indent=1))
                print(
                    f"{pair:10} {h:9} {rec['outcome']:8} exit={rec['exit']} shell={len(rec['shell_commands'])} "
                    f"three={rec['answer_says_3']} {rec['seconds']}s",
                    flush=True,
                )
        finally:
            if loaded_by_me:
                post("/api/v1/unload", {"model_name": model}, timeout=120)
    (OUT / "not-run.json").write_text(json.dumps(NOT_RUN, indent=1))


if __name__ == "__main__":
    main()
