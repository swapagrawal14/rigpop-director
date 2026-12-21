"""Request normalisation + lint. Agents get every problem at once, each with a concrete fix."""
import copy
import difflib
import os
import re

from . import catalog
from .errors import issue

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
SENT_SPLIT = re.compile(r"(?<=[.!?।])\s+")
LINE_RE = re.compile(r"^\s*([A-Za-z0-9_\-]+)\s*(?:\[([a-z0-9_\-]+)\])?\s*:\s*(.+)$")
# Scene ids end up in file names (clip cache, job files), so they are a closed alphabet.
SCENE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")

DEFAULTS = {
    "language": "auto", "aspect": "9:16", "engine": "auto", "style": "rigpop-pop", "characters": None,
    "voice": {"provider": "edge"}, "target_seconds": None, "director_notes": True, "max_passes": 2,
    "hd": False, "captions": True, "music": True, "title": None, "fps": 24, "seed": 7,
}

TEMPLATE = [
    {"say": "Hook: one punchy line that makes people stop scrolling.", "engine": "doodle"},
    {"say": "Point one, said the way you'd say it to a friend.", "speaker": "doodle-swapnil"},
    {"say": "Point two, with a concrete example.", "speaker": "doodle-swapnil"},
    {"say": "Step three, if it's a how-to.", "engine": "whiteboard"},
    {"say": "Call to action: follow, save, or try it today.", "engine": "doodle"},
]


def _suggest_id(sid, i):
    s = re.sub(r"[^a-z0-9_-]+", "-", str(sid).lower()).strip("-_")[:40]
    return s if s and SCENE_ID_RE.match(s) else f"s{i + 1:02d}"


def scene_id_issues(scenes, prefix):
    """One structured error per bad or duplicate scene id. `scenes` is a list of dicts; missing ids are fine
    (the planner assigns s01, s02, ...)."""
    out, seen = [], set()
    for i, sc in enumerate(scenes or []):
        if not isinstance(sc, dict) or sc.get("id") is None:
            continue
        sid, p = sc["id"], f"{prefix}[{i}].id"
        if not isinstance(sid, str) or not SCENE_ID_RE.match(sid):
            out.append(issue("E_BAD_SCENE_ID", f"scene id {sid!r} is not allowed: use 1-40 characters of a-z, 0-9, "
                             "'_' or '-', starting with a letter or digit.", p,
                             {"set": {p: _suggest_id(sid, i)}, "pattern": SCENE_ID_RE.pattern}))
        elif sid in seen:
            out.append(issue("E_DUPLICATE_SCENE_ID", f"scene id {sid!r} is used twice.", p,
                             {"set": {p: f"{sid}-{i + 1}"[:40]}}))
        seen.add(sid)
    return out


def words_of(text):
    return [w for w in re.split(r"\s+", text.strip()) if w]


def est_seconds(text, lang):
    n = len(words_of(text))
    return n / (2.3 if lang == "hi" else 2.6) + 0.5


def detect_lang(texts):
    s = " ".join(texts)
    return "hi" if len(DEVANAGARI.findall(s)) > len(s) * 0.15 else "en"


def _close(name, options):
    m = difflib.get_close_matches(str(name), list(options), n=1, cutoff=0.3)
    return m[0] if m else list(options)[0]


def _script_items(req):
    """script may be a list of dicts/strings or a string of lines ("speaker: text" or plain)."""
    sc = req.get("script")
    items = []
    if isinstance(sc, str):
        for ln in sc.splitlines():
            ln = ln.strip()
            if not ln or ln.startswith("#"):
                continue
            m = LINE_RE.match(ln)
            if m and (m.group(1).lower() in catalog.characters() or m.group(1).lower() in ("narrator", "vo")):
                d = {"say": m.group(3).strip()}
                if m.group(1).lower() not in ("narrator", "vo"):
                    d["speaker"] = m.group(1).lower()
                if m.group(2):
                    d["engine"] = m.group(2)
                items.append(d)
            else:
                items.append({"say": ln})
    elif isinstance(sc, list):
        for x in sc:
            items.append({"say": x} if isinstance(x, str) else dict(x))
    return items


def normalize(req):
    """Returns (normalized_request, issues). Never raises."""
    req = dict(req or {})
    issues = []
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}
    for k in DEFAULTS:
        if req.get(k) is not None:
            out[k] = req[k]
    if isinstance(out["voice"], str):
        out["voice"] = {"provider": out["voice"]}
    known = set(DEFAULTS) | {"brief", "script", "scenes", "storyboard", "job_id", "out_dir", "wait"}
    for k in req:
        if k not in known:
            issues.append(issue("W_UNKNOWN_FIELD", f"Unknown field '{k}' was ignored.", k,
                                {"allowed": sorted(known)}, "warning"))

    items = _script_items(req)
    issues += scene_id_issues(items, "script")
    brief = (req.get("brief") or "").strip()
    if not items and brief:
        sents = [s.strip() for s in SENT_SPLIT.split(brief) if s.strip()]
        if len(sents) >= 3:
            items = [{"say": s} for s in sents]
        else:
            issues.append(issue(
                "E_BRIEF_TOO_THIN",
                "The brief reads like a request, not narration. Rigpop Director voices exactly what you send, "
                "so send 3-10 lines of narration (a hook, the points, a call to action).",
                "brief", {"set": {"script": TEMPLATE}, "about": brief[:200]}, docs="SKILL.md#writing-the-script"))
    if not items and not brief:
        issues.append(issue("E_NO_CONTENT", "Send `script` (lines to say) or `brief` (3+ sentences of narration).",
                            "script", {"set": {"script": TEMPLATE}}))
    out["script"] = items

    # language
    lang = out["language"]
    if lang not in ("auto", "en", "hi"):
        issues.append(issue("E_BAD_LANGUAGE", f"language '{lang}' is not supported.", "language",
                            {"pick_one": ["auto", "en", "hi"]}))
        lang = "auto"
    det = detect_lang([i.get("say", "") for i in items]) if items else "en"
    if lang == "auto":
        lang = det
    elif lang != det and items:
        issues.append(issue("W_LANGUAGE_MISMATCH",
                            f"language is '{lang}' but the script looks like '{det}'. Hindi reads best in Devanagari.",
                            "language", {"set": {"language": det}}, "warning"))
    out["language"] = lang

    if out["aspect"] not in catalog.ASPECTS:
        issues.append(issue("E_BAD_ASPECT", f"aspect '{out['aspect']}' is not supported.", "aspect",
                            {"pick_one": list(catalog.ASPECTS)}))

    if out["style"] not in catalog.STYLES:
        issues.append(issue("E_UNKNOWN_STYLE", f"style '{out['style']}' does not exist.", "style",
                            {"set": {"style": _close(out["style"], catalog.STYLES)}, "pick_one": list(catalog.STYLES)}))

    def check_engine(name, path):
        if name in (None, "auto"):
            return
        if name not in catalog.ENGINES:
            issues.append(issue("E_UNKNOWN_ENGINE", f"engine '{name}' does not exist.", path,
                                {"set": {path: _close(name, catalog.ENGINES)}, "pick_one": ["auto", *catalog.ENGINES]}))
        elif not catalog.engine_available(name):
            e = catalog.ENGINES[name]
            issues.append(issue("E_ENGINE_UNAVAILABLE",
                                f"engine '{name}' ({e['summary']}) is not installed here.", path,
                                {"run": f"rigpop-director engines fetch {name}", "or_set": {path: "auto"}},
                                docs="SKILL.md#engines"))

    check_engine(out["engine"], "engine")

    chars = catalog.characters()
    if out["characters"] is None:
        out["characters"] = ["doodle-swapnil"]
    if isinstance(out["characters"], str):
        out["characters"] = [out["characters"]]
    for i, c in enumerate(out["characters"]):
        if c not in chars:
            issues.append(issue("E_UNKNOWN_CHARACTER", f"character '{c}' does not exist.", f"characters[{i}]",
                                {"set": {f"characters[{i}]": _close(c, chars)}, "pick_one": list(chars)}))

    total = 0.0
    for i, it in enumerate(items):
        p = f"script[{i}]"
        say = (it.get("say") or "").strip()
        if not say:
            issues.append(issue("E_EMPTY_LINE", "This line has nothing to say.", p + ".say", {"remove": p}))
            continue
        n = len(words_of(say))
        if n > 45:
            mid = n // 2
            w = words_of(say)
            issues.append(issue("E_LINE_TOO_LONG", f"{n} words in one scene; keep scenes under 45 words (about 15 s).",
                                p + ".say", {"split_into": [" ".join(w[:mid]), " ".join(w[mid:])]}))
        sp = it.get("speaker")
        if sp and sp not in chars:
            issues.append(issue("E_UNKNOWN_CHARACTER", f"speaker '{sp}' is not a character.", p + ".speaker",
                                {"set": {p + ".speaker": _close(sp, chars)}, "pick_one": list(chars)}))
        check_engine(it.get("engine"), p + ".engine")
        if it.get("style") and it["style"] not in catalog.STYLES:
            issues.append(issue("E_UNKNOWN_STYLE", f"style '{it['style']}' does not exist.", p + ".style",
                                {"set": {p + ".style": _close(it["style"], catalog.STYLES)}}))
        if it.get("prop") and it["prop"] not in catalog.list_props():
            issues.append(issue("E_UNKNOWN_PROP", f"prop '{it['prop']}' does not exist.", p + ".prop",
                                {"pick_one": catalog.list_props()}))
        total += est_seconds(say, lang) + 0.5
    if items and out["target_seconds"]:
        tgt = float(out["target_seconds"])
        if total > tgt * 1.35 or total < tgt * 0.6:
            issues.append(issue("W_DURATION", f"Script reads in about {total:.0f} s; target is {tgt:.0f} s.",
                                "script", {"words_to_change": int((tgt - total) * 2.5)}, "warning"))
    out["estimated_seconds"] = round(total, 1)

    v = out["voice"]
    prov = v.get("provider", "edge")
    if prov not in ("edge", "cartesia", "silent"):
        issues.append(issue("E_BAD_VOICE_PROVIDER", f"voice provider '{prov}' is not supported.", "voice.provider",
                            {"pick_one": ["edge", "cartesia", "silent"]}))
    if prov == "cartesia" and not os.environ.get("CARTESIA_API_KEY"):
        issues.append(issue("E_CARTESIA_NOT_CONFIGURED", "Set CARTESIA_API_KEY (and CARTESIA_VOICE_ID) in the "
                            "server's environment, or use the free edge voice.", "voice.provider",
                            {"set": {"voice.provider": "edge"}, "env": ["CARTESIA_API_KEY", "CARTESIA_VOICE_ID"]}))
    if prov == "cartesia" and not (v.get("id") or os.environ.get("CARTESIA_VOICE_ID")):
        issues.append(issue("E_CARTESIA_NO_VOICE", "No Cartesia voice id: pass voice.id or set CARTESIA_VOICE_ID.",
                            "voice.id", {"env": ["CARTESIA_VOICE_ID"]}))
    try:
        mp = int(out["max_passes"])
        out["max_passes"] = max(0, min(3, mp))
    except (TypeError, ValueError):
        out["max_passes"] = 2
    return out, issues


def lint(req):
    sb = (req or {}).get("storyboard")
    if sb is not None:  # an edited storyboard coming back from an agent
        from .planner import validate_storyboard
        sb = copy.deepcopy(sb)
        if isinstance(sb, dict):  # same defaults the director fills in before rendering
            for sc in sb.get("scenes") or []:
                if isinstance(sc, dict):
                    sc.setdefault("style", sb.get("style") or req.get("style") or DEFAULTS["style"])
        errs = validate_storyboard(sb)
        return {"ok": not errs, "errors": errs, "warnings": [],
                "language": sb.get("language") if isinstance(sb, dict) else None, "estimated_seconds": None,
                "scenes": len(sb.get("scenes") or []) if isinstance(sb, dict) else 0}
    norm, issues = normalize(req)
    errs = [i for i in issues if i["severity"] == "error"]
    return {"ok": not errs, "errors": errs, "warnings": [i for i in issues if i["severity"] != "error"],
            "language": norm.get("language"), "estimated_seconds": norm.get("estimated_seconds"),
            "scenes": len(norm.get("script") or [])}
