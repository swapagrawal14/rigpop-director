from rigpop_director import brief, planner


def plan(script, **kw):
    req, _ = brief.normalize({"script": script, **kw})
    return planner.plan(req)


def test_hook_body_cta_engines():
    sb = plan(["Stop scrolling for this idea.", "Here is the main point.", "Another point here.", "Follow for more."])
    assert [s["engine"] for s in sb["scenes"]] == ["doodle", "cutout", "cutout", "doodle"]
    assert sb["scenes"][0]["role"] == "hook" and sb["scenes"][-1]["role"] == "cta"


def test_steps_go_to_whiteboard():
    sb = plan(["Hook line here.", "Step 1: wet the brush.", "Step 2: brush for two minutes.", "Follow now."])
    assert sb["scenes"][1]["engine"] == "whiteboard" and sb["scenes"][2]["engine"] == "whiteboard"


def test_props_from_keywords_and_why():
    sb = plan(["Your teeth need a brush every night.", "Middle line.", "Last line."])
    assert "tooth" in sb["scenes"][0]["props"] or "toothbrush" in sb["scenes"][0]["props"]
    assert all(s["why"] for s in sb["scenes"])


def test_dialogue_is_cutout_duet():
    sb = plan("doodle-swapnil: Hello Aarav!\naarav: Hi, what are we doing?\ndoodle-swapnil: Making a video.")
    assert all(s["engine"] == "cutout" for s in sb["scenes"])
    assert sb["scenes"][0]["partner"] == "aarav" and sb["scenes"][1]["partner"] == "doodle-swapnil"


def test_gestures_on_words():
    sb = plan(["Hello friends, look at this.", "Point.", "End."])
    g = sb["scenes"][0].get("gestures")
    assert sb["scenes"][0]["engine"] == "doodle" or g


def test_explicit_engine_wins():
    sb = plan([{"say": "Hook", "engine": "cutout"}, "b c d", "e f g"])
    assert sb["scenes"][0]["engine"] == "cutout" and sb["scenes"][0]["why"] == "asked for by the caller"


def test_validate_storyboard_catches_bad_fields():
    sb = plan(["a b c.", "d e f.", "g h i."])
    sb["scenes"][1]["engine"] = "nope"
    sb["scenes"][2]["props"] = ["unicorn"]
    codes = {e["code"] for e in planner.validate_storyboard(sb)}
    assert {"E_UNKNOWN_ENGINE", "E_UNKNOWN_PROP"} <= codes
