import json
import os
import subprocess
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def rpc(lines):
    p = subprocess.run([sys.executable, "-m", "rigpop_director.mcp_server"], input="\n".join(json.dumps(x) for x in lines),
                       capture_output=True, text=True, cwd=ROOT, timeout=120)
    return [json.loads(l) for l in p.stdout.splitlines() if l.strip()]


def test_mcp_handshake_and_tools():
    out = rpc([{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
               {"jsonrpc": "2.0", "method": "notifications/initialized"},
               {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
               {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_styles", "arguments": {}}},
               {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                "params": {"name": "lint_brief", "arguments": {"brief": "make a reel"}}},
               {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "guide", "arguments": {}}}])
    assert out[0]["result"]["serverInfo"]["name"] == "rigpop-director"
    names = {t["name"] for t in out[1]["result"]["tools"]}
    assert {"make_video", "get_job", "storyboard", "list_engines", "list_styles", "revise_video"} <= names
    styles = json.loads(out[2]["result"]["content"][0]["text"])
    assert len(styles) >= 12
    lint = out[3]["result"]
    assert lint["isError"] and "E_BRIEF_TOO_THIN" in lint["content"][0]["text"]
    assert "Rigpop Director" in out[4]["result"]["content"][0]["text"]


def test_mcp_make_video_rejects_bad_request_with_fix():
    out = rpc([{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "make_video", "arguments": {"script": ["a b c", "d e f", "g h i"], "style": "animee"}}}])
    body = json.loads(out[0]["result"]["content"][0]["text"])
    assert body["ok"] is False and body["errors"][0]["fix"]["set"]["style"] == "anime_cel"


def test_http_api():
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never route localhost via a proxy
    from rigpop_director.api import Handler
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert "Rigpop Director" in op.open(base + "/llms.txt").read().decode()
        eng = json.loads(op.open(base + "/v1/engines").read())
        assert any(e["name"] == "cutout" and e["available"] for e in eng)
        req = urllib.request.Request(base + "/v1/lint", data=json.dumps({"script": ["a b", "c d", "e f"]}).encode(),
                                     headers={"Content-Type": "application/json"})
        assert json.loads(op.open(req).read())["ok"] is True
        bad = urllib.request.Request(base + "/v1/videos", data=json.dumps({"brief": "x"}).encode())
        try:
            op.open(bad)
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 422 and json.loads(e.read())["errors"][0]["code"] == "E_BRIEF_TOO_THIN"
        oa = json.loads(op.open(base + "/openapi.json").read())
        assert "/v1/videos" in oa["paths"]
    finally:
        srv.shutdown()


def test_cli_lint_exit_code(tmp_path):
    f = tmp_path / "r.json"
    f.write_text(json.dumps({"brief": "x"}))
    p = subprocess.run([sys.executable, "-m", "rigpop_director", "lint", str(f)], capture_output=True, text=True, cwd=ROOT)
    assert p.returncode == 2 and "E_BRIEF_TOO_THIN" in p.stdout
