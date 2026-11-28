"""Doodle engine: Pinterest-style motion doodle (vid-shark / video-director-skill motion2d/doodle.py).

A hero sticker prop slams in on its keyword with squash and stretch, a sunburst turns behind it, the
headline lands word by word, secondary props pop on their keywords, everything boils like it was redrawn.
"""
import math

import numpy as np
from PIL import Image, ImageDraw

from .. import catalog
from . import common as C
import motion as M  # vendored
import doodle as D  # vendored


def sunburst(size, style, rays=16):
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = size / 2
    col = C.hex_rgb(style.get("accent", catalog.BRAND["pink"]))
    for i in range(rays):
        if i % 2:
            continue
        a0 = 2 * math.pi * i / rays
        a1 = 2 * math.pi * (i + 1) / rays
        d.polygon([(c, c), (c + c * math.cos(a0), c + c * math.sin(a0)), (c + c * math.cos(a1), c + c * math.sin(a1))],
                  fill=col + (70,))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, size - 1, size - 1], fill=255)
    a = np.array(im)
    a[..., 3] = (a[..., 3].astype(np.float32) * (np.array(mask) / 255.0)).astype(np.uint8)
    return Image.fromarray(a)


def render(scene, ctx, sink):
    W, H, fps, n = ctx["W"], ctx["H"], ctx["fps"], ctx["n_frames"]
    style = ctx["style"]
    portrait = H > W
    k = min(W, H) / 720
    plate = C.Plate(W, H, style, seed=ctx["seed"] + 11, density=scene.get("marks", 1.2))
    props = scene.get("props") or ["star"]
    times = scene.get("prop_times") or [0.1 + 0.45 * i for i in range(len(props))]
    hero_size = (0.56 * W) if portrait else 0.30 * W
    ims = []
    for i, p in enumerate(props[:3]):
        im = Image.open(catalog.prop_path(p)).convert("RGBA")
        s = (hero_size if i == 0 else hero_size * 0.42) / max(im.size)
        ims.append(im.resize((int(im.width * s), int(im.height * s)), Image.LANCZOS))
    hero_c = (W / 2, H * 0.47) if portrait else (W * 0.30, H * 0.48)
    side = ([(W * 0.17, H * 0.30), (W * 0.83, H * 0.64)] if portrait else [(W * 0.13, H * 0.22), (W * 0.47, H * 0.75)])
    burst = sunburst(int(hero_size * 1.7), style)

    hl = (scene.get("headline") or "").strip()
    hl_words = hl.split()
    max_w = W * (0.86 if portrait else 0.42)
    lines, size, _ = C.wrap_fit(hl, max_w, int((84 if portrait else 76) * k), min_size=int(36 * k), max_lines=2)
    fill = "#FFFFFF"
    word_ims = []  # (line, image)
    for li, line in enumerate(lines):
        for w in line.split():
            word_ims.append((li, C.text_layer(w, size, fill=fill, stroke=style["ink"], stroke_px=max(4, size // 9))))
    # lay words out
    lh = int(size * 1.18)
    hl_y0 = H * 0.17 if portrait else H * 0.30
    hl_x = W / 2 if portrait else W * 0.70
    pos = []
    for li in range(len(lines)):
        row = [im for (l, im) in word_ims if l == li]
        tot = sum(im.width for im in row) - (len(row) - 1) * size * 0.12
        x = hl_x - tot / 2
        for im in row:
            pos.append((x + im.width / 2, hl_y0 + li * lh))
            x += im.width - size * 0.12
    hl_t0 = scene.get("headline_time", 0.35)
    stagger = 0.11

    caps = C.Captions(ctx["words"], W, H, 0.80 if portrait else 0.86, ctx["lang"], style,
                      chunk=scene.get("caption_words", 4)) if ctx["captions"] else None
    sfx = [(times[0], "whoosh"), (times[0] + 0.22, "pop")] + [(hl_t0 + i * stagger, "pop") for i in range(0, len(pos), 2)]
    sfx += [(t, "pop") for t in times[1:3]]
    for f in range(n):
        t = f / fps
        th = C.hold_t(t, fps, style)
        fr = plate.frame(f)
        u0 = t - times[0]
        if u0 >= 0:
            bs = min(1.0, u0 / 0.4)
            b = burst.rotate(th * 18, resample=Image.BILINEAR)
            if bs < 1:
                b = b.resize((max(1, int(b.width * bs)), max(1, int(b.height * bs))))
            M.paste(fr, b, *hero_c)
        for i, (im, t0) in enumerate(zip(ims, times)):
            u = t - t0
            if u < 0:
                continue
            if i == 0:
                if u < 0.22:
                    s = 0.15 + 0.85 * C.back(u / 0.22)
                    sx, sy = s * 0.9, s * 1.12
                    D.speed_lines(fr, (hero_c[0], hero_c[1] - hero_size * 0.1), 90, u, n=4, length=150 * k, spread=110 * k)
                else:
                    sx, sy = M.squash(u - 0.22, amt=0.12, freq=17, damp=5)
                    dy, bx, by = D.bounce(th, period=1.6, height=14 * k, amt=0.05)
                    sx, sy = sx * bx, sy * by
                lay = D.line_boil(M.xform(im, sx, sy, math.sin(th * 1.7) * 4), f, amp=style.get("boil", 1.0) * 1.2 * k + 0.3)
                yy = hero_c[1] + (0 if u < 0.22 else dy)
                M.paste(fr, lay, hero_c[0], yy)
            else:
                s = 0.2 + 0.8 * C.back(min(1.0, u / 0.28))
                lay = M.xform(im, s, s, math.sin(th * 2.2 + i) * 8)
                px, py = side[(i - 1) % len(side)]
                M.paste(fr, lay, px, py + math.sin(th * 2.5 + i) * 9 * k)
        for i, ((li, im), (x, y)) in enumerate(zip(word_ims, pos)):
            u = t - (hl_t0 + i * stagger)
            if u < 0:
                continue
            if u < 0.2:
                s = 0.25 + 0.75 * C.back(u / 0.2)
                sx = sy = s
            else:
                sx, sy = M.squash(u - 0.2, amt=0.09, freq=22, damp=7)
            wob = math.sin(th * 3 + i) * 2.5
            M.paste(fr, M.xform(im, sx, sy, wob), x, y)
        fr = C.camera(fr, t, n / fps, scene.get("camera", "static"),
                     focus=(hero_c[0] / W, hero_c[1] / H) if portrait else (0.5, 0.45))
        if caps:
            caps.draw(fr, t)
        if ctx.get("finish"):
            fr = ctx["finish"](fr, f)
        sink.write(fr)
    return {"caption_overflow": caps.overflow if caps else 0, "props": len(ims), "headline_words": len(pos), "sfx": sfx}
