"""Render the demo video with local inference on one Lemonade server (:13305).

Narration: kokoro-v1 (TTS). Title art: SD-Turbo-GGUF. Captions: Whisper-Large-v3-Turbo
transcribing the narration it hears. Terminal shots: VHS replaying committed evidence.
Output: build/video/out/lemonade-engine-check-demo.mp4 plus captions.srt and transcript_check.txt.
Run from the repo root: python3 scripts/make_video.py
"""

import base64
import difflib
import hashlib
import json
import math
import os
import pathlib
import re
import subprocess
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
V = ROOT / "build/video"
OUT = V / "out"
OUT.mkdir(parents=True, exist_ok=True)
API = "http://localhost:13305/api/v1"
VOICE = "am_michael"
W, H, FPS = 1920, 1080, 30
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

ART = {
    "title": "glowing lemon slices on a dark circuit board, cinematic lighting, macro photo, teal and yellow",
    "outro": "a single lemon on a computer chip, soft studio light, dark background, minimal, high detail",
}

SEGMENTS = [
    {
        "id": "00_title",
        "card": ["lemonade-engine-check", "Will my coding agent work on this model and engine?"],
        "art": "title",
        "say": "lemonade engine check. Will my coding agent work on this model and engine? Everything in this video, the voice, the art and the captions, was made by the same Lemonade server it tests.",
    },
    {
        "id": "01_failure",
        "cmd": "scripts/cold_open.sh",
        "say": "I ran lemonade launch codex on Qwen3 0.6B, loaded at 8192 tokens of context. Codex's first request was 8666 tokens, and all Codex saw was a disconnect.",
    },
    {
        "id": "02_tool",
        "cmd": "printf '$ enginecheck check --models qwen3-0.6b --run\\n  (replayed from results/published/try-it-latest/console.txt)\\n\\n'; sed -n 1,5p results/published/try-it-latest/console.txt; echo '   ...'; echo; grep -A3 '^Use for each' results/published/try-it-latest/console.txt",
        "hide_cmd": True,
        "say": "So the checker asks my Lemonade what I have downloaded, runs the same checks on every engine that model has, and tells me which pair to use for tool calls, JSON and chat.",
    },
    {
        "id": "03_report",
        "image": "docs/img/report.png",
        "crop": [0, 0, 1200, 365],
        "heading": "One card per engine, the pick marked",
        "say": "It also writes a report: one card per engine, with the pick for this run marked. It picks the smallest model that passed, then the fastest engine, so it is a starting point, not a pick for a coding agent.",
    },
    {
        "id": "04_success",
        "cmd": "scripts/cold_open.sh --success | head -n 8",
        "say": "Here is Codex on Qwen3 4B at 32768 tokens, a pair the checker calls ready for Codex. Four shell commands, three files counted, exit 0.",
    },
    {
        "id": "04b_agents",
        "card": [
            "Did it predict which agent works?",
            "Loom:   Codex no, failed.   pi, opencode yes, worked",
            "Qwen3-0.6B at 8192:   Codex no, failed.   pi, opencode no, worked",
            "4 of 6 held. Predictions committed before any agent ran",
        ],
        "say": "Then I tested the calls themselves. I committed the checker's call for each agent, then ran Codex, pi and opencode on the same small task. On Loom, Codex failed as predicted, on the route the checker flagged, which Loom answered with model not found, and pi and opencode worked. On Qwen3 0.6B, Codex failed as predicted, but pi and opencode worked where the checker said not ready. On this small task they needed less than its 20 thousand token check. 4 of 6 calls held.",
    },
    {
        "id": "05_humaneval",
        "card": [
            "Local solved as many as cloud",
            "Qwen4-35B-A3B, local through Lemonade:   113 and 112 of 124",
            "deepseek-v4.1-flash, cloud:   113 and 112 of 124",
            "Final answer, 2 runs each, Lemonade 2026.50.3. Local runs allowed zero cloud calls",
        ],
        "say": "Through Lemonade, local Qwen4 35B A3B on Vulkan solved 113 and 112 of 124 HumanEval plus tasks. The cloud model solved 113 and 112, and the local runs were allowed zero cloud calls. On 124 tasks a paired test finds no difference, which rules out a large gap, not a small one.",
    },
    {
        "id": "06_engines",
        "image": "docs/img/matrix.png",
        "crop": [0, 0, 1200, 545],
        "heading": "Local LLM engines on one AMD chip",
        "say": "Lemonade runs these engines on one AMD chip. FastFlowLM on the NPU. llama.cpp on the iGPU with Vulkan and ROCm, and on the CPU. And Loom. The checker asks the server what it has instead of assuming hardware.",
    },
    {
        "id": "07_sweep",
        "image": "docs/img/sweep.png",
        "crop": [0, 262, 1200, 294],
        "heading": "15 model and engine pairs, one endpoint",
        "say": "Because it is one endpoint, I swept 15 model and engine pairs in one pass. On 12 of them, an over-long Responses request came back as a bare data line. I captured it as HTTP 200 on two models. Codex showed only a disconnect for it. On the other 3, Loom and FLM, the same route answered not found as a bare data line too. On 13 of the 15, a streamed Messages tool call starts at block 1. Open pull request 4334, by its code, numbers that call from 0, and I wrote a code test for that on its branch.",
    },
    {
        "id": "08_mcp",
        "cmd": "sed -n 7,10p results/published/mcp-sdk-client.txt",
        "say": "The same checks are an MCP server, I connected the official MCP SDK to it, so a coding agent can ask which local engine passed before it picks one.",
    },
    {
        "id": "09_outro",
        "card": [
            "Run it on your Lemonade",
            "uv tool install git+https://github.com/manderson240/lemonade-engine-check",
            "MIT licensed.   Voice kokoro-v1, art SD-Turbo, captions timed by Whisper",
        ],
        "art": "outro",
        "say": "Voice by kokoro, art by SD Turbo, captions timed by Whisper, all on this Lemonade server. The checker is MIT licensed. Run it on your Lemonade.",
    },
]


def post(path, body, timeout=600):
    """POST to Lemonade, waiting out a memory-guard 503 (admission refused) a few times."""
    for attempt in range(6):
        req = urllib.request.Request(
            API + path, json.dumps(body).encode(), {"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code != 503 or attempt == 5:
                raise
            time.sleep(20 * (attempt + 1))


def run(cmd, **kw):
    subprocess.run(cmd, check=True, **kw)


def duration(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]
    )
    return float(out)


SPOKEN = [
    ("lemonade engine check", "lemonade engine check"),
    ("llama.cpp", "llama C P P"),
    ("llama-server", "llama server"),
    ("lemond", "lemon D"),
    ("ROCm", "rock M"),
    ("FastFlowLM", "Fast Flow L M"),
    ("HRX", "H R X"),
    ("Qwen3 0.6B", "Kwen 3, zero point 6 B"),
    ("Qwen3 4B", "Kwen 3, 4 B"),
    ("20 thousand", "twenty thousand"),
    ("Qwen4 35B A3B", "Kwen 4, 35 B, A 3 B"),
    ("SD Turbo", "S D Turbo"),
    ("MCP", "M C P"),
]


def spoken(text):
    for a, b in SPOKEN:
        text = text.replace(a, b)
    return text


def tts(seg):
    key = hashlib.sha1((VOICE + spoken(seg["say"])).encode()).hexdigest()[:8]
    wav = V / f"{seg['id']}_{key}.wav"
    if not wav.exists():
        wav.write_bytes(
            post(
                "/audio/speech",
                {
                    "model": "kokoro-v1",
                    "input": spoken(seg["say"]),
                    "voice": VOICE,
                    "response_format": "wav",
                },
            )
        )
    return wav


def art(name):
    png = V / f"art_{name}.png"
    if not png.exists():
        d = json.loads(
            post(
                "/images/generations",
                {
                    "model": "SD-Turbo-GGUF",
                    "prompt": ART[name],
                    "size": "512x512",
                    "n": 1,
                    "response_format": "b64_json",
                },
            )
        )
        png.write_bytes(base64.b64decode(d["data"][0]["b64_json"]))
    return png


def esc(t):
    return t.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\u2019")


def ffmpeg_still(src_args, vf, dur, out):
    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            *src_args,
            "-vf",
            vf,
            "-t",
            f"{dur:.2f}",
            "-r",
            str(FPS),
            "-pix_fmt",
            "yuv420p",
            str(out),
        ]
    )


def card_video(seg, dur, out):
    """Title line plus smaller lines, over blurred SD-Turbo art or a plain dark background."""
    lines = seg["card"]
    n = len(lines)
    y0 = H // 2 - 60 - 34 * (n - 1)
    texts = [
        f"drawtext=fontfile={FONT_B}:text='{esc(lines[0])}':fontcolor=white:fontsize=76:"
        f"x=(w-text_w)/2:y={y0}:shadowcolor=black:shadowx=3:shadowy=3"
    ]
    for k, line in enumerate(lines[1:], 1):
        color = "#ffe066" if seg.get("art") else "white"
        texts.append(
            f"drawtext=fontfile={FONT}:text='{esc(line)}':fontcolor={color}:fontsize=42:"
            f"x=(w-text_w)/2:y={y0 + 60 + 68 * k}:shadowcolor=black:shadowx=2:shadowy=2"
        )
    if seg.get("art"):
        src = ["-loop", "1", "-i", str(art(seg["art"]))]
        base = (
            f"scale={W}:{W},crop={W}:{H},boxblur=6:1,eq=brightness=-0.25,"
            f"zoompan=z='min(zoom+0.0006,1.08)':d={int(dur * FPS)}:s={W}x{H}:fps={FPS},"
        )
    else:
        src = ["-f", "lavfi", "-i", f"color=c=#1e1e2e:s={W}x{H}:r={FPS}"]
        base = ""
    ffmpeg_still(src, base + ",".join(texts), dur, out)


def image_video(seg, dur, out):
    """A committed image, optionally cropped, under an optional heading, clear of the caption band."""
    img = ROOT / seg["image"]
    top = 130 if seg.get("heading") else 40
    avail = H - top - 250
    crop = ""
    if seg.get("crop"):
        x, y, cw, ch = seg["crop"]
        crop = f"crop={cw}:{ch}:{x}:{y},"
    vf = (
        f"{crop}scale={W - 120}:{avail}:force_original_aspect_ratio=decrease,"
        f"pad={W}:{H}:(ow-iw)/2:{top}:color=#1e1e2e"
    )
    if seg.get("heading"):
        vf += (
            f",drawtext=fontfile={FONT_B}:text='{esc(seg['heading'])}':fontcolor=white:fontsize=54:"
            f"x=(w-text_w)/2:y=44"
        )
    ffmpeg_still(["-loop", "1", "-i", str(img)], vf, dur, out)


def term_video(seg, dur, out):
    """VHS replay of a committed file. hide_cmd runs the command off camera (it starts with clear)."""
    raw = V / f"{seg['id']}_raw.mp4"
    tape = V / f"{seg['id']}.tape"
    cmd = seg["cmd"]
    assert "`" not in cmd
    head = (
        f'Output "{raw}"\nSet FontSize {seg.get("font", 32)}\nSet Width {W}\nSet Height {H}\n'
        'Set Theme "Catppuccin Mocha"\nSet TypingSpeed 12ms\nSet Padding 40\n'
        f'Hide\nType "cd {ROOT} && clear"\nEnter\n'
    )
    if seg.get("hide_cmd"):
        body = f"Type `clear; {cmd}`\nEnter\nSleep 800ms\nShow\nSleep {dur + 1:.1f}s\n"
    else:
        body = f"Show\nType `{cmd}`\nSleep 300ms\nEnter\nSleep {dur + 1:.1f}s\n"
    tape.write_text(head + body)
    run(["vhs", str(tape)], env={**os.environ, "VHS_NO_SANDBOX": "true"}, stdout=subprocess.DEVNULL)
    ffmpeg_still(
        ["-i", str(raw)], f"fps={FPS},scale={W}:{H},tpad=stop_mode=clone:stop_duration=5", dur, out
    )


def srt_time(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def norm(t):
    return re.sub(r"[^a-z0-9 ]", "", t.lower().replace("-", " ")).split()


def align_captions(script, tr, base):
    """Script words, timed by Whisper's word timestamps (unmatched words interpolated)."""
    words = [w for sg in tr.get("segments", []) for w in sg.get("words", [])]

    def key(t):
        return re.sub(r"[^a-z0-9]", "", t.lower())

    disp = script.split()
    heard = [key(w["word"]) for w in words]
    t0 = [None] * len(disp)
    sm = difflib.SequenceMatcher(None, [key(d) for d in disp], heard, autojunk=False)
    for a, b, n in sm.get_matching_blocks():
        for k in range(n):
            t0[a + k] = (words[b + k]["start"], words[b + k]["end"])
    end = words[-1]["end"] if words else 1.0
    known = [i for i, t in enumerate(t0) if t]
    for i in range(len(disp)):
        if t0[i] is None:
            lo = max([k for k in known if k < i], default=None)
            hi = min([k for k in known if k > i], default=None)
            ts = t0[lo][1] if lo is not None else 0.0
            te = t0[hi][0] if hi is not None else end
            span = (hi if hi is not None else len(disp)) - (lo if lo is not None else -1)
            pos = i - (lo if lo is not None else -1)
            x = ts + (te - ts) * pos / span
            t0[i] = (x, x)
    lines, sent = [], []
    for i, d in enumerate(disp):
        sent.append(i)
        if d.endswith((".", "?")) or i == len(disp) - 1:
            chars = len(" ".join(disp[j] for j in sent))
            n = max(1, math.ceil(chars / 44))
            target = chars / n
            cur, acc = [], 0
            for j in sent:
                cur.append(j)
                acc += len(disp[j]) + 1
                if acc >= target and j != sent[-1]:
                    lines.append(cur)
                    cur, acc = [], 0
            if cur:
                lines.append(cur)
            sent = []
    out = []
    for k, ln in enumerate(lines):
        a = t0[ln[0]][0]
        b = t0[lines[k + 1][0]][0] if k + 1 < len(lines) else max(t0[ln[-1]][1], a) + 0.6
        out.append((base + a, base + max(b, a + 0.5), " ".join(disp[j] for j in ln)))
    return out


def main():
    parts, offset, srt, check = [], 0.0, [], []
    for seg in SEGMENTS:
        wav = tts(seg)
        speech = duration(wav)
        dur = speech + 1.0
        vid = V / f"{seg['id']}_v.mp4"
        if "card" in seg:
            card_video(seg, dur, vid)
        elif "image" in seg:
            image_video(seg, dur, vid)
        else:
            term_video(seg, dur, vid)
        part = V / f"{seg['id']}_av.mp4"
        run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(vid),
                "-i",
                str(wav),
                "-filter_complex",
                "[1:a]adelay=400|400,apad[a]",
                "-map",
                "0:v",
                "-map",
                "[a]",
                "-t",
                f"{dur:.2f}",
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-crf",
                "20",
                "-c:a",
                "aac",
                "-ar",
                "48000",
                "-ac",
                "2",
                str(part),
            ]
        )
        parts.append(part)
        # Whisper writes the captions from what it hears in this segment's narration.
        for attempt in range(6):
            tr = json.loads(
                subprocess.check_output(
                    [
                        "curl",
                        "-s",
                        "-m",
                        "300",
                        f"{API}/audio/transcriptions",
                        "-F",
                        "model=Whisper-Large-v3-Turbo",
                        "-F",
                        f"file=@{wav}",
                        "-F",
                        "response_format=verbose_json",
                    ]
                )
            )
            if "segments" in tr:
                break
            time.sleep(20 * (attempt + 1))
        else:
            raise RuntimeError(f"transcription failed: {tr}")
        srt.extend(align_captions(seg["say"], tr, offset + 0.4))
        heard = " ".join(s["text"].strip() for s in tr.get("segments", []))
        ratio = difflib.SequenceMatcher(None, norm(seg["say"]), norm(heard)).ratio()
        check.append(
            f"{seg['id']}  word match {ratio:.2f}\n  script: {seg['say']}\n  heard:  {heard}\n"
        )
        offset += dur
        print(seg["id"], f"{dur:.1f}s", f"match {ratio:.2f}", flush=True)
    (OUT / "captions.srt").write_text(
        "\n".join(
            f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{t}\n" for i, (a, b, t) in enumerate(srt, 1)
        )
    )
    (OUT / "transcript_check.txt").write_text("\n".join(check))
    lst = V / "parts.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in parts))
    joined = V / "joined.mp4"
    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(lst),
            "-c",
            "copy",
            str(joined),
        ]
    )
    final = OUT / "lemonade-engine-check-demo.mp4"
    style = "FontName=DejaVu Sans,FontSize=20,PrimaryColour=&H00FFFFFF,BackColour=&H99000000,BorderStyle=4,MarginV=28"
    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-i",
            str(joined),
            "-vf",
            f"subtitles={OUT / 'captions.srt'}:force_style='{style}'",
            "-c:v",
            "libx264",
            "-crf",
            "20",
            "-preset",
            "medium",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(final),
        ]
    )
    print("wrote", final, f"{duration(final):.1f}s")


if __name__ == "__main__":
    main()
