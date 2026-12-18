"""Live edge-tts integration: real network, real Microsoft neural voices, exact word timings.

Skipped unless RIGPOP_LIVE=1:  RIGPOP_LIVE=1 python -m pytest -q -m live
"""
import os

import pytest

from rigpop_director import audio as A, director, probe, tts

pytestmark = [pytest.mark.live,
              pytest.mark.skipif(os.environ.get("RIGPOP_LIVE") != "1", reason="live network test; set RIGPOP_LIVE=1")]


@pytest.mark.parametrize("lang,text", [("en", "Your agent can make videos now."),
                                       ("hi", "रात को ब्रश करना ज़रूरी है।")])
def test_edge_tts_live(tmp_path, monkeypatch, lang, text):
    monkeypatch.setattr(tts, "CACHE", str(tmp_path / "cache"))  # force a real network call, no cache hit
    r = tts.speak(text, lang, voice={"provider": "edge"})
    assert r["provider"] == "edge" and r["voice"] == tts.EDGE_DEFAULT[lang]
    a = A.read_wav(r["wav"])
    assert r["duration"] > 0.8 and abs(a).max() > 0.05  # real speech, not silence
    assert len(r["words"]) >= 3
    assert all(w["end"] > w["start"] >= 0 for w in r["words"])
    assert all(a_["start"] <= b["start"] for a_, b in zip(r["words"], r["words"][1:]))
    assert r["words"][-1]["end"] <= r["duration"] + 0.05


def test_edge_voice_full_render_live(tmp_path, monkeypatch):
    monkeypatch.setattr(tts, "CACHE", str(tmp_path / "cache"))
    res = director.make({"script": ["Your agent can make videos now.", "Just send a short script.",
                                    "Follow for more."], "aspect": "1:1", "max_passes": 0}, str(tmp_path / "out"))
    assert res["voice_provider"] == "edge"
    assert res["output_probe"]["pass"] is True, res["output_probe"]["failed"]
    assert probe.run(res["deliverables"]["video"])["checks"]["silence"]["pass"]
