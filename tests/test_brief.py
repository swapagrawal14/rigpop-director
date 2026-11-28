from rigpop_director import brief


def codes(r):
    return {e["code"] for e in r["errors"]} | {w["code"] for w in r["warnings"]}


def test_ok_request():
    r = brief.lint({"script": ["One line here.", "Two lines here.", "Three lines here."]})
    assert r["ok"] and r["scenes"] == 3 and r["language"] == "en"


def test_thin_brief_gets_template_fix():
    r = brief.lint({"brief": "make a reel about flossing"})
    assert not r["ok"]
    e = r["errors"][0]
    assert e["code"] == "E_BRIEF_TOO_THIN"
    assert isinstance(e["fix"]["set"]["script"], list)


def test_brief_with_sentences_becomes_script():
    n, issues = brief.normalize({"brief": "First idea. Second idea! Third idea?"})
    assert len(n["script"]) == 3 and not [i for i in issues if i["severity"] == "error"]


def test_unknown_style_suggests_closest():
    r = brief.lint({"script": ["a b c.", "d e f.", "g h i."], "style": "anime"})
    e = next(e for e in r["errors"] if e["code"] == "E_UNKNOWN_STYLE")
    assert e["fix"]["set"]["style"] == "anime_cel"


def test_unknown_character_and_engine():
    r = brief.lint({"script": [{"say": "hi there friend", "speaker": "arav", "engine": "dooodle"}]})
    c = codes(r)
    assert "E_UNKNOWN_CHARACTER" in c and "E_UNKNOWN_ENGINE" in c
    e = next(e for e in r["errors"] if e["code"] == "E_UNKNOWN_CHARACTER")
    assert e["fix"]["set"]["script[0].speaker"] == "aarav"


def test_unavailable_external_engine_has_fetch_fix(monkeypatch):
    from rigpop_director import catalog
    monkeypatch.setattr(catalog, "engine_available", lambda n: catalog.ENGINES[n]["kind"] == "native")
    r = brief.lint({"script": ["a b c.", "d e f.", "g h i."], "engine": "screencast"})
    e = next(e for e in r["errors"] if e["code"] == "E_ENGINE_UNAVAILABLE")
    assert "engines fetch screencast" in e["fix"]["run"]


def test_line_too_long_split_fix():
    long = " ".join(["word"] * 60)
    r = brief.lint({"script": [long]})
    e = next(e for e in r["errors"] if e["code"] == "E_LINE_TOO_LONG")
    assert len(e["fix"]["split_into"]) == 2


def test_hindi_detected():
    r = brief.lint({"script": ["रात को ब्रश करना ज़रूरी है।", "दांत साफ़ रहते हैं।", "आज से शुरू करो।"]})
    assert r["language"] == "hi"


def test_cartesia_needs_env(monkeypatch):
    monkeypatch.delenv("CARTESIA_API_KEY", raising=False)
    monkeypatch.delenv("CARTESIA_VOICE_ID", raising=False)
    r = brief.lint({"script": ["a b c.", "d e f.", "g h i."], "voice": {"provider": "cartesia"}})
    assert "E_CARTESIA_NOT_CONFIGURED" in codes(r)


def test_string_script_with_speakers():
    n, _ = brief.normalize({"script": "doodle-swapnil: Hello there!\naarav: Hi didi.\nnarrator: The end."})
    assert [i.get("speaker") for i in n["script"]] == ["doodle-swapnil", "aarav", None]
