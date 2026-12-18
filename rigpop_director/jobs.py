"""Tiny file-backed job store shared by the MCP server, the HTTP API and the CLI.

Each job lives in <home>/jobs/<id>/ with job.json (status, progress, result or error) next to its deliverables,
so any agent (or a human) can inspect a job with nothing but the filesystem.
"""
import copy
import json
import os
import threading
import time
import traceback
import uuid

from . import director
from .safepath import safe_join
from .errors import DirectorError

HOME = os.environ.get("RIGPOP_HOME", os.path.abspath("rigpop-out"))
_LOCK = threading.Lock()


def job_dir(job_id, home=None):
    """<home>/jobs/<job_id>, refusing any id that would resolve outside <home>/jobs."""
    return safe_join(os.path.join(home or HOME, "jobs"), job_id, what="job_id")


def _write(d, data):
    p = os.path.join(d, "job.json")
    with _LOCK:
        json.dump(data, open(p + ".tmp", "w"), ensure_ascii=False, indent=1)
        os.replace(p + ".tmp", p)


def get(job_id, home=None):
    p = os.path.join(job_dir(job_id, home), "job.json")
    if not os.path.exists(p):
        return None
    with _LOCK:
        return json.load(open(p, encoding="utf-8"))


def wait(job_id, seconds=0, home=None):
    end = time.time() + max(0, float(seconds or 0))
    while True:
        j = get(job_id, home)
        if j is None or j["status"] in ("done", "failed") or time.time() >= end:
            return j
        time.sleep(1)


def list_jobs(home=None, limit=20):
    root = os.path.join(home or HOME, "jobs")
    if not os.path.isdir(root):
        return []
    ids = sorted(os.listdir(root), key=lambda i: os.path.getmtime(os.path.join(root, i)), reverse=True)[:limit]
    out = []
    for i in ids:
        j = get(i, home)
        if j:
            out.append({k: j.get(k) for k in ("id", "status", "mode", "created", "title")})
    return out


def submit(request, mode="final", home=None, background=True, parent=None):
    """mode: final | storyboard. Returns the job dict (status queued/running, or done/failed if not background)."""
    jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    d = job_dir(jid, home)
    os.makedirs(d, exist_ok=True)
    req = copy.deepcopy(request)
    json.dump(req, open(os.path.join(d, "request.json"), "w"), ensure_ascii=False, indent=1)
    job = {"id": jid, "status": "queued", "mode": mode, "created": time.time(), "progress": [], "dir": d,
           "parent": parent, "title": req.get("title")}
    _write(d, job)

    def progress(msg, **kw):
        j = get(jid, home) or job
        j["progress"] = (j.get("progress") or [])[-30:] + [{"t": round(time.time() - job["created"], 1), "msg": msg, **kw}]
        j["status"] = "running"
        _write(d, j)

    def run():
        j = get(jid, home) or job
        j["status"] = "running"
        _write(d, j)
        try:
            if mode == "storyboard":
                res = director.storyboard(req, d, progress)
            else:
                res = director.make(req, d, progress)
            j = get(jid, home) or job
            j.update(status="done", result=res, finished=time.time(), title=res.get("title") or j.get("title"))
        except DirectorError as e:
            j = get(jid, home) or job
            j.update(status="failed", error=e.to_dict(), finished=time.time())
        except Exception as e:  # pragma: no cover - surfaced to the agent verbatim
            j = get(jid, home) or job
            j.update(status="failed", finished=time.time(), error={"ok": False, "errors": [
                {"code": "E_RENDER_FAILED", "severity": "error", "message": str(e)[-800:],
                 "trace": traceback.format_exc()[-1500:],
                 "fix": {"try": "lint the request, then retry; if a scene engine failed set its engine to cutout"}}]})
        _write(d, j)

    if background:
        threading.Thread(target=run, daemon=True).start()
        return job
    run()
    return get(jid, home)


def revise(job_id, patch=None, voice=None, home=None, background=True, max_passes=1):
    """Agent-in-the-loop revision: patch = {"s02": {"say": "...", "engine": "doodle"}, "*": {"style": "anime_cel"}}.
    Starts a new job from the parent's final storyboard (unchanged scenes come straight from the clip cache)."""
    d = job_dir(job_id, home)
    p = os.path.join(d, "storyboard.json")
    if not os.path.exists(p):
        raise DirectorError([{"code": "E_NO_STORYBOARD", "severity": "error", "path": "job_id",
                              "message": f"job {job_id} has no storyboard yet (still running or failed)",
                              "fix": {"call": "get_job", "job_id": job_id}}])
    sb = json.load(open(p, encoding="utf-8"))
    for sid, fields in (patch or {}).items():
        for sc in sb["scenes"]:
            if sid in ("*", sc["id"]):
                sc.update(fields)
                if sid != "*":
                    sc["locked"] = True
    if voice:
        sb["voice"] = voice if isinstance(voice, dict) else {"provider": voice}
    return submit({"storyboard": sb, "max_passes": max_passes}, "final", home, background, parent=job_id)
