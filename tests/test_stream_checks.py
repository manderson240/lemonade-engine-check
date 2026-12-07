"""The streamed Responses and Messages checks read a stream the way an agent client does."""

import importlib.util
import io
import json
import unittest
from pathlib import Path

from enginecheck.checks import ERROR, FAIL, PASS, UNSUPPORTED, run_check
from enginecheck.client import LemonadeClient, ServerError

ROOT = Path(__file__).resolve().parent.parent


class _Sse:
    """A client whose post_sse() returns canned events or raises a canned error."""

    def __init__(self, events=None, error=None):
        self.events, self.error = events or [], error

    def post_sse(self, path, req):
        if self.error:
            raise self.error
        return self.events, 0.1


def _resp(args='{"city": "Paris"}', final=None, completed=True, call_id="c1"):
    item = {"type": "function_call", "name": "get_weather", "call_id": call_id, "arguments": ""}
    ev = [{"type": "response.output_item.added", "output_index": 1, "item": item}]
    ev += [{"type": "response.function_call_arguments.delta", "output_index": 1, "delta": args}]
    done = {**item, "arguments": args if final is None else final}
    ev += [{"type": "response.output_item.done", "output_index": 1, "item": done}]
    return ev + ([{"type": "response.completed"}] if completed else [])


class ResponsesStream(unittest.TestCase):
    def test_a_good_stream_passes(self):
        self.assertEqual(run_check("responses_stream", _Sse(_resp()), "m").status, PASS)

    def test_deltas_that_disagree_with_the_final_arguments_fail(self):
        r = run_check("responses_stream", _Sse(_resp(final='{"city": "Rome"}')), "m")
        self.assertEqual(r.status, FAIL)
        self.assertIn("differ", r.detail)

    def test_a_missing_call_id_fails(self):
        self.assertEqual(run_check("responses_stream", _Sse(_resp(call_id="")), "m").status, FAIL)

    def test_a_bare_error_line_fails_with_its_message(self):
        ev = [{"error": {"message": "exceeds the available context size"}}]
        r = run_check("responses_stream", _Sse(ev), "m")
        self.assertEqual(r.status, FAIL)
        self.assertIn("no `event:` line", r.detail)

    def test_a_shared_output_index_fails(self):
        ev = _resp()
        ev.insert(
            0,
            {
                "type": "response.output_item.added",
                "output_index": 1,
                "item": {"type": "reasoning"},
            },
        )
        self.assertEqual(run_check("responses_stream", _Sse(ev), "m").status, FAIL)

    def test_the_done_marker_is_not_an_error(self):
        ev = _resp() + [{"_raw": "[DONE]"}]
        self.assertEqual(run_check("responses_stream", _Sse(ev), "m").status, PASS)

    def test_arguments_sent_as_an_object_fail(self):
        ev = _resp()
        ev[1]["delta"] = ""
        ev[2]["item"]["arguments"] = {"city": "Paris"}
        self.assertEqual(run_check("responses_stream", _Sse(ev), "m").status, FAIL)

    def test_deltas_for_another_item_are_not_joined(self):
        ev = _resp()
        ev.insert(
            1,
            {"type": "response.function_call_arguments.delta", "output_index": 3, "delta": "x"},
        )
        self.assertEqual(run_check("responses_stream", _Sse(ev), "m").status, PASS)

    def test_a_response_failed_event_fails_with_its_message(self):
        ev = [{"type": "response.failed", "response": {"error": {"message": "ran out"}}}]
        r = run_check("responses_stream", _Sse(ev), "m")
        self.assertEqual(r.status, FAIL)
        self.assertTrue(r.detail.startswith("the stream reported an error: ran out"), r.detail)

    def test_a_non_json_data_line_fails(self):
        r = run_check("responses_stream", _Sse([{"_raw": "oops"}]), "m")
        self.assertEqual(r.status, FAIL)
        self.assertIn("a data line that is not JSON: oops", r.detail)

    def test_no_completed_event_fails(self):
        r = run_check("responses_stream", _Sse(_resp(completed=False)), "m")
        self.assertEqual(r.status, FAIL)
        self.assertIn("response.completed", r.detail)

    def test_a_string_error_is_a_fail_not_a_crash(self):
        r = run_check("responses_stream", _Sse([{"type": "error", "error": "boom"}]), "m")
        self.assertEqual(r.status, FAIL)
        self.assertIn("boom", r.detail)

    def test_a_null_error_field_is_not_an_error(self):
        ev = [{**e, "error": None} for e in _resp()]
        self.assertEqual(run_check("responses_stream", _Sse(ev), "m").status, PASS)


class MessagesStream(unittest.TestCase):
    def _ev(self, block_id="t1", stop=True, index=0):
        use = {"type": "tool_use", "id": block_id, "name": "get_weather", "input": {}}
        ev = [{"type": "content_block_start", "index": index, "content_block": use}]
        for piece in ('{"city": ', '"Paris"}'):
            ev.append(
                {
                    "type": "content_block_delta",
                    "index": index,
                    "delta": {"type": "input_json_delta", "partial_json": piece},
                }
            )
        return ev + ([{"type": "message_stop"}] if stop else [])

    def test_a_good_stream_passes(self):
        self.assertEqual(run_check("messages_stream", _Sse(self._ev()), "m").status, PASS)

    def test_a_first_block_at_index_1_fails(self):
        # The Lemonade 2026.50.5 shape, which the official Messages API Python SDK cannot read.
        r = run_check("messages_stream", _Sse(self._ev(index=1)), "m")
        self.assertEqual(r.status, FAIL)
        self.assertIn("IndexError", r.detail)
        # The TypeScript SDK was read, not run, so the detail must not state its failure as fact.
        self.assertIn("by its code the TypeScript SDK would lose", r.detail)

    def test_two_blocks_with_one_index_fail(self):
        ev = self._ev()
        ev.insert(0, {"type": "content_block_start", "index": 0, "content_block": {"type": "text"}})
        r = run_check("messages_stream", _Sse(ev), "m")
        self.assertEqual(r.status, FAIL)
        self.assertIn("share an index", r.detail)

    def test_no_message_stop_fails(self):
        self.assertEqual(run_check("messages_stream", _Sse(self._ev(stop=False)), "m").status, FAIL)

    def test_a_tool_use_without_id_fails(self):
        self.assertEqual(
            run_check("messages_stream", _Sse(self._ev(block_id="")), "m").status, FAIL
        )

    def test_a_typed_error_event_fails_with_its_message(self):
        ev = [{"type": "error", "error": {"type": "overloaded_error", "message": "busy now"}}]
        r = run_check("messages_stream", _Sse(ev), "m")
        self.assertEqual(r.status, FAIL)
        self.assertIn("busy now", r.detail)


class StreamError(unittest.TestCase):
    def test_an_http_refusal_that_names_the_limit_passes(self):
        for status, body in (
            (400, "exceeds the available context size"),
            (413, "request too long"),
            (422, "maximum context length is 8192"),
        ):
            r = run_check("responses_stream_error", _Sse(error=ServerError(status, body)), "m")
            self.assertEqual(r.status, PASS, body)
            self.assertLess(len(json.dumps(r.request)), 2000)

    def test_a_refusal_about_credentials_or_headers_is_not_a_pass(self):
        for status, body in ((401, "invalid api token"), (400, "missing Content-Length header")):
            r = run_check("responses_stream_error", _Sse(error=ServerError(status, body)), "m")
            self.assertEqual(r.status, UNSUPPORTED, body)

    def test_a_response_failed_event_passes(self):
        ev = [{"type": "response.failed", "response": {"error": {"message": "too long"}}}]
        self.assertEqual(run_check("responses_stream_error", _Sse(ev), "m").status, PASS)

    def test_a_refusal_that_does_not_name_the_context_is_not_a_pass(self):
        for status, body in ((404, "Not Found"), (401, "no key"), (400, "stream not supported")):
            r = run_check("responses_stream_error", _Sse(error=ServerError(status, body)), "m")
            self.assertEqual(r.status, UNSUPPORTED, body)

    def test_a_typed_error_event_passes(self):
        ev = [{"type": "error", "code": "context_length_exceeded", "message": "too long"}]
        self.assertEqual(run_check("responses_stream_error", _Sse(ev), "m").status, PASS)

    def test_the_bare_llama_cpp_frame_fails(self):
        ev = [{"error": {"code": 400, "message": "exceeds the available context size"}}]
        r = run_check("responses_stream_error", _Sse(ev), "m")
        self.assertEqual(r.status, FAIL)
        self.assertIn("only a disconnect", r.detail)

    def test_the_raw_capture_frame_names_the_missing_event_line(self):
        # The committed raw capture: one data line, no `event:` line, no top-level type.
        ev = [{"error": {"code": 400, "type": "exceed_context_size_error"}, "_event": None}]
        r = run_check("responses_stream_error", _Sse(ev), "m")
        self.assertEqual(r.status, FAIL)
        self.assertIn("no `event:` line and no top-level `type`", r.detail)
        self.assertIn('"_event": null', r.evidence)

    def test_a_named_event_with_no_type_names_the_missing_type(self):
        ev = [{"error": {"code": 400, "message": "too long"}, "_event": "error"}]
        r = run_check("responses_stream_error", _Sse(ev), "m")
        self.assertEqual(r.status, FAIL)
        self.assertIn("under `event: error` with no top-level `type`", r.detail)
        self.assertNotIn("no `event:` line", r.detail)
        self.assertIn('"_event": "error"', r.evidence)

    def test_the_server_message_reaches_the_detail(self):
        ev = [{"error": {"code": 400, "message": "request exceeds the context"}, "_event": None}]
        r = run_check("responses_stream_error", _Sse(ev), "m")
        self.assertIn("exceeds", r.detail)
        self.assertIn("Codex showed only a disconnect", r.detail)

    def test_an_empty_event_name_counts_as_no_event_line(self):
        ev = [{"error": {"message": "too long"}, "_event": ""}]
        r = run_check("responses_stream_error", _Sse(ev), "m")
        self.assertIn("no `event:` line and no top-level `type`", r.detail)

    def test_a_wrong_top_level_type_is_named_not_called_missing(self):
        ev = [{"type": "response.output_text.delta", "error": {"message": "too long"}}]
        r = run_check("responses_stream_error", _Sse(ev), "m")
        self.assertEqual(r.status, FAIL)
        self.assertIn("'response.output_text.delta'", r.detail)
        self.assertNotIn("no top-level", r.detail)

    def test_the_event_name_survives_evidence_truncation(self):
        ev = [{"error": {"message": "x" * 500}, "_event": None}]
        r = run_check("responses_stream_error", _Sse(ev), "m")
        self.assertTrue(r.evidence.startswith('[{"_event": null'), r.evidence[:40])

    def test_an_empty_or_done_only_stream_fails(self):
        for ev in ([], [{"_raw": "[DONE]", "_event": None}]):
            self.assertEqual(run_check("responses_stream_error", _Sse(ev), "m").status, FAIL)

    @unittest.skipUnless(importlib.util.find_spec("openai"), "the openai package is not installed")
    def test_the_openai_sdk_raises_the_committed_capture(self):
        # The check's Codex wording must not claim every Responses client misses this frame.
        import httpx
        import openai

        path = ROOT / "results/published/responses-overflow-qwen3-0.6b-2026.50.5.json"
        body = ("\n".join(json.loads(path.read_text())["raw_stream"]) + "\n").encode()

        def reply(_request):
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)

        client = openai.OpenAI(
            api_key="unused",
            base_url="http://fake/v1",
            http_client=httpx.Client(transport=httpx.MockTransport(reply)),
        )
        with self.assertRaises(openai.APIError) as caught:
            for _ in client.responses.create(model="m", input="hi", stream=True):
                pass
        self.assertIn("exceeds the available context size", str(caught.exception))

    def test_a_request_that_fit_is_not_judged(self):
        ev = [{"type": "response.completed"}]
        self.assertEqual(run_check("responses_stream_error", _Sse(ev), "m").status, UNSUPPORTED)

    def test_a_server_crash_stays_error(self):
        r = run_check("responses_stream_error", _Sse(error=ServerError(503, "busy")), "m")
        self.assertEqual(r.status, ERROR)

    def test_the_request_is_logged_without_the_filler(self):
        ev = [{"type": "error", "code": "x", "message": "too long"}]
        r = run_check("responses_stream_error", _Sse(ev), "m")
        self.assertLess(len(json.dumps(r.request)), 2000)


class PostSse(unittest.TestCase):
    """post_sse reads server sent events the way the SSE spec says."""

    def _read(self, body: bytes):
        c = LemonadeClient("http://unused")
        c._request = lambda *a, **k: io.BytesIO(body)
        return c.post_sse("/v1/responses", {})[0]

    def test_event_names_reset_at_each_blank_line(self):
        ev = self._read(b'event: a\ndata: {"x": 1}\n\ndata: {"x": 2}\n\n')
        self.assertEqual([(e["_event"], e["x"]) for e in ev], [("a", 1), (None, 2)])

    def test_multi_line_data_is_one_event_joined_by_newline(self):
        self.assertEqual(self._read(b"data: a\ndata: b\n\n"), [{"_raw": "a\nb", "_event": None}])

    def test_crlf_ends_each_event(self):
        ev = self._read(b'event: a\r\ndata: {"x": 1}\r\n\r\nevent: b\r\ndata: {"x": 2}\r\n\r\n')
        self.assertEqual([(e["_event"], e["x"]) for e in ev], [("a", 1), ("b", 2)])

    def test_crlf_comments_and_empty_data_are_skipped(self):
        ev = self._read(b': ping\r\n\r\ndata:\r\n\r\ndata: {"x": 1}\r\n\r\n')
        self.assertEqual(ev, [{"x": 1, "_event": None}])

    def test_a_non_json_line_is_kept_raw(self):
        self.assertEqual(self._read(b"data: [DONE]\n\n"), [{"_raw": "[DONE]", "_event": None}])

    def test_the_deadline_stops_an_endless_stream(self):
        c = LemonadeClient("http://unused")
        c.stream_deadline_s = -1
        c._request = lambda *a, **k: io.BytesIO(b'data: {"x": 1}\n\n')
        with self.assertRaises(TimeoutError):
            c.post_sse("/v1/responses", {})


if __name__ == "__main__":
    unittest.main()
