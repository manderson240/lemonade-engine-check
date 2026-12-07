"""The live web server binds 127.0.0.1, guards runs with a token, and runs checks."""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from enginecheck.fake_server import FakeEngine
from enginecheck.serve import EngineCheckServer, Handler, _State, _valid_host
from tests.test_mcp import CannedClient


class _ServerThread(threading.Thread):
    def __init__(self, client, out_dir, max_gb=8.0, port=0, goal="speed"):
        super().__init__(daemon=True)
        self.client = client
        self.out_dir = out_dir
        self.max_gb = max_gb
        self.port = port
        self.goal = goal
        self.server = None
        self.ready = threading.Event()

    def run(self):
        state = _State(self.client, "http://test", self.out_dir, self.max_gb, self.goal)
        self.server = EngineCheckServer(("127.0.0.1", self.port), Handler, state)
        self.port = self.server.server_address[1]
        self.ready.set()
        self.server.serve_forever()

    def shutdown(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()


def _request(url, host=None, method="GET", headers=None, data=None):
    req = urllib.request.Request(url, method=method, data=data, headers=headers or {})
    if host:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode("utf-8"), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8"), dict(e.headers)


class _SlowClient(CannedClient):
    """A client whose load() sleeps so a second POST can race the running check."""

    def __init__(self, *args, delay=0.5, **kwargs):
        super().__init__(*args, **kwargs)
        self.delay = delay
        self.loading = threading.Event()

    def load(self, model, **options):
        self.loading.set()
        time.sleep(self.delay)
        return {"status": "success"}


class Serve(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = self.tmp.name
        self.eng = FakeEngine(set()).__enter__()
        self.thread = _ServerThread(CannedClient(self.eng.url, timeout=10), self.out)
        self.thread.start()
        self.thread.ready.wait()
        self.base = f"http://127.0.0.1:{self.thread.port}"

    def tearDown(self):
        self.thread.shutdown()
        self.thread.join(timeout=2)
        self.eng.__exit__(None, None, None)
        self.tmp.cleanup()

    def _token(self, page):
        m = page.split('const token = "')[1].split('"')[0]
        return m

    def test_get_root_returns_plan_and_token(self):
        status, body, _ = _request(self.base + "/")
        self.assertEqual(status, 200)
        self.assertIn("Small-GGUF on llamacpp:vulkan", body)
        self.assertIn("Small-GGUF on llamacpp:cpu", body)
        self.assertIn("Npu-FLM on flm:npu", body)
        self.assertIn('const token = "', body)
        # The larger skipped model is named in the hint, in the singular.
        self.assertIn("1 downloaded model is larger than", body)

    def test_post_run_without_token_is_forbidden(self):
        status, _, _ = _request(self.base + "/run", method="POST")
        self.assertEqual(status, 403)

    def test_bad_host_is_rejected(self):
        status, _, _ = _request(self.base + "/", host="evil.com")
        self.assertEqual(status, 403)
        status, _, _ = _request(self.base + "/run", host="evil.com", method="POST")
        self.assertEqual(status, 403)

    def test_other_paths_are_404(self):
        for path in ("/foo", "/index.html", "/../README.md"):
            status, _, _ = _request(self.base + path)
            self.assertEqual(status, 404, path)

    def test_run_with_token_finishes_and_writes_report(self):
        _, body, _ = _request(self.base + "/")
        token = self._token(body)
        status, _, _ = _request(
            self.base + "/run",
            method="POST",
            headers={"X-EngineCheck-Token": token},
        )
        self.assertEqual(status, 202)
        for _ in range(50):
            time.sleep(0.1)
            status, body, _ = _request(self.base + "/status")
            data = json.loads(body)
            if data["done"]:
                break
        self.assertTrue(data["done"])
        self.assertTrue(data["rows"])
        self.assertTrue((Path(self.out) / "verdicts.json").exists())
        self.assertTrue((Path(self.out) / "report.html").exists())
        # GET /report serves the report.
        status, report, _ = _request(self.base + "/report")
        self.assertEqual(status, 200)
        self.assertIn("What to use", report)

    def test_second_post_while_running_is_conflict(self):
        slow = _SlowClient(self.eng.url, timeout=10, delay=0.3)
        thread = _ServerThread(slow, self.out)
        thread.start()
        thread.ready.wait()
        base = f"http://127.0.0.1:{thread.port}"
        try:
            _, body, _ = _request(base + "/")
            token = self._token(body)
            status, _, _ = _request(
                base + "/run",
                method="POST",
                headers={"X-EngineCheck-Token": token},
            )
            self.assertEqual(status, 202)
            slow.loading.wait(timeout=5)
            status, _, _ = _request(
                base + "/run",
                method="POST",
                headers={"X-EngineCheck-Token": token},
            )
            self.assertEqual(status, 409)
            # Wait for the first run to finish so no daemon thread leaks into later tests.
            for _ in range(50):
                time.sleep(0.1)
                status, body, _ = _request(base + "/status")
                if json.loads(body)["done"]:
                    break
            self.assertTrue(json.loads(body)["done"])
        finally:
            thread.shutdown()
            thread.join(timeout=2)

    def _post(self, token, host=None):
        return _request(
            self.base + "/run", host=host, method="POST", headers={"X-EngineCheck-Token": token}
        )[0]

    def _wait_done(self):
        for _ in range(50):
            time.sleep(0.1)
            data = json.loads(_request(self.base + "/status")[1])
            if data["done"]:
                return data
        self.fail("run did not finish")

    def test_wrong_or_non_ascii_token_is_forbidden(self):
        token = self._token(_request(self.base + "/")[1])
        self.assertEqual(self._post(token[:-1] + ("A" if token[-1] != "A" else "B")), 403)
        self.assertEqual(self._post("\xe9"), 403)  # used to crash the handler

    def test_bad_host_with_a_valid_token_is_rejected(self):
        token = self._token(_request(self.base + "/")[1])
        self.assertEqual(self._post(token, host="evil.com"), 403)

    def test_second_run_replaces_rows_instead_of_adding(self):
        token = self._token(_request(self.base + "/")[1])
        self.assertEqual(self._post(token), 202)
        first = len(self._wait_done()["rows"])
        self.assertEqual(self._post(token), 202)
        self.assertEqual(len(self._wait_done()["rows"]), first)

    def test_an_idle_connection_does_not_block_the_page(self):
        import socket

        idle = socket.create_connection(("127.0.0.1", self.thread.port))
        try:
            started = time.time()
            status, _, _ = _request(self.base + "/status")
            self.assertEqual(status, 200)
            self.assertLess(time.time() - started, 3)
        finally:
            idle.close()


class Unit(unittest.TestCase):
    def test_valid_host_requires_exact_address(self):
        self.assertTrue(_valid_host("127.0.0.1:1234", 1234))
        self.assertTrue(_valid_host("localhost:1234", 1234))
        self.assertFalse(_valid_host("127.0.0.1", 1234))
        self.assertFalse(_valid_host("localhost", 1234))
        self.assertFalse(_valid_host("example.com:1234", 1234))


class StaleRows(unittest.TestCase):
    """Rows from an earlier run or process are never shown as this run's progress."""

    def _state(self, d):
        return _State(None, "http://test", Path(d), 8.0, "speed")

    def _write(self, path, check, age_s=0.0):
        row = {"model": "M", "target": "t", "check": check, "status": "PASS"}
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        if age_s:
            import os

            t = time.time() - age_s
            os.utime(path, (t, t))

    def test_old_file_is_ignored_until_the_run_writes(self):
        d = tempfile.mkdtemp()
        state = self._state(d)
        self._write(state.results_file, "old_check", age_s=60)
        state.refresh_rows()
        self.assertEqual(state.rows, [], "a fresh process showed an earlier process's rows")
        state.run_started = time.time()
        state.refresh_rows()
        self.assertEqual(state.rows, [], "a new run showed the previous run's rows")
        state.results_file.write_text("", encoding="utf-8")  # check() truncates, then appends
        self._write(state.results_file, "new_check")
        state.refresh_rows()
        self.assertEqual([r["check"] for r in state.rows], ["new_check"])

    def test_a_half_written_row_is_read_once_it_is_complete(self):
        d = tempfile.mkdtemp()
        state = self._state(d)
        state.run_started = time.time() - 1
        row2 = json.dumps(
            {"model": "M\u00e9", "target": "t", "check": "c2", "status": "PASS"}, ensure_ascii=False
        )
        cut = row2.encode().index("\u00e9".encode()) + 1  # inside the two byte character
        with state.results_file.open("wb") as f:
            f.write(json.dumps({"check": "c1"}).encode() + b"\n" + row2.encode()[:cut])
        state.refresh_rows()
        self.assertEqual([r["check"] for r in state.rows], ["c1"])
        with state.results_file.open("ab") as f:
            f.write(row2.encode()[cut:] + b"\n")
        state.refresh_rows()
        self.assertEqual([r["check"] for r in state.rows], ["c1", "c2"])


if __name__ == "__main__":
    unittest.main()
