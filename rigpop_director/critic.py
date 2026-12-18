"""The critic: watches a rendered cut (per-scene frame stats + audio) and writes director's notes.

Every note is machine-readable:
    {"scene": "s03", "code": "STATIC_SHOT", "severity": "major", "evidence": {...},
     "note": "human sentence", "fix": {"camera": "push", "gestures": [...]}, "auto": true}

The number this produces is a RULE score: the same rules decide the auto-fixes and the penalty, so it measures
"how many of our own rules are still broken", not independent quality. It is reported as `rule_score` (`score` is
kept as a backward-compatible alias). The independent check of the delivered file is probe.py.

`auto` notes carry a storyboard patch the director applies by itself on the next pass (only those scenes are
re-rendered). Advisory notes (`auto: false`) are for the calling agent: they need new words or a new choice.
"""
from . import catalog
from .planner import match_props

PENALTY = {"major": 8, "minor": 4, "info": 0}

# Thresholds were calibrated on 720p renders of the bundled engines (mean absolute luma change per frame on a
# 90x160 thumbnail, 0..255). A talking cutout with no camera or gesture work sits around 0.4-0.7.
STATIC_MOTION = 0.9
STILL_RATIO = 0.55
LONG_SCENE = 4.5
WPS_FAST = {"en": 3.4, "hi": 3.0}


def _auto_gestures(scene, n_words):
    ch = catalog.characters().get(scene.get("speaker"), {})
    poses = ch.get("poses") or []
    if not poses:
        return []
    have = {g["word"] for g in scene.get("gestures") or []}
    out = list(scene.get("gestures") or [])
    order = ["point", "open", "thumbs", "wave"]
    order = [p for p in order if p in poses] or poses
    i = 0
    for w in range(1, max(2, n_words), 6):
        if any(abs(w - h) < 4 for h in have):
            continue
        out.append({"word": w, "pose": order[i % len(order)], "hold": 1.4})
        i += 1
    return sorted(out, key=lambda g: g["word"])


def review(storyboard, scenes_meta, final_audio=None, target_seconds=None):
    notes = []
    sc_list = storyboard["scenes"]
    lang = storyboard.get("language", "en")
    for i, sc in enumerate(sc_list):
        m = scenes_meta.get(sc["id"], {})
        st = m.get("stats", {})
        dur = m.get("duration", 0)
        n_words = len(sc["say"].split())
        motion = st.get("motion_mean", 0)
        still = st.get("still_ratio", 0)
        ev = {"motion_mean": motion, "still_ratio": still, "seconds": round(dur, 2)}
        if motion < STATIC_MOTION or still > STILL_RATIO or st.get("longest_frozen_s", 0) > 1.2:
            fix = {}
            if sc.get("camera", "static") == "static":
                fix["camera"] = "push" if dur > 4 else "punch"
            elif sc.get("camera") in ("push", "pull") and sc["engine"] == "cutout":
                fix["camera"] = "punch"
            if sc["engine"] == "cutout":
                g = _auto_gestures(sc, n_words)
                if len(g) > len(sc.get("gestures") or []):
                    fix["gestures"] = g
                if not sc.get("props"):
                    fix["props"] = match_props(sc["say"]) or ["bulb"]
            notes.append({"scene": sc["id"], "code": "STATIC_SHOT", "severity": "major", "evidence": ev,
                          "note": f"{sc['id']} sits still for too long ({still:.0%} of frames barely move). "
                                  "Give it camera life and acting beats.", "fix": fix, "auto": bool(fix)})
        if sc["engine"] == "cutout" and dur > 3.0 and not sc.get("gestures") and not any(
                n["scene"] == sc["id"] for n in notes):
            g = _auto_gestures(sc, n_words)
            if g:
                notes.append({"scene": sc["id"], "code": "NO_ACTING", "severity": "major", "evidence": ev,
                              "note": f"{sc['speaker']} talks for {dur:.1f} s without one gesture. Act it out "
                                      "pose-to-pose on the stressed words.", "fix": {"gestures": g}, "auto": True})
        if dur > LONG_SCENE and sc.get("camera", "static") == "static" and not any(
                n["scene"] == sc["id"] and n["code"] == "STATIC_SHOT" for n in notes):
            notes.append({"scene": sc["id"], "code": "LONG_HOLD", "severity": "minor", "evidence": ev,
                          "note": f"{sc['id']} holds one framing for {dur:.1f} s; push in slowly.",
                          "fix": {"camera": "push"}, "auto": True})
        if m.get("render", {}).get("caption_overflow", 0) > 0 and sc.get("caption_words", 4) > 2:
            notes.append({"scene": sc["id"], "code": "CAPTION_OVERFLOW", "severity": "minor",
                          "evidence": {"overflowed_groups": m["render"]["caption_overflow"],
                                       "caption_words": sc.get("caption_words")},
                          "note": f"Captions in {sc['id']} had to shrink or wrap; show fewer words at a time.",
                          "fix": {"caption_words": max(2, sc.get("caption_words", 4) - 2)}, "auto": True})
        hl = (sc.get("headline") or "").split()
        if sc["engine"] in ("doodle", "whiteboard") and len(hl) > 4:
            notes.append({"scene": sc["id"], "code": "HEADLINE_LONG", "severity": "minor",
                          "evidence": {"headline": sc["headline"]},
                          "note": "Kinetic headlines read best at 2-4 words.", "fix": {"headline": " ".join(hl[:3])},
                          "auto": True})
        if dur > 0 and n_words / max(0.1, dur) > WPS_FAST.get(lang, 3.4):
            notes.append({"scene": sc["id"], "code": "TOO_FAST", "severity": "minor",
                          "evidence": {"words_per_second": round(n_words / dur, 2)},
                          "note": f"{sc['id']} is dense ({n_words} words in {dur:.1f} s). Cut a few words or split "
                                  "the line in two.", "fix": {"rewrite": "shorter", "max_words": int(dur * 2.6)},
                          "auto": False})
        if sc["engine"] in ("doodle", "whiteboard") and not match_props(sc["say"]):
            notes.append({"scene": sc["id"], "code": "GENERIC_PROP", "severity": "info",
                          "evidence": {"props": sc.get("props")},
                          "note": f"No prop matched the words in {sc['id']}; pick one that shows the idea.",
                          "fix": {"pick_one": catalog.list_props()}, "auto": False})
    # rhythm across scenes: 3+ in a row on the same engine reads as a slideshow
    run = 1
    for i in range(1, len(sc_list)):
        shot = lambda s: (s["engine"], bool(s.get("partner")))  # noqa: E731  (a single after a two-shot is a cut)
        run = run + 1 if shot(sc_list[i]) == shot(sc_list[i - 1]) else 1
        if run >= 3:
            mid = sc_list[i - 1]
            if mid.get("locked"):
                continue
            if mid.get("partner"):
                # dialogue: keep the speaker, cut to a close single (shot / reverse-shot) instead of a cut-away
                fix = {"partner": None, "camera": "push"}
                why = f"Three two-shots in a row; cut to a close single on {mid['speaker']} in {mid['id']}."
            else:
                alt = "doodle" if mid["engine"] != "doodle" else "cutout"
                fix = {"engine": alt}
                if alt == "doodle":
                    fix["props"] = match_props(mid["say"]) or mid.get("props") or ["bulb"]
                why = f"Three {mid['engine']} scenes in a row; cut away in {mid['id']} to break the rhythm."
            notes.append({"scene": mid["id"], "code": "SAME_ENGINE_RUN", "severity": "major",
                          "evidence": {"engine": mid["engine"], "run": run}, "note": why, "fix": fix, "auto": True})
            run = 1
    if sc_list and sc_list[0]["engine"] == "cutout" and sc_list[0].get("camera", "static") == "static":
        notes.append({"scene": sc_list[0]["id"], "code": "SOFT_HOOK", "severity": "minor", "evidence": {},
                      "note": "The first second decides the scroll; open with a punch-in.", "fix": {"camera": "punch"},
                      "auto": True})
    if final_audio:
        lufs = final_audio.get("lufs")
        if lufs is not None and abs(lufs - (-14)) > 2:
            notes.append({"scene": None, "code": "LOUDNESS", "severity": "major", "evidence": final_audio,
                          "note": f"Integrated loudness {lufs} LUFS; target -14 for Reels/Shorts.", "fix": {},
                          "auto": False})
        if final_audio.get("true_peak") is not None and final_audio["true_peak"] > -0.5:
            notes.append({"scene": None, "code": "CLIPPING", "severity": "major", "evidence": final_audio,
                          "note": "True peak above -0.5 dBTP.", "fix": {}, "auto": False})
    total = sum(m.get("duration", 0) for m in scenes_meta.values())
    if target_seconds and abs(total - target_seconds) > max(5, 0.25 * target_seconds):
        notes.append({"scene": None, "code": "OFF_TARGET_LENGTH", "severity": "info",
                      "evidence": {"seconds": round(total, 1), "target": target_seconds},
                      "note": "Length is off target; add or cut lines.", "fix": {}, "auto": False})
    # de-duplicate: one note per (scene, code)
    seen, uniq = set(), []
    for n in notes:
        k = (n["scene"], n["code"])
        if k not in seen:
            seen.add(k)
            uniq.append(n)
    score = max(0, 100 - sum(PENALTY[n["severity"]] for n in uniq))
    per_scene = {}
    for sc in sc_list:
        per_scene[sc["id"]] = max(0, 100 - sum(PENALTY[n["severity"]] * 2 for n in uniq if n["scene"] == sc["id"]))
    return {"rule_score": score, "score": score, "scene_scores": per_scene, "notes": uniq,
            "auto_fixable": sum(1 for n in uniq if n["auto"]),
            "verdict": "PASS" if score >= 80 and not any(n["severity"] == "major" for n in uniq) else "NEEDS_WORK"}


def apply_notes(storyboard, report):
    """Apply every auto fix. Returns (new_storyboard, changed_scene_ids)."""
    import copy
    sb = copy.deepcopy(storyboard)
    by_id = {s["id"]: s for s in sb["scenes"]}
    changed = set()
    for n in report["notes"]:
        if not n.get("auto") or not n.get("scene") or n["scene"] not in by_id:
            continue
        sc = by_id[n["scene"]]
        if sc.get("locked"):
            continue
        for k, v in n["fix"].items():
            if sc.get(k) != v:
                sc[k] = v
                changed.add(sc["id"])
        if n["fix"].get("engine") == "doodle" and sc.get("headline"):
            sc["headline"] = " ".join(sc["headline"].split()[:4])
        sc.setdefault("revisions", []).append(n["code"])
    return sb, sorted(changed)


def notes_markdown(passes):
    out = ["# Director's notes", ""]
    for p in passes:
        out.append(f"## Pass {p['pass']}: rule score {p['report']['rule_score']} ({p['report']['verdict']})")
        if not p["report"]["notes"]:
            out.append("- Clean. Nothing to fix.")
        for n in p["report"]["notes"]:
            tag = "auto-fixed next pass" if n["auto"] and p.get("applied") else ("for the agent" if not n["auto"] else "")
            out.append(f"- **{n['code']}** {('[' + n['scene'] + '] ') if n['scene'] else ''}{n['note']}"
                       + (f" _({tag})_" if tag else ""))
        if p.get("rerendered"):
            out.append(f"- Re-rendered: {', '.join(p['rerendered'])}")
        out.append("")
    out.append("_Rule score = 100 minus penalties from the critic's own rules (the same rules that drive the "
               "auto-fixes). The independent check of the final file is `output_probe` in qa_report.json._")
    return "\n".join(out)
