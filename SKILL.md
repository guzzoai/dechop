---
name: dechop
description: Use when an AI video render feels choppy, juddery, stuttery (schokkerig, stotterig), when a Seedance render that follows a source video (video edit, reference-to-video) came back with fewer frames than its source (89 for 100, 113 for 125, 185 for 200) or at 24 fps for a 25 fps source, when the user says de-chop, dechop, smooth it or "maak vloeiend" about a render, or before conforming such a render to a 25 fps timeline.
---

# dechop

## Overview

Seedance returns 24·d − 7 frames for a d-second job with a video input, while the source has 25·d. It shows the source frames one for one and **skips one at fixed places**; each skip is a visible jump. The fix is to fill only the skipped frames. The tool `dechop.py` in this skill's folder does that and returns a clip with the source's frame count and fps, in sync with the source frame for frame.

**Do not retime the whole clip** (RIFE or `minterpolate` to N frames, Resolve Optical Flow or Speed Warp, an fps conversion). An even retime keeps the uneven steps and re-synthesises every frame.

## Run it

`dechop.py` sits in this skill's folder. Run it with a Python that has `opencv-python` and `numpy` (on Windows often `%USERPROFILE%\miniconda3\python.exe`; otherwise `python`). Quote every path.

```
python "<this skill's folder>\dechop.py" ARGS
```

| Goal | ARGS |
|---|---|
| Does this render have the problem? | `BRON RENDER` |
| Fix it, output next to the render | `BRON RENDER --herstel --preview` |
| Fix it to a path of your choice | `BRON RENDER -o UIT.mov --preview` |
| Not sure which file is which | add `--auto` (the clip with the most frames is the source) |

- BRON is the clip that was sent to Seedance, RENDER what came back.
- Measuring needs only Python. Repairing needs the environment variable `DECHOP_COMFY` set to a ComfyUI portable folder (the one that holds `python_embeded` and `ComfyUI`) with the model `models\frame_interpolation\rife_v4.26_heavy.safetensors`. If the tool says it is missing, tell the user what to set; do not search their disks for it.
- A repair takes about a minute on an NVIDIA GPU. Run `--help` for the other options. Ignore `--nummer` and `--frames`: they belong to the author's own studio app.
- The user can also drag source and render onto `dechop.cmd` in this folder.
- The tool prints in Dutch. The table below gives the meaning of each line.

## Read the output

| Line | Meaning |
|---|---|
| `spreiding` | Unevenness of the motion. Real footage 0.03–0.2, a render with skips 0.2–0.3. Compare render, repaired clip and `de bronclip` (the source). |
| `bewegingspieken` | Frames with a measurable jump. Should be 0, or a few, after repair. Counted only where there is enough motion, so it can be lower than the number of skipped frames. |
| `er ontbreken N frames` | N = source frames − render frames = the number of skipped frames. 0 means nothing was skipped. |
| `plan ...` | Frames kept (`overnemen`) and frames interpolated (`bijrekenen`), per measuring method. Both are tried; `(gekozen)` marks the smoother result. |
| `HERSTELD` | Repaired. `klaar:` gives the path of the `.mov`, `kijkkopie:` that of the preview. |
| `NIET HERSTELD` | No measurement was reliable; nothing was written. |
| `LET OP: ... volgt deze bron dus niet` | The frame counts do not fit the 24·d − 7 pattern: the video was only a look or motion reference. No frames were skipped, so there is nothing to fill: say so and stop. |
| `om de 4 frames een dubbele stap` | A different stutter, made by the model itself in renders that follow no source. dechop does not repair it. Report it as that. |

Text- or image-to-video renders have no source video: nothing was skipped, not a dechop case.

## Report to the user

Give: frames before → after, how many were interpolated, `spreiding` before → after, `bewegingspieken` before → after, and the paths of the `.mov` (ProRes 422 HQ, for the edit) and `_preview.mp4`. Say that the result is measured, not watched, and ask the user to play it.

If `spreiding` after the repair is higher than the render's, the repair made it less even (this happens on clips with several hard cuts). Say so plainly and advise keeping the original render; do not present it as fixed.

## Limits

- On `NIET HERSTELD`, report the reason the tool prints. Use `--forceer` only when the user asks for it.
- A subject that itself moves in stops and starts is refused. A hard cut inside the clip is never interpolated across.
- With very fast, motion-blurred action an interpolated frame can smear. The `.dechop.json` next to the clip lists which frames were interpolated (`a`, `b`, `t` in `plan`); look at those frames before you call it clean.
- Never write the output over the render or the source.
