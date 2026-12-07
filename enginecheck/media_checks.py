"""One function per modality. Each sends real requests through the Lemonade server and returns
(status, detail), scored by a program, not a model."""

from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

from .checks import BASE, FAIL, PASS, _strip_think
from .client import _HEADERS, LemonadeClient, ServerError
from .media_formats import (
    cosine,
    glb_meshes,
    multipart,
    png,
    png_size,
    to_16k_mono,
    wav_seconds,
    wer,
)

SENTENCE = "The quick brown fox jumps over the lazy dog near the quiet river bank."
WER_MAX = 0.2
# (sentence, paraphrase, unrelated): a model passes only if every paraphrase is closer than its
# unrelated sentence, so random vectors pass one time in 16 rather than one in 2
TRIPLES = [
    (
        "A cat is sleeping on the warm windowsill.",
        "On the sunny window ledge, a kitten is napping.",
        "The stock market fell sharply after the bank report.",
    ),
    (
        "The chef chopped onions for the soup.",
        "The cook was dicing an onion to make a stew.",
        "The spacecraft entered orbit around Mars.",
    ),
    (
        "Heavy rain flooded the streets overnight.",
        "Overnight downpours left the roads under water.",
        "She practiced the violin for two hours.",
    ),
    (
        "The team won the championship game.",
        "They took the title by winning the final match.",
        "The library extended its opening hours.",
    ),
]
COLOURS = {"red": (220, 20, 20), "green": (20, 180, 20), "blue": (20, 40, 220)}
IMAGE_PROMPT = "a single bright red apple on a plain white table"
# deployment label in /api/v1/models -> plan key, and plan key -> health `type` slot


def post_raw(client: LemonadeClient, path: str, data: bytes, ctype: str, timeout=None) -> bytes:
    """POST any body, return the raw reply. Used for multipart uploads and binary replies."""
    req = urllib.request.Request(
        client.base + path,
        data=data,
        method="POST",
        headers={**_HEADERS, "Content-Type": ctype},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout or client.timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise ServerError(e.code, e.read().decode(errors="replace")) from None


def speech_roundtrip(client, tts, asr, out: Path) -> tuple[str, str]:
    # docs/api/openai.md POST /v1/audio/speech: kokoro-v1 encodes wav, voices include af_sky
    audio = post_raw(
        client,
        "/v1/audio/speech",
        json.dumps(
            {
                "model": tts,
                "input": SENTENCE,
                "voice": "af_sky",
                "response_format": "wav",
            }
        ).encode(),
        "application/json",
    )
    (out / "speech.wav").write_bytes(audio)
    if not wav_seconds(audio):  # the speaker failed, so the row is charged to it
        return FAIL, f"{tts} did not return a WAV file ({len(audio)} bytes)", tts
    # docs/api/openai.md POST /v1/audio/transcriptions: multipart, `file` as WAV, `model`
    body, ctype = multipart(
        {"model": asr, "language": "en", "response_format": "json"},
        {"file": ("speech.wav", to_16k_mono(audio), "audio/wav")},
    )
    text = json.loads(post_raw(client, "/v1/audio/transcriptions", body, ctype)).get("text", "")
    score = wer(SENTENCE, text)
    return (
        PASS if score <= WER_MAX else FAIL
    ), f"WER {score:.2f} via {tts}, heard: {text.strip()[:100]}"


def embeddings_semantic(client, model, out) -> tuple[str, str]:
    # docs/api/openai.md POST /v1/embeddings: input as an array, data[i].embedding floats
    body = client.post_json(
        "/v1/embeddings",
        {"model": model, "input": [s for t in TRIPLES for s in t], "encoding_format": "float"},
    )
    vecs = [d["embedding"] for d in sorted(body.get("data") or [], key=lambda d: d.get("index", 0))]
    dims = {len(v) for v in vecs}
    if len(vecs) != 3 * len(TRIPLES) or len(dims) != 1 or 0 in dims:
        want = 3 * len(TRIPLES)
        got = f"got {len(vecs)} with sizes {sorted(dims)}"
        return FAIL, f"expected {want} vectors of one size, {got}"
    sims = [(cosine(a, b), cosine(a, c)) for a, b, c in zip(*[iter(vecs)] * 3, strict=False)]
    won = sum(para > off for para, off in sims)
    para, off = min(sims, key=lambda x: x[0] - x[1])
    return (PASS if won == len(sims) else FAIL), (
        f"{dims.pop()} dims, paraphrase closer in {won} of {len(sims)} sets, "
        f"closest set paraphrase {para:.3f}, unrelated {off:.3f}"
    )


def ask_image(client, model, image: bytes, question: str) -> str:
    # docs/api/openai.md chat completions image input: image_url content part with a data URL
    url = "data:image/png;base64," + base64.b64encode(image).decode()
    body, _ = client.chat(
        {
            **BASE,
            "model": model,
            "max_tokens": 512,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": question},
                        {"type": "image_url", "image_url": {"url": url}},
                    ],
                }
            ],
        }
    )
    msg = (body.get("choices") or [{}])[0].get("message") or {}
    return _strip_think(msg.get("content") or msg.get("reasoning_content") or "")


def vision_describe(client, model, out) -> tuple[str, str]:
    """One square of each colour, asked in turn: a constant answer cannot pass."""
    answers, right = [], 0
    for colour in sorted(COLOURS):
        answer = ask_image(
            client,
            model,
            png(128, 128, COLOURS[colour]),
            "What colour is this square? Answer with one word.",
        )
        right += {c for c in COLOURS if re.search(rf"\b{c}\b", answer.lower())} == {colour}
        answers.append(f"{colour} square: {answer.strip()[:30]}")
    return (PASS if right == len(COLOURS) else FAIL), (
        f"named {right} of {len(COLOURS)} colours, " + ", ".join(answers)
    )


def image_generate(client, model, out, size: int = 512) -> tuple[str, str]:
    # docs/api/openai.md POST /v1/images/generations: size WIDTHxHEIGHT, b64_json only, SD-Turbo steps 4
    body = client.post_json(
        "/v1/images/generations",
        {
            "model": model,
            "prompt": IMAGE_PROMPT,
            "size": f"{size}x{size}",
            "steps": 4,
            "seed": 42,
            "response_format": "b64_json",
        },
        timeout=1800,
    )
    blob = base64.b64decode(((body.get("data") or [{}])[0]).get("b64_json") or "")
    (out / "image.png").write_bytes(blob)
    got = png_size(blob)
    return (PASS if got == (size, size) else FAIL), f"asked {size}x{size}, got {got or 'no PNG'}"


def _says_apple(answer: str) -> bool:
    a = answer.lower()
    return bool(re.search(r"\bapples?\b", a)) and not re.search(r"\b(?:no|not|none)\b", a)


def image_to_text(client, model, out) -> tuple[str, str]:
    """The generated apple must be named, and a blank control picture must not be, since the
    question itself leads toward a fruit."""
    question = "What fruit is in this picture? Answer with one word."
    answer = ask_image(client, model, (out / "image.png").read_bytes(), question)
    blank = ask_image(client, model, png(128, 128, (255, 255, 255)), question)
    ok = _says_apple(answer) and not _says_apple(blank)
    return (
        PASS if ok else FAIL
    ), f"answer {_said(answer, 60)}, blank picture control {_said(blank, 40)}"


def _one_line(e: Exception) -> str:
    return " ".join(str(e).split())[:300]


def _said(text: str, n: int) -> str:
    """What the model answered, quoted, so a reply of None reads as the word it wrote."""
    text = " ".join(text.split())
    return f'said "{text[:n]}"' if text else "said nothing"


def model3d_generate(client, model, out) -> tuple[str, str]:
    # docs/api/lemonade.md POST /v1/3d/generations: base64 image, resolution 512, reply is .glb
    src = out / "image.png"
    image = src.read_bytes() if src.exists() else b""
    if not png_size(image):  # no usable generated image, so send a fixed one
        image = png(256, 256, COLOURS["red"])
    blob = post_raw(
        client,
        "/v1/3d/generations",
        json.dumps(
            {
                "model": model,
                "image": base64.b64encode(image).decode(),
                "resolution": 512,
                "seed": 42,
            }
        ).encode(),
        "application/json",
        timeout=3600,
    )
    (out / "model.glb").write_bytes(blob)
    meshes = glb_meshes(blob)
    return (PASS if meshes else FAIL), f"{meshes or 0} meshes in a {len(blob)} byte GLB"


def audio_generate(client, model, out, seconds: float = 5.0) -> tuple[str, str]:
    # docs/api/lemonade.md POST /v1/audio/generations: prompt, duration, response_format wav
    blob = post_raw(
        client,
        "/v1/audio/generations",
        json.dumps(
            {
                "model": model,
                "prompt": "calm acoustic guitar, slow tempo",
                "duration": seconds,
                "seed": 42,
                "response_format": "wav",
            }
        ).encode(),
        "application/json",
        timeout=3600,
    )
    (out / "audio.wav").write_bytes(blob)
    got = wav_seconds(blob)
    ok = got is not None and abs(got - seconds) <= 0.5 * seconds
    return (PASS if ok else FAIL), f"asked {seconds:g}s, got {f'{got:.1f}s' if got else 'no WAV'}"
