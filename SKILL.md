---
name: screenhop
description: "Build a nested photo-chain video: each photo placed inside a screen, lens, or mirror found in the previous one, with beat-synced zoom match-cuts. Triggers: 'make a screenhop', 'chain my photos', 'photo inside photo video', 'HOP edit'."
homepage: https://www.instagram.com/keeran.ai
---

# screenhop

Turns an ordered set of photos into a single continuous match-cut video: photo 2 sits
inside a screen/lens/mirror detected in photo 1, photo 3 inside one in photo 2, and so on.
The camera zooms into each window on the beat, handing off seamlessly to the next photo.

Inspired by the "HOP" prompt by @keeran.ai (distributed by DM, no public repo). This is an
independent implementation of the same described effect.

## When

- "make a screenhop", "chain my photos", "photo inside photo video", "HOP edit"
- The user drops a folder of photos and wants a beat-cut nested-zoom reel.

## Requirements (already installed on this host)

- `ffmpeg` and `ffprobe` (static build, no sudo needed)
- Python venv `~/projects/screenhop-venv` with `pillow`, `numpy`, `scipy`

Verify:

```bash
ffmpeg -version | head -1
~/projects/screenhop-venv/bin/python -c "import PIL, numpy, scipy; print('ok')"
```

## Usage

```bash
~/projects/screenhop-venv/bin/python \
  ~/.openclaw/workspace/skills/screenhop/scripts/screenhop.py \
  --photos /path/to/photos \
  --out /path/to/output.mp4 \
  [--music /path/to/track.mp3] \
  [--regions regions.json] \
  [--style window|card] \
  [--card-scale 0.30] \
  [--border 0.012] [--radius 0.008] \
  [--bpm 120] \
  [--beat-mode onsets|fixed] \
  [--beat-multiple 1] \
  [--size 1080x1920] \
  [--render-scale 2]
```

- `--photos`: numbered images (`1.jpg`, `2.jpg`, ... or natural sort). 2–20 photos.
- `--size`: output resolution; default 1080x1920 (9:16 for reels).
- `--render-scale`: internal supersampling factor for nested composites (default 2).
- `--bpm` / `--beat-mode`: `onsets` detects real onsets from the audio with scipy; `fixed` uses BPM.
- `--regions`: optional JSON of explicit window quadrilaterals per photo (see below). Auto-detect is the fallback and is unreliable — for real footage prefer explicit regions.

Two styles:

- `--style card` (default choice for most footage): a small white-bordered photo card
  with a drop shadow floats over the current photo and zooms until it fills the frame.
  This matches the common "photo in pictures" reel template. No regions needed.
- `--style window`: the next photo is perspective-warped into a real screen, lens, mirror,
  door or railing in the current photo, then zoomed. Needs `regions.json` for good results.

## regions.json format

Per photo index (1-based), a quadrilateral in pixel coordinates of that photo, ordered
top-left, top-right, bottom-right, bottom-left. `null` means "auto-detect".

```json
{
  "1": [[420, 210], [880, 205], [890, 640], [410, 650]],
  "2": null,
  "3": [[100, 120], [1500, 120], [1500, 980], [100, 980]]
}
```

Produce regions by inspecting each photo (`view_image`) and reading off the corner pixels
of the screen/lens/mirror. This is the difference between a good edit and mush.

## Pipeline

1. `scripts/screenhop.py` loads and orders photos, detects or accepts a window quad per photo.
2. Nests bottom-up: photo N into N-1's window, that composite into N-2's window, and so on,
   rendered at `size * render_scale`.
3. Per segment, renders an eased zoom from full frame to the window bbox, which lands exactly
   on the next composite — a seamless handoff.
4. Encodes PNG frames with ffmpeg (libx264, yuv420p) and muxes the music track.

## Troubleshooting

- **Nested images look blurry**: raise `--render-scale` (3–4 for 9:16 output).
- **Windows land in the wrong place**: auto-detect failed — supply `regions.json`.
- **No music**: the video renders silent; segment length falls back to a fixed 1.2s.
- **ffmpeg not found**: use the absolute path `ffmpeg`.

## Limits

Auto-detection is a heuristic, not vision. It finds high-contrast bright quadrilaterals and
will miss dark lenses or busy scenes. Explicit `regions.json` is the reliable path.
