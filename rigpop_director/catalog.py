"""What the studio can do: engines, styles, characters, props, voices. Everything an agent can list."""
import json
import os
import shutil

from . import vendor  # noqa: F401  (puts motion2d on sys.path)
import cartoon  # vendored

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")
FONT = os.path.join(ASSETS, "fonts", "baloo2.ttf")          # Latin + Devanagari
FONT_ROUND = os.path.join(ASSETS, "fonts", "fredoka.ttf")

BRAND = {"pink": "#F0509A", "yellow": "#FFD94A", "ink": "#141414", "cream": "#FFF8EC", "white": "#FFFFFF"}

# ------------------------------------------------------------------ engines
# native = rendered inside this repo (pure Python: Pillow + numpy + OpenCV + ffmpeg).
# external = one of Swapnil's other engine repos; the director writes their project files and hands off.
ENGINES = {
    "cutout": {
        "kind": "native", "origin": "rigpop-agents / rigpop-talk (painted cutout characters)",
        "good_for": ["presenter", "talking character", "duet", "dialogue", "explainer with a host"],
        "summary": "Painted cutout characters that talk (mouth shapes from the voice), blink, breathe and switch "
                   "between drawn gesture poses (wave, point, open, thumbs) pose-to-pose. 1-2 characters per scene.",
    },
    "doodle": {
        "kind": "native", "origin": "video-director-skill motion2d/doodle.py (vid-shark motion-doodle)",
        "good_for": ["hook", "title", "list", "call to action", "product/benefit beats", "stats"],
        "summary": "Pinterest-style motion doodle: sticker props slam in with squash and stretch, line boil, "
                   "speed lines, impact bursts and kinetic headline type.",
    },
    "whiteboard": {
        "kind": "native", "origin": "video-director-skill motion2d/handdrawn.py (InkDrawOn)",
        "good_for": ["steps", "how-to", "process", "definitions", "teaching"],
        "summary": "Hand-drawn whiteboard: the headline and the prop are drawn on with a pen along their real "
                   "strokes, colour washes in after the ink, on paper with grain.",
    },
    "template3d": {
        "kind": "external", "repo": "swapagrawal14/video-director-skill", "entry": "scripts/new_project.sh + scripts/render.py",
        "needs": ["node", "playwright chromium"], "good_for": ["3D explainers", "medical/dental procedures", "horror"],
        "summary": "three.js painted rigs and 3D scenes (headrig3d/posepack3d).",
    },
    "screencast": {
        "kind": "external", "repo": "swapagrawal14/video-director-skill", "entry": "python3 -m screencast all <project>",
        "needs": ["playwright chromium"], "good_for": ["website tour", "app tutorial", "UI walkthrough"],
        "summary": "Real browser recording with a host, zooms and callouts.",
    },
    "vidliboom": {
        "kind": "external", "repo": "swapagrawal14/video-director-skill (vidliboom) / swapagrawal14/vid-liboom",
        "entry": "python3 -m vidliboom script.md -o out.mp4", "needs": ["python"],
        "good_for": ["dialogue cartoon episode", "multi-scene story with a recurring cast"],
        "summary": "Dialogue cartoon episodes with a pose-pack cast (BABLU, DIDI, UNCLE), camera to the speaker.",
    },
    "vid-shark": {
        "kind": "external", "repo": "swapagrawal14/vid-shark", "entry": "see AGENTS.md", "needs": ["python"],
        "good_for": ["object story", "bench demo", "product sting"],
        "summary": "Object-action motion graphics (pose packs, SFX, mascot stings).",
    },
    "rigpop-motion": {
        "kind": "external", "repo": "swapagrawal14/rigpop-motion", "entry": "npx rigpop-motion render script.md",
        "needs": ["node"], "good_for": ["Indimation-style episode", "IK character acting"],
        "summary": "Code-drawn and hybrid image rigs with IK, pose packs and parallax sets.",
    },
}

# Where an external engine may already be checked out (first match wins).
ENGINE_HOME = os.environ.get("RIGPOP_ENGINES", os.path.expanduser("~/.cache/rigpop-director/engines"))


def engine_path(name):
    e = ENGINES.get(name)
    if not e or e["kind"] != "external":
        return None
    repo = e["repo"].split()[0].split("/")[-1]
    for base in [ENGINE_HOME, os.environ.get("VIDEO_DIRECTOR_SKILL", "")]:
        if not base:
            continue
        for cand in (os.path.join(base, repo), base):
            if os.path.isdir(cand) and os.path.basename(cand.rstrip("/")) == repo:
                return cand
    return None


def engine_available(name):
    e = ENGINES.get(name)
    if not e:
        return False
    if e["kind"] == "native":
        return True
    p = engine_path(name)
    if not p:
        return False
    if name == "vidliboom":
        return os.path.isdir(os.path.join(p, "vidliboom"))
    if "node" in e.get("needs", []) and not shutil.which("node"):
        return False
    return True


def list_engines():
    out = []
    for k, e in ENGINES.items():
        d = {"name": k, **e, "available": engine_available(k)}
        if e["kind"] == "external" and not d["available"]:
            d["install"] = f"rigpop-director engines fetch {k}"
        out.append(d)
    return out


# ------------------------------------------------------------------ styles
# Set/finish packs. Characters keep their painted look; the style decides plates, ink, palette, line boil,
# paper, grain and hold (ones/twos). The 10 cartoon packs come from video-director-skill motion2d/cartoon.py.
STYLES = {
    "rigpop-pop": dict(label="Rigpop brand pop: hot pink + sunny yellow, bold black outline", ink="#141414",
                       palette=[BRAND["yellow"], BRAND["pink"], "#FFFFFF", "#7FD3F7", "#C9B6FF"], bg=BRAND["yellow"],
                       accent=BRAND["pink"], outline_px=6, boil=1.0, paper=0.0, grain=0.0, hold="twos", source="rigpop-director"),
    "bubblegum": dict(label="Bubblegum doodle: pink plate, cream, hot pink + yellow", ink="#111111",
                      palette=["#F7A8C4", "#FFF4DE", "#FF5C8A", "#FFD23F", "#FFFFFF"], bg="#F7A8C4", accent="#FFD23F",
                      outline_px=6, boil=1.2, paper=0.0, grain=0.0, hold="twos", source="motion2d/doodle.py"),
}
for _k, _v in cartoon.ARTSTYLES.items():
    pal = _v["palette"]
    bg = pal[0]
    STYLES[_k] = dict(label=_v["label"], ink=_v["ink"], palette=pal, bg=bg,
                      accent=next((c for c in pal[1:] if c.lower() not in (bg.lower(), _v["ink"].lower())), BRAND["pink"]),
                      outline_px=_v["outline_px"], boil=_v["boil"], paper=_v["paper"], grain=_v["grain"],
                      hold=_v["hold"], source="motion2d/cartoon.py")


def list_styles():
    return [{"name": k, **{kk: vv for kk, vv in v.items()}} for k, v in STYLES.items()]


# ------------------------------------------------------------------ characters
_CH = None


def characters():
    global _CH
    if _CH is None:
        raw = json.load(open(os.path.join(ASSETS, "characters", "characters.json"), encoding="utf-8"))
        _CH = {}
        for k, v in raw.items():
            if not os.path.exists(os.path.join(ASSETS, "characters", v["file"] + "_base.png")):
                continue
            _CH[k] = v
    return _CH


def list_characters():
    return [{"id": k, "name": v["name"], "description": v["description"], "gestures": v.get("poses", []),
             "default_voice": v.get("voice")} for k, v in characters().items()]


# ------------------------------------------------------------------ props
PROP_WORDS = {
    "tooth": ["tooth", "teeth", "dental", "dentist", "smile", "cavity", "दांत", "दाँत", "दांतों", "मुस्कान"],
    "toothbrush": ["brush", "brushing", "toothbrush", "toothpaste", "ब्रश", "मंजन"],
    "bulb": ["idea", "tip", "learn", "know", "why", "how", "smart", "सोचो", "आइडिया", "टिप", "जानिए", "क्यों"],
    "robot": ["agent", "agents", "ai", "bot", "robot", "claude", "cursor", "codex", "mcp", "एजेंट"],
    "robot2": ["assistant", "automation", "automate", "auto"],
    "rocket": ["fast", "launch", "ship", "seconds", "quick", "speed", "rocket", "तेज़", "जल्दी"],
    "phone": ["reel", "reels", "short", "shorts", "phone", "post", "instagram", "youtube", "रील"],
    "chai": ["chai", "tea", "coffee", "break", "morning", "चाय", "सुबह"],
    "clock": ["minute", "minutes", "time", "night", "late", "hours", "two", "रात", "मिनट", "समय", "बार"],
    "play": ["video", "videos", "watch", "play", "वीडियो"],
    "clapper": ["film", "movie", "scene", "director", "studio", "action", "shot"],
    "laptop": ["code", "coding", "laptop", "api", "json", "developer", "software", "terminal", "github"],
    "heart": ["love", "health", "healthy", "heart", "care", "प्यार", "सेहत"],
    "star": ["best", "star", "great", "awesome", "perfect", "magic", "शानदार"],
    "books": ["study", "exam", "book", "books", "read", "notes", "पढ़ाई"],
    "chat": ["say", "talk", "ask", "chat", "message", "brief", "script", "बोलो", "बात"],
    "gift": ["free", "gift", "bonus", "zero", "मुफ़्त", "फ्री"],
    "water": ["water", "drink", "rinse", "पानी", "कुल्ला"],
    "trophy": ["win", "winner", "result", "done", "finished", "goal", "जीत"],
    "megaphone": ["follow", "share", "subscribe", "announce", "tell", "try", "now", "फ़ॉलो", "शेयर"],
}


def list_props():
    d = os.path.join(ASSETS, "props")
    return sorted(f[:-4] for f in os.listdir(d) if f.endswith(".png"))


def prop_path(name):
    return os.path.join(ASSETS, "props", name + ".png")


# ------------------------------------------------------------------ voices
VOICES = {
    "edge": {"en": [("en-IN-NeerjaExpressiveNeural", "F"), ("en-IN-PrabhatNeural", "M"), ("en-US-AnaNeural", "child")],
             "hi": [("hi-IN-SwaraNeural", "F"), ("hi-IN-MadhurNeural", "M")]},
    "cartesia": {"any": [("$CARTESIA_VOICE_ID", "your own cloned or library voice")]},
    "silent": {"any": [("silent", "no network: timed silence, for CI and dry runs")]},
}


def list_voices():
    return VOICES


ASPECTS = {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (960, 960)}
HD = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}
