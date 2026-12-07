"""RIFE-deel van dechop.py. Draait in de Python van ComfyUI (torch met GPU).

Leest de render als 10-bit YUV, neemt frames ongewijzigd over waar het plan dat zegt,
rekent de andere bij met RIFE en schrijft ProRes 422 HQ. Wordt door dechop.py gestart.
"""
import json
import subprocess
import sys

import numpy as np
import torch
import torch.nn.functional as F


def read_frames(path, w, h):
    """Alle frames als (Y, U, V) uint16, 10-bit 4:2:0, zonder kleuromrekening."""
    size = w * h * 3  # 1.5 samples per pixel, 2 bytes per sample
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "yuv420p10le", "-"],
                         stdout=subprocess.PIPE)
    frames = []
    while True:
        buf = p.stdout.read(size)
        if len(buf) < size:
            break
        a = np.frombuffer(buf, dtype="<u2")
        frames.append((a[:w * h].reshape(h, w), a[w * h:w * h * 5 // 4].reshape(h // 2, w // 2),
                       a[w * h * 5 // 4:].reshape(h // 2, w // 2)))
    p.wait()
    return frames


def to_rgb(frame, device):
    """10-bit BT.709 (video-bereik) naar RGB 0..1, zonder afkappen."""
    y, u, v = (torch.from_numpy(p.astype(np.float32)).to(device) for p in frame)
    yy = (y - 64.0) / 876.0
    uv = torch.stack([(u - 512.0) / 896.0, (v - 512.0) / 896.0])[None]
    uv = F.interpolate(uv, scale_factor=2, mode="bilinear", align_corners=False)[0]
    cb, cr = uv[0], uv[1]
    return torch.stack([yy + 1.5748 * cr, yy - 0.18732427 * cb - 0.46812427 * cr, yy + 1.8556 * cb])[None]


def to_yuv(rgb):
    r, g, b = rgb[0, 0], rgb[0, 1], rgb[0, 2]
    yy = 0.2126 * r + 0.7152 * g + 0.0722 * b
    cb, cr = (b - yy) / 1.8556, (r - yy) / 1.5748
    uv = F.avg_pool2d(torch.stack([cb, cr])[None], 2)[0]
    q = lambda t, s, o: (t * s + o).round().clamp(0, 1023).to(torch.int32).cpu().numpy().astype("<u2")
    return q(yy, 876.0, 64.0), q(uv[0], 896.0, 512.0), q(uv[1], 896.0, 512.0)


def load_rife(job, device):
    sys.path.insert(0, job["comfy_dir"])
    from safetensors.torch import load_file
    from comfy_extras.frame_interpolation_models.ifnet import IFNet, detect_rife_config

    sd = load_file(job["model"])
    sd = {k.replace("module.", "").replace("flownet.", ""): v for k, v in sd.items()}
    fixed = {}
    for k, v in sd.items():
        for i in range(5):
            if k.startswith(f"block{i}."):
                k = f"blocks.{i}." + k[len(f"block{i}."):]
                break
        if not k.startswith(("teacher.", "caltime.")):
            fixed[k] = v
    head_ch, channels = detect_rife_config(fixed)
    model = IFNet(head_ch=head_ch, channels=channels)
    model.load_state_dict(fixed)
    return model.eval().float().to(device)


def main():
    job = json.load(open(sys.argv[1], encoding="utf-8"))
    w, h = job["w"], job["h"]
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    frames = read_frames(job["render"], w, h)
    todo = sum(1 for s in job["slots"] if "a" in s)
    print(f"  {len(frames)} renderframes gelezen, {todo} frames bij te rekenen op {device}", flush=True)
    model = load_rife(job, device) if todo else None

    # Zelfde matrix en bereik in en uit: ffmpeg mag alleen de kleurvlakken van 4:2:0 naar 4:2:2 schalen.
    bt709 = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
    enc = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p10le", "-s", f"{w}x{h}", "-r", job["fps"],
         *bt709, "-i", "-",
         "-vf", "scale=in_color_matrix=bt709:out_color_matrix=bt709:in_range=tv:out_range=tv:flags=bicubic+accurate_rnd,"
                "format=yuv422p10le,setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv",
         "-c:v", "prores_ks", "-profile:v", "3", "-vendor", "apl0", *bt709,
         "-bsf:v", "prores_metadata=color_primaries=bt709:color_trc=bt709:colorspace=bt709",
         "-movflags", "+write_colr", job["out"]], stdin=subprocess.PIPE)

    ph, pw = (64 - h % 64) % 64, (64 - w % 64) % 64
    cache = {}

    def rgb(i):
        if i not in cache:
            if len(cache) > 4:
                cache.pop(next(iter(cache)))
            cache[i] = F.pad(to_rgb(frames[i], device), (0, pw, 0, ph), mode="reflect")
        return cache[i]

    with torch.no_grad():
        for s in job["slots"]:
            if "copy" in s:
                planes = frames[s["copy"]]
            else:
                mid = model(rgb(s["a"]), rgb(s["b"]), timestep=float(s["t"]))
                planes = to_yuv(mid[:, :, :h, :w])
            for p in planes:
                enc.stdin.write(np.ascontiguousarray(p).tobytes())
    enc.stdin.close()
    if enc.wait() != 0:
        sys.exit("ffmpeg kon de clip niet schrijven")


if __name__ == "__main__":
    main()
