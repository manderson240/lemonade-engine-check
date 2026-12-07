#!/usr/bin/env bash
# After the 50.5 upgrade: (1) the engine matrix at the builds 50.5 pins, then
# (2) the same llama.cpp targets on upstream llama.cpp b13002, to answer "should Lemonade bump its pin?".
# The pin is restored on exit, success or not. Run from a host terminal.
set -u
cd "$(dirname "$0")/.."
LOG=results/matrix-50.5.log
NEW=b13002
SRV=http://localhost:13315
exec > >(tee -a "$LOG") 2>&1
eval "$(sed -n '/^avail_gb()/,/^}/p' scripts/calibrate.sh)"
run() { uv run python -m enginecheck.run "$@" --server "$SRV" --repeats 2; }
# Lemonade's own benchmark (docs/guide/cli.md "bench"): decode tok/s, prefill and TTFT, JSON. Never --submit.
bench() { local out=$1; shift; wait_mem 53 || { echo "bench SKIPPED: memory"; return; }
  lemonade --port 13315 bench "$@" --scenarios coding --runs 3 --warmup 1 --json --output "$out" \
    --response-log "${out%.json}.responses.jsonl" > /dev/null || echo "bench failed: $out"; echo "bench wrote $out"; }
wait_mem() { for _ in $(seq 1 30); do [ "$(avail_gb)" -ge "$1" ] && return 0; echo "only $(avail_gb) GB, waiting"; sleep 60; done; return 1; }
llama() { for s in llamacpp:vulkan llamacpp:rocm llamacpp:cpu; do lemonade --port 13315 backends install "$s" || echo "install failed: $s"; done
          lemonade --port 13315 backends | grep -E "^llamacpp |^ +(rocm|vulkan|cpu) "; }

until grep -q "^UPGRADE-DONE" results/upgrade-50.5.log; do
  grep -q "^UPGRADE-FAILED" results/upgrade-50.5.log && { echo "MATRIX-SKIPPED upgrade failed"; exit 1; }
  sleep 60
done
true

echo "== 50.5 matrix at shipped pins $(date -Is)"
run targets/qwen3-4b.json --only llamacpp:rocm,llamacpp:vulkan,llamacpp:cpu,loom:hrx,flm:npu \
  --out results/engine-matrix-qwen3-4b-lemonade-2026.50.5.jsonl
run targets/qwen3.5-4b.json --only llamacpp:vulkan,flm:npu --out results/engine-matrix-qwen3.5-4b-lemonade-2026.50.5.jsonl
# Only engines whose weights are already on disk: no unapproved multi-GB download mid-run.
Q4=$(curl -s "$SRV/api/v1/models?show_all=true" | python3 -c "
import sys,json
have={m['id'] for m in json.load(sys.stdin)['data'] if m.get('downloaded')}
t=json.load(open('targets/qwen4-50.5.json'))
print(','.join(x['label'] for x in t if x['model'] in have))")
echo "Qwen4 engines with weights present: ${Q4:-none}"
if [ -n "$Q4" ] && wait_mem 53; then run targets/qwen4-50.5.json --only "$Q4" --out results/engine-matrix-qwen4-lemonade-2026.50.5.jsonl
else echo "Qwen4 SKIPPED: memory never reached 53 GB"; fi
echo "== 50.5 matrix done $(date -Is)"
# Lemonade 50.5's headline: on Strix Halo, Loom is the fastest engine for Qwen4. Measure it next to llama.cpp.
bench results/bench-qwen4-gguf-lemonade-2026.50.5.json Qwen4-35B-A3B-GGUF --backend vulkan --backend rocm
case ",$Q4," in *,loom:hrx,*) bench results/bench-qwen4-loom-lemonade-2026.50.5.json Qwen4-35B-A3B-Loom ;; esac

echo "== llama.cpp $NEW pin test $(date -Is)"
# Lemonade's documented override (docs/guide/configuration/README.md, "Backend binary selection"):
# *_bin accepts a release tag and applies live; "builtin" returns to the release pin.
# rocm_bin tags are channel specific; the stable channel (lemonade-sdk/llama.cpp) has b13002.
[ "$(lemonade --port 13315 config | awk '$1=="rocm_channel"{print $2}')" = stable ] || { echo "MATRIX-FAILED rocm_channel not stable"; exit 1; }
CFG="llamacpp.vulkan_bin llamacpp.rocm_bin llamacpp.cpu_bin"
restore() { lemonade --port 13315 config set $(for k in $CFG; do printf '%s=builtin ' "$k"; done) && echo "pins restored"; llama
            true; }
trap restore EXIT
lemonade --port 13315 config set $(for k in $CFG; do printf '%s=%s ' "$k" "$NEW"; done) && llama
# Each install records its tag in <lemonade-home>/bin/<recipe>/<backend>/version.txt (same docs page).
for b in vulkan rocm-stable cpu; do v=$(cat /var/cache/lemonade/bin/llamacpp/$b/version.txt 2>/dev/null)
  echo "installed $b: ${v:-unknown}"; [ "$v" = "$NEW" ] || echo "WARNING $b is not $NEW, its rows do not count"; done
for b in vulkan rocm cpu; do v=$(cat /var/cache/lemonade/bin/llamacpp/$b/version.txt 2>/dev/null); echo "installed $b: ${v:-unknown}"; [ "$v" = "$NEW" ] || echo "WARNING $b is not $NEW, its rows do not count"; done
run targets/qwen3-4b.json --only llamacpp:rocm,llamacpp:vulkan,llamacpp:cpu \
  --out results/engine-matrix-qwen3-4b-llamacpp-$NEW.jsonl
run targets/qwen3.5-4b.json --only llamacpp:vulkan --out results/engine-matrix-qwen3.5-4b-llamacpp-$NEW.jsonl
if wait_mem 53; then run targets/qwen4-50.5.json --only llamacpp:vulkan,llamacpp:rocm \
  --out results/engine-matrix-qwen4-llamacpp-$NEW.jsonl; else echo "Qwen4 $NEW SKIPPED: memory"; fi
bench results/bench-qwen4-gguf-llamacpp-$NEW.json Qwen4-35B-A3B-GGUF --backend vulkan --backend rocm \
  --compare results/bench-qwen4-gguf-lemonade-2026.50.5.json
echo "MATRIX-DONE $(date -Is)"
