#!/usr/bin/env bash
# Compile the verified fleet, check every route on the running server, and build the Embeddable bundle.
# Usage: scripts/build_ready.sh <extracted embeddable dir> <out dir>. Run from a host terminal: the
# bundle's private lemond needs /dev/accel for the NPU route, which the agent sandbox does not have.
# Only /api/v1/routing/validate touches the running server; registration happens in the bundle.
set -u
cd "$(dirname "$0")/.."
EMB=${1:-build/embeddable-50.5/lemonade-embeddable-2026.50.5-ubuntu-x64}
OUT=${2:-build/ready-50.5}
uv run python -m enginecheck.ready fleet/fleet-input-qwen35-qwen4.jsonl \
  --server "${SERVER:-http://localhost:13315}" \
  --cloud ollama.deepseek-v4.1-flash:cloud --cloud-url http://127.0.0.1:11434/v1 \
  --capability fleet/capability-humaneval-cal.json \
  --embeddable "$EMB" --out "$OUT" 2>&1 | tee "$OUT.log" | tail -5
echo READY-DONE
