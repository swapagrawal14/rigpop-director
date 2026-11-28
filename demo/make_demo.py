#!/usr/bin/env python3
"""Builds demo/demo.mp4 (16:9, ~70 s): an agent driving Rigpop Director over MCP, the director's-notes loop,
before/after, and the finished reels. Everything on screen comes from real runs of this repo (the MCP transcript,
lint output, storyboard contact sheet, job progress, director's notes, rendered examples).

    python3 demo/make_demo.py                    # voice from $DEMO_VOICE (default cartesia: CARTESIA_API_KEY + CARTESIA_VOICE_ID)
    python3 demo/make_demo.py --voice edge       # free voice, no key
    python3 demo/make_demo.py --voice cartesia   # re-voice in one command

Needs examples/phone-vs-sleep-en and examples/night-brush-hi rendered first (examples/render_examples.py).
"""
import argparse
import json
import math
import os
import subprocess
import sys
import tempfile

import cv2
import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from rigpop_director import audio as A, brief, catalog, director, tts  # noqa: E402
from rigpop_director.render import common as C  # noqa: E402
import motion as M  # noqa: E402  (vendored)

W, H, FPS = 1280, 720, 24
EX_EN = os.path.join(ROOT, "examples", "phone-vs-sleep-en")
EX_HI = os.path.join(ROOT, "examples", "night-brush-hi")
MONO = os.path.join(catalog.ASSETS, "fonts", "dejavu-sans-mono.ttf")
STYLE = catalog.STYLES["rigpop-pop"]
PINK, YEL = catalog.BRAND["pink"], catalog.BRAND["yellow"]

VO = {
    "lint": "Any agent, like Claude Code, Cursor, Codex or Hark, connects over MCP. Send a vague request, and it "
            "gets back a machine-readable error with the exact fix.",
    "board": "Then it asks for a storyboard. Every scene, engine, prop and camera move, as JSON, plus a contact "
             "sheet the agent can approve or edit.",
    "render": "Make video plans each scene across my engines: painted cutout characters, motion doodle, and "
              "hand-drawn whiteboard. Free voices, in Hindi and English.",
    "notes": "Here's the twist. It watches its own draft, the frames and the audio, and writes director's notes: "
             "static shots, no acting, captions that overflow.",
    "ba": "Then it re-renders only the weak scenes. This draft scored forty-eight. After the notes, one hundred.",
    "out": "The agent gets back a finished reel, a thumbnail, title, captions, and a QA report, plus open notes it "
           "can fix by itself.",
}
INTRO = "Hi, I'm Swapnil. This is Rigpop Director, a video studio built for AI agents, not for humans clicking buttons."
OUTRO = "Rigpop Director. Open source, zero paid APIs. Give your agent a director."


def mono(size):
    return C.font(size, MONO, weight=None)


# ------------------------------------------------------------------ drawing helpers
def terminal(lines, t, box, title="agent  <->  rigpop-director  (MCP, stdio)", size=17, cps=90):
    """lines: [(t_start, text, colour)], typed at cps chars/s. Returns RGBA layer the size of box."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    im = Image.new("RGBA", (w + 12, h + 12), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([10, 10, w + 10, h + 10], 18, fill=(20, 20, 20, 255))
    d.rounded_rectangle([0, 0, w, h], 18, fill=(31, 26, 46, 255), outline=(20, 20, 20, 255), width=5)
    d.rounded_rectangle([0, 0, w, 40], 18, fill=C.hex_rgb(PINK) + (255,), outline=(20, 20, 20, 255), width=5)
    d.rectangle([3, 24, w - 3, 40], fill=C.hex_rgb(PINK) + (255,))
    d.line([(0, 40), (w, 40)], fill=(20, 20, 20, 255), width=5)
    for i, c in enumerate(["#FFFFFF", YEL, "#7FD3F7"]):
        d.ellipse([16 + i * 24, 12, 32 + i * 24, 28], fill=C.hex_rgb(c) + (255,), outline=(20, 20, 20, 255), width=2)
    d.text((100, 9), title, font=C.font(19), fill=(255, 255, 255, 255))
    f = mono(size)
    lh = int(size * 1.45)
    y = 54
    maxc = int((w - 36) / (size * 0.61))
    rows = []
    for (ts, text, col) in lines:
        if t < ts:
            break
        n = int((t - ts) * cps)
        shown = text[:n]
        wrapped = []
        for para in shown.split("\n"):
            while len(para) > maxc:
                wrapped.append(para[:maxc])
                para = "  " + para[maxc:]
            wrapped.append(para)
        rows += [(r, col) for r in wrapped]
    vis = int((h - 70) / lh)
    rows = rows[-vis:]
    for r, col in rows:
        d.text((18, y), r, font=f, fill=C.hex_rgb(col) + (255,))
        y += lh
    if int(t * 2) % 2 == 0:
        d.rectangle([18, y + 2, 18 + size * 0.6, y + size + 2], fill=(255, 217, 74, 255))
    return im


class Video:
    def __init__(self, path, start=0.0):
        self.cap = cv2.VideoCapture(path)
        self.cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
        self.last = None

    def frame(self):
        ok, fr = self.cap.read()
        if ok:
            self.last = fr
        return self.last


def framed(bgr, height, border=6):
    h, w = bgr.shape[:2]
    s = height / h
    im = Image.fromarray(cv2.cvtColor(cv2.resize(bgr, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA),
                                      cv2.COLOR_BGR2RGB)).convert("RGBA")
    out = Image.new("RGBA", (im.width + border * 2 + 10, im.height + border * 2 + 10), (0, 0, 0, 0))
    d = ImageDraw.Draw(out)
    d.rounded_rectangle([10, 10, out.width - 1, out.height - 1], 16, fill=(20, 20, 20, 255))
    d.rounded_rectangle([0, 0, im.width + border * 2, im.height + border * 2], 16, fill=(20, 20, 20, 255))
    out.alpha_composite(im, (border, border))
    return out


def pop(t, t0, dur=0.3):
    u = t - t0
    if u < 0:
        return 0.0
    return 0.2 + 0.8 * C.back(min(1.0, u / dur))


def paste_pop(fr, im, cx, cy, t, t0, rot=0):
    s = pop(t, t0)
    if s <= 0:
        return
    M.paste(fr, M.xform(im, s, s, rot), cx, cy)


# ------------------------------------------------------------------ segments
def seg_lint(t, dur, fr, data):
    lines = data["lint_lines"]
    M.paste(fr, terminal(lines, t, (70, 60, W - 70, 560), size=21, cps=110), W / 2, 60 + 250 + 6)
    st = C.sticker("MACHINE-READABLE ERRORS + FIXES", 30, "#FFFFFF", PINK, rot=-3)
    paste_pop(fr, st, W - 300, 590, t, dur * 0.55)


def seg_board(t, dur, fr, data):
    M.paste(fr, terminal(data["board_lines"], t, (50, 70, 560, 560), size=18), 50 + 255 + 6, 70 + 245 + 6)
    cs = data["contact_sheet"]
    s = pop(t, 1.6, 0.4)
    if s > 0:
        k = 1.0 + 0.05 * max(0.0, t - 2) / dur
        M.paste(fr, M.xform(cs, s * k, s * k, -1.5), 920, 330)
    paste_pop(fr, C.sticker("STORYBOARD-FIRST", 28, "#141414", YEL, rot=3), 1020, 625, t, dur * 0.45)


def seg_render(t, dur, fr, data):
    M.paste(fr, terminal(data["progress_lines"], t, (50, 70, 590, 560), size=18, cps=140), 50 + 270 + 6, 70 + 245 + 6)
    for i, (im, label, col) in enumerate(data["engine_cards"]):
        t0 = dur * (0.30 + 0.14 * i)
        cx = 720 + i * 190
        paste_pop(fr, im, cx, 300 + (i % 2) * 30, t, t0, rot=(-3, 2, -2)[i])
        paste_pop(fr, C.sticker(label, 24, "#FFFFFF" if col == PINK else "#141414", col, rot=(-3, 2, -2)[i]),
                  cx, 530 + (i % 2) * 30, t, t0 + 0.15)


def seg_notes(t, dur, fr, data):
    card_w, card_h = 1000, 470
    im = Image.new("RGBA", (card_w + 12, card_h + 12), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([12, 12, card_w + 11, card_h + 11], 20, fill=(20, 20, 20, 255))
    d.rounded_rectangle([0, 0, card_w, card_h], 20, fill=(255, 252, 244, 255), outline=(20, 20, 20, 255), width=5)
    d.text((28, 18), "DIRECTOR'S NOTES  ·  pass 0  ·  score 48  ·  NEEDS_WORK", font=C.font(28), fill=C.hex_rgb(PINK))
    y = 74
    for i, (code, scene, text) in enumerate(data["notes"]):
        t0 = 0.9 + i * (dur * 0.62 / max(1, len(data["notes"])))
        if t < t0:
            break
        u = min(1.0, (t - t0) / 0.25)
        d.rounded_rectangle([28, y, 28 + 230, y + 36], 10, fill=C.hex_rgb(PINK if code != "CAPTION_OVERFLOW" else "#7FD3F7"),
                            outline=(20, 20, 20, 255), width=3)
        d.text((40, y + 3), code, font=C.font(21), fill=(255, 255, 255) if code != "CAPTION_OVERFLOW" else (20, 20, 20))
        d.text((272, y + 3), scene, font=C.font(22), fill=(20, 20, 20))
        txt = text[: int(len(text) * u)]
        d.text((330, y + 5), txt, font=C.font(19, weight="SemiBold"), fill=(40, 40, 40))
        y += 54
    M.paste(fr, im, W / 2, 330)
    paste_pop(fr, C.sticker("AUTO-FIX: re-render only these scenes", 26, "#141414", YEL, rot=2), 900, 620, t, dur * 0.8)


def seg_ba(t, dur, fr, data):
    v = data["ba_video"].frame()
    if v is not None:
        M.paste(fr, framed(v, 560), W / 2, 330)
    paste_pop(fr, C.sticker("DRAFT 48", 40, "#FFFFFF", "#141414", rot=-4), 190, 300, t, dur * 0.45)
    paste_pop(fr, C.sticker("AFTER NOTES 100", 40, "#141414", YEL, rot=4), W - 190, 300, t, dur * 0.62)


def seg_out(t, dur, fr, data):
    a, b = data["en_video"].frame(), data["hi_video"].frame()
    if a is not None:
        M.paste(fr, framed(a, 540), 220, 320)
    if b is not None:
        M.paste(fr, framed(b, 540), W - 220, 320)
    items = ["final.mp4  (9:16, 35 s)", "thumbnail.jpg", "title · description · #tags", "captions.srt",
             "qa_report.json", "open_notes  ->  the agent"]
    for i, it in enumerate(items):
        col = PINK if i % 2 == 0 else YEL
        paste_pop(fr, C.sticker(it, 24, "#FFFFFF" if col == PINK else "#141414", col, rot=(-2 if i % 2 else 2)),
                  W / 2, 120 + i * 76, t, 0.6 + i * (dur * 0.55 / len(items)))


def seg_hindi(t, dur, fr, data):
    v = data["hi_clip"].frame()
    if v is not None:
        M.paste(fr, framed(v, 600), W / 2, 330)
    paste_pop(fr, C.sticker("हिंदी · Swapnil's own voice", 30, "#FFFFFF", PINK, rot=-4), 280, 150, t, 0.2)
    paste_pop(fr, C.sticker("+ English · free edge voices", 26, "#141414", YEL, rot=3), W - 270, 560, t, 0.8)


# ------------------------------------------------------------------ build
def render_segment(name, fn, vo_text, data, voice, work, plate, extra_audio=None, fixed=None):
    if vo_text:
        v = tts.speak(vo_text, "en", voice=voice)
        a = A.read_wav(v["wav"])
        lead = 0.25
        dur = lead + len(a) / A.SR + 0.45
        words = [{"word": w["word"], "start": w["start"] + lead, "end": w["end"] + lead} for w in v["words"]]
    else:
        a, lead, dur, words = np.zeros(1, np.float32), 0, fixed, []
    n = int(math.ceil(dur * FPS))
    path = os.path.join(work, f"{name}.mp4")
    sink = C.FrameSink(path + ".v.mp4", W, H, FPS, crf=20)
    caps = C.Captions(words, W, H, 0.925, "en", STYLE, chunk=6, size=34) if words else None
    for f in range(n):
        t = f / FPS
        fr = plate.frame(f)
        fn(t, dur, fr, data)
        if caps:
            caps.draw(fr, t)
        sink.write(fr)
    sink.close()
    track = np.zeros(int(dur * A.SR) + 100, np.float32)
    s0 = int(lead * A.SR)
    track[s0:s0 + len(a)] += a[: len(track) - s0]
    if extra_audio is not None:
        m = min(len(track), len(extra_audio))
        track[:m] += extra_audio[:m]
    A.write_wav(path + ".wav", track)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", path + ".v.mp4", "-i", path + ".wav", "-c:v", "copy",
                    "-c:a", "aac", "-ar", "48000", "-shortest", path], check=True)
    return path, dur


def host_clip(script, voice, work, name):
    sb_req = {"script": script, "aspect": "16:9", "voice": voice, "language": "en", "max_passes": 1, "music": False,
              "style": "rigpop-pop", "characters": ["doodle-swapnil"]}
    r = director.make(sb_req, os.path.join(work, name))
    out = os.path.join(work, name + ".mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", r["deliverables"]["video"], "-vf", f"scale={W}:{H},fps={FPS}",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar",
                    "48000", out], check=True)
    return out


def gather():
    data = {}
    bad = brief.lint({"brief": "make a reel about phones and sleep"})
    good = brief.lint(json.load(open(os.path.join(ROOT, "examples", "phone-vs-sleep-en.json"), encoding="utf-8")))
    e = bad["errors"][0]
    data["lint_lines"] = [
        (0.3, '> tools/call lint_brief {"brief": "make a reel about phones and sleep"}', YEL),
        (1.6, '< {"ok": false, "errors": [{"code": "' + e["code"] + '",', "#FF8FC3"),
        (2.3, '     "message": "' + e["message"][:96] + '...",', "#FFFFFF"),
        (3.6, '     "fix": {"set": {"script": [ {"say": "Hook: one punchy line..."}, ... ]}}}]}', "#9BE7A0"),
        (5.4, '> tools/call lint_brief {"script": [7 lines], "aspect": "9:16", "voice": "edge"}', YEL),
        (6.8, f'< {{"ok": true, "scenes": {good["scenes"]}, "estimated_seconds": {good["estimated_seconds"]}}}', "#9BE7A0"),
    ]
    data["board_lines"] = [
        (0.3, "> tools/call storyboard {script, aspect: 9:16}", YEL),
        (1.0, '< {"storyboard": {"scenes": [', "#FFFFFF"),
        (1.4, '   {"id":"s01","engine":"doodle",', "#9BE7A0"),
        (1.8, '    "props":["phone"],"camera":"static"},', "#9BE7A0"),
        (2.3, '   {"id":"s02","engine":"cutout",', "#9BE7A0"),
        (2.7, '    "partner":"aarav","gestures":[..]},', "#9BE7A0"),
        (3.2, '   ... 7 scenes ],', "#FFFFFF"),
        (3.7, ' "contact_sheet": "storyboard.jpg"}', "#FF8FC3"),
        (5.5, "> edit s05 -> locked: true", YEL),
    ]
    job = json.load(open(os.path.join(EX_EN, "result.json"), encoding="utf-8"))
    prog = ["voice 1/7 .. 7/7  (edge, word timings)", "rendered s01 (doodle)", "rendered s02 (cutout)",
            "rendered s03 (cutout)", "rendered s04 (cutout)", "rendered s05 (whiteboard)", "rendered s06 (whiteboard)",
            "rendered s07 (doodle)", "pass 0: score 48 with 11 notes"]
    data["progress_lines"] = [(0.2, '> tools/call make_video {...}  ->  {"job_id": "2026...e4843c"}', YEL),
                              (1.2, '> tools/call get_job {"wait_seconds": 60}', YEL)] + \
        [(1.9 + i * 0.55, "  " + p, "#FFFFFF" if "pass" not in p else "#FF8FC3") for i, p in enumerate(prog)]
    cards = []
    for t, label, col in ((10.0, "cutout", PINK), (1.6, "doodle", YEL), (22.6, "whiteboard", PINK)):
        cap = Video(os.path.join(EX_EN, "final.mp4"), t)
        cards.append((framed(cap.frame(), 300, 5), label, col))
    data["engine_cards"] = cards
    notes = []
    for ln in open(os.path.join(EX_EN, "director_notes.md"), encoding="utf-8"):
        if ln.startswith("- **") and "Pass 1" not in ln:
            code = ln.split("**")[1]
            rest = ln.split("**", 2)[2].strip()
            scene = rest[1:4] if rest.startswith("[") else ""
            text = rest[6:] if scene else rest
            text = text.split(" _(")[0]
            if code not in [n[0] for n in notes] or len(notes) < 4:
                notes.append((code, scene, text[:62] + ("…" if len(text) > 62 else "")))
    order = ["NO_ACTING", "STATIC_SHOT", "LONG_HOLD", "CAPTION_OVERFLOW", "SAME_ENGINE_RUN"]
    notes.sort(key=lambda n: order.index(n[0]) if n[0] in order else 9)
    seen, picked = set(), []
    for n in notes:
        if n[0] not in seen or len(picked) < 3:
            picked.append(n)
            seen.add(n[0])
    data["notes"] = picked[:7]
    cs = Image.open(os.path.join(ROOT, "docs", "storyboard.jpg")).convert("RGBA")
    s = 540 / cs.height
    cs = cs.resize((int(cs.width * s), int(cs.height * s)), Image.LANCZOS)
    data["contact_sheet"] = framed(cv2.cvtColor(np.array(cs.convert("RGB")), cv2.COLOR_RGB2BGR), cs.height, 5)
    return data, job


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", default=os.environ.get("DEMO_VOICE", "cartesia"), choices=["cartesia", "edge", "silent"])
    ap.add_argument("-o", "--out", default=os.path.join(HERE, "demo.mp4"))
    a = ap.parse_args()
    voice = {"provider": a.voice}
    if a.voice == "cartesia":
        voice["language"] = "en"
    work = tempfile.mkdtemp(prefix="rigpop-demo-")
    data, _ = gather()
    plate = C.Plate(W, H, STYLE, seed=5, density=0.55)
    parts = []
    parts.append(host_clip([{"say": INTRO, "engine": "cutout", "gestures": [{"word": 0, "pose": "wave"},
                                                                            {"word": 9, "pose": "point"}],
                             "headline": "RIGPOP DIRECTOR", "props": ["robot", "clapper"], "camera": "push", "locked": True}],
                           voice, work, "intro"))
    for name, fn in (("lint", seg_lint), ("board", seg_board), ("render", seg_render), ("notes", seg_notes)):
        p, _ = render_segment(name, fn, VO[name], data, voice, work, plate)
        parts.append(p)
    data["ba_video"] = Video(os.path.join(EX_EN, "before_after.mp4"), 7.5)
    parts.append(render_segment("ba", seg_ba, VO["ba"], data, voice, work, plate)[0])
    data["en_video"] = Video(os.path.join(EX_EN, "final.mp4"), 0.2)
    data["hi_video"] = Video(os.path.join(EX_HI, "final.mp4"), 3.4)
    parts.append(render_segment("out", seg_out, VO["out"], data, voice, work, plate)[0])
    # Hindi reel with its own audio (Swapnil's Cartesia voice)
    hi_t0, hi_len = 3.4, 5.6
    hw = os.path.join(work, "hi.wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(hi_t0), "-t", str(hi_len), "-i",
                    os.path.join(EX_HI, "final.mp4"), "-ac", "1", "-ar", str(A.SR), hw], check=True)
    data["hi_clip"] = Video(os.path.join(EX_HI, "final.mp4"), hi_t0)
    parts.append(render_segment("hindi", seg_hindi, None, data, voice, work, plate,
                                extra_audio=A.read_wav(hw) * 0.9, fixed=hi_len)[0])
    parts.append(host_clip([{"say": OUTRO, "engine": "doodle", "props": ["clapper", "robot", "star"],
                             "headline": "GIVE YOUR AGENT A DIRECTOR", "locked": True}], voice, work, "outro"))
    # join (re-encode once), music bed under everything, loudnorm
    lst = os.path.join(work, "list.txt")
    open(lst, "w").write("".join(f"file '{p}'\n" for p in parts))
    joined = os.path.join(work, "joined.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-vf", f"fps={FPS}",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar",
                    "48000", joined], check=True)
    vo = os.path.join(work, "vo.wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", joined, "-ac", "1", "-ar", str(A.SR), vo], check=True)
    v = A.read_wav(vo)
    mus = A.music_bed(len(v) / A.SR, seed=11)
    mus = np.pad(mus, (0, max(0, len(v) - len(mus))))[: len(v)]
    mix = v + A.duck(mus, v) * 0.55
    A.write_wav(os.path.join(work, "mix.wav"), mix * 0.8)
    A.loudnorm(os.path.join(work, "mix.wav"), os.path.join(work, "mixn.wav"))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", joined, "-i", os.path.join(work, "mixn.wav"), "-map",
                    "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags",
                    "+faststart", a.out], check=True)
    print(json.dumps({"demo": a.out, **director.probe(a.out), "loudness": A.measure(a.out), "voice": a.voice}))


if __name__ == "__main__":
    main()
