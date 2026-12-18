# Homingo Hack Days, Edition 01 — Submission draft

**Track:** Agents · **Problem statement:** A1 — Software built for agents
**Team:** Swapnil Agrawal (solo)

## Project title
Rigpop Director

## One-line pitch
A video studio whose only user is an AI agent: send a script, get back a finished animated MP4, after the studio
has watched its own draft, written director's notes and re-rendered the weak scenes.

## Problem
Agents can write a reel script in a second, but turning it into a video still needs a human in an editor.
Video tools are built for people clicking timelines: their inputs are mouse drags, their errors are dialog boxes,
their quality check is a human eye. An agent can't use any of that, so "make me a video" ends at a script.

## Solution
Rigpop Director turns the whole studio into an agent-native tool:

- **Agent-first interfaces:** an MCP server (stdio, `make_video`, `storyboard`, `get_job`, `revise_video`,
  `list_engines`, `list_styles`, `list_characters`, `lint_brief`), an HTTP JSON API with OpenAPI, and a JSON CLI.
  Agents onboard themselves from `SKILL.md` and `llms.txt`.
- **Machine-readable everything:** every error is `{code, path, message, fix}` with a concrete fix (the closest
  valid style, the two halves of a too-long line, a script template for a vague brief), so agents self-correct
  instead of guessing.
- **Storyboard-first mode:** the agent gets every scene's engine, prop, camera, gestures and headline as JSON plus
  a contact sheet, edits or locks scenes, and sends it back to render exactly that.
- **Director's-notes loop (signature feature):** after the draft, a critic measures every scene (motion energy,
  frozen stretches, scene length, caption fit, words per second, shot rhythm, loudness, true peak), writes notes
  with evidence and a fix, re-renders only the weak scenes, and returns a before/after. In the English example the
  draft's rule score was 48 and the final's 100 (a *rule* score: the critic's own rules, which also drive the
  auto-fixes).
- **Independent output probe:** a separate ffmpeg/ffprobe check of the delivered MP4 (black or blank frames,
  frozen frames, silence gaps, A/V drift, resolution/fps vs the storyboard), reported as `output_probe` with
  pass/fail per check. It does not feed the auto-fix loop; both shipped examples pass it. Notes it can't fix itself (e.g. "this line is too dense, rewrite it") come
  back to the agent as `open_notes`.
- **One studio, many engines:** the planner picks an engine per scene from Swapnil's open-source engines:
  painted cutout characters with lip-sync and drawn gesture poses, motion doodle, hand-drawn whiteboard, and
  vidliboom cartoon episodes; 12 style packs; Hindi and English.
- **No paid APIs required:** free edge-tts voices (Hindi + English), ffmpeg render. An optional Cartesia provider
  speaks in your own cloned voice, read from env, re-voiced in one command.

## How it fits A1 "Software built for agents"
The agent is the user. Inputs are JSON, outputs are files plus structured QA, failures carry their fix, long
renders are jobs with long-polling, and the tool critiques itself so the agent doesn't need eyes to ship a good
video. A human only sees the finished reel.

## Tech stack
Python 3.10+ · Pillow (Raqm shaping for Devanagari) · NumPy · OpenCV · SciPy · ffmpeg (H.264, EBU R128 loudnorm)
· edge-tts (free voices) · optional Cartesia TTS · MCP over stdio (standard library JSON-RPC) · `http.server`
JSON API · pytest + GitHub Actions CI. Engines reused with credit from swapagrawal14/video-director-skill
(motion2d doodle/handdrawn/cartoon, vidliboom) and swapagrawal14/rigpop-agents (painted characters).

## What was built during the build phase (from 21 Nov 2026)
The director layer is new: request lint with fixes, planner, storyboard-first mode, cutout/doodle/whiteboard
scene renderers on top of the vendored primitives, the critic and notes loop, clip cache, assembly and audio mix,
deliverables (thumbnail, title, description, hashtags, SRT, QA report, before/after), MCP server, HTTP API, CLI,
job store, tests, CI, examples and demo. Earlier repos are used as dependencies and credited in the README.

## Links
- Repo: https://github.com/swapagrawal14/rigpop-director
- Demo video: https://github.com/swapagrawal14/rigpop-director/blob/main/demo/demo.mp4 (~79 s; also linked from release v0.1.0: https://github.com/swapagrawal14/rigpop-director/releases/tag/v0.1.0)
- Examples: `examples/phone-vs-sleep-en/final.mp4` (English), `examples/night-brush-hi/final.mp4` (Hindi)
