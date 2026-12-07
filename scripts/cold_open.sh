#!/usr/bin/env bash
# Replay a committed `lemonade launch codex` run from its evidence file. No server is contacted.
# Usage: scripts/cold_open.sh            the Qwen3-0.6B overflow (Codex sees only a disconnect)
#        scripts/cold_open.sh --success  the Qwen3-4B run that finished the task
set -eu
cd "$(dirname "$0")/.."
case "${1:-}" in
  "") FILE=results/published/launch-codex-qwen3-0.6b-2026.50.5.json ;;
  --success) FILE=results/published/launch-codex-qwen3-4b-2026.50.5.json ;;
  *) echo "usage: $0 [--success]" >&2; exit 2 ;;
esac
python3 - "$FILE" <<'PY'
import json
import sys

path = sys.argv[1]
d = json.load(open(path))
print(f"replayed from {path}")
print(f"Lemonade {d['server_version']}  {d['model']} on {d['engine']}  ctx {d['ctx_size']}")
print()
events = d["codex_events"]
if any(e.get("type") == "turn.failed" for e in events):
    print("Codex saw:")
    for e in events[-3:-1]:
        print("  " + e.get("message", "")[:110])
    print("The server log said:")
    line = next(x for x in d["server_log"] if "Backend returned error" in x)
    status, body = line.split("Backend returned error: ")[1].split(": ", 1)
    print(f"  HTTP {status}: {json.loads(body)['error']['message']}")
else:
    runs = [
        e["item"]
        for e in events
        if e.get("type") == "item.completed" and e["item"].get("type") == "command_execution"
    ]
    answer = [e["item"]["text"] for e in events if e.get("item", {}).get("type") == "agent_message"]
    outputs = sorted({r["aggregated_output"].strip() for r in runs})
    codes = sorted({r["exit_code"] for r in runs})
    print(f"Codex ran {len(runs)} shell commands. Outputs: {', '.join(outputs)}. Exit codes: {codes}")
    cmds = [r["command"].removeprefix("/bin/bash -lc ").strip('"') for r in runs]
    quoted = [c for c in cmds if c in answer[-1]]
    print(f"  the one its answer cites: {(quoted or cmds)[-1]}")
    print("Codex answered:")
    first = answer[-1].splitlines()[0].replace("**", "").replace("`", "").strip()
    print("  " + first[:96])
    usage = [e["usage"] for e in events if e.get("type") == "turn.completed"][-1]
    print(f"Turn input tokens: {usage['input_tokens']}   Codex: {d['exit']}")
    checks = d.get("checks", {})
    print("Stream checks on this pair:")
    for name, c in checks.items():
        print(f"  {name:17} {c['status']}")
PY
