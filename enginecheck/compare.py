"""Compare engine checks between two runs (e.g. two Lemonade releases).

    python -m enginecheck.compare OLD.jsonl... --new NEW.jsonl... [--out compare.md]

Lists every model/check/engine cell whose verdict changed, and what changed underneath it:
the Lemonade server version, the engine build, or the weights file. A change with nothing
underneath it changed is reported as unexplained (flaky), not as a regression or a fix.
ERROR and UNSUPPORTED rows are "not measured": they never count as a change, and they do not
hide the measured rows of the same cell (2 PASS + 2 refused is PASS). Cells present only in the
earlier run are listed as dropped coverage, never silently ignored.
"""

import argparse
from pathlib import Path

from .report import load_rows, summarize

LAYERS = (("server", "server_version"), ("engine build", "engine_build"), ("weights", "weights"))


def _verdict(cell: dict) -> str:
    if cell["fail"]:
        return "FAIL"
    return "PASS" if cell["pass"] else "unmeasured"


def compare(old_rows: list[dict], new_rows: list[dict]) -> dict:
    old, new = summarize(old_rows), summarize(new_rows)
    out: dict = {
        "changed": [],
        "unmeasured": [],
        "neither": [],
        "new_coverage": [],
        "dropped": [],
        "same": 0,
    }
    for fam, of in old.items():
        for check, cells in of["checks"].items():
            for tgt, cell in cells.items():
                if tgt not in new.get(fam, {"checks": {}})["checks"].get(check, {}):
                    out["dropped"].append(
                        {"family": fam, "check": check, "target": tgt, "old": _verdict(cell)}
                    )
    for fam, nf in new.items():
        of = old.get(fam, {"checks": {}, "targets": {}})
        for check, cells in nf["checks"].items():
            for tgt, cell in cells.items():
                key = {"family": fam, "check": check, "target": tgt}
                if tgt not in of["checks"].get(check, {}):
                    out["new_coverage"].append({**key, "new": _verdict(cell)})
                    continue
                a, b = _verdict(of["checks"][check][tgt]), _verdict(cell)
                if a == b == "unmeasured":
                    out["neither"].append(key)
                elif "unmeasured" in (a, b):
                    out["unmeasured"].append({**key, "old": a, "new": b})
                elif a == b:
                    out["same"] += 1
                else:
                    ot, nt = of["targets"].get(tgt, {}), nf["targets"].get(tgt, {})
                    under = [name for name, k in LAYERS if ot.get(k) != nt.get(k)]
                    out["changed"].append(
                        {
                            **key,
                            "old": a,
                            "new": b,
                            "changed_under": under,
                            **{f"{k}": (ot.get(k), nt.get(k)) for _, k in LAYERS},
                        }
                    )
    return out


def markdown(res: dict) -> str:
    lines = [
        f"Unchanged cells: {res['same']}. Changed: {len(res['changed'])}. "
        f"Measured on one side only: {len(res['unmeasured'])}. Measured on neither side: "
        f"{len(res['neither'])}. Only in the new run: {len(res['new_coverage'])}. "
        f"Only in the old run: {len(res['dropped'])}.",
        "",
    ]
    if res["changed"]:
        lines += [
            "| Model | Check | Engine | Before | After | What changed underneath |",
            "|---|---|---|---|---|---|",
        ]
        for c in res["changed"]:
            why = ", ".join(c["changed_under"]) or "nothing (unexplained, likely flaky)"
            lines.append(
                f"| {c['family']} | `{c['check']}` | {c['target']} | {c['old']} | {c['new']} | {why} |"
            )
    if res["new_coverage"]:
        lines += ["", "New coverage:", ""]
        lines += [
            f"- {c['family']} on {c['target']}: `{c['check']}` {c['new']}"
            for c in res["new_coverage"]
        ]
    for title, key, fmt in (
        ("Measured on one side only:", "unmeasured", lambda c: f"{c['old']} -> {c['new']}"),
        ("Measured on neither side:", "neither", lambda c: "not measured"),
        ("Only in the old run:", "dropped", lambda c: c["old"]),
    ):
        if res[key]:
            lines += ["", title, ""]
            lines += [
                f"- {c['family']} on {c['target']}: `{c['check']}` {fmt(c)}" for c in res[key]
            ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("old", nargs="+", help="results JSONL of the earlier run (then --new)")
    ap.add_argument("--new", nargs="+", required=True, help="results JSONL of the later run")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    text = markdown(compare(load_rows(a.old), load_rows(a.new)))
    if a.out:
        a.out.write_text(text)
    print(text)


if __name__ == "__main__":
    main()
