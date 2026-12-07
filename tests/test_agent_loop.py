"""The agent loop must feed guard and test failures back as a tool error streak,
escalate through the router's metadata, and stop using the cloud when its budget is spent."""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from agent.loop import MALFORMED_FEEDBACK, Agent
from enginecheck.client import LemonadeClient

SENTINEL = "HIDDEN-SENTINEL-7f3a"
TASK = {
    "id": "add",
    "prompt": "Write add(a, b).",
    "visible_tests": "import unittest\nfrom solution import add\nclass T(unittest.TestCase):\n    def test(self):\n        self.assertEqual(add(2, 3), 5)\n",
    "hidden_tests": "import unittest\nfrom solution import add\nclass H(unittest.TestCase):\n    def test(self):\n"
    f"        self.assertEqual(add(-1, 1), 0, '{SENTINEL}')\n        self.assertEqual(add(2, 3), 5, '{SENTINEL}')\n",
}
SUBMISSIONS = [
    "import os\ndef add(a, b):\n    return a + b\n",  # guard must block (small local)
    "def add(a, b):\n    return a - b\n",  # tests fail (local step model)
    "def add(a, b):\n    return 0\n",  # tests fail again (local step model)
    "def add(a, b):\n    return a + b\n",  # passes (cloud, streak 3)
]


MALFORMED = object()  # scripted turn: the server rejects the model's tool call JSON
BADJSON = object()  # scripted turn: the server returns a tool call whose arguments are cut off


def _is_json(s):
    try:
        json.loads(s or "{}")
        return True
    except json.JSONDecodeError:
        return False


class FakeRouter:
    """Scripted chat server that applies an escalation rule like the compiled fleet."""

    def __init__(self, submissions):
        self.submissions = list(submissions)
        self.seen_metadata = []
        self.bodies = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                # GAIA's client reads the model catalog before a chat call, as on real Lemonade.
                data = json.dumps(
                    {
                        "object": "list",
                        "data": [
                            {"id": "user.Fleet", "recipe": "collection.router", "downloaded": True}
                        ],
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                outer.bodies.append(raw.decode())
                body = json.loads(raw)
                md = body.get("metadata") or {}
                outer.seen_metadata.append(md)
                replayed = [
                    c["function"]["arguments"]
                    for m in body.get("messages", [])
                    for c in (m.get("tool_calls") or [])
                ]
                if any(not _is_json(a) for a in replayed):
                    # llama-server parses tool call arguments in the history and 500s on bad JSON.
                    err = json.dumps(
                        {
                            "error": {
                                "code": 500,
                                "message": "Failed to parse tool call "
                                "arguments as JSON: unterminated string",
                            }
                        }
                    ).encode()
                    self.send_response(500)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(err)))
                    self.end_headers()
                    self.wfile.write(err)
                    return
                if (
                    outer.submissions
                    and outer.submissions[0] == MALFORMED
                    and not body.get("response_format")
                ):
                    outer.submissions.pop(0)
                    # What llama-server answers when the model's tool call arguments are not JSON.
                    err = json.dumps(
                        {
                            "error": {
                                "code": 500,
                                "message": "Failed to parse tool call "
                                "arguments as JSON: missing closing quote",
                            }
                        }
                    ).encode()
                    self.send_response(500)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(err)))
                    self.end_headers()
                    self.wfile.write(err)
                    return
                # Same shape as the compiled fleet: string buckets matched with equals.
                streak = md.get("tool_error_streak", "0")
                assert isinstance(streak, str) and streak in ("0", "1", "2", "3"), streak
                private = md.get("consent") == "denied"
                if streak != "0" and private:
                    rule, to = "private-step", "user.step-local"
                elif private:
                    rule, to = "private", "user.small-local"
                elif streak == "3":
                    rule, to = "escalate", "ollama.big:cloud"
                elif streak != "0":
                    rule, to = "local-step", "user.step-local"
                else:
                    rule, to = "tools", "user.small-local"
                route = {"matched_rule": rule, "route_to": to}
                if body.get("response_format"):
                    msg = {
                        "role": "assistant",
                        "content": json.dumps({"task": "add", "solved": True, "summary": "ok"}),
                    }
                else:
                    code = outer.submissions.pop(0) if outer.submissions else SUBMISSIONS[-1]
                    args = (
                        '{"code": "def add(a, b' if code is BADJSON else json.dumps({"code": code})
                    )
                    msg = (
                        {"role": "assistant", "content": "I would write add."}
                        if code is None
                        else {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "c1",
                                    "type": "function",
                                    "function": {"name": "submit_code", "arguments": args},
                                }
                            ],
                        }
                    )
                data = json.dumps(
                    {
                        "choices": [{"index": 0, "message": msg, "finish_reason": "stop"}],
                        "x_lemonade_route": route,
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def _solve(submissions, max_cloud_calls=2, with_bodies=False, report=True, repair_replay=False):
    fake = FakeRouter(submissions)
    steps = []
    with fake as url:
        agent = Agent(
            LemonadeClient(url, timeout=10),
            "user.Fleet",
            None,
            max_steps=6,
            max_cloud_calls=max_cloud_calls,
            report=report,
            repair_replay=repair_replay,
        )
        run = agent.solve(TASK, steps.append)
    if with_bodies:
        return run, steps, fake.seen_metadata, fake.bodies
    return run, steps, fake.seen_metadata


class AgentLoop(unittest.TestCase):
    def test_guard_blocks_then_climbs_local_then_cloud(self):
        run, steps, seen = _solve(SUBMISSIONS)
        outcomes = [s.outcome for s in steps]
        self.assertEqual(
            outcomes[:4], ["guard_blocked", "tests_failed", "tests_failed", "tests_passed"]
        )
        self.assertEqual(
            [s.route_to for s in steps[:4]],
            ["user.small-local", "user.step-local", "user.step-local", "ollama.big:cloud"],
        )
        self.assertTrue(run.solved)
        self.assertEqual(run.guard_blocks, 1)
        self.assertEqual(run.report["solved"], True)
        self.assertEqual([m["tool_error_streak"] for m in seen[:4]], ["0", "1", "2", "3"])

    def test_cloud_budget_forces_consent_denied(self):
        bad = ["def add(a, b):\n    return 0\n"] * 6
        run, steps, seen = _solve(bad, max_cloud_calls=1)
        self.assertFalse(run.solved)
        self.assertEqual(run.cloud_calls, 1)
        self.assertTrue(any(m.get("consent") == "denied" for m in seen))
        # Budget spent: no more cloud, but failures still climb to the local step model.
        cloud_at = next(i for i, s in enumerate(steps) if s.route_to == "ollama.big:cloud")
        after = [s for s in steps[cloud_at + 1 :] if s.outcome.startswith("tests")]
        self.assertTrue(after)
        self.assertTrue(all(s.route_to == "user.step-local" for s in after))

    def test_hidden_tests_never_reach_the_model(self):
        # Every submission fails the hidden tests (add(-1, 1) != 0) but passes visible ones
        # only on the last try; the hidden assertion text must never be sent to the router.
        subs = ["def add(a, b):\n    return 5\n"] * 6
        run, steps, _, bodies = _solve(subs, with_bodies=True)
        self.assertTrue(bodies)
        self.assertFalse(any(SENTINEL in b for b in bodies))
        self.assertFalse(run.solved)  # hidden grading catches the constant answer
        self.assertFalse(run.first_solved)

    def test_first_and_final_submissions_are_graded_separately(self):
        run, _, _ = _solve(SUBMISSIONS[1:])
        self.assertFalse(run.first_solved)  # first turn was a - b
        self.assertTrue(run.solved)

    def test_pass_at_1_is_the_first_turn_even_when_the_guard_blocks_it(self):
        # pass@1 measures the model, not the harness: the blocked first turn is what is
        # graded (without the guard, as EvalPlus does), never a later retry.
        run, _, _ = _solve(SUBMISSIONS)
        self.assertEqual(run.first_code, SUBMISSIONS[0])
        self.assertNotEqual(run.first_code, run.final_code)
        self.assertTrue(run.first_solved)  # `import os` plus a correct add

        wrong_then_blocked = ["import os\ndef add(a, b):\n    return 0\n"] + SUBMISSIONS[3:]
        run, _, _ = _solve(wrong_then_blocked)
        self.assertEqual(run.first_code, wrong_then_blocked[0])
        self.assertFalse(run.first_solved)
        self.assertTrue(run.solved)

    def test_no_code_on_the_first_turn_scores_empty(self):
        run, steps, _ = _solve([None] + SUBMISSIONS[3:])
        self.assertEqual(steps[0].outcome, "no_tool_call")
        self.assertEqual(run.first_code, "")
        self.assertFalse(run.first_solved)
        self.assertTrue(run.solved)

    def test_malformed_tool_call_is_the_models_failure_and_it_is_told(self):
        run, steps, _, bodies = _solve([MALFORMED] + SUBMISSIONS[3:], with_bodies=True)
        self.assertEqual(steps[0].outcome, "malformed_tool_call")
        self.assertEqual(run.first_code, "")  # pass@1: no usable code on the first turn
        self.assertFalse(run.first_solved)
        self.assertIn(MALFORMED_FEEDBACK, bodies[1])  # the retry carries the explanation
        self.assertTrue(run.solved)

    def test_cut_off_tool_call_poisons_the_task_unless_repaired(self):
        # Pre-registered behaviour (HumanEval/130): the bad call is replayed and every later
        # request in the task is rejected by the server.
        run, steps, _ = _solve([BADJSON] + SUBMISSIONS[3:])
        self.assertEqual(steps[0].outcome, "bad_args")
        loop = [s.outcome for s in steps if not s.outcome.startswith("report")]
        self.assertEqual(set(loop[1:]), {"malformed_tool_call"})
        self.assertFalse(run.solved)
        run, steps, _ = _solve([BADJSON] + SUBMISSIONS[3:], repair_replay=True)
        loop = [s.outcome for s in steps if not s.outcome.startswith("report")]
        self.assertEqual(loop, ["bad_args", "tests_passed"])
        self.assertTrue(run.solved)

    def test_thinking_is_pinned_and_report_can_be_skipped(self):
        run, _, _, bodies = _solve(SUBMISSIONS[3:], with_bodies=True, report=False)
        sent = [json.loads(b) for b in bodies]
        self.assertTrue(sent)
        self.assertTrue(all(b.get("enable_thinking") is False for b in sent))
        self.assertFalse(any(b.get("response_format") for b in sent))
        self.assertIsNone(run.report)


class GaiaTransportLoop(unittest.TestCase):
    """The same ladder, with AMD's GAIA SDK LemonadeClient as the transport."""

    def setUp(self):
        try:
            import gaia.llm.lemonade_client  # noqa: F401
        except ImportError:
            self.skipTest("amd-gaia not installed (uv sync --extra agent)")

    def test_metadata_and_route_survive_the_gaia_client(self):
        from agent.transport import GaiaTransport

        fake = FakeRouter(SUBMISSIONS)
        steps = []
        with fake as url:
            agent = Agent(GaiaTransport(url, timeout=10), "user.Fleet", None, max_steps=6)
            run = agent.solve(TASK, steps.append)
        self.assertEqual(
            [m["tool_error_streak"] for m in fake.seen_metadata[:4]], ["0", "1", "2", "3"]
        )
        self.assertEqual(steps[3].route_to, "ollama.big:cloud")
        self.assertTrue(run.solved)


if __name__ == "__main__":
    unittest.main()
