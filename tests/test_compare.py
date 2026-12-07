"""Release-to-release comparison: every changed cell, with what changed underneath it."""

import unittest

from enginecheck.compare import compare


def row(
    check, status, server="2026.50.3", build="b12973", weights="/w/q.gguf", target="llamacpp:vulkan"
):
    return {
        "family": "Qwen3-4B",
        "model": "Qwen3-4B-GGUF",
        "check": check,
        "target": target,
        "status": status,
        "seconds": 1.0,
        "server_version": server,
        "engine_build": build,
        "weights": weights,
    }


class Compare(unittest.TestCase):
    def test_fixed_by_an_engine_build_change(self):
        old = [row("stop_sequence", "FAIL"), row("stop_sequence", "FAIL")]
        new = [row("stop_sequence", "PASS", "2026.50.5", "b13002")] * 2
        (c,) = compare(old, new)["changed"]
        self.assertEqual((c["old"], c["new"]), ("FAIL", "PASS"))
        self.assertEqual(c["changed_under"], ["server", "engine build"])

    def test_same_stack_flip_is_flagged_as_unexplained(self):
        old = [row("json_schema", "PASS")] * 2
        new = [row("json_schema", "PASS"), row("json_schema", "FAIL")]
        (c,) = compare(old, new)["changed"]
        self.assertEqual(c["new"], "FAIL")
        self.assertEqual(
            c["changed_under"], []
        )  # nothing changed underneath: flaky, not a regression

    def test_errors_are_unmeasured_not_changes(self):
        old = [row("long_context_24k", "PASS")] * 2
        new = [row("long_context_24k", "ERROR")] * 2
        res = compare(old, new)
        self.assertEqual(res["changed"], [])
        self.assertEqual(len(res["unmeasured"]), 1)

    def test_new_engine_is_coverage_not_a_change(self):
        old = [row("chat_basic", "PASS")]
        new = [row("chat_basic", "PASS"), row("chat_basic", "PASS", target="loom:hrx")]
        res = compare(old, new)
        self.assertEqual(res["changed"], [])
        self.assertEqual([(c["target"]) for c in res["new_coverage"]], ["loom:hrx"])

    def test_refused_rows_do_not_hide_measured_passes(self):
        old = [row("long_context_8k", "ERROR")] * 2 + [row("long_context_8k", "PASS")] * 2
        new = [row("long_context_8k", "PASS", "2026.50.5")] * 2
        res = compare(old, new)
        self.assertEqual((res["same"], res["unmeasured"], res["changed"]), (1, [], []))

    def test_unmeasured_on_both_sides_is_its_own_category(self):
        old = [row("long_context_24k", "ERROR")] * 2
        new = [row("long_context_24k", "ERROR", "2026.50.5")] * 2
        res = compare(old, new)
        self.assertEqual((len(res["neither"]), res["unmeasured"]), (1, []))

    def test_cells_only_in_the_old_run_are_listed(self):
        old = [row("chat_basic", "PASS"), row("chat_basic", "PASS", target="cpu:x")]
        new = [row("chat_basic", "PASS")]
        self.assertEqual([c["target"] for c in compare(old, new)["dropped"]], ["cpu:x"])


if __name__ == "__main__":
    unittest.main()
