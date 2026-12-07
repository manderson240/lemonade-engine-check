"""Fail on em dashes, en dashes or semicolons in prose. Code blocks and `code spans` are skipped.

Usage: python3 scripts/prose_gate.py FILE... (prints each hit, exit 1 if any)
"""

import re
import sys

hits = []
for path in sys.argv[1:]:
    fenced = False
    with open(path, encoding="utf-8") as f:
        lines = list(f)
    for n, line in enumerate(lines, 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced or line.startswith("    "):
            continue
        prose = re.sub(r"`[^`]*`", "", line)
        if re.search(r"[–—;]", prose):
            hits.append(f"{path}:{n}: {line.strip()[:120]}")
print("\n".join(hits))
sys.exit(1 if hits else 0)
