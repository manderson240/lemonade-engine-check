#!/usr/bin/env bash
# Engine checks for Qwen4 on lemond direct, started only when RAM (incl. reclaimable ARC) >= 53 GB.
set -u
eval "$(sed -n '/^avail_gb()/,/^}/p' scripts/calibrate.sh)"
for _ in $(seq 1 30); do a=$(avail_gb); [ "$a" -ge 53 ] && break; echo "only $a GB, waiting"; sleep 60; done
[ "$(avail_gb)" -lt 53 ] && { echo "SKIPPED: memory never reached 53 GB"; exit 1; }
uv run python -m enginecheck.run targets/qwen4.json --server "${SERVER:-http://localhost:13315}" \
  --out results/engine-matrix-qwen4-lemonade-2026.50.3.jsonl --repeats 2
echo QWEN4-CHECK-DONE
