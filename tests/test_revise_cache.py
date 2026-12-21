"""revise_video re-renders only what changed: unchanged scenes come straight from the content-hashed clip cache."""
import json

from rigpop_director import jobs, tts


def test_revise_rerenders_only_changed_scene(tmp_path, monkeypatch):
    monkeypatch.setattr(tts, "CACHE", str(tmp_path / "cache"))  # fresh clip + voice cache for this test only
    home = str(tmp_path / "home")
    req = {"script": ["Your agent can make videos now.", "Just send a short script.", "Follow for more."],
           "aspect": "1:1", "voice": {"provider": "silent"}, "max_passes": 0, "music": True}
    parent = jobs.submit(req, "final", home=home, background=False)
    assert parent["status"] == "done", parent.get("error")
    p_scenes = parent["result"]["scenes"]
    assert set(p_scenes) == {"s01", "s02", "s03"}
    assert not any(s["cached"] for s in p_scenes.values())  # cold cache: everything renders

    child = jobs.revise(parent["id"], {"s02": {"say": "Just send three short lines."}}, home=home,
                        background=False, max_passes=0)
    assert child["status"] == "done", child.get("error")
    assert child["parent"] == parent["id"]
    c_scenes = child["result"]["scenes"]
    assert c_scenes["s01"]["cached"] is True and c_scenes["s03"]["cached"] is True
    assert c_scenes["s02"]["cached"] is False and c_scenes["s02"]["seconds_to_render"] is not None
    qa = json.load(open(child["result"]["deliverables"]["qa_report"]))
    assert qa["render_cache"]["passes"][0] == {"pass": 0, "cached": ["s01", "s03"], "rendered": ["s02"],
                                               "render_seconds": {"s02": c_scenes["s02"]["seconds_to_render"]}}
    sb = json.load(open(child["result"]["deliverables"]["qa_report"].replace("qa_report.json", "storyboard.json")))
    assert sb["scenes"][1]["say"] == "Just send three short lines." and sb["scenes"][1]["locked"] is True
    # timings are recorded for both runs (printed with `pytest -s`)
    timings = {"parent_render_seconds": parent["result"]["render_seconds"],
               "parent_scene_seconds": {k: v["seconds_to_render"] for k, v in p_scenes.items()},
               "revise_render_seconds": child["result"]["render_seconds"],
               "revise_scene_seconds": {k: v["seconds_to_render"] for k, v in c_scenes.items()}}
    print("REVISE_CACHE_TIMINGS", json.dumps(timings))
    assert timings["revise_scene_seconds"]["s01"] == 0.0 and timings["revise_scene_seconds"]["s03"] == 0.0
    assert timings["revise_scene_seconds"]["s02"] > 0 and all(v > 0 for v in timings["parent_scene_seconds"].values())
