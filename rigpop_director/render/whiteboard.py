"""Whiteboard engine: hand-drawn draw-on (video-director-skill motion2d/handdrawn.py InkDrawOn).

The headline is hand-lettered on, then the prop is drawn along its real strokes (ink first, colour washes in),
with a marker following the pen tip, on paper with grain. Steps get a number badge.
"""
import math
import re

import numpy as np
from PIL import Image, ImageDraw

from .. import catalog
from . import common as C
import motion as M  # vendored
import handdrawn as HD  # vendored

NUM_RE = re.compile(r"^\s*(?:step\s*)?(\d+)[.):]?\s*", re.I)


def marker(k):
    w, h = int(34 * k), int(170 * k)
    im = Image.new("RGBA", (w + 8, h + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    ow = max(3, int(4 * k))
    d.rounded_rectangle([4, 4, w + 4, h * 0.72], int(10 * k), fill=C.hex_rgb(catalog.BRAND["pink"]) + (255,),
                        outline=(20, 20, 20, 255), width=ow)
    d.rectangle([4, h * 0.30, w + 4, h * 0.40], fill=(255, 255, 255, 255), outline=(20, 20, 20, 255), width=ow)
    d.polygon([(4, h * 0.72), (w + 4, h * 0.72), (w / 2 + 4, h + 2)], fill=(250, 240, 220, 255), outline=(20, 20, 20, 255))
    d.polygon([(w / 2 - 3 * k + 4, h * 0.93), (w / 2 + 3 * k + 4, h * 0.93), (w / 2 + 4, h + 2)], fill=(20, 20, 20, 255))
    im = im.rotate(-28, resample=Image.BICUBIC, expand=True)
    return im


def badge(num, k, style):
    r = int(46 * k)
    im = Image.new("RGBA", (2 * r + 10, 2 * r + 10), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse([5, 5, 2 * r + 5, 2 * r + 5], fill=C.hex_rgb(catalog.BRAND["yellow"]) + (255,), outline=(20, 20, 20, 255),
              width=max(4, int(6 * k)))
    t = C.text_layer(str(num), int(54 * k), fill="#141414", stroke="#141414", stroke_px=1)
    im.alpha_composite(t, (int(r + 5 - t.width / 2), int(r + 5 - t.height / 2) - int(3 * k)))
    return im


def render(scene, ctx, sink):
    W, H, fps, n = ctx["W"], ctx["H"], ctx["fps"], ctx["n_frames"]
    style = dict(ctx["style"])
    portrait = H > W
    k = min(W, H) / 720
    dur = n / fps
    plate = C.Plate(W, H, {**style, "bg": "#F6F1E6", "paper": 1}, seed=ctx["seed"] + 21, kind="paper",
                    density=scene.get("marks", 0.35))
    hl = (scene.get("headline") or "").strip()
    m = NUM_RE.match(scene.get("say", ""))
    num = scene.get("step") or (m.group(1) if m else None)
    lines, size, _ = C.wrap_fit(hl, W * (0.80 if portrait else 0.48), int((80 if portrait else 70) * k),
                                min_size=int(34 * k), max_lines=2)
    lh = int(size * 1.2)
    txt = Image.new("RGBA", (int(W * 0.9), lh * len(lines) + int(30 * k)), (0, 0, 0, 0))
    for i, l in enumerate(lines):
        t = C.text_layer(l, size, fill=style.get("accent", catalog.BRAND["pink"]), stroke="#141414",
                         stroke_px=max(4, size // 10))
        txt.alpha_composite(t, (int((txt.width - t.width) / 2), i * lh))
    T = HD.InkDrawOn(txt, order="reading", fill_lag=0.3)
    prop = (scene.get("props") or ["bulb"])[0]
    pim = Image.open(catalog.prop_path(prop)).convert("RGBA")
    ps = (W * 0.5 if portrait else H * 0.52) / max(pim.size)
    pim = pim.resize((int(pim.width * ps), int(pim.height * ps)), Image.LANCZOS)
    P = HD.InkDrawOn(pim, order="size", fill_lag=0.35)
    mk = marker(k)
    bd = badge(num, k, style) if num else None

    txt_c = (W / 2, H * 0.20) if portrait else (W * 0.70, H * 0.30)
    prop_c = (W / 2, H * 0.50) if portrait else (W * 0.27, H * 0.50)
    a_txt = (0.05, min(1.6, dur * 0.35))
    a_prop = (a_txt[1] + 0.1, min(a_txt[1] + 0.1 + 2.2, dur * 0.85))
    caps = C.Captions(ctx["words"], W, H, 0.80 if portrait else 0.86, ctx["lang"], style,
                      chunk=scene.get("caption_words", 4)) if ctx["captions"] else None

    def prog(t, a):
        return min(1.0, max(0.0, (t - a[0]) / max(0.01, a[1] - a[0])))

    sfx = [(a_txt[0], "pen"), (a_prop[0], "pen")]
    for f in range(n):
        t = f / fps
        drawing = int(t * 12)
        fr = plate.frame(f)
        if bd is not None:
            s = C.back(min(1.0, t / 0.3))
            M.paste(fr, M.xform(bd, s, s), txt_c[0] - (W * 0.36 if portrait else W * 0.25), txt_c[1] - size * 0.9)
        pt = prog(t, a_txt)
        lay = T.frame(pt) if pt < 1 else txt
        lay = HD.boil(lay, drawing // 2, amp=0.9 * k + 0.2)
        M.paste(fr, lay, *txt_c)
        pp = prog(t, a_prop)
        if pp > 0:
            lay = P.frame(pp) if pp < 1 else pim
            bob = math.sin(t * 2.2) * 6 * k if pp >= 1 else 0
            M.paste(fr, HD.boil(lay, drawing // 2, amp=0.9 * k + 0.2), prop_c[0], prop_c[1] + bob)
        tip = None
        if 0 < pt < 1:
            tp = T.tip(pt)
            if tp:
                tip = (txt_c[0] - txt.width / 2 + tp[0], txt_c[1] - txt.height / 2 + tp[1])
        elif 0 < pp < 1:
            tp = P.tip(pp)
            if tp:
                tip = (prop_c[0] - pim.width / 2 + tp[0], prop_c[1] - pim.height / 2 + tp[1])
        if tip:
            # marker drawn with its nib (bottom-left after rotation) on the tip
            M.paste(fr, mk, tip[0] + mk.width * 0.5 - 6 * k, tip[1] - mk.height * 0.5 + 6 * k)
        fr = C.camera(fr, t, dur, scene.get("camera", "static"), focus=(prop_c[0] / W, prop_c[1] / H))
        if caps:
            caps.draw(fr, t)
        fr = HD.grain(fr, 0, strength=0.6).astype(np.float32)
        if ctx.get("finish"):
            fr = ctx["finish"](fr, f)
        sink.write(fr)
    return {"caption_overflow": caps.overflow if caps else 0, "props": 1, "sfx": sfx}
