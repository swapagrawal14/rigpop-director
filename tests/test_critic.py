from rigpop_director import brief, critic, planner


def sb_and_metas(motion=0.4, still=0.8, dur=6.0, overflow=0):
    req, _ = brief.normalize({"script": ["Hook here now.", "A long host line that goes on.", "Another host line.",
                                         "Third host line.", "Follow for more."]})
    sb = planner.plan(req)
    for s in sb["scenes"][1:4]:
        s["engine"] = "cutout"
        s["gestures"] = []
    metas = {s["id"]: {"duration": dur, "stats": {"motion_mean": motion, "still_ratio": still, "longest_frozen_s": 0},
                       "render": {"caption_overflow": overflow}} for s in sb["scenes"]}
    return sb, metas


def test_static_scenes_get_auto_fixes():
    sb, metas = sb_and_metas()
    rep = critic.review(sb, metas, {"lufs": -14.1, "true_peak": -1.5})
    codes = {n["code"] for n in rep["notes"]}
    assert "STATIC_SHOT" in codes and "SAME_ENGINE_RUN" in codes
    assert rep["verdict"] == "NEEDS_WORK" and rep["auto_fixable"] > 0
    new, changed = critic.apply_notes(sb, rep)
    assert changed
    s2 = next(s for s in new["scenes"] if s["id"] == "s02")
    assert s2["camera"] != "static" and s2["gestures"]


def test_clean_scenes_pass():
    sb, metas = sb_and_metas(motion=2.5, still=0.05, dur=3.0)
    for s in sb["scenes"]:
        s["gestures"] = [{"word": 1, "pose": "point"}]
    sb["scenes"][2]["engine"] = "doodle"
    rep = critic.review(sb, metas, {"lufs": -14.0, "true_peak": -1.6})
    assert rep["score"] >= 80, rep["notes"]


def test_caption_overflow_reduces_chunk():
    sb, metas = sb_and_metas(motion=2.5, still=0.05, dur=3.0, overflow=2)
    rep = critic.review(sb, metas)
    n = next(n for n in rep["notes"] if n["code"] == "CAPTION_OVERFLOW")
    assert n["fix"]["caption_words"] < sb["scenes"][0]["caption_words"]


def test_locked_scene_is_not_changed():
    sb, metas = sb_and_metas()
    sb["scenes"][1]["locked"] = True
    rep = critic.review(sb, metas)
    new, changed = critic.apply_notes(sb, rep)
    assert "s02" not in changed


def test_loudness_note_is_for_agent():
    sb, metas = sb_and_metas(motion=2.5, still=0.05, dur=3.0)
    rep = critic.review(sb, metas, {"lufs": -25.0, "true_peak": -3})
    n = next(n for n in rep["notes"] if n["code"] == "LOUDNESS")
    assert n["auto"] is False


def test_notes_markdown():
    sb, metas = sb_and_metas()
    rep = critic.review(sb, metas)
    md = critic.notes_markdown([{"pass": 0, "report": rep, "applied": True, "rerendered": ["s02"]}])
    assert "Director's notes" in md and "s02" in md
