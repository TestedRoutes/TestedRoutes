"""
media_sheets.py - Phase 2 of the TestedRoutes media-selection pipeline.

Usage:  python media_sheets.py <work-dir>

Reads <work-dir>/media-index.csv (+ source-dir.txt from phase 1) and writes:
    <work-dir>/sheets/photos-NN.jpg     ~20 photos per sheet
    <work-dir>/sheets/videos-NN.jpg     filmstrips: 4 frames + duration/clip

Every tile is labelled  id · orientation · burst  and low-sharpness photos
(bottom decile of the batch) get a SOFT? flag. These sheets are the only
thing the shortlisting model reads - keep them legible, not pretty.

Source dir is read-only. Video frames are pulled with ffmpeg at 15/40/65/90%
of each clip's duration into a temp cache under <work-dir>/.frames/.
"""
import csv
import os
import subprocess
import sys

from PIL import Image, ImageDraw, ImageOps

TILE_W = 460          # photo tile width
PER_PHOTO_SHEET = 20
CLIPS_PER_SHEET = 8
FRAMES_PER_CLIP = 4
LABEL_H = 26


def load(work):
    with open(os.path.join(work, "media-index.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    src = open(os.path.join(work, "source-dir.txt"), encoding="utf-8").read().strip()
    return rows, src


def thumb(path, box_w):
    with Image.open(path) as im:
        im.draft("RGB", (box_w * 2, box_w * 2))
        im = ImageOps.exif_transpose(im)
        im.thumbnail((box_w, box_w))
        return im.convert("RGB")


def label(draw, x, y, text, warn=False):
    draw.rectangle([x, y, x + TILE_W, y + LABEL_H], fill=(20, 20, 20))
    draw.text((x + 6, y + 5), text, fill=(255, 120, 120) if warn else (255, 255, 255))


def photo_sheets(rows, src, outdir):
    photos = [r for r in rows if r["type"] == "photo"]
    sharp = sorted(float(r["sharpness"]) for r in photos if r["sharpness"])
    cut = sharp[max(0, len(sharp) // 10 - 1)] if sharp else 0
    cols = 4
    n_sheet = 0
    for start in range(0, len(photos), PER_PHOTO_SHEET):
        batch = photos[start:start + PER_PHOTO_SHEET]
        n_sheet += 1
        rows_n = (len(batch) + cols - 1) // cols
        tile_h = TILE_W + LABEL_H + 8
        sheet = Image.new("RGB", (cols * (TILE_W + 8) + 8, rows_n * tile_h + 8), (60, 60, 60))
        d = ImageDraw.Draw(sheet)
        for i, r in enumerate(batch):
            x = 8 + (i % cols) * (TILE_W + 8)
            y = 8 + (i // cols) * tile_h
            im = thumb(os.path.join(src, r["filename"]), TILE_W)
            sheet.paste(im, (x + (TILE_W - im.width) // 2, y + LABEL_H + (TILE_W - im.height) // 2))
            soft = r["sharpness"] and float(r["sharpness"]) <= cut
            label(d, x, y, f'{r["id"]} · {r["orientation"]} · {r["burst"]}'
                  + (" · SOFT?" if soft else ""), warn=bool(soft))
        p = os.path.join(outdir, f"photos-{n_sheet:02d}.jpg")
        sheet.save(p, quality=80)
    return n_sheet


def grab_frame(path, t, out):
    if not os.path.exists(out):
        subprocess.run(["ffmpeg", "-v", "quiet", "-ss", f"{t:.1f}", "-i", path,
                        "-frames:v", "1", "-q:v", "5", "-y", out], check=False)


def video_sheets(rows, src, outdir, work):
    vids = [r for r in rows if r["type"] == "video"]
    cache = os.path.join(work, ".frames")
    os.makedirs(cache, exist_ok=True)
    fw = 300
    n_sheet = 0
    for start in range(0, len(vids), CLIPS_PER_SHEET):
        batch = vids[start:start + CLIPS_PER_SHEET]
        n_sheet += 1
        row_h = fw + LABEL_H + 8
        sheet = Image.new("RGB", (FRAMES_PER_CLIP * (fw + 8) + 8, len(batch) * row_h + 8), (60, 60, 60))
        d = ImageDraw.Draw(sheet)
        for i, r in enumerate(batch):
            y = 8 + i * row_h
            dur = float(r["duration_s"] or 0)
            src_path = os.path.join(src, r["filename"])
            d.rectangle([8, y, FRAMES_PER_CLIP * (fw + 8), y + LABEL_H], fill=(20, 20, 20))
            d.text((14, y + 5), f'{r["id"]} · {r["orientation"]} · {dur:.0f}s · {r["width"]}x{r["height"]}',
                   fill=(255, 255, 255))
            for j, frac in enumerate((0.15, 0.40, 0.65, 0.90)[:FRAMES_PER_CLIP]):
                fp = os.path.join(cache, f'{r["id"]}-{j}.jpg')
                grab_frame(src_path, max(0.0, dur * frac), fp)
                if os.path.exists(fp):
                    with Image.open(fp) as im:
                        im.thumbnail((fw, fw))
                        sheet.paste(im.convert("RGB"),
                                    (8 + j * (fw + 8), y + LABEL_H + (fw - im.height) // 2))
        p = os.path.join(outdir, f"videos-{n_sheet:02d}.jpg")
        sheet.save(p, quality=80)
    return n_sheet


def main():
    work = os.path.abspath(sys.argv[1])
    rows, src = load(work)
    outdir = os.path.join(work, "sheets")
    os.makedirs(outdir, exist_ok=True)
    np_ = photo_sheets(rows, src, outdir)
    print(f"photo sheets: {np_}")
    nv = video_sheets(rows, src, outdir, work)
    print(f"video sheets: {nv}")
    print("sheets ->", outdir)


if __name__ == "__main__":
    main()
