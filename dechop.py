"""dechop: maak een schokkerige (choppy) Seedance-render weer vloeiend.

Seedance perst een bronvideo in minder frames en slaat daarbij bronframes over
(een render met een video-input krijgt het grootste aantal van de vorm 8k+1 dat
niet boven de bron ligt: 89 voor 96 frames, 201 voor 205; HappyWan 4k+1). Dit
script zoekt voor elk renderframe de plaats in de bron en bouwt een clip met
evenveel frames en dezelfde fps als de bron: frames die goed staan blijven
zoals ze zijn, de ontbrekende worden bijgerekend met RIFE.

De plaats wordt op twee manieren gemeten: door de render met de bron te
vergelijken en uit de beweging van de render zelf. Een derde plan ("sprong")
laat alle renderframes staan en rekent alleen een frame bij op elke zichtbare
sprong; dat werkt ook bij clips met veel lassen. Bij het herstellen worden de
bruikbare plannen geprobeerd en blijft de clip die het gelijkmatigst loopt.
Lijkt geen van de plannen betrouwbaar, dan schrijft het script niets.

Gebruik:
  python dechop.py BRON RENDER                     alleen meten
  python dechop.py BRON RENDER --herstel           herstellen, clip komt naast de render
  python dechop.py BRON RENDER -o UIT.mov          herstellen naar een eigen pad
  python dechop.py --nummer 448 --herstel          render #448 uit het Frames-project waarin je staat

BRON   = de clip die naar Seedance ging
RENDER = wat Seedance teruggaf
Met --nummer zoekt het script render en bron zelf op in FRAMES\\state\\assets.json.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

try:
    import cv2
    import numpy as np
except ImportError:
    sys.exit("dechop heeft OpenCV en numpy nodig. Start het met de Python van miniconda (zie dechop.cmd) "
             "of installeer ze met: pip install opencv-python numpy\n"
             "dechop needs OpenCV and numpy: pip install opencv-python numpy")

# Je ComfyUI-portable levert de RIFE-code, de GPU-torch en het model. Zet DECHOP_COMFY op die map
# (de map met python_embeded en ComfyUI erin).
COMFY_ROOT = os.environ.get("DECHOP_COMFY", "")
COMFY_PY = os.path.join(COMFY_ROOT, "python_embeded", "python.exe")
COMFY_DIR = os.path.join(COMFY_ROOT, "ComfyUI")
RIFE_MODEL = os.path.join(COMFY_DIR, "models", "frame_interpolation", "rife_v4.26_heavy.safetensors")

PROXY_W = 640          # meetresolutie
COPY_TOL_MIN = 0.15    # een renderframe binnen deze afstand (in frames) van een bronpositie blijft staan
COPY_TOL_MAX = 0.20
COPY_TOL_PX = 1.0     # ...of binnen zoveel pixels verschuiving op volle resolutie


# ---------------------------------------------------------------- inlezen

def probe(path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
         "stream=width,height,r_frame_rate,nb_read_frames,pix_fmt,color_space,color_range",
         "-of", "json", path], capture_output=True, text=True, check=True)
    s = json.loads(r.stdout)["streams"][0]
    num, den = (int(x) for x in s["r_frame_rate"].split("/"))
    return {"w": int(s["width"]), "h": int(s["height"]), "fps": f"{num}/{den}", "fps_f": num / den,
            "frames": int(s["nb_read_frames"]), "pix_fmt": s.get("pix_fmt"),
            "color_space": s.get("color_space"), "color_range": s.get("color_range")}


def find_frames_dir(start):
    """De FRAMES-map van het project waarin je staat (zoekt omhoog vanaf start)."""
    here = os.path.abspath(start)
    while True:
        for cand in (here, os.path.join(here, "FRAMES")):
            if os.path.isfile(os.path.join(cand, "state", "assets.json")):
                return cand
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent


def frames_lookup(frames_dir, number):
    """Render en bronvideo van galerijnummer #N in een Frames-project.

    Frames bewaart per galerij-item het nummer, het bestand en de bijlagen van de job in
    state\\assets.json. De bron is de videobijlage; zijn er meerdere, dan die waarvan de
    lengte past bij het aantal frames van de render (zie follow_lengths).
    """
    def local(url):
        rel = url.split("/api/media/", 1)[-1].replace("/", os.sep)
        if not rel.startswith("uploads" + os.sep):
            rel = os.path.join("outputs", rel)
        return os.path.join(frames_dir, "media", rel)

    num = int(str(number).lstrip("#"))
    with open(os.path.join(frames_dir, "state", "assets.json"), encoding="utf-8") as f:
        assets = json.load(f)
    hits = [a for a in assets if a.get("kind") == "job" and a.get("num") == num]
    if not hits:
        sys.exit(f"Galerijnummer #{num} niet gevonden in {frames_dir}")
    asset = hits[0]
    if asset.get("mediaType") != "video":
        sys.exit(f"#{num} is geen video")
    render = local(asset["url"])
    videos = [local(a.get("previewUrl") or a.get("sourceUrl") or "") for a in asset.get("attachments", [])
              if a.get("mediaType") == "video" and (a.get("previewUrl") or a.get("sourceUrl"))]
    videos = [v for v in videos if os.path.isfile(v)]
    if not videos:
        sys.exit(f"#{num} heeft geen video-input. dechop werkt alleen op renders die een bronvideo volgen "
                 "(video edit of referentie); bij tekst- of beeld-naar-video slaat Seedance geen bronframes over.")
    n_render = probe(render)["frames"]
    if len(videos) > 1:
        def misfit(v):
            p = probe(v)
            return min(abs(k - n_render) for k in [p["frames"], *follow_lengths(p["frames"], p["fps_f"])])
        videos.sort(key=misfit)
        print(f"#{num} heeft {len(videos)} video-inputs; als bron gekozen: {os.path.basename(videos[0])} "
              f"(andere: {', '.join(os.path.basename(v) for v in videos[1:])}). Fout? Geef BRON en RENDER zelf op.")
    return videos[0], render, num


def load_gray(path):
    cap = cv2.VideoCapture(path)
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        h = int(round(PROXY_W * f.shape[0] / f.shape[1] / 2)) * 2
        frames.append(cv2.cvtColor(cv2.resize(f, (PROXY_W, h), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY))
    cap.release()
    if not frames:
        sys.exit(f"Kan geen frames lezen uit {path}")
    return frames


# ---------------------------------------------------------------- meten

def edge_feature(g):
    """Randen, lokaal genormaliseerd: blijft herkenbaar als decor en licht veranderen."""
    g = g.astype(np.float32)
    m = np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))
    m = cv2.GaussianBlur(m, (0, 0), 2.0)
    f = m / (cv2.GaussianBlur(m, (0, 0), 16) + 1e-3)
    f -= f.mean()
    return (f / (np.linalg.norm(f) + 1e-6)).ravel()


def texture(g):
    g = g.astype(np.float32)
    m = np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))
    return cv2.GaussianBlur(m, (0, 0), 3.0) > 6.0


def flows(frames):
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    return [dis.calc(a, b, None) for a, b in zip(frames[:-1], frames[1:])]


def wmedian(v, w):
    o = np.argsort(v)
    c = np.cumsum(w[o])
    return float(v[o][min(np.searchsorted(c, 0.5 * c[-1]), len(v) - 1)])


class Source:
    """De bronclip, één keer voorbereid (ook gebruikt bij het nameten)."""

    def __init__(self, path):
        self.gray = load_gray(path)
        self.n = len(self.gray)
        self.feat = np.stack([edge_feature(g) for g in self.gray])
        self.flow = flows(self.gray)
        self.tex = [texture(g) for g in self.gray]
        # zichtbare snelheid per bronframe: snelste 10% van het beeld, in proxy-pixels per frame
        self.speed = np.array([np.percentile(np.hypot(f[..., 0], f[..., 1]), 90) for f in self.flow] or [0.0])


def match_positions(src, feat_out):
    """Ruwe tijdkaart: beste bronframe per renderframe, niet-dalend, met sub-frame verfijning."""
    S = feat_out @ src.feat.T
    n, m = S.shape
    cost = -S
    D = np.full((n, m), np.inf)
    P = np.zeros((n, m), dtype=np.int32)
    D[0] = cost[0]
    for i in range(1, n):
        for j in range(m):
            lo = max(0, j - 6)
            k = lo + int(np.argmin(D[i - 1, lo:j + 1]))
            D[i, j] = cost[i, j] + D[i - 1, k]
            P[i, j] = k
    path = np.zeros(n, dtype=np.int32)
    path[-1] = int(np.argmin(D[-1]))
    for i in range(n - 1, 0, -1):
        path[i - 1] = P[i, path[i]]
    pos = path.astype(np.float64)
    for i in range(n):
        j = int(path[i])
        if 0 < j < m - 1:
            a, b, c = S[i, j - 1], S[i, j], S[i, j + 1]
            den = a - 2 * b + c
            if abs(den) > 1e-9:
                pos[i] = j + float(np.clip(0.5 * (a - c) / den, -0.5, 0.5))
    return path, pos, float(np.mean(S[np.arange(n), path]))


def measure_by_source(src, out_gray, f_out):
    """Plaats van elk renderframe door de render met de bron te vergelijken (~0.1 frame nauwkeurig).

    Twee metingen worden samengelegd: beeldvergelijking (absolute plaats, onnauwkeurig
    bij trage beweging) en optical flow (stapgrootte tussen twee renderframes, lokaal
    heel nauwkeurig maar met een schaalfout die traag mag variëren).
    Werkt alleen als het hele beeld beweegt zoals in de bron (camerabeweging). Bij een
    stilstaande camera is het decor vervangen en staat het stil: dan valt er niets te vergelijken.
    """
    n = len(out_gray)
    feat_out = np.stack([edge_feature(g) for g in out_gray])
    anchor, m_pos, score = match_positions(src, feat_out)
    tex_out = [texture(g) for g in out_gray]

    step = np.full(n - 1, np.nan)
    speed = np.zeros(n - 1)
    for i in range(n - 1):
        a = int(min(anchor[i], src.n - 2))
        b = int(min(max(anchor[i + 1], a + 1), src.n - 1))
        fs = np.mean(np.stack(src.flow[a:b]), axis=0)
        mag2 = (fs ** 2).sum(-1)
        mask = (mag2 > 0.4 ** 2) & src.tex[a] & tex_out[i]
        if mask.mean() < 0.01:
            mask = mag2 > 0.4 ** 2
        if mask.mean() < 0.01:
            continue  # stilstaand beeld: geen stap te meten
        mag = np.sqrt(mag2[mask])
        step[i] = wmedian((f_out[i] * fs).sum(-1)[mask] / mag2[mask], mag)
        speed[i] = np.percentile(mag, 90)

    # kleinste kwadraten: onbekenden = posities p (n) en flow-schaal g (n-1)
    nominal = (src.n - 1) / max(n - 1, 1)
    rows, rhs = [], []

    def add(coefs, value, sigma):
        r = np.zeros(2 * n - 1)
        for k, c in coefs:
            r[k] = c / sigma
        rows.append(r)
        rhs.append(value / sigma)

    for i in range(n - 1):
        g = n + i
        if np.isnan(step[i]):
            add([(i + 1, 1), (i, -1)], nominal, 1.0)
        else:
            add([(i + 1, 1), (i, -1), (g, -step[i])], 0.0, float(np.clip(0.15 / speed[i], 0.04, 0.5)))
        add([(g, 1)], 1.0, 0.3)
        if i < n - 2:
            add([(g + 1, 1), (g, -1)], 0.0, 0.02)
    for i in range(n):
        sp = speed[min(i, n - 2)] if n > 1 else 0.0
        add([(i, 1)], m_pos[i], 0.05 + 2.5 / max(sp, 0.3) ** 2)
    x = np.linalg.lstsq(np.array(rows), np.array(rhs), rcond=None)[0]
    pos = np.clip(np.maximum.accumulate(x[:n]), 0, src.n - 1)
    return {"pos": pos, "match": m_pos, "flow_step": step, "gain": x[n:], "score": score}


def find_cuts(gray):
    """Harde las in de clip: index i als frame i en i+1 een ander shot zijn."""
    d = np.array([float(np.mean(cv2.absdiff(a, b))) for a, b in zip(gray[:-1], gray[1:])])
    if len(d) == 0:
        return []
    return [int(i) for i in np.where(d > max(4 * np.median(d), 20.0))[0]]


def follow_lengths(n, fps):
    """Renderlengtes die passen bij een render die een bron van n frames frame voor frame volgt, met het
    model dat zo'n lengte teruggeeft. Seedance geeft het grootste aantal 8k+1 terug dat niet boven de bron
    ligt, HappyWan het grootste 4k+1. Gemeten op 24 fps-bronnen: Seedance 96 -> 89, 136 -> 129, 154 -> 153,
    205 -> 201, 228 -> 225; HappyWan 96 -> 93, 136 -> 133, 205 -> 205, 228 -> 225.
    Bij een bron die geen 24 fps heeft is niet gemeten of dat op het aantal bronframes slaat of op de duur
    in 24 fps (100 frames op 25 fps: 97 of 89). Beide worden aanvaard."""
    lengths = {}
    for m in (n, round(24 * n / fps)):
        for step, model in ((8, "Seedance"), (4, "HappyWan")):
            lengths.setdefault(step * ((m - 1) // step) + 1, set()).add(model)
    return lengths


def find_freezes(gray, cuts=()):
    """Frames die het vorige frame herhalen terwijl de frames eromheen wel bewegen: het freeze-ritme van
    onder meer HappyWan. Zelfde criterium als defreeze.py."""
    d = np.array([float(np.mean(cv2.absdiff(a, b))) for a, b in zip(gray[:-1], gray[1:])])
    cuts = set(cuts)
    out = []
    for k in range(len(d)):
        nb = [d[j] for j in (k - 2, k - 1, k + 1, k + 2) if 0 <= j < len(d) and j not in cuts]
        if nb and d[k] < 0.3 * np.median(nb) and d[k] < 0.5:
            out.append(k + 1)
    return out


def self_steps(fl, cuts=()):
    """Per stap: hoe groot is de beweging tegenover de buurstappen (1 = even groot, 2 = dubbel).

    Per pixel wordt de flow van deze stap vergeleken met de mediaan van de twee stappen ervoor
    en erna, alleen waar die buren het onderling eens zijn (echte beweging, geen flikkering).
    Geeft ook terug hoe betrouwbaar de meting is (0 = geen bruikbare beweging).
    """
    n = len(fl)
    rel, wgt = np.ones(n), np.zeros(n)
    if n < 3:
        return rel, wgt
    arr = np.stack(fl)
    for i in range(n):
        if i in cuts:
            continue
        ids = [k for k in (i - 2, i - 1, i + 1, i + 2) if 0 <= k < n and k not in cuts]
        if len(ids) < 2:
            continue
        nb = arr[ids]
        ref = np.median(nb, axis=0)
        mag = np.hypot(ref[..., 0], ref[..., 1])
        total = np.hypot(nb[..., 0], nb[..., 1]).sum(0)
        summed = nb.sum(0)
        coherent = np.hypot(summed[..., 0], summed[..., 1]) > 0.75 * total
        mask = (mag > 0.4) & coherent
        if mask.sum() < 0.003 * mask.size:
            continue
        m = mag[mask]
        rel[i] = max(wmedian((arr[i] * ref).sum(-1)[mask] / m ** 2, m), 0.05)
        wgt[i] = float(np.clip((np.percentile(m, 90) - 0.5) / 1.0, 0, 1) * np.clip(mask.mean() / 0.01, 0, 1))
    return rel, wgt


STEP_PRIOR = {0.0: 4.0, 0.5: 1.5, 1.0: 0.0, 1.5: 1.5, 2.0: 0.5, 2.5: 3.0, 3.0: 5.0}


def measure_by_motion(src, out_gray, f_out):
    """Plaats van elk renderframe uit de beweging van de render zelf.

    Seedance toont de bronframes één voor één en slaat er af en toe één over; waar dat
    gebeurt ligt vast door de cliplengte (gemiddeld (N-1)/(n-1) bronframes per renderframe).
    Een overgeslagen frame is in de render te zien als één stap die dubbel zo groot is als
    zijn buren. Dit zoekt de reeks stappen (1, soms 2, soms een halve) die het best past bij
    die pieken en die gemiddeld op het vaste tempo blijft. De bron dient alleen om echte
    versnellingen in de actie niet voor een sprong aan te zien.
    """
    n, N = len(out_gray), src.n
    cuts = find_cuts(out_gray)
    rel, w = self_steps(f_out, cuts)
    if not hasattr(src, "rel"):
        src.cuts = find_cuts(src.gray)
        src.rel, src.rel_w = self_steps(src.flow, src.cuts)
    # vast tempo: recht van eerste tot laatste frame, per shot als bron en render dezelfde lassen hebben
    ramp = np.arange(n) * (N - 1) / max(n - 1, 1)
    if cuts and len(cuts) == len(src.cuts):
        r_edges = [0] + [c + 1 for c in cuts] + [n]
        s_edges = [0] + [c + 1 for c in src.cuts] + [N]
        for k in range(len(r_edges) - 1):
            ramp[r_edges[k]:r_edges[k + 1]] = np.linspace(s_edges[k], s_edges[k + 1] - 1, r_edges[k + 1] - r_edges[k])
    if N > 2:
        at = 0.5 * (ramp[:-1] + ramp[1:])
        centers = np.arange(N - 1) + 0.5
        own = np.interp(at, centers, src.rel)
        own_w = np.interp(at, centers, src.rel_w)
        own = np.where(own_w > 0.5, np.clip(own, 0.67, 1.5), 1.0)
    else:
        own = np.ones(n - 1)
    z = np.log(rel) - np.log(own)

    # beste reeks stappen op een raster van halve frames
    M = 2 * (N - 1) + 1
    grid = np.arange(M) / 2.0
    big = 1e9

    def emission(i):
        e = (grid - ramp[i]) ** 2 / (2 * 0.7 ** 2)
        e[np.abs(grid - ramp[i]) > 2.5] = big
        return e

    D = emission(0)
    back = np.zeros((n, M), dtype=np.int32)
    for i in range(1, n):
        best = np.full(M, big)
        arg = np.zeros(M, dtype=np.int32)
        for step, prior in STEP_PRIOR.items():
            k = int(round(step * 2))
            cost = prior + w[i - 1] * (z[i - 1] - np.log(max(step, 0.3))) ** 2 / (2 * 0.22 ** 2)
            cand = np.full(M, big)
            cand[k:] = D[:M - k] + cost
            better = cand < best
            best[better] = cand[better]
            arg[better] = (np.arange(M) - k)[better]
        back[i] = arg
        D = np.minimum(best + emission(i), big)
    state = np.zeros(n, dtype=np.int64)
    state[-1] = int(np.argmin(D))
    for i in range(n - 1, 0, -1):
        state[i - 1] = back[i, state[i]]
    grid_pos = state / 2.0

    # frames op een halve positie: de precieze plaats volgt uit de gemeten stappen ernaast
    rows, rhs = [], []

    def add(coefs, value, sigma):
        r = np.zeros(n)
        for k, c in coefs:
            r[k] = c / sigma
        rows.append(r)
        rhs.append(value / sigma)

    for i in range(n):
        add([(i, 1)], grid_pos[i], 0.07 if state[i] % 2 == 0 else 0.5)
    for i in range(n - 1):
        if w[i] > 0.5:
            add([(i + 1, 1), (i, -1)], float(np.clip(np.exp(z[i]), 0.0, 3.0)), 0.15)
    pos = np.linalg.lstsq(np.array(rows), np.array(rhs), rcond=None)[0]
    pos = np.clip(np.maximum.accumulate(pos), 0, N - 1)
    return {"pos": pos, "grid": grid_pos, "rel": rel, "weight": w, "cuts": cuts}


def evenness(gray, fl=None):
    """Hoe gelijkmatig loopt een clip, los van hoe hij gemaakt is.

    spreiding = hoeveel elke stap gemiddeld afwijkt van zijn buurstappen (0 = perfect gelijk;
    echt camerabeeld zit rond 0.03 tot 0.2, een render met overgeslagen frames rond 0.3).
    pieken = frames waar de stap minstens anderhalve keer zo groot is als de buren.
    """
    rel, w = self_steps(fl if fl is not None else flows(gray), find_cuts(gray))
    ok = w > 0.5
    if not ok.any():
        return {"spreiding": 0.0, "pieken": [], "dalen": 0, "meetbaar": 0.0, "om_de_4": False}
    # Eigen hapering van het model: binnen elk blok van 4 frames drie kleine stappen en één dubbele.
    phase = np.arange(len(rel)) % 4
    means = [float(np.exp(np.mean(np.log(rel[ok & (phase == p)])))) if (ok & (phase == p)).sum() >= 8 else 1.0 for p in range(4)]
    top = int(np.argmax(means))
    every4 = means[top] >= 1.4 and float(np.median([m for p, m in enumerate(means) if p != top])) <= 0.95
    return {"spreiding": float(np.sqrt(np.mean(np.log(rel[ok]) ** 2))),
            "pieken": [int(i) + 1 for i in np.where(ok & (rel > 1.5))[0]],
            "dalen": int((ok & (rel < 0.6)).sum()), "meetbaar": float(ok.mean()), "om_de_4": bool(every4)}


def measure(src, out_gray):
    """Plaats van elk renderframe in de bron (in bronframes), op twee onafhankelijke manieren.

    "bron": de render met de bron vergeleken. Kan tot op een tiende frame nauwkeurig zijn, maar
    alleen bij een camerabeweging, en wordt onnauwkeurig bij heel snelle beweging.
    "beweging": uit de beweging van de render zelf. Werkt ook bij een stilstaande camera, maar
    ziet een geleidelijke vertraging niet.
    Welke het beste herstel geeft verschilt per shot; bij het herstellen worden beide geprobeerd.
    """
    f_out = flows(out_gray)
    by_src = measure_by_source(src, out_gray, f_out)
    by_motion = measure_by_motion(src, out_gray, f_out)
    return {"bron": by_src["pos"], "beweging": by_motion["pos"], "cuts": by_motion["cuts"],
            "rel": by_motion["rel"], "weight": by_motion["weight"],
            "gelijkmatigheid": evenness(out_gray, f_out),
            "verschil": float(np.mean(np.abs(by_src["pos"] - by_motion["pos"])))}


def plan_problem(pos, slots, missing):
    """Een plan dat veel meer frames wil bijrekenen dan er ontbreken, of frames die stilstaan,
    wijst op een mislukte meting. Geeft de reden terug, of None als het plan bruikbaar is."""
    n_interp = sum(1 for s in slots if "a" in s)
    stalls = int((np.diff(pos) < 0.25).sum())
    if n_interp > 3 * missing + 8 or stalls >= 3:
        return f"{n_interp} frames bij te rekenen terwijl er {missing} ontbreken, {stalls} stilstaande stappen"
    return None


# ---------------------------------------------------------------- plan

def make_plan(pos, src, px_scale, cuts=()):
    """Per bronpositie: een renderframe overnemen, of tussen twee renderframes rekenen.

    Wat je als hapering ziet is een ongelijke stap, niet een kleine vaste verschuiving.
    Daarom mag de render traag tot een kwart frame voor- of achterlopen op de bron
    (de basisafwijking); alleen frames die dáár van afwijken worden vervangen.
    px_scale = breedte van de render gedeeld door de meetbreedte (snelheid in echte pixels).
    cuts = harde lassen in de render; daar wordt nooit overheen gerekend.
    """
    n = src.n
    near = np.array([int(np.argmin(np.abs(pos - j))) for j in range(n)])
    off = pos[near] - np.arange(n)
    cand = np.abs(off) <= 0.35
    base = np.zeros(n)
    for j in range(n):
        lo, hi = max(0, j - 6), min(n, j + 7)
        v = off[lo:hi][cand[lo:hi]]
        if len(v) >= 3:
            base[j] = np.clip(np.median(v), -0.25, 0.25)
    base = np.convolve(np.pad(base, 2, mode="edge"), np.ones(5) / 5, mode="valid")

    slots = []
    for j in range(n):
        sp_px = src.speed[min(j, n - 2)] * px_scale
        tol = float(np.clip(COPY_TOL_PX / max(sp_px, 1e-3), COPY_TOL_MIN, COPY_TOL_MAX))
        i = int(near[j])
        if cand[j] and abs(off[j] - base[j]) <= tol:
            slots.append({"copy": i})
            continue
        target = j + base[j]
        left, right = np.where(pos < target)[0], np.where(pos > target)[0]
        if len(left) == 0 or len(right) == 0:
            slots.append({"copy": i, "hold": True})
            continue
        a, b = int(left[-1]), int(right[0])
        t = float((target - pos[a]) / (pos[b] - pos[a]))
        if any(a <= c < b for c in cuts):
            slots.append({"copy": a if t < 0.5 else b, "cut": True})
        elif t < 0.06 or t > 0.94:
            slots.append({"copy": a if t < 0.5 else b})
        else:
            slots.append({"a": a, "b": b, "t": t, "gap": float(pos[b] - pos[a])})
    return slots


def shot_edges(n, cuts):
    """[(eerste, laatste)] per shot; cuts = index i als frame i en i+1 een ander shot zijn."""
    edges = [-1] + sorted(cuts) + [n - 1]
    return [(a + 1, b) for a, b in zip(edges[:-1], edges[1:])]


def jump_plan(meas, n_src, cuts=(), src_cuts=None):
    """Plan "sprong": de ontbrekende frames precies op de sprongen in de render bijrekenen.

    Ontbreken er maar een paar frames, dan slaat Seedance er telkens één over op een vaste plaats
    (bv. 205 -> 201: na renderframe 25, 75, 124 en 175). Dat is in de render één dubbele stap.
    De andere plannen rekenen elk frame om naar een plaats in de bron en struikelen over clips met
    veel lassen, waar Seedance een las ook een frame kan verschuiven. Dit plan laat alle renderframes
    staan en zet op de duidelijkste sprongen één RIFE-frame halverwege. Per stap tellen drie
    aanwijzingen: de sprong in de bron volgens beide metingen en de eigen stapgrootte van de render.
    Nooit over een las, nooit twee sprongen vlak naast elkaar. Hebben render en bron evenveel lassen,
    dan krijgt elk shot hoogstens zoveel frames als het in de render korter is dan in de bron; zo komen
    de lassen weer op hun plaats. (Seedance verschuift een las soms een frame; zo'n shot is dan een
    frame langer dan in de bron en dat blijft zo.)
    Geeft (slots, posities in de uitvoer, sprongen, reden); reden is None als het plan bruikbaar is.
    """
    pb, pm, rel, w = meas["bron"], meas["beweging"], meas["rel"], meas["weight"]
    n = len(pb)
    missing = n_src - n
    cut_set = set(cuts)
    score = np.full(max(n - 1, 0), -np.inf)
    for i in range(n - 1):
        if i in cut_set:
            continue
        signs = [pb[i + 1] - pb[i] - 1, pm[i + 1] - pm[i] - 1]
        if w[i] > 0.5:
            signs.append(np.log2(max(rel[i], 1e-3)))
        score[i] = float(np.median(signs))
    if missing <= 0:
        return None, None, [], "er ontbreken geen frames"
    if missing > n // 8:
        return None, None, [], f"{missing} ontbrekende frames is te veel voor losse sprongen"
    shot_of = np.zeros(max(n - 1, 0), dtype=int)
    caps = None
    if src_cuts is not None and len(src_cuts) == len(cuts):
        r_shots, s_shots = shot_edges(n, cuts), shot_edges(n_src, src_cuts)
        caps = [max((s1 - s0) - (r1 - r0), 0) for (r0, r1), (s0, s1) in zip(r_shots, s_shots)]
        for k, (r0, r1) in enumerate(r_shots):
            shot_of[r0:r1 + 1] = k
    def select(caps):
        used = [0] * (len(caps) if caps else 1)
        picks = []
        while len(picks) < missing and len(score):
            adj = score.copy()
            if caps is not None:
                full = np.array([used[k] >= caps[k] for k in range(len(caps))])
                adj[full[shot_of]] = -np.inf
            for p in picks:
                adj[max(p - 2, 0):p + 3] = -np.inf
            i = int(np.argmax(adj))
            if not np.isfinite(adj[i]):
                break
            picks.append(i)
            if caps is not None:
                used[shot_of[i]] += 1
        return sorted(picks)

    picks = select(caps)
    if len(picks) < missing and caps is not None:      # lassen niet goed gevonden: zonder plafond per shot
        picks = select(None)
    clear = [p for p in picks if score[p] >= 0.5]
    if len(picks) < missing or len(clear) < max(1, (missing + 1) // 2):
        return None, None, picks, (f"de sprongen zijn in de render niet duidelijk te zien "
                                   f"({len(clear)} duidelijke voor {missing} ontbrekende frames)")
    slots = []
    for i in range(n):
        slots.append({"copy": i})
        if i in picks:
            slots.append({"a": i, "b": i + 1, "t": 0.5, "gap": 2.0})
    pos = np.array([i + sum(1 for p in picks if p < i) for i in range(n)], dtype=float)
    return slots, pos, picks, None


METHOD_NAME = {"bron": "vergeleken met de bron", "beweging": "uit de beweging van de render",
               "sprong": "op de sprongen in de render"}


def show_evenness(label, ev):
    print(f"  {label}: spreiding {ev['spreiding']:.3f}, bewegingspieken {len(ev['pieken'])}"
          + (f" op frame {ev['pieken']}" if ev["pieken"] else "") + f", dalen {ev['dalen']}")
    if ev.get("om_de_4"):
        print("    om de 4 frames een dubbele stap: dat is een hapering van het model zelf, geen overgeslagen "
              "bronframes. dechop herstelt die niet; daarvoor is defreeze.py.")


def plan_summary(pos, slots):
    d = np.diff(pos)
    n_interp = sum(1 for s in slots if "a" in s)
    n_hold = sum(1 for s in slots if s.get("hold"))
    gaps = [s["gap"] for s in slots if "a" in s]
    text = (f"{len(slots) - n_interp} frames overnemen, {n_interp} bijrekenen"
            + (f" (grootste overbrugging {max(gaps):.2f} bronframes)" if gaps else "")
            + (f", {n_hold} randframes herhaald" if n_hold else "")
            + f"; {int((np.abs(d - 1) > 0.25).sum())} ongelijke stappen van {len(d)}")
    return text


def run_worker(slots, render, out_mov, fps, w, h):
    job = {"render": render, "out": out_mov, "fps": fps, "w": w, "h": h, "slots": slots,
           "model": RIFE_MODEL, "comfy_dir": COMFY_DIR}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(job, f)
    try:
        worker = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rife_worker.py")
        subprocess.run([COMFY_PY, "-I", worker, f.name], check=True)
    finally:
        os.unlink(f.name)


# ---------------------------------------------------------------- hoofdprogramma

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("clips", nargs="*", metavar="CLIP", help="BRON en RENDER, in die volgorde")
    ap.add_argument("--nummer", help="galerijnummer in Frames (bv. 448 of #448) in plaats van BRON en RENDER")
    ap.add_argument("--frames", help="FRAMES-map van het project (standaard: gezocht vanaf de huidige map)")
    ap.add_argument("--herstel", action="store_true",
                    help="herstel naar de standaardplek: naast de render, of <project>\\dechop\\ bij --nummer")
    ap.add_argument("-o", "--uit", help="herstelde clip (.mov, ProRes 422 HQ) op een eigen pad")
    ap.add_argument("--auto", action="store_true",
                    help="volgorde van de twee clips doet er niet toe: de clip met de meeste frames is de bron")
    ap.add_argument("--preview", action="store_true", help="schrijf ook een H.264-kijkkopie (.mp4) naast de .mov")
    ap.add_argument("--tabel", action="store_true", help="toon de plaats van elk renderframe")
    ap.add_argument("--forceer", action="store_true", help="schrijf de clip ook als de meting onbetrouwbaar lijkt")
    ap.add_argument("--methode", choices=["auto", "bron", "beweging", "sprong"], default="auto",
                    help="hoe het plan gemaakt wordt (standaard: alle drie proberen, de vloeiendste houden)")
    args = ap.parse_args()

    if args.nummer:
        frames_dir = args.frames or find_frames_dir(os.getcwd())
        if not frames_dir:
            ap.error("geen Frames-project gevonden vanaf deze map; geef --frames op")
        bron, render, num = frames_lookup(frames_dir, args.nummer)
        default_out = os.path.join(os.path.dirname(os.path.abspath(frames_dir)), "dechop", f"{num}_dechop.mov")
    elif len(args.clips) == 2:
        bron, render = (c.strip('"') for c in args.clips)
        if args.auto and probe(bron)["frames"] < probe(render)["frames"]:
            bron, render = render, bron
        default_out = os.path.splitext(os.path.abspath(render))[0] + "_dechop.mov"
    else:
        ap.error("geef BRON en RENDER op, of --nummer")
    out_target = args.uit or (default_out if args.herstel else None)
    if out_target and not COMFY_ROOT:
        sys.exit("Zet DECHOP_COMFY op de map van je ComfyUI-portable (de map met python_embeded en ComfyUI erin).\n"
                 "Set DECHOP_COMFY to your ComfyUI portable folder (the one that holds python_embeded and ComfyUI).")
    if out_target and not (os.path.isfile(COMFY_PY) and os.path.isfile(RIFE_MODEL)):
        sys.exit(f"Voor het bijrekenen ontbreekt de ComfyUI-Python of het RIFE-model:\n  {COMFY_PY}\n  {RIFE_MODEL}\n"
                 "Zet DECHOP_COMFY op de map van je ComfyUI-portable.\n"
                 "ComfyUI's Python or the RIFE model is missing at the paths above. Check DECHOP_COMFY.")

    info_s, info_r = probe(bron), probe(render)
    print(f"bron:   {os.path.basename(bron)}: {info_s['frames']} frames, {info_s['fps_f']:.3f} fps, {info_s['w']}x{info_s['h']}")
    print(f"render: {os.path.basename(os.path.dirname(render)) if args.nummer else os.path.basename(render)}: "
          f"{info_r['frames']} frames, {info_r['fps_f']:.3f} fps, {info_r['w']}x{info_r['h']}")

    # Volgt de render deze bron wel? Zie follow_lengths; de oude regel (24*d - 7, met 2 frames speling)
    # blijft ook geldig. Een video die alleen als stijl- of bewegingsreferentie diende heeft een ander aantal.
    n_s, n_r = info_s["frames"], info_r["frames"]
    lengths = follow_lengths(n_s, info_s["fps_f"])
    follows = n_r == n_s or n_r in lengths or abs(n_r - (round(24 * n_s / info_s["fps_f"]) - 7)) <= 2
    if not follows:
        expected = " of ".join(f"{k} ({' of '.join(sorted(lengths[k]))})" for k in sorted(lengths, reverse=True) if k < n_s)
        print(f"\nLET OP: bij een bron van {n_s} frames hoort een render van {expected} frames, deze heeft er "
              f"{n_r}. De render volgt deze bron dus niet frame voor frame (bv. een video die alleen als "
              "referentie diende).")
        if not args.forceer:
            print("\nRENDER")
            show_evenness("gelijkmatigheid", evenness(load_gray(render)))
            if out_target:
                print("\nNIET HERSTELD: er zijn geen overgeslagen bronframes om bij te rekenen. Er is niets geschreven.")
                sys.exit(2)
            return

    src = Source(bron)
    px_scale = info_r["w"] / PROXY_W
    out_gray = load_gray(render)
    meas = measure(src, out_gray)
    missing = max(src.n - len(out_gray), 0)
    methods = ["bron", "beweging", "sprong"] if args.methode == "auto" else [args.methode]
    freezes = find_freezes(out_gray, find_cuts(out_gray))
    plans, problems, jumps = {}, {}, []
    for m in methods:
        if m == "sprong" and len(freezes) >= 5:
            plans[m], meas[m], problems[m] = None, None, "eerst de freezes weg met defreeze.py"
        elif m == "sprong":
            plans[m], meas[m], jumps, problems[m] = jump_plan(meas, src.n, meas["cuts"], src.cuts)
        else:
            plans[m] = make_plan(meas[m], src, px_scale, meas["cuts"])
            problems[m] = plan_problem(meas[m], plans[m], missing)
    ev_src = evenness(src.gray, src.flow)

    print("\nRENDER")
    show_evenness("gelijkmatigheid", meas["gelijkmatigheid"])
    show_evenness("ter vergelijking, de bronclip", ev_src)
    print(f"  beweging meetbaar op {meas['gelijkmatigheid']['meetbaar']:.0%} van de frames; er ontbreken {missing} frames")
    if meas["cuts"]:
        print(f"  harde las na frame {meas['cuts']}: daar wordt niet overheen gerekend")
    if len(freezes) >= 5:
        print(f"  LET OP: {len(freezes)} stilstaande frames (freezes, zoals bij HappyWan). Haal die eerst weg met "
              f"defreeze.py en dechop daarna de uitvoer van defreeze tegen deze bron:\n"
              f"    render: {os.path.abspath(render)}\n    bron:   {os.path.abspath(bron)}")
    for m in methods:
        if problems[m]:
            text = f"onbruikbaar ({problems[m]})"
        elif m == "sprong":
            text = (f"{len(out_gray)} frames overnemen, {len(jumps)} bijrekenen, telkens halverwege een sprong "
                    f"na renderframe {jumps}")
        else:
            text = plan_summary(meas[m], plans[m])
        print(f"  plan {METHOD_NAME[m]}: {text}")
    ev_r = meas["gelijkmatigheid"]
    already_even = all(problems[m] for m in methods) and ev_r["spreiding"] <= 1.1 * ev_src["spreiding"] \
        and len(ev_r["pieken"]) <= len(ev_src["pieken"]) + 1
    if already_even:
        print("  De render loopt al even gelijkmatig als de bron: er valt niets zinvols bij te rekenen.")

    if args.tabel:
        shown = [m for m in methods if meas.get(m) is not None]
        print("\n  render | " + " | ".join(f"{m:>8s}" for m in shown))
        for i in range(len(out_gray)):
            print(f"  {i:6d} | " + " | ".join(f"{meas[m][i]:8.2f}" for m in shown))

    if not out_target:
        return
    if missing == 0:
        print("\nDe render heeft evenveel frames als de bron: er is niets overgeslagen. Er is niets geschreven.")
        return
    usable = [m for m in methods if problems[m] is None]
    if not usable:
        if not args.forceer:
            if already_even:
                print("\nNIET HERSTELD: de render loopt al even gelijkmatig als de bron. Er is niets geschreven.")
            else:
                print("\nNIET HERSTELD: geen van de metingen is hier betrouwbaar. Er is niets geschreven. "
                      "Met --forceer schrijf je de clip toch.")
            sys.exit(2)
        usable = [methods[-1]]

    # Alle bruikbare plannen worden uitgevoerd; de clip die het gelijkmatigst loopt blijft.
    out_mov = os.path.abspath(out_target)
    os.makedirs(os.path.dirname(out_mov), exist_ok=True)
    stem = os.path.splitext(out_mov)[0]
    results = {}
    for m in usable:
        path = out_mov if len(usable) == 1 else f"{stem}.{m}.tmp.mov"
        run_worker(plans[m], os.path.abspath(render), path, info_s["fps"], info_r["w"], info_r["h"])
        results[m] = (path, evenness(load_gray(path)))
    best = min(usable, key=lambda m: (round(results[m][1]["spreiding"], 3), m != "beweging"))
    if len(usable) > 1:
        os.replace(results[best][0], out_mov)
        for m in usable:
            if m != best:
                os.remove(results[m][0])

    print("\nHERSTELD")
    for m in usable:
        show_evenness(f"{METHOD_NAME[m]}" + (" (gekozen)" if m == best and len(usable) > 1 else ""), results[m][1])
    if best == "beweging" and meas["gelijkmatigheid"]["meetbaar"] < 0.3:
        print("  Let op: er is weinig beweging te meten; de sprongen staan dan op het vaste tempo, niet op gemeten pieken.")
    # Ongelijker dan de render én dan de bron: dan heeft het herstel iets kapotgemaakt. (Stijgt de spreiding
    # alleen tot die van de bron, dan volgt het herstel gewoon de eigen versnellingen in de actie.)
    sp_render, sp_best = meas["gelijkmatigheid"]["spreiding"], results[best][1]["spreiding"]
    if sp_best > max(sp_render, ev_src["spreiding"]) + 0.01:
        print(f"  LET OP: het herstel loopt ongelijker dan de render en de bron (spreiding {sp_render:.3f} -> "
              f"{sp_best:.3f}, bron {ev_src['spreiding']:.3f}). Hou liever de render.")
    cuts_out = find_cuts(load_gray(out_mov))
    if cuts_out != src.cuts:
        print(f"  lassen in het resultaat na frame {cuts_out}, in de bron na {src.cuts}: waar ze verschillen, "
              "staat het resultaat daar een frame naast de bron (zo kwam het uit de render)")

    report = {"bron": os.path.abspath(bron), "render": os.path.abspath(render), "uit": out_mov,
              "render_info": info_r, "bron_info": info_s, "methode": best,
              "gelijkmatigheid": {"bronclip": ev_src, "render": meas["gelijkmatigheid"],
                                  "hersteld": {m: results[m][1] for m in usable}},
              "posities_render": [round(float(p), 3) for p in meas[best]], "plan": plans[best],
              "lassen": {"bron": src.cuts, "render": meas["cuts"], "hersteld": cuts_out},
              "sprongen": jumps if best == "sprong" else []}
    with open(stem + ".dechop.json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1)

    if args.preview:
        prev = os.path.splitext(out_mov)[0] + "_preview.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", out_mov,
                        "-vf", "scale=in_color_matrix=bt709:out_color_matrix=bt709:in_range=tv:out_range=tv,format=yuv420p",
                        "-c:v", "libx264", "-crf", "14", "-preset", "slow", "-colorspace", "bt709", "-color_primaries", "bt709",
                        "-color_trc", "bt709", "-color_range", "tv", "-movflags", "+faststart", prev], check=True)
        print(f"\nkijkkopie: {prev}")
    print(f"\nklaar: {out_mov}  ({src.n} frames, {info_s['fps_f']:.3f} fps)")


if __name__ == "__main__":
    main()
