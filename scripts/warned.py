"""Would the checker have warned me? Two pairs, each check verdict next to the real Codex run.

Reads committed results only, loads nothing:
  results/published/harness-shapes-qwen3-0.6b-2026.50.5.json   (checks at ctx 8192)
  results/published/engine-matrix-qwen3-4b-lemonade-2026.50.5.jsonl
  results/published/launch-codex-qwen3-{0.6b,4b}-2026.50.5.json (the lemonade launch codex runs)
"""

import json
from pathlib import Path

P = Path(__file__).resolve().parents[1] / "results/published"


def codex(name):
    d = json.loads((P / f"launch-codex-{name}-2026.50.5.json").read_text())
    return d["model"], d["engine"], d["ctx_size"], d.get("exit", "no exit code")


small = json.loads((P / "harness-shapes-qwen3-0.6b-2026.50.5.json").read_text())
hr = small["checks"]["harness_request"]
m, e, ctx, ex = codex("qwen3-0.6b")
print(f"{m} on {e}, ctx {small['ctx_size']}")
print(f"  check  harness_request, about 20k tokens  {hr['status']}  {hr['detail'][:48]}")
print(f"  codex  ctx {ctx}: stream disconnected before completion\n")

rows = [
    json.loads(line)
    for line in (P / "engine-matrix-qwen3-4b-lemonade-2026.50.5.jsonl").read_text().splitlines()
]
lc = [r for r in rows if r["target"] == "llamacpp:vulkan" and r["check"] == "long_context_24k"]
m, e, ctx, ex = codex("qwen3-4b")
print(f"{m} on {e}, ctx {lc[0]['load_options']['ctx_size']}")
for r in lc:
    print(f"  check  long_context_24k  {r['status']}  {r['detail']}")
print(f"  codex  ctx {ctx}: finished the task, {ex}")
