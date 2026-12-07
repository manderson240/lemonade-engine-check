"""`enginecheck check` plans only what this machine can run, and routes only to what passed."""

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from enginecheck.cli import check
from enginecheck.client import LemonadeClient, ServerError
from enginecheck.discover import plan
from enginecheck.fake_server import FakeEngine

SYSTEM_INFO = {
    "recipes": {
        "llamacpp": {
            "backends": {
                "vulkan": {"state": "installed"},
                "cpu": {"state": "installed"},
                "cuda": {"state": "unsupported"},
            }
        },
        "flm": {"backends": {"npu": {"state": "installed"}}},
        "loom": {"backends": {"hrx": {"state": "installable"}}},
        "whispercpp": {"backends": {"cpu": {"state": "installed"}}},
    }
}


def model(mid, recipe="llamacpp", size=1.0, downloaded=True, labels=("chat", "tool-calling")):
    return {
        "id": mid,
        "recipe": recipe,
        "size": size,
        "downloaded": downloaded,
        "labels": list(labels),
    }


MODELS = [
    model("Small-GGUF"),
    model("Npu-FLM", recipe="flm"),
    model("Remote-GGUF", downloaded=False),
    model("Loom-Model", recipe="loom"),  # backend only installable
    model("Whisper", recipe="whispercpp", labels=("transcription",)),
    model("Embed-GGUF", labels=("embeddings",)),
    model("Huge-GGUF", size=38.0),
]


class Plan(unittest.TestCase):
    def test_only_downloaded_chat_models_on_installed_engines(self):
        targets, skipped = plan(MODELS, SYSTEM_INFO)
        pairs = {(t["model"], t["label"]) for t in targets}
        self.assertEqual(
            pairs,
            {
                ("Small-GGUF", "llamacpp:vulkan"),
                ("Small-GGUF", "llamacpp:cpu"),
                ("Npu-FLM", "flm:npu"),
            },
        )
        reasons = {s["model"]: s["reason"] for s in skipped}
        self.assertEqual(reasons["Remote-GGUF"], "not downloaded")
        self.assertIn("no installed loom", reasons["Loom-Model"])
        self.assertIn("not a chat model", reasons["Whisper"])
        self.assertIn("not a chat model", reasons["Embed-GGUF"])
        self.assertIn("above --max-gb", reasons["Huge-GGUF"])

    def test_llamacpp_backend_is_pinned_in_load_options(self):
        targets, _ = plan(MODELS, SYSTEM_INFO, include=["small"])
        self.assertEqual(
            sorted(t["load_options"]["llamacpp_backend"] for t in targets),
            ["cpu", "vulkan"],
        )
        flm, _ = plan(MODELS, SYSTEM_INFO, include=["npu"])
        self.assertNotIn("llamacpp_backend", flm[0]["load_options"])

    def test_chat_is_decided_by_the_lemonade_chat_label(self):
        # Label sets as /api/v1/models reports them on my machine (build/inventory.txt). Lemonade
        # documents `chat` as the label that makes a model an LLM, and `vision` as a trait of one.
        models = [
            model("ocr-FLM", recipe="flm", labels=("vision", "tool-calling", "chat")),
            model("vl-single-FLM", recipe="flm", labels=("vision", "single-turn", "chat")),
            model(
                "omni-FLM",
                recipe="flm",
                labels=("audio", "vision", "reasoning", "chat-transcription", "chat"),
            ),
            model("embed-FLM", recipe="flm", labels=("embeddings",)),
            model("d3-FLM", recipe="flm", labels=("decision", "classification", "systemone")),
            model("Embed8-GGUF", labels=("custom", "embeddings")),
            model("Traits-GGUF", labels=("reasoning", "tool-calling")),
            model("Moon", recipe="moonshine", labels=("transcription", "realtime-transcription")),
        ]
        targets, skipped = plan(models, SYSTEM_INFO)
        self.assertEqual({t["model"] for t in targets}, {"ocr-FLM", "vl-single-FLM", "omni-FLM"})
        reasons = {s["model"]: s["reason"] for s in skipped}
        for mid in ("embed-FLM", "d3-FLM", "Embed8-GGUF", "Traits-GGUF", "Moon"):
            self.assertIn("not a chat model", reasons[mid])


def _args(**kw):
    base = {
        "run": True,
        "models": "",
        "max_gb": 8.0,
        "goal": "speed",
        "full": False,
        "repeats": 1,
        "json": True,
        "verbose": False,
    }
    return argparse.Namespace(**{**base, **kw})


class CheckEndToEnd(unittest.TestCase):
    def _run(self, faults, **kw):
        with FakeEngine(faults) as eng, tempfile.TemporaryDirectory() as d:
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = check(
                    _args(out_dir=d, **{"models": "small", **kw}),
                    LemonadeClient(eng.url, timeout=10),
                    MODELS,
                    SYSTEM_INFO,
                )
            return code, out.getvalue(), err.getvalue()

    def test_plan_only_loads_nothing(self):
        code, out, err = self._run(set(), run=False)
        self.assertEqual(code, 0)
        self.assertEqual(out, "")  # JSON mode keeps stdout clean
        self.assertIn("Nothing was loaded", err)

    def test_correct_engine_is_recommended(self):
        code, out, _ = self._run(set())
        v = json.loads(out)
        self.assertEqual(code, 0)
        self.assertTrue(all(t["all_passed"] for t in v["targets"]))
        self.assertEqual(set(v["use"]), {"tools", "json", "chat"})  # long context not checked
        self.assertEqual(v["use"]["tools"]["model"], "Small-GGUF")

    def test_broken_engine_gets_no_route_for_what_it_failed(self):
        # Both pairs hit the same fake engine, so both stream tool calls as plain text.
        _, out, _ = self._run({"stream_tool_call_as_content"})
        v = json.loads(out)
        self.assertIsNone(v["use"]["tools"])
        self.assertIn("FAIL", v["targets"][0]["checks"]["tool_call_stream"])
        self.assertIsNotNone(v["use"]["chat"])

    def test_engines_filter_keeps_only_matching_engines(self):
        _, _, err = self._run(set(), run=False, engines="vulkan")
        planned = [ln for ln in err.splitlines() if ln.startswith("   ") and "Small" in ln]
        self.assertTrue(planned)
        self.assertTrue(all("vulkan" in ln for ln in planned), planned)

    def test_harness_readiness_is_unknown_without_the_large_request(self):
        # harness_request only runs with --full, so no harness may be called ready without it.
        _, out, _ = self._run(set())
        agents = json.loads(out)["targets"][0]["agents"]
        self.assertEqual({a["status"] for a in agents.values()}, {"unknown"})
        self.assertIn("harness_request", agents["pi"]["unknown"])

    def test_larger_models_are_named_with_the_flag_that_checks_them(self):
        _, _, err = self._run(set(), run=False, models="")
        self.assertIn("1 downloaded model is larger than --max-gb 8 (up to 38 GB)", err)
        self.assertIn("Add --max-gb 38", err)

    def test_a_filter_that_matches_nothing_fails_and_lists_the_ids(self):
        code, _, err = self._run(set(), run=False, models="zzz")
        self.assertEqual(code, 1)
        self.assertIn("No downloaded model matches --models zzz", err)
        self.assertIn("Small-GGUF", err)

    def test_the_size_note_comes_before_the_pair_list(self):
        _, _, err = self._run(set(), run=False, models="")
        self.assertLess(err.index("larger than --max-gb"), err.index("pairs to check"))

    def test_people_get_the_recommendation_and_the_reason(self):
        with FakeEngine(set()) as eng, tempfile.TemporaryDirectory() as d:
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                check(
                    _args(out_dir=d, models="small", json=False),
                    LemonadeClient(eng.url, timeout=10),
                    MODELS,
                    SYSTEM_INFO,
                )
            report = Path(d, "report.md").read_text(encoding="utf-8")
            page = Path(d, "report.html").read_text(encoding="utf-8")
        self.assertIn("why: passed 3 of the 3 kinds checked", out.getvalue())
        self.assertIn("A coding agent usually wants the largest", out.getvalue())
        self.assertIn("A coding agent usually wants the largest", report)
        self.assertIn("| tools | Small-GGUF on ", report.split("How to read")[0])
        self.assertIn("| tools | Small-GGUF on ", page)


if __name__ == "__main__":
    unittest.main()


class ReviewRegressions(unittest.TestCase):
    """Defects found by the independent review on 2026-12-05."""

    def test_unknown_size_is_skipped_not_treated_as_smallest(self):
        odd = [
            model("NullSize-GGUF", size=None),
            {"id": "NoLabels", "recipe": "llamacpp", "size": 1.0, "downloaded": True},
            model("StrLabels", labels="chat"),
            model("Small-GGUF"),
            model("Small-GGUF"),  # duplicate id
            {"recipe": "llamacpp", "size": 1.0, "downloaded": True, "labels": ["chat"]},
        ]
        targets, skipped = plan(odd, SYSTEM_INFO)
        self.assertEqual({t["model"] for t in targets}, {"Small-GGUF"})
        self.assertEqual(len(targets), 2)  # vulkan and cpu once each
        reasons = {s["model"]: s["reason"] for s in skipped}
        self.assertIn("size unknown", reasons["NullSize-GGUF"])

    def test_malformed_backends_do_not_crash(self):
        info = {
            "recipes": {"llamacpp": {"backends": ["vulkan"]}, "flm": {"backends": {"npu": "x"}}}
        }
        targets, _ = plan(MODELS, info)
        self.assertEqual(targets, [])

    def test_a_model_that_never_loads_is_reported_and_fails_the_run(self):
        class NoLoad(LemonadeClient):
            def load(self, model, **options):
                raise ServerError(500, "load failed")

        with tempfile.TemporaryDirectory() as d:
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = check(
                    _args(out_dir=d, models="small"),
                    NoLoad("http://127.0.0.1:9"),
                    MODELS,
                    SYSTEM_INFO,
                )
        v = json.loads(out.getvalue())
        self.assertEqual(code, 2)
        self.assertEqual(len(v["targets"]), 2)
        self.assertTrue(all(t["load_error"] for t in v["targets"]))


class Platforms(unittest.TestCase):
    def test_ryzen_ai_npu_models_are_planned(self):
        info = {"recipes": {"ryzenai-llm": {"backends": {"npu": {"state": "installed"}}}}}
        targets, _ = plan([model("Phi-4-mini-NPU", recipe="ryzenai-llm")], info)
        self.assertEqual(
            [(t["model"], t["label"]) for t in targets], [("Phi-4-mini-NPU", "ryzenai-llm:npu")]
        )

    def test_server_address_follows_lemonade_env(self):
        from unittest import mock

        from enginecheck.client import default_server

        with mock.patch.dict("os.environ", {"LEMONADE_HOST": "0.0.0.0", "LEMONADE_PORT": "8020"}):
            self.assertEqual(default_server(), "http://localhost:8020")
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(default_server(), "http://localhost:13305")


class BusyServer(unittest.TestCase):
    """A 503 on load means busy now (a memory guard, a proxy): wait and retry, then give up."""

    def _client(self, statuses):
        calls = []

        class Client(LemonadeClient):
            load_retry_wait_s = 0

            def post_json(self, path, payload, timeout=None):
                calls.append(path)
                status = statuses[len(calls) - 1]
                if status != 200:
                    raise ServerError(status, "busy")
                return {"status": "success"}

        return Client("http://x"), calls

    def test_a_refused_load_is_retried(self):
        client, calls = self._client([503, 503, 200])
        self.assertEqual(client.load("m"), {"status": "success"})
        self.assertEqual(len(calls), 3)

    def test_retries_stop_and_other_errors_are_not_retried(self):
        client, calls = self._client([503, 503, 503])
        with self.assertRaises(ServerError):
            client.load("m")
        self.assertEqual(len(calls), 3)
        client, calls = self._client([404])
        with self.assertRaises(ServerError):
            client.load("m")
        self.assertEqual(len(calls), 1)


class UsableVerdicts(unittest.TestCase):
    """What the cold usability tests asked for: one engine, an actionable pick, honest labels."""

    def test_one_all_round_engine_gets_every_route(self):
        from enginecheck.fleet import pick

        kinds = ["tools", "json", "chat"]
        a = {"size_gb": 0.4, "kinds": kinds, "secs": {"tools": 0.10, "json": 0.2, "chat": 0.2}}
        b = {"size_gb": 0.4, "kinds": kinds, "secs": {"tools": 0.09, "json": 0.4, "chat": 0.4}}
        self.assertEqual({id(pick([a, b], k)) for k in kinds}, {id(a)})

    def test_pairs_the_timing_cannot_separate_are_named_beside_the_pick(self):
        from enginecheck.cli import NOISE_S, within_noise

        kinds = ["tools", "json", "chat"]

        def cand(engine, secs, size=0.4, k=kinds):
            return {
                "model": "M",
                "target": engine,
                "size_gb": size,
                "kinds": k,
                "secs": {"tools": secs, "json": 0.0, "chat": 0.0},
            }

        best = cand("vulkan", 2.0)
        near = cand("rocm", 2.0 + NOISE_S - 0.1)
        far = cand("cpu", 2.0 + NOISE_S + 0.5)
        bigger = cand("big", 2.0, size=4.0)
        fewer = cand("hrx", 2.0, k=["tools"])
        got = within_noise(best, [best, near, far, bigger, fewer])
        self.assertEqual([g["engine"] for g in got], ["rocm"])
        # and end to end: the fake engine answers both llama.cpp engines at the same speed
        _, out, _ = CheckEndToEnd()._run(set())
        use = json.loads(out)["use"]["tools"]
        self.assertEqual([n["model"] for n in use["within_noise_of"]], ["Small-GGUF"])
        self.assertNotEqual(use["within_noise_of"][0]["engine"], use["engine"])

    def test_pick_says_how_to_use_it(self):
        _, out, _ = CheckEndToEnd()._run(set())
        use = json.loads(out)["use"]["tools"]
        self.assertTrue(use["base_url"].endswith("/v1"))
        self.assertEqual(use["load"]["method"], "POST")
        self.assertTrue(use["load"]["url"].endswith("/api/v1/load"))
        self.assertEqual(use["load"]["body"]["model_name"], use["model"])
        self.assertIn("llamacpp_backend", use["load"]["body"])
        self.assertIn("load time not counted", use["because"])
        self.assertIn("default engine", use["load_first"])
        self.assertIn("checked_at", json.loads(out))

    def test_the_largest_model_that_passed_is_offered_beside_the_smallest(self):
        models = [model("Small-GGUF"), model("Mid-GGUF", size=4.0)]
        with FakeEngine(set()) as eng, tempfile.TemporaryDirectory() as d:
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                check(
                    _args(out_dir=d, models="gguf"),
                    LemonadeClient(eng.url, timeout=10),
                    models,
                    SYSTEM_INFO,
                )
        use = json.loads(out.getvalue())["use"]["tools"]
        self.assertEqual(use["model"], "Small-GGUF")
        self.assertEqual(use["largest_passing"]["model"], "Mid-GGUF")
        self.assertIn("largest such model", use["largest_passing"]["because"])
        self.assertEqual(use["largest_passing"]["load"]["body"]["model_name"], "Mid-GGUF")

    def test_a_build_failure_names_the_sibling_build_that_passed(self):
        from enginecheck.report import row_verdict

        ok = {"pass": 1, "fail": 0, "n": 1}
        bad = {"pass": 0, "fail": 1, "n": 1}
        w = {"weights": "/w/Qwen3-0.6B-Q4_0.gguf"}
        summary = {
            "Qwen3-0.6B-GGUF": {
                "targets": {"vulkan": w},
                "checks": {"json_object": {"vulkan": ok}},
            },
            "Qwen3-4B-GGUF": {
                "targets": {"cpu": {"weights": "/w/4b.gguf"}},
                "checks": {"json_object": {"cpu": ok}},
            },
            "Qwen3-0.6B-HRX": {"targets": {"hrx": w}, "checks": {"json_object": {"hrx": bad}}},
        }
        v = row_verdict({"hrx": bad}, {"hrx": w}, summary, "Qwen3-0.6B-HRX", "json_object")
        self.assertEqual(
            v, "fails here, but the same weights file passes on vulkan (Qwen3-0.6B-GGUF)"
        )
        other = {"hrx": {"weights": "/w/other.gguf"}}
        self.assertEqual(
            row_verdict({"hrx": bad}, other, summary, "Qwen3-0.6B-HRX", "json_object"),
            "fails (no other engine to compare)",
        )

    def test_a_failure_on_the_only_engine_is_not_a_model_limit(self):
        from enginecheck.report import classify

        cell = {"pass": 0, "fail": 3, "n": 3}
        self.assertEqual(classify({"hrx": cell}), "fails (no other engine to compare)")
        self.assertEqual(classify({"hrx": cell, "cpu": cell}), "model_limit")
