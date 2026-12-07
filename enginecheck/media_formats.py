"""File formats the media checks build and read: multipart bodies, PNG, WAV, GLB, plus the
word error rate and cosine similarity. Standard library only, no network."""

from __future__ import annotations

import json
import math
import re
import struct
import uuid
import zlib
from array import array


def multipart(fields: dict, files: dict) -> tuple[bytes, str]:
    b = uuid.uuid4().hex
    out = b"".join(
        f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        for k, v in fields.items()
    )
    for k, (name, blob, ctype) in files.items():
        out += (
            (
                f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{name}"\r\n'
                f"Content-Type: {ctype}\r\n\r\n"
            ).encode()
            + blob
            + b"\r\n"
        )
    return out + f"--{b}--\r\n".encode(), f"multipart/form-data; boundary={b}"


def png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """A solid colour RGB PNG, built with zlib and struct only."""

    def chunk(kind, data):
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    rows = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def png_size(blob: bytes) -> tuple[int, int] | None:
    if blob[:8] != b"\x89PNG\r\n\x1a\n" or blob[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", blob[16:24])


def wav_parts(blob: bytes) -> tuple[bytes, bytes] | None:
    """The fmt and data chunks of a WAV file, or None when it is not one."""
    if blob[:4] != b"RIFF" or blob[8:12] != b"WAVE":
        return None
    i, fmt, data = 12, None, None
    while i + 8 <= len(blob):
        kind, n = blob[i : i + 4], struct.unpack("<I", blob[i + 4 : i + 8])[0]
        body = blob[i + 8 : i + 8 + n] if n else blob[i + 8 :]  # 0 is a streaming placeholder
        if kind == b"fmt ":
            fmt = body
        elif kind == b"data":
            data = body
            break
        i += 8 + n + (n & 1)
    return (fmt, data) if fmt and len(fmt) >= 16 and data is not None else None


def wav_seconds(blob: bytes) -> float | None:
    parts = wav_parts(blob)
    rate = struct.unpack("<I", parts[0][8:12])[0] if parts else 0  # bytes per second
    return len(parts[1]) / rate if rate else None


def wav_bytes(pcm: bytes, rate: int, channels: int = 1) -> bytes:
    fmt = struct.pack("<HHIIHH", 1, channels, rate, rate * 2 * channels, 2 * channels, 16)
    body = b"WAVEfmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", len(pcm)) + pcm
    return b"RIFF" + struct.pack("<I", len(body)) + body


MIN_RATE = 8000  # the lowest common speech rate (telephone audio)
MAX_16K_SAMPLES = 16000 * 600  # 10 minutes at 16 kHz, far above the one sentence spoken here


def to_16k_mono(blob: bytes) -> bytes:
    """16 bit PCM (format tag 1) mono at 16 kHz, resampled by linear interpolation. Lemonade
    documents that rate for realtime transcription (docs/api/openai.md WS /realtime). Kokoro
    speaks 32 bit float (format tag 3) at 24 kHz, and Moonshine answers HTTP 500 to anything but
    format tag 1, so float samples are scaled and clipped to int16 here."""
    fmt, data = wav_parts(blob) or (None, None)
    if not fmt:
        return blob
    tag, ch, rate, _, _, bits = struct.unpack("<HHIIHH", fmt[:16])
    if tag == 0xFFFE and len(fmt) >= 26:  # WAVE_FORMAT_EXTENSIBLE names the real tag later
        tag = struct.unpack("<H", fmt[24:26])[0]
    code = {(1, 16): "h", (3, 32): "f", (3, 64): "d"}.get((tag, bits))
    if not code or not ch or not rate:
        return blob
    if (code, ch, rate) == ("h", 1, 16000) and fmt[:2] == b"\x01\x00":
        return blob
    # The rate comes from the WAV header the speaker sent. A tiny rate would blow a few samples
    # up into a huge upload, so refuse it, and refuse any result longer than the cap.
    if rate < MIN_RATE:
        raise ValueError(f"WAV sample rate {rate} Hz is below {MIN_RATE} Hz")
    frames = len(data) // (struct.calcsize(code) * ch)
    if frames * 16000 / rate > MAX_16K_SAMPLES:
        raise ValueError(
            f"WAV resampled to 16 kHz would be over {MAX_16K_SAMPLES // 16000} seconds long"
        )
    raw = array(code)
    width = raw.itemsize * ch
    raw.frombytes(data[: len(data) // width * width])
    s = raw if code == "h" else array("h", (max(-32768, min(32767, round(x * 32768))) for x in raw))
    mono = [sum(s[i : i + ch]) // ch for i in range(0, len(s), ch)] or [0]
    out = array("h")
    for k in range(int(len(mono) * 16000 / rate)):
        x = k * rate / 16000
        j, f = int(x), x - int(x)
        out.append(round(mono[j] * (1 - f) + mono[min(j + 1, len(mono) - 1)] * f))
    return wav_bytes(out.tobytes(), 16000)


def glb_meshes(blob: bytes) -> int | None:
    """Mesh count of a glTF binary file whose header length matches its size, else None."""
    if len(blob) < 20:
        return None
    magic, version, length = struct.unpack("<4sII", blob[:12])
    n, kind = struct.unpack("<II", blob[12:20])
    if magic != b"glTF" or version != 2 or length != len(blob) or kind != 0x4E4F534A:
        return None
    try:
        return len(json.loads(blob[20 : 20 + n]).get("meshes") or [])
    except ValueError:
        return None


def wer(ref: str, hyp: str) -> float:
    r, h = (re.findall(r"[a-z0-9']+", s.lower()) for s in (ref, hyp))
    row = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        prev, row[0] = row[0], i
        for j, hw in enumerate(h, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (rw != hw))
    return row[-1] / max(1, len(r))


def cosine(a: list[float], b: list[float]) -> float:
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b, strict=False)) / (na * nb) if na and nb else 0.0
