"""
build_hike_map.py
Renders a trail-level topographic map for a TestedRoutes guide.

Usage:  python build_hike_map.py <guide-dir>

Reads <guide-dir>/meta.yaml for hike_map.bbox + hike_map.zoom + hike_waypoints
+ peaks (+ optional gateway). Stitches tiles from the configured tileset
(default OpenTopoMap), overlays the trail route + waypoint markers + peak
markers, writes <guide-dir>/generated/hike-map.png.

OpenTopoMap (CC-BY-SA): contour lines + relief shading, ideal for hiking
context. Attribution required and embedded in the rendered image.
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
USER_AGENT = 'TestedRoutes-GuideMapBuilder/1.0 (+https://testedroutes.com)'

TILESETS = {
    'opentopomap': {
        'url': 'https://a.tile.opentopomap.org/{z}/{x}/{y}.png',
        'attribution': '(c) OpenStreetMap, SRTM | (c) OpenTopoMap (CC-BY-SA)',
        'cache_dir': 'opentopomap-tiles',
        'min_delay': 0.5,
    },
    'osm': {
        'url': 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
        'attribution': '(c) OpenStreetMap contributors',
        'cache_dir': 'osm-tiles',
        'min_delay': 0.3,
    },
}

# Colours (RGBA)
WHITE         = (255, 255, 255, 255)
HIKE_FILL     = (184, 92, 42, 255)        # terracotta - waypoints
GATEWAY_FILL  = (107, 107, 107, 255)      # neutral grey - gateway town
PEAK_FILL     = (74, 84, 100, 255)        # muted slate - peaks
ROUTE_COLOR   = (184, 92, 42, 255)
GATEWAY_LEAD  = (107, 107, 107, 200)
LABEL_BG      = (255, 255, 255, 235)
LABEL_TEXT    = (31, 41, 55, 255)
PEAK_LABEL_BG = (255, 255, 255, 220)
PEAK_LABEL_TX = (52, 60, 75, 255)
ATTRIB_BG     = (255, 255, 255, 215)
ATTRIB_TEXT   = (60, 60, 60, 255)

def lng_to_tile_x(lng, z):
    return (lng + 180) / 360 * (2 ** z)

def lat_to_tile_y(lat, z):
    rad = math.radians(lat)
    return (1 - math.log(math.tan(rad) + 1 / math.cos(rad)) / math.pi) / 2 * (2 ** z)

def fetch_tile(z, x, y, ts):
    cache = os.path.join(HERE, 'data', ts['cache_dir'], str(z), str(x), f'{y}.png')
    if os.path.exists(cache) and os.path.getsize(cache) > 100:
        return Image.open(cache).convert('RGBA')
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    url = ts['url'].format(z=z, x=x, y=y)
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = r.read()
            with open(cache, 'wb') as f:
                f.write(data)
            time.sleep(ts['min_delay'])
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

    if 'hike_map' not in meta:
        sys.exit("meta.yaml has no 'hike_map' section. Add bbox + zoom + tileset.")
    hm = meta['hike_map']
    bbox = hm['bbox']
    zoom = hm.get('zoom', 13)
    tileset_name = hm.get('tileset', 'opentopomap')
    if tileset_name not in TILESETS:
        sys.exit(f"Unknown tileset {tileset_name!r}. Choices: {list(TILESETS)}")
    ts = TILESETS[tileset_name]

    waypoints = meta.get('hike_waypoints') or []
    peaks = meta.get('peaks') or []
    gateway = meta.get('gateway') or []

    if not waypoints:
        sys.exit("No hike_waypoints in meta.yaml")

    out_dir = os.path.join(guide_dir, 'generated')
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, 'hike-map.png')

    # ---- tile composite ----
    tx_min = math.floor(lng_to_tile_x(bbox['west'],  zoom))
    tx_max = math.floor(lng_to_tile_x(bbox['east'],  zoom))
    ty_min = math.floor(lat_to_tile_y(bbox['north'], zoom))
    ty_max = math.floor(lat_to_tile_y(bbox['south'], zoom))
    nx, ny = tx_max - tx_min + 1, ty_max - ty_min + 1
    print(f'Tile grid: {nx} x {ny} = {nx*ny} tiles at z={zoom} from {tileset_name}')

    composite = Image.new('RGBA', (nx * 256, ny * 256), WHITE)
    for ix, tx in enumerate(range(tx_min, tx_max + 1)):
        for iy, ty in enumerate(range(ty_min, ty_max + 1)):
            n = ix*ny+iy+1
            print(f'  tile {n}/{nx*ny}: z{zoom}/{tx}/{ty}')
            composite.paste(fetch_tile(zoom, tx, ty, ts), (ix * 256, iy * 256))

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

    f_way     = font_or_default(r'C:\Windows\Fonts\arialbd.ttf', 24)
    f_peak    = font_or_default(r'C:\Windows\Fonts\arialbd.ttf', 16)
    f_peak_el = font_or_default(r'C:\Windows\Fonts\arial.ttf', 14)
    f_attr    = font_or_default(r'C:\Windows\Fonts\arial.ttf', 14)

    # ---- helpers ----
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

    def draw_circle_marker(x, y, fill, r):
        draw.ellipse([x - r - 3, y - r - 3, x + r + 3, y + r + 3], fill=WHITE)
        draw.ellipse([x - r, y - r, x + r, y + r], fill=fill)

    def draw_triangle_marker(x, y, fill, r):
        # White halo first
        halo = r + 3
        draw.polygon([(x, y - halo), (x + halo, y + halo*0.7), (x - halo, y + halo*0.7)],
                     fill=WHITE)
        draw.polygon([(x, y - r), (x + r, y + r*0.7), (x - r, y + r*0.7)], fill=fill)

    def draw_label_pill(x, y, text_lines, fnt, pos, marker_r,
                        bg=LABEL_BG, fg=LABEL_TEXT):
        # Multi-line label, rounded white background.
        sizes = [draw.textbbox((0, 0), line, font=fnt) for line in text_lines]
        widths = [b[2] - b[0] for b in sizes]
        line_h = max(b[3] - b[1] for b in sizes) + 2
        tw = max(widths)
        th = line_h * len(text_lines)
        pad = 6
        gap_px = marker_r + 8
        if   pos == 'ne': lx, ly = x + gap_px,              y - th - pad*2 - 4
        elif pos == 'nw': lx, ly = x - tw - pad*2 - gap_px, y - th - pad*2 - 4
        elif pos == 'sw': lx, ly = x - tw - pad*2 - gap_px, y + 4
        elif pos == 'se': lx, ly = x + gap_px,              y + 4
        else:             lx, ly = x + gap_px,              y - th/2 - pad
        draw.rounded_rectangle([lx, ly, lx + tw + pad*2, ly + th + pad*2],
                               radius=4, fill=bg)
        for i, line in enumerate(text_lines):
            draw.text((lx + pad, ly + pad + i*line_h - sizes[i][1]),
                      line, font=fnt, fill=fg)

    # ---- route line (under markers) ----
    route_pts = [project(w['lng'], w['lat']) for w in waypoints]
    draw_dashed(route_pts, ROUTE_COLOR, 6, dash=16, gap=10)

    # Gateway leader (gateway[0] -> waypoints[0])
    if gateway:
        gw_pts = [project(gateway[0]['lng'], gateway[0]['lat']),
                  project(waypoints[0]['lng'], waypoints[0]['lat'])]
        draw_dashed(gw_pts, GATEWAY_LEAD, 3, dash=6, gap=6)

    # ---- peaks (drawn before waypoints so waypoints sit on top) ----
    for p in peaks:
        x, y = project(p['lng'], p['lat'])
        draw_triangle_marker(x, y, PEAK_FILL, 8)
        elev = p.get('elevation_m')
        lines = [p['name']] if not elev else [p['name'], f"{elev:,} m"]
        draw_label_pill(x, y, lines, f_peak, p.get('label_pos', 'ne'), 8,
                        bg=PEAK_LABEL_BG, fg=PEAK_LABEL_TX)

    # ---- gateway markers ----
    for g in gateway:
        x, y = project(g['lng'], g['lat'])
        draw_circle_marker(x, y, GATEWAY_FILL, 9)
        draw_label_pill(x, y, [g['name']], f_way, g.get('label_pos', 'ne'), 9)

    # ---- waypoints ----
    for w in waypoints:
        x, y = project(w['lng'], w['lat'])
        draw_circle_marker(x, y, HIKE_FILL, 11)
        draw_label_pill(x, y, [w['name']], f_way, w.get('label_pos', 'ne'), 11)

    # ---- attribution ----
    attrib = ts['attribution']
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
