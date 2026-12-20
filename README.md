# Dari Nol Menjadi Mesin — Blender render via GitHub Actions

Vertical 720x1280 inline-four engine assembly video, narrated in Indonesian.
Scene is generated procedurally by `scene/build_scene.py` (bpy, Blender 4.x
compatible, no external assets), rendered with Cycles CPU in parallel
frame-range matrix jobs on GitHub Actions, then assembled with narration
(1.5 s lead-in) + burned-in subtitles by ffmpeg in the final job.

## Layout
- `scene/build_scene.py` — engine model + assembly/cutaway-running animation,
  1248 frames @ 24 fps. `--preview` renders 6 low-res stills for a fast check.
- `assets/narasi.mp3` — Indonesian narration (48.8 s).
- `assets/subtitle.ass` — 34 px subtitles + title card, timed proportionally.
- `.github/workflows/render.yml` — preview job -> 16-way matrix render ->
  assemble job. Run manually (workflow_dispatch); set `preview_only` for the
  first run to verify framing/materials before committing to a full render.

## Status
Prepared locally; NOT pushed. Rendering requires a GitHub repository:
public repos get free standard runners; private repos consume Actions minutes.
First CI run should use `preview_only=true` and inspect the 6 stills
(framing, exploded heights, cutaway transparency, material exposure).
