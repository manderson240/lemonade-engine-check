"""Re-render the published report pages offline from their committed inputs. No server is used.

Usage: python3 scripts/render_pages.py          (writes the pages)
       python3 scripts/render_pages.py --check  (exit 1 if a committed page differs)

Pages:
- results/published/try-it-latest/report.html and report.md, from results.jsonl and verdicts.json
- results/published/engine-matrix-lemonade-2026.50.5/report.html, from the three 2026.50.5 matrix files
- results/published/stream-sweep-2026.50.5/report.html, from stream-sweep-2026.50.5.json
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from enginecheck.cli import use_markdown  # noqa: E402
from enginecheck.fleet import caveat  # noqa: E402
from enginecheck.report import html_page, load_rows, markdown, summarize  # noqa: E402

PUB = ROOT / "results" / "published"
MATRIX = [
    PUB / f"engine-matrix-{m}-lemonade-2026.50.5.jsonl" for m in ("qwen3-4b", "qwen3.5-4b", "qwen4")
]


def _sweep_module():
    spec = importlib.util.spec_from_file_location(
        "render_sweep", ROOT / "scripts" / "render_sweep.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def pages() -> dict[Path, str]:
    """Each output path and its content, built from the committed inputs."""
    out = {}
    d = PUB / "try-it-latest"
    v = json.loads((d / "verdicts.json").read_text(encoding="utf-8"))
    s = summarize(load_rows([str(d / "results.jsonl")]))
    title = "Lemonade engine check"
    out[d / "report.html"] = html_page(
        s, title, intro_md=use_markdown(v), verdicts=v, caveat=caveat(v["goal"])
    )
    out[d / "report.md"] = f"# {title}\n\n" + use_markdown(v) + markdown(s)
    out[PUB / "engine-matrix-lemonade-2026.50.5" / "report.html"] = html_page(
        summarize(load_rows([str(p) for p in MATRIX])), "Lemonade engine matrix, 2026.50.5"
    )
    sweep = json.loads((PUB / "stream-sweep-2026.50.5.json").read_text(encoding="utf-8"))
    out[PUB / "stream-sweep-2026.50.5" / "report.html"] = _sweep_module().page(sweep)
    return out


def main(argv: list[str]) -> int:
    stale = []
    for path, text in pages().items():
        if "--check" in argv:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                stale.append(path)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(path.relative_to(ROOT))
    for p in stale:
        print(f"differs: {p.relative_to(ROOT)}")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
