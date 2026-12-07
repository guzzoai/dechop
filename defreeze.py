"""Freeze frames uit een render halen (hapering van het model zelf, om de 4 frames).

Patroon in zo'n render: stap, stap, dubbele stap, stilstand. Het frame vóór de stilstand
loopt dus één frame voor en wordt daarna herhaald. Herstel: dat vooruitgelopen frame
vervangen door het midden (RIFE, t=0.5) tussen zijn voorganger en zichzelf; het herhaalde
frame blijft staan. Aantal frames en fps blijven gelijk, alle andere frames blijven onaangeroerd.

Gebruik (Python van miniconda):
  python defreeze.py RENDER.mp4 UIT.mov          herstellen
  python defreeze.py RENDER.mp4                  alleen meten

English: removes the model's own freeze stutter (every 4 frames: step, step, double step,
freeze). Only the frame that ran ahead is replaced by the RIFE midpoint of its neighbours;
frame count, fps and all other frames stay as they are. Same setup as dechop.py (DECHOP_COMFY).
  python defreeze.py RENDER.mp4 OUT.mov          repair
  python defreeze.py RENDER.mp4                  measure only
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cv2
import numpy as np
import dechop


def flow_mag(fl):
    return float(np.percentile(np.hypot(fl[..., 0], fl[..., 1]), 90))


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # "vóór" en "één" ook leesbaar als de uitvoer wordt opgevangen
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return
    render = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else None
    if out and not (dechop.COMFY_ROOT and os.path.isfile(dechop.COMFY_PY) and os.path.isfile(dechop.RIFE_MODEL)):
        sys.exit("Zet DECHOP_COMFY op de map van je ComfyUI-portable (met python_embeded en ComfyUI erin) en zet het "
                 "RIFE-model in ComfyUI\\models\\frame_interpolation.\n"
                 "Set DECHOP_COMFY to your ComfyUI portable folder (with python_embeded and ComfyUI inside) and put the "
                 "RIFE model in ComfyUI\\models\\frame_interpolation.")
    info = dechop.probe(render)
    gray = dechop.load_gray(render)
    n = len(gray)
    d = np.array([float(np.mean(cv2.absdiff(a, b))) for a, b in zip(gray[:-1], gray[1:])])  # d[i]: frame i -> i+1
    cuts = set(dechop.find_cuts(gray))
    fl = dechop.flows(gray)
    mag = np.array([flow_mag(f) for f in fl])

    # stilstand: stap i-1 -> i is veel kleiner dan de stappen eromheen
    freezes = []
    for i in range(1, n):
        k = i - 1
        nb = [d[j] for j in (k - 2, k - 1, k + 1, k + 2) if 0 <= j < len(d) and j not in cuts]
        if nb and d[k] < 0.3 * np.median(nb) and d[k] < 0.5:
            freezes.append(i)

    slots = [{"copy": i} for i in range(n)]
    fixed, soft, skipped, ratios = [], [], [], []
    for i in freezes:               # frame i herhaalt frame i-1; frame i-1 liep voor
        e = i - 1                   # het vooruitgelopen frame
        if e - 1 < 0 or (e - 1) in cuts:
            # eerste frame van een shot: er is geen voorganger. Dan de herhaling zelf halverwege
            # naar het volgende frame zetten (stappen 0,5 en 0,5 in plaats van 0 en 1).
            if i + 1 < n and i not in cuts and (i + 1) not in freezes:
                slots[i] = {"a": i, "b": i + 1, "t": 0.5, "gap": 1.0}
                soft.append(i)
            else:
                skipped.append(i)
            continue
        if "a" in slots[e - 1] or (e - 1) in freezes:
            skipped.append(i)
            continue
        ref = [mag[j] for j in (e - 3, e - 2, i) if 0 <= j < len(mag) and j not in cuts and (j + 1) not in freezes]
        if ref and np.median(ref) > 0.3:
            ratios.append(mag[e - 1] / np.median(ref))
        slots[e] = {"a": e - 1, "b": e, "t": 0.5, "gap": 2.0}
        fixed.append(e)

    ev = dechop.evenness(gray, fl)
    print(f"render: {n} frames, {info['fps_f']:.3f} fps, {info['w']}x{info['h']}")
    print(f"  spreiding {ev['spreiding']:.3f}, bewegingspieken {len(ev['pieken'])}, dalen {ev['dalen']}")
    print(f"  harde las na frame {sorted(cuts)}")
    print(f"  {len(freezes)} stilstaande frames: {freezes}")
    if ratios:
        print(f"  stap vóór de stilstand tegenover gewone stap: mediaan {np.median(ratios):.2f}x "
              f"(2 = precies één frame vooruit), {len(ratios)} metingen")
    print(f"  bij te rekenen: {len(fixed)} frames + {len(soft)} direct na een las {soft}; niet te herstellen: {skipped}")
    if not out:
        return

    os.makedirs(os.path.dirname(out), exist_ok=True)
    dechop.run_worker(slots, render, out, info["fps"], info["w"], info["h"])
    g2 = dechop.load_gray(out)
    ev2 = dechop.evenness(g2)
    d2 = np.array([float(np.mean(cv2.absdiff(a, b))) for a, b in zip(g2[:-1], g2[1:])])
    left = [i + 1 for i in range(len(d2)) if d2[i] < 0.5 and d2[i] < 0.2 * np.median(d2[max(0, i - 3):i + 4])]
    print(f"\nHERSTELD: {len(g2)} frames")
    print(f"  spreiding {ev2['spreiding']:.3f}, bewegingspieken {len(ev2['pieken'])} {ev2['pieken']}, dalen {ev2['dalen']}")
    print(f"  nog stilstaande frames: {left}")
    stem = os.path.splitext(out)[0]
    with open(stem + ".defreeze.json", "w", encoding="utf-8") as f:
        json.dump({"render": render, "uit": out, "stilstaand": freezes, "bijgerekend": fixed, "na_las": soft, "overgeslagen": skipped,
                   "voor": ev, "na": ev2, "plan": slots}, f, indent=1)
    prev = stem + "_preview.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", out,
                    "-vf", "scale=in_color_matrix=bt709:out_color_matrix=bt709:in_range=tv:out_range=tv,format=yuv420p",
                    "-c:v", "libx264", "-crf", "14", "-preset", "slow", "-colorspace", "bt709", "-color_primaries", "bt709",
                    "-color_trc", "bt709", "-color_range", "tv", "-movflags", "+faststart", prev], check=True)
    print(f"\nklaar: {out}\nkijkkopie: {prev}")


if __name__ == "__main__":
    main()
