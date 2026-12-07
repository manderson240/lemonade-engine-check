"""The explicit decision goal changes the pick and the explanation."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from enginecheck.cli import check, verdicts
from enginecheck.client import LemonadeClient
from enginecheck.fake_server import FakeEngine
from enginecheck.fleet import pick
from tests.test_check_cli import SYSTEM_INFO, _args, model


def _candidate(alias, size_gb, kinds, secs):
    return {
        "alias": alias,
        "size_gb": size_gb,
        "kinds": list(kinds),
        "secs": dict(secs),
    }


class DecisionFleet(unittest.TestCase):
    def test_speed_picks_smallest_and_capability_picks_largest(self):
        small = _candidate("user.small", 1.0, ["tools"], {"tools": 1.0})
        big = _candidate("user.big", 2.0, ["tools"], {"tools": 1.0})
        self.assertEqual(pick([small, big], "tools", goal="speed")["alias"], "user.small")
        self.assertEqual(pick([small, big], "tools", goal="capability")["alias"], "user.big")

    def test_speed_with_capability_data_keeps_only_positive_solve_rates(self):
        small = _candidate("user.small", 1.0, ["tools"], {"tools": 1.0})
        big = _candidate("user.big", 2.0, ["tools"], {"tools": 1.0})
        cap = {"user.small": 0.0, "user.big": 0.9}
        self.assertEqual(
            pick([small, big], "tools", capability=cap, goal="speed")["alias"], "user.big"
        )

    def test_capability_with_data_picks_highest_solve_rate_not_size(self):
        small = _candidate("user.small", 1.0, ["tools"], {"tools": 1.0})
        big = _candidate("user.big", 2.0, ["tools"], {"tools": 1.0})
        cap = {"user.small": 0.9, "user.big": 0.1}
        self.assertEqual(
            pick([small, big], "tools", capability=cap, goal="capability")["alias"], "user.small"
        )

    def test_capability_without_data_prefers_largest_model(self):
        small = _candidate("user.small", 1.0, ["tools"], {"tools": 1.0})
        big = _candidate("user.big", 2.0, ["tools"], {"tools": 1.0})
        self.assertEqual(pick([small, big], "tools", goal="capability")["alias"], "user.big")

    def test_unknown_goal_raises_value_error(self):
        with self.assertRaises(ValueError):
            pick([], "tools", goal="unknown")


class DecisionCli(unittest.TestCase):
    def _run(self, model_list, bugs=frozenset(), **kw):
        d = tempfile.mkdtemp()
        out, err = io.StringIO(), io.StringIO()
        with FakeEngine(set(bugs)) as eng, redirect_stdout(out), redirect_stderr(err):
            code = check(
                _args(out_dir=d, **kw),
                LemonadeClient(eng.url, timeout=10),
                model_list,
                SYSTEM_INFO,
            )
        return code, out.getvalue(), err.getvalue(), Path(d)

    def _rows(self, out_dir: Path):
        results = out_dir / "results.jsonl"
        return [
            json.loads(x) for x in results.read_text(encoding="utf-8").splitlines() if x.strip()
        ]

    def test_goal_speed_picks_smallest_and_names_other_goal(self):
        models = [model("Small-GGUF"), model("Big-GGUF", size=2.0)]
        code, out, _err, d = self._run(models, models="gguf", goal="speed")
        v = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(v["goal"], "speed")
        self.assertEqual(v["use"]["tools"]["model"], "Small-GGUF")
        self.assertIn("Goal speed: smallest such model", v["use"]["tools"]["because"])
        self.assertTrue(
            any("with goal capability: Big-GGUF on" in s for s in v["would_change"]["tools"])
        )
        rows = self._rows(d)
        v_cap = verdicts(rows, models, "", goal="capability")
        self.assertEqual(v_cap["use"]["tools"]["model"], "Big-GGUF")
        self.assertEqual(v_cap["goal"], "capability")

    def test_goal_capability_picks_largest_and_explains_size_proxy(self):
        models = [model("Small-GGUF"), model("Big-GGUF", size=2.0)]
        code, out, _err, d = self._run(models, models="gguf", goal="capability")
        v = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(v["goal"], "capability")
        self.assertEqual(v["use"]["tools"]["model"], "Big-GGUF")
        self.assertIn(
            "size stands in for quality because no capability was measured for this kind",
            v["use"]["tools"]["because"],
        )
        self.assertTrue(
            any("with goal speed: Small-GGUF on" in s for s in v["would_change"]["tools"])
        )

    def test_max_gb_counterfactual_only_where_it_can_change_the_pick(self):
        models = [model("Small-GGUF"), model("Huge-GGUF", size=38.0)]
        _c, out, _e, _d = self._run(models, models="", max_gb=8.0, goal="capability")
        wc = json.loads(out)["would_change"]["tools"]
        self.assertIn("with --max-gb 38, 2 more pairs would be checked", wc)
        # Under goal speed a larger model can never become the smallest pick.
        _c, out, _e, _d = self._run(models, models="", max_gb=8.0, goal="speed")
        self.assertFalse(any("--max-gb" in w for w in json.loads(out)["would_change"]["tools"]))

    def test_max_gb_counterfactual_counts_only_pairs_plan_would_add(self):
        # The loom backend is only installable, so raising --max-gb still would not check it.
        models = [model("Small-GGUF"), model("Huge-Loom", recipe="loom", size=38.0)]
        _c, out, _e, _d = self._run(models, models="", max_gb=8.0, goal="capability")
        self.assertFalse(any("--max-gb" in w for w in json.loads(out)["would_change"]["tools"]))

    def test_max_gb_hint_rounds_up_so_the_model_is_included(self):
        models = [model("Small-GGUF"), model("Odd-GGUF", size=12.345649)]
        _c, _o, err, _d = self._run(models, models="", max_gb=8.0)
        self.assertIn("--max-gb 12.35", err)
        self.assertIn("1 downloaded model is larger", err)

    def test_router_hint_carries_the_goal(self):
        models = [model("Small-GGUF"), model("Big-GGUF", size=2.0)]
        _c, out, _e, _d = self._run(models, models="gguf", goal="capability", json=False)
        self.assertIn("--goal capability", out)

    def test_report_wording_follows_the_goal(self):
        from enginecheck.fleet import CAVEAT, CAVEAT_CAPABILITY

        models = [model("Small-GGUF"), model("Big-GGUF", size=2.0)]
        for goal, label, cav, other in (
            ("speed", "smallest that passed", CAVEAT, CAVEAT_CAPABILITY),
            ("capability", "chosen for capability", CAVEAT_CAPABILITY, CAVEAT),
        ):
            _code, _out, _err, d = self._run(models, models="gguf", goal=goal)
            page = (d / "report.html").read_text(encoding="utf-8")
            md = (d / "report.md").read_text(encoding="utf-8")
            self.assertIn(label + ". Largest that passed", page, goal)
            self.assertIn(cav, md, goal)
            self.assertNotIn(other, md, goal)

    def test_why_none_is_singular_for_one_skipped_model(self):
        models = [model("Small-GGUF"), model("Huge-GGUF", size=38.0)]
        _code, out, _err, _d = self._run(models, {"fenced_json"}, models="", max_gb=8.0)
        why = json.loads(out)["why_none"]
        self.assertIn("1 larger model was not checked", why["json"])

    def test_report_html_shows_would_change_under_the_pick(self):
        models = [model("Small-GGUF"), model("Big-GGUF", size=2.0)]
        _code, _out, _err, d = self._run(models, models="gguf", goal="speed")
        page = (d / "report.html").read_text(encoding="utf-8")
        self.assertIn("Would change: with goal capability: Big-GGUF on", page)

    def test_capability_caveat_makes_no_speed_claim(self):
        models = [model("Small-GGUF")]
        _code, _out, _err, d = self._run(models, models="gguf", goal="capability")
        md = (d / "report.md").read_text(encoding="utf-8").lower()
        self.assertIn("with goal capability the first pick", md)
        self.assertNotIn("slower", md)
        self.assertNotIn("faster", md)


class ReviewFixes(unittest.TestCase):
    def test_mcp_refuses_an_unknown_goal_before_loading(self):
        from enginecheck.mcp import Server
        from tests.test_mcp import CannedClient

        msg = Server(CannedClient("http://unused.invalid"), "x").call(
            "engine_check", {"models": "Small", "goal": "cheapest"}
        )
        self.assertIn("goal must be", msg)


if __name__ == "__main__":
    unittest.main()
