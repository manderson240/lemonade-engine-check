import unittest

from enginecheck.harnesses import HARNESSES, agents, agents_line

ALL = {c: ["PASS"] for _, needs in HARNESSES.values() for c in needs}


class Harnesses(unittest.TestCase):
    def test_all_pass_is_ready_everywhere(self):
        self.assertTrue(all(v["status"] == "ready" for v in agents(ALL).values()))

    def test_responses_route_missing_blocks_only_codex(self):
        # Loom and FLM answer /v1/responses with not found: Codex cannot work, chat harnesses can.
        a = agents({**ALL, "responses_api": ["FAIL"], "responses_stream": ["FAIL"]})
        self.assertEqual(a["codex"]["status"], "not ready")
        self.assertEqual(a["codex"]["failed"], ["responses_api", "responses_stream"])
        for n in ("pi", "opencode", "hermes agent", "claude code"):
            self.assertEqual(a[n]["status"], "ready", n)

    def test_messages_index_gap_blocks_only_claude_code(self):
        a = agents({**ALL, "messages_stream": ["FAIL"]})
        self.assertEqual(a["claude code"]["status"], "not ready")
        self.assertEqual(a["codex"]["status"], "ready")

    def test_context_too_small_blocks_every_harness(self):
        a = agents({**ALL, "harness_request": ["UNSUPPORTED"]})
        self.assertTrue(all(v["status"] == "not ready" for v in a.values()))

    def test_not_run_or_error_is_unknown_never_ready(self):
        missing = {k: v for k, v in ALL.items() if k != "harness_request"}
        self.assertTrue(all(v["status"] == "unknown" for v in agents(missing).values()))
        err = agents({**ALL, "tool_roundtrip": ["PASS", "ERROR"]})
        self.assertEqual(err["pi"]["status"], "unknown")
        self.assertEqual(err["codex"]["status"], "ready")

    def test_one_failed_repeat_is_not_ready(self):
        a = agents({**ALL, "tool_call_stream": ["PASS", "FAIL"]})
        self.assertEqual(a["opencode"]["status"], "not ready")

    def test_line_names_the_reason(self):
        line = agents_line(agents({**ALL, "responses_api": ["FAIL"]}))
        self.assertIn("ready: claude code, pi, opencode, hermes agent", line)
        self.assertIn("codex not ready (responses_api)", line)


if __name__ == "__main__":
    unittest.main()
