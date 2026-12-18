<div align="center">

<img src="docs/hero.gif" alt="Rigpop Director: two reels made by an agent, English and Hindi" width="400">

# 🎬 Rigpop Director

### A video studio built for AI agents. Send a script, get back a finished animated MP4.

**It watches its own draft, writes director's notes, and re-renders the weak scenes before it answers.**

![MCP](https://img.shields.io/badge/MCP-stdio-F0509A) ![HTTP](https://img.shields.io/badge/HTTP-JSON%20API-FFD94A) ![CLI](https://img.shields.io/badge/CLI-JSON%20out-141414)
![voices](https://img.shields.io/badge/voices-free%20Hindi%20%2B%20English-F0509A) ![paid APIs](https://img.shields.io/badge/paid%20APIs-zero-FFD94A) ![license](https://img.shields.io/badge/license-MIT-141414)

Works with **Claude Code · Cursor · Codex · Claude Desktop · Hark** or any MCP client, HTTP client or shell.

</div>

---

Agents can write a script in a second. Turning it into a video still means a human in an editor.
**Rigpop Director is the missing tool:** a studio whose only user is an agent. Every input is JSON, every
error comes with the exact fix, every output is a file plus machine-readable notes the agent can act on.

| What the agent sends | What it gets back |
|---|---|
| 4-8 lines of narration (Hindi or English), optional speakers, engine, style, props | `final.mp4` (9:16 / 16:9 / 1:1, voiced, word-by-word captions, music bed, -14 LUFS) |
| or a **storyboard** it approved / edited | `thumbnail.jpg`, title, description, hashtags, `captions.srt` |
| | `qa_report.json`, `director_notes.md`, `before_after.mp4`, `open_notes` for the agent |

## ⚡ 10-second quickstart

```bash
git clone https://github.com/swapagrawal14/rigpop-director && cd rigpop-director
pip install -e .            # numpy, pillow, opencv-headless, scipy, edge-tts  (+ ffmpeg on PATH)
rigpop-director say "Your phone is stealing your sleep." "Put it across the room tonight." "Follow for more!"
# -> rigpop-out/say/final.mp4 + thumbnail.jpg + captions.srt + qa_report.json + director_notes.md
```

Offline? add `--voice silent`. Hindi? write the lines in Devanagari.

## 🔌 Plug it into your agent (MCP)

```json
{
  "mcpServers": {
    "rigpop-director": {
      "command": "python3",
      "args": ["-m", "rigpop_director.mcp_server"],
      "cwd": "/absolute/path/to/rigpop-director",
      "env": { "RIGPOP_HOME": "/absolute/path/to/rigpop-out" }
    }
  }
}
```

Tools: `guide`, `list_engines`, `list_styles`, `list_characters`, `list_props`, `lint_brief`, `storyboard`,
`make_video`, `get_job` (long-poll), `revise_video`, `list_jobs`. Claude Code: `claude mcp add rigpop-director -- python3 -m rigpop_director.mcp_server`.

Agents self-onboard from [`SKILL.md`](SKILL.md) (the `guide` tool returns it) and [`llms.txt`](llms.txt).

<details><summary><b>HTTP API and CLI</b></summary>

```bash
rigpop-director serve --port 8787
curl -s localhost:8787/v1/lint   -d @examples/phone-vs-sleep-en.json
curl -s localhost:8787/v1/videos -d @examples/phone-vs-sleep-en.json      # -> 202 {"job_id": ...}
curl -s "localhost:8787/v1/jobs/<id>?wait=60"                              # result + file URLs
curl -s localhost:8787/v1/jobs/<id>/revise -d '{"patch": {"s03": {"engine": "doodle"}}}'
```

`GET /openapi.json`, `GET /llms.txt`, `GET /v1/engines|styles|characters|props|voices`.

**Auth.** The server binds to `127.0.0.1` by default. Set `RIGPOP_TOKEN` and every route except `GET /` and
`/llms.txt` needs `Authorization: Bearer $RIGPOP_TOKEN` (compared in constant time). It refuses to bind to any
non-loopback address (`--host 0.0.0.0`) unless `RIGPOP_TOKEN` is set. Scene ids and job ids are validated
(`^[a-z0-9][a-z0-9_-]{0,39}$` for scenes) and every clip and job file path is checked to stay inside its base
directory.

```bash
RIGPOP_TOKEN=$(openssl rand -hex 24) rigpop-director serve --host 0.0.0.0
curl -s -H "Authorization: Bearer $RIGPOP_TOKEN" host:8787/v1/jobs
```

```bash
rigpop-director lint request.json            # exit 2 + JSON errors with fixes
rigpop-director storyboard request.json      # storyboard.json + contact sheet, no render
rigpop-director make request.json -o out/    # full pipeline
rigpop-director revoice out/ --voice cartesia   # re-voice a finished video in one command
rigpop-director engines fetch vidliboom      # install one of the external engines
```
</details>

## 🎞️ The signature: a director's-notes loop

<p align="center"><img src="docs/before_after.gif" width="360" alt="draft vs after director's notes"></p>

1. **Storyboard-first** (optional): the agent gets every scene's engine, prop, camera, gestures and headline as
   JSON plus a contact sheet, edits what it wants, sets `"locked": true` on scenes to keep, and sends it back.
2. **Draft**: each scene renders to its own clip.
3. **The critic watches the draft**: per-scene motion energy, frozen stretches, scene length, caption fit,
   words per second, shot rhythm, loudness and true peak. It writes notes like
   `{"code": "NO_ACTING", "scene": "s03", "evidence": {...}, "fix": {"gestures": [...]}, "auto": true}`.
4. **Re-render only the weak scenes** (content-hashed clip cache), re-join, re-check. Up to `max_passes`.
5. **Return** the final cut, the before/after, the rule-score history (draft 48 -> 100 *rule score* in the English
   example) and `open_notes`: things only the agent can fix ("this line is too dense, rewrite it shorter").

The **rule score** (`qa.rule_score`; `qa.score` is kept as an alias) is 100 minus penalties from the critic's own
rules, and the same rules drive the auto-fixes, so 48 -> 100 means "every rule the critic checks is now
satisfied", not an independent quality grade. The independent check is **`output_probe`**: after the cut is
final, `rigpop_director/probe.py` measures the delivered MP4 with ffmpeg/ffprobe only (black or blank frames,
frozen frames, silence gaps, A/V duration drift, resolution/fps vs the storyboard) and reports pass/fail per
check. It never feeds the auto-fix loop. Run it on any file: `python -m rigpop_director.probe final.mp4 storyboard.json`.

## 🧩 One studio, many engines

The planner reads each line and picks an engine per scene (or the agent forces one):

| engine | from | what | picked for |
|---|---|---|---|
| `cutout` | [rigpop-agents](https://github.com/swapagrawal14/rigpop-agents) / [rigpop-talk](https://github.com/swapagrawal14/rigpop-talk) art | painted characters: lip-sync from the voice, blinks, breathing, drawn gesture poses (pose-to-pose), duets | host lines, dialogue |
| `doodle` | [video-director-skill](https://github.com/swapagrawal14/video-director-skill) `motion2d/doodle.py` (vid-shark) | sticker props slam in on their keyword, sunburst, kinetic headline, line boil | hook, call to action, cut-aways |
| `whiteboard` | video-director-skill `motion2d/handdrawn.py` | headline and prop drawn on along their strokes, marker on paper | steps, how-to |
| `vidliboom` | video-director-skill `vidliboom` | dialogue cartoon episode cast, camera to the speaker | when asked and installed |
| `template3d`, `screencast`, `vid-shark`, `rigpop-motion` | Swapnil's engine repos | 3D painted rigs, browser recordings, object stings, IK episodes | listed with `available` + an install command; planned only when installed |

**12 style packs** (`list_styles`): `rigpop-pop` (brand pink #F0509A + yellow #FFD94A), `bubblegum`, and the
10 cartoon packs from video-director-skill (`pastel_outline`, `anime_cel`, `crayon_kids`, `paper_cutout`,
`watercolor_storybook`, `desi_gouache`, `dark_cartoon`, ...) that set plates, ink, palette, boil, paper and grain.

## 📼 Examples (rendered end-to-end through the MCP server)

| | |
|---|---|
| **Your phone vs your sleep** (English, edge voices, duet + doodle + whiteboard, 35 s)<br>[final.mp4](examples/phone-vs-sleep-en/final.mp4) · [before/after](examples/phone-vs-sleep-en/before_after.mp4) · [notes](examples/phone-vs-sleep-en/director_notes.md) · [request](examples/phone-vs-sleep-en.json) · [MCP transcript](examples/phone-vs-sleep-en/mcp_transcript.json) | <img src="examples/phone-vs-sleep-en/thumbnail.jpg" width="180"> |
| **रात को ब्रश क्यों ज़रूरी है?** (Hindi, Swapnil's own Cartesia voice, cutout + doodle + whiteboard, 27 s)<br>[final.mp4](examples/night-brush-hi/final.mp4) · [before/after](examples/night-brush-hi/before_after.mp4) · [notes](examples/night-brush-hi/director_notes.md) · [request](examples/night-brush-hi.json) | <img src="examples/night-brush-hi/thumbnail.jpg" width="180"> |

Re-render them yourself: `python3 examples/render_examples.py` (switch the Hindi request's voice to `edge` if
you don't have a Cartesia key). The 80-second demo: [`demo/demo.mp4`](demo/demo.mp4) (`python3 demo/make_demo.py`).

## 🏗️ Architecture

```
 agent (Claude Code / Cursor / Codex / Hark / any MCP or HTTP client)
   │  MCP stdio  ·  HTTP JSON  ·  CLI           every error = {code, path, message, fix}
   ▼
 ┌──────────────── rigpop_director ────────────────────────────────────────────┐
 │ brief.py    normalise + lint ──► planner.py  storyboard (engine/style/props/ │
 │                                              camera/gestures/headline + why) │
 │                                     │  (storyboard-first: agent edits/locks) │
 │ tts.py      edge (free) │ cartesia (env key) │ silent  → wav + word timings  │
 │                                     ▼                                        │
 │ render/     cutout · doodle · whiteboard · external(vidliboom, handoffs)     │
 │             one clip per scene, content-hashed cache, FrameSink stats        │
 │                                     ▼                                        │
 │ director.py assemble: hard cuts + VO + SFX + ducked music bed → loudnorm     │
 │                                     ▼                                        │
 │ critic.py   watch frames + audio → director's notes ─┐ auto fixes →          │
 │             re-render ONLY flagged scenes ◄──────────┘ (max_passes)          │
 │                                     ▼                                        │
 │ deliver     final.mp4 · before_after.mp4 · thumbnail · title/desc/tags ·     │
 │             captions.srt · qa_report.json · director_notes.md · open_notes   │
 └──────────────────────────────────────────────────────────────────────────────┘
   jobs.py: file-backed jobs (RIGPOP_HOME/jobs/<id>/job.json) shared by MCP, HTTP, CLI
```

## 🗣️ Voices

- **edge** (default, free): en-IN Neerja / Prabhat, hi-IN Swara / Madhur, with exact word timings.
- **cartesia**: your own voice. Set `CARTESIA_API_KEY` and `CARTESIA_VOICE_ID` in the environment (never in a
  request or the repo), then `"voice": {"provider": "cartesia"}` or `rigpop-director revoice out/ --voice cartesia`.
- **silent**: no network; used by CI and storyboards.

## 🧪 Tests

`pytest -q` runs 79 tests, including real end-to-end renders with the offline voice, the MCP handshake, the HTTP
API and its token auth, scene-id and path-containment checks, the critic loop, a revise that must reuse cached
scenes, and the independent output probe. `RIGPOP_LIVE=1 pytest -q -m live` adds live edge-tts voice tests
(skipped by default because they need the network). CI installs ffmpeg and every Python dependency (numpy, pillow, opencv-headless,
scipy, edge-tts).

## 🙏 Credits

Built by **Swapnil Agrawal** (BDS intern, author, AI builder) for **Homingo Hack Days, Edition 01 — Agents track,
A1 "Software built for agents"**. The director layer (planner, critic loop, storyboard-first mode, MCP / HTTP /
CLI, job store, deliverables) is new code written during the build phase (from 21 Nov 2026).

It stands on her earlier open-source work, reused with attribution under MIT:

- [video-director-skill](https://github.com/swapagrawal14/video-director-skill): `motion2d/motion.py`,
  `doodle.py`, `handdrawn.py`, `cartoon.py` vendored unchanged in `rigpop_director/vendor/motion2d/`; the
  vidliboom engine (external adapter); loudnorm and the Cartesia call pattern; fonts (Baloo 2, Fredoka: OFL;
  DejaVu Sans Mono).
- [rigpop-agents](https://github.com/swapagrawal14/rigpop-agents) / [rigpop-talk](https://github.com/swapagrawal14/rigpop-talk):
  the painted cutout characters (Doodle Swapnil, Aarav, Biscuit, Dr. Swapnil, Froggo, Mochi) and the Rigpop rules
  (drawn gesture poses, pose-to-pose, no cross-fades).
- [rigpop-motion](https://github.com/swapagrawal14/rigpop-motion), [vid-shark](https://github.com/swapagrawal14/vid-shark),
  [vid-liboom](https://github.com/swapagrawal14/vid-liboom): engines the director can hand scenes to.
- Sticker props in `rigpop_director/assets/props/` were generated for this repo.
- Free voices via [edge-tts](https://github.com/rany2/edge-tts); optional voices via [Cartesia](https://cartesia.ai).

MIT © 2026 Swapnil Agrawal
