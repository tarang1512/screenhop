#!/usr/bin/env python3
"""screenhop - nested photo-chain video with beat-synced zoom match-cuts.

Each photo is placed inside a screen/lens/mirror window found in the previous
photo, then the camera zooms into that window on the beat, handing off
seamlessly to the next composite.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, ImageDraw, ImageFilter

# A 200 MP cap: large enough for any phone photo, small enough that a crafted
# image cannot exhaust memory (Pillow's default guard, raised deliberately).
Image.MAX_IMAGE_PIXELS = 200_000_000
FFMPEG = os.environ.get("FFMPEG") or shutil.which("ffmpeg") or os.path.expanduser("~/.local/bin/ffmpeg")
FFPROBE = os.environ.get("FFPROBE") or shutil.which("ffprobe") or os.path.expanduser("~/.local/bin/ffprobe")
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".heic"}


# ---------------------------------------------------------------- photo loading
def natural_key(p: Path):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.name)]


def load_photos(folder: Path) -> list[Path]:
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS]
    files.sort(key=natural_key)
    if len(files) < 2:
        sys.exit(f"need at least 2 photos in {folder}, found {len(files)}")
    return files


def cover_crop(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    tw, th = size
    w, h = img.size
    scale = max(tw / w, th / h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    img = img.convert("RGB").resize((nw, nh), Image.LANCZOS)
    left = (nw - tw) // 2
    top = (nh - th) // 2
    return img.crop((left, top, left + tw, top + th))


# ---------------------------------------------------------------- quad detection
def detect_quad(img: Image.Image) -> list[list[int]]:
    """Heuristic: largest bright, low-texture quadrilateral-ish region.

    Deliberately conservative - returns the centre box when unsure, which is
    usually better than a wildly wrong window.
    """
    small = img.convert("L").resize((160, 160), Image.BILINEAR)
    a = np.asarray(small, dtype=np.float32) / 255.0
    w = h = 160
    try:
        # brightness mask
        bright = a > (np.percentile(a, 60) + 0.02)
        # local contrast: low contrast = screen/glass surface
        gx = np.abs(np.diff(a, axis=1, prepend=a[:, :1]))
        gy = np.abs(np.diff(a, axis=0, prepend=a[:1, :]))
        smooth = (gx + gy) < np.percentile(gx + gy, 70)
        cand = bright & smooth
        if cand.sum() < 400:
            raise ValueError("too little candidate area")
        ys, xs = np.nonzero(cand)
        x0, x1 = np.percentile(xs, 3) / w, np.percentile(xs, 97) / w
        y0, y1 = np.percentile(ys, 3) / h, np.percentile(ys, 97) / h
        if (x1 - x0) < 0.12 or (y1 - y0) < 0.12:
            raise ValueError("degenerate box")
        W, H = img.size
        return [[int(x0 * W), int(y0 * H)], [int(x1 * W), int(y0 * H)],
                [int(x1 * W), int(y1 * H)], [int(x0 * W), int(y1 * H)]]
    except Exception:
        W, H = img.size
        return [[int(W * 0.20), int(H * 0.22)], [int(W * 0.80), int(H * 0.22)],
                [int(W * 0.80), int(H * 0.72)], [int(W * 0.20), int(H * 0.72)]]


# ---------------------------------------------------------------- perspective
def find_coeffs(dst_quad, src_quad):
    matrix = []
    for (x, y), (u, v) in zip(dst_quad, src_quad):
        matrix.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        matrix.append([0, 0, 0, x, y, 1, -v * x, -v * y])
    A = np.array(matrix, dtype=np.float64)
    B = np.array(src_quad, dtype=np.float64).reshape(8)
    res, *_ = np.linalg.lstsq(A, B, rcond=None)
    return res


CARD_POSITIONS = [(0.50, 0.44), (0.63, 0.38), (0.37, 0.47), (0.55, 0.52)]


def card_rect(inner_size, canvas, scale=0.34, cx=0.5, cy=0.46):
    """Where the floating photo card sits before it zooms to full frame."""
    W, H = canvas
    aw, ah = inner_size
    w = W * scale
    h = w * ah / aw
    if h > H * 0.78:
        h = H * 0.78
        w = h * aw / ah
    px = W * cx
    y0 = H * cy - h / 2
    return (px - w / 2, y0, px + w / 2, y0 + h)


def paste_card(base: Image.Image, patch: Image.Image, rect, border: int,
               radius: int, shadow: float = 0.55) -> Image.Image:
    """Paste a white-bordered photo card with a soft drop shadow."""
    W, H = base.size
    cw = max(2, int(rect[2] - rect[0]))
    ch = max(2, int(rect[3] - rect[1]))
    bw = max(0, int(border))
    card = Image.new("RGB", (cw + 2 * bw, ch + 2 * bw), (255, 255, 255))
    face = patch.resize((cw, ch), Image.LANCZOS)
    mask = Image.new("L", (cw, ch), 0)
    if radius > 0:
        ImageDraw.Draw(mask).rounded_rectangle(
            [0, 0, cw - 1, ch - 1], radius=radius, fill=255)
        face.putalpha(mask)
        card.paste(face, (bw, bw), face)
    else:
        card.paste(face, (bw, bw))

    x0 = int(round(rect[0])) - bw
    y0 = int(round(rect[1])) - bw

    # drop shadow
    if shadow > 0:
        pad = max(6, int(cw * 0.05))
        sh = Image.new("L", (card.width + 2 * pad, card.height + 2 * pad), 0)
        ImageDraw.Draw(sh).rectangle(
            [pad, pad, pad + card.width, pad + card.height], fill=255)
        sh = sh.filter(ImageFilter.GaussianBlur(pad * 0.7))
        canvas_mask = Image.new("L", (W, H), 0)
        canvas_mask.paste(sh, (x0 - pad, y0 - pad))
        canvas_mask = canvas_mask.point(lambda v: int(v * shadow))
        base = Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), base, canvas_mask)

    base.paste(card, (x0, y0))
    return base


def warp_into(base: Image.Image, patch: Image.Image, quad) -> Image.Image:
    W, H = base.size
    pw, ph = patch.size
    src_quad = [(0, 0), (pw, 0), (pw, ph), (0, ph)]
    coeffs = find_coeffs(quad, src_quad)
    warped = patch.convert("RGB").transform((W, H), Image.PERSPECTIVE, coeffs, Image.BICUBIC)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).polygon([tuple(map(float, p)) for p in quad], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(1.2))
    out = base.copy()
    out.paste(warped, (0, 0), mask)

    # soft inner shadow along the window edge so the inset reads as recessed,
    # not pasted on as a flat card
    shadow = Image.new("L", (W, H), 0)
    stroke = max(2, int(0.010 * W))
    ImageDraw.Draw(shadow).polygon(
        [tuple(map(float, p)) for p in quad], outline=255, width=stroke)
    shadow = shadow.filter(ImageFilter.GaussianBlur(stroke * 0.9))
    shadow = Image.composite(shadow, Image.new("L", (W, H), 0), mask).point(
        lambda v: int(v * 0.55))
    out.paste(Image.new("RGB", (W, H), (0, 0, 0)), (0, 0), shadow)
    return out


# ---------------------------------------------------------------- audio / beats
def decode_wav(src: str, dst: str, sr: int = 22050):
    subprocess.run([FFMPEG, "-y", "-v", "error", "-i", src, "-ac", "1",
                    "-ar", str(sr), "-f", "wav", dst], check=True)
    with wave.open(dst, "rb") as w:
        n = w.getnframes()
        data = w.readframes(n)
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0, sr


def onset_times(samples: np.ndarray, sr: int) -> list[float]:
    hop, win = 512, 1024
    if len(samples) < win * 2:
        return []
    frames = 1 + (len(samples) - win) // hop
    env = np.empty(frames, dtype=np.float32)
    rms = np.empty(frames, dtype=np.float32)
    for i in range(frames):
        seg = samples[i * hop:i * hop + win]
        rms[i] = float(np.sqrt(np.mean(seg ** 2)) + 1e-9)
        spec = np.abs(np.fft.rfft(seg * np.hanning(win)))
        env[i] = float(np.sum(np.diff(spec, prepend=spec[0]).clip(min=0)))
    env = env / (env.max() + 1e-9)
    flux = np.diff(env, prepend=env[0]).clip(min=0)
    thresh = np.median(flux) + 1.5 * np.std(flux)
    min_gap = int(0.18 * sr / hop)
    peaks = []
    for i in range(1, len(flux) - 1):
        if flux[i] > thresh and flux[i] >= flux[i - 1] and flux[i] >= flux[i + 1]:
            if not peaks or i - peaks[-1] >= min_gap:
                peaks.append(i)
    return [p * hop / sr for p in peaks]


def segment_lengths(onsets: list[float], count: int, beat_multiple: int, fallback: float):
    if len(onsets) >= count + 1:
        gaps = np.diff(onsets[: count + 1])
        med = float(np.median(gaps)) * max(1, beat_multiple)
        med = max(0.25, min(6.0, med))
        return [med] * count
    return [fallback] * count


# ---------------------------------------------------------------- animation
def ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 0.5 - 0.5 * math.cos(math.pi * t)


def zoom_rect(full, target, t):
    x0 = full[0] + (target[0] - full[0]) * t
    y0 = full[1] + (target[1] - full[1]) * t
    x1 = full[2] + (target[2] - full[2]) * t
    y1 = full[3] + (target[3] - full[3]) * t
    return x0, y0, x1, y1


def render_frame(img: Image.Image, rect, out_size):
    x0, y0, x1, y1 = rect
    x0, y0 = max(0, int(x0)), max(0, int(y0))
    x1, y1 = min(img.width, int(x1)), min(img.height, int(y1))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return img.resize(out_size, Image.LANCZOS)
    crop = img.crop((x0, y0, x1, y1))
    return crop.resize(out_size, Image.LANCZOS)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--photos", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--music")
    ap.add_argument("--regions")
    ap.add_argument("--bpm", type=float, default=0)
    ap.add_argument("--beat-mode", choices=["onsets", "fixed"], default="onsets")
    ap.add_argument("--beat-multiple", type=int, default=1)
    ap.add_argument("--size", default="1080x1920")
    ap.add_argument("--render-scale", type=float, default=2.0)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--style", choices=["window", "card"], default="window",
                    help="window = inset into a detected/declared opening; "
                         "card = floating white-bordered photo that zooms to full frame")
    ap.add_argument("--card-scale", type=float, default=0.34)
    ap.add_argument("--border", type=float, default=0.012,
                    help="card border width as a fraction of canvas width")
    ap.add_argument("--radius", type=float, default=0.008,
                    help="card corner radius as a fraction of canvas width")
    ap.add_argument("--hold", type=float, default=0.6,
                    help="seconds to hold the final frame")
    args = ap.parse_args()

    W, H = (int(v) for v in args.size.lower().split("x"))
    RW, RH = int(W * args.render_scale), int(H * args.render_scale)

    photos = load_photos(Path(args.photos))
    print(f"[screenhop] {len(photos)} photos -> {W}x{H} (render {RW}x{RH})")

    regions = {}
    if args.regions:
        raw = json.loads(Path(args.regions).read_text())
        regions = {int(k): v for k, v in raw.items()}

    imgs = [ImageOps.exif_transpose(Image.open(p)).convert("RGB") for p in photos]
    quads, scaled_quads = [], []
    if args.style == "window":
        for idx, img in enumerate(imgs, start=1):
            q = regions.get(idx)
            if not q:
                q = detect_quad(img)
                print(f"[screenhop] photo {idx}: auto-detected window")
            else:
                print(f"[screenhop] photo {idx}: explicit window")
            quads.append(q)

        # scale quads from native photo coords into render canvas coords
        for img, q in zip(imgs, quads):
            sx = RW / img.width
            sy = RH / img.height
            scaled_quads.append([[p[0] * sx, p[1] * sy] for p in q])
    else:
        print(f"[screenhop] card mode: floating photo cards, scale {args.card_scale}")

    # nested composites, bottom-up
    comps = [None] * len(imgs)
    targets = [None] * len(imgs)
    comps[-1] = cover_crop(imgs[-1], (RW, RH))
    for k in range(len(imgs) - 2, -1, -1):
        base = cover_crop(imgs[k], (RW, RH))
        inner = comps[k + 1]
        if args.style == "card":
            cxf, cyf = CARD_POSITIONS[k % len(CARD_POSITIONS)]
            rect = card_rect(inner.size, (RW, RH), args.card_scale, cxf, cyf)
            comps[k] = paste_card(base, inner, rect,
                                  border=int(args.border * RW),
                                  radius=int(args.radius * RW))
            targets[k] = rect
            print(f"[screenhop] card: photo {k + 2} into photo {k + 1}")
        else:
            comps[k] = warp_into(base, inner, scaled_quads[k])
            xs = [p[0] for p in scaled_quads[k]]
            ys = [p[1] for p in scaled_quads[k]]
            targets[k] = (min(xs), min(ys), max(xs), max(ys))
            print(f"[screenhop] nested photo {k + 2} into photo {k + 1}")

    # timing
    if args.music:
        tmp_wav = tempfile.mktemp(suffix=".wav")
        samples, sr = decode_wav(args.music, tmp_wav)
        onsets = onset_times(samples, sr) if args.beat_mode == "onsets" else []
        if onsets:
            print(f"[screenhop] {len(onsets)} onsets detected")
        seg = segment_lengths(onsets, len(imgs), args.beat_multiple, 1.2)
        try:
            os.unlink(tmp_wav)
        except OSError:
            pass
    else:
        seg = [1.2] * len(imgs)

    # frames
    frames_dir = tempfile.mkdtemp(prefix="screenhop-frames-")
    n = 0
    for k in range(len(comps)):
        comp = comps[k]
        full = (0.0, 0.0, float(RW), float(RH))
        if k < len(comps) - 1:
            target = targets[k]
        else:
            target = full
        dur = seg[k] if k < len(seg) else 1.2
        count = max(1, int(round(dur * args.fps)))
        for f in range(count):
            t = ease((f + 1) / count)
            rect = zoom_rect(full, target, t) if k < len(comps) - 1 else full
            render_frame(comp, rect, (W, H)).save(
                os.path.join(frames_dir, f"{n:06d}.png"))
            n += 1
    for _ in range(max(1, int(args.hold * args.fps))):
        render_frame(comps[-1], (0, 0, RW, RH), (W, H)).save(
            os.path.join(frames_dir, f"{n:06d}.png"))
        n += 1
    print(f"[screenhop] {n} frames rendered")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [FFMPEG, "-y", "-v", "error", "-framerate", str(args.fps),
           "-i", os.path.join(frames_dir, "%06d.png")]
    if args.music:
        cmd += ["-i", args.music, "-c:a", "aac", "-b:a", "192k", "-shortest"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "18",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)
    shutil.rmtree(frames_dir, ignore_errors=True)
    print(f"[screenhop] wrote {out}")


if __name__ == "__main__":
    main()
