# screenhop

Photo-chain videos with beat-synced zoom match-cuts.

Give it a folder of photos and the transition is the effect: each picture is placed inside a screen, lens, mirror or window found in the previous photo, then the camera zooms into that window on the beat and hands off to the next composite. The result reads as one continuous dive rather than a slideshow.

```
photo A  ──zoom into the window found in A──▶  photo B (filling that window)
                                              └──zoom into the window found in B──▶ photo C …
```

## Why it works

A cross-fade between two unrelated photos looks like a mistake. A match-cut works because the eye follows a shape that already existed in the previous frame — the camera moves into something the composition was pointing at. Doing it on the beat is what makes it feel edited rather than generated.

## Usage

```bash
pip install -r requirements.txt      # numpy, Pillow; ffmpeg must be on PATH

python3 screenhop.py \
  --photos ./photos \
  --music track.mp3 \
  --bpm 120 \
  --out out.mp4
```

Options: `--regions regions.json` to pin windows manually instead of detecting them, `--style {window,card}`, `--fps`, `--size`, `--bpm`, `--hold`. Run `-h` for the full list.

`FFMPEG` / `FFPROBE` environment variables override binary discovery.

## How the window is found

Per photo, the script scores candidate regions by edge density and rectangularity (a screen has hard borders and a bright interior), then picks the one with the best aspect match to the next frame. `regions.json` is written next to the output so you can inspect and correct a bad pick without re-running detection.

## Requirements

- Python 3.10+
- numpy, Pillow
- ffmpeg with libx264

## Status

Works end to end, but window detection is heuristic: busy photos (foliage, crowds) can defeat it. Pinning `--region` is the reliable escape hatch. PRs that improve detection scoring are welcome — see `CONTRIBUTING` in the profile-level guidance or open an issue with the photo that failed.

## Licence

MIT — see `LICENSE`.
