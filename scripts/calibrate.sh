#!/usr/bin/env bash
# Calibration on HumanEval/0-39 (never the eval split): each candidate model alone through the agent,
# loaded with the engine it was verified on. Per-model solve rates feed `fleet --capability`.
# One model at a time; a load starts only while RAM available >= the model's size + 16 GB.
# Fields: model | load options | GB needed (weights + 16 GB floor).
set -u
# The sandbox writes each submission to a temp dir; a full /tmp would fail every test silently.
export TMPDIR=${CAL_TMPDIR:-$HOME/.cache/lemonade-engine-check-tmp}
mkdir -p "$TMPDIR"
SERVER=${SERVER:-http://localhost:13315}
OUT=${OUT:-results/humaneval-cal}
CANDIDATES=(
  'Qwen4-35B-A3B-GGUF|{"ctx_size":32768,"llamacpp_backend":"vulkan"}|53'
  'Qwen3.5-4B-GGUF|{"ctx_size":32768,"llamacpp_backend":"vulkan"}|24'
  'qwen3.5-4b-FLM|{"ctx_size":32768}|24'
)
# MemAvailable plus the ZFS ARC above its minimum: Linux leaves the ARC out of MemAvailable,
# but ZFS shrinks it to c_min under memory pressure, so that part is reclaimable.
avail_gb() {
  awk '/MemAvailable/{m=$2*1024} END{a=0
    while ((getline l < "/proc/spl/kstat/zfs/arcstats") > 0) { split(l, f, " ")
      if (f[1]=="size") s=f[3]; if (f[1]=="c_min") c=f[3] }
    if (s > c) a = s - c; print int((m + a) / 1073741824)}' /proc/meminfo
}
for c in "${CANDIDATES[@]}"; do
  IFS='|' read -r model opts need <<<"$c"
  [ -n "${ONLY:-}" ] && [ "$model" != "$ONLY" ] && continue
  for _ in $(seq 1 30); do
    avail=$(avail_gb)
    [ "$avail" -ge "$need" ] && break
    echo "$model: only ${avail} GB available, waiting"; sleep 60
  done
  [ "$avail" -lt "$need" ] && { echo "$model: SKIPPED, memory never reached $need GB"; continue; }
  body=$(python3 -c "import json,sys; o=json.loads(sys.argv[2]); o['model_name']=sys.argv[1]; print(json.dumps(o))" "$model" "$opts")
  echo "$model: loading ($avail GB available) $body"
  curl -s --max-time 600 "$SERVER/api/v1/load" -H 'Content-Type: application/json' -d "$body"; echo
  uv run --extra agent --extra bench python -m agent.humaneval --server "$SERVER" --router "$model" \
    --arm "cal-$model" --range 0-39 --no-report --idle-seconds 0 --outdir "$OUT"
  curl -s -X POST "$SERVER/api/v1/unload" -H 'Content-Type: application/json' -d "{\"model_name\":\"$model\"}"; echo
done
echo CALIBRATION-DONE
