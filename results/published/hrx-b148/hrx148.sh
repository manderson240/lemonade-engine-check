#!/usr/bin/env bash
# Does the newest HRX build (hrx-b148) still fence json_object replies? Same request, same GGUF,
# b129 (Lemonade's pin) as the control. Runs each llama-server directly; Lemonade is not touched.
set -u
cd "$(dirname "$0")"
D=hrx-b148; A=llama-hrx-b148-bin-manylinux-hrx-x64.tar.gz
SHA=1f66510c79f99d080ae94827e9c4138a724d3c919bbb25b378bc619299bf879f
GGUF=/var/lib/lemonade/.cache/huggingface/hub/models--unsloth--Qwen3-0.6B-GGUF/snapshots/50968a4468ef4233ed78cd7c3de230dd1d61a56b/Qwen3-0.6B-Q4_0.gguf
if [ ! -f "$D/$A" ]; then rm -rf "$D" && mkdir -p "$D"
curl -sSL -o "$D/$A" "https://github.com/ROCm/ggml-staging-automation/releases/download/hrx-b148/$A" || { echo DOWNLOAD-FAILED; exit 1; }
echo "$SHA  $D/$A" | sha256sum -c - || { echo SHA-MISMATCH; exit 1; }
tar -xzf "$D/$A" -C "$D"; fi
NEW=$(find "$D" -type f -name llama-server | head -1); OLD=/var/cache/lemonade/bin/llamacpp-hrx/hrx/bin/llama-server
BODY='{"model": "x", "messages": [{"role": "user", "content": "Return a JSON object with keys \"name\" (string) and \"year\" (integer) describing the programming language Python."}], "response_format": {"type": "json_object"}, "temperature": 0, "max_tokens": 2048, "enable_thinking": false}'
for pair in "b148 $NEW 8148" "b129 $OLD 8129"; do
  set -- $pair
  echo "== $1  $("$2" --version 2>&1 | grep -m1 version)"
  "$2" --list-devices 2>&1 | grep -iE "^ *[A-Za-z]+[0-9]+:|devices" | head -4
  "$2" -m "$GGUF" --ctx-size 16384 --device HRX0 --port "$3" --jinja --parallel 1 > "hrx-$1.log" 2>&1 &
  pid=$!
  for _ in $(seq 60); do curl -s "localhost:$3/health" | grep -q ok && break; sleep 1; done
  for i in 1 2 3; do
    curl -s "localhost:$3/v1/chat/completions" -H "Content-Type: application/json" -d "$BODY" \
      | python3 -c 'import sys,json
d=json.load(sys.stdin); c=d["choices"][0]["message"]["content"]
try: json.loads(c); ok="PARSES"
except ValueError as e: ok="NOT JSON ("+str(e)[:40]+")"
print("  ", ok, "chars", len(c), "tokens", d["usage"]["completion_tokens"], d["choices"][0]["finish_reason"], "| start", repr(c[:25]), "| end", repr(c[-25:]))' \
      || { echo "   no reply, log tail:"; tail -5 "hrx-$1.log"; }
  done
  kill "$pid"; wait "$pid" 2>/dev/null
done
echo HRX148-DONE
