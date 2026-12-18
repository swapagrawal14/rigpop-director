"""Independent output probe: checks the finished MP4 with ffmpeg/ffprobe only.

The critic (critic.py) is rule-based, and the same rules both drive the auto-fixes and produce `rule_score`, so a
high rule score mostly says "the rules were satisfied". This probe is the second opinion: it never looks at the
storyboard's notes, never feeds the auto-fix loop, and only measures the delivered file:

  black_or_blank  share of black frames (blackdetect) or flat single-colour frames (signalstats)
  frozen          stretches where the picture does not change (freezedetect)
  silence         gaps of digital silence in the soundtrack (silencedetect)
  av_drift        audio vs video stream duration
  format          width, height and fps match what the storyboard asked for

    python -m rigpop_director.probe final.mp4 [storyboard.json]
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time

from . import catalog

# Thresholds (seconds or ratios). Rendered Rigpop cuts carry a music bed and constant character motion, so real
# output sits far inside these; anything outside them is a visible or audible defect.
MAX_BLACK_OR_BLANK_RATIO = 0.05
BLANK_LUMA_RANGE = 8           # frame is "blank" when max luma - min luma <= this (flat single colour)
FREEZE_NOISE_DB = -60
FREEZE_MIN_S = 0.5             # shortest freeze reported
MAX_FREEZE_S = 2.0             # longest freeze allowed
MAX_FROZEN_RATIO = 0.15
SILENCE_NOISE_DB = -50
SILENCE_MIN_S = 0.5            # shortest gap reported
MAX_SILENCE_S = 1.5            # longest gap allowed
MAX_AV_DRIFT_S = 0.1

_NUM = r"(-?[\d.]+)"


def expected_format(storyboard):
    """(width, height, fps) a storyboard asks for, or None."""
    if not storyboard:
        return None
    sizes = catalog.HD if storyboard.get("hd") else catalog.ASPECTS
    if storyboard.get("aspect") not in sizes:
        return None
    w, h = sizes[storyboard["aspect"]]
    return {"width": w, "height": h, "fps": float(storyboard.get("fps") or 24)}


def _rate(s):
    try:
        n, d = (s or "0/1").split("/")
        return float(n) / float(d) if float(d) else 0.0
    except ValueError:
        return 0.0


def _streams(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=duration:stream=codec_type,width,height,r_frame_rate,duration,nb_frames",
                        "-of", "json", path], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {r.stderr.strip()[-300:]}")
    d = json.loads(r.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), None)
    return d.get("format", {}), v, a


def _intervals(text, start_re, end_re, total):
    """Pair *_start / *_end log lines into [start, end] intervals; an unclosed one runs to the end of the file."""
    out, cur = [], None
    for ln in text.splitlines():
        m = re.search(start_re, ln)
        if m:
            cur = float(m.group(1))
        m = re.search(end_re, ln)  # blackdetect prints start and end on one line
        if m and cur is not None:
            out.append([round(cur, 3), round(float(m.group(1)), 3)])
            cur = None
    if cur is not None:
        out.append([round(cur, 3), round(total, 3)])
    return out


def run(path, storyboard=None, expected=None):
    """Probe `path`. `expected` = {"width", "height", "fps"}; derived from `storyboard` when not given."""
    t0 = time.time()
    out = {"tool": "ffmpeg/ffprobe", "independent": True,
           "note": "measures the delivered file only; does not feed the director's-notes auto-fix loop",
           "pass": False, "checks": {}}
    try:
        fmt, v, a = _streams(path)
    except Exception as e:
        out["error"] = str(e)
        return out
    if v is None:
        out["error"] = "no video stream"
        return out
    total = float(v.get("duration") or fmt.get("duration") or 0)
    out["seconds"] = round(total, 3)

    with tempfile.TemporaryDirectory(prefix="rigpop-probe-") as td:
        stats_f = os.path.join(td, "signalstats.txt")
        vf = (f"blackdetect=d=0.04:pix_th=0.10,freezedetect=n={FREEZE_NOISE_DB}dB:d={FREEZE_MIN_S},"
              f"signalstats,metadata=mode=print:file={stats_f}")
        cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-i", path, "-vf", vf]
        if a is not None:
            cmd += ["-af", f"silencedetect=noise={SILENCE_NOISE_DB}dB:d={SILENCE_MIN_S}"]
        cmd += ["-f", "null", "-"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            out["error"] = f"ffmpeg failed: {r.stderr.strip()[-300:]}"
            return out
        log = r.stderr
        stats = open(stats_f, encoding="utf-8", errors="replace").read() if os.path.exists(stats_f) else ""

    # black or blank
    black = _intervals(log, r"black_start:" + _NUM, r"black_end:" + _NUM, total)
    black_s = sum(e - s for s, e in black)
    mins = [float(x) for x in re.findall(r"lavfi\.signalstats\.YMIN=" + _NUM, stats)]
    maxs = [float(x) for x in re.findall(r"lavfi\.signalstats\.YMAX=" + _NUM, stats)]
    frames = min(len(mins), len(maxs))
    blank = sum(1 for lo, hi in zip(mins, maxs) if hi - lo <= BLANK_LUMA_RANGE)
    ratio = max(black_s / total if total else 0.0, blank / frames if frames else 0.0)
    out["checks"]["black_or_blank"] = {
        "pass": frames > 0 and ratio <= MAX_BLACK_OR_BLANK_RATIO, "ratio": round(ratio, 4),
        "max_ratio": MAX_BLACK_OR_BLANK_RATIO, "black_seconds": round(black_s, 3), "black_segments": black,
        "blank_frames": blank, "frames": frames}

    # frozen
    frz = _intervals(log, r"freeze_start:\s*" + _NUM, r"freeze_end:\s*" + _NUM, total)
    longest = max((e - s for s, e in frz), default=0.0)
    frz_ratio = sum(e - s for s, e in frz) / total if total else 0.0
    out["checks"]["frozen"] = {
        "pass": longest <= MAX_FREEZE_S and frz_ratio <= MAX_FROZEN_RATIO, "longest_seconds": round(longest, 3),
        "max_seconds": MAX_FREEZE_S, "ratio": round(frz_ratio, 4), "max_ratio": MAX_FROZEN_RATIO, "segments": frz}

    # silence
    if a is None:
        out["checks"]["silence"] = {"pass": False, "reason": "no audio stream"}
    else:
        sil = _intervals(log, r"silence_start:\s*" + _NUM, r"silence_end:\s*" + _NUM, total)
        gap = max((e - s for s, e in sil), default=0.0)
        out["checks"]["silence"] = {"pass": gap <= MAX_SILENCE_S, "longest_gap_seconds": round(gap, 3),
                                    "max_gap_seconds": MAX_SILENCE_S, "gaps": sil}

    # A/V drift
    if a is None:
        out["checks"]["av_drift"] = {"pass": False, "reason": "no audio stream"}
    else:
        ad = float(a.get("duration") or 0)
        drift = abs(total - ad)
        out["checks"]["av_drift"] = {"pass": drift <= MAX_AV_DRIFT_S, "video_seconds": round(total, 3),
                                     "audio_seconds": round(ad, 3), "drift_seconds": round(drift, 3),
                                     "max_drift_seconds": MAX_AV_DRIFT_S}

    # format vs storyboard
    exp = expected or expected_format(storyboard)
    got = {"width": v.get("width"), "height": v.get("height"), "fps": round(_rate(v.get("r_frame_rate")), 3)}
    if exp:
        ok = got["width"] == exp["width"] and got["height"] == exp["height"] and abs(got["fps"] - exp["fps"]) < 0.01
        out["checks"]["format"] = {"pass": ok, "expected": exp, "actual": got}
    else:
        out["checks"]["format"] = {"pass": None, "actual": got, "reason": "no storyboard to compare against"}

    out["pass"] = all(c["pass"] is not False for c in out["checks"].values())
    out["failed"] = [k for k, c in out["checks"].items() if c["pass"] is False]
    out["probe_seconds"] = round(time.time() - t0, 2)
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 1
    sb = json.load(open(argv[1], encoding="utf-8")) if len(argv) > 1 else None
    res = run(argv[0], storyboard=sb)
    print(json.dumps(res, indent=1))
    return 0 if res["pass"] else 2


if __name__ == "__main__":
    sys.exit(main())
