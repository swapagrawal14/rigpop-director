---
name: rigpop-director
description: Turn a short script into a finished animated MP4 (9:16, 16:9 or 1:1) with voice, captions, thumbnail, title, description and a QA report. Use when a user asks an agent for a reel, short, explainer, promo or story video. Free voices (Hindi + English), no paid APIs.
---

# Rigpop Director: a video studio for agents

You (the agent) write the words. Rigpop Director plans the shots, picks an engine per scene, voices it,
animates it, **watches its own draft, writes director's notes and re-renders the weak scenes**, then hands
back the deliverables and anything it could not fix on its own (`open_notes`).

## The loop (MCP tool names; HTTP and CLI mirror them)

1. `lint_brief(request)` - free, instant. Fix every `errors[].fix` and resend. Never guess: each fix is concrete.
2. `storyboard(request)` - optional but recommended for anything a human will judge. You get `storyboard`
   JSON + a contact-sheet image (one still per scene). Show it, or check it yourself. Edit any scene field
   and set `"locked": true` on scenes the critic must not touch.
3. `make_video(request | {storyboard})` -> `job_id`. Then `get_job(job_id, wait_seconds=60)` until `done`.
4. Read `result.qa` (`draft_rule_score` -> `rule_score`; `draft_score`/`score` are aliases),
   `result.output_probe` (independent ffmpeg check of the final file, pass/fail per check),
   `director_notes_md`, and `open_notes` (things only you can fix, such as "this line is too dense: rewrite
   shorter"). Fix them with `revise_video(job_id, patch)`; unchanged scenes come from cache
   (`result.scenes[id].cached`), so revisions are fast.
5. Deliver `deliverables.video` with `title`, `description`, `hashtags`, `deliverables.thumbnail`,
   `deliverables.captions` (SRT). `before_after.mp4` shows draft vs final side by side.

## Request

```json
{
  "title": "Night brushing, 30 seconds",
  "language": "auto",               // en | hi | auto (Devanagari -> hi)
  "aspect": "9:16",                 // 9:16 | 16:9 | 1:1
  "style": "rigpop-pop",            // list_styles
  "engine": "auto",                 // auto = planner picks per scene; or force one (list_engines)
  "characters": ["doodle-swapnil"], // list_characters; first one hosts
  "voice": {"provider": "edge"},    // edge (free) | cartesia (env key + voice id) | silent (no network)
  "script": [
    "Hook line that stops the scroll.",
    {"say": "A line the host says to camera.", "speaker": "doodle-swapnil"},
    {"say": "Step one: a how-to line.", "engine": "whiteboard", "prop": "toothbrush", "headline": "BRUSH 2 MIN"},
    {"say": "Call to action.", "engine": "doodle", "prop": "megaphone"}
  ]
}
```

A string script also works, one scene per line; `aarav: line` assigns a speaker. Two different speakers make
duet scenes (both on stage, the speaker talks).

## Writing the script

- 4-8 lines, 6-20 words each. One idea per line. 15-40 s total is the sweet spot for reels.
- Line 1 is the hook: the planner opens it as motion doodle. The last line is the call to action.
- Lines that start with "Step 1 / First / Second / पहला" become hand-drawn whiteboard scenes.
- Words drive the visuals: prop keywords (tooth, brush, idea, agent, rocket, phone, chai, clock, video, film,
  code, heart, star, books, chat, free, water, win, follow ...) pop props in on the word; gesture words
  (hello, look, remember, great, why, how ...) trigger drawn gesture poses on the word.
- Hindi: write Devanagari for natural pronunciation. Pass `headline` for kinetic titles in Hindi.
- Don't put stage directions in `say`; everything in `say` is spoken.

## Engines

| engine | what | when the planner picks it |
|---|---|---|
| `cutout` | painted Rigpop characters: lip-sync, blinks, breathing, drawn gesture poses (pose-to-pose) | host lines, dialogue |
| `doodle` | motion doodle: sticker props slam in, sunburst, kinetic headline, line boil | hook, CTA, critic cut-aways |
| `whiteboard` | hand-drawn draw-on: headline + prop drawn along their strokes, marker, paper | steps, how-to |
| `vidliboom` | dialogue cartoon episodes (external: video-director-skill) | only when asked and installed |
| `template3d`, `screencast`, `vid-shark`, `rigpop-motion` | Swapnil's other engines | only when installed (`rigpop-director engines fetch NAME`) |

## Director's notes (the critic)

After the draft, the critic measures every scene (motion per frame, frozen stretches, caption fit, scene length,
engine rhythm, words per second, loudness, true peak) and writes notes like:

```json
{"scene": "s03", "code": "STATIC_SHOT", "severity": "major",
 "evidence": {"motion_mean": 0.41, "still_ratio": 0.72}, "fix": {"camera": "push", "gestures": [...]}, "auto": true}
```

`auto: true` notes are applied and only those scenes re-render (up to `max_passes`, default 2).
`auto: false` notes come back to you in `open_notes`.

The penalties give `rule_score` (alias `score`). It is a rule score: the same rules drive the auto-fixes. For an
independent check, read `output_probe` (black/blank frames, frozen frames, silence gaps, A/V drift, resolution and
fps vs the storyboard; measured on the final MP4 with ffmpeg only, never used by the auto-fix loop).

Codes: STATIC_SHOT, NO_ACTING, LONG_HOLD, CAPTION_OVERFLOW, HEADLINE_LONG, SAME_ENGINE_RUN, SOFT_HOOK (auto);
TOO_FAST, GENERIC_PROP, LOUDNESS, CLIPPING, OFF_TARGET_LENGTH (for you).

## Errors

Every error is `{code, severity, path, message, fix}`. Common ones: E_BRIEF_TOO_THIN (send narration, not a
request; `fix.set.script` is a template), E_UNKNOWN_STYLE / E_UNKNOWN_CHARACTER / E_UNKNOWN_ENGINE
(`fix.set` holds the closest match), E_ENGINE_UNAVAILABLE (`fix.run` installs it, `fix.or_set` falls back),
E_LINE_TOO_LONG (`fix.split_into` gives the two halves), E_CARTESIA_NOT_CONFIGURED, E_BAD_SCENE_ID /
E_DUPLICATE_SCENE_ID (scene ids are `^[a-z0-9][a-z0-9_-]{0,39}$`; `fix.set` holds a valid one),
E_UNAUTHORIZED (HTTP: send `Authorization: Bearer <token>` when the server sets `RIGPOP_TOKEN`).

## Voices

- `edge` (default, free): en-IN Neerja / Prabhat, hi-IN Swara / Madhur, exact word timings for captions.
- `cartesia`: the server's `CARTESIA_API_KEY` + `CARTESIA_VOICE_ID` env (never in requests or the repo).
  Re-voice any finished render in one command: `rigpop-director revoice <out_dir> --voice cartesia`.
- `silent`: no network, timed silence. Used by CI and storyboards.

## House rules (from the Rigpop repos)

- Gestures are drawn poses, switched pose-to-pose with a hard cut and a squash settle. No puppet limbs, no cross-fades.
- Hard cuts between scenes. Captions word-by-word, active word highlighted. Audio normalised to -14 LUFS / -1.5 dBTP.
