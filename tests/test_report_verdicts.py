"""A timeout or crash must never be reported as an engine divergence."""

import unittest

from enginecheck.report import issue_drafts, row_verdict, summarize


def _row(target, status, weights="/w/model.gguf"):
    return {
        "target": target,
        "model": "M",
        "family": "fam",
        "check": "long_context_24k",
        "status": status,
        "detail": status,
        "seconds": 1.0,
        "weights": weights,
        "request": {},
    }


class Verdicts(unittest.TestCase):
    def test_error_only_cell_is_not_a_divergence(self):
        rows = [_row("gpu", "PASS")] * 3 + [_row("cpu", "ERROR")] * 3
        s = summarize(rows)
        self.assertEqual(
            row_verdict(s["fam"]["checks"]["long_context_24k"], s["fam"]["targets"]), "ok"
        )
        self.assertEqual(issue_drafts(s, "http://x"), [])

    def test_fail_with_same_weights_is_engine_suspect(self):
        rows = [_row("gpu", "PASS")] * 3 + [_row("cpu", "FAIL")] * 3
        s = summarize(rows)
        v = row_verdict(s["fam"]["checks"]["long_context_24k"], s["fam"]["targets"])
        self.assertEqual(v, "divergence: engine suspect")
        self.assertEqual(len(issue_drafts(s, "http://x")), 1)

    def test_fail_with_different_weights_is_cross_build(self):
        rows = [_row("gpu", "PASS")] * 3 + [_row("npu", "FAIL", "/w/other.bin")] * 3
        s = summarize(rows)
        v = row_verdict(s["fam"]["checks"]["long_context_24k"], s["fam"]["targets"])
        self.assertEqual(v, "divergence: cross-build")


if __name__ == "__main__":
    unittest.main()
