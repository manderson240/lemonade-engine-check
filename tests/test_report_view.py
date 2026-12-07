"""The engine cards and the agent strip at the top of report.html."""

import re
import unittest

from enginecheck.checks import CHECKS
from enginecheck.report import html_page, summarize
from enginecheck.report_view import AGENT_GROUPS, agent_strip, engine_stats, group_status, hero


def _row(target, check, status, seconds=0.5, family="fam"):
    return {
        "target": target,
        "model": "M",
        "family": family,
        "check": check,
        "status": status,
        "detail": f"{status} detail",
        "seconds": seconds,
        "weights": "/w.gguf",
        "device": "gpu",
        "engine_build": "b1",
        "binary": f"/bin/{target}",
        "server_version": "9.9.9",
        "request": {},
    }


ALL = ["chat_basic", "stream_matches", "tool_call", "json_object", "messages_stream"]
# rocm: one FAIL, vulkan: one ERROR (not measured, never a failure)
ODD = {("rocm", "messages_stream"): "FAIL", ("vulkan", "tool_call"): "ERROR"}
ROWS = [_row(t, c, ODD.get((t, c), "PASS"), 0.2) for t in ("cpu", "rocm", "vulkan") for c in ALL]


def _card(p, target):
    i = p.index(f"<span class='eng-name'>{target}</span>")
    start = [m.start() for m in re.finditer(r"<div class='eng[ ']", p[:i])][-1]
    return p[start : p.index("<div class='eng-meta'>", i)]


def _chip(strip, target, label):
    row = strip[strip.index(f"<div class='who'>{target}<") :]
    row = row[: row.index("</div></div>")]
    m = re.search(rf"<span class='ag ag-(\w+)'[^>]*><i>.</i>{re.escape(label)}</span>", row)
    return m.group(1)


class AgentGroups(unittest.TestCase):
    def test_every_mapped_check_exists(self):
        for label, checks in AGENT_GROUPS.items():
            for c in checks:
                with self.subTest(label=label, check=c):
                    self.assertIn(c, CHECKS)

    def test_every_check_maps_to_exactly_one_group(self):
        mapped = [c for checks in AGENT_GROUPS.values() for c in checks]
        self.assertEqual(sorted(mapped), sorted(set(mapped)))
        self.assertEqual(set(mapped), set(CHECKS))

    def test_prefixes_map_to_their_group(self):
        prefixes = {
            "tool_": "Tools",
            "json_": "JSON",
            "responses_": "Responses",
            "messages_": "Messages",
            "long_context_": "Long context",
        }
        for c in CHECKS:
            for prefix, label in prefixes.items():
                if c.startswith(prefix):
                    if c.startswith("responses_") and c.endswith("_error"):
                        label = "Responses errors"  # error reporting, not tool calls
                    with self.subTest(check=c):
                        self.assertIn(c, AGENT_GROUPS[label])
        self.assertEqual(
            AGENT_GROUPS["Chat"],
            ("chat_basic", "stream_matches", "stop_sequence", "max_tokens_usage"),
        )
        self.assertEqual(AGENT_GROUPS["Agent requests"], ("system_after_user", "harness_request"))

    def test_responses_error_fail_leaves_responses_green(self):
        rows = [
            _row("cpu", "responses_stream", "PASS"),
            _row("cpu", "responses_stream_error", "FAIL"),
        ]
        data = summarize(rows)["fam"]
        self.assertEqual(group_status(data, "cpu", AGENT_GROUPS["Responses"]), "pass")
        self.assertEqual(group_status(data, "cpu", AGENT_GROUPS["Responses errors"]), "fail")
        strip = agent_strip(summarize(rows))
        self.assertEqual(_chip(strip, "cpu", "Responses"), "pass")
        self.assertEqual(_chip(strip, "cpu", "Responses errors"), "fail")
        self.assertIn(
            "title='Responses errors fails (an error reaches the client as a typed event or an "
            "HTTP error): responses_stream_error FAIL'",
            strip,
        )

    def test_mixed_statuses(self):
        cases = {
            ("PASS", "FAIL"): "fail",  # any FAIL is a cross
            ("PASS", "ERROR"): "none",  # an ERROR leaves it unmeasured, never a cross
            ("ERROR", "ERROR"): "none",
            ("PASS", "PASS"): "pass",
        }
        for (a, b), want in cases.items():
            with self.subTest(statuses=(a, b)):
                rows = [_row("cpu", "chat_basic", a), _row("cpu", "stream_matches", b)]
                data = summarize(rows)["fam"]
                self.assertEqual(group_status(data, "cpu", AGENT_GROUPS["Chat"]), want)

    def test_partial_repeats(self):
        # two repeats of one check: one PASS and one FAIL is FLAKY, so the group fails
        rows = [_row("cpu", "tool_call", "PASS"), _row("cpu", "tool_call", "FAIL")]
        data = summarize(rows)["fam"]
        self.assertEqual(group_status(data, "cpu", AGENT_GROUPS["Tools"]), "fail")
        st = engine_stats(data, "cpu")
        self.assertEqual((st["passed"], st["total"], st["failed"]), (0, 1, 1))
        # one PASS and one ERROR: not passed in every repeat, not failed, still measured
        rows = [_row("cpu", "tool_call", "PASS"), _row("cpu", "tool_call", "ERROR")]
        data = summarize(rows)["fam"]
        self.assertEqual(group_status(data, "cpu", AGENT_GROUPS["Tools"]), "none")
        st = engine_stats(data, "cpu")
        self.assertEqual((st["passed"], st["failed"], st["not_measured"]), (0, 0, 0))

    def test_fail_in_messages_stream_makes_messages_red(self):
        data = summarize(ROWS)["fam"]
        self.assertEqual(group_status(data, "rocm", AGENT_GROUPS["Messages"]), "fail")
        self.assertEqual(group_status(data, "cpu", AGENT_GROUPS["Messages"]), "pass")
        strip = agent_strip(summarize(ROWS))
        self.assertEqual(_chip(strip, "rocm", "Messages"), "fail")
        self.assertEqual(_chip(strip, "cpu", "Messages"), "pass")

    def test_group_never_run_is_grey(self):
        strip = agent_strip(summarize(ROWS))
        for t in ("cpu", "rocm", "vulkan"):
            self.assertEqual(_chip(strip, t, "Long context"), "none")
            self.assertEqual(_chip(strip, t, "Responses"), "none")

    def test_error_only_group_is_grey_not_red(self):
        data = summarize(ROWS)["fam"]
        # vulkan's only tool check errored: not measured, so neither works nor fails
        self.assertEqual(group_status(data, "vulkan", AGENT_GROUPS["Tools"]), "none")

    def test_state_has_an_icon_and_a_word_not_colour_alone(self):
        strip = agent_strip(summarize(ROWS))
        self.assertIn("title='Messages fails: messages_stream FAIL'><i>✗</i>Messages<", strip)
        self.assertIn(
            "title='Chat works: chat_basic PASS, stream_matches PASS'><i>✓</i>Chat<", strip
        )
        self.assertIn("title='Long context not run: no check of it ran'><i>○</i>Long", strip)


VERDICTS = {
    "server": "http://x",
    "checked_at": "t",
    "use": {
        "chat": {
            "model": "M",
            "engine": "cpu",
            "because": "b",
            "largest_passing": "same",
            "within_noise_of": [{"model": "M", "engine": "vulkan", "check_seconds": 1}],
        },
        "tools": None,
    },
}


class Hero(unittest.TestCase):
    def test_pass_count_per_engine(self):
        data = summarize(ROWS)["fam"]
        self.assertEqual(engine_stats(data, "cpu")["passed"], 5)
        self.assertEqual(engine_stats(data, "rocm")["failed"], 1)
        st = engine_stats(data, "vulkan")
        self.assertEqual((st["passed"], st["total"], st["not_measured"]), (4, 5, 1))
        p = hero(summarize(ROWS))
        self.assertIn("<span class='count c-pass'>5/5</span>", _card(p, "cpu"))
        self.assertIn("<span class='count c-fail'>4/5</span>", _card(p, "rocm"))
        self.assertIn("1 failed", _card(p, "rocm"))
        vulkan = _card(p, "vulkan")
        self.assertIn("4/5</span>", vulkan)
        self.assertIn("1 not measured", vulkan)
        self.assertNotIn("failed", vulkan)  # ERROR never counts against an engine

    def test_median_time_and_build_are_shown(self):
        p = hero(summarize(ROWS))
        self.assertIn("median check 0.2 s · gpu · b1", p)

    def test_pick_and_tie_are_marked(self):
        p = hero(summarize(ROWS), VERDICTS)
        self.assertIn("Picked for chat", _card(p, "cpu"))
        self.assertIn("class='eng picked'", _card(p, "cpu"))
        self.assertIn("Tie, within noise", _card(p, "vulkan"))
        self.assertNotIn("badge", _card(p, "rocm"))

    def test_no_badges_without_verdicts(self):
        self.assertNotIn("badge", hero(summarize(ROWS)))

    def test_engine_that_did_not_load(self):
        rows = ROWS + [
            {"target": "npu", "model": "M", "family": "fam", "check": "_load", "detail": "boom"}
        ]
        p = hero(summarize(rows))
        self.assertIn("did not load", _card(p, "npu"))
        self.assertIn("title='boom'", p)

    def test_hero_and_strip_come_first_and_have_no_dash_or_semicolon(self):
        p = html_page(summarize(ROWS), "T", verdicts=VERDICTS)
        self.assertLess(p.index("id='hero'"), p.index("id='agents'"))
        self.assertLess(p.index("id='agents'"), p.index("id='summary'"))
        text = re.sub(
            r"<[^>]+>", " ", hero(summarize(ROWS), VERDICTS) + agent_strip(summarize(ROWS))
        )
        self.assertIsNone(re.search(r"[–—;]", text))

    def test_matrix_cells_sit_in_a_heatmap(self):
        p = html_page(summarize(ROWS), "T")
        self.assertIn("<div class='wrap heat'><table>", p)


if __name__ == "__main__":
    unittest.main()
