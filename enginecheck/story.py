"""`enginecheck story`: the check tells its own story, written by the pairs it verified.

    enginecheck story enginecheck-out/results.jsonl

Builds a fact sheet from a results file (versions, each model and engine, load time, each check's
status and seconds, the recommendation per request kind, every failure with its label). Then each
model and engine pair whose json_schema check passed is loaded through Lemonade with the load
options it was checked with, and asked for a headline and a short story in JSON. A model already
loaded on the server on an engine no pair covers (an NPU model, for example) writes too, as it is
loaded: story never loads over or unloads a model it did not load.

Each story passes a grounding gate: every number in it must appear in the fact sheet's results.
The server address and the check time may be cited whole, but their digits ground nothing else.
A story with any other number, or a reply that is not the requested JSON, is rejected and shown
as written.
A claim gate beside it rejects a story that says a pair passed all checks when one failed, says a
pair failed when none did, or gives a wrong "N of M pairs passed" count. `--rescore story.json`
grades the replies in an earlier story.json again with the current gates, without a server.

A rejected story gets one follow-up turn by default (`--repairs N`, 0 to 3): the same writer, same
request settings, sees its reply and the gate's exact reasons and is asked for a corrected story
from the facts only. The new reply goes through both gates again. Every attempt is kept in
story.json and the final verdict is the last attempt's.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

from .checks import PASS
from .client import LemonadeClient, ServerError, default_server, safe_console
from .discover import LLM_RECIPES
from .report import load_rows
from .story_gates import (
    ALL_PASSED as ALL_PASSED,
)
from .story_gates import (
    CITED as CITED,
)
from .story_gates import (
    CLAUSE as CLAUSE,
)
from .story_gates import (
    COUNT as COUNT,
)
from .story_gates import (
    COUNT_ALONE as COUNT_ALONE,
)
from .story_gates import (
    EVERY_PAIR as EVERY_PAIR,
)
from .story_gates import (
    FAILED as FAILED,
)
from .story_gates import (
    MONTHS as MONTHS,
)
from .story_gates import (
    NEGATED as NEGATED,
)
from .story_gates import (
    NUM as NUM,
)
from .story_gates import (
    PRONOUN as PRONOUN,
)
from .story_gates import (
    WORDS as WORDS,
)
from .story_gates import (
    _about as _about,
)
from .story_gates import (
    _digits as _digits,
)
from .story_gates import (
    _labels as _labels,
)
from .story_gates import (
    _mentions as _mentions,
)
from .story_gates import (
    _named as _named,
)
from .story_gates import (
    _status as _status,
)
from .story_gates import (
    _who as _who,
)
from .story_gates import (
    facts as facts,
)
from .story_gates import (
    false_claims as false_claims,
)
from .story_gates import (
    grade as grade,
)
from .story_gates import (
    known_numbers as known_numbers,
)
from .story_gates import (
    numbers as numbers,
)
from .story_gates import (
    uncited as uncited,
)
from .story_gates import (
    unknown as unknown,
)

SCHEMA = {
    "type": "object",
    "properties": {"headline": {"type": "string"}, "story": {"type": "string"}},
    "required": ["headline", "story"],
    "additionalProperties": False,
}
SYSTEM = (
    "You write short plain language accounts of engine checks for developers. Use only the facts "
    "given. Never add a number that is not in the facts. Do not write in the first person plural."
)


def _local(model: str, recipe: str | None) -> bool:
    """Only local chat recipes write, so no request can leave the machine."""
    return not model.startswith("user.") and (recipe is None or recipe in LLM_RECIPES)


def writers(rows: list[dict]) -> list[dict]:
    """Each (model, engine) whose json_schema check passed every time, with its load options."""
    seen: dict = {}
    for r in rows:
        if r["check"] == "json_schema" and _local(r["model"], r.get("recipe")):
            w = seen.setdefault(
                (r["model"], r["target"]),
                {
                    "model": r["model"],
                    "engine": r["target"],
                    "load_options": r.get("load_options") or {},
                    "ok": True,
                },
            )
            w["ok"] &= r.get("status") == PASS
    return [{k: x for k, x in w.items() if k != "ok"} for w in seen.values() if w["ok"]]


def _loaded(client: LemonadeClient) -> list[dict]:
    return client.health().get("all_models_loaded") or []


def preloaded(client: LemonadeClient, covered: set[str]) -> list[dict]:
    """Models already loaded on an engine no writer covers. Used as loaded, never touched."""
    recipes = {e.split(":")[0] for e in covered}
    out = []
    for m in _loaded(client):
        name, recipe = m.get("model_name") or "", m.get("recipe")
        if not name or not recipe or not _local(name, recipe) or m.get("type") not in (None, "llm"):
            continue
        opts = m.get("recipe_options")
        opts = opts if isinstance(opts, dict) else {}
        be = opts.get("llamacpp_backend") or m.get("device")
        label = f"{recipe}:{be}" if be else recipe
        if label not in covered and (recipe == "llamacpp" or recipe not in recipes):
            out.append({"model": name, "engine": label, "already_loaded": True})
    return out


def reply_turn(raw: str) -> dict:
    return {"role": "assistant", "content": raw}


def repair_message(reasons: str) -> dict:
    """The follow-up turn after a rejection: the gate's exact reasons, one per line."""
    lines = "\n".join(f"- {r}" for r in reasons.split("; "))
    return {
        "role": "user",
        "content": "That story was rejected by the fact gate for these reasons:\n"
        + lines
        + "\nWrite a corrected headline and story as JSON. Use only the facts given above. "
        "Check pairs_that_passed_every_check and pairs_with_failures before saying a pair "
        "passed or failed, and use no number that is not in the facts.",
    }


def write_one(
    client: LemonadeClient,
    w: dict,
    messages: list[dict],
    known,
    sheet: dict | None = None,
    repairs: int = 1,
) -> dict:
    """Load (unless already loaded), ask for a story, gate it. A rejected story gets up to
    `repairs` follow-up turns in the same conversation quoting the gate's reasons. Every attempt
    is kept, the final verdict is the last attempt's, and model text is never edited."""
    out, mine = {**w}, False
    req = {
        "model": w["model"],
        "messages": messages,
        "temperature": 0,
        "enable_thinking": False,
        "max_tokens": 600,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "story", "schema": SCHEMA, "strict": True},
        },
    }
    try:
        if not w.get("already_loaded"):
            if any(m.get("model_name") == w["model"] for m in _loaded(client)):
                return {
                    **out,
                    "verdict": "SKIPPED",
                    "reason": "this model is already loaded, possibly "
                    "by someone else, and story does not load over or unload a model it did not load",
                }
            mine = True
            client.load(w["model"], **w["load_options"])
        attempts = out["attempts"] = []
        for n in range(repairs + 1):
            if n:
                fix = repair_message(out["reason"])
                req = {**req, "messages": req["messages"] + [reply_turn(out["raw_reply"]), fix]}
            body, secs = client.chat(req)
            choice = body["choices"][0]
            raw = (choice.get("message") or {}).get("content") or ""
            obj, why = grade(raw, choice.get("finish_reason"), known, sheet)
            attempt = {
                "seconds": round(secs, 2),
                "raw_reply": raw,
                "finish_reason": choice.get("finish_reason"),
                "completion_tokens": (body.get("usage") or {}).get("completion_tokens"),
                "verdict": "REJECTED" if why else "ACCEPTED",
                "reason": why,
            }
            attempts.append(attempt)
            for k in ("headline", "story"):
                out.pop(k, None)
            out.update(attempt, **(obj or {}))
            if not why:
                break
    except (OSError, ServerError, ValueError, KeyError, TypeError, IndexError, AttributeError) as e:
        out.update(verdict="ERROR", reason=f"{type(e).__name__}: {str(e)[:200]}")
        if "attempts" in out:
            out["attempts"].append({"verdict": "ERROR", "reason": out["reason"]})
    finally:
        if mine:
            try:
                client.unload(w["model"])
            except (OSError, ServerError) as e:
                out["unload_error"] = str(e)[:200]
    return out


def outcome(r: dict) -> str:
    """One phrase per writer, e.g. REJECTED, then ACCEPTED after 1 repair (reason fixed: ...)."""
    tries = r.get("attempts") or []
    why = f" ({r['reason']})" if r.get("reason") else ""
    if len(tries) < 2:
        return f"{r['verdict']}{why}"
    k = len(tries) - 1
    after = f"after {k} repair{'s' * (k > 1)}"
    if r["verdict"] == "ACCEPTED":
        return f"REJECTED, then ACCEPTED {after} (reason fixed: {tries[0]['reason']})"
    return f"REJECTED, then {r['verdict']} {after}{why}"


def tell(
    client: LemonadeClient,
    rows: list[dict],
    server: str,
    checked_at: str | None,
    engines: list[str] | None = None,
    max_writers: int | None = None,
    use_loaded: bool = True,
    log=sys.stdout,
    repairs: int = 1,
) -> dict:
    try:
        models = client.models()
    except (OSError, ServerError):
        models = []
    sheet = facts(rows, models, server, checked_at)
    known = known_numbers(sheet)
    messages = [
        {"role": "system", "content": SYSTEM},
        {
            "role": "user",
            "content": "Write a headline and a short story about this engine check. The facts, as JSON:\n"
            + json.dumps(sheet, indent=1),
        },
    ]
    todo = writers(rows)
    # Preloaded writers go first: loading another model may make Lemonade evict them.
    todo = (preloaded(client, {w["engine"] for w in todo}) if use_loaded else []) + todo
    if engines:
        todo = [w for w in todo if any(e.lower() in w["engine"].lower() for e in engines)]
    done = [write_one(client, w, messages, known, sheet, repairs) for w in todo[:max_writers]]
    for r in done:
        how = (
            f", {r['seconds']} s, {r['completion_tokens']} completion tokens"
            if "seconds" in r
            else ""
        )
        print(f"{r['model']} on {r['engine']}{how}: {outcome(r)}", file=log)
        if r.get("headline"):
            print(f"   {r['headline']}\n   {r['story']}", file=log)
        if r.get("unload_error"):
            print(f"   could not unload: {r['unload_error']}", file=log)
    n = sum(r["verdict"] == "ACCEPTED" for r in done)
    fixed = sum(r["verdict"] == "ACCEPTED" and len(r.get("attempts") or []) > 1 for r in done)
    print(
        f"\n{n} of {len(done)} backends wrote a grounded story ({fixed} of them needed a repair), "
        "all on local silicon (no cloud request was made).",
        file=log,
    )
    return {"facts": sheet, "prompt": {"messages": messages, "schema": SCHEMA}, "writers": done}


_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_MD_SPECIAL = re.compile(r"([\\`*_\[\]()!#|~])")


def as_text(text: str) -> str:
    """Model text as plain text in Markdown: control characters dropped, HTML escaped and
    Markdown syntax backslash escaped, so <script>, <img> or ![](url) show as written."""
    text = _CONTROL.sub("", str(text))
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return _MD_SPECIAL.sub(r"\\\1", text)


def markdown(s: dict) -> str:
    lines = ["# The engine check, told by the pairs it verified", ""]
    for r in s["writers"]:
        lines += [
            f"## {as_text(r['model'])} on {as_text(r['engine'])}",
            "",
            as_text(outcome(r)),
            "",
        ]
        if r.get("headline"):
            lines += [f"**{as_text(r['headline'])}**", "", as_text(r["story"]), ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="enginecheck story",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("results", nargs="?", help="results.jsonl from enginecheck check")
    ap.add_argument("--rescore", metavar="STORY_JSON", help="grade an earlier story.json again")
    ap.add_argument(
        "--server", default=default_server(), help="Lemonade address (default: %(default)s)"
    )
    ap.add_argument(
        "--out-dir",
        default=None,
        help="where story.json and story.md go (default: next to the results file)",
    )
    ap.add_argument(
        "--engines",
        default="",
        help="only engines whose name contains one of these comma separated parts",
    )
    ap.add_argument("--max-writers", type=int, default=None, help="at most this many writers")
    ap.add_argument(
        "--skip-loaded", action="store_true", help="do not use models already loaded on the server"
    )
    ap.add_argument(
        "--repairs",
        type=int,
        default=1,
        help="follow-up turns asking a rejected writer to correct its story, 0 to 3 "
        "(default: %(default)s)",
    )
    ap.add_argument("--json", action="store_true", help="print story.json on stdout")
    a = ap.parse_args(argv)
    if not 0 <= a.repairs <= 3:
        ap.error("--repairs must be 0, 1, 2 or 3")
    safe_console()
    if a.rescore:
        s = json.loads(Path(a.rescore).read_text(encoding="utf-8"))
        known = known_numbers(s["facts"])
        for w in s["writers"]:
            for t in w.get("attempts") or [w] * ("raw_reply" in w):
                if "raw_reply" not in t:  # an ERROR attempt has no reply to grade: it stays ERROR
                    continue
                _, why = grade(t["raw_reply"], t.get("finish_reason"), known, s["facts"])
                t.update(verdict="REJECTED" if why else "ACCEPTED", reason=why)
            if w.get("attempts"):
                w.update(verdict=w["attempts"][-1]["verdict"], reason=w["attempts"][-1]["reason"])
            print(f"{w['model']} on {w['engine']}: {outcome(w)}")
        return
    if not a.results:
        ap.error("results is required unless --rescore is given")
    rows = load_rows([a.results])
    near = Path(a.results).with_name("verdicts.json")
    checked = (
        json.loads(near.read_text(encoding="utf-8")).get("checked_at") if near.exists() else None
    )
    checked = checked or max((r.get("time") or "" for r in rows), default=None)
    client = LemonadeClient(a.server)
    try:
        s = tell(
            client,
            rows,
            client.base,
            checked,
            [e for e in a.engines.split(",") if e],
            a.max_writers,
            not a.skip_loaded,
            sys.stderr if a.json else sys.stdout,
            a.repairs,
        )
    except (OSError, ServerError) as e:
        raise SystemExit(f"Could not use Lemonade at {a.server}: {e}") from None
    out = Path(a.out_dir) if a.out_dir else Path(a.results).parent
    out.mkdir(parents=True, exist_ok=True)
    s["written_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    (out / "story.json").write_text(json.dumps(s, indent=1) + "\n", encoding="utf-8")
    (out / "story.md").write_text(markdown(s), encoding="utf-8")
    if a.json:
        print(json.dumps(s, indent=1))
    else:
        print(f"Details: {out / 'story.json'}   {out / 'story.md'}")


if __name__ == "__main__":
    main()
