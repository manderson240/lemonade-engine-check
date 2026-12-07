"""The stream sweep page is rebuilt offline from the committed sweep JSON."""

import html
import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("render_sweep", ROOT / "scripts" / "render_sweep.py")
rs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rs)


def _check(status):
    return {"status": status, "detail": f"{status} why", "evidence": "[]"}


SWEEP = {
    "server_version": "9.9.9",
    "note": "lemond direct",
    "rows": [
        {
            "model": "A-GGUF",
            "recipe": "llamacpp",
            "backend": "vulkan",
            "ctx_size": 8192,
            "checks": {
                "responses_stream": _check("PASS"),
                "messages_stream": _check("FAIL"),
                "responses_stream_error": _check("FAIL"),
            },
        },
        {
            "model": "B-FLM",
            "recipe": "flm",
            "backend": "",
            "ctx_size": 8192,
            "checks": {
                "responses_stream": _check("PASS"),
                "messages_stream": _check("PASS"),
                "responses_stream_error": _check("FAIL"),
            },
        },
        {"model": "C-vLLM", "recipe": None, "backend": None, "skipped": "load failed: HTTP 500"},
    ],
}


class RenderSweep(unittest.TestCase):
    def test_rows_become_result_rows(self):
        rows = rs.to_rows(SWEEP)
        self.assertEqual(len(rows), 7)
        self.assertEqual({r["target"] for r in rows}, {"llamacpp:vulkan", "flm", "not loaded"})
        load = [r for r in rows if r["check"] == "_load"]
        self.assertEqual(load[0]["detail"], "load failed: HTTP 500")

    def test_intro_counts_failures_per_check(self):
        self.assertEqual(
            rs.intro(SWEEP),
            "Of the 2 models that loaded through Lemonade 9.9.9, 0 fail responses_stream, "
            "1 fail messages_stream and 2 fail responses_stream_error. "
            "1 more did not load (C-vLLM).",
        )

    def test_page_has_title_headline_chips_and_did_not_load(self):
        p = rs.page(SWEEP)
        self.assertIn("<h1>Agent stream checks across 2 models, Lemonade 9.9.9</h1>", p)
        strip = p[p.index("id='agents'") : p.index("id='hero'")]
        self.assertRegex(
            strip, r"ag-pass' title='Responses stream works[^']*'><i>.</i>Responses stream<"
        )
        self.assertRegex(
            strip, r"ag-fail' title='Responses errors fails[^']*'><i>.</i>Responses errors<"
        )
        self.assertIn("Messages", strip)
        self.assertNotIn(">Chat<", strip)  # only the headline chips
        self.assertRegex(
            strip, r"ag-pass' title='Messages stream works[^']*'><i>.</i>Messages stream<"
        )
        self.assertRegex(
            strip, r"ag-fail' title='Messages stream fails[^']*'><i>.</i>Messages stream<"
        )
        hero = p[p.index("id='hero'") :]
        self.assertIn("did not load", hero[: hero.index("Every check")])
        self.assertIn("did not load: load failed: HTTP 500", p)
        self.assertIn("1/3</span>", p)  # A-GGUF passes responses_stream only
        self.assertIn(
            "ctx 8192 requested, below Codex's 8666 token first request", html.unescape(p)
        )
        self.assertIn("predates the check's current hedged wording", html.unescape(p))

    def test_page_text_has_no_dash_or_semicolon(self):
        text = re.sub(r"<style>.*?</style>|<[^>]+>", " ", rs.page(SWEEP), flags=re.S)
        text = html.unescape(text)
        self.assertIsNone(re.search(r"[–—;]", text))


if __name__ == "__main__":
    unittest.main()
