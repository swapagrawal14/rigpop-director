"""Shared drawing: plates, doodle marks, captions, camera, finish, and the frame sink that encodes + measures."""
import math
import subprocess
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .. import catalog
from .. import vendor  # noqa: F401
import handdrawn  # vendored
import motion as M  # vendored


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def hex_bgr(h):
    r, g, b = hex_rgb(h)
    return (b, g, r)


@lru_cache(maxsize=16)
def font(size, path=catalog.FONT, weight="ExtraBold"):
    f = ImageFont.truetype(path, int(size))
    try:
        f.set_variation_by_name(weight)
    except Exception:
        pass
    return f


def ease(x):
    return M.ease(x)


def back(x):
    return M.back(x)


def hold_t(t, fps, style):
    if style.get("hold") == "twos":
        return math.floor(t * 12) / 12
    return t


# ------------------------------------------------------------------ text layers
def text_layer(text, size, fill="#FFFFFF", stroke="#141414", stroke_px=None, path=catalog.FONT):
    f = font(size, path)
    sp = stroke_px if stroke_px is not None else max(3, int(size * 0.12))
    d = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    x0, y0, x1, y1 = d.textbbox((0, 0), text, font=f, stroke_width=sp)
    pad = sp + 4
    im = Image.new("RGBA", (x1 - x0 + 2 * pad, y1 - y0 + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((pad - x0, pad - y0), text, font=f, fill=hex_rgb(fill) + (255,),
                            stroke_width=sp, stroke_fill=hex_rgb(stroke) + (255,))
    return im


def text_width(text, size):
    f = font(size)
    d = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    x0, _, x1, _ = d.textbbox((0, 0), text, font=f, stroke_width=max(3, int(size * 0.12)))
    return x1 - x0


def wrap_fit(text, max_w, size, min_size=24, max_lines=3):
    """Greedy wrap; shrink until it fits in max_lines. Returns (lines, size, shrunk)."""
    words = text.split()
    s = size
    while True:
        lines, cur = [], ""
        for w in words:
            cand = (cur + " " + w).strip()
            if text_width(cand, s) <= max_w or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        if (len(lines) <= max_lines and all(text_width(l, s) <= max_w for l in lines)) or s <= min_size:
            return lines, s, s < size
        s = int(s * 0.9)


def sticker(text, size, fill, bg, ink="#141414", pad=None, radius=None, rot=0.0, text_stroke=None):
    """Bold label on a rounded card with a black outline and a hard drop shadow (brand title sticker)."""
    ts = text_stroke or (ink if fill.lower() not in ("#141414", "#000000", ink.lower()) else bg)
    t = text_layer(text, size, fill=fill, stroke=ts, stroke_px=max(2, size // 10) if ts == ink else max(1, size // 30))
    pad = pad or int(size * 0.45)
    w, h = t.width + 2 * pad, t.height + int(pad * 1.2)
    r = radius or int(size * 0.5)
    ow = max(4, size // 9)
    im = Image.new("RGBA", (w + ow * 3, h + ow * 3), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([ow * 2, ow * 2, w + ow * 2, h + ow * 2], r, fill=hex_rgb(ink) + (255,))
    d.rounded_rectangle([ow // 2, ow // 2, w, h], r, fill=hex_rgb(bg) + (255,), outline=hex_rgb(ink) + (255,), width=ow)
    im.alpha_composite(t, (pad + ow // 2 - 2, int(pad * 0.6) + ow // 2 - 2))
    if rot:
        im = im.rotate(rot, resample=Image.BICUBIC, expand=True)
    return im


# ------------------------------------------------------------------ plates
def _doodle_marks(W, H, style, seed, variant, density=1.0, avoid=None):
    """Scattered hand-drawn marks (stars, squiggles, dots, hearts) on a transparent layer; `variant` re-jitters
    them for line boil. Deterministic per (seed, variant)."""
    rs = np.random.RandomState(seed)
    jr = np.random.RandomState(seed * 31 + variant)
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    k = min(W, H) / 720
    ink = hex_rgb(style["ink"]) + (255,)
    cols = [hex_rgb(c) + (255,) for c in style["palette"][1:] if c.lower() != style["bg"].lower()] or [ink]
    n = int(14 * density * (W * H) / (720 * 1280) + 6)
    lw = max(3, int(5 * k))
    for i in range(n):
        x, y = rs.uniform(0.04, 0.96) * W, rs.uniform(0.03, 0.97) * H
        if avoid and avoid[0] < x < avoid[2] and avoid[1] < y < avoid[3]:
            continue
        j = lambda: jr.uniform(-1.6, 1.6) * k  # noqa: E731
        kind = rs.randint(0, 5)
        c = cols[rs.randint(0, len(cols))]
        s = rs.uniform(14, 30) * k
        if kind == 0:     # star (4-point sparkle)
            pts = []
            for a in range(8):
                rr = s if a % 2 == 0 else s * 0.35
                ang = a * math.pi / 4 + rs.uniform(-0.1, 0.1)
                pts.append((x + rr * math.cos(ang) + j(), y + rr * math.sin(ang) + j()))
            d.polygon(pts, fill=c, outline=ink, width=lw)
        elif kind == 1:   # squiggle
            pts = [(x + t * s * 0.6 + j(), y + math.sin(t * 1.6) * s * 0.35 + j()) for t in range(-3, 4)]
            d.line(pts, fill=c, width=lw + 2, joint="curve")
        elif kind == 2:   # dot ring
            d.ellipse([x - s * 0.45 + j(), y - s * 0.45 + j(), x + s * 0.45 + j(), y + s * 0.45 + j()],
                      fill=c, outline=ink, width=lw)
        elif kind == 3:   # plus
            d.line([(x - s * 0.5 + j(), y + j()), (x + s * 0.5 + j(), y + j())], fill=ink, width=lw + 1)
            d.line([(x + j(), y - s * 0.5 + j()), (x + j(), y + s * 0.5 + j())], fill=ink, width=lw + 1)
        else:             # tiny heart-ish blob
            r = s * 0.32
            d.ellipse([x - 2 * r + j(), y - r + j(), x + j(), y + r + j()], fill=c)
            d.ellipse([x + j(), y - r + j(), x + 2 * r + j(), y + r + j()], fill=c)
            d.polygon([(x - 2 * r, y + r * 0.2), (x + 2 * r, y + r * 0.2), (x + j(), y + 2.2 * r)], fill=c)
    return im


class Plate:
    """Background for a scene: flat style colour (+ paper for papery styles) + boiling doodle marks."""

    def __init__(self, W, H, style, seed=7, kind="pop", spotlight=None, density=1.0, floor=None, avoid=None):
        self.W, self.H, self.style = W, H, style
        bg = np.empty((H, W, 3), np.float32)
        bg[:] = hex_bgr(style["bg"])
        if style.get("paper", 0) > 0 or kind == "paper":
            p = handdrawn.paper(W, H, color=style["bg"] if kind != "paper" else "#F6F1E6", seed=seed)
            bg = np.asarray(p, np.float32)
        if spotlight:
            cx, cy, r = spotlight
            yy, xx = np.mgrid[0:H, 0:W]
            m = (((xx - cx) ** 2 + ((yy - cy) * 1.0) ** 2) < r * r).astype(np.float32)
            m = cv2.GaussianBlur(m, (0, 0), 1.2)[..., None]
            light = np.array(hex_bgr("#FFFFFF"), np.float32)
            bg = bg * (1 - m * 0.55) + light * m * 0.55
            ring = cv2.dilate((m[..., 0] > 0.5).astype(np.uint8), np.ones((9, 9), np.uint8)) - (m[..., 0] > 0.5)
            bg[ring > 0] = hex_bgr(style["ink"])
        if floor:
            y0 = int(floor)
            bg[y0:] = np.array(hex_bgr(style.get("accent", catalog.BRAND["pink"])), np.float32)
            bg[y0:y0 + max(4, int(6 * min(W, H) / 720))] = hex_bgr(style["ink"])
        self.base = bg
        self.marks = []
        if density > 0:
            for v in range(3):
                self.marks.append(_doodle_marks(W, H, style, seed, v if style.get("boil", 0) > 0 else 0, density, avoid))

    def frame(self, step):
        fr = self.base.copy()
        if self.marks:
            M.paste(fr, self.marks[(step // 3) % len(self.marks)], self.W / 2, self.H / 2)
        return fr


# ------------------------------------------------------------------ captions
class Captions:
    """Word-timed captions, `chunk` words at a time, active word highlighted. Records overflow (text that had to
    shrink to fit the safe width) so the critic can ask for shorter chunks."""

    def __init__(self, words, W, H, y_frac, lang, style, chunk=4, size=None):
        self.words, self.W, self.H, self.y = words, W, H, y_frac
        self.chunk = max(1, int(chunk))
        k = min(W, H) / 720
        self.size = size or int((58 if lang == "hi" else 56) * k)
        self.maxw = W * (0.86 if W < H else 0.7)
        self.style = style
        self.cache = {}
        self.overflow = 0
        self.groups = [words[i:i + self.chunk] for i in range(0, len(words), self.chunk)]

    def layer(self, gi, wi):
        key = (gi, wi)
        if key in self.cache:
            return self.cache[key]
        g = self.groups[gi]
        text = " ".join(w["word"] for w in g)
        lines, size, shrunk = wrap_fit(text, self.maxw, self.size, max_lines=2)
        if shrunk or len(lines) > 1 and self.chunk > 3:
            self.overflow += 1
        f = font(size)
        sp = max(3, int(size * 0.14))
        lh = int(size * 1.22)
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        widths = [d0.textbbox((0, 0), l, font=f, stroke_width=sp)[2] for l in lines]
        im = Image.new("RGBA", (int(max(widths) + sp * 4), lh * len(lines) + sp * 4), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        idx = 0
        hi = hex_rgb(catalog.BRAND["yellow"]) if self.style["bg"].lower() != catalog.BRAND["yellow"].lower() \
            else hex_rgb(catalog.BRAND["pink"])
        for li, l in enumerate(lines):
            x = (im.width - widths[li]) / 2 + sp
            for w in l.split(" "):
                active = idx == wi
                d.text((x, li * lh + sp), w, font=f, fill=(hi if active else (255, 255, 255)) + (255,),
                       stroke_width=sp, stroke_fill=(20, 20, 20, 255))
                x += d.textbbox((0, 0), w + " ", font=f, stroke_width=0)[2]
                idx += 1
        self.cache[key] = im
        return im

    def draw(self, fr, t):
        for gi, g in enumerate(self.groups):
            a = g[0]["start"] - 0.08
            b = self.groups[gi + 1][0]["start"] - 0.08 if gi + 1 < len(self.groups) else g[-1]["end"] + 0.5
            if a <= t < b:
                wi = 0
                for i, w in enumerate(g):
                    if t >= w["start"] - 0.03:
                        wi = i
                im = self.layer(gi, wi)
                since = t - a
                s = 0.85 + 0.15 * back(min(1, since / 0.16))
                if s < 0.999:
                    im = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.BICUBIC)
                M.paste(fr, im, self.W / 2, self.H * self.y)
                return True
        return False


# ------------------------------------------------------------------ camera
def camera(fr, t, dur, kind, focus=(0.5, 0.5), punches=()):
    """push/pull/pan/punch applied to the composed frame (captions are drawn after, so they stay put)."""
    H, W = fr.shape[:2]
    p = ease(min(1.0, max(0.0, t / max(dur, 0.01))))
    s, dx, dy = 1.0, 0.0, 0.0
    if kind == "push":
        s = 1.0 + 0.14 * p
    elif kind == "pull":
        s = 1.14 - 0.14 * p
    elif kind == "pan":
        s = 1.12
        dx = (p - 0.5) * W * 0.08
    for pt in punches:
        if pt <= t < pt + 0.9:
            q = (t - pt) / 0.9
            s *= 1 + 0.09 * math.sin(min(1, q * 3) * math.pi / 2) * (1 - max(0, q - 0.33) / 0.67)
    if abs(s - 1) < 1e-3 and abs(dx) < 0.5:
        return fr
    cx, cy = focus[0] * W + dx, focus[1] * H + dy
    Mx = np.float32([[s, 0, (1 - s) * cx], [0, s, (1 - s) * cy]])
    return cv2.warpAffine(fr, Mx, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


# ------------------------------------------------------------------ sink
class FrameSink:
    """Pipes BGR frames into ffmpeg (H.264) and keeps cheap per-frame stats for the critic."""

    def __init__(self, path, W, H, fps, crf=21):
        self.W, self.H, self.fps, self.path = W, H, fps, path
        self.p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
                                   "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                                   "-crf", str(crf), "-pix_fmt", "yuv420p", "-movflags", "+faststart", path],
                                  stdin=subprocess.PIPE)
        self.prev = None
        self.motion, self.luma, self.n = [], [], 0
        self.thumb = None

    def write(self, fr):
        u8 = np.clip(np.rint(fr), 0, 255).astype(np.uint8) if fr.dtype != np.uint8 else fr
        self.p.stdin.write(u8.tobytes())
        small = cv2.resize(cv2.cvtColor(u8, cv2.COLOR_BGR2GRAY), (90, 160) if self.H > self.W else (160, 90),
                           interpolation=cv2.INTER_AREA).astype(np.float32)
        self.motion.append(float(np.abs(small - self.prev).mean()) if self.prev is not None else 0.0)
        self.luma.append(float(small.mean()))
        self.prev = small
        self.n += 1
        return u8

    def close(self):
        self.p.stdin.close()
        rc = self.p.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg encode failed for {self.path}")
        m = np.array(self.motion[1:] or [0.0])
        frozen = 0
        run = 0
        for v in self.motion[1:]:
            run = run + 1 if v < 0.05 else 0
            frozen = max(frozen, run)
        return {"frames": self.n, "motion_mean": round(float(m.mean()), 3),
                "motion_p90": round(float(np.percentile(m, 90)), 3),
                "still_ratio": round(float((m < 0.15).mean()), 3),
                "longest_frozen_s": round(frozen / self.fps, 2),
                "luma_mean": round(float(np.mean(self.luma)), 1),
                "black_ratio": round(float((np.array(self.luma) < 12).mean()), 3)}
