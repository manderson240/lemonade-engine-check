"""Each media check passes on a correct server, fails on a server with the matching fault, and
never disturbs a model it did not load. The fake answers from content (spoken text inside the
WAV, the colour of the PNG it was sent), so a check cannot pass by shape alone."""

import base64
import contextlib
import io
import json
import random
import re
import struct
import tempfile
import threading
import time
import unittest
import zlib
from array import array
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from enginecheck import media, media_formats
from enginecheck.client import LemonadeClient

CATALOG = [
    {"id": "kokoro-v1", "recipe": "kokoro", "labels": ["tts"], "downloaded": True},
    {
        "id": "Whisper-Large-v3-Turbo",
        "recipe": "whispercpp",
        "labels": ["transcription"],
        "downloaded": True,
    },
    {"id": "nomic-embed", "recipe": "llamacpp", "labels": ["embeddings"], "downloaded": True},
    {
        "id": "Gemma-4-E4B-it-GGUF",
        "recipe": "llamacpp",
        "labels": ["chat", "vision"],
        "downloaded": True,
    },
    {"id": "qwen3vl-it-4b-FLM", "recipe": "flm", "labels": ["chat", "vision"], "downloaded": True},
    {"id": "SD-Turbo", "recipe": "sd-cpp", "labels": ["image"], "downloaded": True},
    {"id": "TRELLIS-3D", "recipe": "trellis", "labels": ["3d"], "downloaded": True},
    {
        "id": "ACE-Step-Music",
        "recipe": "acestep",
        "labels": ["audio-generation"],
        "downloaded": True,
    },
    {"id": "Not-Downloaded", "recipe": "sd-cpp", "labels": ["image"], "downloaded": False},
]
TYPES = {
    "kokoro-v1": "tts",
    "Whisper-Large-v3-Turbo": "transcription",
    "nomic-embed": "embedding",
    "SD-Turbo": "image",
    "TRELLIS-3D": "3d",
    "ACE-Step-Music": "audio",
    "Moonshine": "transcription",
}
RGB = {"red": (220, 20, 20), "green": (20, 180, 20), "blue": (20, 40, 220)}


def wav(data: bytes, rate: int = 16000) -> bytes:
    fmt = struct.pack("<HHIIHH", 1, 1, rate // 2, rate, 2, 16)
    body = (
        b"WAVE"
        + b"fmt "
        + struct.pack("<I", len(fmt))
        + fmt
        + b"data"
        + struct.pack("<I", len(data))
        + data
    )
    return b"RIFF" + struct.pack("<I", len(body)) + body


def first_pixel(png: bytes) -> tuple:
    i, idat = 8, b""
    while i < len(png):
        n = struct.unpack(">I", png[i : i + 4])[0]
        if png[i + 4 : i + 8] == b"IDAT":
            idat += png[i + 8 : i + 8 + n]
        i += 12 + n
    return tuple(zlib.decompress(idat)[1:4])


def float_wav(samples, rate: int, channels: int) -> bytes:
    """A 32 bit float WAV (format tag 3), the way kokoro answers /v1/audio/speech."""
    data = array("f", samples).tobytes()
    fmt = struct.pack("<HHIIHH", 3, channels, rate, rate * 4 * channels, 4 * channels, 32)
    body = b"WAVEfmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


def error(status: int, kind: str, message: str):
    return status, {"error": {"message": message, "status_code": status, "type": kind}}


class Fake:
    def __init__(self, faults=(), loaded=(), max_models=None, catalog=None, refuse=(), thrash=None):
        self.faults, self.loaded = set(faults), dict.fromkeys(loaded, True)
        self.loads, self.unloads, self.max_models = [], [], max_models or {}
        self.catalog, self.refuse = catalog or CATALOG, set(refuse)
        self.thrash = dict(thrash or {})  # model -> how many loads swap thrash refuses

    def handle(self, path, body: bytes, ctype: str):
        f = self.faults
        if path == "/api/v1/models?show_all=true":
            return {"data": self.catalog}
        if path == "/api/v1/health":
            rows = [{"model_name": m, "type": TYPES.get(m, "llm")} for m in self.loaded]
            return {"all_models_loaded": rows, "max_models": self.max_models}
        if path in ("/api/v1/load", "/api/v1/unload"):
            m = json.loads(body)["model_name"]
            (self.loads if path.endswith("load") and "unload" not in path else self.unloads).append(
                m
            )
            if "unload" not in path and m in self.refuse:  # the server's memory guard
                return error(503, "admission_refused", "system headroom: 55.2GB available")
            if "unload" not in path and self.thrash.get(m):
                self.thrash[m] -= 1
                return error(503, "admission_refused", "active swap thrash: pswpout=6536")
            if "unload" in path:
                self.loaded.pop(m, None)
            else:
                self.loaded[m] = True
                if "slow_load" in f:  # the server finishes a load the client gave up on
                    time.sleep(1.0)
            return {}
        if "server_500" in f:
            return 500
        if path == "/v1/audio/speech":  # kokoro speaks 32 bit float at 24 kHz, here as stereo too
            if "speech_truncated" in f:
                return "truncated"
            if "tts_not_wav" in f:
                return b"not a wav file"
            text = json.loads(body)["input"]
            text = "the slow red cat" if "tts_garble" in f else text
            return float_wav((ord(c) * 100 / 32768 for c in text for _ in range(30 * 2)), 24000, 2)
        if path == "/v1/audio/transcriptions":  # answers only 16 bit PCM 16 kHz mono
            assert ctype.startswith("multipart/form-data") and b'name="model"' in body
            fmt, data = media_formats.wav_parts(body[body.index(b"RIFF") :])
            tag, ch, rate, _, _, bits = struct.unpack("<HHIIHH", fmt[:16])
            if (tag, bits) != (1, 16):  # Moonshine's live reply to kokoro's float WAV
                return error(
                    500,
                    "audio_processing_error",
                    "Transcription failed: Only PCM format (format=1) is supported, "
                    f"got format={tag}",
                )
            if (ch, rate) != (1, 16000):
                return 400
            pcm = array("h")
            pcm.frombytes(data[: len(data) // 2 * 2])
            if "asr_list" in f:  # a reply of the wrong shape
                return ["the quick"]
            return {"text": " " + "".join(chr(v // 100) for v in pcm[10::20]) + "\n"}
        if path == "/v1/embeddings":
            topics = ("cat|kitten", "onion", "rain|downpour", "won |winning")
            vecs = []
            for s in json.loads(body)["input"]:
                hit = [i for i, t in enumerate(topics) if re.search(t, s.lower())]
                vecs.append(
                    [1.0 if hit == [i] else 0.0 for i in range(4)] + [0.1, 0.0 if hit else 1.0]
                )
            if "embed_first_only" in f:  # right on the first set of three only
                for i in range(3, len(vecs), 3):
                    vecs[i + 1], vecs[i + 2] = vecs[i + 2], vecs[i + 1]
            if "embed_swap" in f:
                vecs[1], vecs[2] = vecs[2], vecs[1]
            if "embed_dims" in f:
                vecs[2] = vecs[2][:2]
            return {
                "object": "list",
                "data": [{"index": i, "embedding": v} for i, v in enumerate(vecs)],
            }
        if path == "/v1/chat/completions":
            parts = json.loads(body)["messages"][0]["content"]
            img = base64.b64decode(parts[1]["image_url"]["url"].split(",", 1)[1])
            if "fruit" in parts[0]["text"]:
                blank = first_pixel(img) == (255, 255, 255)
                ans = "None." if blank and "vision_always_apple" not in f else "An apple."
                ans = "Banana." if "vision_wrong" in f else ans
            else:
                px = first_pixel(img)
                ans = min(
                    RGB, key=lambda c: sum((a - b) ** 2 for a, b in zip(RGB[c], px, strict=False))
                )
                if "vision_wrong" in f:  # always a wrong colour
                    ans = sorted(RGB)[(sorted(RGB).index(ans) + 1) % 3]
                ans = "Red." if "vision_always_red" in f else ans.capitalize() + "."
                if "vision_hedge" in f:  # names every colour
                    ans = "Red, green or blue."
            return {"choices": [{"message": {"role": "assistant", "content": ans}}]}
        if path == "/v1/images/generations":
            w = int(json.loads(body)["size"].split("x")[0]) // (2 if "image_size" in f else 1)
            img = b"" if "image_empty" in f else media_formats.png(w, w, RGB["red"])
            img = b"<html>busy</html>" if "image_garbage" in f else img
            return {"data": [{"b64_json": base64.b64encode(img).decode()}]}
        if path == "/v1/3d/generations":
            if not media_formats.png_size(base64.b64decode(json.loads(body)["image"])):
                return 400  # the docs list a 400 for an image that is not PNG, JPEG, BMP or GIF
            js = json.dumps({"meshes": [{"name": "m"}]}).encode().ljust(32)
            glb = struct.pack("<II", len(js), 0x4E4F534A) + js
            total = 12 + len(glb) + (4 if "glb_length" in f else 0)
            return struct.pack("<4sII", b"glTF", 2, total) + glb
        if path == "/v1/audio/generations":
            secs = json.loads(body)["duration"] / (4 if "audio_short" in f else 1)
            return wav(b"\0" * int(16000 * secs))
        return 404


def serve(fake):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _reply(self, method):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            out = fake.handle(self.path, body, self.headers.get("Content-Type", ""))
            if isinstance(out, tuple):
                raw = json.dumps(out[1]).encode()
                self.send_response(out[0])
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if out == "truncated":  # the connection closes before the promised body
                self.send_response(200)
                self.send_header("Content-Length", "100000")
                self.end_headers()
                self.wfile.write(b"RIFF")
                return
            if isinstance(out, int):
                self.send_response(out)
                self.end_headers()
                self.wfile.write(b'{"error": "boom"}')
                return
            raw = out if isinstance(out, bytes) else json.dumps(out).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            self._reply("GET")

        def do_POST(self):
            self._reply("POST")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.handle_error = lambda *a: None  # a client that gave up on a slow load closes early
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


PLAN = {
    "tts": ["kokoro-v1"],
    "asr": ["Whisper-Large-v3-Turbo"],
    "embeddings": ["nomic-embed"],
    "vision": ["Gemma-4-E4B-it-GGUF"],
    "image": ["SD-Turbo"],
    "3d": ["TRELLIS-3D"],
    "audio": ["ACE-Step-Music"],
}


def run(faults=(), plan=PLAN, all_models=False, notes=None, **kw):
    fake = Fake(faults, **kw)
    srv = serve(fake)
    try:
        with tempfile.TemporaryDirectory() as d:
            client = LemonadeClient(f"http://127.0.0.1:{srv.server_port}", timeout=10)
            client.load_retry_wait_s = 0
            rows = media.run_media(client, plan, d, all_models=all_models, notes=notes)
            files = {p.name for p in Path(d).iterdir()}
        return {r["check"]: r for r in rows}, fake, files, rows
    finally:
        srv.shutdown()
        srv.server_close()


class Pass(unittest.TestCase):
    def test_all_pass_and_files_written(self):
        rows, fake, files, _ = run()
        self.assertEqual(
            {c: r["status"] for c, r in rows.items()}, dict.fromkeys(media.CHECKS, "PASS")
        )
        self.assertTrue(
            {"media.jsonl", "speech.wav", "image.png", "model.glb", "audio.wav"} <= files
        )
        self.assertEqual(set(fake.loads), set(fake.unloads))  # all loaded, all unloaded
        self.assertEqual(rows["speech_roundtrip"]["with"], ["kokoro-v1"])
        self.assertEqual(rows["image_generate"]["target"], "sd-cpp")

    def test_plan_uses_downloaded_labels(self):
        p = media.plan_from_models(CATALOG)
        self.assertEqual(p["image"], ["SD-Turbo"])
        self.assertEqual(sorted(p["vision"]), ["Gemma-4-E4B-it-GGUF", "qwen3vl-it-4b-FLM"])
        self.assertEqual(p["audio"], ["ACE-Step-Music"])


class Fails(unittest.TestCase):
    def assertFails(self, fault, check):
        rows, *_ = run({fault})
        self.assertEqual(rows[check]["status"], "FAIL", rows[check]["detail"])

    def test_each_fault_turns_its_check_red(self):
        for fault, check in (
            ("tts_garble", "speech_roundtrip"),
            ("embed_swap", "embeddings_semantic"),
            ("embed_dims", "embeddings_semantic"),
            ("vision_wrong", "vision_describe"),
            ("vision_wrong", "image_to_text"),
            ("vision_hedge", "vision_describe"),
            ("image_size", "image_generate"),
            ("glb_length", "model3d_generate"),
            ("audio_short", "audio_generate"),
        ):
            with self.subTest(fault=fault):
                self.assertFails(fault, check)

    def test_a_constant_colour_answer_never_passes(self):
        fake = Fake({"vision_always_red"})
        srv = serve(fake)
        try:
            client = LemonadeClient(f"http://127.0.0.1:{srv.server_port}", timeout=10)
            with mock.patch("random.choice", lambda xs: "red"):  # the colour it always says
                status, detail = media.vision_describe(client, "V", None)
            self.assertEqual(status, "FAIL", detail)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_3d_falls_back_to_a_fixed_image_when_generation_fails(self):
        for fault in ("image_empty", "image_garbage"):
            rows, *_ = run({fault})
            self.assertEqual(rows["image_generate"]["status"], "FAIL")
            self.assertEqual(
                rows["model3d_generate"]["status"], "PASS", rows["model3d_generate"]["detail"]
            )

    def test_wav_helpers(self):
        stereo = media_formats.wav_bytes(array("h", [300, 100] * 2400).tobytes(), 24000, channels=2)
        mono = media_formats.to_16k_mono(stereo)
        fmt, data = media_formats.wav_parts(mono)
        self.assertEqual(struct.unpack("<HHI", fmt[:8])[1:], (1, 16000))
        self.assertEqual(set(array("h", data)), {200})
        self.assertAlmostEqual(media_formats.wav_seconds(mono), 0.1, places=3)
        streamed = stereo[:40] + struct.pack("<I", 0) + stereo[44:]  # size field left at 0
        self.assertAlmostEqual(media_formats.wav_seconds(streamed), 0.1, places=3)

    def test_failed_image_skips_image_to_text(self):
        rows, *_ = run({"image_size"})
        self.assertNotIn("image_to_text", rows)

    def test_wer(self):
        self.assertEqual(media_formats.wer("a b c d e", "a b c d e"), 0)
        self.assertAlmostEqual(media_formats.wer("a b c d e", "a x c d"), 0.4)


class Residency(unittest.TestCase):
    def test_preloaded_model_is_left_alone(self):
        rows, fake, *_ = run(loaded=["nomic-embed"], plan={"embeddings": ["nomic-embed"]})
        self.assertEqual(rows["embeddings_semantic"]["status"], "PASS")
        self.assertEqual((fake.loads, fake.unloads), ([], []))
        self.assertIn("nomic-embed", fake.loaded)

    def test_loaded_models_unloaded_even_on_error(self):
        rows, fake, *_ = run({"server_500"})
        self.assertTrue(all(r["status"] == "ERROR" for r in rows.values()))
        self.assertIn("kokoro-v1", fake.loads)
        self.assertEqual(sorted(fake.loads), sorted(fake.unloads))
        self.assertEqual(fake.loaded, {})

    def test_flm_never_loaded(self):
        notes = []
        rows, fake, *_ = run(plan={"vision": ["qwen3vl-it-4b-FLM"]}, notes=notes)
        self.assertNotIn("vision_describe", rows)  # not a candidate by default
        self.assertIn("Not tried: 1 NPU model that is not loaded", notes[0])
        self.assertEqual(fake.loads, [])
        rows, fake, *_ = run(plan={"vision": ["qwen3vl-it-4b-FLM"]}, all_models=True)
        self.assertEqual(rows["vision_describe"]["status"], "ERROR")
        self.assertIn("not run", rows["vision_describe"]["detail"])
        self.assertEqual(fake.loads, [])

    def test_flm_already_resident_is_used_not_unloaded(self):
        rows, fake, *_ = run(loaded=["qwen3vl-it-4b-FLM"], plan={"vision": ["qwen3vl-it-4b-FLM"]})
        self.assertEqual(rows["vision_describe"]["status"], "PASS")
        self.assertEqual((fake.loads, fake.unloads), ([], []))

    def test_full_slot_is_not_evicted(self):
        rows, fake, *_ = run(
            loaded=["gemma4-it-e4b-FLM"],
            plan={"vision": ["Gemma-4-E4B-it-GGUF"]},
            max_models={"llm": 1},
        )
        self.assertIn("would evict gemma4-it-e4b-FLM", rows["vision_describe"]["detail"])
        self.assertEqual(fake.loads, [])
        rows, fake, *_ = run(
            loaded=["gemma4-it-e4b-FLM"],
            plan={"vision": ["Gemma-4-E4B-it-GGUF"]},
            max_models={"llm": 2},
        )
        self.assertEqual(rows["vision_describe"]["status"], "PASS")

    def test_speech_unloads_tts_when_asr_load_is_refused(self):
        rows, fake, *_ = run(
            loaded=["Moonshine"],
            plan={"tts": ["kokoro-v1"], "asr": ["Whisper-Large-v3-Turbo"]},
            max_models={"transcription": 1},
        )
        self.assertEqual(rows["speech_roundtrip"]["status"], "ERROR")
        self.assertIn("would evict Moonshine", rows["speech_roundtrip"]["detail"])
        self.assertEqual((fake.loads, fake.unloads), (["kokoro-v1"], ["kokoro-v1"]))
        self.assertIn("Moonshine", fake.loaded)


class LiveRunFixes(unittest.TestCase):
    """Each test goes red when its fix from the media-1 live run is removed."""

    def test_float_speech_is_sent_as_pcm16_to_every_transcriber(self):
        *_, all_rows = run(
            plan={"tts": ["kokoro-v1"], "asr": ["Whisper-Large-v3-Turbo", "Moonshine"]}
        )
        self.assertEqual(
            {r["model"]: r["status"] for r in all_rows},
            {"Whisper-Large-v3-Turbo": "PASS", "Moonshine": "PASS"},
            [r["detail"] for r in all_rows],
        )

    def test_real_kokoro_float_wav_converts_to_pcm16(self):
        rng = [((i * 7919) % 2001 - 1000) / 1000 * 0.49 for i in range(24000)]
        src = float_wav(rng + [1.5, -1.5] * 12, 24000, 1)  # 1 s plus out of range samples
        fmt, data = media_formats.wav_parts(media_formats.to_16k_mono(src))
        self.assertEqual(struct.unpack("<HHIIHH", fmt[:16]), (1, 1, 16000, 32000, 2, 16))
        pcm = array("h", data)
        self.assertAlmostEqual(len(pcm) / 16000, 24024 / 24000, places=3)
        self.assertIn(32767, pcm)  # clipped, not wrapped
        self.assertIn(-32768, pcm)
        self.assertGreater(max(pcm[:15000]), 15000)  # 0.49 full scale, not zero

    def test_candidates_loaded_first_then_smallest_capped_without_unloaded_npu(self):
        cat = [
            {
                "id": f"V{i}",
                "recipe": "llamacpp",
                "labels": ["vision"],
                "downloaded": True,
                "size": z,
            }
            for i, z in enumerate([20.0, 3.0, 9.0, 1.0, 30.0])
        ] + [
            {
                "id": f"npu{i}-FLM",
                "recipe": "flm",
                "labels": ["vision"],
                "downloaded": True,
                "size": 0.5,
            }
            for i in range(4)
        ]
        plan = {"vision": [m["id"] for m in cat]}
        notes = []
        _, fake, _, all_rows = run(plan=plan, catalog=cat, loaded=["V4"], notes=notes)
        self.assertEqual([r["model"] for r in all_rows], ["V4", "V3", "V1"])
        self.assertIn(
            "vision_describe: Not tried: 4 NPU models that are not loaded "
            "(loading one would evict the NPU's resident model).",
            notes,
        )
        self.assertIn(
            "vision_describe: Not tried: 2 more downloaded models (--all tries every model).", notes
        )
        _, _, _, all_rows = run(plan=plan, catalog=cat, loaded=["V4"], all_models=True)
        self.assertEqual(len(all_rows), 9)
        self.assertNotIn("npu0-FLM", fake.loads)

    def test_memory_guard_refusal_is_error_and_not_retried(self):
        notes = []
        rows, fake, _, all_rows = run(
            plan={"embeddings": ["nomic-embed"]}, refuse=["nomic-embed"], notes=notes
        )
        row = rows["embeddings_semantic"]
        self.assertEqual(row["status"], "ERROR")
        self.assertTrue(
            row["detail"].startswith("server memory guard refused the load: system headroom")
        )
        self.assertEqual(fake.loads, ["nomic-embed"])  # one attempt only
        lines = media.summary_lines(all_rows)
        self.assertEqual(
            lines[-1],
            "0 of 0 modalities passed on at least one model, on local silicon through one Lemonade server.",
        )

    def test_swap_thrash_waits_once_then_retries(self):
        old, media.SWAP_WAIT_S = media.SWAP_WAIT_S, 0
        try:
            rows, fake, *_ = run(plan={"embeddings": ["nomic-embed"]}, thrash={"nomic-embed": 1})
            row = rows["embeddings_semantic"]
            self.assertEqual(row["status"], "PASS", row["detail"])
            self.assertIn("the load of nomic-embed waited 0 s", " ".join(row["notes"]))
            self.assertNotIn("guard", row["detail"])
            self.assertTrue(media.passing("kernel memory stall: PSI some=5.11"))
            self.assertFalse(media.passing("system headroom: 58.8GB available"))
            self.assertEqual(fake.loads, ["nomic-embed", "nomic-embed"])
            rows, fake, *_ = run(plan={"embeddings": ["nomic-embed"]}, thrash={"nomic-embed": 3})
            self.assertEqual(
                rows["embeddings_semantic"]["status"], "PASS"
            )  # through a longer spike
            self.assertEqual(len(fake.loads), 1 + media.SWAP_WAITS)
            rows, fake, *_ = run(plan={"embeddings": ["nomic-embed"]}, thrash={"nomic-embed": 9})
            row = rows["embeddings_semantic"]
            self.assertEqual(row["status"], "ERROR")
            self.assertTrue(
                row["detail"].startswith("server memory guard refused the load: active swap")
            )
            self.assertIn("then gave up", " ".join(row["notes"]))
            self.assertEqual(len(fake.loads), 1 + media.SWAP_WAITS)  # bounded, no more
        finally:
            media.SWAP_WAIT_S = old

    def test_only_image_to_text_plans_image_and_vision(self):
        fake = Fake()
        srv = serve(fake)
        try:
            with tempfile.TemporaryDirectory() as d:
                client = LemonadeClient(f"http://127.0.0.1:{srv.server_port}", timeout=10)
                rows = media.run_media(client, PLAN, d, only={"image_to_text"})
        finally:
            srv.shutdown()
            srv.server_close()
        got = {r["check"]: r["status"] for r in rows}
        self.assertEqual(got, {"image_generate": "PASS", "image_to_text": "PASS"})

    def test_summary_lines_from_rows(self):
        def row(check, model, status, detail):
            return {"check": check, "model": model, "status": status, "detail": detail}

        rows = [
            row("speech_roundtrip", "Moonshine-Medium-Streaming", "ERROR", "HTTP 500: boom"),
            row(
                "speech_roundtrip",
                "Whisper-Large-v3-Turbo",
                "PASS",
                "WER 0.14 via kokoro-v1, heard: The quick brown fox",
            ),
            row("vision_describe", "A", "FAIL", "square was red, answer: Blue"),
            row("vision_describe", "B", "ERROR", media.GUARD + "active swap thrash"),
            row("embeddings_semantic", "E", "ERROR", media.GUARD + "system headroom"),
            row("audio_generate", "M", "PASS", "asked 5s, got 5.0s"),
        ]
        lines = media.summary_lines(rows)
        self.assertEqual(lines[0], "speech: PASS on Whisper-Large-v3-Turbo (WER 0.14)")
        self.assertIn("vision: FAIL on A (square was red)", lines)
        self.assertTrue(any(x.startswith("embeddings: not measured. ERROR on E") for x in lines))
        self.assertEqual(
            lines[-1],
            "2 of 3 modalities passed on at least one model, on local silicon through one Lemonade"
            " server. 1 model and modality pairs failed, listed above.",
        )

    def test_console_prints_not_tried_and_summary(self):
        fake = Fake()
        srv = serve(fake)
        try:
            with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as o:
                media.main(["--server", f"http://127.0.0.1:{srv.server_port}", "--out-dir", d])
        finally:
            srv.shutdown()
            srv.server_close()
        text = o.getvalue()
        self.assertIn("vision_describe: Not tried: 1 NPU model that is not loaded", text)
        self.assertIn("speech: PASS on Whisper-Large-v3-Turbo (WER 0.00)", text)
        self.assertIn(
            "7 of 7 modalities passed on at least one model, on local silicon through one Lemonade server.",
            text,
        )


class ReviewFixes(unittest.TestCase):
    """Each test goes red when its fix from the story and media review is removed."""

    def test_a_reply_of_the_wrong_shape_is_an_error_row_and_later_checks_still_run(self):
        for fault, kind in (("asr_list", "AttributeError"), ("speech_truncated", "IncompleteRead")):
            with self.subTest(fault=fault):
                rows, fake, files, _ = run({fault})
                self.assertEqual(rows["speech_roundtrip"]["status"], "ERROR")
                self.assertIn(kind, rows["speech_roundtrip"]["detail"])
                self.assertEqual(rows["audio_generate"]["status"], "PASS")
                self.assertEqual(sorted(fake.loads), sorted(fake.unloads))

    def test_a_load_the_client_gave_up_on_is_unloaded_when_the_server_finished_it(self):
        old, media.LOAD_TIMEOUT_S = getattr(media, "LOAD_TIMEOUT_S", None), 0.3
        try:
            rows, fake, *_ = run({"slow_load"}, plan={"embeddings": ["nomic-embed"]})
        finally:
            media.LOAD_TIMEOUT_S = old
        self.assertEqual(rows["embeddings_semantic"]["status"], "ERROR")
        self.assertEqual(fake.unloads, ["nomic-embed"])
        self.assertEqual(fake.loaded, {})

    def test_a_tts_that_returns_no_wav_is_charged_to_the_tts_model(self):
        rows, *_ = run(
            {"tts_not_wav"}, plan={"tts": ["kokoro-v1"], "asr": ["Whisper-Large-v3-Turbo"]}
        )
        row = rows["speech_roundtrip"]
        self.assertEqual(
            (row["status"], row["model"], row["target"]), ("FAIL", "kokoro-v1", "kokoro")
        )
        self.assertEqual(row["with"], ["Whisper-Large-v3-Turbo"])

    def test_embeddings_must_rank_every_fixed_set_not_one(self):
        rows, *_ = run({"embed_first_only"}, plan={"embeddings": ["nomic-embed"]})
        self.assertEqual(
            rows["embeddings_semantic"]["status"], "FAIL", rows["embeddings_semantic"]["detail"]
        )

    def test_random_vectors_rarely_pass_embeddings(self):
        class Random:
            def post_json(self, path, payload, timeout=None):
                data = [
                    {"index": i, "embedding": [rng.gauss(0, 1) for _ in range(16)]}
                    for i in range(len(payload["input"]))
                ]
                return {"data": data}

        rng = random.Random(7)
        passed = sum(
            media.embeddings_semantic(Random(), "R", None)[0] == "PASS" for _ in range(400)
        )
        self.assertLess(passed / 400, 0.1)

    def test_image_to_text_fails_a_model_that_says_apple_to_a_blank_picture(self):
        rows, *_ = run(
            {"vision_always_apple"}, plan={"image": ["SD-Turbo"], "vision": ["Gemma-4-E4B-it-GGUF"]}
        )
        self.assertEqual(rows["image_to_text"]["status"], "FAIL", rows["image_to_text"]["detail"])

    def test_guard_reasons_match_by_their_known_prefix(self):
        self.assertTrue(media.passing("active swap thrash: pswpout=6536"))
        self.assertFalse(media.passing("system headroom: 7.3GB available, no swap thrash"))
        self.assertFalse(media.passing("headroom low after a kernel memory stall"))

    def test_a_wait_note_prints_once_per_check_as_a_sentence(self):
        cat = [
            {"id": m, "recipe": "llamacpp", "labels": ["vision"], "downloaded": True, "size": 1.0}
            for m in ("V1", "V2")
        ]
        fake = Fake(catalog=cat, thrash={"V1": 1, "V2": 2})  # different waits, one line
        srv = serve(fake)
        old, media.SWAP_WAIT_S = media.SWAP_WAIT_S, 0
        try:
            with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as o:
                media.main(["--server", f"http://127.0.0.1:{srv.server_port}", "--out-dir", d])
                saved = [json.loads(x) for x in Path(d, "media.jsonl").read_text().splitlines()]
        finally:
            media.SWAP_WAIT_S = old
            srv.shutdown()
            srv.server_close()
        text = o.getvalue()
        self.assertEqual(text.count("passing memory spike"), 1, text)
        self.assertIn("vision_describe: The guard reported a passing memory spike", text)
        self.assertIn("waited (V1 0 s, V2 0 s)", text)
        self.assertNotIn(". the", text)
        self.assertEqual([r["status"] for r in saved], ["PASS", "PASS"])


if __name__ == "__main__":
    unittest.main()
