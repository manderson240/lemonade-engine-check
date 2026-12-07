"""The HTML report: summary card, caveat, legend, colours and the Lemonade line."""

import html
import json
import re
import unittest

from enginecheck.report import LEGEND, html_page, markdown, summarize

W = "/store/model-Q4_0.gguf"


def _row(target, check, status, device="gpu", family="fam"):
    return {
        "target": target,
        "model": "M",
        "family": family,
        "check": check,
        "status": status,
        "detail": f"{status} detail {target}",
        "seconds": 0.5,
        "weights": W,
        "device": device,
        "binary": f"/bin/{target}/llama-server",
        "server_version": "9.9.9",
        "request": {},
    }


ROWS = [
    _row(t, "chat_basic", "PASS", d)
    for t, d in (("cpu", "cpu"), ("rocm", "gpu"), ("vulkan", "gpu"))
]
ROWS += [
    _row("cpu", "json_object", "PASS", "cpu"),
    _row("rocm", "json_object", "FAIL"),
    _row("vulkan", "json_object", "PASS"),
]

VERDICTS = {
    "server": "http://localhost:13305",
    "checked_at": "2026-01-01T00:00:00",
    "lemonade_version": "9.9.9",
    "use": {
        "json": {
            "model": "M",
            "engine": "vulkan",
            "because": "the reason text",
            "largest_passing": "same",
            "base_url": "http://localhost:13305/v1",
            "load_first": "send the load request first",
            "load": {
                "method": "POST",
                "url": "http://localhost:13305/api/v1/load",
                "body": {"model_name": "M"},
            },
        },
        "tools": None,
    },
}
CAVEAT = "The checks test what the server returns, not how well the model answers."


def page(verdicts=VERDICTS):
    return html_page(
        summarize(ROWS), "T", intro_md="| json | M on vulkan |", verdicts=verdicts, caveat=CAVEAT
    )


class HtmlReport(unittest.TestCase):
    def test_summary_card_names_the_pair_reason_and_caveat(self):
        p = page()
        card = p[p.index("id='summary'") : p.index("</section>")]
        self.assertIn("M on vulkan", card)
        self.assertIn("Largest that passed: the same", card)
        self.assertIn("the reason text", card)
        self.assertIn("not measured", card)  # no tool check ran, so tools is not a FAIL
        self.assertIn("id='caveat'", card)
        self.assertIn(CAVEAT, card)

    def test_card_comes_before_the_tables(self):
        p = page()
        self.assertLess(p.index("id='summary'"), p.index("<table"))

    def test_no_card_without_verdicts(self):
        p = page(verdicts=None)
        self.assertNotIn("id='summary'", p)
        self.assertIn("| json | M on vulkan |", p)

    def test_legend_is_collapsible(self):
        self.assertRegex(
            page(),
            r"<details id='legend'><summary>How to read the tables</summary><ul><li>PASS n/m",
        )

    def test_legend_names_only_checks_that_ran(self):
        legend = page()[page().index("id='legend'") :]
        legend = legend[: legend.index("</details>")]
        self.assertIn("json_object and json_schema are separate checks", legend)
        self.assertNotIn("responses_stream", legend)
        self.assertNotIn("system_after_user", legend)
        md = markdown(summarize(ROWS + [_row("cpu", "messages_stream", "PASS", "cpu")]))
        self.assertIn("responses_stream and messages_stream", md)
        self.assertNotIn("system_after_user", md.split("## ")[0])

    def test_each_legend_entry_shows_for_any_one_of_its_checks(self):
        for text, checks in LEGEND:
            for check in checks:
                with self.subTest(check=check):
                    md = markdown(summarize([_row("cpu", check, "PASS", "cpu")]))
                    self.assertIn(text, md)

    def test_status_has_text_label_and_class_for_light_and_dark(self):
        p = page()
        self.assertRegex(p, r"<td class='s s-PASS'[^>]*><b>PASS</b>")
        self.assertRegex(p, r"<td class='s s-FAIL'[^>]*><b>FAIL</b>")
        self.assertIn("@media (prefers-color-scheme:dark)", p)
        self.assertIn(".s-FAIL b{", p)

    def test_failure_detail_is_visible_not_only_a_tooltip(self):
        p = page()
        fails = p[p.index("What went wrong:") :]
        self.assertIn("<code>json_object</code> on rocm: FAIL detail rocm", fails)

    def test_lemonade_line_is_computed_from_the_results(self):
        p = page()
        line = p[p.index("id='showcase'") :]
        line = line[: line.index("</p>")]
        self.assertIn("model-Q4_0.gguf", line)
        self.assertIn("<strong>3 engines</strong>", line)
        self.assertIn("on cpu and gpu", line)
        self.assertIn("with 3 different engine binaries", line)
        self.assertIn("Lemonade 9.9.9", line)

    def test_no_lemonade_line_when_no_file_ran_on_two_engines(self):
        rows = [_row("cpu", "chat_basic", "PASS", "cpu")]
        self.assertNotIn("id='showcase'", html_page(summarize(rows), "T"))

    def test_page_is_self_contained(self):
        p = page()
        self.assertNotIn("<script", p)
        self.assertNotIn("<link", p)
        self.assertIsNone(re.search(r"\ssrc=", p))
        self.assertIsNone(re.search(r"url\(", p))


P = '"><img src=x onerror=1>'
ESC = html.escape(P)


def _card(p):
    return p[p.index("id='summary'") : p.index("</section>")]


def _pick(card, kind):
    i = card.index(f"<div class='kind'>{kind}</div>")
    return card[i : card.index("</div></div>", i)]


class Escaping(unittest.TestCase):
    def assert_escaped(self, p):
        self.assertNotIn("<img", p)
        self.assertIn(ESC, p)

    def test_server_version_is_escaped(self):
        rows = [dict(r, server_version=P) for r in ROWS]
        p = html_page(summarize(rows), "T")
        self.assert_escaped(p[p.index("id='showcase'") :])

    def test_model_id_is_escaped(self):
        v = json.loads(json.dumps(VERDICTS))
        v["use"]["json"]["model"] = P
        self.assert_escaped(_card(page(verdicts=v)))

    def test_detail_is_escaped(self):
        rows = [dict(r, detail=P) if r["status"] == "FAIL" else r for r in ROWS]
        p = html_page(summarize(rows), "T")
        self.assert_escaped(p[p.index("What went wrong:") :])
        self.assertIn(f"title='{ESC}'", p)

    def test_binary_path_is_escaped(self):
        rows = [dict(r, binary=P) if r["target"] == "rocm" else r for r in ROWS]
        p = html_page(summarize(rows), "T")
        self.assert_escaped(p[p.index("Engine binaries") :])


def _err(target, check, device="gpu"):
    return dict(_row(target, check, "ERROR", device), detail="timed out")


class MeasuredOnly(unittest.TestCase):
    def test_kind_with_only_errors_is_not_measured_not_fail(self):
        rows = ROWS + [_err(t, "tool_call") for t in ("cpu", "rocm", "vulkan")]
        card = _card(html_page(summarize(rows), "T", verdicts=VERDICTS))
        tools = _pick(card, "tools")
        self.assertIn("not measured", tools)
        self.assertNotIn("FAIL", tools)
        self.assertNotIn("nothing passed", tools)

    def test_kind_measured_and_failed_says_nothing_passed(self):
        rows = ROWS + [_row(t, "tool_call", "FAIL") for t in ("cpu", "rocm", "vulkan")]
        tools = _pick(_card(html_page(summarize(rows), "T", verdicts=VERDICTS)), "tools")
        self.assertIn("<b>FAIL</b></span>nothing passed", tools)
        self.assertNotIn("not measured", tools)

    def test_showcase_counts_only_measured_engines(self):
        rows = [
            _row("cpu", "chat_basic", "PASS", "cpu"),
            _row("rocm", "chat_basic", "FAIL"),
            _err("vulkan", "chat_basic"),
        ]
        p = html_page(summarize(rows), "T")
        line = p[p.index("id='showcase'") :]
        line = line[: line.index("</p>")]
        self.assertIn("<strong>2 engines</strong>", line)
        self.assertIn("(cpu, rocm)", line)
        self.assertIn("with 2 different engine binaries", line)

    def test_no_showcase_when_only_one_engine_was_measured(self):
        rows = [
            _row("cpu", "chat_basic", "PASS", "cpu"),
            _err("rocm", "chat_basic"),
            _err("vulkan", "chat_basic"),
        ]
        self.assertNotIn("id='showcase'", html_page(summarize(rows), "T"))

    def test_no_binaries_clause_with_one_binary(self):
        rows = [dict(r, binary="/bin/same/llama-server") for r in ROWS]
        p = html_page(summarize(rows), "T")
        line = p[p.index("id='showcase'") :]
        self.assertNotIn("engine binaries", line[: line.index("</p>")])
        self.assertIn("<strong>3 engines</strong>", line)

    def test_no_binaries_clause_when_a_binary_is_missing(self):
        rows = [dict(r, binary=None) if r["target"] == "cpu" else r for r in ROWS]
        p = html_page(summarize(rows), "T")
        line = p[p.index("id='showcase'") :]
        self.assertNotIn("engine binaries", line[: line.index("</p>")])

    def test_empty_card_has_no_heading_and_points_to_errors(self):
        rows = [_err(t, "chat_basic") for t in ("cpu", "rocm")]
        v = dict(VERDICTS, use={})
        card = _card(html_page(summarize(rows), "T", verdicts=v))
        self.assertNotIn("What to use", card)
        self.assertIn("Nothing was measured", card)
        self.assertIn("errors are listed below", card)


if __name__ == "__main__":
    unittest.main()
