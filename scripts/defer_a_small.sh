#!/usr/bin/env bash
# EVAL.md amendment 2026-12-05: stop the eval when arm A-small is about to start, mark the eval done
# so the 50.5 upgrade and engine matrix go next, then run A-small alone after the matrix.
# Run from a host terminal (the agent sandbox cannot see or signal host processes).
set -u
cd "$(dirname "$0")/.."
until grep -q "^== A-small " results/eval.log; do
  grep -q "^EVAL-DONE" results/eval.log && { echo "eval finished before A-small; nothing to defer"; exit 0; }
  sleep 20
done
pkill -TERM -f "scripts/eval.sh"; pkill -INT -f "agent.humaneval.*--arm A-small"
sleep 5; pkill -f "agent.humaneval.*--arm A-small"
echo "EVAL-DONE $(date -Is) (A-small deferred, EVAL.md amendment 2026-12-05)" >> results/eval.log
echo "eval stopped before A-small; waiting for MATRIX-DONE"
until grep -qE "^MATRIX-DONE" results/matrix-50.5.log 2>/dev/null; do sleep 60; done
ONLY=A-small bash scripts/eval.sh 2>&1 | tee -a results/eval.log
