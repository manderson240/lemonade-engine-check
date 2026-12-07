#!/usr/bin/env bash
# Pre-registered eval (EVAL.md, amendment 2026-12-04): HumanEval/40 to 163, arms run serially,
# fastest first, each after 30 s of idle power. Grades each arm with EvalPlus when it finishes.
set -u
cd "$(dirname "$0")/.."
SERVER=${SERVER:-http://localhost:13315}
OUT=${OUT:-results/humaneval-eval}
eval "$(sed -n '/^avail_gb()/,/^}/p' scripts/calibrate.sh)"

# label | router | max cloud calls | GB of free memory needed first (0 = cloud only)
ARMS=(
  'B-strong-r1|user.Qwen4-35B-A3B-llamacpp-vulkan|0|40'
  'B-strong-r2|user.Qwen4-35B-A3B-llamacpp-vulkan|0|40'
  'C-cloud-r1|ollama.deepseek-v4.1-flash:cloud|1000|0'
  'C-cloud-r2|ollama.deepseek-v4.1-flash:cloud|1000|0'
  'D-fleet|user.Verified-Fleet|2|40'
  'E-local-fleet|user.Verified-Fleet|0|40'
  'A-small|user.Qwen3.5-4B-flm-npu|0|8'
)
for a in "${ARMS[@]}"; do
  IFS='|' read -r arm router cloud need <<<"$a"
  [ -n "${ONLY:-}" ] && [ "$arm" != "$ONLY" ] && continue
  if [ -f "$OUT/$arm/grade.json" ]; then echo "== $arm already graded, skipping"; continue; fi
  for _ in $(seq 60); do [ "$(avail_gb)" -ge "$need" ] && break; sleep 30; done
  echo "== $arm  router=$router  avail=$(avail_gb) GB  $(date -Is)"
  uv run --extra agent --extra bench python -m agent.humaneval --server "$SERVER" --router "$router" \
    --arm "$arm" --range 40-163 --max-cloud-calls "$cloud" --no-report --idle-seconds 30 --outdir "$OUT" \
    || echo "== $arm FAILED (exit $?)"
  uv run --no-project --python 3.12 --with evalplus python scripts/grade.py "$OUT/$arm" || echo "== $arm GRADE FAILED"
done
echo "EVAL-DONE $(date -Is)"
