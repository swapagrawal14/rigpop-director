"""HTTP JSON API (standard library). `rigpop-director serve --port 8787`

  GET  /llms.txt  /openapi.json  /v1/engines  /v1/styles  /v1/characters  /v1/props  /v1/voices  /v1/jobs
  POST /v1/lint          request -> {ok, errors[], warnings[]}
  POST /v1/storyboard    request -> storyboard + contact sheet url (synchronous)
  POST /v1/videos        request -> 202 {job_id, poll}
  GET  /v1/jobs/{id}?wait=60          status / result
  GET  /v1/jobs/{id}/files/{name}     a deliverable (final.mp4, thumbnail.jpg, captions.srt, ...)
  POST /v1/jobs/{id}/revise           {patch?, voice?} -> 202 {job_id}

Errors are always JSON: {"ok": false, "errors": [{code, message, path, fix}]}.

Auth: set RIGPOP_TOKEN in the server's environment and every route except GET / and /llms.txt needs
`Authorization: Bearer <token>`. The server binds to 127.0.0.1 by default and refuses to bind to any other
address unless RIGPOP_TOKEN is set.
"""
import hmac
import ipaddress
import json
import mimetypes
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__, brief, catalog, jobs
from .errors import DirectorError, issue
from .safepath import inside

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLIC = ("/", "/llms.txt")  # GET only; everything else needs the bearer token when one is configured


def token():
    """The configured bearer token, read at request time (so it can never be baked into the code)."""
    return os.environ.get("RIGPOP_TOKEN") or None


def is_loopback(host):
    if host in ("localhost", "ip6-localhost"):
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def check_bind(host):
    """Refuse to expose an unauthenticated API beyond this machine."""
    if not is_loopback(host) and not token():
        raise DirectorError([issue(
            "E_TOKEN_REQUIRED", f"refusing to bind to {host}: the API would be reachable from other machines "
            "without auth. Set RIGPOP_TOKEN, or bind to 127.0.0.1.", "host",
            {"env": ["RIGPOP_TOKEN"], "or_set": {"host": "127.0.0.1"}})])


def openapi():
    req = {"type": "object", "properties": {
        "script": {"oneOf": [{"type": "string"}, {"type": "array"}]}, "brief": {"type": "string"},
        "title": {"type": "string"}, "language": {"type": "string", "enum": ["auto", "en", "hi"]},
        "aspect": {"type": "string", "enum": list(catalog.ASPECTS)}, "engine": {"type": "string"},
        "style": {"type": "string", "enum": list(catalog.STYLES)}, "characters": {"type": "array"},
        "voice": {"type": "object"}, "target_seconds": {"type": "number"}, "director_notes": {"type": "boolean"},
        "max_passes": {"type": "integer"}, "storyboard": {"type": "object"}}}
    bearer = [{"bearer": []}]
    j = {"content": {"application/json": {"schema": req}}}
    return {"openapi": "3.1.0", "security": bearer,
            "components": {"securitySchemes": {"bearer": {"type": "http", "scheme": "bearer",
                                                          "description": "only when the server sets RIGPOP_TOKEN"}}},
            "info": {"title": "Rigpop Director", "version": __version__,
                                         "description": "Agent-native video studio: script in, animated MP4 out."},
            "paths": {"/v1/lint": {"post": {"requestBody": j, "responses": {"200": {"description": "lint report"}}}},
                      "/v1/storyboard": {"post": {"requestBody": j, "responses": {"200": {"description": "storyboard"}}}},
                      "/v1/videos": {"post": {"requestBody": j, "responses": {"202": {"description": "job id"}}}},
                      "/v1/jobs/{id}": {"get": {"parameters": [{"name": "wait", "in": "query"}],
                                                "responses": {"200": {"description": "job"}}}},
                      "/v1/jobs/{id}/revise": {"post": {"responses": {"202": {"description": "new job id"}}}},
                      "/v1/engines": {"get": {}}, "/v1/styles": {"get": {}}, "/v1/characters": {"get": {}},
                      "/v1/props": {"get": {}}}}


def _err(code, msg, status=400, **kw):
    return status, {"ok": False, "errors": [{"code": code, "severity": "error", "message": msg, **kw}]}


def _files(j, base):
    if j.get("status") != "done":
        return j
    res = j["result"]
    links = {}
    for k, p in (res.get("deliverables") or {}).items():
        links[k] = f"{base}/v1/jobs/{j['id']}/files/{os.path.basename(p)}"
    if res.get("contact_sheet"):
        links["contact_sheet"] = f"{base}/v1/jobs/{j['id']}/files/{os.path.basename(res['contact_sheet'])}"
    return {**j, "urls": links}


class Handler(BaseHTTPRequestHandler):
    server_version = f"rigpop-director/{__version__}"

    def log_message(self, *a):
        pass

    def _send(self, status, body, ctype="application/json"):
        data = body if isinstance(body, (bytes, bytearray)) else (
            body.encode() if isinstance(body, str) else json.dumps(body, ensure_ascii=False, indent=1).encode())
        self.send_response(status)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith(("application/json", "text")) else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        if status == 401:
            self.send_header("WWW-Authenticate", 'Bearer realm="rigpop-director"')
        self.end_headers()
        self.wfile.write(data)

    def _json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except ValueError as e:
            raise ValueError(f"body is not JSON: {e}")

    @property
    def base(self):
        return f"http://{self.headers.get('Host', 'localhost')}"

    def _authorized(self):
        want = token()
        if not want:
            return True
        got = self.headers.get("Authorization") or ""
        scheme, _, val = got.partition(" ")
        ok = hmac.compare_digest(val.strip().encode(), want.encode()) if scheme.lower() == "bearer" else False
        if not ok:
            self._send(*_err("E_UNAUTHORIZED", "missing or wrong bearer token", 401,
                             fix={"header": "Authorization: Bearer <RIGPOP_TOKEN>"}))
        return ok

    def do_GET(self):
        try:
            return self._get()
        except DirectorError as e:
            return self._send(400, e.to_dict())

    def _get(self):
        u = urlparse(self.path)
        p, q = u.path.rstrip("/") or "/", parse_qs(u.query)
        if p in PUBLIC:
            return self._send(200, open(os.path.join(ROOT, "llms.txt"), encoding="utf-8").read(), "text/plain")
        if not self._authorized():
            return
        if p == "/openapi.json":
            return self._send(200, openapi())
        lists = {"/v1/engines": catalog.list_engines, "/v1/styles": catalog.list_styles,
                 "/v1/characters": catalog.list_characters, "/v1/props": catalog.list_props,
                 "/v1/voices": catalog.list_voices, "/v1/jobs": jobs.list_jobs}
        if p in lists:
            return self._send(200, lists[p]())
        m = re.fullmatch(r"/v1/jobs/([\w-]+)", p)
        if m:
            j = jobs.wait(m.group(1), min(120, float((q.get("wait") or [0])[0] or 0)))
            if not j:
                return self._send(*_err("E_NO_JOB", "no such job", 404, fix={"get": "/v1/jobs"}))
            return self._send(200, _files(j, self.base))
        m = re.fullmatch(r"/v1/jobs/([\w-]+)/files/([\w.\-]+)", p)
        if m:
            d = jobs.job_dir(m.group(1))
            f = os.path.join(d, m.group(2))
            if not inside(d, f) or os.path.realpath(f) == os.path.realpath(d) or not os.path.isfile(f):
                return self._send(*_err("E_NO_FILE", "no such file", 404))
            return self._send(200, open(f, "rb").read(), mimetypes.guess_type(f)[0] or "application/octet-stream")
        return self._send(*_err("E_NOT_FOUND", f"no route GET {p}", 404, fix={"get": "/openapi.json"}))

    def do_POST(self):
        p = urlparse(self.path).path.rstrip("/")
        if not self._authorized():
            return
        try:
            body = self._json()
        except ValueError as e:
            return self._send(*_err("E_BAD_JSON", str(e)))
        try:
            if p == "/v1/lint":
                return self._send(200, brief.lint(body))
            if p == "/v1/storyboard":
                j = jobs.submit(body, "storyboard", background=False)
                if j["status"] != "done":
                    return self._send(422, j["error"])
                return self._send(200, _files(j, self.base))
            if p == "/v1/videos":
                lint = brief.lint(body)
                if not lint["ok"]:
                    return self._send(422, lint)
                j = jobs.submit(body, "final")
                return self._send(202, {"ok": True, "job_id": j["id"], "poll": f"{self.base}/v1/jobs/{j['id']}?wait=60"})
            m = re.fullmatch(r"/v1/jobs/([\w-]+)/revise", p)
            if m:
                j = jobs.revise(m.group(1), body.get("patch"), body.get("voice"))
                return self._send(202, {"ok": True, "job_id": j["id"], "poll": f"{self.base}/v1/jobs/{j['id']}?wait=60"})
        except DirectorError as e:
            return self._send(422, e.to_dict())
        return self._send(*_err("E_NOT_FOUND", f"no route POST {p}", 404, fix={"get": "/openapi.json"}))


def make_server(host="127.0.0.1", port=8787):
    check_bind(host)
    return ThreadingHTTPServer((host, port), Handler)


def serve(host="127.0.0.1", port=8787):
    httpd = make_server(host, port)
    auth = "bearer token required" if token() else "no auth (loopback only)"
    print(f"Rigpop Director API on http://{host}:{port}  ({auth}; llms.txt at /, OpenAPI at /openapi.json)",
          flush=True)
    httpd.serve_forever()
