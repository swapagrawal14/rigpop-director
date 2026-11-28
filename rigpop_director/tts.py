"""Pluggable voice providers. Each returns {"wav": path, "words": [{word,start,end}], "duration": s}.

  edge     free Microsoft Edge neural voices (Hindi + English), exact word timings. Default.
  cartesia your own Cartesia voice (CARTESIA_API_KEY + CARTESIA_VOICE_ID from env, never from the request
           body or the repo). Word timings are estimated from the audio's voiced span.
  silent   no network: timed silence with estimated word timings. For CI, dry runs and storyboards.

Results are cached by (provider, voice, text) in ~/.cache/rigpop-director/tts.
Cartesia adapter follows swapagrawal14/video-director-skill scripts/tts_cartesia.py + vidliboom/voice.py.
"""
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

import numpy as np

from .audio import SR, read_wav, write_wav, to_wav
from .brief import words_of

CACHE = os.environ.get("RIGPOP_CACHE", os.path.expanduser("~/.cache/rigpop-director"))
EDGE_DEFAULT = {"en": "en-IN-NeerjaExpressiveNeural", "hi": "hi-IN-SwaraNeural"}
CHAR_EDGE = {"aarav": {"en": "en-IN-PrabhatNeural", "hi": "hi-IN-MadhurNeural"},
             "biscuit": {"en": "en-US-AnaNeural", "hi": "hi-IN-SwaraNeural"},
             "froggo": {"en": "en-GB-RyanNeural", "hi": "hi-IN-MadhurNeural"}}
CARTESIA_URL = "https://api.cartesia.ai/tts/bytes"
CARTESIA_VERSION = "2025-04-16"


class TTSError(RuntimeError):
    pass


def _key(*parts):
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:20]


def estimate_words(text, start, end):
    """Spread words over [start, end] by character length (+ a little per word)."""
    ws = words_of(text)
    if not ws:
        return []
    weights = [len(w) + 2 for w in ws]
    tot = float(sum(weights))
    out, t = [], start
    for w, k in zip(ws, weights):
        d = (end - start) * k / tot
        out.append({"word": w, "start": round(t, 3), "end": round(t + d * 0.92, 3)})
        t += d
    return out


def voiced_span(a, thr=0.02):
    hop = SR // 100
    n = len(a) // hop
    if n == 0:
        return 0.0, len(a) / SR
    e = np.sqrt((a[: n * hop].reshape(n, hop) ** 2).mean(1))
    idx = np.where(e > max(thr * e.max(), 1e-4))[0]
    if not len(idx):
        return 0.0, len(a) / SR
    return idx[0] * hop / SR, (idx[-1] + 1) * hop / SR


# ------------------------------------------------------------------ edge
_EDGE_WORKER = r'''
import asyncio, json, sys, edge_tts
text, voice, rate, pitch, out = sys.argv[1:6]
async def main():
    c = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, boundary="WordBoundary")
    words = []
    with open(out, "wb") as f:
        async for ch in c.stream():
            if ch["type"] == "audio": f.write(ch["data"])
            elif ch["type"] == "WordBoundary":
                s = ch["offset"] / 1e7
                words.append({"word": ch["text"], "start": round(s, 3), "end": round(s + ch["duration"] / 1e7, 3)})
    print(json.dumps(words, ensure_ascii=False))
asyncio.run(main())
'''
PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy")


def _edge(text, voice, rate, pitch, mp3):
    last = ""
    # edge-tts picks proxies up from the environment; some sandboxes route only API hosts through theirs,
    # so try as-is first and then direct.
    for strip in (False, True):
        env = dict(os.environ)
        if strip:
            for k in PROXY_VARS:
                env.pop(k, None)
        r = subprocess.run([sys.executable, "-c", _EDGE_WORKER, text, voice, rate, pitch, mp3],
                           capture_output=True, text=True, env=env, timeout=120)
        if r.returncode == 0 and os.path.exists(mp3) and os.path.getsize(mp3) > 1000:
            return json.loads(r.stdout.strip().splitlines()[-1])
        last = (r.stderr or r.stdout)[-400:]
    raise TTSError(f"edge-tts failed: {last}")


def speak(text, lang="en", speaker=None, voice=None):
    """voice: {"provider": "edge"|"cartesia"|"silent", "id": optional, "rate": "+0%", "pitch": "+0Hz"}"""
    voice = voice or {"provider": "edge"}
    prov = voice.get("provider", "edge")
    os.makedirs(os.path.join(CACHE, "tts"), exist_ok=True)
    if prov == "silent":
        dur = max(0.8, len(words_of(text)) / (2.3 if lang == "hi" else 2.6))
        k = _key("silent", lang, text)
        wav = os.path.join(CACHE, "tts", k + ".wav")
        if not os.path.exists(wav):
            write_wav(wav, np.zeros(int(dur * SR), np.float32))
        return {"wav": wav, "words": estimate_words(text, 0.05, dur - 0.05), "duration": dur, "provider": "silent"}

    if prov == "edge":
        vid = voice.get("id") or CHAR_EDGE.get(speaker or "", {}).get(lang) or EDGE_DEFAULT.get(lang, EDGE_DEFAULT["en"])
        rate, pitch = voice.get("rate", "+0%"), voice.get("pitch", "+0Hz")
        k = _key("edge", vid, rate, pitch, text)
        base = os.path.join(CACHE, "tts", k)
        if not os.path.exists(base + ".wav"):
            words = _edge(text, vid, rate, pitch, base + ".mp3")
            to_wav(base + ".mp3", base + ".wav")
            json.dump(words, open(base + ".json", "w"), ensure_ascii=False)
        words = json.load(open(base + ".json", encoding="utf-8"))
        a = read_wav(base + ".wav")
        if not words:
            s, e = voiced_span(a)
            words = estimate_words(text, s, e)
        return {"wav": base + ".wav", "words": words, "duration": len(a) / SR, "provider": "edge", "voice": vid}

    if prov == "cartesia":
        key = os.environ.get("CARTESIA_API_KEY")
        vid = voice.get("id") or os.environ.get("CARTESIA_VOICE_ID")
        if not key or not vid:
            raise TTSError("cartesia needs CARTESIA_API_KEY and CARTESIA_VOICE_ID in the environment")
        model = voice.get("model") or os.environ.get("CARTESIA_MODEL", "sonic-latest")
        clang = voice.get("language") or lang
        k = _key("cartesia", vid, model, clang, voice.get("speed", ""), text)
        wav = os.path.join(CACHE, "tts", k + ".wav")
        if not os.path.exists(wav):
            body = {"model_id": model, "transcript": text, "voice": {"mode": "id", "id": vid}, "language": clang,
                    "output_format": {"container": "wav", "encoding": "pcm_s16le", "sample_rate": SR}}
            if voice.get("speed"):
                body["generation_config"] = {"speed": float(voice["speed"])}
            req = urllib.request.Request(CARTESIA_URL, data=json.dumps(body).encode(), headers={
                "X-API-Key": key, "Cartesia-Version": CARTESIA_VERSION, "Content-Type": "application/json"})
            err = None
            for _ in range(3):
                try:
                    data = urllib.request.urlopen(req, timeout=90).read()
                    open(wav + ".tmp", "wb").write(data)
                    os.replace(wav + ".tmp", wav)
                    err = None
                    break
                except urllib.error.HTTPError as e:
                    err = f"HTTP {e.code}: {e.read()[:200].decode(errors='replace')}"
                    if e.code in (400, 401, 403, 404):
                        break
                except Exception as e:  # network
                    err = str(e)
            if err:
                raise TTSError(f"cartesia failed: {err}")
        a = read_wav(wav)
        s, e = voiced_span(a)
        return {"wav": wav, "words": estimate_words(text, s, e), "duration": len(a) / SR, "provider": "cartesia",
                "voice": "env:CARTESIA_VOICE_ID" if not voice.get("id") else vid}
    raise TTSError(f"unknown voice provider {prov}")
