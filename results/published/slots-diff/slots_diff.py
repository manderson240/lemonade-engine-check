"""Same request through Lemonade and direct to the process Lemonade started; diff what llama-server
says it used (GET /slots params). Loads Qwen3-0.6B-HRX only if nobody else has it, unloads after."""

import json
import sys
import urllib.request

L = "http://localhost:13305"
M = "Qwen3-0.6B-HRX"
BODY = {
    "model": M,
    "messages": [
        {
            "role": "user",
            "content": 'Return a JSON object with keys "name" (string) and "year" (integer) describing the programming language Python.',
        }
    ],
    "response_format": {"type": "json_object"},
    "temperature": 0,
    "max_tokens": 2048,
    "enable_thinking": False,
}


def req(url, body=None):
    r = urllib.request.Request(
        url,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
        method="POST" if body is not None else "GET",
    )
    with urllib.request.urlopen(r, timeout=600) as f:
        return json.loads(f.read())


loaded = [m["model_name"] for m in req(L + "/api/v1/health").get("all_models_loaded") or []]
if M in loaded:
    sys.exit("already loaded by someone else; not touching it")
req(L + "/api/v1/load", {"model_name": M, "ctx_size": 32768})
try:
    h = next(m for m in req(L + "/api/v1/health")["all_models_loaded"] if m["model_name"] == M)
    be = h["backend_url"].rstrip("/").removesuffix("/v1")
    out = {}
    fixed = {k: v for k, v in BODY.items() if k != "enable_thinking"}
    fixed["chat_template_kwargs"] = {"enable_thinking": False}
    for name, base, body in (
        ("lemonade", L, BODY),
        ("direct", be, BODY),
        ("direct_kwargs", be, fixed),
    ):
        reply = req(base + "/v1/chat/completions", body)["choices"][0]["message"]["content"]
        slots = req(be + "/slots")
        s = max(slots, key=lambda x: x.get("id_task", -1))
        out[name] = {"reply": reply[:60], "params": s.get("params", {})}
    a, b = out["lemonade"]["params"], out["direct"]["params"]
    print("lemonade reply:", repr(out["lemonade"]["reply"]))
    print("direct reply:  ", repr(out["direct"]["reply"]))
    print("direct_kwargs reply:", repr(out["direct_kwargs"]["reply"]))
    c = out["direct_kwargs"]["params"]
    d2 = {k: (a.get(k), c.get(k)) for k in sorted(set(a) | set(c)) if a.get(k) != c.get(k)}
    print("params that differ (lemonade, direct with chat_template_kwargs):", d2 or "none")
    diff = {k: (a.get(k), b.get(k)) for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)}
    print("params that differ (lemonade, direct):")
    for k, v in diff.items():
        print(f"   {k}: {json.dumps(v[0])[:150]}  |  {json.dumps(v[1])[:150]}")
    if not a:
        print("CONTROL: /slots returned no params, so an empty diff means nothing")
    with open("build/slots_diff.json", "w") as f:
        json.dump(out, f, indent=1)
finally:
    req(L + "/api/v1/unload", {"model_name": M})
print("SLOTS-DONE")
