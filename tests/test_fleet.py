"""The compiled fleet must route each request kind only to an engine that passed it."""

import io
import json
import unittest

from enginecheck.client import LemonadeClient
from enginecheck.fake_server import FakeEngine
from enginecheck.fleet import KINDS, compile_fleet
from enginecheck.report import summarize
from enginecheck.run import run_target

ALL = [c for names in KINDS.values() for c in names]
INFO = {
    "Small": {"recipe": "llamacpp", "checkpoint": "org/small:Q4_0", "size": 0.5},
    "Big": {"recipe": "llamacpp", "checkpoint": "org/big:Q4_0", "size": 8.0},
}


def _rows(label, model, faults, opts=None):
    buf = io.StringIO()
    target = {"label": label, "model": model, "family": "fam", "load_options": opts or {}}
    with FakeEngine(faults) as eng:
        run_target(LemonadeClient(eng.url, timeout=10), target, ALL, 1, buf)
    return [json.loads(x) for x in buf.getvalue().splitlines()]


def _rule(fleet, rid):
    return next(r for r in fleet["policy"]["routing"]["rules"] if r["id"] == rid)


class Fleet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Small model on a broken engine streams tool calls as text; the big one is correct.
        rows = _rows("cpu", "Small", {"stream_tool_call_as_content"}, {"llamacpp_backend": "cpu"})
        rows += _rows("vulkan", "Big", set(), {"llamacpp_backend": "vulkan", "ctx_size": 32768})
        cls.summary = {"fam": summarize(rows)["fam"]}
        # Both engines correct: the small one takes first try, the big one is the step model.
        both = _rows("cpu", "Small", set()) + _rows("vulkan", "Big", set())
        cls.both = {"fam": summarize(both)["fam"]}

    def test_fleet_follows_the_goal(self):
        speed = compile_fleet(self.both, INFO)["chosen"]["tools"]
        cap = compile_fleet(self.both, INFO, goal="capability")["chosen"]["tools"]
        self.assertTrue(speed.endswith("cpu"), speed)  # Small runs on cpu
        self.assertTrue(cap.endswith("vulkan"), cap)  # Big runs on vulkan

    def test_tools_skip_the_engine_that_failed_them(self):
        fleet = compile_fleet(self.summary, INFO, cloud="ollama.x:cloud")
        self.assertEqual(_rule(fleet, "tools")["route_to"], "user.fam-vulkan")

    def test_smallest_passing_model_wins_other_kinds(self):
        fleet = compile_fleet(self.summary, INFO, cloud="ollama.x:cloud")
        self.assertEqual(_rule(fleet, "json")["route_to"], "user.fam-cpu")
        self.assertEqual(fleet["policy"]["routing"]["default_model"], "user.fam-cpu")

    def test_alias_carries_the_tested_load_options(self):
        fleet = compile_fleet(self.summary, INFO)
        reg = {a["model_name"]: a for a in fleet["aliases"]}
        self.assertEqual(
            reg["user.fam-vulkan"]["recipe_options"],
            {"llamacpp_backend": "vulkan", "ctx_size": 32768},
        )
        self.assertEqual(reg["user.fam-vulkan"]["checkpoint"], "org/big:Q4_0")

    def test_unpassed_kind_goes_to_cloud(self):
        rows = _rows("cpu", "Small", {"tool_call_as_content", "stream_tool_call_as_content"})
        fleet = compile_fleet({"fam": summarize(rows)["fam"]}, INFO, cloud="ollama.x:cloud")
        self.assertEqual(_rule(fleet, "tools")["route_to"], "ollama.x:cloud")

    def test_consent_denied_rules_come_before_any_cloud_rule(self):
        fleet = compile_fleet(self.summary, INFO, cloud="ollama.x:cloud")
        rules = fleet["policy"]["routing"]["rules"]
        first_cloud = min(i for i, r in enumerate(rules) if r["route_to"] == "ollama.x:cloud")
        private = [i for i, r in enumerate(rules) if r["id"].startswith("private")]
        self.assertTrue(private and max(private) < first_cloud)
        self.assertTrue(all(rules[i]["route_to"] != "ollama.x:cloud" for i in private))

    def test_every_route_is_a_candidate(self):
        fleet = compile_fleet(self.summary, INFO, cloud="ollama.x:cloud")
        cands = set(fleet["policy"]["routing"]["candidates"])
        for r in fleet["policy"]["routing"]["rules"]:
            self.assertIn(r["route_to"], cands, r["id"])

    def test_ladder_climbs_local_before_cloud(self):
        fleet = compile_fleet(self.both, INFO, cloud="ollama.x:cloud")
        rules = fleet["policy"]["routing"]["rules"]
        ids = [r["id"] for r in rules]
        self.assertLess(ids.index("escalate-after-tool-errors"), ids.index("local-step"))
        self.assertLess(ids.index("local-step"), ids.index("tools"))
        step = _rule(fleet, "local-step")
        self.assertNotEqual(step["route_to"], "ollama.x:cloud")
        self.assertEqual(fleet["chosen"]["step"], step["route_to"])

        # streak buckets 1 and 2 go to the step model, 3 to cloud
        def eq(m):
            return sorted(m["metadata"]["any"])

        self.assertEqual(eq(step["match"]), ["1", "2"])
        self.assertEqual(eq(_rule(fleet, "escalate-after-tool-errors")["match"]), ["3"])

    def test_consent_denied_still_climbs_locally(self):
        fleet = compile_fleet(self.both, INFO, cloud="ollama.x:cloud")
        rules = fleet["policy"]["routing"]["rules"]
        self.assertEqual(rules[0]["id"], "private-step")
        self.assertEqual(rules[0]["route_to"], "user.fam-vulkan")
        self.assertEqual(_rule(fleet, "tools")["route_to"], "user.fam-cpu")

    def test_capability_gates_tool_routes(self):
        cap = {"user.fam-cpu": 0.0, "user.fam-vulkan": 0.8}
        fleet = compile_fleet(self.both, INFO, "ollama.x:cloud", capability=cap)
        self.assertEqual(_rule(fleet, "tools")["route_to"], "user.fam-vulkan")

    def test_one_pass_and_one_fail_is_not_verified(self):
        # The small engine passes the tool checks on one repeat and fails them on the next.
        rows = _rows("cpu", "Small", set()) + _rows("cpu", "Small", {"stream_tool_call_as_content"})
        rows += _rows("vulkan", "Big", set())
        fleet = compile_fleet({"fam": summarize(rows)["fam"]}, INFO, cloud="ollama.x:cloud")
        self.assertEqual(_rule(fleet, "tools")["route_to"], "user.fam-vulkan")

    def test_step_climbs_to_the_most_capable_model(self):
        rows = _rows("cpu", "Small", set()) + _rows("vulkan", "Big", set())
        rows += _rows("rocm", "Mid", set())
        info = {**INFO, "Mid": {"recipe": "llamacpp", "checkpoint": "org/mid:Q4_0", "size": 4.0}}
        cap = {"user.fam-cpu": 0.5, "user.fam-vulkan": 0.6, "user.fam-rocm": 0.9}
        fleet = compile_fleet(
            {"fam": summarize(rows)["fam"]}, info, "ollama.x:cloud", capability=cap
        )
        self.assertEqual(_rule(fleet, "tools")["route_to"], "user.fam-cpu")
        self.assertEqual(_rule(fleet, "local-step")["route_to"], "user.fam-rocm")

    def test_metadata_uses_only_operators_lemonade_accepts(self):
        # Released Lemonade (2026.50.2/50.3) rejects anything but key/equals/any/exists here.
        def walk(m):
            if "metadata" in m:
                yield m["metadata"]
            for k in ("any", "all"):
                for sub in m.get(k, []):
                    yield from walk(sub)
            if "not" in m:
                yield from walk(m["not"])

        fleet = compile_fleet(self.both, INFO, cloud="ollama.x:cloud")
        for r in fleet["policy"]["routing"]["rules"]:
            for md in walk(r["match"]):
                self.assertLessEqual(set(md), {"key", "equals", "any", "exists"}, r["id"])
                self.assertIsInstance(md.get("equals", ""), str, r["id"])
                self.assertTrue(all(isinstance(v, str) for v in md.get("any", [])), r["id"])

    def test_compiled_policy_passes_amd_validator(self):
        fleet = compile_fleet(self.both, INFO, cloud="ollama.x:cloud")
        self.assertEqual([i for i in fleet["amd_validator"] if i["severity"] == "error"], [])

    def test_amd_validator_rejects_numeric_comparator(self):
        # Discriminating control: the validator must catch the gte rule released servers refuse.
        from enginecheck._vendor.amd_router_validator.validate import validate

        fleet = compile_fleet(self.both, INFO, cloud="ollama.x:cloud")
        bad = json.loads(json.dumps(fleet["policy"]))
        bad["routing"]["rules"][2]["match"] = {"metadata": {"key": "tool_error_streak", "gte": 3}}
        self.assertTrue([i for i in validate(bad) if i["severity"] == "error"])


if __name__ == "__main__":
    unittest.main()
