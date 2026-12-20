"""
media_index.py - Phase 1 of the TestedRoutes media-selection pipeline.

Usage:  python media_index.py <source-dir> <work-dir>

Scans <source-dir> READ-ONLY (photos + videos), writes <work-dir>/media-index.csv:
    id, filename, type, datetime, width, height, orientation, duration_s,
    sharpness, burst

- orientation: H / V / S(quare-ish), computed AFTER EXIF rotation.
- sharpness: mean edge energy (PIL FIND_EDGES) on a downscaled grayscale -
  only meaningful relative to the batch; the bottom decile gets flagged on
  the contact sheets.
- burst: photos whose EXIF timestamps sit within 3 s of the previous one
  share a burst id - the shortlist picks at most one per burst per pool.
- videos: dimensions/rotation/duration via ffprobe. Their `datetime` is LOCAL,
  like the photos' EXIF - ffprobe reports MP4 `creation_time` in UTC, so it is
  converted here. Until 2026-09-11 it was written raw, which put photos and
  videos on different clocks in the same CSV and silently mis-slotted every
  evening clip into the next day for any time-windowed pool.

The source directory is never written to. See
TR - Documents/4. Guides/TestedRoutes_media-selection_v1.md
"""
import csv
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta

from PIL import Image, ImageFilter, ImageOps, ImageStat

PHOTO_EXT = {".jpg", ".jpeg", ".png", ".heic"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".avi"}
BURST_GAP_S = 3.0


def exif_dt(im, path):
    try:
        raw = im.getexif().get(36867) or im.getexif().get(306)
        if raw:
            return datetime.strptime(str(raw).strip(), "%Y:%m:%d %H:%M:%S")
    except Exception:
        pass
    return datetime.fromtimestamp(os.path.getmtime(path))


def sharpness(im):
    g = im.convert("L")
    g.thumbnail((600, 600))
    return round(ImageStat.Stat(g.filter(ImageFilter.FIND_EDGES)).mean[0], 2)


def ffprobe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json",
         "-show_streams", "-show_format", path],
        capture_output=True, text=True).stdout
    meta = json.loads(out or "{}")
    v = next((s for s in meta.get("streams", []) if s.get("codec_type") == "video"), {})
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = abs(int(sd["rotation"]))
    if rot in (90, 270):
        w, h = h, w
    dur = float(meta.get("format", {}).get("duration", 0) or 0)
    tags = meta.get("format", {}).get("tags", {}) or {}
    dt = tags.get("creation_time", "")[:19].replace("T", " ")
    return w, h, dur, dt


CAM_NAME_DT = re.compile(r"(?<!\d)(20\d{6})[_-]?(\d{6})(?!\d)")


def name_dt(path):
    """Local capture time parsed out of a camera filename (20191230_193048.mp4).

    Cameras write these in the phone's own local time, which is the same clock
    EXIF uses for photos. Returns None for names that carry no timestamp - GoPro
    (GOPR4451.MP4) and anything renamed by hand.
    """
    m = CAM_NAME_DT.search(os.path.basename(path))
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    except ValueError:
        return None


def utc_offset_hours(pairs):
    """Median (creation_time - filename time) across clips that carry both.

    MP4 `creation_time` is UTC by specification; EXIF DateTimeOriginal is local.
    Indexing both raw put photos and videos on different clocks in the same CSV,
    so an evening clip sorted into the NEXT day and every time-windowed pool
    drew the wrong videos. Measured on the Central America load (2026-09-11):
    Panama +5 h, Nicaragua and Costa Rica +6 h, photos 0 - i.e. exactly the
    civil offset of each country, on ~320 clips.

    The offset is derived from the files rather than configured, because the
    right value is the offset where the TRIP was, not where this machine is, and
    a trip can cross zones. Clips whose names carry no timestamp inherit the
    median, which is the best available guess and is at least consistent with
    their neighbours.
    """
    deltas = sorted(round((c - n).total_seconds() / 3600) for c, n in pairs)
    if not deltas:
        return 0
    return deltas[len(deltas) // 2]


def orient(w, h):
    if not w or not h:
        return "?"
    r = w / h
    return "H" if r > 1.05 else ("V" if r < 0.95 else "S")


def main():
    src, work = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    os.makedirs(work, exist_ok=True)
    photos, videos = [], []
    for root, _, files in os.walk(src):
        for f in sorted(files):
            ext = os.path.splitext(f)[1].lower()
            p = os.path.join(root, f)
            if ext in PHOTO_EXT:
                photos.append(p)
            elif ext in VIDEO_EXT:
                videos.append(p)

    rows = []
    tmp = []
    for p in photos:
        try:
            with Image.open(p) as im:
                im2 = ImageOps.exif_transpose(im)
                w, h = im2.size
                dt = exif_dt(im, p)
                sh = sharpness(im2)
        except Exception as e:
            print(f"  ! unreadable photo {p}: {e}")
            continue
        tmp.append((dt, p, w, h, sh))
    tmp.sort()
    burst_id, last_dt = 0, None
    for i, (dt, p, w, h, sh) in enumerate(tmp, 1):
        if last_dt is None or (dt - last_dt).total_seconds() > BURST_GAP_S:
            burst_id += 1
        last_dt = dt
        rows.append({
            "id": f"P{i:03d}", "filename": os.path.relpath(p, src), "type": "photo",
            "datetime": dt.strftime("%Y-%m-%d %H:%M:%S"), "width": w, "height": h,
            "orientation": orient(w, h), "duration_s": "", "sharpness": sh,
            "burst": f"B{burst_id:03d}",
        })

    # Two passes: probe everything, work out the trip's UTC offset from the
    # clips that carry a local time in their filename, then apply it to the
    # creation_time of every clip so videos share the photos' clock.
    probed, pairs = [], []
    for p in videos:
        try:
            w, h, dur, dt = ffprobe(p)
        except Exception as e:
            print(f"  ! unreadable video {p}: {e}")
            continue
        cdt = None
        if dt:
            try:
                cdt = datetime.strptime(dt[:19], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                cdt = None
        ndt = name_dt(p)
        if cdt and ndt:
            pairs.append((cdt, ndt))
        probed.append((p, w, h, dur, cdt, ndt))

    off = utc_offset_hours(pairs)
    if off:
        print(f"  video clock: creation_time runs UTC{off:+d}h against the "
              f"filenames; shifting {len(probed)} clips onto local time "
              f"(from {len(pairs)} clips carrying both)")

    vtmp = []
    for p, w, h, dur, cdt, ndt in probed:
        # The filename is the camera's own local time - trust it first. Fall
        # back to creation_time corrected by the measured offset.
        local = ndt or (cdt - timedelta(hours=off) if cdt else None)
        vtmp.append((local.strftime("%Y-%m-%d %H:%M:%S") if local else "9999",
                     p, w, h, dur))
    vtmp.sort()
    for i, (dt, p, w, h, dur) in enumerate(vtmp, 1):
        rows.append({
            "id": f"V{i:03d}", "filename": os.path.relpath(p, src), "type": "video",
            "datetime": dt, "width": w, "height": h,
            "orientation": orient(w, h), "duration_s": round(dur, 1),
            "sharpness": "", "burst": "",
        })

    out = os.path.join(work, "media-index.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        wtr = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        wtr.writeheader()
        wtr.writerows(rows)
    nP = sum(1 for r in rows if r["type"] == "photo")
    nV = len(rows) - nP
    nVert = sum(1 for r in rows if r["orientation"] == "V")
    print(f"indexed {nP} photos + {nV} videos -> {out}")
    print(f"vertical assets: {nVert} · burst groups: {burst_id}")
    with open(os.path.join(work, "source-dir.txt"), "w", encoding="utf-8") as f:
        f.write(src)


if __name__ == "__main__":
    main()
