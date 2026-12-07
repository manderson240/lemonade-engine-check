"""MCP server: lets a coding agent ask which local engine passed which checks on this machine.

    enginecheck mcp                         # stdio, for Claude Code, Cursor, Codex, GAIA, ...
    claude mcp add enginecheck -- uvx --from git+https://github.com/manderson240/lemonade-engine-check enginecheck mcp

Standard library only. Newline-delimited JSON-RPC on stdin/stdout; all progress goes to stderr.
Supports the initialize handshake (2025-11-25 and earlier) and server/discover (2026-07-28).
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path

from .client import LemonadeClient, ServerError, default_server
from .discover import plan

# An engine_check on more pairs than this returns the plan instead, unless confirm_pairs
# equals the count: a broad filter such as "qwen" matched 26 pairs and held the server for minutes.
MAX_PAIRS = 6
STALE_HOURS = 24
# Engine backend to device, as Lemonade reported it in our runs (results/*.jsonl "device").
DEVICE = {"cpu": "cpu", "npu": "npu", "vulkan": "gpu", "rocm": "gpu", "hrx": "gpu"}
VERSIONS = ["2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26"]
INFO = {"name": "enginecheck", "version": "0.1.0"}
_FILTER = {
    "models": {
        "type": "string",
        "description": 'comma separated parts of model ids, case insensitive, e.g. "qwen3-0.6b,gemma"',
    },
    "max_gb": {"type": "number", "description": "skip larger models (default 8)"},
}
TOOLS = [
    {
        "name": "engine_plan",
        "description": "List the downloaded chat models and installed Lemonade engines that "
        "could be checked on this machine, as model and engine pairs with size_gb and device, plus "
        "the downloaded models skipped and why. Loads nothing. Use it to size an engine_check. "
        "Each pair costs its load time plus the checks. In our runs a small model on a GPU took "
        "under a minute per pair, and one check of an 8B model on CPU took over a minute.",
        "inputSchema": {"type": "object", "properties": _FILTER},
    },
    {
        "name": "engine_check",
        "description": "Load each matching model on each installed engine, run the agent "
        "checks (plain and streamed chat, tool calls, streamed tool calls, a tool round trip, "
        "JSON, JSON schema, stop sequences, max tokens and usage, a system message after the first "
        "turn, and a tool call through /v1/responses and through /v1/messages, whole and streamed), "
        "and return the verdicts plus which model and engine to use for each kind of request "
        "(tools, json, chat; a kind is passed only when all its checks pass). Each check's value "
        "is a list with one status per repeat, and failed checks have their reason in problems. "
        "Loading may unload other models on the server, so name the models to check. "
        "Each pick has base_url, the OpenAI model id and the Lemonade load request that puts "
        "the model on that engine; with goal speed (the default) it is the smallest model that passed, "
        "with goal capability the largest one, and largest_passing is "
        'the largest ("same" when they match), usually the better choice for coding. A kind whose '
        "pick is the same as an earlier kind's says same_as. Blocks until done. Each pair costs "
        "its load time plus the checks. In our runs a small model on a GPU took under a minute "
        "per pair, and one check of an 8B model on CPU took over a minute. When more than "
        f"{MAX_PAIRS} pairs match, it returns the plan and runs nothing, unless confirm_pairs "
        "equals the number of matched pairs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                **_FILTER,
                "full": {
                    "type": "boolean",
                    "description": "also run the 2 long context checks, the 21 tool harness "
                    "request and the streamed Responses error check (about 7k, 20k, 20k and 40k "
                    "prompt tokens); slower (default false)",
                },
                "repeats": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 5,
                    "description": "run each check this many times (default 1)",
                },
                "goal": {
                    "type": "string",
                    "enum": ["speed", "capability"],
                    "description": "optimization goal: speed (smallest passing) or "
                    "capability (largest passing model) (default speed)",
                },
                "confirm_pairs": {
                    "type": "integer",
                    "description": "the number of matched "
                    f"pairs, required to run more than {MAX_PAIRS} pairs at once",
                },
            },
            "required": ["models"],
        },
    },
    {
        "name": "engine_verdicts",
        "description": "Call this first to answer which local model and engine to use. Returns "
        "the last saved verdicts without loading anything: for each kind (tools, json, chat) the "
        "model, engine, base_url, the load request (send it once first) and why it was picked. "
        "It reads the newest verdicts.json from this server's folder and from ./enginecheck-out, "
        "where the enginecheck check command writes, and path says which. stale is true when the "
        "check is more than 24 hours old, or the Lemonade version or the downloaded models "
        "changed since, and stale_reasons says which. If stale, or if there are none, use "
        "engine_plan and then engine_check. The checks test server behaviour, not answer quality. Each kind has the "
        "pick for the saved goal (see goal: speed is the smallest model that passed, capability the "
        "largest) and largest_passing; for coding work prefer largest_passing.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "detail": {
                    "type": "boolean",
                    "description": "also return every check's status per "
                    "model and engine (large; default false: only the picks, failures and "
                    "freshness)",
                },
            },
        },
    },
]


class Server:
    def __init__(self, client: LemonadeClient, out_dir: str):
        self.client, self.out_dir = client, out_dir

    def call(self, name: str, a: dict) -> str:
        from .cli import check

        if name == "engine_verdicts":
            found = self._newest_verdicts()
            if not found:
                return (
                    "No verdicts yet in "
                    + " or ".join(str(d) for d in self._places())
                    + ". Use engine_plan, then engine_check with the models to check."
                )
            p, v, when = found
            v["path"] = str(p)
            v["matches_this_server"] = v.get("server", "").rstrip("/") == self.client.base
            v["age_hours"] = round((time.time() - when) / 3600, 1)
            self._staleness(v)
            if not a.get("detail"):
                v["targets"] = [
                    {k: t[k] for k in ("model", "engine", "load_error", "problems") if t.get(k)}
                    for t in v.get("targets", [])
                    if not t.get("all_passed")
                ]
                v["targets_note"] = "only pairs that failed something, pass detail=true for all"
            return json.dumps(compact(v), indent=1)
        if name == "engine_plan":
            include = [s for s in a.get("models", "").split(",") if s] or None
            models = self.client.models()
            targets, skipped = plan(
                models,
                self.client.get_json("/api/v1/system-info"),
                float(a.get("max_gb", 8.0)),
                include,
            )
            on_disk = [s for s in skipped if s["reason"] != "not downloaded"]
            return json.dumps({"pairs": pairs(targets, models), "skipped": on_disk}, indent=1)
        if name == "engine_check":
            if str(a.get("goal", "speed")) not in ("speed", "capability"):
                return "goal must be speed or capability. Nothing was loaded."
            if not [s for s in str(a.get("models", "")).split(",") if s.strip()]:
                raise ValueError("name at least one model: loading every model would unload others")
            args = argparse.Namespace(
                run=True,
                models=str(a["models"]),
                max_gb=float(a.get("max_gb", 8.0)),
                full=bool(a.get("full", False)),
                repeats=max(1, min(5, int(a.get("repeats", 1)))),
                goal=str(a.get("goal", "speed")),
                json=True,
                verbose=False,
                out_dir=self.out_dir,
            )
            models = self.client.models()
            info = self.client.get_json("/api/v1/system-info")
            # The same plan check() runs, so the count the agent confirms is the count loaded.
            targets, _ = plan(models, info, args.max_gb, [s for s in args.models.split(",") if s])
            try:
                confirmed = int(a.get("confirm_pairs"))
            except (TypeError, ValueError):
                confirmed = None
            if len(targets) > MAX_PAIRS and confirmed != len(targets):
                return json.dumps(
                    {
                        "ran": False,
                        "message": f"Nothing was loaded. models matches {len(targets)} model and "
                        f"engine pairs, more than {MAX_PAIRS}. Each pair loads a model, which may "
                        "unload others, and holds the server until its checks finish. Name fewer "
                        f"models, or call engine_check again with confirm_pairs={len(targets)} "
                        "to check them all.",
                        "pairs": pairs(targets, models),
                    },
                    indent=1,
                )
            buf = io.StringIO()
            with redirect_stdout(buf):  # stdout is the protocol channel
                code = check(args, self.client, models, info)
            if code != 0:
                raise ValueError(
                    f"nothing was checked: {buf.getvalue().strip() or 'no model matched'}"
                )
            return json.dumps(compact(json.loads(buf.getvalue())), indent=1)
        raise KeyError(name)

    def _places(self) -> list[Path]:
        return sorted({Path(self.out_dir).resolve(), (Path.cwd() / "enginecheck-out").resolve()})

    def _newest_verdicts(self):
        """The newest verdicts.json from this server's folder or ./enginecheck-out, where a
        person's `enginecheck check --run` writes, as (path, verdicts, checked_at time)."""
        best = None
        for d in self._places():
            p = d / "verdicts.json"
            try:
                v = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            try:  # checked_at is the checking machine's local time
                when = time.mktime(time.strptime(v["checked_at"], "%Y-%m-%dT%H:%M:%S"))
            except (KeyError, TypeError, ValueError):
                when = p.stat().st_mtime
            if best is None or when > best[2]:
                best = (p, v, when)
        return best

    def _staleness(self, v: dict) -> None:
        """Mark verdicts stale when old, or when the server's version or models changed since."""
        reasons, not_compared = [], []
        if v["age_hours"] > STALE_HOURS:
            reasons.append(f"checked {v['age_hours']} hours ago, more than {STALE_HOURS} hours")
        then = [x.strip() for x in (v.get("lemonade_version") or "").split(",") if x.strip()]
        try:
            now = self.client.health().get("version")
        except (OSError, ServerError):
            now = None
            not_compared.append("Lemonade version, the server did not answer")
        else:
            if now and then and now not in then:
                reasons.append(f"checked on Lemonade {', '.join(then)}, the server now runs {now}")
            elif not (now and then):
                not_compared.append("Lemonade version, not reported")
        if "downloaded_models" not in v:
            not_compared.append("downloaded models, not recorded by the run that wrote this file")
        else:
            try:
                ids = {m.get("id") for m in self.client.models() if m.get("downloaded")}
            except (OSError, ServerError):
                not_compared.append("downloaded models, the server did not answer")
            else:
                added = sorted(ids - set(v["downloaded_models"]))
                removed = sorted(set(v["downloaded_models"]) - ids)
                if added or removed:
                    reasons.append(
                        "the downloaded models changed since"
                        + (f", added {', '.join(added[:10])}" if added else "")
                        + (f", removed {', '.join(removed[:10])}" if removed else "")
                    )
        if not v.get("matches_this_server", True):
            reasons.append(
                f"checked on {v.get('server')}, this MCP server talks to {self.client.base}"
            )
        if len([n for n in not_compared if "did not answer" in n]) == 2:
            reasons.append("the server did not answer, so these verdicts could not be confirmed")
        v["stale"], v["stale_reasons"], v["not_compared"] = bool(reasons), reasons, not_compared

    def handle(self, msg) -> dict | None:
        if not isinstance(msg, dict):
            return _error(None, -32600, "invalid request: expected one JSON object per line")
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None or method is None:  # notifications and client responses need no answer
            return None
        if not isinstance(params, dict):
            return _error(mid, -32602, "params must be an object")
        # 2026-07-28: every request names its protocol version in _meta (no handshake).
        meta = params.get("_meta")
        meta = meta if isinstance(meta, dict) else {}
        version = meta.get("io.modelcontextprotocol/protocolVersion")
        if version is not None and version not in VERSIONS:
            err = _error(mid, -32022, "Unsupported protocol version")
            err["error"]["data"] = {"supported": VERSIONS, "requested": version}
            return err
        if version == VERSIONS[0] and "io.modelcontextprotocol/clientCapabilities" not in meta:
            return _error(mid, -32602, "_meta needs io.modelcontextprotocol/clientCapabilities")
        if method == "initialize":
            asked = params.get("protocolVersion")
            result = {
                "protocolVersion": asked if asked in VERSIONS else VERSIONS[1],
                "capabilities": {"tools": {}},
                "serverInfo": INFO,
            }
        elif method == "server/discover":
            result = {
                "supportedVersions": VERSIONS,
                "capabilities": {"tools": {}},
                "serverInfo": INFO,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            # The tool list never changes while the server runs, and holds nothing user-specific.
            result = {"tools": TOOLS, "ttlMs": 3_600_000, "cacheScope": "public"}
        elif method == "tools/call":
            if params.get("name") not in {t["name"] for t in TOOLS}:
                return _error(mid, -32602, f"unknown tool {params.get('name')}")
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return _error(mid, -32602, "arguments must be an object")
            try:
                text, failed = self.call(params["name"], arguments), False
            except OSError as e:  # urllib's URLError is an OSError
                text, failed = (
                    f"Lemonade at {self.client.base} is not reachable ({e}). Ask the user to "
                    "start it, or to give this MCP server the right address with --server "
                    "(or LEMONADE_HOST and LEMONADE_PORT when --server is not set).",
                    True,
                )
            except Exception as e:  # noqa: BLE001  a tool failure goes back to the agent
                text, failed = f"{type(e).__name__}: {e}", True
            result = {"content": [{"type": "text", "text": text}], "isError": failed}
        else:
            return _error(mid, -32601, f"method not found: {method}")
        if method != "initialize":  # resultType is a 2026-07-28 field; the handshake predates it
            result = {"resultType": "complete", **result}
        return {"jsonrpc": "2.0", "id": mid, "result": result}


def pairs(targets: list[dict], models: list[dict]) -> list[dict]:
    """Plan pairs with what an agent needs to size a check: model size and device."""
    size = {m.get("id"): m.get("size") for m in models}
    return [
        {
            "model": t["model"],
            "engine": t["label"],
            "size_gb": size.get(t["model"]),
            "device": DEVICE.get(t["label"].partition(":")[2]),
        }
        for t in targets
    ]


def compact(v: dict) -> dict:
    """The verdicts for an agent: a pick identical to an earlier kind's says same_as, and the
    load_first advice, the same on every pick, is said once. verdicts.json keeps the full shape."""
    seen: dict[str, str] = {}
    note = None
    for kind, u in (v.get("use") or {}).items():
        if not isinstance(u, dict):
            continue
        for pick in (u, u.get("largest_passing")):
            if isinstance(pick, dict) and "load_first" in pick:
                note = note or pick["load_first"]
                del pick["load_first"]
        key = json.dumps(u, sort_keys=True)
        if key in seen:
            v["use"][kind] = {"same_as": seen[key]}
        else:
            seen[key] = kind
    if note:
        v["load_first"] = note
    return v


def _error(mid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def serve(server: Server, stdin=None, stdout=None) -> None:
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    for line in stdin:
        if not line.strip():
            continue
        try:
            reply = server.handle(json.loads(line))
        except ValueError:  # JSON errors, and bytes that are not UTF-8 (replaced on read)
            reply = _error(None, -32700, "parse error")
        if reply is not None:
            stdout.write(json.dumps(reply) + "\n")
            stdout.flush()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="enginecheck mcp",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "--server",
        default=default_server(),
        help="Lemonade address (default: %(default)s, from LEMONADE_HOST and LEMONADE_PORT)",
    )
    ap.add_argument(
        "--out-dir",
        default=str(Path.home() / ".enginecheck"),
        help="where engine_check saves verdicts and reports (default: %(default)s)",
    )
    a = ap.parse_args(argv)
    # The protocol is UTF-8 with \n line ends on every platform, whatever the console code page.
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    serve(Server(LemonadeClient(a.server), a.out_dir))


if __name__ == "__main__":
    main()
