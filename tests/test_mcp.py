"""The MCP server speaks clean JSON-RPC on stdout and answers from real check runs."""

import io
import json
import os
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stderr
from pathlib import Path

from enginecheck.client import LemonadeClient
from enginecheck.fake_server import FakeEngine
from enginecheck.mcp import Server, serve
from tests.test_check_cli import MODELS, SYSTEM_INFO


def setUpModule():
    # engine_verdicts also reads ./enginecheck-out, so keep this repo's own runs out of the tests.
    global _cwd, _tmp
    _cwd, _tmp = os.getcwd(), tempfile.TemporaryDirectory()
    os.chdir(_tmp.name)


def tearDownModule():
    os.chdir(_cwd)
    _tmp.cleanup()


class CannedClient(LemonadeClient):
    """Fake engine for inference; canned model list and system info for discovery."""

    def models(self, show_all=True):
        return MODELS

    def get_json(self, path):
        return SYSTEM_INFO if path.endswith("system-info") else super().get_json(path)


def _session(faults, *msgs):
    lines = "".join(json.dumps(m) + "\n" for m in msgs)
    out = io.StringIO()
    with (
        FakeEngine(faults) as eng,
        tempfile.TemporaryDirectory() as d,
        redirect_stderr(io.StringIO()),
    ):
        serve(Server(CannedClient(eng.url, timeout=10), d), io.StringIO(lines), out)
    return [json.loads(x) for x in out.getvalue().splitlines()]  # every stdout line is JSON


def call(i, name, **args):
    return {
        "jsonrpc": "2.0",
        "id": i,
        "method": "tools/call",
        "params": {"name": name, "arguments": args},
    }


class Mcp(unittest.TestCase):
    def test_handshake_and_tools(self):
        r = _session(
            set(),
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18"},
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "server/discover"},
        )
        self.assertEqual([x["id"] for x in r], [1, 2, 3])  # no reply to the notification
        self.assertEqual(r[0]["result"]["protocolVersion"], "2025-06-18")
        names = {t["name"] for t in r[1]["result"]["tools"]}
        self.assertEqual(names, {"engine_plan", "engine_check", "engine_verdicts"})
        self.assertIn("2026-07-28", r[2]["result"]["supportedVersions"])

    def test_check_routes_away_from_a_broken_engine(self):
        r = _session(
            {"stream_tool_call_as_content"},
            call(1, "engine_plan", models="small"),
            call(2, "engine_check", models="small"),
            call(3, "engine_verdicts", detail=True),
            call(4, "no_such_tool"),
            call(5, "engine_verdicts"),
        )
        pairs = json.loads(r[0]["result"]["content"][0]["text"])["pairs"]
        self.assertEqual(len(pairs), 2)
        v = json.loads(r[1]["result"]["content"][0]["text"])
        self.assertFalse(r[1]["result"]["isError"])
        self.assertIsNone(v["use"]["tools"])
        self.assertIsNotNone(v["use"]["chat"])
        saved = json.loads(r[2]["result"]["content"][0]["text"])
        self.assertTrue(saved.pop("matches_this_server"))  # same fake server that was checked
        self.assertLess(saved.pop("age_hours"), 1)
        self.assertTrue(saved.pop("path").endswith("verdicts.json"))
        self.assertFalse(saved.pop("stale"))
        for k in ("stale_reasons", "not_compared"):
            saved.pop(k)
        self.assertEqual(saved, v)
        self.assertEqual(r[3]["error"]["code"], -32602)
        small = json.loads(r[4]["result"]["content"][0]["text"])
        self.assertEqual(small["use"], v["use"])  # the picks are always there
        self.assertTrue(all("checks" not in t for t in small["targets"]))
        self.assertTrue(all(t["problems"] for t in small["targets"]))  # only pairs that failed
        self.assertLess(
            len(r[4]["result"]["content"][0]["text"]), len(r[2]["result"]["content"][0]["text"])
        )

    def test_an_agent_can_ask_for_the_long_context_checks(self):
        r = _session(set(), call(1, "engine_check", models="small", full=True, repeats=9))
        v = json.loads(r[0]["result"]["content"][0]["text"])
        checks = v["targets"][0]["checks"]
        self.assertIn("long_context_8k", checks)
        self.assertEqual(len(checks["chat_basic"]), 5)  # repeats is capped at 5
        self.assertIn("long", v["use"])


if __name__ == "__main__":
    unittest.main()


class McpRobustness(unittest.TestCase):
    def test_bad_messages_get_errors_and_the_server_keeps_serving(self):
        lines = "[1,2]\nnull\n��{}\n" + "".join(
            json.dumps(m) + "\n"
            for m in (
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": "x"},
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "engine_plan", "arguments": "x"},
                },
                {"jsonrpc": "2.0", "id": 3, "result": {}},  # a client response: no reply
                {"jsonrpc": "2.0", "id": 4, "method": "ping"},
            )
        )
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            serve(Server(CannedClient("http://127.0.0.1:9"), d), io.StringIO(lines), out)
        r = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual(
            [x.get("error", {}).get("code") for x in r],
            [-32600, -32600, -32700, -32602, -32602, None],
        )
        self.assertEqual(r[-1]["id"], 4)

    def test_engine_check_refuses_an_empty_filter(self):
        r = _session(set(), call(1, "engine_check", models=" , "))
        self.assertTrue(r[0]["result"]["isError"])
        self.assertIn("name at least one model", r[0]["result"]["content"][0]["text"])


class Mcp20260728(unittest.TestCase):
    """2026-07-28: no handshake, the version rides in _meta, and tools/list is cacheable."""

    def _ask(self, method, meta):
        with tempfile.TemporaryDirectory() as d:
            server = Server(CannedClient("http://127.0.0.1:9"), d)
            return server.handle(
                {"jsonrpc": "2.0", "id": 1, "method": method, "params": {"_meta": meta}}
            )

    def test_tools_list_without_a_handshake_is_cacheable(self):
        r = self._ask(
            "tools/list",
            {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {},
            },
        )["result"]
        self.assertEqual(r["resultType"], "complete")
        self.assertGreaterEqual(r["ttlMs"], 0)
        self.assertIn(r["cacheScope"], ("public", "private"))

    def test_unknown_version_is_refused_with_the_supported_list(self):
        e = self._ask("tools/list", {"io.modelcontextprotocol/protocolVersion": "1900-01-01"})[
            "error"
        ]
        self.assertEqual(e["code"], -32022)
        self.assertEqual(e["data"]["requested"], "1900-01-01")
        self.assertIn("2026-07-28", e["data"]["supported"])

    def test_missing_client_capabilities_is_invalid_params(self):
        e = self._ask("tools/list", {"io.modelcontextprotocol/protocolVersion": "2026-07-28"})[
            "error"
        ]
        self.assertEqual(e["code"], -32602)


class McpUnreachable(unittest.TestCase):
    def test_a_dead_server_gets_an_actionable_message(self):
        with tempfile.TemporaryDirectory() as d:
            server = Server(LemonadeClient("http://127.0.0.1:9"), d)
            r = server.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "engine_plan", "arguments": {}},
                }
            )["result"]
        self.assertTrue(r["isError"])
        self.assertIn("not reachable", r["content"][0]["text"])
        self.assertIn("LEMONADE_PORT", r["content"][0]["text"])


class Unreachable(LemonadeClient):
    """A server that is down, without sending anything anywhere."""

    def _request(self, *a, **k):
        raise urllib.error.URLError("refused")


class McpStaleVerdicts(unittest.TestCase):
    def call(self, server):
        return server.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "engine_verdicts", "arguments": {}},
            }
        )["result"]

    def test_verdicts_from_another_server_are_flagged(self):
        with tempfile.TemporaryDirectory() as d:
            server = Server(Unreachable("http://127.0.0.1:9"), d)
            self.assertIn("No verdicts yet", self.call(server)["content"][0]["text"])
            Path(d, "verdicts.json").write_text(json.dumps({"server": "http://other:1", "use": {}}))
            v = json.loads(self.call(server)["content"][0]["text"])
        self.assertFalse(v["matches_this_server"])
        self.assertIn("age_hours", v)

    def test_age_counts_from_when_the_check_ran_not_the_file_copy(self):
        with tempfile.TemporaryDirectory() as d:
            server = Server(Unreachable("http://127.0.0.1:9"), d)
            Path(d, "verdicts.json").write_text(
                json.dumps(
                    {"server": "http://127.0.0.1:9", "checked_at": "2026-01-01T00:00:00", "use": {}}
                )
            )
            v = json.loads(self.call(server)["content"][0]["text"])
        self.assertTrue(v["matches_this_server"])
        self.assertGreater(v["age_hours"], 24)
