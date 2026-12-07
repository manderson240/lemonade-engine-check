"""The harness request shape checks judge the shape, and keep server errors apart from refusals."""

import json
import unittest

from enginecheck.checks import CHECKS, ERROR, FAIL, PASS, run_check
from enginecheck.client import ServerError
from enginecheck.harness_checks import HARNESS_BYTES, HARNESS_TOOLS, harness_payload


class _Stub:
    """A client whose chat() returns one canned reply or raises one canned error. With
    control_ok, a request without a late system message (the control) succeeds."""

    def __init__(
        self,
        content=None,
        error=None,
        control_ok=True,
        post=None,
        control_error=None,
        tool_calls=None,
    ):
        self.content, self.error, self.control_ok, self.post = content, error, control_ok, post
        self.control_error, self.tool_calls = control_error, tool_calls

    def chat(self, req):
        late_system = any(m["role"] == "system" for m in req.get("messages", [])[1:])
        if self.error and late_system:
            raise self.error
        if self.control_error:
            raise self.control_error
        if self.error and not self.control_ok:
            raise self.error
        msg = {"content": self.content, "tool_calls": self.tool_calls}
        return {"choices": [{"message": msg}]}, 0.1

    def post_json(self, path, req):
        return self.post


class HarnessChecks(unittest.TestCase):
    def test_registered_in_checks(self):
        for name in ("system_after_user", "harness_request", "responses_api", "messages_api"):
            self.assertIn(name, CHECKS)

    def test_payload_matches_the_measured_harness_request(self):
        req = harness_payload("m")
        self.assertEqual(len(req["tools"]), HARNESS_TOOLS)
        self.assertGreaterEqual(len(json.dumps(req)), HARNESS_BYTES)
        self.assertLess(len(json.dumps(req)), HARNESS_BYTES + 400)

    def test_system_after_user_passes_any_answer_and_records_it(self):
        r = run_check("system_after_user", _Stub("France"), "m")
        self.assertEqual(r.status, PASS)
        self.assertIn("France", r.detail)

    def test_system_after_user_fails_on_an_empty_reply(self):
        self.assertEqual(run_check("system_after_user", _Stub(""), "m").status, FAIL)

    def test_a_refusal_is_fail_with_the_server_message(self):
        err = ServerError(500, '{"error":{"message":"System message must be at the beginning."}}')
        r = run_check("system_after_user", _Stub(error=err), "m")
        self.assertEqual(r.status, FAIL)
        self.assertIn("must be at the beginning", r.detail)

    def test_a_crash_that_also_fails_the_control_stays_error(self):
        err = ServerError(500, "llama-server crashed (exit -9)")
        r = run_check("system_after_user", _Stub(error=err, control_ok=False), "m")
        self.assertEqual(r.status, ERROR)

    def test_a_reply_that_is_only_a_think_block_fails(self):
        r = run_check("system_after_user", _Stub("<think>hmm</think>"), "m")
        self.assertEqual(r.status, FAIL)

    def test_a_malformed_body_is_error_not_a_crash(self):
        for name, post in (("messages_api", {"content": "hello"}), ("responses_api", [1])):
            self.assertEqual(run_check(name, _Stub(post=post), "m").status, ERROR, name)

    def test_object_arguments_fail_on_responses(self):
        item = {"type": "function_call", "call_id": "c", "name": "get_weather"}
        post = {"output": [{**item, "arguments": {"city": "Paris"}}]}
        r = run_check("responses_api", _Stub(post=post), "m")
        self.assertEqual(r.status, FAIL)
        self.assertIn("not a JSON string", r.detail)

    def test_an_unclosed_think_block_fails(self):
        self.assertEqual(run_check("system_after_user", _Stub("<think>hmm"), "m").status, FAIL)

    def test_a_failing_control_keeps_the_original_server_message(self):
        err = ServerError(500, "template said no")
        stub = _Stub(error=err, control_error=ConnectionResetError("control dropped"))
        r = run_check("system_after_user", stub, "m")
        self.assertEqual(r.status, ERROR)
        self.assertIn("template said no", r.detail)

    def test_object_arguments_fail_on_the_harness_request(self):
        call = {"function": {"name": "get_weather", "arguments": {"city": "Paris"}}}
        r = run_check("harness_request", _Stub(tool_calls=[call]), "m")
        self.assertEqual(r.status, FAIL)
        self.assertIn("not a JSON string", r.detail)

    def test_the_heavy_request_runs_only_with_full(self):
        from enginecheck.cli import QUICK

        self.assertNotIn("harness_request", QUICK)
        self.assertNotIn("responses_stream_error", QUICK)
        self.assertEqual(len(QUICK), 14)

    def test_the_fake_refuses_chat_shaped_tools_on_the_other_apis(self):
        import urllib.error
        import urllib.request

        from enginecheck.fake_server import FakeEngine

        tool = {"type": "function", "function": {"name": "get_weather", "parameters": {}}}
        bodies = {
            "/v1/responses": {"model": "m", "input": "hi", "tools": [tool]},
            "/v1/messages": {"model": "m", "messages": [], "tools": [tool], "max_tokens": 9},
        }
        with FakeEngine(set()) as eng:
            for path, body in bodies.items():
                req = urllib.request.Request(eng.url + path, data=json.dumps(body).encode())
                req.add_header("Content-Type", "application/json")
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(req, timeout=5)
                self.assertEqual(cm.exception.code, 400, path)

    def test_a_busy_server_stays_error(self):
        r = run_check("system_after_user", _Stub(error=ServerError(503, "busy")), "m")
        self.assertEqual(r.status, ERROR)


if __name__ == "__main__":
    unittest.main()
