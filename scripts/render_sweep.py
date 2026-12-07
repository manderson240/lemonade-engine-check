"""Render the stream sweep JSON as an HTML page, offline, from the committed file.

Usage: python scripts/render_sweep.py [SWEEP_JSON] [OUT_HTML]
Defaults: results/published/stream-sweep-2026.50.5.json and
results/published/stream-sweep-2026.50.5/report.html
"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from enginecheck.report import _cell_text, _status_cell, summarize  # noqa: E402
from enginecheck.report_css import CSS  # noqa: E402
from enginecheck.report_view import agent_strip, hero  # noqa: E402

CHECK_ORDER = ("responses_stream", "messages_stream", "responses_stream_error")
# The sweep ran only these three checks, so each chip names its one check.
HEADLINE = {
    "Responses stream": ("responses_stream",),
    "Responses errors": ("responses_stream_error",),
    "Messages stream": ("messages_stream",),
}
CTX_NOTE = (
    "Every pair was loaded with ctx 8192 requested, below Codex's 8666 token first request, so "
    "these checks test the stream shapes, not a full Codex session."
)
TS_NOTE = (
    "The TypeScript SDK wording in the messages_stream details below predates the check's current "
    "hedged wording. That part comes from reading the SDK's code, not from running it."
)


def target_of(row: dict) -> str:
    """llamacpp:vulkan, or the recipe alone when there is no backend."""
    recipe = row.get("recipe") or "not loaded"
    return f"{recipe}:{row['backend']}" if row.get("backend") else recipe


def to_rows(sweep: dict) -> list[dict]:
    """Sweep rows as the result rows summarize() reads. A skipped model becomes a _load row."""
    out = []
    for r in sweep["rows"]:
        base = {
            "target": target_of(r),
            "model": r["model"],
            "family": r["model"],
            "server_version": sweep.get("server_version"),
            "load_options": {"ctx_size": r.get("ctx_size")},
        }
        if r.get("skipped"):
            out.append({**base, "check": "_load", "detail": r["skipped"]})
            continue
        for name, c in r["checks"].items():
            out.append(
                {
                    **base,
                    "check": name,
                    "status": c["status"],
                    "detail": c.get("detail", ""),
                    "evidence": c.get("evidence", ""),
                    "seconds": None,  # the sweep did not time its checks
                }
            )
    return out


def sweep_summary(sweep: dict) -> dict:
    """summarize() drops a model with no check rows, so a model that did not load is added back."""
    rows = to_rows(sweep)
    summary = summarize(rows)
    out = {}
    for r in sweep["rows"]:  # keep the order the sweep ran in
        fam = r["model"]
        if fam in summary:
            out[fam] = summary[fam]
        elif r.get("skipped"):
            out[fam] = {"targets": {target_of(r): {"load_error": r["skipped"]}}, "checks": {}}
    return out


def intro(sweep: dict) -> str:
    """How many models fail each check, counted from the file."""
    ran = [r for r in sweep["rows"] if not r.get("skipped")]
    skipped = [r for r in sweep["rows"] if r.get("skipped")]
    fails = [
        f"{sum(r['checks'].get(c, {}).get('status') == 'FAIL' for r in ran)} fail {c}"
        for c in CHECK_ORDER
    ]
    text = (
        f"Of the {len(ran)} models that loaded through Lemonade {sweep.get('server_version')}, "
        f"{', '.join(fails[:-1])} and {fails[-1]}."
    )
    if skipped:
        names = ", ".join(r["model"] for r in skipped)
        text += f" {len(skipped)} more did not load ({names})."
    return text


def page(sweep: dict) -> str:
    summary = sweep_summary(sweep)
    title = (
        f"Agent stream checks across {sum(not r.get('skipped') for r in sweep['rows'])} models, "
        f"Lemonade {sweep.get('server_version')}"
    )
    parts = [
        "<!doctype html><html lang=en><meta charset=utf-8>",
        "<meta name=viewport content='width=device-width,initial-scale=1'>",
        "<meta name=color-scheme content='light dark'>",
        f"<title>{html.escape(title)}</title><style>{CSS}</style><body>",
        f"<h1>{html.escape(title)}</h1>",
        f"<p class='lede'>{html.escape(intro(sweep))}</p>",
        f"<p class='sub'>{html.escape(str(sweep.get('note') or ''))}.</p>",
        agent_strip(summary, HEADLINE),
        f"<p class='sub'>{html.escape(CTX_NOTE)}</p>",
        hero(summary),
        "<h2>Every check, every pair</h2><div class='wrap heat'><table><thead><tr>"
        "<th>model</th><th>engine</th>",
    ]
    parts += [f"<th>{html.escape(c)}</th>" for c in CHECK_ORDER]
    parts.append("</tr></thead><tbody>")
    fails = []
    for fam, data in summary.items():
        for t, info in data["targets"].items():
            parts.append(f"<tr><td>{html.escape(fam)}</td><td>{html.escape(t)}</td>")
            if info.get("load_error"):
                parts.append(
                    f"<td colspan={len(CHECK_ORDER)}>did not load: "
                    f"{html.escape(str(info['load_error']))}</td></tr>"
                )
                continue
            for c in CHECK_ORDER:
                cell = (data["checks"].get(c) or {}).get(t)
                ff = cell["first_fail"] if cell else None
                tip = html.escape(ff["detail"]) if ff else ""
                if ff:
                    fails.append(
                        f"<li><code>{html.escape(c)}</code> on {html.escape(fam)} "
                        f"({html.escape(t)}): {tip}</li>"
                    )
                parts.append(_status_cell(_cell_text(cell) if cell else "-", tip))
            parts.append("</tr>")
    parts.append("</tbody></table></div>")
    if fails:
        parts.append(
            "<details><summary>What went wrong, per pair</summary>"
            f"<p class='sub'>{html.escape(TS_NOTE)}</p><ul class='fails'>"
            + "".join(fails)
            + "</ul></details>"
        )
    parts.append("</body></html>")
    return "".join(parts)


def main(argv: list[str]) -> None:
    src = Path(argv[0] if argv else ROOT / "results/published/stream-sweep-2026.50.5.json")
    out = Path(
        argv[1] if len(argv) > 1 else ROOT / "results/published/stream-sweep-2026.50.5/report.html"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page(json.loads(src.read_text(encoding="utf-8"))), encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main(sys.argv[1:])
