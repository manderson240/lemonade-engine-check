"""Turn results JSONL into a grid, a divergence list and issue drafts.

The useful signal is divergence: the same weights and the same request pass on
one engine and fail on another. A check that fails everywhere is a model limit,
not an engine bug, and the report says so.
"""

from __future__ import annotations

import argparse
import html
import json
import statistics
from collections import defaultdict
from pathlib import Path

from .checks import CHECKS, FAIL, PASS, UNSUPPORTED
from .report_css import CSS
from .report_view import agent_strip, hero


def load_rows(paths: list[str]) -> list[dict]:
    rows = []
    for p in paths:
        for line in Path(p).read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows


def summarize(rows: list[dict]) -> dict:
    """family -> check -> target -> cell summary."""
    cells: dict = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    targets: dict = defaultdict(dict)
    for r in rows:
        fam = r.get("family", r["model"])
        if r["check"] == "_load":
            targets[fam].setdefault(r["target"], {"load_error": r["detail"]})
            continue
        targets[fam].setdefault(
            r["target"],
            {
                k: r.get(k)
                for k in (
                    "model",
                    "binary",
                    "engine_build",
                    "server_version",
                    "device",
                    "weights",
                    "load_options",
                )
            },
        )
        cells[fam][r["check"]][r["target"]].append(r)
    out = {}
    for fam, by_check in cells.items():
        out[fam] = {"targets": targets[fam], "checks": {}}
        for check, by_target in by_check.items():
            row = {}
            for tgt, runs in by_target.items():
                statuses = [x["status"] for x in runs]
                secs = [
                    x["seconds"]
                    for x in runs
                    if x["status"] in (PASS, FAIL) and x.get("seconds") is not None
                ]
                joules = [x["joules"] for x in runs if x.get("joules") is not None]
                row[tgt] = {
                    "n": len(runs),
                    "pass": statuses.count(PASS),
                    "statuses": statuses,
                    "median_s": round(statistics.median(secs), 2) if secs else None,
                    "median_j": round(statistics.median(joules), 1) if joules else None,
                    "fail": statuses.count(FAIL),
                    "first_fail": next(
                        (x for x in runs if x["status"] == FAIL),
                        next((x for x in runs if x["status"] != PASS), None),
                    ),
                }
            out[fam]["checks"][check] = row
    return out


def classify(row: dict) -> str:
    """ok, model_limit, divergence or unsupported for one check across engines.

    divergence only says the engines disagree. Whether that points at the engine
    or at a different build of the weights is decided per cell by fail_kind().
    """
    # Only PASS and FAIL are evidence. ERROR (timeout, crash) and UNSUPPORTED
    # mean the cell was not measured, so they never count against an engine.
    scored = {t: c for t, c in row.items() if c["pass"] + c["fail"] > 0}
    if not scored:
        return "unsupported"
    rates = [c["pass"] / (c["pass"] + c["fail"]) for c in scored.values()]
    if all(r == 1 for r in rates):
        return "ok"
    if all(r == 0 for r in rates):
        # One engine failing says nothing about the model: nothing was compared.
        return "model_limit" if len(rates) > 1 else "fails (no other engine to compare)"
    return "divergence"


def fail_kind(row: dict, tgt: str, targets: dict) -> str:
    """engine suspect when a passing engine ran the very same weights file."""
    mine = (targets.get(tgt) or {}).get("weights")
    for other, c in row.items():
        if (
            other != tgt
            and c["pass"] == c["n"]
            and mine
            and (targets.get(other) or {}).get("weights") == mine
        ):
            return "engine suspect"
    return "cross-build difference"


def row_verdict(
    row: dict, targets: dict, summary: dict | None = None, fam: str = "", check: str = ""
) -> str:
    v = classify(row)
    if v == "fails (no other engine to compare)" and summary:
        # Another Lemonade model id (e.g. -GGUF beside -HRX) can load the very same weights file;
        # the results record that file per target, so compare files, not names.
        mine = {(targets.get(t) or {}).get("weights") for t in row} - {None}
        for other, data in summary.items():
            cells = data["checks"].get(check) or {}
            good = [
                t
                for t, c in cells.items()
                if c["n"]
                and c["pass"] == c["n"]
                and (data["targets"].get(t) or {}).get("weights") in mine
            ]
            if other != fam and good:
                return (
                    f"fails here, but the same weights file passes on {', '.join(good)} ({other})"
                )
    if v != "divergence":
        return v
    kinds = {fail_kind(row, t, targets) for t, c in row.items() if c["fail"] > 0}
    return "divergence: engine suspect" if "engine suspect" in kinds else "divergence: cross-build"


def _cell_text(c: dict) -> str:
    if c["first_fail"] and c["first_fail"]["status"] == UNSUPPORTED:
        return "unsupported"
    if c["pass"] == c["n"]:
        mark = "PASS"
    elif c["fail"] == 0:
        mark = "ERROR" if c["pass"] == 0 else "PASS+ERROR"
    else:
        mark = "FAIL" if c["pass"] == 0 else "FLAKY"
    t = f" {c['median_s']}s" if c["median_s"] is not None else ""
    return f"{mark} {c['pass']}/{c['n']}{t}"


def curl_for(server: str, request: dict) -> str:
    body = json.dumps(request).replace("'", "'\\''")
    return f"curl -s {server}/v1/chat/completions -H 'Content-Type: application/json' -d '{body}'"


def issue_drafts(summary: dict, server: str) -> list[str]:
    drafts = []
    for data in summary.values():
        for check, row in data["checks"].items():
            if classify(row) != "divergence":
                continue
            passing = [t for t, c in row.items() if c["pass"] == c["n"]]
            targets = data["targets"]
            for tgt, c in row.items():
                if c["fail"] == 0 or not c["first_fail"]:
                    continue
                f = c["first_fail"]
                info = data["targets"].get(tgt, {})
                doc = CHECKS[check].__doc__ or ""
                drafts.append(
                    "\n".join(
                        [
                            f"### {tgt}: {check} fails on {f['model']} while {', '.join(passing) or 'other engines'} pass ({fail_kind(row, tgt, targets)})",
                            "",
                            f"Lemonade {info.get('server_version')}, binary `{info.get('binary')}`.",
                            f"Result: {c['pass']}/{c['n']} runs passed. {doc.strip()}",
                            "",
                            f"What went wrong: {f['detail']}",
                            "",
                            "Reproduce (same request passes on the engines named above):",
                            "",
                            "```bash",
                            f"lemonade load {f['model']}",
                            curl_for(server, f["request"]),
                            "```",
                            "",
                            "Reply excerpt:",
                            "",
                            "~~~",
                            (f.get("evidence") or "")[:400],
                            "~~~",
                            "",
                        ]
                    )
                )
    return drafts


# Each entry names the checks it explains. An entry with none applies to every report.
LEGEND = [
    ("PASS n/m or FAIL n/m: passed or failed in n of m repeats.", ()),
    ("ERROR: not measured (a server or connection problem). Never counted against an engine.", ()),
    ("ok: every engine that was measured passed.", ()),
    ("model_limit: failed on every engine measured (two or more).", ()),
    ("fails (no other engine to compare): only one engine was measured, and it failed.", ()),
    (
        "fails here, but the same weights file passes on ...: another model id that loads the very "
        "same weights file (for example -GGUF beside -HRX) passed this check, so suspect the "
        "engine.",
        (),
    ),
    (
        "divergence: engines disagree. engine suspect when a passing engine ran the same weights "
        "file, cross-build when the weights differ.",
        (),
    ),
    (
        "json_object and json_schema are separate checks: an engine can enforce a schema and "
        "still wrap free-form JSON in a code fence.",
        ("json_object", "json_schema"),
    ),
    (
        "system_after_user, harness_request, responses_api and messages_api send the request "
        "shapes coding agent harnesses send: a system message after the first turn, a first "
        "request with 21 tools and 77.7 KB, and a tool call through the Responses and the "
        "Messages API. A FAIL there breaks the harness that sends that shape, whatever the model "
        "can do.",
        ("system_after_user", "harness_request", "responses_api", "messages_api"),
    ),
    (
        "responses_stream and messages_stream stream a tool call the way Codex and the official "
        "Messages API SDKs read it. responses_stream_error (with --full) asks whether a request "
        "past the context is reported in a shape Codex can read: an HTTP error that names the "
        "context, or a typed error or response.failed event.",
        ("responses_stream", "messages_stream", "responses_stream_error"),
    ),
]


def legend(summary: dict) -> list[str]:
    """The legend entries that apply to the checks in this summary."""
    ran = {c for data in summary.values() for c in data["checks"]}
    return [text for text, checks in LEGEND if not checks or ran.intersection(checks)]


def markdown(summary: dict) -> str:
    lines = ["How to read the tables:", ""] + [f"- {x}" for x in legend(summary)] + [""]
    for fam, data in summary.items():
        tgts = list(data["targets"])
        lines += [
            f"## {fam}",
            "",
            "| check | " + " | ".join(tgts) + " | verdict |",
            "|---" * (len(tgts) + 2) + "|",
        ]
        for check in CHECKS:
            row = data["checks"].get(check)
            if not row:
                continue
            cells = [(_cell_text(row[t]) if t in row else "-") for t in tgts]
            lines.append(
                f"| {check} | "
                + " | ".join(cells)
                + f" | {row_verdict(row, data['targets'], summary, fam, check)} |"
            )
        lines.append("")
        lines.append("Binaries:")
        for t, info in data["targets"].items():
            lines.append(f"- {t}: `{info.get('binary') or info.get('load_error')}`")
        lines.append("")
    return "\n".join(lines)


def _pair(u: dict) -> str:
    return f"{u['model']} on {u['engine']}"


def _measured(c: dict) -> bool:
    """PASS and FAIL are evidence. ERROR and unsupported cells were not measured."""
    return c["pass"] + c["fail"] > 0


def _kind_measured(summary: dict, kind: str) -> bool:
    """True when any cell of any check behind this request kind was measured."""
    from .fleet import KINDS  # fleet imports this module

    names = KINDS.get(kind)
    if names is None:
        return True
    return any(
        _measured(c)
        for data in summary.values()
        for check in names
        for c in (data["checks"].get(check) or {}).values()
    )


_LABEL = {False: "smallest that passed", True: "chosen for capability"}


def _summary_card(verdicts: dict, caveat: str, summary: dict | None = None) -> str:
    """The recommendation per request kind, as a card at the top of the page."""
    use = verdicts.get("use") or {}
    if not use:
        return (
            "<section class='card' id='summary'><p>Nothing was measured, so there is no "
            "recommendation. The errors are listed below.</p></section>"
        )
    parts = ["<section class='card' id='summary'><h2>What to use</h2><div class='picks'>"]
    reasons = []
    # One card per distinct pick, so a model that won every kind is shown once, not three times.
    groups: dict[tuple, list[str]] = {}
    for kind, u in use.items():
        key = (_pair(u), str(u.get("largest_passing"))) if u else ("none", kind)
        groups.setdefault(key, []).append(kind)
    for kinds in groups.values():
        kind, u = kinds[0], use[kinds[0]]
        parts.append(f"<div class='pick'><div class='kind'>{html.escape(', '.join(kinds))}</div>")
        if not u:
            if summary is not None and not _kind_measured(summary, kind):
                parts.append(
                    "<div class='pair'><span class='s s--'><b>-</b></span>not measured</div></div>"
                )
            else:
                why = (verdicts or {}).get("why_none", {}).get(kind, "")
                parts.append(
                    "<div class='pair'><span class='s s-FAIL'><b>FAIL</b></span>nothing passed</div>"
                    + (f"<div class='big'>{html.escape(why)}</div>" if why else "")
                    + "</div>"
                )
            continue
        big = u.get("largest_passing")
        big_txt = (
            "the same" if big == "same" else _pair(big) if isinstance(big, dict) else "not known"
        )
        parts.append(
            f"<div class='pair'><span class='s s-PASS'><b>PASS</b></span>{html.escape(_pair(u))}</div>"
            f"<div class='big'>{_LABEL[(verdicts or {}).get('goal') == 'capability']}. Largest that passed: {html.escape(big_txt)}</div>"
            + (
                "<div class='big'>Within noise, so as good: "
                + html.escape(
                    ", ".join(f"{n['model']} on {n['engine']}" for n in u["within_noise_of"])
                )
                + "</div>"
                if u.get("within_noise_of")
                else ""
            )
            + "".join(
                f"<div class='big'>Would change: {html.escape(w)}</div>"
                for w in dict.fromkeys(
                    w for k in kinds for w in (verdicts or {}).get("would_change", {}).get(k, [])
                )
            )
            + "</div>"
        )
        if u.get("because") and u["because"] not in reasons:
            reasons.append(u["because"])
    parts.append("</div>")
    if reasons:
        parts.append(
            "<details class='why'><summary>Why this pick</summary>"
            + "".join(f"<p><strong>Why:</strong> {html.escape(r)}</p>" for r in reasons)
            + "</details>"
        )
    if caveat:
        parts.append(
            "<details class='caveat' id='caveat'><summary><strong>Read this first:</strong> "
            f"what a PASS means</summary><p>{html.escape(caveat)}</p></details>"
        )
    first = next((u for u in use.values() if u and u.get("load")), None)
    if first:
        load = first["load"]
        parts.append(
            "<details><summary>How to use the first pick</summary>"
            f"<p>Point an OpenAI client at <code>{html.escape(str(first.get('base_url')))}</code>. "
            f"{html.escape((first.get('load_first') or '')[:1].upper() + (first.get('load_first') or '')[1:])}.</p>"
            f"<pre>{html.escape(str(load.get('method')))} {html.escape(str(load.get('url')))}\n"
            f"{html.escape(json.dumps(load.get('body'), indent=1))}</pre></details>"
        )
    parts.append("</section>")
    return "".join(parts)


def _showcase(summary: dict) -> str:
    """One weights file served by several engines, computed from the results only."""
    by_weights: dict = defaultdict(dict)
    for data in summary.values():
        for tgt, info in data["targets"].items():
            measured = any(_measured(row[tgt]) for row in data["checks"].values() if tgt in row)
            if info.get("weights") and not info.get("load_error") and measured:
                by_weights[info["weights"]][tgt] = info
    shared = [(w, t) for w, t in by_weights.items() if len(t) > 1]
    if not shared:
        return ""
    w, tgts = max(shared, key=lambda x: len(x[1]))
    binaries = {i.get("binary") for i in tgts.values()}
    devices = sorted({i.get("device") for i in tgts.values()} - {None})
    versions = sorted({i.get("server_version") for i in tgts.values()} - {None})
    line = (
        f"With Lemonade{' ' + html.escape(', '.join(versions)) if versions else ''} I ran one weights file "
        f"(<code>{html.escape(Path(w).name)}</code>) on <strong>{len(tgts)} engines</strong> "
        f"({html.escape(', '.join(tgts))}) through one server"
    )
    if devices:
        line += f", on {html.escape(' and '.join(devices))}"
    if None not in binaries and len(binaries) >= 2:
        line += f", with {len(binaries)} different engine binaries as reported by the server's health endpoint"
    line += "."
    return (
        f"<details class='showcase-box' open><summary>What Lemonade made possible: {len(tgts)} "
        "engines, one weights file, one server</summary>"
        f"<p class='showcase' id='showcase'><strong>What Lemonade made possible here:</strong> {line}</p>"
        "</details>"
    )


def _status_cell(txt: str, tip: str) -> str:
    mark, _, rest = txt.partition(" ")
    return f"<td class='s s-{html.escape(mark)}' title='{tip}'><b>{html.escape(mark)}</b>{html.escape(rest)}</td>"


def html_page(
    summary: dict, title: str, intro_md: str = "", verdicts: dict | None = None, caveat: str = ""
) -> str:
    """A self contained page: no scripts, no external assets, light and dark.

    Order: engine cards and the agent strip first, then the pick, then the details.
    """
    parts = [
        "<!doctype html><html lang=en><meta charset=utf-8>",
        "<meta name=viewport content='width=device-width,initial-scale=1'>",
        "<meta name=color-scheme content='light dark'>",
        f"<title>{html.escape(title)}</title><style>{CSS}</style><body>",
        f"<h1>{html.escape(title)}</h1>",
    ]
    if verdicts:
        parts.append(
            f"<p class='sub'>Lemonade {html.escape(str(verdicts.get('lemonade_version') or '?'))} at "
            f"<code>{html.escape(str(verdicts.get('server')))}</code>, checked {html.escape(str(verdicts.get('checked_at')))}.</p>"
        )
    parts.append(hero(summary, verdicts))
    parts.append(agent_strip(summary))
    if verdicts:
        parts.append(_summary_card(verdicts, caveat, summary))
    parts.append(_showcase(summary))
    if intro_md:  # the recommendation table from `enginecheck check`, kept as plain text
        if verdicts:
            parts.append(
                f"<details><summary>Same summary as plain text</summary><pre>{html.escape(intro_md)}</pre></details>"
            )
        else:
            parts.append(f"<pre>{html.escape(intro_md)}</pre>")
    parts.append(
        "<details id='legend'><summary>How to read the tables</summary><ul>"
        + "".join(f"<li>{html.escape(x)}</li>" for x in legend(summary))
        + "</ul></details>"
    )
    for fam, data in summary.items():
        tgts = list(data["targets"])
        parts.append(
            f"<h2>{html.escape(fam)}</h2><div class='wrap heat'><table><thead><tr><th>check</th>"
        )
        parts += [f"<th>{html.escape(t)}</th>" for t in tgts]
        parts.append("<th>verdict</th></tr></thead><tbody>")
        fails = []
        for check in CHECKS:
            row = data["checks"].get(check)
            if not row:
                continue
            parts.append(f"<tr><td>{html.escape(check)}</td>")
            for t in tgts:
                txt = _cell_text(row[t]) if t in row else "-"
                ff = row[t]["first_fail"] if t in row else None
                tip = html.escape(ff["detail"]) if ff else ""
                if ff:
                    fails.append(
                        f"<li><code>{html.escape(check)}</code> on {html.escape(t)}: {tip}</li>"
                    )
                parts.append(_status_cell(txt, tip))
            v = row_verdict(row, data["targets"], summary, fam, check)
            cls = v.split(":")[0].split(" ")[0]
            parts.append(
                f"<td class='v-{html.escape(cls)}'>{html.escape(v.replace('_', ' '))}</td></tr>"
            )
        parts.append("</tbody></table></div>")
        if fails:
            parts.append("<p>What went wrong:</p><ul class='fails'>" + "".join(fails) + "</ul>")
        parts.append("<details><summary>Engine binaries</summary><ul>")
        for t, info in data["targets"].items():
            extra = ", ".join(str(info[k]) for k in ("device", "engine_build") if info.get(k))
            parts.append(
                f"<li>{html.escape(t)}{' (' + html.escape(extra) + ')' if extra else ''}: "
                f"<code>{html.escape(str(info.get('binary') or info.get('load_error')))}</code></li>"
            )
        parts.append("</ul></details>")
    parts.append("</body></html>")
    return "".join(parts)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Build the engine check report.")
    ap.add_argument("results", nargs="+", help="results JSONL files")
    ap.add_argument("--outdir", default="report")
    ap.add_argument("--server", default="http://localhost:13305")
    ap.add_argument("--title", default="Lemonade engine check")
    args = ap.parse_args(argv)
    summary = summarize(load_rows(args.results))
    out = Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "grid.md").write_text(markdown(summary), encoding="utf-8")
    (out / "index.html").write_text(html_page(summary, args.title), encoding="utf-8")
    (out / "issues.md").write_text(
        "\n".join(issue_drafts(summary, args.server)) or "No divergences.\n", encoding="utf-8"
    )
    (out / "summary.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    print(markdown(summary))


if __name__ == "__main__":
    main()
