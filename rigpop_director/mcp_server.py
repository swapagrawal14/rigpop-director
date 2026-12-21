#!/usr/bin/env python3
"""Rigpop Director MCP server: stdio JSON-RPC, single file, standard library only (plus the package itself).

    {"mcpServers": {"rigpop-director": {"command": "python3", "args": ["-m", "rigpop_director.mcp_server"],
                                         "env": {"RIGPOP_HOME": "/abs/path/rigpop-out"}}}}

Long renders run as jobs: make_video returns a job_id at once; get_job long-polls (wait_seconds) and returns the
deliverables, QA (critic rule score + independent output probe) and director's notes when done. Every failure is a machine-readable error with a fix.
"""
import base64
import json
import os
import sys

from . import __version__, brief, catalog, jobs
from .errors import DirectorError

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

REQ_PROPS = {
    "script": {"description": "What to say. Array of lines or of {say, speaker?, engine?, style?, prop?, headline?, "
                              "camera?, gestures?}. Or one string, one line per scene ('aarav: line' picks a speaker).",
               "anyOf": [{"type": "string"}, {"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "object"}]}}]},
    "brief": {"type": "string", "description": "3+ sentences of narration, used when script is absent."},
    "title": {"type": "string"},
    "language": {"type": "string", "enum": ["auto", "en", "hi"]},
    "aspect": {"type": "string", "enum": ["9:16", "16:9", "1:1"]},
    "engine": {"type": "string", "description": "auto (default: the planner picks per scene) or an engine from list_engines"},
    "style": {"type": "string", "description": "a style from list_styles (default rigpop-pop)"},
    "characters": {"type": "array", "items": {"type": "string"}, "description": "ids from list_characters"},
    "voice": {"type": "object", "description": "{provider: edge|cartesia|silent, id?, rate?, pitch?}. cartesia reads "
                                               "CARTESIA_API_KEY / CARTESIA_VOICE_ID from the server env."},
    "target_seconds": {"type": "number"},
    "director_notes": {"type": "boolean", "description": "run the critic loop (default true)"},
    "max_passes": {"type": "integer", "minimum": 0, "maximum": 3},
    "captions": {"type": "boolean"}, "music": {"type": "boolean"}, "hd": {"type": "boolean"},
    "storyboard": {"type": "object", "description": "an (edited) storyboard from the storyboard tool; skips planning"},
}
OBJ = {"type": "object", "properties": {}}

TOOLS = [
    {"name": "guide", "description": "Read SKILL.md: how to write a script Rigpop Director renders well. Read once.",
     "inputSchema": OBJ},
    {"name": "list_engines", "description": "Engines (native + Swapnil's external engine repos), what each is good for, "
                                            "and whether it is installed here.", "inputSchema": OBJ},
    {"name": "list_styles", "description": "Style packs (brand pop, bubblegum + 10 cartoon packs): palette, ink, boil, paper, grain.",
     "inputSchema": OBJ},
    {"name": "list_characters", "description": "Painted cutout characters with their drawn gesture poses and default voices.",
     "inputSchema": OBJ},
    {"name": "list_props", "description": "Sticker props the doodle/whiteboard engines can animate.", "inputSchema": OBJ},
    {"name": "lint_brief", "description": "Check a request without rendering. Returns errors/warnings, each with a concrete fix.",
     "inputSchema": {"type": "object", "properties": REQ_PROPS}},
    {"name": "storyboard", "description": "Storyboard-first: plan scenes (engine, style, props, camera, gestures, headline) "
                                          "and return the storyboard JSON plus a contact sheet image. Edit it and pass it "
                                          "back to make_video as `storyboard` to render exactly that.",
     "inputSchema": {"type": "object", "properties": REQ_PROPS}},
    {"name": "make_video", "description": "Render a finished MP4 (+ thumbnail, title, description, hashtags, SRT, QA report). "
                                          "Runs the director's-notes loop: draft -> critic watches it -> weak scenes re-rendered "
                                          "-> before/after. Returns job_id immediately; poll get_job.",
     "inputSchema": {"type": "object", "properties": {**REQ_PROPS, "wait_seconds": {
         "type": "number", "description": "block up to this long for the result (0-600, default 0)"}}}},
    {"name": "get_job", "description": "Status, progress, and when done: deliverables, QA (rule_score from the critic, output_probe from ffmpeg), director's notes, open notes "
                                       "for you. wait_seconds long-polls.",
     "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}, "wait_seconds": {"type": "number"}},
                     "required": ["job_id"]}},
    {"name": "revise_video", "description": "Agent-in-the-loop revision of a finished job: patch scenes by id "
                                            "({\"s02\": {\"say\": \"...\", \"engine\": \"doodle\"}, \"*\": {\"style\": \"anime_cel\"}}) "
                                            "and/or switch voice. Unchanged scenes come from cache. Returns a new job_id.",
     "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}, "patch": {"type": "object"},
                                                      "voice": {"type": "object"}}, "required": ["job_id"]}},
    {"name": "list_jobs", "description": "Recent jobs.", "inputSchema": OBJ},
]


def _image(path):
    if not path or not os.path.exists(path) or os.path.getsize(path) > 3_000_000:
        return None
    mime = "image/png" if path.endswith(".png") else "image/jpeg"
    return {"type": "image", "data": base64.b64encode(open(path, "rb").read()).decode(), "mimeType": mime}


def _job_view(j):
    if j is None:
        return {"ok": False, "errors": [{"code": "E_NO_JOB", "severity": "error", "message": "no such job",
                                         "fix": {"call": "list_jobs"}}]}
    v = {k: j.get(k) for k in ("id", "status", "mode", "dir", "parent")}
    if j["status"] in ("queued", "running"):
        v["progress"] = (j.get("progress") or [])[-5:]
        v["next"] = "call get_job again with wait_seconds=60"
    elif j["status"] == "done":
        v["result"] = j["result"]
        nd = (j["result"].get("deliverables") or {}).get("director_notes")
        if nd and os.path.exists(nd):
            v["director_notes_md"] = open(nd, encoding="utf-8").read()
    else:
        v["error"] = j.get("error")
    return v


def call(name, a):
    a = dict(a or {})
    if name == "guide":
        return open(os.path.join(HERE, "SKILL.md"), encoding="utf-8").read()
    if name == "list_engines":
        return catalog.list_engines()
    if name == "list_styles":
        return catalog.list_styles()
    if name == "list_characters":
        return catalog.list_characters()
    if name == "list_props":
        return catalog.list_props()
    if name == "lint_brief":
        return brief.lint(a)
    if name == "storyboard":
        j = jobs.submit(a, "storyboard", background=False)
        if j["status"] != "done":
            return j.get("error")
        res = dict(j["result"], job_id=j["id"])
        return res, _image(res.get("contact_sheet"))
    if name == "make_video":
        w = float(a.pop("wait_seconds", 0) or 0)
        lint = brief.lint(a) if not a.get("storyboard") else {"ok": True}
        if not lint["ok"]:
            return lint
        j = jobs.submit(a, "final")
        j = jobs.wait(j["id"], min(600, w)) if w else j
        v = _job_view(j)
        if j["status"] == "done":
            return v, _image(j["result"]["deliverables"].get("thumbnail"))
        return v
    if name == "get_job":
        j = jobs.wait(a["job_id"], min(600, float(a.get("wait_seconds") or 0)))
        v = _job_view(j)
        if j and j["status"] == "done" and j["mode"] == "final":
            return v, _image(j["result"]["deliverables"].get("thumbnail"))
        return v
    if name == "revise_video":
        j = jobs.revise(a["job_id"], a.get("patch"), a.get("voice"))
        return _job_view(j)
    if name == "list_jobs":
        return jobs.list_jobs()
    raise ValueError(f"unknown tool: {name}")


def handle(msg):
    mid, method = msg.get("id"), msg.get("method")
    if mid is None:
        return None
    try:
        if method == "initialize":
            res = {"protocolVersion": msg.get("params", {}).get("protocolVersion", "2024-11-05"),
                   "capabilities": {"tools": {}}, "serverInfo": {"name": "rigpop-director", "version": __version__},
                   "instructions": "Agent-native video studio. Write narration lines, call storyboard (optional) "
                                   "then make_video, then get_job(wait_seconds=60) until done. Read open_notes."}
        elif method == "tools/list":
            res = {"tools": TOOLS}
        elif method == "tools/call":
            p = msg.get("params", {})
            try:
                out = call(p.get("name"), p.get("arguments"))
                img = None
                if isinstance(out, tuple):
                    out, img = out
                is_err = isinstance(out, dict) and out.get("ok") is False
                content = [{"type": "text", "text": out if isinstance(out, str) else
                            json.dumps(out, ensure_ascii=False, indent=1)}]
                if img:
                    content.append(img)
                res = {"content": content, "isError": is_err}
            except DirectorError as e:
                res = {"content": [{"type": "text", "text": json.dumps(e.to_dict(), ensure_ascii=False)}], "isError": True}
            except Exception as e:
                res = {"content": [{"type": "text", "text": json.dumps({"ok": False, "errors": [
                    {"code": "E_TOOL", "severity": "error", "message": str(e)}]})}], "isError": True}
        elif method == "ping":
            res = {}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
        return {"jsonrpc": "2.0", "id": mid, "result": res}
    except Exception as e:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        out = handle(msg)
        if out is not None:
            sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
