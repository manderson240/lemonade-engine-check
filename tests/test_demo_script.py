"""The demo script replays only committed evidence, so it runs offline with no pause and exits 0."""

import os
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "demo.sh"


class DemoScript(unittest.TestCase):
    def test_runs_offline_with_no_pause(self):
        # An unreachable proxy for any accidental network use: the replay must not need a server.
        env = {
            **os.environ,
            "http_proxy": "http://127.0.0.1:9",
            "https_proxy": "http://127.0.0.1:9",
        }
        r = subprocess.run(
            ["bash", str(SCRIPT), "--no-pause"],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
            cwd="/",
            stdin=subprocess.DEVNULL,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        # The banner says every shot is a replay, then the live-only HRX check, then shots 0 to 5.
        self.assertTrue(
            r.stdout.startswith("Every shot below is replayed from committed evidence.")
        )
        self.assertLess(r.stdout.index("Only for live footage"), r.stdout.index("# 0. "))
        marks = [r.stdout.index(f"# {n}. ") for n in range(6)]
        self.assertEqual(marks, sorted(marks))
        self.assertIn("HTTP 400: request (8666 tokens)", r.stdout)
        self.assertIn("Codex: exit 0", r.stdout)
        self.assertIn("final plus 113 of 124", r.stdout)
        self.assertIn('"max_cloud_calls": 0', r.stdout)

    def test_unknown_flag_is_refused(self):
        r = subprocess.run(["bash", str(SCRIPT), "--bogus"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
