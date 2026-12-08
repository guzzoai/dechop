# dechop

Makes a choppy Seedance render smooth again, without retiming it. Also removes the freeze stutter some video models make on their own (`defreeze.py`).

*Nederlands: zie [README.nl.md](README.nl.md).*

## The problem

When a Seedance job has a video input (video edit, reference-to-video), the render comes back with fewer frames than the source: the largest count of the form **8k+1** that is not above the source. A 96-frame source comes back as 89 frames, 136 as 129, 205 as 201, 228 as 225 (measured on 24 fps sources). HappyWan does the same with 4k+1 (96 → 93, 136 → 133).

Seedance does not slow the motion down evenly to get there. It shows the source frames one for one and **skips some at fixed places**. Every skip is a small jump, and the render feels choppy.

Retiming the whole clip (RIFE or `minterpolate` to N frames, Optical Flow, Speed Warp, an fps conversion) does not fix that: an even retime keeps the uneven steps and re-synthesises every frame.

## What dechop does

1. For every render frame it finds where it sits in the source, in two ways: by comparing the render with the source, and from the motion inside the render itself.
2. Frames that sit right are kept untouched. Only the skipped ones are filled in with **RIFE**.
3. A third plan keeps every render frame and fills one frame halfway each visible jump, never more per shot than that shot is short. It copes with clips full of hard cuts, where the other two tend to fail.
4. It runs every usable plan and keeps the result that runs most evenly.
5. You get a clip with the same frame count and fps as the source, in sync frame for frame: a ProRes 422 HQ `.mov` for the edit, and an H.264 preview if you ask for one. Where Seedance itself moved a hard cut by a frame, the result stays one frame off there, and dechop tells you.

If no plan looks reliable, or the render already runs as evenly as the source, it writes nothing. If a repair comes out less even than both the render and the source, it warns you to keep the render.

On our own test clips: a render with 7 skipped frames and 3 hard cuts went from `spreiding` 0.275 to 0.217 with no visible jumps left, and a 205 → 201 render with 6 hard cuts went from 4 visible jumps to 0.

## Freeze frames: defreeze

A different stutter comes from some models themselves (we saw it on HappyWan renders): every 4 frames the motion goes step, step, double step, **freeze**. The frame before the freeze runs one frame ahead and is then repeated. No frame is missing for this, so dechop leaves it alone and reports `om de 4 frames een dubbele stap` or `LET OP: N stilstaande frames`. If the render is also a few frames short of its source, run defreeze first and then dechop the defreeze output against the source; dechop prints both paths for that.

`defreeze.py` fixes that pattern. It replaces only the frame that ran ahead with the RIFE midpoint of its neighbours; the repeated frame stays where it is. Frame count and fps do not change, and every other frame is left untouched. It needs only the render.

On the render we tested it on (205 frames, 50 freezes), `spreiding` went from 1.63 to 0.18 and the visible jumps from 85 to 2, with 155 frames left exactly as they were. That is one render so far, so check yours.

## Install

You need Windows with an NVIDIA GPU, and:

- **ffmpeg and ffprobe** on the PATH.
- **Python with OpenCV and numpy** for the measuring: `pip install opencv-python numpy` (or use miniconda).
- **ComfyUI portable**, recent (tested with v0.34.2). dechop uses its RIFE code and its GPU torch.
- **The RIFE model** `rife_v4.26_heavy.safetensors` in `ComfyUI\models\frame_interpolation\`, from [Comfy-Org/frame_interpolation](https://huggingface.co/Comfy-Org/frame_interpolation) on Hugging Face.
- The environment variable **`DECHOP_COMFY`** set to your ComfyUI portable folder (the one that holds `python_embeded` and `ComfyUI`). You can also fill it in at the top of `dechop.cmd`.

### As a Claude Code skill

Put this folder in your skills folder, so `SKILL.md` ends up in `%USERPROFILE%\.claude\skills\dechop\`:

```
git clone https://github.com/guzzoai/dechop "%USERPROFILE%\.claude\skills\dechop"
```

Or download [`dechop.zip`](https://github.com/guzzoai/dechop/releases/latest/download/dechop.zip) and unzip it into `%USERPROFILE%\.claude\skills\`. Then ask Claude something like *"this render is choppy, dechop it"* and give it the source clip and the render.

### Without Claude

Drag the source clip and the render together onto `dechop.cmd`. The order does not matter. The repaired clip (`<render>_dechop.mov`) and a preview land next to the render.

Or from a terminal:

```
python dechop.py SOURCE RENDER                       measure only
python dechop.py SOURCE RENDER --herstel --preview   repair, output next to the render
python dechop.py SOURCE RENDER -o OUT.mov --preview  repair to a path of your choice
```

`python dechop.py --help` lists all options. `--nummer` and `--frames` belong to the author's own studio app; you can ignore them.

For freeze frames:

```
python defreeze.py RENDER                            measure only
python defreeze.py RENDER OUT.mov                    repair
```

In the measurement, `stap vóór de stilstand tegenover gewone stap` should be close to 2 (the frame ran exactly one frame ahead). If it is not, it is a different pattern; do not repair it with defreeze.

## Reading the output

The tool prints in Dutch. What the lines mean:

| Output | Meaning |
|---|---|
| `spreiding` | How uneven the motion is. Real footage sits around 0.03–0.2, a render with skipped frames around 0.2–0.3. |
| `bewegingspieken` | Frames with a measurable jump. After repair this should be 0, or close to it. |
| `er ontbreken N frames` | N frames were skipped (source frames minus render frames). |
| `plan ...` | How many frames are kept (`overnemen`) and how many filled in (`bijrekenen`), per plan: compared with the source, from the render's motion, or on the jumps (`op de sprongen`). `(gekozen)` marks the one kept. |
| `HERSTELD` / `klaar` | Repaired; the path of the `.mov` follows. `kijkkopie` is the preview. |
| `NIET HERSTELD` | No plan was reliable. Nothing was written. `--forceer` writes it anyway. |
| `De render loopt al even gelijkmatig als de bron` | A few frames are missing but there are no visible jumps. Nothing to repair. |
| `LET OP: het herstel loopt ongelijker dan de render en de bron` | The repair made it less even. Keep the render. |
| `lassen in het resultaat na frame ...` | Hard cuts that stay one frame off the source, because Seedance moved them. |
| `LET OP: N stilstaande frames` | The render also has freeze frames: run defreeze first (dechop prints the paths). |
| `LET OP: ... volgt deze bron dus niet` | The render does not follow the source frame for frame (it was only a style or motion reference). Nothing to fill. |
| `om de 4 frames een dubbele stap` | A different stutter, made by the model itself. dechop reports it; `defreeze.py` repairs it. |
| `N stilstaande frames` (defreeze) | Frames that repeat the one before: the freezes. |
| `bij te rekenen` / `nog stilstaande frames` (defreeze) | Frames to be interpolated / freezes left after the repair. |

Next to the clip comes a `.dechop.json` (or `.defreeze.json`) with the measurement and the plan (which frames were interpolated: `a`, `b`, `t`).

## Limits

- dechop is only for renders that follow a source video. Text- and image-to-video renders skip nothing. defreeze works on any render with the freeze pattern.
- A shot where the subject itself moves in stops and starts is refused.
- dechop never interpolates across a hard cut inside the clip.
- With very fast, motion-blurred action an interpolated frame can look smeared. Check the frames listed in the `.dechop.json`.
- Compare `spreiding` before and after. A repair can still come out less even than the render; dechop then warns you, and you should keep the original.
- The 8k+1 pattern is what we measured on our own Seedance renders, all with 24 fps sources. For a 25 fps source dechop accepts both possible counts (100 frames: 89 or 97) until that is measured. If a model update changes the pattern, dechop says so (`LET OP`) and does not write anything.

## Files

- `dechop.py`: measuring, planning, re-measuring the result.
- `defreeze.py`: finds and fixes the freeze stutter; uses dechop's measuring and RIFE.
- `rife_worker.py`: interpolates the frames and writes the ProRes; runs in ComfyUI's Python.
- `dechop.cmd`: drag-and-drop launcher.
- `SKILL.md`: instructions for Claude Code.

## Credits

Frame interpolation by [RIFE](https://github.com/hzwer/Practical-RIFE) (Huang et al.), through the implementation that ships with [ComfyUI](https://github.com/comfyanonymous/ComfyUI). Neither is included here; dechop uses your own ComfyUI install.

## License

MIT, see [LICENSE](LICENSE).
