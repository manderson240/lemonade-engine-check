"""A live local web page for enginecheck: plan, run, and watch results.

    enginecheck serve [--port 8765] [--server URL] [--out-dir DIR] [--max-gb N]

Standard library only. Serves one page with vanilla JS that polls status and
shows the report when the run finishes. Binds 127.0.0.1 only and checks the
Host header.
"""

from __future__ import annotations

import argparse
import hmac
import html
import io
import json
import secrets
import sys
import threading
import time
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .client import LemonadeClient, default_server
from .discover import plan
from .report_css import CSS as _CSS
from .serve_page import PAGE_HTML as _PAGE_HTML

_TOKEN_LEN = 32


def _random_token() -> str:
    return secrets.token_urlsafe(_TOKEN_LEN)


def _valid_host(host: str, port: int) -> bool:
    return host in {f"127.0.0.1:{port}", f"localhost:{port}"}


class _ThreadCapture:
    """A stream that captures writes from one thread and forwards all others."""

    def __init__(self, real, capture):
        self.real = real
        self.capture = capture
        self._tid = threading.current_thread().ident

    def write(self, s):
        if threading.current_thread().ident == self._tid:
            return self.capture.write(s)
        return self.real.write(s)

    def flush(self):
        if threading.current_thread().ident == self._tid:
            return self.capture.flush()
        return self.real.flush()

    def isatty(self):
        return self.real.isatty()

    @property
    def encoding(self):
        return getattr(self.real, "encoding", None)


class _State:
    def __init__(
        self,
        client: LemonadeClient,
        server_url: str,
        out_dir: str,
        max_gb: float,
        goal: str,
    ):
        self.client = client
        self.server_url = server_url
        self.out_dir = Path(out_dir)
        self.max_gb = max_gb
        self.goal = goal
        self.token = _random_token()
        self.lock = threading.Lock()
        self.running = False
        self.done = False
        self.error = ""
        self.rows: list[dict] = []
        self.results_file = self.out_dir / "results.jsonl"
        self.report_file = self.out_dir / "report.html"
        self._last_size = 0
        # Wall clock time of the last POST /run. A results file older than this belongs to an
        # earlier run or an earlier process, so it is not shown as this run's progress.
        self.run_started: float | None = None

    def refresh_rows(self) -> None:
        if not self.results_file.exists() or self.run_started is None:
            self._last_size = 0
            return
        st = self.results_file.stat()
        if st.st_mtime < self.run_started:
            return
        size = st.st_size
        if size < self._last_size:
            self.rows = []
            self._last_size = 0
        if size <= self._last_size:
            return
        with self.results_file.open("rb") as f:
            f.seek(self._last_size)
            data = f.read(size - self._last_size)
        # A row still being written has no newline yet: leave it for the next refresh.
        done = data.rfind(b"\n") + 1
        for raw in data[:done].splitlines():
            try:
                row = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(row, dict):
                self.rows.append(row)
        self._last_size += done


class Handler(BaseHTTPRequestHandler):
    timeout = 10  # seconds a connection may sit idle

    def log_message(self, format: str, *args) -> None:  # noqa: ARG002
        return  # quiet: check output is captured, not mixed with the server log

    def _send(self, code: int, body: bytes, content_type: str = "text/html; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj).encode(), "application/json; charset=utf-8")

    def _host_ok(self) -> bool:
        return _valid_host(self.headers.get("Host", ""), self.server.server_address[1])

    def do_GET(self) -> None:
        if not self._host_ok():
            self.send_error(403)
            return
        if self.path == "/":
            self._index()
        elif self.path == "/status":
            self._status()
        elif self.path == "/report":
            self._report()
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        if not self._host_ok():
            self.send_error(403)
            return
        if self.path == "/run":
            self._run()
        else:
            self.send_error(404)

    def _index(self) -> None:
        state = self.server.state
        try:
            version = state.client.health().get("version", "?")
            models = state.client.models()
            info = state.client.get_json("/api/v1/system-info")
        except Exception as exc:
            body = (
                "<!doctype html><html><body><h1>enginecheck serve</h1>"
                f"<p>Could not reach Lemonade: {html.escape(str(exc))}</p></body></html>"
            ).encode()
            self._send(200, body)
            return
        targets, skipped = plan(models, info, state.max_gb, None)
        on_disk = [s for s in skipped if s["reason"] != "not downloaded"]
        big = [s for s in on_disk if "above --max-gb" in s["reason"]]
        hint = ""
        if big:
            top = max(float(s["reason"].split(" GB")[0]) for s in big)
            n = len(big)
            hint = (
                f"{n} downloaded {'model is' if n == 1 else 'models are'} larger than "
                f"--max-gb {state.max_gb:g} (up to {top:g} GB) and not in this plan. "
                f"Start serve with --max-gb {top:g} to check {'it' if n == 1 else 'them'} too."
            )
        pairs_html = "".join(
            f"<li>{html.escape(t['model'])} on {html.escape(t['label'])}</li>" for t in targets
        )
        goal_speed = " selected" if state.goal == "speed" else ""
        goal_capability = " selected" if state.goal == "capability" else ""
        page = (
            _PAGE_HTML.replace("{{SERVER}}", html.escape(state.server_url))
            .replace("{{VERSION}}", html.escape(str(version)))
            .replace("{{PAIRS}}", pairs_html)
            .replace("{{COUNT}}", str(len(targets)))
            .replace("{{HINT}}", html.escape(hint))
            .replace("{{GOAL_SPEED}}", goal_speed)
            .replace("{{GOAL_CAPABILITY}}", goal_capability)
            .replace("{{TOKEN}}", state.token)
            .replace("{{CSS}}", _CSS)
        )
        self._send(200, page.encode())

    def _status(self) -> None:
        state = self.server.state
        with state.lock:
            state.refresh_rows()
            payload = {
                "running": state.running,
                "done": state.done,
                "rows": [
                    {
                        "model": r.get("model", ""),
                        "target": r.get("target", ""),
                        "check": r.get("check", ""),
                        "status": r.get("status", ""),
                    }
                    for r in state.rows
                ],
                "error": state.error,
            }
        self._json(200, payload)

    def _report(self) -> None:
        report = self.server.state.report_file
        if not report.exists():
            self.send_error(404)
            return
        self._send(200, report.read_bytes(), "text/html; charset=utf-8")

    def _run(self) -> None:
        state = self.server.state
        token = self.headers.get("X-EngineCheck-Token", "")
        if not hmac.compare_digest(token.encode("utf-8", "surrogateescape"), state.token.encode()):
            self.send_error(403)
            return
        goal = self.headers.get("X-EngineCheck-Goal", state.goal)
        if goal not in ("speed", "capability"):
            goal = state.goal
        with state.lock:
            if state.running:
                self.send_error(409)
                return
            state.goal = goal
            state.running = True
            state.done = False
            state.error = ""
            state.rows = []
            state._last_size = 0
            state.run_started = time.time()
        threading.Thread(target=_background_check, args=(state,), daemon=True).start()
        self._json(202, {"ok": True})


def _background_check(state: _State) -> None:
    args = argparse.Namespace(
        run=True,
        json=True,
        models="",
        max_gb=state.max_gb,
        full=False,
        repeats=1,
        verbose=False,
        out_dir=str(state.out_dir),
        goal=state.goal,
    )
    out = io.StringIO()
    err = io.StringIO()
    old_out, old_err = sys.stdout, sys.stderr
    try:
        from .cli import check  # inside the try, so a failed import still ends the run

        sys.stdout = _ThreadCapture(old_out, out)
        sys.stderr = _ThreadCapture(old_err, err)
        code = check(args, state.client)
        if code != 0:
            state.error = err.getvalue().strip() or out.getvalue().strip() or f"exit {code}"
    except Exception as exc:
        state.error = f"{type(exc).__name__}: {exc}"
    finally:
        sys.stdout, sys.stderr = old_out, old_err
        with state.lock:
            state.running = False
            state.done = True
            state.refresh_rows()


class EngineCheckServer(ThreadingHTTPServer):
    # One thread per connection, so an idle socket (a browser preconnect) cannot block the page.
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        handler: type[BaseHTTPRequestHandler],
        state: _State,
    ):
        super().__init__(address, handler)
        self.state = state


def serve(
    client: LemonadeClient,
    server_url: str,
    out_dir: str,
    max_gb: float,
    port: int,
    goal: str = "speed",
) -> None:
    state = _State(client, server_url, out_dir, max_gb, goal)
    server = EngineCheckServer(("127.0.0.1", port), Handler, state)
    with suppress(KeyboardInterrupt):
        server.serve_forever()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="enginecheck serve",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "--port",
        type=int,
        default=8765,
        help="port to listen on (default: %(default)s)",
    )
    ap.add_argument(
        "--server",
        default=default_server(),
        help="Lemonade address (default: %(default)s)",
    )
    ap.add_argument(
        "--out-dir",
        default="enginecheck-out",
        help="where results and reports go (default: %(default)s)",
    )
    ap.add_argument(
        "--max-gb",
        type=float,
        default=8.0,
        help="skip models larger than this many GB (default: %(default)s)",
    )
    ap.add_argument(
        "--goal",
        default="speed",
        choices=["speed", "capability"],
        help="optimization goal (default: %(default)s)",
    )
    args = ap.parse_args(argv)
    client = LemonadeClient(args.server)
    serve(client, args.server, args.out_dir, args.max_gb, args.port, args.goal)


if __name__ == "__main__":
    main()
