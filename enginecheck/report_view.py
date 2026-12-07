"""The at a glance parts of the HTML report: engine cards and the agent strip.

Both are views of the summary from report.summarize(). Nothing here decides a verdict.
"""

from __future__ import annotations

import html
import statistics

# Which checks answer "will this kind of client work on this pair?". A group is green when every
# measured check in it passed, red when any failed, and grey when none of them was measured.
# Every check in CHECKS belongs to exactly one group.
# KINDS are the request kinds the router picks for (fleet.py), and the report groups reuse them.
KINDS = {
    "tools": ("tool_call", "tool_call_stream", "tool_roundtrip"),
    "json": ("json_object", "json_schema"),
    "long": ("long_context_8k", "long_context_24k"),
    "chat": ("chat_basic", "stream_matches", "stop_sequence", "max_tokens_usage"),
}
AGENT_GROUPS: dict[str, tuple[str, ...]] = {
    "Chat": KINDS["chat"],
    "Tools": KINDS["tools"],
    "JSON": KINDS["json"],
    "Agent requests": ("system_after_user", "harness_request"),
    "Responses": ("responses_api", "responses_stream"),
    "Responses errors": ("responses_stream_error",),
    "Messages": ("messages_api", "messages_stream"),
    "Long context": KINDS["long"],
}

# What a group asks, for groups whose name does not say it.
AGENT_HINTS = {
    "Agent requests": "a system message after the first turn, and a first request with 21 tools",
    "Responses errors": "an error reaches the client as a typed event or an HTTP error",
}

_ICON = {"pass": "✓", "fail": "✗", "none": "○"}
_WORD = {"pass": "works", "fail": "fails", "none": "not run"}


def _measured(c: dict) -> bool:
    """PASS and FAIL are evidence. ERROR and unsupported cells were not measured."""
    return c["pass"] + c["fail"] > 0


def group_status(data: dict, target: str, checks: tuple[str, ...]) -> str:
    """pass, fail or none for one group of checks on one target of one family."""
    cells = [data["checks"][c][target] for c in checks if target in data["checks"].get(c, {})]
    if any(c["fail"] > 0 for c in cells):
        return "fail"
    if any(_measured(c) for c in cells) and all(c["pass"] == c["n"] for c in cells):
        return "pass"
    return "none"


def engine_stats(data: dict, target: str) -> dict:
    """Checks passed in every repeat, out of the checks run on this target, and the median time."""
    cells = [row[target] for row in data["checks"].values() if target in row]
    times = [c["median_s"] for c in cells if c["median_s"] is not None]
    return {
        "passed": sum(c["pass"] == c["n"] for c in cells),
        "total": len(cells),
        "failed": sum(c["fail"] > 0 for c in cells),
        "not_measured": sum(not _measured(c) for c in cells),
        "median_s": round(statistics.median(times), 2) if times else None,
    }


def _picks(verdicts: dict | None) -> tuple[dict, set]:
    """(model, engine) of each pick with the request kinds it was picked for, and the ties."""
    picked: dict[tuple, list[str]] = {}
    ties: set[tuple] = set()
    for kind, u in ((verdicts or {}).get("use") or {}).items():
        if not u:
            continue
        picked.setdefault((u["model"], u["engine"]), []).append(kind)
        ties |= {(n["model"], n["engine"]) for n in u.get("within_noise_of") or []}
    return picked, ties - set(picked)


def _ring(passed: int, total: int, cls: str) -> str:
    pct = round(100 * passed / total) if total else 0
    return (
        "<svg class='ring' viewBox='0 0 40 40' aria-hidden='true'>"
        "<circle class='ring-bg' cx='20' cy='20' r='16' pathLength='100'/>"
        f"<circle class='ring-fg r-{cls}' cx='20' cy='20' r='16' pathLength='100' "
        f"stroke-dasharray='{pct} 100' transform='rotate(-90 20 20)'/></svg>"
    )


def _engine_card(fam: str, target: str, info: dict, data: dict, picked: dict, ties: set) -> str:
    key = (info.get("model") or fam, target)
    name = html.escape(target)
    fam_line = f"<div class='fam'>{html.escape(fam)}</div>"
    if info.get("load_error"):
        return (
            f"<div class='eng eng-noload' title='{html.escape(str(info['load_error']))}'>"
            f"<div class='eng-top'><span class='eng-name'>{name}</span></div>{fam_line}"
            "<div class='eng-main'><span class='count'>✗</span>"
            "<span class='lbl'>did not load</span></div>"
            f"<div class='eng-meta'>{html.escape(str(info['load_error'])[:120])}</div></div>"
        )
    st = engine_stats(data, target)
    cls = "pass" if st["passed"] == st["total"] else "fail" if st["failed"] else "warn"
    badge, extra = "", ""
    if key in picked:
        extra = " picked"
        badge = (
            f"<span class='badge b-pick'>★ Picked for {html.escape(', '.join(picked[key]))}</span>"
        )
    elif key in ties:
        extra = " tie"
        badge = "<span class='badge b-tie'>= Tie, within noise of the pick</span>"
    notes = []
    if st["failed"]:
        notes.append(f"{st['failed']} failed")
    if st["not_measured"]:
        notes.append(f"{st['not_measured']} not measured")
    meta = [f"median check {st['median_s']} s" if st["median_s"] is not None else "no timing"]
    meta += [str(info[k]) for k in ("device", "engine_build") if info.get(k)]
    return (
        f"<div class='eng{extra}'><div class='eng-top'><span class='eng-name'>{name}</span>{badge}</div>{fam_line}"
        f"<div class='eng-main'>{_ring(st['passed'], st['total'], cls)}<div>"
        f"<span class='count c-{cls}'>{st['passed']}/{st['total']}</span>"
        f"<span class='lbl'>checks passed{', ' + ', '.join(notes) if notes else ''}</span></div></div>"
        f"<div class='eng-meta'>{html.escape(' · '.join(meta))}</div></div>"
    )


def hero(summary: dict, verdicts: dict | None = None) -> str:
    """One card per engine of each model: checks passed, a ring, the median time, the build."""
    if not summary:
        return ""
    picked, ties = _picks(verdicts)
    parts = ["<div class='glance' id='hero'><h2>Engines at a glance</h2>"]
    parts.append("<div class='hero'>")
    for fam, data in summary.items():
        parts += [
            _engine_card(fam, t, info, data, picked, ties) for t, info in data["targets"].items()
        ]
    parts.append("</div></div>")
    return "".join(parts)


def agent_strip(summary: dict, groups: dict[str, tuple[str, ...]] | None = None) -> str:
    """Per pair, whether each kind of client gets what it needs: works, fails or not run.

    groups replaces AGENT_GROUPS, for a page that ran only some checks and names them exactly.
    """
    if not summary:
        return ""
    parts = [
        "<div class='glance' id='agents'><h2>Will my agent work on this pair?</h2>"
        "<p class='sub'>✓ works: every check for that client passed. ✗ fails: at least "
        "one failed. ○ not run: its checks did not run, or not all of them"
        " were measured (an ERROR is never a failure).</p>"
    ]
    for fam, data in summary.items():
        for t, info in data["targets"].items():
            if info.get("load_error"):
                continue
            chips = []
            for label, checks in (groups or AGENT_GROUPS).items():
                s = group_status(data, t, checks)
                ran = [c for c in checks if t in data["checks"].get(c, {})]
                word = "not fully measured" if s == "none" and ran else _WORD[s]
                said = [
                    f"{c} {'/'.join(sorted(set(data['checks'][c][t]['statuses'])))}" for c in ran
                ]
                hint = f" ({AGENT_HINTS[label]})" if label in AGENT_HINTS else ""
                tip = f"{label} {word}{hint}: " + (", ".join(said) if ran else "no check of it ran")
                chips.append(
                    f"<span class='ag ag-{s}' title='{html.escape(tip)}'>"
                    f"<i>{_ICON[s]}</i>{html.escape(label)}</span>"
                )
            parts.append(
                f"<div class='strip'><div class='who'>{html.escape(t)}"
                f"<small>{html.escape(fam)}</small></div><div class='chips'>{''.join(chips)}</div></div>"
            )
    parts.append("</div>")
    return "".join(parts)
