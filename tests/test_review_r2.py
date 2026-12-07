"""Regressions for the round 2 reviews (build/reviews/r2-*.md). No real server: FakeEngine only."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from enginecheck.cli import check
from enginecheck.client import LemonadeClient
from enginecheck.fake_server import FakeEngine
from enginecheck.mcp import Server
from tests.test_check_cli import MODELS, SYSTEM_INFO, _args
from tests.test_review_r1 import StateClient, _verdicts


def _check(eng, d, **kw):
    with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
        check(_args(out_dir=d, **kw), LemonadeClient(eng.url, timeout=10), MODELS, SYSTEM_INFO)
    return json.loads(Path(d, "verdicts.json").read_text(encoding="utf-8")), out.getvalue()


def _pairs(d):
    rows = [json.loads(x) for x in Path(d, "results.jsonl").read_text().splitlines() if x.strip()]
    return {(r["model"], r["target"]) for r in rows}


class SecondCheckKeepsTheFirst(unittest.TestCase):
    def test_checking_one_more_model_does_not_erase_the_others(self):
        with FakeEngine(set()) as eng, tempfile.TemporaryDirectory() as d:
            _check(eng, d, models="Small")
            first = _pairs(d)
            _check(eng, d, models="Npu")
            both = _pairs(d)
        self.assertTrue(first)
        self.assertTrue(first <= both, "the earlier pairs were dropped")
        self.assertTrue(any(m == "Npu-FLM" for m, _ in both))

    def test_a_run_on_another_server_starts_clean(self):
        with FakeEngine(set()) as eng, tempfile.TemporaryDirectory() as d:
            _check(eng, d, models="Small")
            v = json.loads(Path(d, "verdicts.json").read_text())
            v["server"] = "http://elsewhere.invalid"
            Path(d, "verdicts.json").write_text(json.dumps(v))
            _check(eng, d, models="Npu")
            self.assertFalse(any(m == "Small-GGUF" for m, _ in _pairs(d)))


class EmptyPickSaysWhy(unittest.TestCase):
    def test_a_kind_nothing_passed_names_the_checks_and_the_skipped_large_model(self):
        with FakeEngine({"tool_call_as_content"}) as eng, tempfile.TemporaryDirectory() as d:
            v, _ = _check(eng, d, models="", json=True)
        self.assertIsNone(v["use"]["tools"])
        self.assertIn("tool", v["why_none"]["tools"])
        self.assertIn("1 larger model was not checked", v["why_none"]["tools"])
        self.assertIn("Huge-GGUF", [s["model"] for s in v["not_checked"]])


class NoiseTiesShownToHumans(unittest.TestCase):
    def test_console_and_report_list_the_pairs_within_noise(self):
        with FakeEngine(set()) as eng, tempfile.TemporaryDirectory() as d:
            v, console = _check(eng, d, models="Small", json=False)
            report = Path(d, "report.md").read_text()
        near = v["use"]["chat"].get("within_noise_of")
        self.assertTrue(near, "the fake engine answers every pair alike, so ties are expected")
        self.assertIn("within noise", console)
        self.assertIn("Within noise of", report)


class McpServerMismatchIsStale(unittest.TestCase):
    def test_verdicts_from_another_server_are_stale(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "verdicts.json").write_text(json.dumps(_verdicts(server="http://other:13305")))
            v = json.loads(Server(StateClient(), d).call("engine_verdicts", {}))
        self.assertFalse(v["matches_this_server"])
        self.assertTrue(v["stale"])
        self.assertTrue(any("other:13305" in r for r in v["stale_reasons"]))

    def test_no_verdicts_names_where_it_looked(self):
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as d:
            os.chdir(d)
            try:
                msg = Server(StateClient(), str(Path(d, "nowhere"))).call("engine_verdicts", {})
            finally:
                os.chdir(cwd)
        self.assertIn("nowhere", msg)


if __name__ == "__main__":
    unittest.main()
