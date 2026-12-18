#!/usr/bin/env python3
"""Render the example requests the way an agent would: through the MCP server (make_video -> get_job).

    python3 examples/render_examples.py examples/phone-vs-sleep-en.json [more.json ...]

Each finished job is copied to examples/<name>/ (MP4, thumbnail, SRT, QA report, director's notes,
before/after, storyboard, the MCP transcript). The Hindi example uses voice.provider=cartesia, which reads
CARTESIA_API_KEY and CARTESIA_VOICE_ID from the environment; switch it to "edge" to render it for free.
"""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


class MCP:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, "-m", "rigpop_director.mcp_server"], cwd=ROOT, text=True,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.i = 0
        self.log = []
        self.call_raw("initialize", {"protocolVersion": "2024-11-05", "clientInfo": {"name": "examples"}})

    def call_raw(self, method, params):
        self.i += 1
        msg = {"jsonrpc": "2.0", "id": self.i, "method": method, "params": params}
        self.p.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.p.stdin.flush()
        out = json.loads(self.p.stdout.readline())
        self.log.append({"request": msg, "response": _strip_images(out)})
        return out

    def tool(self, name, args):
        r = self.call_raw("tools/call", {"name": name, "arguments": args})["result"]
        return json.loads(r["content"][0]["text"]), r.get("isError")


def _strip_images(o):
    if isinstance(o, dict):
        return {k: ("<image omitted>" if k == "data" else _strip_images(v)) for k, v in o.items()}
    if isinstance(o, list):
        return [_strip_images(x) for x in o]
    return o


def main(paths):
    m = MCP()
    for path in paths:
        name = os.path.splitext(os.path.basename(path))[0]
        req = json.load(open(path, encoding="utf-8"))
        lint, err = m.tool("lint_brief", req)
        print(name, "lint:", "ok" if lint["ok"] else lint["errors"], flush=True)
        if not lint["ok"]:
            continue
        job, _ = m.tool("make_video", req)
        jid = job["id"]
        print(name, "job", jid, flush=True)
        while True:
            j, _ = m.tool("get_job", {"job_id": jid, "wait_seconds": 60})
            if j["status"] in ("done", "failed"):
                break
            print(name, (j.get("progress") or [{}])[-1].get("msg"), flush=True)
        if j["status"] != "done":
            print(name, "FAILED", json.dumps(j.get("error"), ensure_ascii=False)[:1500])
            continue
        res = j["result"]
        dst = os.path.join(HERE, name)
        os.makedirs(dst, exist_ok=True)
        for k, p in res["deliverables"].items():
            shutil.copy(p, os.path.join(dst, os.path.basename(p)))
        shutil.copy(os.path.join(j["dir"], "storyboard.json"), dst)
        keep = {k: v for k, v in res.items() if k != "deliverables"}
        keep["deliverables"] = {k: os.path.basename(v) for k, v in res["deliverables"].items()}
        json.dump(keep, open(os.path.join(dst, "result.json"), "w"), ensure_ascii=False, indent=1)
        json.dump(m.log, open(os.path.join(dst, "mcp_transcript.json"), "w"), ensure_ascii=False, indent=1)
        print(name, "done:", res["seconds"], "s, rule score", res["qa"], "probe pass", res.get("output_probe", {}).get("pass"), flush=True)
        m.log = []


if __name__ == "__main__":
    main(sys.argv[1:] or [os.path.join(HERE, f) for f in sorted(os.listdir(HERE)) if f.endswith(".json")])
