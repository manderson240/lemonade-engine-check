"""story keeps only grounded stories, picks writers from what passed, and never disturbs a model
it did not load."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from enginecheck import story
from enginecheck.client import LemonadeClient, ServerError
from enginecheck.fake_server import FakeEngine

OPTS = {"ctx_size": 4096, "llamacpp_backend": "cpu"}


def row(model, target, check, status, opts=OPTS, recipe="llamacpp", secs=0.5):
    return {
        "model": model,
        "target": target,
        "check": check,
        "status": status,
        "seconds": secs,
        "load_s": 3.73,
        "load_options": opts,
        "recipe": recipe,
        "server_version": "2026.50.5",
        "detail": "content is not JSON",
        "time": "2026-12-05T22:46:14",
    }


ROWS = [
    row("M", "llamacpp:cpu", "json_schema", "PASS"),
    row("M", "llamacpp:cpu", "chat_basic", "PASS", secs=0.25),
    row(
        "M",
        "llamacpp:vulkan",
        "json_schema",
        "FAIL",
        {"ctx_size": 4096, "llamacpp_backend": "vulkan"},
    ),
    row("N", "llamacpp:rocm", "json_schema", "PASS"),
    row("N", "llamacpp:rocm", "json_schema", "FAIL"),  # a second repeat failed
]
GROUNDED = {
    "headline": "M passes on llamacpp:cpu",
    "story": "Lemonade 2026.50.5 loaded M in 3.73 seconds and json_schema passed.",
}


class Lemonade(LemonadeClient):
    """Fake Lemonade with state: what is loaded, and every load, unload and chat in order."""

    def __init__(self, url, preloaded=()):
        super().__init__(url, timeout=10)
        self.loaded = {m["model_name"]: m for m in preloaded}
        self.events = []

    def models(self, show_all=True):
        return []

    def health(self):
        return {"all_models_loaded": list(self.loaded.values())}

    def load(self, model, **options):
        self.events.append(("load", model, options))
        self.loaded[model] = {"model_name": model, "recipe": "llamacpp"}
        return {}

    def unload(self, model=None):
        self.events.append(("unload", model))
        self.loaded.pop(model, None)
        return {}

    def chat(self, payload):
        self.events.append(("chat", payload["model"]))
        return super().chat(payload)


NPU = {"model_name": "P-FLM", "recipe": "flm", "device": "npu", "type": "llm"}


def tell(reply, rows=ROWS, preloaded=(), front_url=None, **kw):
    with FakeEngine(reply=lambda body: reply) as front:
        lem = Lemonade(front_url or front.url, preloaded)
        out = story.tell(lem, rows, "http://x", "2026-12-05T22:46:14", log=io.StringIO(), **kw)
    return out, lem


class Gate(unittest.TestCase):
    def test_a_grounded_story_is_accepted_as_written(self):
        s, lem = tell(json.dumps(GROUNDED))
        (w,) = s["writers"]
        self.assertEqual(w["verdict"], "ACCEPTED", w.get("reason"))
        self.assertEqual((w["headline"], w["story"]), (GROUNDED["headline"], GROUNDED["story"]))
        self.assertEqual(lem.events, [("load", "M", OPTS), ("chat", "M"), ("unload", "M")])

    def test_a_story_with_an_invented_number_is_rejected_and_kept_verbatim(self):
        bad = {**GROUNDED, "story": GROUNDED["story"] + " It ran 7.77 times faster."}
        (w,) = tell(json.dumps(bad))[0]["writers"]
        self.assertEqual(w["verdict"], "REJECTED")
        self.assertIn("7.77", w["reason"])
        self.assertEqual(w["story"], bad["story"])

    def test_numbers_from_the_facts_pass_in_any_written_form(self):
        known = story.known_numbers({"v": "2026.50.5", "n": 32768, "s": 0.5, "d": "2026-12-05"})
        self.assertEqual(
            story.unknown("v2026.50.5, 32,768 tokens, 0.50 s, the 5th, Qwen3-0.5B", known), ["3"]
        )

    def test_a_reply_that_is_not_json_is_rejected(self):
        (w,) = tell("Here is the story: it went well.")[0]["writers"]
        self.assertEqual(w["verdict"], "REJECTED")
        self.assertIn("not JSON", w["reason"])
        self.assertEqual(w["raw_reply"], "Here is the story: it went well.")

    def test_a_reply_with_the_wrong_keys_is_rejected(self):
        (w,) = tell(json.dumps({"headline": "x", "story": "y", "extra": "z"}))[0]["writers"]
        self.assertEqual(
            (w["verdict"], w["reason"]), ("REJECTED", "reply does not match the schema")
        )


class Writers(unittest.TestCase):
    def test_only_pairs_whose_json_schema_passed_every_time_write_with_their_options(self):
        self.assertEqual(
            story.writers(ROWS), [{"model": "M", "engine": "llamacpp:cpu", "load_options": OPTS}]
        )

    def test_a_preloaded_model_on_an_uncovered_engine_writes_first_and_is_never_touched(self):
        s, lem = tell(json.dumps(GROUNDED), preloaded=(NPU,))
        self.assertEqual(
            [(w["model"], w["engine"]) for w in s["writers"]],
            [("P-FLM", "flm:npu"), ("M", "llamacpp:cpu")],
        )
        self.assertEqual(lem.events[0], ("chat", "P-FLM"))  # before anything was loaded
        self.assertNotIn("P-FLM", [e[1] for e in lem.events if e[0] in ("load", "unload")])
        self.assertIn("P-FLM", lem.loaded)

    def test_a_results_writer_someone_else_loaded_is_skipped_untouched(self):
        mine = {
            "model_name": "M",
            "recipe": "llamacpp",
            "recipe_options": {"llamacpp_backend": "cpu"},
        }
        s, lem = tell(json.dumps(GROUNDED), preloaded=(mine,))
        self.assertEqual([w["verdict"] for w in s["writers"]], ["SKIPPED"])
        self.assertEqual(lem.events, [])
        self.assertIn("M", lem.loaded)

    def test_a_model_it_loaded_is_unloaded_even_when_the_request_fails(self):
        s, lem = tell(json.dumps(GROUNDED), front_url="http://127.0.0.1:9")
        (w,) = s["writers"]
        self.assertEqual(w["verdict"], "ERROR")
        self.assertEqual(lem.events[-1], ("unload", "M"))
        self.assertEqual(lem.loaded, {})

    def test_a_failed_unload_is_reported(self):
        class Busy(Lemonade):
            def unload(self, model=None):
                raise ServerError(500, "busy")

        with FakeEngine(reply=lambda b: json.dumps(GROUNDED)) as front:
            s = story.tell(Busy(front.url), ROWS, "http://x", None, log=io.StringIO())
        self.assertIn("busy", s["writers"][0]["unload_error"])

    def test_engines_and_max_writers_limit_the_writers(self):
        s, _ = tell(json.dumps(GROUNDED), preloaded=(NPU,), engines=["npu"])
        self.assertEqual([w["model"] for w in s["writers"]], ["P-FLM"])
        s, _ = tell(json.dumps(GROUNDED), preloaded=(NPU,), max_writers=1)
        self.assertEqual(len(s["writers"]), 1)


# The fact sheet and three stories from a live run on 2026-12-05 (build/story-4b/story.json, not
# committed). All three passed the number gate yet said Qwen3-4B-Loom on loom:hrx passed all checks.
_CHECKS = [
    "chat_basic", "stream_matches", "tool_call", "tool_call_stream", "tool_roundtrip",
    "json_object", "json_schema", "stop_sequence", "max_tokens_usage", "long_context_8k",
    "long_context_24k",
]  # fmt: skip


def _pair(model, engine, **bad):
    return {
        "model": model,
        "engine": engine,
        "checks": {n: {"status": bad.get(n, "PASS"), "passed": 1, "runs": 1} for n in _CHECKS},
    }


LIVE_FACTS = {
    "lemonade_version": "2026.50.5",
    "server": "http://localhost:13305",
    "checked_at": "2026-12-05T04:20:49",
    "pairs_checked": 5,
    "pairs_passing_every_check": 2,
    "checks_per_pair": 11,
    "pairs": [
        _pair("Qwen3-4B-GGUF", "llamacpp:rocm"),
        _pair("Qwen3-4B-GGUF", "llamacpp:vulkan"),
        _pair("Qwen3-4B-GGUF", "llamacpp:cpu", long_context_24k="ERROR"),
        _pair(
            "Qwen3-4B-Loom",
            "loom:hrx",
            json_object="FAIL",
            json_schema="FAIL",
            stop_sequence="FAIL",
        ),
        _pair("qwen3-4b-FLM", "flm:npu", json_schema="FAIL", stop_sequence="FAIL"),
    ],
    "use_for_each_request_kind": {"tools": {"check_seconds": 24.34}},
}
_HEAD = "Engine Check for Qwen3-4B: 2 Out of 5 Pairs Passed All Checks"
_OPEN = (
    "The engine check for the Qwen3-4B {m} was conducted on December 5, 2026, at 04:20:49. The "
    "check was performed on a {local}server at http://localhost:13305. Five pairs were checked, "
    "with two passing all checks. Each pair underwent 11 checks. The passing pairs were "
    "Qwen3-4B-GGUF on llamacpp:rocm and Qwen3-4B-GGUF on llamacpp:vulkan. "
)
LOOM = (
    "The Qwen3-4B-Loom on loom:hrx also passed all checks, but the Qwen3-4B-Loom on loom:hrx and "
    "qwen3-4b-FLM on flm:npu failed some checks, including json_object, json_schema, and "
    "stop_sequence."
)
LIVE_STORIES = [
    _OPEN.format(m="model", local="")
    + LOOM
    + " The smallest passing check was Qwen3-4B-GGUF on llamacpp:vulkan, with a check time of "
    "24.34 seconds. The largest passing check was Qwen3-4B-Loom on loom:hrx.",
    _OPEN.format(m="models", local="local ")
    + "The Qwen3-4B-Loom model on loom:hrx also passed all checks, but the Qwen3-4B-Loom model on "
    "loom:hrx failed some checks, as did the qwen3-4b-FLM model on flm:npu. The failures were in "
    "the json_object, json_schema, and stop_sequence checks, with the loom:hrx and flm:npu engines "
    "failing these checks. The smallest passing check was for Qwen3-4B-GGUF on llamacpp:vulkan, "
    "and the largest passing check was for Qwen3-4B-Loom on loom:hrx.",
    _OPEN.format(m="model", local="")
    + LOOM
    + " The smallest passing pair was Qwen3-4B-GGUF on llamacpp:vulkan, with a check time of "
    "24.34 seconds. The largest passing pair was Qwen3-4B-Loom on loom:hrx. The check results "
    "indicate that the Qwen3-4B-GGUF model on llamacpp:vulkan is the most efficient for tools, "
    "json, and long context tasks.",
]
LOOM_LIE = (
    "says Qwen3-4B-Loom on loom:hrx passed all checks, but it failed: "
    "json_object, json_schema, stop_sequence"
)


def _grade(story_text, headline="Qwen3-4B on Lemonade 2026.50.5"):
    reply = json.dumps({"headline": headline, "story": story_text})
    return story.grade(reply, "stop", story.known_numbers(LIVE_FACTS), LIVE_FACTS)[1]


class Claims(unittest.TestCase):
    def test_the_three_live_stories_are_rejected_for_the_loom_claim_only(self):
        for text in LIVE_STORIES:
            self.assertEqual(_grade(text, _HEAD), LOOM_LIE)

    def test_the_exact_loom_sentence_is_rejected(self):
        self.assertEqual(_grade(LOOM), LOOM_LIE)

    def test_a_correct_story_is_accepted(self):
        good = (
            "2 of 5 pairs passed every check. Qwen3-4B-GGUF on llamacpp:rocm passed all checks "
            "while Qwen3-4B-Loom on loom:hrx failed json_object. qwen3-4b-FLM failed json_schema; "
            "Qwen3-4B-GGUF on llamacpp:vulkan passed every check. Qwen3-4B-GGUF on llamacpp:cpu "
            "did not pass all checks."
        )
        self.assertIsNone(_grade(good, _HEAD))

    def test_a_failure_claim_on_a_clean_pair_is_rejected(self):
        self.assertEqual(
            _grade("Qwen3-4B-GGUF on llamacpp:vulkan failed stop_sequence."),
            "says Qwen3-4B-GGUF on llamacpp:vulkan failed, but no check failed on it",
        )

    def test_a_model_id_alone_names_its_only_pair_but_not_one_of_several(self):
        self.assertIn(
            "qwen3-4b-FLM on flm:npu passed all",
            _grade("Qwen3-4B-FLM passed all checks."),
        )
        self.assertIsNone(_grade("Qwen3-4B-GGUF passed all checks on two engines."))

    def test_a_wrong_pair_count_is_rejected(self):
        self.assertIn("says 3 of 5 pairs passed", _grade("3 out of 5 pairs passed all checks."))

    def test_every_failed_claim_is_listed_beside_bad_numbers(self):
        why = _grade(LOOM + " Qwen3-4B-GGUF on llamacpp:rocm failed 7 checks.")
        self.assertIn("numbers not in the facts: 7", why)
        self.assertIn(LOOM_LIE, why)
        self.assertIn("llamacpp:rocm failed, but no check failed", why)

    def test_facts_mark_each_pair_all_passed_with_its_failed_checks(self):
        rows = ROWS[:3]
        pairs = {p["engine"]: p for p in story.facts(rows, [], "http://x", None)["pairs"]}
        self.assertEqual(
            [
                pairs["llamacpp:cpu"]["all_passed"],
                pairs["llamacpp:cpu"]["failed_checks"],
            ],
            [True, []],
        )
        self.assertEqual(
            [
                pairs["llamacpp:vulkan"]["all_passed"],
                pairs["llamacpp:vulkan"]["failed_checks"],
            ],
            [False, ["json_schema"]],
        )

    def test_a_live_writer_making_the_loom_claim_is_rejected_end_to_end(self):
        rows = ROWS[:3]
        lie = {
            "headline": "M on llamacpp:vulkan",
            "story": "M on llamacpp:vulkan passed all checks.",
        }
        (w,) = tell(json.dumps(lie), rows=rows)[0]["writers"]
        self.assertEqual(w["verdict"], "REJECTED")
        self.assertIn(
            "says M on llamacpp:vulkan passed all checks, but it failed: json_schema",
            w["reason"],
        )

    def test_rescore_grades_an_earlier_story_json_again(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "story.json")
            raw = [json.dumps({"headline": _HEAD, "story": t}) for t in LIVE_STORIES]
            writers = [
                {"model": "W", "engine": "e", "verdict": "ACCEPTED", "raw_reply": r} for r in raw
            ]
            p.write_text(json.dumps({"facts": LIVE_FACTS, "writers": writers}))
            out = io.StringIO()
            with redirect_stdout(out):
                story.main(["--rescore", str(p)])
        self.assertEqual(out.getvalue().count("REJECTED (" + LOOM_LIE + ")"), 3)


SHEET = story.facts(ROWS, [], "http://localhost:13305", "2026-12-05T22:46:14")


def _why(text):
    reply = json.dumps({"headline": "Engine check", "story": text})
    return story.grade(reply, "stop", story.known_numbers(SHEET), SHEET)[1]


class ReviewedClaims(unittest.TestCase):
    """ROWS: M on llamacpp:cpu passes, M on llamacpp:vulkan fails, N on llamacpp:rocm fails."""

    def test_a_pass_all_claim_is_rejected_even_beside_a_negation(self):
        for text in (
            "N on llamacpp:rocm passed every check with no failures.",
            "N passed every check and didn't stall.",
            "N on llamacpp:rocm was flawless.",
            "N on llamacpp:rocm was green across the board.",
        ):
            self.assertIn("says N on llamacpp:rocm passed all checks", _why(text) or "", text)

    def test_a_true_negative_is_accepted(self):
        for text in (
            "M on llamacpp:cpu did not fail any check.",
            "M on llamacpp:vulkan did not pass all checks.",
            "M on vulkan failed json_schema, unlike M on llamacpp:cpu.",
            "Unlike M on llamacpp:cpu, M on vulkan failed json_schema.",
            "M on llamacpp:cpu passed every check, unlike M on llamacpp:vulkan.",
            "M on llamacpp:cpu, the smallest of all models, passed every check.",
        ):
            self.assertIsNone(_why(text), text)

    def test_a_pronoun_in_the_next_sentence_carries_the_pair(self):
        self.assertIn(
            "says N on llamacpp:rocm passed all checks",
            _why("N on llamacpp:rocm was checked. It passed every check.") or "",
        )

    def test_an_engine_named_by_its_unique_backend_label(self):
        self.assertIn(
            "says M on llamacpp:vulkan passed all checks",
            _why("M on Vulkan passed every check.") or "",
        )

    def test_an_unnamed_universal_claim_is_checked_against_every_pair(self):
        for text in ("Every pair passed all checks.", "All 3 pairs passed every check."):
            self.assertIn("says every pair passed every check, but 1 of 3", _why(text) or "", text)
        self.assertIsNone(_why("Not every pair passed all checks."))

    def test_counts_in_words_or_with_a_slash_are_checked(self):
        for text in (
            "Three of three pairs passed every check.",
            "3/3 pairs passed every check.",
            "Two pairs passed every check.",
        ):
            self.assertIn("but 1 of 3 passed every check", _why(text) or "", text)
        self.assertIsNone(_why("One of three pairs passed every check."))
        self.assertIsNone(_why("1/3 pairs passed every check."))

    def test_numbers_from_the_server_address_or_timestamp_are_not_grounding(self):
        self.assertIn("13305", _why("M loaded in 13305 seconds.") or "")
        self.assertIn("22", _why("M loaded in 22 seconds.") or "")
        self.assertIsNone(
            _why(
                "On December 5, 2026 at 22:46:14 the server at http://localhost:13305 checked "
                "3 pairs. M loaded in 3.73 seconds."
            )
        )

    def test_rescore_keeps_an_errored_attempt(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "story.json")
            raw = json.dumps({"headline": _HEAD, "story": LIVE_STORIES[0]})
            w = {
                "model": "W",
                "engine": "e",
                "verdict": "ERROR",
                "reason": "TimeoutError: timed out",
                "attempts": [
                    {"verdict": "REJECTED", "raw_reply": raw, "reason": "x"},
                    {"verdict": "ERROR", "reason": "TimeoutError: timed out"},
                ],
            }
            p.write_text(json.dumps({"facts": LIVE_FACTS, "writers": [w]}))
            out = io.StringIO()
            with redirect_stdout(out):
                story.main(["--rescore", str(p)])
        self.assertIn(
            "REJECTED, then ERROR after 1 repair (TimeoutError: timed out)", out.getvalue()
        )


LIE = {"headline": "M on llamacpp:vulkan", "story": "M on llamacpp:vulkan passed all checks."}
FIX = {"headline": "M on llamacpp:vulkan", "story": "M on llamacpp:vulkan failed json_schema."}
LIE_WHY = "says M on llamacpp:vulkan passed all checks, but it failed: json_schema"


def converse(replies, rows=ROWS[:3], **kw):
    """A writer that answers each turn from `replies` in order, keeping every request body."""
    bodies = []

    def answer(body):
        bodies.append(body)
        return json.dumps(replies[len(bodies) - 1])

    log = io.StringIO()
    with FakeEngine(reply=answer) as front:
        out = story.tell(Lemonade(front.url), rows, "http://x", None, log=log, **kw)
    return out["writers"][0], bodies, log.getvalue()


class Repair(unittest.TestCase):
    def test_a_rejected_story_fixed_by_one_repair_is_accepted_with_both_attempts_kept(self):
        w, bodies, log = converse([LIE, FIX])
        self.assertEqual(w["verdict"], "ACCEPTED", w.get("reason"))
        self.assertEqual([a["verdict"] for a in w["attempts"]], ["REJECTED", "ACCEPTED"])
        self.assertEqual(w["attempts"][0]["reason"], LIE_WHY)
        self.assertEqual([json.loads(a["raw_reply"]) for a in w["attempts"]], [LIE, FIX])
        self.assertEqual((w["headline"], w["story"]), (FIX["headline"], FIX["story"]))
        self.assertIn(f"REJECTED, then ACCEPTED after 1 repair (reason fixed: {LIE_WHY})", log)
        self.assertIn("1 of 1 backends wrote a grounded story (1 of them needed a repair)", log)

    def test_a_repair_that_is_still_wrong_stays_rejected(self):
        w, bodies, log = converse([LIE, LIE])
        self.assertEqual((w["verdict"], w["reason"]), ("REJECTED", LIE_WHY))
        self.assertEqual([a["verdict"] for a in w["attempts"]], ["REJECTED", "REJECTED"])
        self.assertEqual(len(bodies), 2)
        self.assertIn("0 of 1 backends wrote a grounded story (0 of them needed a repair)", log)

    def test_repairs_0_sends_no_follow_up(self):
        w, bodies, _ = converse([LIE, FIX], repairs=0)
        self.assertEqual(w["verdict"], "REJECTED")
        self.assertEqual(len(bodies), 1)
        self.assertEqual(len(w["attempts"]), 1)

    def test_an_accepted_story_gets_no_follow_up(self):
        w, bodies, _ = converse([FIX, LIE], repairs=3)
        self.assertEqual((w["verdict"], len(bodies)), ("ACCEPTED", 1))

    def test_the_follow_up_quotes_the_gate_reasons_after_the_writers_own_reply(self):
        _, (first, second), _ = converse([LIE, FIX])
        self.assertEqual(second["messages"][: len(first["messages"])], first["messages"])
        reply, fix = second["messages"][len(first["messages"]) :]
        self.assertEqual(reply, {"role": "assistant", "content": json.dumps(LIE)})
        self.assertEqual(fix["role"], "user")
        self.assertIn(LIE_WHY, fix["content"])
        rest = {k: v for k, v in second.items() if k != "messages"}
        self.assertEqual(rest, {k: v for k, v in first.items() if k != "messages"})

    def test_facts_list_the_pairs_that_passed_and_the_pairs_with_failures(self):
        rows = ROWS[:3] + [row("M", "llamacpp:rocm", "json_schema", "ERROR")]
        sheet = story.facts(rows, [], "http://x", None)
        self.assertEqual(sheet["pairs_that_passed_every_check"], ["M on llamacpp:cpu"])
        self.assertEqual(
            sheet["pairs_with_failures"],
            [{"pair": "M on llamacpp:vulkan", "failed_checks": ["json_schema"]}],
        )
        self.assertEqual(
            sheet["pairs_with_errors_but_no_failures"],
            [{"pair": "M on llamacpp:rocm", "errored_checks": ["json_schema"]}],
        )

    def test_repairs_above_3_are_refused(self):
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            story.main(["x.jsonl", "--repairs", "4"])


class Command(unittest.TestCase):
    def test_writes_story_json_and_md_and_prints_json(self):
        with (
            tempfile.TemporaryDirectory() as d,
            FakeEngine(reply=lambda b: json.dumps(GROUNDED)) as eng,
        ):
            p = Path(d, "results.jsonl")
            p.write_text("".join(json.dumps(r) + "\n" for r in ROWS))
            out = io.StringIO()
            with redirect_stdout(out):
                story.main([str(p), "--server", eng.url, "--json"])
            s = json.loads(out.getvalue())
            self.assertEqual(s["writers"][0]["verdict"], "ACCEPTED")
            self.assertEqual(s["facts"]["lemonade_version"], "2026.50.5")
            self.assertIn("M passes on llamacpp:cpu", Path(d, "story.md").read_text())
            self.assertTrue(Path(d, "story.json").exists())


if __name__ == "__main__":
    unittest.main()
