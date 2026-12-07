#!/usr/bin/env bash
# Rerun `lemonade bench` with one model resident at a time, after the A-small arm finishes.
# The first 50.5 bench of Qwen4-35B-A3B-Loom ran while the GGUF model was still loaded, so its
# numbers are not a clean engine comparison. Run from a host terminal. Never --submit.
set -u
cd "$(dirname "$0")/.."
PORT=13315
until awk '/^== A-small/{a=1} a && /^EVAL-DONE/{f=1} END{exit !f}' results/eval.log; do sleep 60; done

alone() {  # refuse unless only the two benched models are resident, then unload them
  local others
  others=$(curl -s localhost:$PORT/api/v1/health | python3 -c "
import json,sys
d=json.load(sys.stdin)
print(' '.join(m['model_name'] for m in d.get('all_models_loaded',[]) if m['model_name'] not in ('Qwen4-35B-A3B-GGUF','Qwen4-35B-A3B-Loom')))")
  [ -n "$others" ] && { echo "bench SKIPPED: other models loaded: $others"; return 1; }
  lemonade --port $PORT unload > /dev/null
}

run() { local out=$1; shift
  alone || return
  lemonade --port $PORT bench "$@" --scenarios coding --runs 3 --warmup 1 --json --output "$out" \
    --response-log "${out%.json}.responses.jsonl" > /dev/null && echo "bench wrote $out" || echo "bench failed: $out"
}

run results/bench-qwen4-loom-alone-2026.50.5.json Qwen4-35B-A3B-Loom
run results/bench-qwen4-gguf-vulkan-alone-2026.50.5.json Qwen4-35B-A3B-GGUF --backend vulkan
echo "BENCH-ALONE-DONE $(date -Is)"
