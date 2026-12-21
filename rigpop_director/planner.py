"""Planner: normalized request -> storyboard (one scene per narration line).

The planner is deliberately rule-based and transparent: every choice it makes is written into the scene
as `why`, so a calling agent can read the storyboard, disagree, and edit it before the final render.
It is a first cut. The director's-notes loop (critic.py) is what tightens it after watching the draft.
"""
import re

from . import catalog
from .brief import scene_id_issues, words_of

STEP_RE = re.compile(r"^\s*(step\s*\d+|\d+[.)]|first(ly)?|second(ly)?|third(ly)?|"
                     r"पहला|दूसरा|तीसरा|सबसे पहले|स्टेप)", re.I)
STOP = set("a an the to of and or is are was it this that for with in on at be you your i we our my me so just "
           "do does can will from as by if not but what how why when then here there its it's now get got "
           "very really also into than them they he she his her has have had would could should may might "
           "every all some any one".split())
HI_STOP = set("है हैं का की के को में से और तो भी ये यह वो कि पर ही एक हम आप तुम था थी थे हो रहा रही रहे अब बस अपने अपना अपनी सकते सकता सकती लिए".split())

GESTURE_WORDS = {
    "wave": ["hello", "hi", "hey", "bye", "namaste", "welcome", "नमस्ते", "हेलो", "बाय"],
    "point": ["tip", "look", "this", "here", "remember", "first", "step", "देखो", "याद", "यह", "पहला"],
    "thumbs": ["great", "yes", "awesome", "perfect", "okay", "nice", "done", "easy", "बढ़िया", "हाँ", "आसान", "बस"],
    "open": ["why", "what", "how", "so", "but", "imagine", "क्यों", "क्या", "कैसे", "लेकिन", "सोचो"],
}


def clean(w):
    return re.sub(r"[^\w\u0900-\u097F']", "", w).lower()


def match_props(text, limit=2):
    ws = [clean(w) for w in words_of(text)]
    found = []
    for w in ws:
        for prop, keys in catalog.PROP_WORDS.items():
            if w in keys and prop not in found:
                found.append(prop)
    return found[:limit]


def headline(text, lang, n=3):
    """Short kinetic headline: the last n content words of the first clause."""
    first = re.split(r"[,;:!?।—]|\.\s", text.strip())[0] or text
    ws = words_of(first)
    stop = HI_STOP if lang == "hi" else STOP
    keep = [re.sub(r"[.,!?।:;\"“”]+$", "", w) for w in ws if clean(w) and clean(w) not in stop]
    if len(keep) < 2:
        keep = [re.sub(r"[.,!?।:;\"“”]+$", "", w) for w in words_of(text) if clean(w) and clean(w) not in stop]
    h = " ".join((keep or ws)[-n:]) if len(keep) > n else " ".join(keep or ws[:n])
    return h.upper() if lang == "en" else h


def gestures_for(text, char):
    poses = catalog.characters()[char].get("poses", [])
    out = []
    for i, w in enumerate(words_of(text)):
        c = clean(w)
        for g, keys in GESTURE_WORDS.items():
            if c in keys and g in poses:
                if not out or i - out[-1]["word"] >= 4:
                    out.append({"word": i, "pose": g})
                break
    return out


def pick_engine(i, n, it, req, speakers_in_script):
    if it.get("engine") and it["engine"] != "auto":
        return it["engine"], "asked for by the caller"
    if req["engine"] != "auto":
        return req["engine"], "request-level engine"
    say = it["say"]
    if it.get("speaker") and speakers_in_script > 1:
        return "cutout", "dialogue between characters"
    if STEP_RE.match(say):
        return "whiteboard", "reads like a step: draw it on"
    if i == 0 and n > 2:
        return "doodle", "hook: open on motion and big type"
    if i == n - 1 and n > 2:
        return "doodle", "call to action: end on a slam-in"
    return "cutout", "a host says it to camera"


def plan(req):
    items = req["script"]
    n = len(items)
    lang = req["language"]
    chars = req["characters"] or ["doodle-swapnil"]
    speakers = {it.get("speaker") for it in items if it.get("speaker")}
    scenes = []
    for i, it in enumerate(items):
        engine, why = pick_engine(i, n, it, req, len(speakers))
        speaker = it.get("speaker") or chars[0]
        role = "hook" if i == 0 else ("cta" if i == n - 1 else "body")
        props = list(it["props"]) if it.get("props") else ([it["prop"]] if it.get("prop") else match_props(it["say"]))
        if not props and engine != "cutout":
            props = ["clapper"] if role == "hook" else (["megaphone"] if role == "cta" else ["bulb"])
        sc = {
            "id": f"s{i + 1:02d}", "role": role, "say": it["say"].strip(), "engine": engine,
            "style": it.get("style") or req["style"], "speaker": speaker,
            "headline": it.get("headline") or headline(it["say"], lang),
            "props": props,
            "camera": it.get("camera") or "static",
            "caption_words": int(it.get("caption_words") or (3 if lang == "hi" else 5)),
            "why": why,
        }
        if it.get("locked"):
            sc["locked"] = True
        if engine == "cutout":
            others = [s for s in speakers if s != speaker]
            if len(speakers) > 1 and others:
                sc["partner"] = sorted(others)[0]
            sc["gestures"] = it.get("gestures") or gestures_for(it["say"], speaker)
        scenes.append(sc)
    title = req.get("title") or derive_title(items, lang)
    return {"version": 1, "title": title, "language": lang, "aspect": req["aspect"], "style": req["style"],
            "voice": req["voice"], "fps": int(req.get("fps") or 24), "hd": bool(req.get("hd")),
            "captions": bool(req.get("captions", True)), "music": bool(req.get("music", True)),
            "seed": int(req.get("seed") or 7), "scenes": scenes}


def derive_title(items, lang):
    first = items[0]["say"] if items else "Rigpop Director"
    ws = words_of(first)
    t = " ".join(ws[:7])
    t = re.sub(r"[.,!?।:;]+$", "", t)
    return t if lang == "hi" else t[:1].upper() + t[1:]


EDITABLE = {"say", "engine", "style", "speaker", "partner", "headline", "props", "camera", "caption_words",
            "gestures", "role"}


def validate_storyboard(sb):
    """Lint an edited storyboard coming back from an agent."""
    from .errors import issue
    errs = []
    if not isinstance(sb, dict) or not isinstance(sb.get("scenes"), list) or not sb["scenes"]:
        return [issue("E_BAD_STORYBOARD", "storyboard needs a non-empty `scenes` list.", "storyboard.scenes")]
    chars = catalog.characters()
    errs += scene_id_issues(sb["scenes"], "storyboard.scenes")
    for i, s in enumerate(sb["scenes"]):
        p = f"storyboard.scenes[{i}]"
        if not isinstance(s, dict):
            errs.append(issue("E_BAD_STORYBOARD", "each scene must be an object", p))
            continue
        if not (s.get("say") or "").strip():
            errs.append(issue("E_EMPTY_LINE", "scene has nothing to say", p + ".say", {"remove": p}))
        if s.get("engine") not in catalog.ENGINES:
            errs.append(issue("E_UNKNOWN_ENGINE", f"engine '{s.get('engine')}' does not exist", p + ".engine",
                              {"pick_one": list(catalog.ENGINES)}))
        elif not catalog.engine_available(s["engine"]):
            errs.append(issue("E_ENGINE_UNAVAILABLE", f"engine '{s['engine']}' is not installed here", p + ".engine",
                              {"run": f"rigpop-director engines fetch {s['engine']}", "or_set": {p + ".engine": "cutout"}}))
        if s.get("style") not in catalog.STYLES:
            errs.append(issue("E_UNKNOWN_STYLE", f"style '{s.get('style')}' does not exist", p + ".style",
                              {"pick_one": list(catalog.STYLES)}))
        for k in ("speaker", "partner"):
            if s.get(k) and s[k] not in chars:
                errs.append(issue("E_UNKNOWN_CHARACTER", f"{k} '{s[k]}' does not exist", f"{p}.{k}",
                                  {"pick_one": list(chars)}))
        for pr in s.get("props") or []:
            if pr not in catalog.list_props():
                errs.append(issue("E_UNKNOWN_PROP", f"prop '{pr}' does not exist", p + ".props",
                                  {"pick_one": catalog.list_props()}))
        if s.get("camera", "static") not in ("static", "push", "pull", "pan", "punch"):
            errs.append(issue("E_BAD_CAMERA", f"camera '{s.get('camera')}'", p + ".camera",
                              {"pick_one": ["static", "push", "pull", "pan", "punch"]}))
        if not s.get("id"):
            s["id"] = f"s{i + 1:02d}"
    return errs
