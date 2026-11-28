import numpy as np

from rigpop_director import audio as A, tts


def test_estimate_words_monotonic():
    ws = tts.estimate_words("one two three four", 0.2, 2.2)
    assert len(ws) == 4 and ws[0]["start"] >= 0.2 and ws[-1]["end"] <= 2.2
    assert all(a["start"] < b["start"] for a, b in zip(ws, ws[1:]))


def test_silent_provider(tmp_path):
    r = tts.speak("hello there my friend", "en", voice={"provider": "silent"})
    assert r["duration"] > 0.8 and len(r["words"]) == 4


def test_envelope_and_shapes():
    t = np.arange(A.SR) / A.SR
    a = (np.sin(2 * np.pi * 220 * t) * (t > 0.5)).astype(np.float32) * 0.5
    lv, zc = A.envelope(a, 24, 24)
    shapes = A.mouth_shapes(lv, zc)
    assert shapes[2] == "rest" and shapes[-3] != "rest"


def test_loudnorm_and_measure(tmp_path):
    t = np.arange(A.SR * 3) / A.SR
    a = (np.sin(2 * np.pi * 440 * t) * 0.05).astype(np.float32)
    src, dst = str(tmp_path / "a.wav"), str(tmp_path / "b.wav")
    A.write_wav(src, a)
    A.loudnorm(src, dst)
    m = A.measure(dst)
    assert abs(m["lufs"] - (-14)) < 1.5 and m["true_peak"] <= -0.9


def test_silences():
    a = np.concatenate([np.ones(A.SR) * 0.3, np.zeros(A.SR), np.ones(A.SR) * 0.3]).astype(np.float32)
    s = A.silences(a)
    assert len(s) == 1 and 0.9 < s[0][0] < 1.1


def test_music_bed_not_silent():
    m = A.music_bed(4.0)
    assert np.abs(m).max() > 0.05 and len(m) == 4 * A.SR
