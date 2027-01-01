"""
build_overview_map.py
Renders a Google-Maps-style country-scale overview map for a TestedRoutes guide.

Usage:  python build_overview_map.py <guide-dir>

Reads <guide-dir>/meta.yaml for bbox + cities + waypoints + gateway.
Writes <guide-dir>/generated/overview-map.png.

Basemap: OpenStreetMap standard tiles. Free, commercial-print friendly with
attribution. For higher-volume production switch to a paid provider (Mapbox,
MapTiler) or self-hosted tile server. Tiles are cached to map-tools/data/
on first download, so re-runs are instant.
"""
import argparse
import math
import os
import sys
import time
import urllib.request
from io import BytesIO

import yaml
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
TILES_DIR = os.path.join(HERE, 'data', 'osm-tiles')
USER_AGENT = 'TestedRoutes-GuideMapBuilder/1.0 (+https://testedroutes.com)'

# colours (RGBA)
CITY_FILL    = (60, 60, 60, 255)
HIKE_FILL    = (184, 92, 42, 255)        # terracotta
WHITE        = (255, 255, 255, 255)
ROUTE_COLOR  = (184, 92, 42, 255)
GATEWAY_COL  = (184, 92, 42, 200)
LABEL_BG     = (255, 255, 255, 235)
LABEL_TEXT   = (31, 41, 55, 255)
ATTRIB_BG    = (255, 255, 255, 210)
ATTRIB_TEXT  = (60, 60, 60, 255)

def lng_to_tile_x(lng, z):
    return (lng + 180) / 360 * (2 ** z)

def lat_to_tile_y(lat, z):
    rad = math.radians(lat)
    return (1 - math.log(math.tan(rad) + 1 / math.cos(rad)) / math.pi) / 2 * (2 ** z)

def fetch_tile(z, x, y):
    cache = os.path.join(TILES_DIR, str(z), str(x), f'{y}.png')
    if os.path.exists(cache) and os.path.getsize(cache) > 100:
        return Image.open(cache).convert('RGBA')
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    url = f'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = r.read()
            with open(cache, 'wb') as f:
                f.write(data)
            time.sleep(0.3)
            return Image.open(BytesIO(data)).convert('RGBA')
        except Exception as e:
            print(f'  retry {attempt+1} for {url}: {e}')
            time.sleep(2)
    raise RuntimeError(f'Failed to fetch {url}')

def load_meta(guide_dir):
    path = os.path.join(guide_dir, 'meta.yaml')
    if not os.path.exists(path):
        sys.exit(f'meta.yaml not found at {path}')
    with open(path, encoding='utf-8') as f:
        return yaml.safe_load(f)

def font_or_default(path, size):
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()

def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('guide_dir', help='Path to guide folder containing meta.yaml')
    args = ap.parse_args()

    guide_dir = os.path.abspath(args.guide_dir)
    meta = load_meta(guide_dir)
    bbox = meta['overview']['bbox']
    zoom = meta['overview'].get('zoom', 9)
    cities = meta['overview']['cities']
    gateway = meta.get('gateway', [])
    all_waypoints = meta['hike_waypoints']

    # Country-scale overview keeps marker density low - only waypoints
    # explicitly flagged show_on_overview: true appear here. The hike-level
    # map (build_hike_map.py) shows them all.
    waypoints = [w for w in all_waypoints if w.get('show_on_overview')]
    if not waypoints:
        # Backwards compat: if nothing flagged, show all (caller hasn't migrated).
        waypoints = all_waypoints

    hike_markers = [*gateway, *waypoints]
    route = [(w['lng'], w['lat']) for w in waypoints]
    gateway_leader = (
        [(gateway[0]['lng'], gateway[0]['lat']), (waypoints[0]['lng'], waypoints[0]['lat'])]
        if gateway else []
    )

    out_dir = os.path.join(guide_dir, 'generated')
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, 'overview-map.png')

    # ---- tile composite ----
    tx_min = math.floor(lng_to_tile_x(bbox['west'],  zoom))
    tx_max = math.floor(lng_to_tile_x(bbox['east'],  zoom))
    ty_min = math.floor(lat_to_tile_y(bbox['north'], zoom))
    ty_max = math.floor(lat_to_tile_y(bbox['south'], zoom))
    nx, ny = tx_max - tx_min + 1, ty_max - ty_min + 1
    print(f'Tile grid: {nx} x {ny} = {nx*ny} tiles at z={zoom}')

    composite = Image.new('RGBA', (nx * 256, ny * 256), WHITE)
    for ix, tx in enumerate(range(tx_min, tx_max + 1)):
        for iy, ty in enumerate(range(ty_min, ty_max + 1)):
            print(f'  tile {ix*ny+iy+1}/{nx*ny}: z{zoom}/{tx}/{ty}')
            composite.paste(fetch_tile(zoom, tx, ty), (ix * 256, iy * 256))

    crop_l = (lng_to_tile_x(bbox['west'],  zoom) - tx_min) * 256
    crop_r = (lng_to_tile_x(bbox['east'],  zoom) - tx_min) * 256
    crop_t = (lat_to_tile_y(bbox['north'], zoom) - ty_min) * 256
    crop_b = (lat_to_tile_y(bbox['south'], zoom) - ty_min) * 256
    composite = composite.crop((int(crop_l), int(crop_t), int(crop_r), int(crop_b)))
    W, H = composite.size
    print(f'Composite cropped to {W} x {H}')

    def project(lng, lat):
        tx = lng_to_tile_x(lng, zoom)
        ty = lat_to_tile_y(lat, zoom)
        return ((tx - tx_min) * 256 - crop_l, (ty - ty_min) * 256 - crop_t)

    draw = ImageDraw.Draw(composite, 'RGBA')

    f_city = font_or_default(r'C:\Windows\Fonts\arialbd.ttf', 26)
    f_hike = font_or_default(r'C:\Windows\Fonts\arialbd.ttf', 24)
    f_attr = font_or_default(r'C:\Windows\Fonts\arial.ttf', 15)

    def draw_dashed(points, color, width, dash=14, gap=8):
        for i in range(len(points) - 1):
            x1, y1 = points[i]
            x2, y2 = points[i + 1]
            seg = math.hypot(x2 - x1, y2 - y1)
            if seg == 0: continue
            dx, dy = (x2 - x1) / seg, (y2 - y1) / seg
            d = 0.0
            while d < seg:
                d2 = min(d + dash, seg)
                draw.line([(x1 + dx*d, y1 + dy*d), (x1 + dx*d2, y1 + dy*d2)],
                          fill=color, width=width)
                d = d2 + gap

    if gateway_leader:
        draw_dashed([project(*p) for p in gateway_leader], GATEWAY_COL, 4, dash=8, gap=6)
    draw_dashed([project(*p) for p in route], ROUTE_COLOR, 7, dash=18, gap=10)

    def draw_marker(x, y, fill, r):
        draw.ellipse([x - r - 3, y - r - 3, x + r + 3, y + r + 3], fill=WHITE)
        draw.ellipse([x - r, y - r, x + r, y + r], fill=fill)

    def draw_label(x, y, text, fnt, pos, marker_r):
        b = draw.textbbox((0, 0), text, font=fnt)
        tw, th = b[2] - b[0], b[3] - b[1]
        pad = 7
        gap_px = marker_r + 8
        if   pos == 'ne': lx, ly = x + gap_px,              y - th - pad*2 - 4
        elif pos == 'nw': lx, ly = x - tw - pad*2 - gap_px, y - th - pad*2 - 4
        elif pos == 'sw': lx, ly = x - tw - pad*2 - gap_px, y + 4
        elif pos == 'se': lx, ly = x + gap_px,              y + 4
        else:             lx, ly = x + gap_px,              y - th/2 - pad
        draw.rounded_rectangle([lx, ly, lx + tw + pad*2, ly + th + pad*2],
                               radius=5, fill=LABEL_BG)
        draw.text((lx + pad, ly + pad - b[1]), text, font=fnt, fill=LABEL_TEXT)

    for c in cities:
        x, y = project(c['lng'], c['lat'])
        draw_marker(x, y, CITY_FILL, 11)
        draw_label(x, y, c['name'], f_city, c.get('label_pos', 'ne'), 11)

    for h in hike_markers:
        x, y = project(h['lng'], h['lat'])
        draw_marker(x, y, HIKE_FILL, 13)
        draw_label(x, y, h['name'], f_hike, h.get('label_pos', 'ne'), 13)

    attrib = '(c) OpenStreetMap contributors'
    ab = draw.textbbox((0, 0), attrib, font=f_attr)
    aw, ah = ab[2] - ab[0], ab[3] - ab[1]
    pad = 7
    ax, ay = W - aw - pad*2 - 10, H - ah - pad*2 - 10
    draw.rectangle([ax, ay, ax + aw + pad*2, ay + ah + pad*2], fill=ATTRIB_BG)
    draw.text((ax + pad, ay + pad - ab[1]), attrib, font=f_attr, fill=ATTRIB_TEXT)

    composite.convert('RGB').save(out_path, 'PNG', optimize=True)
    print(f'Wrote {out_path} ({W}x{H})')

if __name__ == '__main__':
    main()
