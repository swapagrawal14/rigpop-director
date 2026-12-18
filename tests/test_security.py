"""Scene-id validation, path containment and bearer-token auth on the HTTP API."""
import json
import os
import threading
import urllib.error
import urllib.request

import pytest

from rigpop_director import api, brief, director, jobs, planner
from rigpop_director.errors import DirectorError
from rigpop_director.safepath import inside, safe_join

OP = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never route localhost via a proxy


def _sb(*ids):
    return {"aspect": "1:1", "style": "rigpop-pop", "scenes": [
        {"id": i, "say": "Hello there friend.", "engine": "cutout", "style": "rigpop-pop"} for i in ids]}


# ------------------------------------------------------------------ scene ids
@pytest.mark.parametrize("sid", ["s01", "hook", "a", "intro_2", "x-y", "0", "a" * 40])
def test_good_scene_ids(sid):
    assert brief.scene_id_issues([{"id": sid}], "scenes") == []


@pytest.mark.parametrize("sid", ["../../etc/x", "a/b", "S01", "-a", "_a", "", "a" * 41, "s 1", "s01.mp4", "..",
                                 "/abs", "x\x00y", 7])
def test_bad_scene_ids_get_structured_error(sid):
    errs = brief.scene_id_issues([{"id": sid}], "storyboard.scenes")
    assert len(errs) == 1
    e = errs[0]
    assert e["code"] == "E_BAD_SCENE_ID" and e["severity"] == "error" and e["path"] == "storyboard.scenes[0].id"
    fixed = e["fix"]["set"]["storyboard.scenes[0].id"]
    assert brief.SCENE_ID_RE.match(fixed) and e["fix"]["pattern"] == brief.SCENE_ID_RE.pattern


def test_duplicate_scene_ids():
    errs = planner.validate_storyboard(_sb("s01", "s01"))
    assert [e["code"] for e in errs] == ["E_DUPLICATE_SCENE_ID"]


def test_lint_checks_storyboard_scene_ids():
    r = brief.lint({"storyboard": _sb("s01", "../../pwned")})
    assert not r["ok"] and r["errors"][0]["code"] == "E_BAD_SCENE_ID"
    assert brief.lint({"storyboard": _sb("s01", "s02")})["ok"]


def test_lint_checks_script_item_ids():
    r = brief.lint({"script": [{"say": "a b c.", "id": "../x"}, "d e f.", "g h i."]})
    assert "E_BAD_SCENE_ID" in {e["code"] for e in r["errors"]}


def test_make_refuses_traversal_scene_id_before_rendering(tmp_path):
    sb = _sb("s01", "../../../../tmp/pwned")
    sb["voice"] = {"provider": "silent"}
    with pytest.raises(DirectorError) as ei:
        director.make({"storyboard": sb, "max_passes": 0}, str(tmp_path))
    assert ei.value.issues[0]["code"] == "E_BAD_SCENE_ID"


# ------------------------------------------------------------------ containment
def test_safe_join_and_inside(tmp_path):
    base = str(tmp_path)
    assert safe_join(base, "s01-abc.mp4").startswith(base)
    for bad in ("../x", "../../etc/passwd", "/etc/passwd", ".", "a/../../x"):
        with pytest.raises(DirectorError) as ei:
            safe_join(base, bad)
        assert ei.value.issues[0]["code"] == "E_UNSAFE_PATH"
    os.symlink("/etc", os.path.join(base, "link"))
    assert not inside(base, os.path.join(base, "link", "passwd"))  # symlinks are resolved


def test_render_scene_containment_is_independent_of_lint(tmp_path):
    """Defence in depth: even a scene that skipped validation cannot write outside the clip dir."""
    sb = director.prepare({"storyboard": dict(_sb("s01"), voice={"provider": "silent"})})[0]
    v = director.voice_scenes(sb)["s01"]
    sc = dict(sb["scenes"][0], id="../../escaped")
    with pytest.raises(DirectorError) as ei:
        director.render_scene(sb, sc, v, 96, 96, str(tmp_path / "clips"))
    assert ei.value.issues[0]["code"] == "E_UNSAFE_PATH"
    assert not list(tmp_path.parent.glob("escaped*"))


def test_job_dir_containment(tmp_path):
    assert jobs.job_dir("20260101-000000-abcdef", str(tmp_path)).startswith(str(tmp_path))
    for bad in ("..", "../..", "../../etc", "/etc", "."):
        with pytest.raises(DirectorError):
            jobs.job_dir(bad, str(tmp_path))
    with pytest.raises(DirectorError):
        jobs.get("../../etc", str(tmp_path))
    with pytest.raises(DirectorError):
        jobs.revise("../..", {"s01": {"say": "x"}}, home=str(tmp_path), background=False)


# ------------------------------------------------------------------ auth
@pytest.fixture
def server(monkeypatch):
    def start(tok=None):
        if tok:
            monkeypatch.setenv("RIGPOP_TOKEN", tok)
        else:
            monkeypatch.delenv("RIGPOP_TOKEN", raising=False)
        srv = api.make_server("127.0.0.1", 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        started.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}"
    started = []
    yield start
    for s in started:
        s.shutdown()
        s.server_close()


def _code(url, token=None, data=None, method=None):
    h = {"Content-Type": "application/json"}
    if token is not None:
        h["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        r = OP.open(req)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_token_auth(server):
    base = server("s3cret-token")
    # public
    assert _code(base + "/")[0] == 200 and _code(base + "/llms.txt")[0] == 200
    # protected GETs and POSTs
    for path in ("/openapi.json", "/v1/engines", "/v1/jobs", "/v1/jobs/nope"):
        st, body = _code(base + path)
        assert st == 401 and json.loads(body)["errors"][0]["code"] == "E_UNAUTHORIZED", path
        assert _code(base + path, token="wrong")[0] == 401
    assert _code(base + "/v1/engines", token="s3cret-token")[0] == 200
    lint = json.dumps({"script": ["a b", "c d", "e f"]}).encode()
    assert _code(base + "/v1/lint", data=lint)[0] == 401
    assert _code(base + "/v1/lint", token="s3cret-tokenX", data=lint)[0] == 401
    st, body = _code(base + "/v1/lint", token="s3cret-token", data=lint)
    assert st == 200 and json.loads(body)["ok"] is True
    # Basic auth with the right secret is still not a bearer token
    req = urllib.request.Request(base + "/v1/engines", headers={"Authorization": "Basic s3cret-token"})
    with pytest.raises(urllib.error.HTTPError) as ei:
        OP.open(req)
    assert ei.value.code == 401 and ei.value.headers["WWW-Authenticate"].startswith("Bearer")


def test_no_token_on_loopback_stays_open(server):
    base = server(None)
    assert _code(base + "/v1/engines")[0] == 200


def test_refuses_public_bind_without_token(monkeypatch):
    monkeypatch.delenv("RIGPOP_TOKEN", raising=False)
    for host in ("0.0.0.0", "::", "192.168.1.10"):
        with pytest.raises(DirectorError) as ei:
            api.make_server(host, 0)
        assert ei.value.issues[0]["code"] == "E_TOKEN_REQUIRED"
    for host in ("127.0.0.1", "localhost", "::1"):
        api.check_bind(host)  # no raise
    monkeypatch.setenv("RIGPOP_TOKEN", "t")
    api.check_bind("0.0.0.0")  # allowed once a token is set


def test_cli_serve_refuses_public_bind(tmp_path):
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if k != "RIGPOP_TOKEN"}
    p = subprocess.run([sys.executable, "-m", "rigpop_director", "serve", "--host", "0.0.0.0", "--port", "0"],
                       capture_output=True, text=True, env=env, timeout=60,
                       cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    assert p.returncode == 2 and "E_TOKEN_REQUIRED" in p.stdout


def test_job_file_route_contained(server, tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setattr(jobs, "HOME", str(home))
    d = home / "jobs" / "job1"
    d.mkdir(parents=True)
    (d / "captions.srt").write_text("1\n")
    (home / "jobs" / "secret.txt").write_text("nope")
    base = server(None)
    assert _code(base + "/v1/jobs/job1/files/captions.srt")[0] == 200
    import http.client
    port = int(base.rsplit(":", 1)[1])
    for raw in ("/v1/jobs/job1/files/..", "/v1/jobs/job1/files/../secret.txt"):
        c = http.client.HTTPConnection("127.0.0.1", port)
        c.request("GET", raw)  # sent verbatim, no client-side normalisation
        r = c.getresponse()
        assert r.status in (400, 404) and b"nope" not in r.read(), raw
        c.close()
