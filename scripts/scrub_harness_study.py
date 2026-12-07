"""Remove private paths and names from results/published/harness-study, the same way every time.

Changes, and only these:
- the home folder becomes ~, and the agent temp folder becomes $TMPDIR
- any list of 3 or more colon separated paths (a PATH value in an error message) becomes <PATH>
- private router names on the server (user.<name> routers of my own) become user.private-router
- the not-run note written by the runner before the Hermes Agent rename gets the renamed text
- a server log line that names a model other than the cell's own model is dropped, because the
  log window can hold other clients' requests

No status, count, token number or answer text is changed. Run it again and nothing changes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path("results/published/harness-study")
HOME = str(Path.home())
SUBS = [
    (re.compile(re.escape(HOME)), "~"),
    (re.compile(r"/tmp/[c]laude-\d+"), "$TMPDIR"),
    (re.compile(r'(?:~?/[^\s:"\\]+:){2,}~?/[^\s"\\]*'), "<PATH>"),
    (re.compile(r"user\.[Cc]ohezion[-A-Za-z0-9]*"), "user.private-router"),
    (
        re.compile(
            r'"[h]ermes": "not run: [H]ermes runs from ~/\.[h]ermes, the home of a live bot, so any run writes there"'
        ),
        '"hermes agent": "not run: Hermes Agent runs from its own home folder, here the home of a '
        'live bot, so any run writes there"',
    ),
]
MODEL = re.compile(r"\b[A-Za-z0-9][A-Za-z0-9.-]*-(?:GGUF|FLM|Loom|HRX)\b")


def scrub_text(s: str) -> str:
    for pat, rep in SUBS:
        s = pat.sub(rep, s)
    return s


def scrub_cell(path: Path) -> None:
    d = json.loads(path.read_text())
    if isinstance(d, dict) and "server_log" in d and "model" in d:
        d["server_log"] = [
            ln for ln in d["server_log"] if all(m == d["model"] for m in MODEL.findall(ln))
        ]
        path.write_text(json.dumps(d, indent=1))


def main() -> None:
    for p in sorted(ROOT.rglob("*")):
        if p.is_file() and p.suffix in (".json", ".txt", ".jsonl", ".md", ".html"):
            if p.suffix == ".json":
                scrub_cell(p)
            text = p.read_text(errors="replace")
            new = scrub_text(text)
            if new != text:
                p.write_text(new)
                print("scrubbed", p)


if __name__ == "__main__":
    main()
