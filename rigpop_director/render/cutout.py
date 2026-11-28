"""Cutout engine: painted Rigpop characters that talk, blink, breathe and act pose-to-pose.

Characters (from swapagrawal14/rigpop-agents, art made for rigpop-talk) are a painted base + drawn gesture poses on
the same canvas + mouth patches (A/O/E) + a blink patch. Rules carried over from Rigpop:
  * gestures are DRAWN poses, never puppet limbs; switch pose-to-pose with a hard cut + squash settle (no cross-fade),
  * the character is always alive (breath, sway, bob on stressed syllables, blinks).
"""
import math
import os

import numpy as np
from PIL import Image, ImageDraw

from .. import catalog
from . import common as C
import motion as M  # vendored


class Character:
    def __init__(self, cid, height_px):
        meta = catalog.characters()[cid]
        self.id, self.meta = cid, meta
        d = os.path.join(catalog.ASSETS, "characters")
        base = Image.open(os.path.join(d, meta["file"] + "_base.png")).convert("RGBA")
        self.k = height_px / base.height
        sz = (max(1, int(base.width * self.k)), max(1, int(base.height * self.k)))
        self.poses = {"base": base.resize(sz, Image.LANCZOS)}
        for p in meta.get("poses", []):
            f = os.path.join(d, f"{meta['file']}_pose_{p}.png")
            if os.path.exists(f):
                self.poses[p] = Image.open(f).convert("RGBA").resize(sz, Image.LANCZOS)
        self.patches = {}
        for name, box in meta.get("patches", {}).items():
            f = os.path.join(d, f"{meta['file']}_{name}.png")
            if os.path.exists(f):
                im = Image.open(f).convert("RGBA")
                w, h = max(1, int(box["w"] * self.k)), max(1, int(box["h"] * self.k))
                self.patches[name] = (im.resize((w, h), Image.LANCZOS), int(box["x"] * self.k), int(box["y"] * self.k))
        a = np.array(self.poses["base"])[..., 3] > 40
        ys = np.where(a.any(1))[0]
        xs = np.where(a.any(0))[0]
        self.feet = (float(xs.mean()) if len(xs) else sz[0] / 2, float(ys.max()) if len(ys) else sz[1])
        self.top = float(ys.min()) if len(ys) else 0
        self.size = sz
        self.cache = {}

    def image(self, pose, mouth, blink):
        key = (pose, mouth, blink)
        if key not in self.cache:
            im = self.poses.get(pose, self.poses["base"]).copy()
            if mouth in self.patches:
                p, x, y = self.patches[mouth]
                im.alpha_composite(p, (x, y))
            if blink and "blink" in self.patches:
                p, x, y = self.patches["blink"]
                im.alpha_composite(p, (x, y))
            self.cache[key] = im
        return self.cache[key]


def _shadow(w, h):
    im = Image.new("RGBA", (int(w), int(h)), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse([0, 0, w - 1, h - 1], fill=(20, 20, 20, 70))
    return im


def render(scene, ctx, sink):
    W, H, fps = ctx["W"], ctx["H"], ctx["fps"]
    style, n = ctx["style"], ctx["n_frames"]
    portrait = H > W
    k = min(W, H) / 720
    duet = bool(scene.get("partner"))
    cast = [scene["speaker"]] + ([scene["partner"]] if duet else [])
    if portrait:
        floor = H * 0.95
        ch_h = H * (0.50 if duet else 0.60)
        xs = [W * 0.30, W * 0.72] if duet else [W * 0.5]
        cap_y = 0.30
    else:
        floor = H * 0.98
        ch_h = H * 0.80
        xs = [W * 0.24, W * 0.76] if duet else [W * 0.27]
        cap_y = 0.86
    chars = [Character(c, ch_h) for c in cast]
    if duet:  # keep both inside their half
        for c, x in zip(chars, xs):
            pass
    plate = C.Plate(W, H, style, seed=ctx["seed"] + hash(scene["id"]) % 97,
                    spotlight=(xs[0], floor - ch_h * 0.55, ch_h * 0.5) if not duet else None,
                    floor=floor - 8 * k if portrait else None, density=scene.get("marks", 0.8))
    caps = C.Captions(ctx["words"], W, H, cap_y, ctx["lang"], style, chunk=scene.get("caption_words", 4)) \
        if ctx["captions"] else None
    head = C.sticker(scene.get("headline", ""), int(40 * k), "#FFFFFF" if style["bg"] != "#FFFFFF" else "#141414",
                     style.get("accent", catalog.BRAND["pink"]), style["ink"], rot=-2.5) if scene.get("headline") else None

    # pose timeline from gesture beats (word index -> time)
    words = ctx["words"]
    beats = []
    for g in scene.get("gestures") or []:
        wi = min(max(0, int(g.get("word", 0))), max(0, len(words) - 1))
        t0 = words[wi]["start"] if words else 0.3
        beats.append((max(0.0, t0 - 0.12), g["pose"], float(g.get("hold", 1.6))))
    punches = [b[0] for b in beats] if scene.get("camera") == "punch" else []

    props = []
    for i, p in enumerate(scene.get("props") or []):
        f = catalog.prop_path(p)
        if os.path.exists(f):
            im = Image.open(f).convert("RGBA")
            s = (150 if portrait else 130) * k / max(im.size)
            props.append(im.resize((int(im.width * s), int(im.height * s)), Image.LANCZOS))
    prop_t0 = [0.25 + 0.5 * i for i in range(len(props))]
    if scene.get("prop_times"):
        prop_t0 = scene["prop_times"]
    prop_pos = ([(W * 0.18, H * 0.47), (W * 0.84, H * 0.44)] if portrait else [(W * 0.62, H * 0.40), (W * 0.84, H * 0.52)])

    rs = np.random.RandomState(ctx["seed"] + 3)
    blinks = []
    t = rs.uniform(0.6, 1.8)
    while t < n / fps:
        blinks.append(t)
        t += rs.uniform(2.0, 4.2)
    lv, shapes = ctx["lv"], ctx["shapes"]
    shadow = _shadow(chars[0].size[0] * 0.62, 26 * k)

    for f in range(n):
        t = f / fps
        th = C.hold_t(t, fps, style)
        fr = plate.frame(f)
        if head is not None:
            pop = C.back(min(1.0, t / 0.35))
            im = head if pop > 0.999 else head.resize((max(1, int(head.width * pop)), max(1, int(head.height * pop))))
            M.paste(fr, im, W / 2 if portrait else W * 0.66, H * (0.115 if portrait else 0.14) + math.sin(th * 2.4) * 4 * k)
        for i, (pim, t0) in enumerate(zip(props, prop_t0)):
            if t < t0 or i >= len(prop_pos):
                continue
            u = t - t0
            s = 0.2 + 0.8 * C.back(min(1.0, u / 0.3))
            if u > 0.3:
                sx, sy = M.squash(u - 0.3, amt=0.08, freq=18, damp=6)
            else:
                sx = sy = 1
            im = M.xform(pim, s * sx, s * sy, rot=math.sin(th * 2.0 + i) * 6)
            px, py = prop_pos[i]
            M.paste(fr, im, px, py + math.sin(th * 2.6 + i * 1.7) * 10 * k)
        for ci, (ch, x) in enumerate(zip(chars, xs)):
            speaking = ci == 0
            l = float(lv[f]) if speaking and f < len(lv) else 0.0
            pose = "base"
            since = 9.0
            if speaking:
                for (b0, p, hold) in beats:
                    if b0 <= t < b0 + hold:
                        pose, since = p, t - b0
                    elif b0 + hold <= t < b0 + hold + 0.5:
                        since = min(since, t - (b0 + hold))
            mouth = shapes[f] if speaking and f < len(shapes) else "rest"
            blink = any(b <= t < b + 0.13 for b in blinks) if ci == 0 else any(b + 0.9 <= t < b + 1.03 for b in blinks)
            im = ch.image(pose, mouth, blink)
            breath = math.sin(2 * math.pi * th / 3.1 + ci)
            sx, sy = 1 - 0.004 * breath, 1 + 0.010 * breath
            if since < 0.6:  # pose cut: settle with a damped squash (pose-to-pose, no cross-fade)
                qx, qy = M.squash(since, amt=0.045, freq=20, damp=7)
                sx, sy = sx * qx, sy * qy
            rot = math.sin(2 * math.pi * th / 4.4 + ci * 1.3) * (1.0 + 1.6 * l)
            dy = -10 * k * l
            scale = 1.0 if (ci == 0 or not duet) else 0.94
            im2 = M.xform(im, sx * scale, sy * scale, 0)
            M.paste(fr, shadow, x, floor - 6 * k)
            M.place_pivot(fr, im2, x, floor + dy, (ch.feet[0] * sx * scale, ch.feet[1] * sy * scale), rot)
        fr = C.camera(fr, t, n / fps, scene.get("camera", "static"), focus=(xs[0] / W, (floor - ch_h * 0.75) / H),
                      punches=punches)
        if caps:
            caps.draw(fr, t)
        if ctx.get("finish"):
            fr = ctx["finish"](fr, f)
        sink.write(fr)
    return {"caption_overflow": caps.overflow if caps else 0, "gesture_beats": len(beats), "props": len(props),
            "character_height_frac": round(ch_h / H, 2)}
