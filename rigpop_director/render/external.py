"""External engines: hand a scene to one of Swapnil's other engine repos and bring the clip back.

Runnable here: vidliboom (dialogue cartoon episodes, from swapagrawal14/video-director-skill). The director writes
a one-scene episode script, runs `python3 -m vidliboom`, cuts out the scene (vidliboom adds a 2.5 s title card)
and fits it to the scene's frame size and length, then draws Rigpop captions on top.

Other external engines (template3d, screencast, vid-shark, rigpop-motion) get a handoff file with the exact command
to run; they are only planned when `catalog.engine_available()` says they are installed.
"""
import json
import os
import subprocess
import sys
import tempfile

import cv2
import numpy as np

from .. import catalog
from . import common as C

VL_POSES = {"wave": "wave", "point": "proud", "thumbs": "smug", "open": "worried"}


def render_vidliboom(scene, ctx, sink):
    root = catalog.engine_path("vidliboom")
    W, H, fps, n = ctx["W"], ctx["H"], ctx["fps"], ctx["n_frames"]
    cast = (scene.get("cast") or "BABLU").upper()
    pose = "idle"
    for g in scene.get("gestures") or []:
        pose = VL_POSES.get(g.get("pose"), pose)
        break
    mood = scene.get("mood", "day")
    with tempfile.TemporaryDirectory() as td:
        md = os.path.join(td, "scene.md")
        open(md, "w", encoding="utf-8").write(
            f"# {scene.get('headline', 'Scene')}\n## Scene: {scene['id']} | bg=sky | mood={mood}\n"
            f"{cast} [{pose}]: {scene['say']}\n")
        out = os.path.join(td, "vl.mp4")
        fmt = "vertical" if H > W else ("square" if H == W else "landscape")
        # vidliboom burns its own subtitle bar; Rigpop draws word-timed captions instead, so switch its bar off.
        boot = ("import sys, vidliboom.render as r; r._subtitle = lambda *a, **k: None; "
                "from vidliboom.__main__ import main; sys.argv = ['vidliboom'] + sys.argv[1:]; main()")
        r = subprocess.run([sys.executable, "-c", boot, md, "-o", out, "--format", fmt, "--lang", ctx["lang"]],
                           cwd=root, capture_output=True, text=True, timeout=900)
        if r.returncode != 0 or not os.path.exists(out):
            raise RuntimeError("vidliboom failed: " + (r.stderr or r.stdout)[-500:])
        cap = cv2.VideoCapture(out)
        src_fps = cap.get(cv2.CAP_PROP_FPS) or 24
        cap.set(cv2.CAP_PROP_POS_MSEC, 2500)
        frames = []
        need = int(n * src_fps / fps) + 2
        while len(frames) < need:
            ok, fr = cap.read()
            if not ok:
                break
            frames.append(cv2.resize(fr, (W, H), interpolation=cv2.INTER_AREA))
        cap.release()
    if not frames:
        raise RuntimeError("vidliboom produced no frames")
    caps = C.Captions(ctx["words"], W, H, 0.80 if H > W else 0.86, ctx["lang"], ctx["style"],
                      chunk=scene.get("caption_words", 4)) if ctx["captions"] else None
    for f in range(n):
        i = min(len(frames) - 1, int(f * src_fps / fps))
        fr = frames[i].astype(np.float32)
        fr = C.camera(fr, f / fps, n / fps, scene.get("camera", "static"))
        if caps:
            caps.draw(fr, f / fps)
        sink.write(fr)
    return {"caption_overflow": caps.overflow if caps else 0, "engine_repo": "video-director-skill/vidliboom"}


def handoff(scene, ctx, job_dir):
    e = catalog.ENGINES[scene["engine"]]
    p = os.path.join(job_dir, "handoff", f"{scene['id']}-{scene['engine']}.json")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump({"engine": scene["engine"], "repo": e["repo"], "run": e["entry"], "scene": scene,
               "frame": [ctx["W"], ctx["H"]], "fps": ctx["fps"], "seconds": ctx["n_frames"] / ctx["fps"]},
              open(p, "w"), ensure_ascii=False, indent=1)
    return p
