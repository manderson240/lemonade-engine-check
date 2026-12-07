"""The fact sheet a story is written from, and the two deterministic gates on a story: every number
must come from the fact sheet, and every pass or fail claim must match the results. The gates
check numbers and pass or fail claims only, not names, versions or adjectives."""

from __future__ import annotations

import json
import re

from .checks import _strip_think
from .cli import verdicts
from .report import row_verdict, summarize

NUM = re.compile(r"(?<![\d.])\d+(?:\.\d+)*")


def _who(p: dict) -> str:
    return f"{p['model']} on {p['engine']}"


def facts(rows: list[dict], models: list[dict], server: str, checked_at: str | None) -> dict:
    """The compact fact sheet. Numbers are copied as the report shows them, never recomputed."""
    summary, v = summarize(rows), verdicts(rows, models, server)
    load_s = {(r["model"], r["target"]): r.get("load_s") for r in rows}
    pairs, failures = [], []
    for fam, data in summary.items():
        for tgt, info in data["targets"].items():
            if "load_error" in info:
                continue
            checks = {}
            for name, row in data["checks"].items():
                c = row.get(tgt)
                if c:
                    mark = "PASS" if c["pass"] == c["n"] else "FAIL" if c["fail"] else "ERROR"
                    checks[name] = {
                        "status": mark,
                        "passed": c["pass"],
                        "runs": c["n"],
                        "seconds": c["median_s"],
                    }
            model = info.get("model") or fam
            pairs.append(
                {
                    "model": model,
                    "engine": tgt,
                    "load_seconds": load_s.get((model, tgt)),
                    "load_options": info.get("load_options") or {},
                    "all_passed": bool(checks)
                    and all(c["status"] == "PASS" for c in checks.values()),
                    "failed_checks": [n for n, c in checks.items() if c["status"] == "FAIL"],
                    "checks": checks,
                }
            )
        for name, row in data["checks"].items():
            bad = [t for t, c in row.items() if c["fail"]]
            if bad:
                ff = row[bad[0]]["first_fail"] or {}
                failures.append(
                    {
                        "model": fam,
                        "check": name,
                        "failed_on": bad,
                        "label": row_verdict(row, data["targets"], summary, fam, name),
                        "detail": (ff.get("detail") or "")[:160],
                    }
                )
    use = {}
    for kind, u in v["use"].items():
        big = (u or {}).get("largest_passing")
        use[kind] = (
            {
                "smallest_passing": f"{u['model']} on {u['engine']}",
                "check_seconds": u["check_seconds"],
                "largest_passing": "the same"
                if big == "same"
                else f"{big['model']} on {big['engine']}"
                if isinstance(big, dict)
                else "not recorded",
            }
            if u
            else "nothing passed"
        )
    return {
        "lemonade_version": v["lemonade_version"],
        "server": server,
        "checked_at": checked_at,
        "pairs_checked": len(pairs),
        "pairs_passing_every_check": sum(t["all_passed"] for t in v["targets"]),
        "checks_per_pair": len({r["check"] for r in rows if r["check"] != "_load"}),
        "pairs_that_passed_every_check": [_who(p) for p in pairs if p["all_passed"]],
        "pairs_with_failures": [
            {"pair": _who(p), "failed_checks": p["failed_checks"]}
            for p in pairs
            if p["failed_checks"]
        ],
        "pairs_with_errors_but_no_failures": [
            {"pair": _who(p), "errored_checks": bad}
            for p in pairs
            if not p["failed_checks"]
            and (bad := [n for n, c in p["checks"].items() if c["status"] == "ERROR"])
        ],
        "pairs": pairs,
        "could_not_load": [
            {"model": t["model"], "engine": t["engine"], "error": t["load_error"][:160]}
            for t in v["targets"]
            if t["load_error"]
        ],
        "failures": failures,
        "use_for_each_request_kind": use,
    }


def numbers(text: str) -> list[str]:
    """Every number in a text: ints, decimals and dotted versions. 32,768 counts as 32768."""
    return NUM.findall(re.sub(r"(?<=\d),(?=\d{3}\b)", "", text))


CITED = ("server", "checked_at")  # where and when: their digits ground no result
MONTHS = "January February March April May June July August September October November December"


def known_numbers(sheet: dict) -> tuple[set[str], set[float]]:
    toks = set(numbers(json.dumps({k: v for k, v in sheet.items() if k not in CITED})))
    return toks, {float(t) for t in toks if t.count(".") <= 1}


def uncited(text: str, sheet: dict) -> str:
    """The text without whole citations of the server address and the check time, so a story
    may say where and when, while a bare port, hour or minute still grounds nothing."""
    server, at = sheet.get("server") or "", sheet.get("checked_at") or ""
    forms = [server, server.split("://")[-1].rstrip("/")]
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)(?:T(\d\d:\d\d)(:\d\d)?)?", at)
    if m:
        y, mo, d, hm, sec = m.groups()
        month, day = MONTHS.split()[int(mo) - 1], str(int(d))
        forms += [at, f"{y}-{mo}-{d}", f"{month} {day}, {y}", f"{day} {month} {y}"]
        forms.append(f"{month} {day}")
        forms += [hm + (sec or ""), hm] if hm else []
    for f in sorted({f for f in forms if f}, key=len, reverse=True):
        text = re.sub(rf"(?<![\w.:]){re.escape(f)}(?![\w:])", " ", text, flags=re.IGNORECASE)
    return text


def unknown(text: str, known: tuple[set[str], set[float]]) -> list[str]:
    toks, vals = known
    out = [
        t for t in numbers(text) if t not in toks and not (t.count(".") <= 1 and float(t) in vals)
    ]
    return sorted(set(out), key=out.index)


CLAUSE = re.compile(r"(?<=[.!?])\s+|\n+| but | while | whereas | although |;", re.IGNORECASE)
ALL_PASSED = re.compile(
    r"\b(?:pass(?:ed|es|ing)? (?:all|every)\b|all (?:the |of the |its )?checks passed"
    r"|flawless(?:ly)?\b|green across the board\b|clean sweep\b)",
    re.IGNORECASE,
)
FAILED = re.compile(r"\bfail(?:ed|s|ing|ures?)?\b", re.IGNORECASE)
# a negation in the word just before a claim, or one word earlier: "did not pass all",
# "didn't quite pass every", "no failures", "never failed", "not every pair passed"
NEGATED = re.compile(
    r"(?:\bnot|n't|\bnever|\bno|\bzero|\bwithout|\bfail(?:ed|s)? to)\s+(?:[\w-]+\s+)?$",
    re.IGNORECASE,
)
EVERY_PAIR = re.compile(
    r"\b(?:every|each|all(?: of)?(?: the)?(?: \d+)?) (?:[\w-]+ )?"
    r"(?:pairs?|engines?|backends?|models?)\b",
    re.IGNORECASE,
)
WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
COUNT = re.compile(
    r"\b(\d+)\s*(?:/|out of|of)\s*(?:the\s+)?(\d+)\s+(?:[\w-]+\s+)?pairs?\b"
    r"((?:\s+[\w']+){0,2}?)\s+pass",
    re.IGNORECASE,
)
COUNT_ALONE = re.compile(
    r"\b(\d+)\s+(?:[\w-]+\s+)?pairs?\b((?:\s+[\w']+){0,2}?)\s+pass(?:ed|es)?\s+(?:all|every)\b",
    re.IGNORECASE,
)
PRONOUN = re.compile(r"^\W*(?:it|they|both|this pair)\b", re.IGNORECASE)


def _named(name: str, clause: str) -> re.Match | None:
    return re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", clause, re.IGNORECASE)


def _digits(text: str) -> str:
    words = rf"\b(?:{'|'.join(WORDS)})\b"
    return re.sub(words, lambda m: str(WORDS.index(m[0].lower())), text, flags=re.IGNORECASE)


def _labels(p: dict, pairs: list[dict]) -> list[str]:
    """The engine label, plus its backend part ("vulkan") when no other pair of the model has it."""
    tail = p["engine"].split(":")[-1]
    mine = [q["engine"].split(":")[-1] for q in pairs if q["model"].lower() == p["model"].lower()]
    return [p["engine"]] + [tail] * (tail != p["engine"] and mine.count(tail) == 1)


def _mentions(clause: str, pairs: list[dict], per_model: dict) -> list[tuple[int, dict]]:
    """(position, pair) for each pair the clause names: model id plus an engine label, or the
    model id alone when that model has one pair."""
    out = []
    for p in pairs:
        model = _named(p["model"], clause)
        if not model:
            continue
        hits = [h for h in (_named(x, clause) for x in _labels(p, pairs)) if h]
        if hits or per_model[p["model"].lower()] == 1:
            out.append((min(h.start() for h in hits) if hits else model.start(), p))
    return out


def _about(at: int, clause: str, mentions: list) -> list[dict]:
    """The pairs a claim at `at` is about: those in its comma segment, else those before it,
    else every pair the clause names."""
    lo = clause.rfind(",", 0, at) + 1
    hi = clause.find(",", at) % (len(clause) + 1)
    for pick in (lambda i: lo <= i < hi, lambda i: i < at, lambda i: True):
        got = [p for i, p in mentions if pick(i)]
        if got:
            return got
    return []


def _status(p: dict) -> dict:
    return {n: c["status"] for n, c in p["checks"].items()}


def false_claims(text: str, sheet: dict) -> list[str]:
    """Pass or fail claims about a pair that the fact sheet contradicts. Status comes from each
    check, so an older fact sheet without all_passed works too. A claim counts unless a negation
    comes just before it, so "did not fail any check" is no failure claim and "passed every check
    with no failures" is still a pass claim. A clause that opens with a pronoun is about the pair
    named last. "Every pair passed" and pair counts, in digits or words, are checked as well."""
    pairs = sheet.get("pairs") or []
    per_model: dict = {}
    for p in pairs:
        per_model[p["model"].lower()] = per_model.get(p["model"].lower(), 0) + 1
    clean = sum(bool(p["checks"]) and set(_status(p).values()) == {"PASS"} for p in pairs)
    n_pass = sheet.get("pairs_passing_every_check", clean)
    n_all = sheet.get("pairs_checked", len(pairs))
    truth = f"{n_pass} of {n_all} passed every check"
    out, last = [], []
    for clause in CLAUSE.split(text):
        mentions = _mentions(clause, pairs, per_model)
        if mentions:
            last = [p for _, p in mentions]
        elif PRONOUN.search(clause):
            mentions = [(0, p) for p in last]
        said_pass, said_fail = (
            [m for m in rx.finditer(clause) if not NEGATED.search(clause[: m.start()])]
            for rx in (ALL_PASSED, FAILED)
        )
        for kind, found in (("pass", said_pass), ("fail", said_fail)):
            about = {id(p): p for m in found for p in _about(m.start(), clause, mentions)}
            for p in about.values():
                st = _status(p)
                bad = [n for n, x in st.items() if x != "PASS"]
                who = f"{p['model']} on {p['engine']}"
                if kind == "pass" and bad:
                    fails = [n for n in bad if st[n] == "FAIL"]
                    errs = [n for n in bad if st[n] != "FAIL"]
                    got = [f"failed: {', '.join(fails)}"] * bool(fails)
                    got += [f"errored: {', '.join(errs)}"] * bool(errs)
                    out.append(f"says {who} passed all checks, but it {' and '.join(got)}")
                elif kind == "fail" and "FAIL" not in st.values():
                    out.append(f"says {who} failed, but no check failed on it")
        for m in said_pass:  # "every pair passed", "all 3 engines have passed every check"
            e = ([None] + list(EVERY_PAIR.finditer(clause[: m.start()])))[-1]
            gap = clause[e.end() : m.start()] if e else ","
            if "," in gap or len(gap.split()) > 3 or NEGATED.search(clause[: e.start()]):
                continue
            if n_pass != n_all:
                out.append(f"says every pair passed every check, but {truth}")
        words = _digits(clause)
        for m in COUNT.finditer(words):
            if not NEGATED.search(m[3] + " ") and (int(m[1]), int(m[2])) != (n_pass, n_all):
                out.append(f"says {m[1]} of {m[2]} pairs passed, but {truth}")
        for m in COUNT_ALONE.finditer(COUNT.sub(" ", words)):
            if not NEGATED.search(m[2] + " ") and int(m[1]) != n_pass:
                out.append(f"says {m[1]} pairs passed every check, but {truth}")
    return sorted(set(out), key=out.index)


def grade(
    content: str, finish: str | None, known, sheet: dict | None = None
) -> tuple[dict | None, str | None]:
    """(story, None) when accepted, else (story or None, reason). The text is never changed."""
    try:
        obj = json.loads(_strip_think(content))  # as the json_schema check read it
    except json.JSONDecodeError:
        return None, f"reply is not JSON (finish_reason {finish})"
    if not (
        isinstance(obj, dict)
        and set(obj) == {"headline", "story"}
        and all(isinstance(x, str) and x.strip() for x in obj.values())
    ):
        return None, "reply does not match the schema"
    text = obj["headline"] + "\n" + obj["story"]
    bad = unknown(uncited(text, sheet or {}), known)
    why = ["numbers not in the facts: " + ", ".join(bad)] if bad else []
    why += false_claims(text, sheet or {})
    return obj, "; ".join(why) or None
