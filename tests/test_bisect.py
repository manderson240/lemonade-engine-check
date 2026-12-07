"""bisect blames the right layer, blames nothing when its probe is broken or the results are
mixed, and never disturbs a model it did not load."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from enginecheck import bisect
from enginecheck.checks import FAIL, PASS
from enginecheck.client import LemonadeClient, ServerError
from enginecheck.fake_server import FakeEngine

E, U = "ERROR", "UNSUPPORTED"


class Lemonade(LemonadeClient):
    """Fake Lemonade with state: what is loaded, with which options, and a decoy model."""

    def __init__(self, url, backend_url, preloaded=(), unload_fails=False, resident=None):
        super().__init__(url, timeout=10)
        self.backend_url, self.loaded, self.loads = backend_url, set(preloaded), []
        self.unload_fails = unload_fails
        self.resident = resident  # recipe_options health reports, None for not reported

    def load(self, model, **options):
        self.loads.append((model, options))
        self.loaded.add(model)
        return {}

    def unload(self, model=None):
        if self.unload_fails:
            raise ServerError(500, "busy")
        self.loaded.discard(model)
        return {}

    def health(self):
        rows = [{"model_name": "Decoy", "backend_url": "http://127.0.0.1:9/v1"}]
        for m in self.loaded:
            if m == "M" and self.backend_url:
                row = {
                    "model_name": "M",
                    "backend_url": self.backend_url + "/v1",
                    "launch_command": ["llama-server", "-m", "w.gguf"],
                }
                if self.resident is not None:
                    row["recipe_options"] = self.resident
                rows.append(row)
        return {"all_models_loaded": rows}


FAILED = {
    "model": "M",
    "engine": "llamacpp-hrx:hrx",
    "check": "json_object",
    "load_options": {"ctx_size": 32768},
    "control": "chat_basic",
}


def run(front_faults, engine_faults=(), engine_url=None, front_url=None, **kw):
    with FakeEngine(set(front_faults)) as front, FakeEngine(set(engine_faults)) as eng:
        lem = Lemonade(front_url or front.url, eng.url if engine_url is None else engine_url, **kw)
        return bisect.bisect_one(lem, FAILED, samples=3), lem


class Verdict(unittest.TestCase):
    def test_rules(self):
        F, P = FAIL, PASS
        self.assertEqual(bisect.verdict([F, F], [F, F], P), bisect.ENGINE)
        self.assertEqual(bisect.verdict([F, F], [P, P], P), bisect.LEMONADE)
        self.assertEqual(bisect.verdict([P, P], [F, F], P), bisect.GONE)
        self.assertTrue(bisect.verdict([F, F], [F, F], F).startswith("ERROR: the control"))
        # a request that never completed through Lemonade is not Lemonade's fault by default
        self.assertTrue(bisect.verdict([E, E], [P, P], P).startswith("ERROR: a request"))
        self.assertTrue(bisect.verdict([U, F], [F, F], P).startswith("ERROR: a request"))
        # mixed results on either side are reported with rates, never blamed
        self.assertEqual(
            bisect.verdict([F, P, F], [F, F, F], P),
            "inconclusive: fails 2 of 3 through Lemonade and 3 of 3 directly",
        )
        self.assertTrue(bisect.verdict([F, F, F], [F, P, P], P).startswith("inconclusive"))


class Bisect(unittest.TestCase):
    def test_a_fault_in_the_engine_is_blamed_on_the_engine(self):
        r, lem = run({"fenced_json"}, {"fenced_json"})
        self.assertEqual(r["verdict"], bisect.ENGINE)
        self.assertEqual(r["through_lemonade"], [FAIL] * 3)
        self.assertEqual(lem.loads, [("M", {"ctx_size": 32768})])  # the options that failed
        self.assertEqual(lem.loaded, set())  # and its own model is unloaded again
        self.assertEqual(r["launch_command"][0], "llama-server")  # M's process, not the decoy

    def test_a_fault_only_in_front_of_the_engine_is_blamed_on_lemonade(self):
        self.assertEqual(run({"fenced_json"}, set())[0]["verdict"], bisect.LEMONADE)

    def test_a_fault_that_is_gone_is_not_blamed(self):
        self.assertEqual(run(set(), {"fenced_json"})[0]["verdict"], bisect.GONE)

    def test_lemonade_not_answering_blames_nothing(self):
        r, _ = run(set(), set(), front_url="http://127.0.0.1:9")
        self.assertTrue(r["verdict"].startswith("ERROR: a request"), r["verdict"])

    def test_a_dead_engine_process_blames_nothing(self):
        r, lem = run({"fenced_json"}, engine_url="http://127.0.0.1:9")
        self.assertTrue(r["verdict"].startswith("ERROR: the control"), r["verdict"])
        self.assertEqual(lem.loaded, set())

    def test_a_broken_control_blames_nothing(self):
        r, _ = run({"fenced_json"}, {"fenced_json", "think_in_content"})
        self.assertTrue(r["verdict"].startswith("ERROR: the control"), r["verdict"])

    def test_no_backend_reported_blames_nothing_and_still_unloads(self):
        r, lem = run({"fenced_json"}, engine_url="")
        self.assertTrue(r["verdict"].startswith("ERROR: Lemonade reports no backend"))
        self.assertEqual(lem.loaded, set())

    def test_a_model_someone_else_loaded_is_left_alone(self):
        r, lem = run({"fenced_json"}, {"fenced_json"}, preloaded=("M",))
        self.assertIn("already loaded", r["verdict"])
        self.assertEqual(lem.loads, [])
        self.assertEqual(lem.loaded, {"M"})

    def test_a_process_with_other_options_than_requested_blames_nothing(self):
        r, lem = run({"fenced_json"}, {"fenced_json"}, resident={"ctx_size": 4096})
        self.assertTrue(r["verdict"].startswith("ERROR: the loaded process"), r["verdict"])
        self.assertEqual(r["option_mismatch"], {"ctx_size": {"requested": 32768, "loaded": 4096}})
        self.assertNotIn("through_lemonade", r)  # no check ran against the wrong process
        self.assertEqual(lem.loaded, set())

    def test_matching_or_unreported_options_still_bisect(self):
        self.assertEqual(
            run(
                {"fenced_json"},
                {"fenced_json"},
                resident={"ctx_size": 32768, "llamacpp_args": "--parallel 1"},
            )[0]["verdict"],
            bisect.ENGINE,
        )
        self.assertEqual(
            run({"fenced_json"}, {"fenced_json"}, resident={})[0]["verdict"], bisect.ENGINE
        )

    def test_a_failed_unload_is_reported(self):
        r, _ = run({"fenced_json"}, {"fenced_json"}, unload_fails=True)
        self.assertEqual(r["verdict"], bisect.ENGINE)
        self.assertIn("busy", r["unload_error"])


class Failures(unittest.TestCase):
    def test_failed_checks_once_each_with_a_passing_control(self):
        rows = [
            {"model": "M", "target": "t", "check": "json_object", "status": "FAIL"},
            {"model": "M", "target": "t", "check": "json_object", "status": "FAIL"},
            {"model": "M", "target": "t", "check": "chat_basic", "status": "FAIL"},
            {"model": "M", "target": "t", "check": "stop_sequence", "status": "PASS"},
            {"model": "M", "target": "t", "check": "long_context_8k", "status": "FAIL"},
            {"model": "M", "target": "t", "check": "tool_call", "status": "ERROR"},
        ]
        got = bisect.failures(rows)
        self.assertEqual([f["check"] for f in got], ["json_object", "chat_basic"])
        self.assertEqual({f["control"] for f in got}, {"stop_sequence"})  # chat_basic failed

    def test_nothing_to_do_says_so(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "results.jsonl")
            p.write_text(
                json.dumps({"model": "M", "target": "t", "check": "c", "status": "PASS"}) + "\n"
            )
            out = io.StringIO()
            with redirect_stdout(out):
                bisect.main([str(p), "--server", "http://127.0.0.1:9"])
        self.assertIn("nothing to bisect", out.getvalue())


if __name__ == "__main__":
    unittest.main()


class SameRequest(unittest.TestCase):
    def test_the_engine_gets_thinking_turned_off_the_way_lemonade_passes_it(self):
        sent, orig = [], LemonadeClient._request

        def record(self, method, path, payload=None, timeout=None):
            if path == "/v1/chat/completions":
                sent.append((self.base, payload))
            return orig(self, method, path, payload, timeout)

        LemonadeClient._request = record
        try:
            with FakeEngine() as front, FakeEngine() as eng:
                bisect.bisect_one(Lemonade(front.url, eng.url), FAILED, samples=1)
        finally:
            LemonadeClient._request = orig
        to_engine = [p for b, p in sent if b == eng.url]
        to_front = [p for b, p in sent if b == front.url]
        self.assertTrue(to_engine and to_front)
        for p in to_engine:
            self.assertNotIn("enable_thinking", p)
            self.assertEqual(p["chat_template_kwargs"], {"enable_thinking": False})
        for p in to_front:
            self.assertIs(p["enable_thinking"], False)
