"""rigpop-director CLI. Every command prints JSON on stdout (human progress goes to stderr).

  rigpop-director make request.json [-o out/]        render (director's-notes loop on)
  rigpop-director make -  < request.json              read the request from stdin
  rigpop-director say "line one" "line two" ...       quick render from lines
  rigpop-director storyboard request.json [-o out/]   plan + contact sheet only
  rigpop-director lint request.json                   machine-readable errors with fixes
  rigpop-director revoice out/ --voice cartesia       re-voice a finished render (one command)
  rigpop-director engines [list | fetch NAME]         list engines / clone an external engine repo
  rigpop-director styles | characters | props
  rigpop-director serve [--port 8787]                 HTTP JSON API
  rigpop-director mcp                                 MCP server on stdio
"""
import argparse
import json
import os
import subprocess
import sys

from . import brief, catalog, director
from .errors import DirectorError


def _out(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False, indent=1))
    return code


def _read(path):
    src = sys.stdin.read() if path == "-" else open(path, encoding="utf-8").read()
    return json.loads(src)


def _progress(msg, **kw):
    print(f"[rigpop-director] {msg}", file=sys.stderr, flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="rigpop-director", description="Agent-native video studio")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("request")
    m.add_argument("-o", "--out", default="rigpop-out/latest")
    s = sub.add_parser("say")
    s.add_argument("lines", nargs="+")
    s.add_argument("-o", "--out", default="rigpop-out/say")
    s.add_argument("--voice", default="edge")
    s.add_argument("--aspect", default="9:16")
    s.add_argument("--style", default="rigpop-pop")
    sb = sub.add_parser("storyboard")
    sb.add_argument("request")
    sb.add_argument("-o", "--out", default="rigpop-out/storyboard")
    li = sub.add_parser("lint")
    li.add_argument("request")
    rv = sub.add_parser("revoice")
    rv.add_argument("dir")
    rv.add_argument("--voice", default="cartesia")
    rv.add_argument("--voice-id", default=None, help="defaults to $CARTESIA_VOICE_ID")
    rv.add_argument("--language", default=None, help="cartesia language override (en/hi)")
    en = sub.add_parser("engines")
    en.add_argument("action", nargs="?", default="list", choices=["list", "fetch"])
    en.add_argument("name", nargs="?")
    sub.add_parser("styles")
    sub.add_parser("characters")
    sub.add_parser("props")
    sv = sub.add_parser("serve")
    sv.add_argument("--port", type=int, default=8787)
    sv.add_argument("--host", default="127.0.0.1")
    sub.add_parser("mcp")
    a = ap.parse_args(argv)

    try:
        if a.cmd == "make":
            return _out(director.make(_read(a.request), a.out, _progress))
        if a.cmd == "say":
            return _out(director.make({"script": a.lines, "voice": {"provider": a.voice}, "aspect": a.aspect,
                                       "style": a.style}, a.out, _progress))
        if a.cmd == "storyboard":
            return _out(director.storyboard(_read(a.request), a.out, _progress))
        if a.cmd == "lint":
            r = brief.lint(_read(a.request))
            return _out(r, 0 if r["ok"] else 2)
        if a.cmd == "revoice":
            v = {"provider": a.voice}
            if a.voice_id:
                v["id"] = a.voice_id
            if a.language:
                v["language"] = a.language
            return _out(director.revoice(a.dir, v, _progress))
        if a.cmd == "engines":
            if a.action == "list":
                return _out(catalog.list_engines())
            e = catalog.ENGINES.get(a.name or "")
            if not e or e["kind"] != "external":
                return _out({"ok": False, "errors": [{"code": "E_UNKNOWN_ENGINE", "message": "name an external engine",
                                                      "fix": {"pick_one": [k for k, v in catalog.ENGINES.items()
                                                                           if v["kind"] == "external"]}}]}, 2)
            repo = e["repo"].split()[0]
            dest = os.path.join(catalog.ENGINE_HOME, repo.split("/")[-1])
            os.makedirs(catalog.ENGINE_HOME, exist_ok=True)
            if not os.path.isdir(dest):
                subprocess.run(["git", "clone", "--depth", "1", f"https://github.com/{repo}.git", dest], check=True)
            return _out({"ok": True, "engine": a.name, "path": dest, "available": catalog.engine_available(a.name)})
        if a.cmd == "styles":
            return _out(catalog.list_styles())
        if a.cmd == "characters":
            return _out(catalog.list_characters())
        if a.cmd == "props":
            return _out(catalog.list_props())
        if a.cmd == "serve":
            from .api import serve
            serve(a.host, a.port)
            return 0
        if a.cmd == "mcp":
            from .mcp_server import main as mcp_main
            mcp_main()
            return 0
    except DirectorError as e:
        return _out(e.to_dict(), 2)
    return 1


if __name__ == "__main__":
    sys.exit(main())
