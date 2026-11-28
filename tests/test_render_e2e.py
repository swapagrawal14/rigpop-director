"""End-to-end: silent voice, real render through every native engine, critic loop, deliverables."""
import json
import os
import subprocess

from rigpop_director import director


def test_make_video_end_to_end(tmp_path):
    req = {"script": ["Your agent can make videos now.", "Just send a short script.",
                      "Step 1: the director plans each scene.", "Follow for more."],
           "aspect": "1:1", "voice": {"provider": "silent"}, "max_passes": 1, "music": True}
    r = director.make(req, str(tmp_path))
    d = r["deliverables"]
    for k in ("video", "thumbnail", "captions", "qa_report", "director_notes"):
        assert os.path.exists(d[k]), k
    assert set(r["engines_used"]) >= {"doodle", "cutout", "whiteboard"}
    p = director.probe(d["video"])
    assert p["width"] == 960 and p["height"] == 960 and 6 < p["duration"] < 25
    qa = json.load(open(d["qa_report"]))
    assert qa["passes"] and "score" in qa and qa["loudness"]["lufs"] is not None
    assert r["title"] and r["hashtags"]
    # audio stream exists
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_name",
                          "-of", "csv=p=0", d["video"]], capture_output=True, text=True).stdout
    assert "aac" in out


def test_storyboard_mode(tmp_path):
    r = director.storyboard({"script": ["Hook line now.", "Middle line here.", "Follow for more."],
                             "aspect": "9:16"}, str(tmp_path))
    assert os.path.exists(r["contact_sheet"]) and len(r["storyboard"]["scenes"]) == 3
    assert "make_video" in r["next"]


def test_edited_storyboard_renders(tmp_path):
    sb = director.storyboard({"script": ["Hook line now.", "Middle line here.", "Follow for more."],
                              "aspect": "1:1"}, str(tmp_path / "sb"), with_stills=False)["storyboard"]
    sb["voice"] = {"provider": "silent"}
    sb["scenes"][1]["engine"] = "whiteboard"
    sb["scenes"][1]["locked"] = True
    r = director.make({"storyboard": sb, "max_passes": 0}, str(tmp_path / "out"))
    assert "whiteboard" in r["engines_used"] and os.path.exists(r["deliverables"]["video"])


def test_props_list_and_prop_times(tmp_path):
    from rigpop_director import brief, planner
    req, _ = brief.normalize({"script": [{"say": "Your teeth love a new toothbrush.", "props": ["tooth", "toothbrush"],
                                          "engine": "doodle"}, "b c d.", "e f g."]})
    sb = planner.plan(req)
    assert sb["scenes"][0]["props"] == ["tooth", "toothbrush"]
    words = [{"word": w, "start": i * 0.3, "end": i * 0.3 + 0.25} for i, w in enumerate("Your teeth love a new toothbrush.".split())]
    t = director._prop_times(sb["scenes"][0], words)
    assert len(t) == 2 and t[1] > t[0]


def test_vidliboom_external_engine(tmp_path):
    import pytest
    from rigpop_director import catalog
    if not catalog.engine_available("vidliboom"):
        pytest.skip("vidliboom not installed (rigpop-director engines fetch vidliboom)")
    r = director.make({"script": [{"say": "Arre yaar, baarish phir se!", "engine": "vidliboom"}, "Second line here.",
                                  "Follow for more."], "voice": {"provider": "silent"}, "max_passes": 0, "aspect": "1:1"},
                      str(tmp_path))
    assert "vidliboom" in r["engines_used"]
