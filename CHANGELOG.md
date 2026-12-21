# Changelog

## v0.2.0 — post-review hardening

Changes made after the Homingo Hack Days judges' feedback. The hackathon submission is v0.1.0
(commit e36fc9d, tag `hackathon-submission`).

### Security
- HTTP API: optional bearer token via `RIGPOP_TOKEN`. When set, every route except `GET /` and `/llms.txt`
  needs `Authorization: Bearer <token>` (constant-time compare). The server still binds to `127.0.0.1` by
  default and refuses to bind to a non-loopback address unless `RIGPOP_TOKEN` is set.
- Scene ids are validated (`^[a-z0-9][a-z0-9_-]{0,39}$`, no duplicates) in lint and storyboard validation, with
  `E_BAD_SCENE_ID` / `E_DUPLICATE_SCENE_ID` errors that carry a fix.
- Defence in depth: clip files, `job_dir()` and `GET /v1/jobs/{id}/files/{name}` resolve paths with `realpath`
  and refuse anything outside their base directory (`E_UNSAFE_PATH`).
- `POST /v1/videos` now lints edited storyboards before queueing them.

### Honest scoring
- The critic's score is now reported as `rule_score` (`score` / `draft_score` remain as aliases). It is a rule
  score: the same rules drive the auto-fixes. Docs label the example's 48 -> 100 accordingly.
- New `rigpop_director/probe.py`: an independent ffmpeg/ffprobe check of the final MP4 (black or blank frames,
  frozen frames, silence gaps, A/V duration drift, resolution/fps vs the storyboard), reported as
  `output_probe` with pass/fail per check in `qa_report.json` and the job result. It does not feed the
  auto-fix loop. Both shipped examples pass it.
- `qa_report.json` and the result record which scenes were rendered vs reused from the clip cache, with timings.

### Tests
- Revise test: unchanged scenes come back `cached: true`, only the patched scene re-renders.
- Live edge-tts integration tests (`-m live`, skipped unless `RIGPOP_LIVE=1`).
- Tests for scene-id validation, path containment, token auth and the output probe.
