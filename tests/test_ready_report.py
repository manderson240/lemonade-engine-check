"""READY.md must carry the bundle's own route checks, so the bundle claim has a committed source."""

import tempfile
import unittest
from pathlib import Path

from enginecheck.ready import report

FLEET = {"policy": {"routing": {"rules": [], "default_model": "m"}}, "candidates": []}
ROUTE = {"expect": "tools", "status": "PASS", "got_rule": "tools", "route_to": "user.x"}


class Report(unittest.TestCase):
    def test_bundle_routes_are_written(self):
        bundle = {"version": "v", "registered": ["user.x"], "errors": [], "routes": [ROUTE]}
        with tempfile.TemporaryDirectory() as d:
            text = report(Path(d), {}, FLEET, [], bundle, [])
        part = text.split("checked again by the bundle")[1]
        self.assertIn("| tools | PASS | tools | `user.x` |", part)


if __name__ == "__main__":
    unittest.main()
