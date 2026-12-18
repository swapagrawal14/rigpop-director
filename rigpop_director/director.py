"""The director: request -> storyboard -> voice -> per-scene render -> assemble -> critic -> notes loop -> deliverables.

Scenes render to their own clips (cached by content hash), so the notes loop re-renders only the scenes the
critic flagged and re-joins the cut. Hard cuts between scenes, always (Rigpop rule: no cross-fades).
"""
import copy
import hashlib
import json
import math
import os
import shutil
import subprocess
import time

import numpy as np
from PIL import Image, ImageDraw

from . import __version__, audio as A, brief as B, catalog, critic, planner, tts
from . import probe as output_probe
from .errors import DirectorError, issue
from .safepath import safe_join
from .render import common as C
from .render import cutout, doodle, whiteboard, external

ENGINE_FN = {"cutout": cutout.render, "doodle": doodle.render, "whiteboard": whiteboard.render,
             "vidliboom": external.render_vidliboom}
LEAD, TAIL = 0.22, 0.38


def _code_fingerprint():
    """Clip-cache key part: changes whenever any renderer's code changes, so stale clips are never reused."""
    h = hashlib.sha1()
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "render")
    for f in sorted(os.listdir(d)):
        if f.endswith(".py"):
            h.update(open(os.path.join(d, f), "rb").read())
    return h.hexdigest()[:10]


CODE_FP = _code_fingerprint()


class StopRender(Exception):
    pass


class StillSink:
    def __init__(self, at):
        self.at, self.n, self.frame = at, 0, None

    def write(self, fr):
        if self.n == self.at:
            self.frame = np.clip(np.rint(fr), 0, 255).astype(np.uint8)
            raise StopRender()
        self.n += 1


def _log(cb, msg, **kw):
    if cb:
        cb(msg, **kw)


def frame_size(sb):
    return (catalog.HD if sb.get("hd") else catalog.ASPECTS)[sb["aspect"]]


def _hash(*objs):
    h = hashlib.sha1()
    for o in objs:
        h.update(json.dumps(o, sort_keys=True, ensure_ascii=False, default=str).encode())
    return h.hexdigest()[:14]


# ------------------------------------------------------------------ voice
def voice_scenes(sb, cb=None):
    lang = sb["language"]
    out = {}
    for i, sc in enumerate(sb["scenes"]):
        _log(cb, f"voice {i + 1}/{len(sb['scenes'])}", stage="voice", scene=sc["id"])
        v = tts.speak(sc["say"], lang=lang, speaker=sc.get("speaker"), voice=sb["voice"])
        a = A.read_wav(v["wav"])
        lead = LEAD + (0.12 if i == 0 else 0)
        dur = lead + len(a) / A.SR + TAIL
        words = [{"word": w["word"], "start": round(w["start"] + lead, 3), "end": round(w["end"] + lead, 3)}
                 for w in v["words"]]
        out[sc["id"]] = {"wav": v["wav"], "audio": a, "words": words, "lead": lead, "duration": dur,
                         "provider": v["provider"]}
    return out


def _prop_times(sc, words):
    times = []
    for j, p in enumerate(sc.get("props") or []):
        keys = catalog.PROP_WORDS.get(p, [])
        t = None
        for w in words:
            if planner.clean(w["word"]) in keys:
                t = max(0.08, w["start"] - 0.1)
                break
        times.append(t if t is not None else 0.12 + 0.6 * j)
    if times:
        times[0] = min(times[0], 0.35) if sc["engine"] == "doodle" else times[0]
    return times


def scene_ctx(sb, sc, v, W, H):
    fps = sb["fps"]
    n = int(math.ceil(v["duration"] * fps))
    a = np.zeros(int(v["duration"] * A.SR) + A.SR, np.float32)
    s0 = int(v["lead"] * A.SR)
    a[s0:s0 + len(v["audio"])] = v["audio"][: len(a) - s0]
    if v["provider"] == "silent":
        lv, zc = A.synth_words(v["words"], v["duration"], fps)
    else:
        lv, zc = A.envelope(a, fps, n)
    lv = np.pad(lv, (0, max(0, n - len(lv))))[:n]
    zc = np.pad(zc, (0, max(0, n - len(zc))))[:n]
    style = catalog.STYLES[sc.get("style") or sb["style"]]
    finish = None
    if style.get("grain", 0) > 0 and sc["engine"] != "whiteboard":
        import handdrawn as HD
        g = min(1.0, style["grain"] / 6)
        finish = lambda fr, f: HD.grain(fr, 0, strength=g).astype(np.float32)  # noqa: E731
    return {"W": W, "H": H, "fps": fps, "n_frames": n, "style": style, "lang": sb["language"],
            "captions": sb.get("captions", True), "seed": sb.get("seed", 7), "words": v["words"],
            "lead": v["lead"], "lv": lv, "shapes": A.mouth_shapes(lv, zc), "finish": finish}


def render_scene(sb, sc, v, W, H, clip_dir, cb=None):
    sc = dict(sc)
    if not sc.get("prop_times"):
        sc["prop_times"] = _prop_times(sc, v["words"])
    key = _hash(__version__, CODE_FP, sc, sb["fps"], W, H, sb.get("captions"), sb["language"], v["words"], v["duration"], os.path.basename(v["wav"]),
                sb.get("seed"), sb["style"])
    path = safe_join(clip_dir, f"{sc['id']}-{key}.mp4", what=f"scene {sc['id']!r} clip")
    meta_p = path + ".json"
    if os.path.exists(path) and os.path.exists(meta_p):
        m = json.load(open(meta_p))
        m["cached"] = True
        m["first_render_seconds"] = m.get("seconds_to_render")  # what it cost when it was first rendered
        m["seconds_to_render"] = 0.0
        return m
    ctx = scene_ctx(sb, sc, v, W, H)
    fn = ENGINE_FN.get(sc["engine"])
    if fn is None:
        raise DirectorError([issue("E_ENGINE_UNAVAILABLE", f"engine '{sc['engine']}' cannot render here",
                                   f"scene {sc['id']}", {"or_set": {"engine": "cutout"}})])
    t0 = time.time()
    sink = C.FrameSink(path + ".part.mp4", W, H, sb["fps"])
    try:
        info = fn(sc, ctx, sink) or {}
    except Exception:
        sink.close()
        raise
    stats = sink.close()
    os.replace(path + ".part.mp4", path)
    m = {"id": sc["id"], "clip": path, "engine": sc["engine"], "duration": ctx["n_frames"] / sb["fps"],
         "frames": ctx["n_frames"], "stats": stats, "render": {k: v2 for k, v2 in info.items() if k != "sfx"},
         "sfx": info.get("sfx", []), "seconds_to_render": round(time.time() - t0, 1), "cached": False}
    json.dump(m, open(meta_p, "w"))
    _log(cb, f"rendered {sc['id']} ({sc['engine']}) in {m['seconds_to_render']} s", stage="render", scene=sc["id"])
    return m


def still(sb, sc, v, W, H, at=0.6):
    sc = dict(sc)
    sc["prop_times"] = _prop_times(sc, v["words"])
    ctx = scene_ctx(sb, sc, v, W, H)
    k = min(ctx["n_frames"] - 1, int(ctx["n_frames"] * at))
    sink = StillSink(k)
    try:
        ENGINE_FN[sc["engine"]](sc, ctx, sink)
    except StopRender:
        pass
    return sink.frame


# ------------------------------------------------------------------ assemble
SFX = {"pop": A.sfx_pop, "whoosh": A.sfx_whoosh, "pen": A.sfx_pen}


def assemble(sb, metas, voices, out_path, work):
    order = [s["id"] for s in sb["scenes"]]
    lst = os.path.join(work, "concat.txt")
    with open(lst, "w") as f:
        for sid in order:
            f.write(f"file '{os.path.abspath(metas[sid]['clip'])}'\n")
    vid = os.path.join(work, "video.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", vid],
                   check=True)
    total = sum(metas[s]["frames"] for s in order) / sb["fps"]
    n = int(total * A.SR) + A.SR // 2
    vo = np.zeros(n, np.float32)
    fx = np.zeros(n, np.float32)
    t = 0.0
    timeline = []
    for sid in order:
        v = voices[sid]
        s0 = int((t + v["lead"]) * A.SR)
        seg = v["audio"][: max(0, n - s0)]
        vo[s0:s0 + len(seg)] += seg
        for (st, kind) in metas[sid].get("sfx", []):
            snd = SFX.get(kind, A.sfx_pop)()
            p = int((t + st) * A.SR)
            if 0 <= p < n:
                e = min(n, p + len(snd))
                fx[p:e] += snd[: e - p] * (0.35 if kind != "pen" else 0.6)
        timeline.append({"id": sid, "start": round(t, 3), "end": round(t + metas[sid]["frames"] / sb["fps"], 3)})
        t += metas[sid]["frames"] / sb["fps"]
    mix = vo + fx
    if sb.get("music", True):
        mus = A.music_bed(n / A.SR, seed=sb.get("seed", 7))
        mus = np.pad(mus, (0, max(0, n - len(mus))))[:n]
        mix += A.duck(mus, vo) * (0.8 if vo.any() else 1.6)
    raw = os.path.join(work, "mix.wav")
    A.write_wav(raw, mix * 0.7)
    norm = os.path.join(work, "mix_norm.wav")
    A.loudnorm(raw, norm)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", vid, "-i", norm, "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart", out_path],
                   check=True)
    return {"seconds": round(total, 2), "timeline": timeline}


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size:stream=width,height,codec_name",
                        "-of", "json", path], capture_output=True, text=True)
    d = json.loads(r.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s.get("width")), {})
    return {"duration": float(d.get("format", {}).get("duration", 0)), "bytes": int(d.get("format", {}).get("size", 0)),
            "width": v.get("width"), "height": v.get("height")}


# ------------------------------------------------------------------ deliverables
def srt(sb, voices, metas, path):
    def ts(x):
        ms = int(round(x * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    lines, t, k = [], 0.0, 1
    for sc in sb["scenes"]:
        ws = voices[sc["id"]]["words"]
        ch = sc.get("caption_words", 4)
        for i in range(0, len(ws), ch):
            g = ws[i:i + ch]
            lines += [str(k), f"{ts(t + g[0]['start'])} --> {ts(t + g[-1]['end'] + 0.1)}",
                      " ".join(w["word"] for w in g), ""]
            k += 1
        t += metas[sc["id"]]["frames"] / sb["fps"]
    open(path, "w", encoding="utf-8").write("\n".join(lines))


def thumbnail(sb, voices, path, W, H):
    """Clean still (no captions, no headline) of the first character scene at a gesture, plus the title."""
    pick = next((s for s in sb["scenes"] if s["engine"] == "cutout" and s.get("gestures")), None) or \
        next((s for s in sb["scenes"] if s["engine"] == "cutout"), None) or sb["scenes"][0]
    sc = dict(pick, headline="", camera="static")
    at = 0.6
    if sc.get("gestures") and voices[sc["id"]]["words"]:
        ws = voices[sc["id"]]["words"]
        g = sc["gestures"][0]
        t = ws[min(len(ws) - 1, int(g["word"]))]["start"] + 0.5
        at = min(0.95, t / voices[sc["id"]]["duration"])
    fr = still(dict(sb, captions=False), sc, voices[sc["id"]], W, H, at=at)
    im = Image.fromarray(fr[..., ::-1]).convert("RGBA")
    k = min(W, H) / 720
    lines, size, _ = C.wrap_fit(sb["title"], W * 0.78, int(70 * k), max_lines=3)
    y = H * (0.05 if H > W else 0.06)
    for i, l in enumerate(lines):
        if i % 2 == 0:
            st = C.sticker(l, size, "#FFFFFF", catalog.BRAND["pink"], rot=-3)
        else:
            st = C.sticker(l, size, "#141414", catalog.BRAND["yellow"], rot=2, text_stroke=catalog.BRAND["yellow"])
        im.alpha_composite(st, (int((W - st.width) / 2), int(y)))
        y += st.height * 0.84
    im.convert("RGB").save(path, quality=90)


HASHTAGS = {"en": ["#animation", "#explainer", "#reels", "#shorts", "#rigpop"],
            "hi": ["#hindi", "#animation", "#reels", "#shorts", "#rigpop"]}


def copy_meta(sb):
    say = " ".join(s["say"] for s in sb["scenes"])
    first = sb["scenes"][0]["say"]
    rest = [s["say"] for s in sb["scenes"][1:3]]
    desc = first + "\n\n" + " ".join(rest) + "\n\nMade with Rigpop Director, an agent-native video studio."
    tags = list(HASHTAGS.get(sb["language"], HASHTAGS["en"]))
    for p in {p for s in sb["scenes"] for p in s.get("props") or []}:
        tags.append("#" + p)
    return {"title": sb["title"][:90], "description": desc, "hashtags": tags[:10], "words": len(say.split())}


def before_after(draft, final, path, W, H, s0, s1):
    """Side-by-side: draft (left) vs after director's notes (right), labelled, final audio."""
    lab = os.path.join(os.path.dirname(path), "_labels")
    os.makedirs(lab, exist_ok=True)
    k = min(W, H) / 720
    for name, text, col in (("l", f"DRAFT  {s0}", "#FFFFFF"), ("r", f"AFTER NOTES  {s1}", catalog.BRAND["yellow"])):
        st = C.sticker(text, int(34 * k), "#141414", col)
        st.save(os.path.join(lab, name + ".png"))
    hw = W // 2 // 2 * 2
    hh = int(H * hw / W) // 2 * 2
    fc = (f"[0:v]scale={hw}:{hh}[a];[1:v]scale={hw}:{hh}[b];[a][2:v]overlay=(W-w)/2:16[a2];"
          f"[b][3:v]overlay=(W-w)/2:16[b2];[a2][b2]hstack=inputs=2[v]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", draft, "-i", final, "-i", os.path.join(lab, "l.png"),
                    "-i", os.path.join(lab, "r.png"), "-filter_complex", fc, "-map", "[v]", "-map", "1:a?",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", path], check=True)
    shutil.rmtree(lab, ignore_errors=True)


def contact_sheet(sb, stills, path, W, H):
    n = len(stills)
    cols = min(4, n) if H > W else min(3, n)
    rows = math.ceil(n / cols)
    tw = 300 if H > W else 420
    th = int(tw * H / W)
    pad, cap = 16, 92
    sheet = Image.new("RGB", (cols * (tw + pad) + pad, rows * (th + cap + pad) + pad + 70), catalog.BRAND["yellow"])
    d = ImageDraw.Draw(sheet)
    d.text((pad, 18), f"STORYBOARD  {sb['title']}"[:70], font=C.font(30), fill=(20, 20, 20))
    for i, (sc, fr) in enumerate(zip(sb["scenes"], stills)):
        x = pad + (i % cols) * (tw + pad)
        y = 70 + pad + (i // cols) * (th + cap + pad)
        im = Image.fromarray(fr[..., ::-1]).resize((tw, th))
        d.rectangle([x - 4, y - 4, x + tw + 4, y + th + cap], fill=(20, 20, 20))
        sheet.paste(im, (x, y))
        d.rectangle([x, y + th, x + tw, y + th + cap - 4], fill=(255, 255, 255))
        d.text((x + 8, y + th + 4), f"{sc['id']} · {sc['engine']} · {sc.get('camera', 'static')}",
               font=C.font(20), fill=catalog.BRAND["pink"])
        txt = sc["say"]
        lines, _, _ = C.wrap_fit(txt, tw - 16, 17, min_size=15, max_lines=3)
        for j, l in enumerate(lines[:3]):
            d.text((x + 8, y + th + 30 + j * 19), l, font=C.font(16, weight="SemiBold"), fill=(20, 20, 20))
    sheet.save(path, quality=88)


# ------------------------------------------------------------------ entry points
def prepare(request):
    if request.get("storyboard"):
        sb = copy.deepcopy(request["storyboard"])
        if isinstance(sb, dict):
            for k, v in B.DEFAULTS.items():
                if k in ("aspect", "style", "voice", "fps", "hd", "captions", "music", "seed"):
                    sb.setdefault(k, request.get(k) if request.get(k) is not None else v)
            if isinstance(sb.get("voice"), str):
                sb["voice"] = {"provider": sb["voice"]}
            for i, s in enumerate(sb.get("scenes") or []):
                s.setdefault("style", sb["style"])
                s.setdefault("speaker", "doodle-swapnil")
                s.setdefault("id", f"s{i + 1:02d}")
            sb.setdefault("language", B.detect_lang([s.get("say", "") for s in sb.get("scenes") or []]))
        errs = planner.validate_storyboard(sb)
        if not errs and sb["aspect"] not in catalog.ASPECTS:
            errs.append(issue("E_BAD_ASPECT", "unsupported aspect", "storyboard.aspect", {"pick_one": list(catalog.ASPECTS)}))
        if errs:
            raise DirectorError(errs)
        sb.setdefault("title", planner.derive_title(sb["scenes"], sb["language"]))
        try:
            mp = max(0, min(3, int(request.get("max_passes", 2))))
        except (TypeError, ValueError):
            mp = 2
        req = {"max_passes": mp, "director_notes": request.get("director_notes", True),
               "target_seconds": request.get("target_seconds")}
        return sb, req
    req, issues = B.normalize(request)
    errs = [i for i in issues if i["severity"] == "error"]
    if errs:
        raise DirectorError(issues)
    return planner.plan(req), req


def storyboard(request, out_dir, cb=None, with_stills=True):
    """Storyboard-first mode: plan + quick timing + one still per scene. No final render."""
    sb, req = prepare(request)
    os.makedirs(out_dir, exist_ok=True)
    W, H = frame_size(sb)
    preview = dict(sb, voice={"provider": "silent"})
    res = {"ok": True, "mode": "storyboard", "storyboard": sb,
           "estimated_seconds": round(sum(B.est_seconds(s["say"], sb["language"]) + LEAD + TAIL for s in sb["scenes"]), 1)}
    if with_stills:
        voices = voice_scenes(preview, cb)
        stills = [still(preview, sc, voices[sc["id"]], W, H) for sc in sb["scenes"]]
        cs = os.path.join(out_dir, "storyboard.jpg")
        contact_sheet(sb, stills, cs, W, H)
        res["contact_sheet"] = cs
    json.dump(sb, open(os.path.join(out_dir, "storyboard.json"), "w"), ensure_ascii=False, indent=1)
    res["storyboard_path"] = os.path.join(out_dir, "storyboard.json")
    res["next"] = ("Edit any scene field (say, engine, style, props, camera, gestures, headline, caption_words) "
                   "and call make_video with {\"storyboard\": <this storyboard>}. Set \"locked\": true on a scene "
                   "to stop the critic from changing it.")
    return res


def make(request, out_dir, cb=None):
    """Full pipeline. Returns a result dict with every deliverable path."""
    t_start = time.time()
    sb, req = prepare(request)
    os.makedirs(out_dir, exist_ok=True)
    clip_dir = os.path.join(tts.CACHE, "clips")  # shared, content-hashed: revisions reuse unchanged scenes
    work = os.path.join(out_dir, "work")
    os.makedirs(clip_dir, exist_ok=True)
    os.makedirs(work, exist_ok=True)
    W, H = frame_size(sb)
    json.dump(sb, open(os.path.join(out_dir, "storyboard.draft.json"), "w"), ensure_ascii=False, indent=1)
    voices = voice_scenes(sb, cb)

    passes = []
    max_passes = int(req.get("max_passes", 2)) if req.get("director_notes", True) else 0
    cur = sb
    draft_path = os.path.join(out_dir, "draft.mp4")
    final_path = os.path.join(out_dir, "final.mp4")
    for p in range(max_passes + 1):
        metas = {sc["id"]: render_scene(cur, sc, voices[sc["id"]], W, H, clip_dir, cb) for sc in cur["scenes"]}
        target = draft_path if p == 0 else os.path.join(work, f"pass{p}.mp4")
        asm = assemble(cur, metas, voices, target, work)
        loud = A.measure(target)
        rep = critic.review(cur, metas, loud, req.get("target_seconds"))
        entry = {"pass": p, "report": rep, "video": target, "seconds": asm["seconds"], "storyboard": cur,
                 "metas": metas, "timeline": asm["timeline"], "loudness": loud}
        passes.append(entry)
        _log(cb, f"pass {p}: rule score {rep['rule_score']} with {len(rep['notes'])} notes", stage="critic",
             rule_score=rep["rule_score"], score=rep["rule_score"])
        if p == max_passes or rep["auto_fixable"] == 0:
            break
        nxt, changed = critic.apply_notes(cur, rep)
        if not changed:
            break
        entry["applied"] = True
        entry["rerendered"] = changed
        cur = nxt
    best = max(passes, key=lambda e: (e["report"]["rule_score"], e["pass"]))
    shutil.copy(best["video"], final_path)
    deliver = {"video": final_path}
    if len(passes) > 1:
        ba = os.path.join(out_dir, "before_after.mp4")
        before_after(draft_path, final_path, ba, W, H, passes[0]["report"]["rule_score"], best["report"]["rule_score"])
        deliver["before_after"] = ba
        deliver["draft"] = draft_path
    sb_final = best["storyboard"]
    json.dump(sb_final, open(os.path.join(out_dir, "storyboard.json"), "w"), ensure_ascii=False, indent=1)
    thumb = os.path.join(out_dir, "thumbnail.jpg")
    thumbnail(sb_final, voices, thumb, W, H)
    deliver["thumbnail"] = thumb
    srt_p = os.path.join(out_dir, "captions.srt")
    srt(sb_final, voices, best["metas"], srt_p)
    deliver["captions"] = srt_p
    meta = copy_meta(sb_final)
    notes_md = os.path.join(out_dir, "director_notes.md")
    open(notes_md, "w", encoding="utf-8").write(critic.notes_markdown(passes))
    deliver["director_notes"] = notes_md
    _log(cb, "probing the final file", stage="probe")
    oprobe = output_probe.run(final_path, storyboard=sb_final)  # independent: never feeds the notes loop
    rule, draft_rule = best["report"]["rule_score"], passes[0]["report"]["rule_score"]
    # which scene clips were reused from the content-hashed cache vs rendered, per pass
    cache = {"passes": [{"pass": e["pass"],
                         "cached": sorted(s for s, m in e["metas"].items() if m.get("cached")),
                         "rendered": sorted(s for s, m in e["metas"].items() if not m.get("cached")),
                         "render_seconds": {s: m.get("seconds_to_render") for s, m in e["metas"].items()
                                            if not m.get("cached")}} for e in passes]}
    qa = {"verdict": best["report"]["verdict"], "rule_score": rule, "draft_rule_score": draft_rule,
          "score": rule, "draft_score": draft_rule,  # backward-compatible aliases of the rule scores
          "rule_score_note": "critic rules; the same rules drive the auto-fixes. See output_probe for the "
                             "independent check of the final file.",
          "output_probe": oprobe, "passes": [
              {"pass": e["pass"], "rule_score": e["report"]["rule_score"], "score": e["report"]["rule_score"],
               "notes": e["report"]["notes"], "rerendered": e.get("rerendered", []), "loudness": e["loudness"]}
              for e in passes],
          "scenes": {sid: {"engine": m["engine"], "seconds": round(m["duration"], 2), "cached": bool(m.get("cached")),
                           "seconds_to_render": m.get("seconds_to_render"), **m["stats"]}
                     for sid, m in best["metas"].items()},
          "render_cache": cache, "probe": probe(final_path), "loudness": best["loudness"],
          "open_notes": [n for n in best["report"]["notes"] if not n["auto"]]}
    qa_p = os.path.join(out_dir, "qa_report.json")
    json.dump(qa, open(qa_p, "w"), ensure_ascii=False, indent=1)
    deliver["qa_report"] = qa_p
    res = {"ok": True, "mode": "final", **meta, "deliverables": deliver, "seconds": best["seconds"],
           "engines_used": sorted({s["engine"] for s in sb_final["scenes"]}), "language": sb_final["language"],
           "aspect": sb_final["aspect"],
           "qa": {k: qa[k] for k in ("verdict", "rule_score", "draft_rule_score", "score", "draft_score")},
           "output_probe": {k: oprobe.get(k) for k in ("pass", "failed", "checks", "error") if k in oprobe},
           "scenes": {sid: {k: qa["scenes"][sid][k] for k in ("cached", "seconds_to_render")} for sid in qa["scenes"]},
           "open_notes": qa["open_notes"], "render_seconds": round(time.time() - t_start, 1),
           "voice_provider": sb_final["voice"].get("provider", "edge")}
    json.dump(res, open(os.path.join(out_dir, "result.json"), "w"), ensure_ascii=False, indent=1)
    return res


def revoice(out_dir, voice, cb=None):
    """Re-voice a finished job with another provider (e.g. cartesia) and re-run the pipeline on its storyboard."""
    sb = json.load(open(os.path.join(out_dir, "storyboard.json"), encoding="utf-8"))
    sb["voice"] = voice
    return make({"storyboard": sb, "max_passes": 1}, out_dir, cb)
