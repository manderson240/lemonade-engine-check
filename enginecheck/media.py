"""`enginecheck media`: one real round trip per non chat modality Lemonade serves.

    python -m enginecheck.media --server http://localhost:13305 --out-dir media-out

Every verdict is computed, never judged by a model: speech is spoken and transcribed back and
scored by word error rate, embeddings must rank the paraphrase above the unrelated sentence in
each of four fixed sets, a vision model must name the colour of a red, a green and a blue square
in turn, image to text must name the generated apple but not on a blank control picture, and
image, 3D and audio files must parse with the requested size or length. Request shapes follow
Lemonade's API docs (docs/api/openai.md and docs/api/lemonade.md). A model that is already
loaded is used and left loaded. A model this tool loads is unloaded afterwards. NPU (FLM) models
are never loaded, and nothing is loaded into a full slot, because that would evict a model
someone else loaded.
"""

from __future__ import annotations

import argparse
import http.client
import json
import math
import re
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from .checks import ERROR, FAIL, PASS, UNSUPPORTED
from .client import LemonadeClient, ServerError, default_server, safe_console
from .media_checks import (
    _one_line,
    audio_generate,
    embeddings_semantic,
    image_generate,
    image_to_text,
    model3d_generate,
    speech_roundtrip,
    vision_describe,
)

LABELS = {
    "tts": "tts",
    "transcription": "asr",
    "embeddings": "embeddings",
    "embedding": "embeddings",
    "image": "image",
    "3d": "3d",
    "audio-generation": "audio",
}
SLOT = {
    "tts": "tts",
    "asr": "transcription",
    "embeddings": "embedding",
    "vision": "llm",
    "image": "image",
    "3d": "3d",
    "audio": "audio",
}
CHECKS = (
    "speech_roundtrip",
    "embeddings_semantic",
    "vision_describe",
    "image_generate",
    "image_to_text",
    "model3d_generate",
    "audio_generate",
)


MAX_CANDIDATES = 3
SWAP_WAIT_S = 20.0  # wait when the guard reports swap thrash, which passes after an unload
SWAP_WAITS = 3
LOAD_TIMEOUT_S = 1800
GUARD = "server memory guard refused the load: "
SPIKE = "The guard reported a passing memory spike, so the load "
WAITED = re.compile(re.escape(SPIKE) + r"of (.+) waited (\S+ s)(, then gave up)?\.$")
# guard reasons that pass once the last unload settles, by the prefix the guard writes
PASSING_GUARD = ("active swap thrash", "kernel memory stall")
# check -> modality name in the console summary
MODALITY = {
    "speech_roundtrip": "speech",
    "embeddings_semantic": "embeddings",
    "vision_describe": "vision",
    "image_generate": "image",
    "image_to_text": "image to text",
    "model3d_generate": "3D",
    "audio_generate": "audio",
}


class NotRun(Exception):
    """The check was not run, to protect a model this tool did not load."""


def is_npu(model: str, catalog: dict) -> bool:
    return catalog.get(model, {}).get("recipe") == "flm" or model.endswith("-FLM")


def _size(model: str, catalog: dict) -> float:
    size = catalog.get(model, {}).get("size")
    return float(size) if isinstance(size, (int, float)) else math.inf


def candidates(
    models: list[str], catalog: dict, loaded: set, all_models: bool = False
) -> tuple[list[str], int, int]:
    """Models to try: loaded ones first, then the smallest downloaded, at most MAX_CANDIDATES.
    NPU models that are not loaded are left out, since loading one evicts the resident NPU model.
    Returns (chosen, NPU models left out, other models left out). all_models tries every one."""
    if all_models:
        return list(models), 0, 0
    npu = [m for m in models if is_npu(m, catalog) and m not in loaded]
    rest = sorted(
        (m for m in models if m not in npu),
        key=lambda m: (m not in loaded, _size(m, catalog), m),
    )
    return rest[:MAX_CANDIDATES], len(npu), len(rest[MAX_CANDIDATES:])


def admission_refused(e: ServerError) -> str | None:
    """The server memory guard's message when this error is its refusal, else None."""
    if e.status != 503:
        return None
    try:
        err = json.loads(e.body).get("error") or {}
    except (ValueError, AttributeError):
        return None
    if not isinstance(err, dict) or err.get("type") != "admission_refused":
        return None
    return str(err.get("message") or "admission_refused")


def passing(guard: str) -> bool:
    """Swap thrash and a kernel memory stall pass once the last unload settles. Headroom does not."""
    return guard.lower().startswith(PASSING_GUARD)


def load_once(client: LemonadeClient, model: str, notes: list) -> None:
    """One load attempt when the memory guard refuses it, since retrying only adds pressure.
    The one exception is swap thrash, which passes: wait SWAP_WAIT_S up to SWAP_WAITS times, and
    say so in the row. Any other 503 goes to client.load, which waits and retries."""
    try:
        client.post_json("/api/v1/load", {"model_name": model}, timeout=LOAD_TIMEOUT_S)
    except ServerError as e:
        guard = admission_refused(e)
        if e.status != 503:
            raise
        if not guard:
            client.load(model)
            return
        if not passing(guard):
            raise
        for n in range(1, SWAP_WAITS + 1):
            time.sleep(SWAP_WAIT_S)
            try:
                client.post_json("/api/v1/load", {"model_name": model}, timeout=LOAD_TIMEOUT_S)
            except ServerError as again:
                still = admission_refused(again)
                if n < SWAP_WAITS and still and passing(still):
                    continue
                notes.append(f"{SPIKE}of {model} waited {n * SWAP_WAIT_S:g} s, then gave up.")
                raise
            notes.append(f"{SPIKE}of {model} waited {n * SWAP_WAIT_S:g} s.")
            return


@contextmanager
def resident(client: LemonadeClient, model: str, slot: str, catalog: dict, notes: list):
    """Use a loaded model as is. Otherwise load it only when that evicts nothing, and unload it."""
    health = client.health()
    rows = health.get("all_models_loaded") or []
    if any(m.get("model_name") == model for m in rows):
        yield
        return
    if is_npu(model, catalog):
        raise NotRun(
            f"{model} is an NPU model that is not loaded, and loading it would evict "
            "the shared resident NPU model"
        )
    same = [m.get("model_name") for m in rows if m.get("type") == slot]
    if len(same) >= (health.get("max_models") or {}).get(slot, 1):
        raise NotRun(f"loading {model} would evict {', '.join(same)}, which this tool did not load")
    try:
        load_once(client, model, notes)
    except OSError:  # the client gave up waiting, but the server may still have loaded it
        now = client.health().get("all_models_loaded") or []
        if any(m.get("model_name") == model for m in now):
            client.unload(model)
        raise
    try:
        yield
    finally:
        try:
            client.unload(model)
        except (OSError, ServerError) as e:
            notes.append(f"Unload of {model} failed: {str(e)[:120]}.")


def _row(client, catalog, check, models: list[tuple[str, str]], fn, out) -> dict:
    """Run one check with every model it needs resident, as a results.jsonl style row."""
    model = models[-1][0]
    notes: list[str] = []
    t0 = time.perf_counter()
    try:
        with ExitStack() as stack:
            for m, slot in models:
                stack.enter_context(resident(client, m, slot, catalog, notes))
            status, detail, *who = fn()  # a third value names the model at fault
            model = who[0] if who else model
    except NotRun as e:
        status, detail = ERROR, f"not run: {e}"
    except ServerError as e:
        hint = e.body.lower()
        if guard := admission_refused(e):
            status, detail = ERROR, (GUARD + guard)[:200]
        elif e.status == 409:
            status, detail = ERROR, f"not run: {e}"
        elif 400 <= e.status < 500 and any(h in hint for h in ("not support", "unsupported")):
            status, detail = UNSUPPORTED, str(e)[:200]
        else:
            status, detail = ERROR, str(e)[:200]
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        http.client.HTTPException,  # IncompleteRead, a reply cut short
    ) as e:
        status, detail = ERROR, f"{type(e).__name__}: {str(e)[:200]}"
    return {
        "model": model,
        "target": catalog.get(model, {}).get("recipe", ""),
        "check": check,
        "status": status,
        "seconds": round(time.perf_counter() - t0, 2),
        "detail": detail,
        "notes": notes,
        "with": [m for m, _ in models if m != model],
        "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def plan_from_models(models: list[dict]) -> dict:
    """Downloaded models per modality, from their documented deployment labels."""
    plan: dict = {k: [] for k in ("tts", "asr", "embeddings", "vision", "image", "3d", "audio")}
    for m in models:
        labels = m.get("labels") or []
        if not m.get("downloaded"):
            continue
        keys = {LABELS[x] for x in labels if x in LABELS} | (
            {"vision"} if "vision" in labels else set()
        )
        for k in keys:
            plan[k].append(m["id"])
    return plan


def run_media(
    client: LemonadeClient,
    plan: dict,
    out_dir: str | Path = "media-out",
    only: set | None = None,
    all_models: bool = False,
    notes: list | None = None,
) -> list[dict]:
    """Run the checks. Lines about models left out are appended to notes when it is given."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    try:
        catalog = {m["id"]: m for m in client.models()}
    except (OSError, ServerError, KeyError):
        catalog = {}
    try:
        loaded = {m.get("model_name") for m in client.health().get("all_models_loaded") or []}
    except (OSError, ServerError, ValueError):
        loaded = set()

    def want(c):
        return not only or c in only

    rows = []
    notes = [] if notes is None else notes

    def pick(check, key):
        chosen, npu, more = candidates(plan.get(key) or [], catalog, loaded, all_models)
        if npu:
            what = "NPU model that is not loaded" if npu == 1 else "NPU models that are not loaded"
            notes.append(
                f"{check}: Not tried: {npu} {what} (loading one would evict the NPU's resident model)."
            )
        if more:
            notes.append(
                f"{check}: Not tried: {more} more downloaded "
                f"{'model' if more == 1 else 'models'} (--all tries every model)."
            )
        return chosen

    with (out / "media.jsonl").open("w", encoding="utf-8") as fh:

        def add(check, models, fn):
            rows.append(_row(client, catalog, check, models, fn, out))
            fh.write(json.dumps(rows[-1]) + "\n")
            fh.flush()  # a long image or 3D run that is interrupted keeps the rows before it

        tts_ok = candidates(plan.get("tts") or [], catalog, loaded)[0]
        if want("speech_roundtrip") and tts_ok:
            tts = tts_ok[0]
            for asr in pick("speech_roundtrip", "asr"):
                add(
                    "speech_roundtrip",
                    [(tts, "tts"), (asr, "transcription")],
                    lambda t=tts, a=asr: speech_roundtrip(client, t, a, out),
                )
        for check, key, fn in (
            ("embeddings_semantic", "embeddings", embeddings_semantic),
            ("vision_describe", "vision", vision_describe),
        ):
            for m in pick(check, key) if want(check) else []:
                add(check, [(m, SLOT[key])], lambda m=m, fn=fn: fn(client, m, out))
        # image_to_text describes the generated image, so --only image_to_text runs image_generate too
        image_wanted = want("image_generate") or want("image_to_text")
        for m in pick("image_generate", "image") if image_wanted else []:
            add("image_generate", [(m, "image")], lambda m=m: image_generate(client, m, out))
            for v in (
                pick("image_to_text", "vision")
                if rows[-1]["status"] == PASS and want("image_to_text")
                else []
            ):
                add("image_to_text", [(v, "llm")], lambda v=v: image_to_text(client, v, out))
        for check, key, fn in (
            ("model3d_generate", "3d", model3d_generate),
            ("audio_generate", "audio", audio_generate),
        ):
            for m in pick(check, key) if want(check) else []:
                add(check, [(m, SLOT[key])], lambda m=m, fn=fn: fn(client, m, out))
    return rows


def note_lines(rows: list[dict]) -> list[str]:
    """Each kind of load note once per check. Guard waits are joined into one line that names
    each model with its wait, other notes are listed with the models whose rows they came from."""
    seen: dict = {}
    for r in rows:
        for n in r.get("notes") or []:
            m = WAITED.match(n)
            key, item = (
                (SPIKE + "waited", f"{m[1]} {m[2]}{' then gave up' * bool(m[3])}")
                if m
                else (
                    n.rstrip("."),
                    r["model"],
                )
            )
            items = seen.setdefault((r["check"], key), [])
            items += [item] * (item not in items)
    return [f"{c}: {n} ({', '.join(ms)})." for (c, n), ms in seen.items()]


def _short(row: dict) -> str:
    """The headline of a row's detail: its first clause, without the " via" or " heard" tail."""
    return re.split(r",| via ", row["detail"], maxsplit=1)[0].strip()[:60]


def summary_lines(rows: list[dict]) -> list[str]:
    """One line per modality and a closing count, from the rows only. ERROR and UNSUPPORTED rows
    are not measured, so a modality with only those rows is not in the count."""
    lines, passed, measured, failed = [], 0, 0, 0
    for check, name in MODALITY.items():
        mine = [r for r in rows if r["check"] == check]
        if not mine:
            continue
        ok = [r for r in mine if r["status"] == PASS]
        bad = [r for r in mine if r["status"] == FAIL]

        def on(rs):
            return ", ".join(f"{r['model']} ({_short(r)})" for r in rs)

        if ok:
            line = f"{name}: PASS on {on(ok)}"
            line += f". FAIL on {on(bad)}" if bad else ""
        elif bad:
            line = f"{name}: FAIL on {on(bad)}"
        else:
            line = f"{name}: not measured. {mine[0]['status']} on {on(mine[:1])}"
        if ok or bad:
            measured += 1
            passed += bool(ok)
            failed += len(bad)
        lines.append(line)
    lines.append(
        f"{passed} of {measured} modalities passed on at least one model, on local silicon "
        "through one Lemonade server."
        + (f" {failed} model and modality pairs failed, listed above." if failed else "")
    )
    return lines


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="enginecheck media",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "--server",
        default=default_server(),
        help="Lemonade address (default: %(default)s)",
    )
    ap.add_argument("--out-dir", default="media-out", help="where media.jsonl and the files go")
    ap.add_argument(
        "--only",
        action="append",
        choices=CHECKS,
        help="run only this check (repeatable)",
    )
    ap.add_argument(
        "--all",
        action="store_true",
        dest="all_models",
        help=f"try every downloaded model (default: at most {MAX_CANDIDATES} per check, "
        "loaded first, then smallest)",
    )
    ap.add_argument("--json", action="store_true", help="print the rows as JSON")
    a = ap.parse_args(argv)
    safe_console()
    client = LemonadeClient(a.server)
    notes: list[str] = []
    try:
        rows = run_media(
            client,
            plan_from_models(client.models()),
            a.out_dir,
            set(a.only or ()),
            all_models=a.all_models,
            notes=notes,
        )
    except OSError as e:
        raise SystemExit(f"Could not reach Lemonade at {a.server}: {_one_line(e)}") from None
    except ServerError as e:
        raise SystemExit(f"Lemonade at {a.server} answered with an error: {_one_line(e)}") from None
    if a.json:
        print(json.dumps(rows, indent=2))
        return
    for r in rows:
        print(
            f"{r['check']:20s} {r['status']:11s} {r['seconds']:7.2f}s  {r['model']}: {r['detail'][:90]}"
        )
    for n in note_lines(rows) + notes:
        print(n)
    if not rows:
        print("No media models are downloaded.")
        return
    print()
    for line in summary_lines(rows):
        print(line)
    print(f"\nDetails: {Path(a.out_dir) / 'media.jsonl'}")


if __name__ == "__main__":
    main()
