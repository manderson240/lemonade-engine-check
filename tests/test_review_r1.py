"""Regressions for the r1 usability and install reviews (build/reviews/r1-*.md).

No test here talks to a real server. Down servers are fakes that raise URLError."""

import io
import json
import os
import struct
import tempfile
import time
import tomllib
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from enginecheck import bisect, media, media_checks, media_formats, story
from enginecheck import client as client_mod
from enginecheck.client import LemonadeClient, ServerError
from enginecheck.fake_server import FakeEngine
from enginecheck.mcp import TOOLS, Server
from enginecheck.run import run_target
from tests.test_check_cli import MODELS, SYSTEM_INFO, _args, model
from tests.test_mcp import CannedClient

ROOT = Path(__file__).resolve().parent.parent
DOWN = urllib.error.URLError("[Errno 111] Connection refused")


class Recorder(LemonadeClient):
    """No network: records loads and unloads, and chat does what the test says."""

    def __init__(self, chat_error=None, load_error=None):
        super().__init__("http://unused.invalid", timeout=1)
        self.events, self.chat_error, self.load_error = [], chat_error, load_error

    def load(self, model, **options):
        self.events.append(("load", model))
        if self.load_error:
            raise self.load_error
        return {}

    def unload(self, model=None):
        self.events.append(("unload", model))
        return {}

    def health(self):
        return {}

    def chat(self, payload):
        raise self.chat_error


TARGET = {"label": "llamacpp:cpu", "model": "M", "load_options": {}}


class RunUnloadsInFinally(unittest.TestCase):
    def test_an_interrupted_run_still_unloads_the_model_it_loaded(self):
        c = Recorder(chat_error=KeyboardInterrupt())
        with redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt):
            run_target(c, TARGET, ["chat_basic"], 1, io.StringIO())
        self.assertEqual(c.events, [("load", "M"), ("unload", "M")])

    def test_a_crashing_check_still_unloads(self):
        c = Recorder(chat_error=RuntimeError("boom"))
        with redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
            run_target(c, TARGET, ["chat_basic"], 1, io.StringIO())
        self.assertEqual(c.events[-1], ("unload", "M"))

    def test_a_model_that_did_not_load_is_never_unloaded(self):
        c = Recorder(load_error=ServerError(500, "no"))
        with redirect_stdout(io.StringIO()):
            run_target(c, TARGET, ["chat_basic"], 1, io.StringIO())
        self.assertEqual(c.events, [("load", "M")])


MANY = [model(f"Small{i}-GGUF") for i in range(4)]  # 4 models on vulkan and cpu: 8 pairs


class ManyClient(LemonadeClient):
    def __init__(self):
        super().__init__("http://unused.invalid", timeout=1)
        self.loads = []

    def models(self, show_all=True):
        return MANY

    def get_json(self, path):
        return SYSTEM_INFO

    def load(self, model, **options):
        self.loads.append(model)
        raise ServerError(500, "not in this test")


class McpBlastRadius(unittest.TestCase):
    def test_a_wide_selection_returns_the_plan_instead_of_running(self):
        c = ManyClient()
        out = json.loads(Server(c, tempfile.mkdtemp()).call("engine_check", {"models": "small"}))
        self.assertFalse(out["ran"])
        self.assertEqual(len(out["pairs"]), 8)
        self.assertIn("confirm_pairs", out["message"])
        self.assertEqual(c.loads, [])

    def test_a_wrong_count_does_not_confirm(self):
        c = ManyClient()
        out = json.loads(
            Server(c, tempfile.mkdtemp()).call(
                "engine_check", {"models": "small", "confirm_pairs": 7}
            )
        )
        self.assertFalse(out["ran"])
        self.assertEqual(c.loads, [])

    def test_the_matching_count_runs(self):
        c = ManyClient()
        with redirect_stderr(io.StringIO()), self.assertRaises(ValueError):  # every load fails here
            Server(c, tempfile.mkdtemp()).call(
                "engine_check", {"models": "small", "confirm_pairs": 8}
            )
        self.assertEqual(len(c.loads), 8)

    def test_descriptions_no_longer_promise_10_to_20_seconds(self):
        text = json.dumps(TOOLS)
        self.assertNotIn("10 to 20 seconds", text)
        self.assertIn(
            "confirm_pairs", json.dumps([t for t in TOOLS if t["name"] == "engine_check"])
        )


def _verdicts(**kw):
    return {
        "server": "http://unused.invalid",
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "lemonade_version": "2026.50.5",
        "downloaded_models": sorted(m["id"] for m in MODELS if m.get("downloaded")),
        "use": {},
        "targets": [],
        **kw,
    }


class StateClient(CannedClient):
    def __init__(self, version="2026.50.5", models=MODELS, down=False):
        super().__init__("http://unused.invalid", timeout=1)
        self.version, self._models, self.down = version, models, down

    def models(self, show_all=True):
        if self.down:
            raise DOWN
        return self._models

    def health(self):
        if self.down:
            raise DOWN
        return {"version": self.version}


class SharedVerdicts(unittest.TestCase):
    def setUp(self):
        self.cwd = os.getcwd()
        self.tmp = tempfile.TemporaryDirectory()
        os.chdir(self.tmp.name)
        self.addCleanup(os.chdir, self.cwd)
        self.addCleanup(self.tmp.cleanup)

    def _write(self, folder, v):
        Path(folder).mkdir(parents=True, exist_ok=True)
        Path(folder, "verdicts.json").write_text(json.dumps(v), encoding="utf-8")

    def _ask(self, client=None):
        mcp_dir = Path(self.tmp.name, "mcp-home")
        return json.loads(Server(client or StateClient(), str(mcp_dir)).call("engine_verdicts", {}))

    def test_a_human_cli_run_is_visible_to_the_agent(self):
        self._write("enginecheck-out", _verdicts())
        v = self._ask()
        self.assertTrue(v["path"].endswith(os.path.join("enginecheck-out", "verdicts.json")))
        self.assertFalse(v["stale"], v.get("stale_reasons"))

    def test_the_newest_of_the_two_folders_wins(self):
        old = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3600))
        self._write("enginecheck-out", _verdicts(checked_at=old))
        self._write(Path(self.tmp.name, "mcp-home"), _verdicts())
        self.assertIn("mcp-home", self._ask()["path"])

    def test_older_than_a_day_is_stale(self):
        old = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 30 * 3600))
        self._write("enginecheck-out", _verdicts(checked_at=old))
        v = self._ask()
        self.assertTrue(v["stale"])
        self.assertTrue(any("24" in r for r in v["stale_reasons"]))

    def test_another_lemonade_version_is_stale(self):
        self._write("enginecheck-out", _verdicts())
        v = self._ask(StateClient(version="2026.51.0"))
        self.assertTrue(v["stale"])
        self.assertTrue(any("2026.51.0" in r for r in v["stale_reasons"]))

    def test_another_model_list_is_stale(self):
        self._write("enginecheck-out", _verdicts())
        v = self._ask(StateClient(models=MODELS + [model("New-GGUF")]))
        self.assertTrue(v["stale"])
        self.assertTrue(any("New-GGUF" in r for r in v["stale_reasons"]))

    def test_a_down_server_still_answers_with_what_could_not_be_compared(self):
        self._write("enginecheck-out", _verdicts())
        v = self._ask(StateClient(down=True))
        # Review round 2: a dead server must not read as fresh.
        self.assertTrue(v["stale"])
        self.assertTrue(any("did not answer" in r for r in v["stale_reasons"]))
        self.assertTrue(v["not_compared"])

    def test_the_cli_records_the_downloaded_models(self):
        from enginecheck.cli import check

        with FakeEngine(set()) as eng, tempfile.TemporaryDirectory() as d:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                check(
                    _args(out_dir=d, models="small"),
                    LemonadeClient(eng.url, timeout=10),
                    MODELS,
                    SYSTEM_INFO,
                )
            v = json.loads(Path(d, "verdicts.json").read_text(encoding="utf-8"))
        self.assertEqual(v["downloaded_models"], sorted(m["id"] for m in MODELS if m["downloaded"]))


class PlanSizes(unittest.TestCase):
    def test_each_pair_has_size_and_device(self):
        out = json.loads(Server(CannedClient("http://unused.invalid"), "x").call("engine_plan", {}))
        got = {(p["model"], p["engine"]): (p["size_gb"], p["device"]) for p in out["pairs"]}
        self.assertEqual(got[("Small-GGUF", "llamacpp:vulkan")], (1.0, "gpu"))
        self.assertEqual(got[("Small-GGUF", "llamacpp:cpu")], (1.0, "cpu"))
        self.assertEqual(got[("Npu-FLM", "flm:npu")], (1.0, "npu"))


class SummaryHintAndUse(unittest.TestCase):
    def test_the_larger_models_hint_is_in_the_human_summary(self):
        with FakeEngine(set()) as eng, tempfile.TemporaryDirectory() as d:
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                from enginecheck.cli import check

                check(
                    _args(out_dir=d, models="small,huge", json=False),
                    LemonadeClient(eng.url, timeout=10),
                    MODELS,
                    SYSTEM_INFO,
                )
        tail = out.getvalue().split("Use for each kind")[1]
        self.assertIn("--max-gb 38", tail)

    def test_mcp_output_does_not_repeat_identical_picks(self):
        with FakeEngine(set()) as eng, tempfile.TemporaryDirectory() as d:
            with redirect_stderr(io.StringIO()):
                v = json.loads(
                    Server(CannedClient(eng.url, timeout=10), d).call(
                        "engine_check", {"models": "small"}
                    )
                )
            on_disk = json.loads(Path(d, "verdicts.json").read_text(encoding="utf-8"))
        self.assertEqual(v["use"]["json"], {"same_as": "tools"})
        self.assertEqual(v["use"]["chat"], {"same_as": "tools"})
        self.assertIn("default engine", v["load_first"])
        self.assertNotIn("load_first", v["use"]["tools"])
        self.assertEqual(on_disk["use"]["json"]["model"], "Small-GGUF")  # file keeps the full shape


class StoryClient(LemonadeClient):
    def __init__(self, reply=None, body=None, loaded=()):
        super().__init__("http://unused.invalid", timeout=1)
        self.reply, self.body, self.loaded = reply, body, list(loaded)

    def models(self, show_all=True):
        return []

    def health(self):
        return {"all_models_loaded": self.loaded}

    def load(self, model, **o):
        return {}

    def unload(self, model=None):
        return {}

    def chat(self, payload):
        if self.body is not None:
            return self.body, 0.1
        msg = {"role": "assistant", "content": self.reply}
        return {"choices": [{"message": msg, "finish_reason": "stop"}]}, 0.1


ROW = {
    "model": "M",
    "target": "llamacpp:cpu",
    "check": "json_schema",
    "status": "PASS",
    "seconds": 0.5,
    "load_s": 3.73,
    "load_options": {"ctx_size": 4096},
    "recipe": "llamacpp",
    "server_version": "2026.50.5",
    "detail": "",
    "time": "2026-12-05T22:46:14",
}


class StoryRobustness(unittest.TestCase):
    def test_a_non_ascii_story_survives_a_cp1252_console(self):
        reply = json.dumps(
            {"headline": "M passes ✓ 🍋", "story": "It passed ✓."}, ensure_ascii=False
        )
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "results.jsonl")
            p.write_text(json.dumps(ROW) + "\n", encoding="utf-8")
            console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
            with (
                mock.patch("sys.stdout", console),
                mock.patch.object(story, "LemonadeClient", lambda s: StoryClient(reply)),
            ):
                story.main([str(p)])
            self.assertTrue(Path(d, "story.json").exists())

    def test_a_null_message_is_a_verdict_not_a_crash(self):
        body = {"choices": [{"message": None, "finish_reason": "stop"}]}
        w = {"model": "M", "engine": "llamacpp:cpu", "load_options": {}}
        r = story.write_one(StoryClient(body=body), w, [], set())
        self.assertIn(r["verdict"], ("REJECTED", "ERROR"))

    def test_string_recipe_options_do_not_crash(self):
        loaded = [
            {
                "model_name": "P",
                "recipe": "llamacpp",
                "recipe_options": "llamacpp_backend=cpu",
                "device": "cpu",
            }
        ]
        got = story.preloaded(StoryClient(loaded=loaded), set())
        self.assertEqual(got[0]["engine"], "llamacpp:cpu")

    def test_model_text_is_shown_as_text_in_story_md(self):
        md = story.markdown(
            {
                "writers": [
                    {
                        "model": "M<b>",
                        "engine": "e",
                        "verdict": "ACCEPTED",
                        "reason": "",
                        "headline": "<script>alert(1)</script>",
                        "story": "![x](http://attacker/pixel) <img src=x onerror=y> [a](http://b)",
                    }
                ]
            }
        )
        for live in ("<script", "<img", "<b>", "![", "](http"):
            self.assertNotIn(live, md)
        self.assertIn("&lt;script&gt;", md)


class DownServer(LemonadeClient):
    def __init__(self, *a, **k):
        super().__init__("http://unused.invalid", timeout=1)

    def _request(self, *a, **k):
        raise DOWN


class FriendlyErrors(unittest.TestCase):
    def test_media_with_a_down_server_exits_with_one_line(self):
        with (
            mock.patch.object(media, "LemonadeClient", DownServer),
            tempfile.TemporaryDirectory() as d,
            self.assertRaises(SystemExit) as e,
        ):
            media.main(["--out-dir", d])
        msg = str(e.exception.code)
        self.assertIn("Could not reach Lemonade", msg)
        self.assertNotIn("\n", msg)

    def test_bisect_with_a_down_server_keeps_the_old_file(self):
        rows = [
            {"model": "M", "target": "t", "check": "json_object", "status": "FAIL"},
            {"model": "M", "target": "t", "check": "chat_basic", "status": "PASS"},
        ]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "results.jsonl")
            p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
            old = Path(d, "bisect.jsonl")
            old.write_text('{"earlier": "result"}\n', encoding="utf-8")
            with (
                mock.patch.object(bisect, "LemonadeClient", DownServer),
                redirect_stdout(io.StringIO()),
                self.assertRaises(SystemExit) as e,
            ):
                bisect.main([str(p)])
            self.assertEqual(old.read_text(encoding="utf-8"), '{"earlier": "result"}\n')
            self.assertEqual(
                sorted(x.name for x in Path(d).iterdir()), ["bisect.jsonl", "results.jsonl"]
            )
        self.assertIn("Could not reach Lemonade", str(e.exception.code))


def _wav(rate, samples):
    return media_formats.wav_bytes(struct.pack(f"<{samples}h", *([1000] * samples)), rate)


class ResamplerCap(unittest.TestCase):
    def test_an_absurd_sample_rate_is_refused(self):
        t0 = time.perf_counter()
        with self.assertRaises(ValueError):
            media_formats.to_16k_mono(_wav(1, 100))
        self.assertLess(time.perf_counter() - t0, 1)

    def test_a_too_long_result_is_refused(self):
        frames = media_formats.MAX_16K_SAMPLES // 2 + 16000  # at 8 kHz this resamples past the cap
        with self.assertRaises(ValueError):
            media_formats.to_16k_mono(media_formats.wav_bytes(bytes(2 * frames), 8000))

    def test_a_normal_rate_still_resamples(self):
        out = media_formats.to_16k_mono(_wav(24000, 2400))
        self.assertAlmostEqual(media_formats.wav_seconds(out), 0.1, places=2)

    def test_the_media_row_says_error(self):
        def fn():
            media_formats.to_16k_mono(_wav(1, 100))

        loaded = StoryClient(loaded=[{"model_name": "V"}])  # already resident, so used as is
        row = media._row(loaded, {}, "speech_roundtrip", [("V", "audio")], fn, Path("."))
        self.assertEqual(row["status"], "ERROR")
        self.assertIn("8000", row["detail"])


class BlankControlDetail(unittest.TestCase):
    def _detail(self, blank_answer):
        answers = iter(["Apple.", blank_answer])
        with (
            tempfile.TemporaryDirectory() as d,
            mock.patch.object(media_checks, "ask_image", lambda *a: next(answers)),
        ):
            Path(d, "image.png").write_bytes(media_formats.png(4, 4, (255, 0, 0)))
            return media.image_to_text(None, "V", Path(d))[1]

    def test_the_control_answer_is_quoted_as_said(self):
        self.assertIn('blank picture control said "None"', self._detail("None"))

    def test_an_empty_control_answer_says_so(self):
        self.assertIn("blank picture control said nothing", self._detail("  "))


class Packaging(unittest.TestCase):
    def test_the_wheel_ships_only_the_enginecheck_package(self):
        cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(
            cfg["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"], ["enginecheck"]
        )
        from enginecheck._vendor.amd_router_validator.validate import validate  # noqa: F401

        self.assertTrue((ROOT / "enginecheck/_vendor/amd_router_validator/NOTICE.md").exists())


class Lines:
    def __init__(self, lines):
        self.lines = lines

    def __enter__(self):
        return iter(self.lines)

    def __exit__(self, *a):
        return False


class StreamDeadline(unittest.TestCase):
    def test_a_stream_that_never_finishes_hits_the_total_deadline(self):
        c = LemonadeClient("http://unused.invalid", timeout=1)
        c.stream_deadline_s = 10
        c._request = lambda *a, **k: Lines([b": keepalive\n"] * 100)
        clock = iter(range(10_000))
        with (
            mock.patch.object(client_mod.time, "perf_counter", lambda: next(clock)),
            self.assertRaises(TimeoutError),
        ):
            c.chat_stream({"model": "M", "messages": []})

    def test_a_normal_stream_is_unaffected(self):
        c = LemonadeClient("http://unused.invalid", timeout=1)
        chunk = {"choices": [{"delta": {"content": "hi"}, "finish_reason": "stop"}]}
        c._request = lambda *a, **k: Lines(
            [f"data: {json.dumps(chunk)}\n".encode(), b"data: [DONE]\n"]
        )
        r = c.chat_stream({"model": "M", "messages": []})
        self.assertEqual((r.content, r.saw_done), ("hi", True))


if __name__ == "__main__":
    unittest.main()
