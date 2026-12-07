"""Compile engine check results into a Lemonade collection.router fleet.

Each kind of request (tool calls, JSON, long context, plain chat) is routed to
the smallest local model whose engine passed every check for that kind. Kinds
that no local engine passed go to a cloud candidate.

Failures climb a ladder. The harness reports its tool error streak as request
metadata, capped at STREAK_CAP. Lemonade metadata conditions only support
equals and exists, so the streak is sent as the strings "0" to "3" and the
rules match the buckets. After a first error the request goes to a stronger
local model (the step model), and only after escalate_after errors to the
cloud. Requests marked consent=denied never leave the machine, but still climb
to the local step model.

When agent capability is supplied (solved fraction per alias, measured by
running the agent straight at each alias), tool routes need capability above
zero and the step model is the most capable one.

Every routed target becomes a user.* alias that carries the exact load options
it was tested with, so the router serves the configuration that was verified,
not a default one.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from ._vendor.amd_router_validator.validate import validate as amd_validate
from .client import LemonadeClient
from .report import load_rows, summarize

KINDS = {
    "tools": ("tool_call", "tool_call_stream", "tool_roundtrip"),
    "json": ("json_object", "json_schema"),
    "long": ("long_context_8k", "long_context_24k"),
    "chat": ("chat_basic", "stream_matches", "stop_sequence", "max_tokens_usage"),
}
LONG_CHARS = 16000  # about 4000 tokens: above this, use an engine that passed long context
CONSENT_DENIED = {"metadata": {"key": "consent", "equals": "denied"}}
STREAK_CAP = 3  # the harness sends min(streak, STREAK_CAP) as a string


def _streak_in(values: range) -> dict:
    """Released Lemonade metadata conditions take equals/any/exists on strings, so the
    streak is a capped string bucket matched with `any` (numeric gte/lte landed upstream
    in lemonade-sdk/lemonade#3169 after 2026.50.2/50.3)."""
    return {"metadata": {"key": "tool_error_streak", "any": [str(k) for k in values]}}


def streak_at_least(n: int) -> dict:
    """Match tool_error_streak buckets n..STREAK_CAP."""
    return _streak_in(range(n, STREAK_CAP + 1))


def streak_between(lo: int, hi: int) -> dict:
    """Match buckets lo..hi-1."""
    return _streak_in(range(lo, hi))


def _passed(checks: dict, tgt: str, names: tuple) -> bool:
    cells = [checks.get(c, {}).get(tgt) for c in names]
    return all(c and c["n"] > 0 and c["pass"] == c["n"] for c in cells)


def _secs(checks: dict, tgt: str, names: tuple) -> float:
    return sum((checks.get(c, {}).get(tgt) or {}).get("median_s") or 0 for c in names)


def alias_name(family: str, target: str) -> str:
    return "user." + re.sub(r"[^A-Za-z0-9.]+", "-", f"{family}-{target}").strip("-")


def candidates(summaries: dict, model_info: dict) -> list[dict]:
    """Every loadable target with the kinds it passed, its size and speed."""
    out = []
    for fam, data in summaries.items():
        checks = data["checks"]
        for tgt, info in data["targets"].items():
            if "load_error" in info or not info.get("model"):
                continue
            meta = model_info.get(info["model"]) or {}
            kinds = [k for k, names in KINDS.items() if _passed(checks, tgt, names)]
            out.append(
                {
                    "alias": alias_name(fam, tgt),
                    "family": fam,
                    "target": tgt,
                    "model": info["model"],
                    "size_gb": meta.get("size") or 0.0,
                    "kinds": kinds,
                    "secs": {k: round(_secs(checks, tgt, n), 2) for k, n in KINDS.items()},
                    "load_options": info.get("load_options") or {},
                    "engine_build": info.get("engine_build"),
                    "server_version": info.get("server_version"),
                }
            )
    return out


def pick(
    cands: list[dict], kind: str, capability: dict | None = None, goal: str = "speed"
) -> dict | None:
    """Pick a passing candidate for ``kind`` according to ``goal``.

    - ``speed``: smallest model that passed this kind, then the engine that passed the most
      kinds, then the lowest total time over all kinds. With capability data a tool route also
      needs a measured solve rate above zero.
    - ``capability``: highest measured ``capability[alias]`` when capability data is supplied for
      this kind, otherwise the largest model, then the most kinds passed, then the lowest total
      time.

    Ranking by one kind's single latency sample split routes between two equally good engines
    over a 10 ms difference; the total keeps one all-round engine on every route.
    """
    if goal not in {"speed", "capability"}:
        raise ValueError(f"goal must be 'speed' or 'capability', got {goal!r}")
    ok = [c for c in cands if kind in c["kinds"]]
    if capability is not None and kind == "tools" and goal == "speed":
        ok = [c for c in ok if capability.get(c["alias"], 0) > 0]
    if not ok:
        return None
    if goal == "speed":
        key = lambda c: (c["size_gb"], -len(c["kinds"]), sum(c["secs"].values()))  # noqa: E731
    elif capability is not None and kind == "tools":
        key = lambda c: (  # noqa: E731
            -capability.get(c["alias"], 0.0),
            -c["size_gb"],
            -len(c["kinds"]),
            sum(c["secs"].values()),
        )
    else:
        key = lambda c: (-c["size_gb"], -len(c["kinds"]), sum(c["secs"].values()))  # noqa: E731
    return min(ok, key=key)


def pick_step(cands: list[dict], first: dict | None, capability: dict | None = None) -> dict | None:
    """The local model a failing tool request climbs to: a different tools-passing
    alias, the most capable one if measured, else the largest."""
    ok = [c for c in cands if "tools" in c["kinds"] and (not first or c["alias"] != first["alias"])]
    if capability is not None:
        ok = [c for c in ok if capability.get(c["alias"], 0) > 0]
        return max(ok, key=lambda c: (capability[c["alias"]], -c["size_gb"])) if ok else None
    return max(ok, key=lambda c: (c["size_gb"], -c["secs"]["tools"])) if ok else None


def alias_registration(cand: dict, model_info: dict) -> dict:
    meta = model_info.get(cand["model"]) or {}
    body = {"model_name": cand["alias"], "recipe": meta.get("recipe")}
    if meta.get("checkpoints"):
        body["checkpoints"] = meta["checkpoints"]
    else:
        body["checkpoint"] = meta.get("checkpoint")
    body["recipe_options"] = {**(meta.get("recipe_options") or {}), **cand["load_options"]}
    return body


def compile_fleet(
    summaries: dict,
    model_info: dict,
    cloud: str | None = None,
    escalate_after: int = 3,
    name: str = "user.Verified-Fleet",
    capability: dict | None = None,
    goal: str = "speed",
) -> dict:
    if not 1 <= escalate_after <= STREAK_CAP:
        raise ValueError(f"escalate_after must be 1..{STREAK_CAP}")
    cands = candidates(summaries, model_info)
    chosen = {k: pick(cands, k, capability, goal) for k in KINDS}
    step = pick_step(cands, chosen["tools"], capability)
    local = [c for c in [*chosen.values(), step] if c]
    if not local:
        raise ValueError("no local engine passed any request kind; nothing to route to")
    default_local = chosen["chat"] or min(local, key=lambda c: c["size_gb"])
    used = {c["alias"]: c for c in local}
    comps = list(used) + ([cloud] if cloud else [])

    def local_for(kind):
        c = chosen[kind] or default_local
        return c["alias"]

    def target_for(kind):
        c = chosen[kind]
        return c["alias"] if c else (cloud or default_local["alias"])

    def why(kind):
        c = chosen[kind]
        if c:
            return {
                "engine": c["target"],
                "model": c["model"],
                "passed": list(KINDS[kind]),
                "size_gb": c["size_gb"],
                "check_s": c["secs"][kind],
                "engine_build": c["engine_build"],
            }
        return {"reason": f"no local engine passed {kind}", "fallback": target_for(kind)}

    tools = {"has_tools": True}
    long_ = {"min_chars": LONG_CHARS}
    json_ = {"metadata": {"key": "kind", "equals": "json"}}
    if step:
        step_out = {
            "reason": "tool error on the first local model",
            "engine": step["target"],
            "model": step["model"],
            "size_gb": step["size_gb"],
        }
        if capability is not None:
            step_out["agent_solved"] = capability.get(step["alias"])
    rules = []
    if step:
        # Privacy first: consent denied requests climb the local ladder only.
        rules.append(
            {
                "id": "private-step",
                "match": {"all": [CONSENT_DENIED, streak_at_least(1)]},
                "route_to": step["alias"],
                "outputs": {**step_out, "reason": "consent denied, local step model"},
            }
        )
    rules += [
        {
            "id": "private-tools",
            "match": {"all": [CONSENT_DENIED, tools]},
            "route_to": local_for("tools"),
            "outputs": {"reason": "consent denied, stays local"},
        },
        {
            "id": "private",
            "match": CONSENT_DENIED,
            "route_to": default_local["alias"],
            "outputs": {"reason": "consent denied, stays local"},
        },
    ]
    if cloud:
        rules.append(
            {
                "id": "escalate-after-tool-errors",
                "match": streak_at_least(escalate_after),
                "route_to": cloud,
                "outputs": {"reason": f"{escalate_after} tool errors in a row on local engines"},
            }
        )
    if step and escalate_after > 1:
        rules.append(
            {
                "id": "local-step",
                "match": streak_between(1, escalate_after),
                "route_to": step["alias"],
                "outputs": step_out,
            }
        )
    rules += [
        {"id": "tools", "match": tools, "route_to": target_for("tools"), "outputs": why("tools")},
        {
            "id": "long-context",
            "match": long_,
            "route_to": target_for("long"),
            "outputs": why("long"),
        },
        {"id": "json", "match": json_, "route_to": target_for("json"), "outputs": why("json")},
    ]
    policy = {
        "version": "1",
        "model_name": name,
        "recipe": "collection.router",
        "components": comps,
        "routing": {"candidates": comps, "default_model": default_local["alias"], "rules": rules},
    }
    return {
        "aliases": [alias_registration(used[a], model_info) for a in used],
        "policy": policy,
        "amd_validator": amd_validate(policy),
        "chosen": {
            **{k: (c["alias"] if c else None) for k, c in chosen.items()},
            "step": step["alias"] if step else None,
        },
        "candidates": cands,
    }


def model_info_from(client: LemonadeClient, models: set[str]) -> dict:
    info = {}
    for m in models:
        try:
            info[m] = client.get_json(f"/api/v1/models/{m}")
        except Exception as e:
            print(f"   no model info for {m}: {e}")
    return info


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Compile check results into a Lemonade router fleet.")
    ap.add_argument("results", nargs="+")
    ap.add_argument("--server", default="http://localhost:13325")
    ap.add_argument(
        "--cloud", default=None, help="cloud candidate, e.g. ollama.deepseek-v4.1-flash:cloud"
    )
    ap.add_argument("--escalate-after", type=int, default=3)
    ap.add_argument(
        "--capability",
        default=None,
        help="JSON {alias: solved_fraction} from agent runs straight at each alias",
    )
    ap.add_argument(
        "--goal",
        choices=("speed", "capability"),
        default="speed",
        help="the same goal as enginecheck check --goal (default: %(default)s)",
    )
    ap.add_argument("--name", default="user.Verified-Fleet")
    ap.add_argument("--out", default="fleet/fleet.json")
    ap.add_argument(
        "--register", action="store_true", help="pull the aliases and policy into the server"
    )
    args = ap.parse_args(argv)

    summaries = summarize(load_rows(args.results))
    client = LemonadeClient(args.server)
    models = {
        i["model"] for d in summaries.values() for i in d["targets"].values() if i.get("model")
    }
    capability = json.loads(Path(args.capability).read_text()) if args.capability else None
    fleet = compile_fleet(
        summaries,
        model_info_from(client, models),
        args.cloud,
        args.escalate_after,
        args.name,
        capability,
        args.goal,
    )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(fleet, indent=2) + "\n")
    for kind, alias in fleet["chosen"].items():
        print(f"   {kind:6s} -> {alias or ('cloud: ' + str(args.cloud))}")
    errors = [i for i in fleet["amd_validator"] if i["severity"] == "error"]
    for i in fleet["amd_validator"]:
        print(f"   AMD validator {i['severity']}: {i['message']}")
    if args.register and errors:
        raise SystemExit("refusing to register: the AMD offline validator found errors")
    if args.register:
        for body in fleet["aliases"]:
            client.post_json("/api/v1/pull", body)
            print(f"   registered {body['model_name']}")
        client.post_json("/api/v1/pull", fleet["policy"])
        print(f"   registered {args.name}")


if __name__ == "__main__":
    main()


CAVEAT = (
    "The checks test what the server returns (tool calls, JSON, streaming), not how well the "
    "model answers. The first pick is the smallest model that passed, for speed. A coding agent "
    "usually wants the largest one that passed. Check your larger models too."
)
CAVEAT_CAPABILITY = (
    "The checks test what the server returns (tool calls, JSON, streaming), not how well the "
    "model answers. With goal capability the first pick is the largest model that passed. Size "
    "stands in for quality here. enginecheck fleet --capability can rank by measured solve rates."
)


def caveat(goal: str) -> str:
    """The caveat that matches the goal the picks were made for."""
    return CAVEAT_CAPABILITY if goal == "capability" else CAVEAT
