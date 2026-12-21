"""probe.py: the independent ffmpeg/ffprobe check of a delivered MP4."""
import json
import os
import subprocess

from rigpop_director import director, probe

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX = os.path.join(ROOT, "examples", "night-brush-hi")


def test_probe_passes_on_shipped_example():
    sb = json.load(open(os.path.join(EX, "storyboard.json"), encoding="utf-8"))
    r = probe.run(os.path.join(EX, "final.mp4"), storyboard=sb)
    assert r["independent"] is True and "error" not in r
    assert set(r["checks"]) == {"black_or_blank", "frozen", "silence", "av_drift", "format"}
    assert r["pass"] is True, r["failed"]
    assert r["checks"]["format"]["actual"] == {"width": 720, "height": 1280, "fps": 24.0}
    assert r["checks"]["black_or_blank"]["frames"] > 600
    assert r["checks"]["av_drift"]["drift_seconds"] <= probe.MAX_AV_DRIFT_S


def test_probe_catches_format_mismatch():
    r = probe.run(os.path.join(EX, "final.mp4"), expected={"width": 1080, "height": 1920, "fps": 30.0})
    assert r["pass"] is False and r["failed"] == ["format"]


def test_probe_catches_black_frozen_silent_and_drift(tmp_path):
    """2 s black + 2 s moving + 2 s frozen picture; 4 s of tone with a 1.5 s hole -> every defect shows up."""
    bad = str(tmp_path / "bad.mp4")
    fc = ("[1:v]split[a][b];[b]trim=start_frame=0:end_frame=1,loop=47:1:0,setpts=N/24/TB[f];"
          "[0:v][a][f]concat=n=3:v=1:a=0[v];[2:a]volume=enable='between(t,0.8,2.8)':volume=0[au]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=black:s=320x240:r=24:d=2",
                    "-f", "lavfi", "-i", "testsrc=s=320x240:r=24:d=2", "-f", "lavfi", "-i", "sine=f=440:d=4",
                    "-filter_complex", fc, "-map", "[v]", "-map", "[au]", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", bad], check=True)
    r = probe.run(bad, expected={"width": 320, "height": 240, "fps": 24.0})
    assert r["pass"] is False
    assert set(r["failed"]) == {"black_or_blank", "frozen", "silence", "av_drift"}
    c = r["checks"]
    assert 1.9 < c["black_or_blank"]["black_seconds"] < 2.1 and c["black_or_blank"]["blank_frames"] >= 48
    assert c["silence"]["longest_gap_seconds"] > probe.MAX_SILENCE_S
    assert c["av_drift"]["drift_seconds"] > 1.5
    assert c["format"]["pass"] is True


def test_probe_reports_missing_file(tmp_path):
    r = probe.run(str(tmp_path / "nope.mp4"))
    assert r["pass"] is False and "error" in r


def test_make_reports_rule_score_and_output_probe(tmp_path):
    r = director.make({"script": ["Hook line right now.", "Middle line here today.", "Follow for more."],
                       "aspect": "1:1", "voice": {"provider": "silent"}, "max_passes": 0}, str(tmp_path))
    assert r["qa"]["rule_score"] == r["qa"]["score"] and r["qa"]["draft_rule_score"] == r["qa"]["draft_score"]
    assert r["output_probe"]["pass"] is True, r["output_probe"]["failed"]
    qa = json.load(open(r["deliverables"]["qa_report"]))
    assert qa["output_probe"]["checks"]["format"]["expected"] == {"width": 960, "height": 960, "fps": 24.0}
    assert "rule score" in open(r["deliverables"]["director_notes"]).read()
