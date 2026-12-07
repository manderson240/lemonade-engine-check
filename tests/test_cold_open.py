"""The demo cold open replays committed evidence offline and prints the fields the script narrates."""

import os
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "cold_open.sh"


def run(*args):
    # An unreachable proxy for any accidental network use: the replay must not need a server.
    env = {**os.environ, "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9"}
    return subprocess.run(
        ["bash", str(SCRIPT), *args], capture_output=True, text=True, timeout=30, env=env, cwd="/"
    )


class ColdOpen(unittest.TestCase):
    def test_overflow_replay(self):
        r = run()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ctx 8192", r.stdout)
        self.assertIn("stream disconnected before completion", r.stdout)
        self.assertIn(
            "HTTP 400: request (8666 tokens) exceeds the available context size (8192 tokens)",
            r.stdout,
        )

    def test_success_replay(self):
        r = run("--success")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Qwen3-4B-GGUF on llamacpp:vulkan  ctx 32768", r.stdout)
        self.assertIn("Codex ran 4 shell commands. Outputs: 3. Exit codes: [0]", r.stdout)
        self.assertIn("the one its answer cites: find . -type f -name '*.txt' | wc -l", r.stdout)
        self.assertIn("There are 3 .txt files in the current directory.", r.stdout)
        self.assertNotIn("**", r.stdout)
        self.assertIn("Turn input tokens: 17854", r.stdout)
        self.assertIn("messages_stream   FAIL", r.stdout)

    def test_unknown_flag_is_refused(self):
        self.assertEqual(run("--live").returncode, 2)


if __name__ == "__main__":
    unittest.main()
