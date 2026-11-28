"""Audio: wav io, mouth envelope, procedural SFX + music bed, two-pass loudnorm (from video-director-skill
scripts/loudnorm.py), loudness/silence measurement for QA."""
import json
import math
import re
import subprocess
import wave

import numpy as np

SR = 44100


def to_wav(src, dst):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-ac", "1", "-ar", str(SR), dst], check=True)


def read_wav(path):
    with wave.open(path) as w:
        n, ch, sr, sw = w.getnframes(), w.getnchannels(), w.getframerate(), w.getsampwidth()
        raw = w.readframes(n)
    if sw != 2:
        tmp = path + ".s16.wav"
        to_wav(path, tmp)
        return read_wav(tmp)
    a = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    if ch > 1:
        a = a.reshape(-1, ch).mean(1)
    if sr != SR:
        m = int(len(a) * SR / sr)
        a = np.interp(np.linspace(0, len(a) - 1, m), np.arange(len(a)), a).astype(np.float32)
    return a


def write_wav(path, a, sr=SR):
    a = np.clip(np.asarray(a, np.float32), -1, 1)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((a * 32767).astype(np.int16).tobytes())


def envelope(a, fps, n_frames):
    """Per-frame loudness 0..1 (peak-normalised, lightly smoothed) and a zero-crossing proxy for vowel shape."""
    hop = SR / fps
    win = int(SR * 0.04)
    lv = np.zeros(n_frames, np.float32)
    zc = np.zeros(n_frames, np.float32)
    for f in range(n_frames):
        c = int(f * hop + hop / 2)
        seg = a[max(0, c - win // 2): c + win // 2]
        if len(seg):
            lv[f] = math.sqrt(float((seg ** 2).mean()))
            zc[f] = float((np.diff(np.sign(seg)) != 0).mean())
    peak = np.percentile(lv[lv > 0], 95) if (lv > 0).any() else 1.0
    lv = np.clip(lv / max(peak, 1e-4), 0, 1)
    sm = lv.copy()
    for i in range(1, len(sm)):
        sm[i] = 0.55 * lv[i] + 0.45 * sm[i - 1]
    return sm, zc


def mouth_shapes(lv, zc):
    voiced = zc[lv > 0.25]
    med = float(np.median(voiced)) if len(voiced) else 0.1
    out = []
    for l, z in zip(lv, zc):
        if l < 0.16:
            out.append("rest")
        elif z > med * 1.35 and l < 0.6:
            out.append("E")
        elif z < med * 0.75 and 0.25 < l < 0.65:
            out.append("O")
        else:
            out.append("A" if l > 0.4 else "E")
    # hold each shape at least 2 frames so the mouth reads as drawn, not as flicker
    for i in range(1, len(out) - 1):
        if out[i] != out[i - 1] and out[i] != out[i + 1]:
            out[i] = out[i - 1]
    return out


def synth_words(words, dur, fps):
    """Envelope for the silent provider: syllable-ish bumps on each word so mouths still move in dry runs."""
    n = int(math.ceil(dur * fps))
    lv = np.zeros(n, np.float32)
    for w in words:
        a, b = int(w["start"] * fps), int(w["end"] * fps)
        for f in range(a, min(n, b + 1)):
            lv[f] = 0.55 + 0.4 * math.sin((f - a) * 1.9) ** 2
    return lv, np.full(n, 0.1, np.float32)


# ------------------------------------------------------------------ procedural SFX (no samples, no licences)
def sfx_pop(dur=0.12):
    t = np.arange(int(SR * dur)) / SR
    f = 900 * np.exp(-t * 28) + 180
    return (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 30) * 0.5).astype(np.float32)


def sfx_whoosh(dur=0.35, seed=1):
    rs = np.random.RandomState(seed)
    n = int(SR * dur)
    x = rs.randn(n).astype(np.float32)
    k = np.exp(-np.linspace(-2.5, 2.5, n) ** 2)
    # crude band-pass: difference of two moving averages
    a = np.convolve(x, np.ones(6) / 6, "same") - np.convolve(x, np.ones(40) / 40, "same")
    return (a * k * 0.35).astype(np.float32)


def sfx_pen(dur=0.6, seed=2):
    rs = np.random.RandomState(seed)
    n = int(SR * dur)
    x = rs.randn(n).astype(np.float32)
    x = np.convolve(x, np.ones(3) / 3, "same")
    mod = 0.5 + 0.5 * np.sin(np.arange(n) / SR * 2 * np.pi * 7) ** 2
    return (x * mod * 0.05 * np.minimum(1, np.minimum(np.arange(n), n - np.arange(n)) / (SR * 0.05))).astype(np.float32)


def music_bed(dur, seed=3, bpm=104):
    """Soft plucky loop (I-V-vi-IV in C) so reels are never dead silent under the voice."""
    n = int(SR * dur)
    out = np.zeros(n, np.float32)
    beat = 60 / bpm
    chords = [[60, 64, 67], [55, 59, 62], [57, 60, 64], [53, 57, 60]]
    t_note = np.arange(int(SR * beat * 1.6)) / SR
    env = np.exp(-t_note * 5.5)

    def pluck(m, amp):
        f = 440 * 2 ** ((m - 69) / 12)
        return (np.sin(2 * np.pi * f * t_note) + 0.3 * np.sin(4 * np.pi * f * t_note)) * env * amp

    step, i = 0, 0
    while True:
        start = int(step * beat / 2 * SR)
        if start >= n:
            break
        ch = chords[(step // 8) % 4]
        m = ch[[0, 1, 2, 1, 0, 2, 1, 2][step % 8]] + 12
        p = pluck(m, 0.10 if step % 2 == 0 else 0.07)
        if step % 8 == 0:
            p = p + pluck(ch[0] - 12, 0.12)
        e = min(n, start + len(p))
        out[start:e] += p[: e - start].astype(np.float32)
        step += 1
        i += 1
    fade = np.minimum(1, np.minimum(np.arange(n) / (SR * 0.8), (n - np.arange(n)) / (SR * 1.2)))
    return out * fade


def duck(music, voice, depth=0.45):
    hop = SR // 50
    n = len(voice) // hop + 1
    e = np.array([np.sqrt((voice[i * hop:(i + 1) * hop] ** 2).mean()) if i * hop < len(voice) else 0 for i in range(n)])
    g = 1 - depth * np.clip(e / (np.percentile(e[e > 0], 80) if (e > 0).any() else 1), 0, 1)
    for i in range(1, len(g)):
        g[i] = min(g[i], 0.85 * g[i - 1] + 0.15 * g[i]) if g[i] < g[i - 1] else 0.97 * g[i - 1] + 0.03 * g[i]
    gs = np.interp(np.arange(len(music)), np.arange(len(g)) * hop, g)
    return music * gs.astype(np.float32)


# ------------------------------------------------------------------ loudness
def loudnorm(src, dst, I=-14.0, TP=-1.5, LRA=11):
    p1 = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", src, "-af",
                         f"loudnorm=I={I}:TP={TP}:LRA={LRA}:print_format=json", "-f", "null", "-"],
                        capture_output=True, text=True).stderr
    m = json.loads(re.search(r'\{[^{}]*"input_i"[^{}]*\}', p1, re.S).group(0))
    if m["input_i"] in ("-inf", "inf") or float(m["input_i"]) < -70:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-ar", "48000", dst], check=True)
        return m
    af = (f"loudnorm=I={I}:TP={TP}:LRA={LRA}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
          f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-af", af, "-ar", "48000", dst], check=True)
    return m


def measure(path):
    """Integrated loudness (LUFS) and true peak (dBTP) of any media file with audio."""
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-af", "ebur128=peak=true", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    i = re.findall(r"I:\s+(-?[\d.]+|-inf) LUFS", err)
    p = re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", err)
    f = lambda s: float("-inf") if s == "-inf" else float(s)  # noqa: E731
    return {"lufs": f(i[-1]) if i else None, "true_peak": f(p[-1]) if p else None}


def silences(a, min_len=0.7, thr_db=-38):
    """[(start, end)] of stretches quieter than thr_db for at least min_len seconds."""
    hop = SR // 100
    n = len(a) // hop
    if n == 0:
        return []
    e = 20 * np.log10(np.sqrt((a[: n * hop].reshape(n, hop) ** 2).mean(1)) + 1e-9)
    q = e < thr_db
    out, s = [], None
    for i, v in enumerate(q):
        if v and s is None:
            s = i
        elif not v and s is not None:
            if (i - s) * hop / SR >= min_len:
                out.append((s * hop / SR, i * hop / SR))
            s = None
    if s is not None and (n - s) * hop / SR >= min_len:
        out.append((s * hop / SR, n * hop / SR))
    return out
