"""
build_qr_codes.py - Generate QR codes for guide reservation tables.

Usage:  python build_qr_codes.py <guide-dir>

Reads <guide-dir>/meta.yaml (reservations.trip_specific + reservations.travel_essentials).
For each row, generates one PNG QR + a preview sheet showing all six together.

QRs encode  https://testedroutes.com/go/<short_alias>  - the /go/<slug>
redirector handles UTM tagging and the eventual affiliate-link upgrade via
Sanity. The aliases must also be registered in app/go/[slug]/route.js
CURATED dict (or the affiliateLink Sanity collection - that lookup wins).

Output: the country-level pool <country>/qr/ when the guide sits in a
<country>/guides/<sku>/ tree, otherwise <guide-dir>/generated/qr/.

Why the pool: go-slugs are country-scoped (iceland-<pinid>), so one pin
reprinted across six guides is one slug, one destination and therefore one
QR image. Writing per guide would fork identical PNGs that then drift apart
when a destination is re-pointed. Override with --qr-dir.
"""
import argparse
import os
import re
import sys

import yaml
import qrcode
from PIL import Image, ImageDraw, ImageFont

REDIRECT_ORIGIN = 'https://testedroutes.com'

# Dark navy on white - max contrast, scans reliably on older phone cameras.
QR_FILL = '#1F2937'
QR_BG   = '#FFFFFF'
QR_BOX_SIZE = 20
QR_BORDER   = 2

ALIAS_RE = re.compile(r'^[a-z0-9][a-z0-9-]*$')

def resolve_qr_dir(guide_dir, override=None):
    """Country-level pool if this guide lives under <country>/guides/<sku>/.

    Layout since the Iceland multi-guide split:
        content/countries/<country>/guides/<sku>/   <- guide package
        content/countries/<country>/qr/             <- shared QR pool

    A guide folder that is not inside a .../guides/<sku>/ tree (the older
    single-guide countries) keeps writing to its own generated/qr.
    """
    if override:
        return os.path.abspath(override)
    parent = os.path.dirname(guide_dir)                 # .../<country>/guides
    if os.path.basename(parent).lower() == 'guides':
        return os.path.join(os.path.dirname(parent), 'qr')
    return os.path.join(guide_dir, 'generated', 'qr')


def load_meta(guide_dir):
    path = os.path.join(guide_dir, 'meta.yaml')
    if not os.path.exists(path):
        sys.exit(f'meta.yaml not found at {path}')
    with open(path, encoding='utf-8') as f:
        return yaml.safe_load(f)

def make_qr(url, out_path):
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=QR_BOX_SIZE,
        border=QR_BORDER,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color=QR_FILL, back_color=QR_BG)
    img.save(out_path, 'PNG', optimize=True)
    return img.size

def font_or_default(path, size):
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()

def make_preview_sheet(rows, qr_dir, out_path, title):
    cols = 3
    rows_n = (len(rows) + cols - 1) // cols
    cell_w, cell_h = 480, 560
    pad = 36
    header_h = 90
    W = cols * cell_w + pad * 2
    H = rows_n * cell_h + pad * 2 + header_h
    sheet = Image.new('RGB', (W, H), '#F4EDDD')
    draw = ImageDraw.Draw(sheet)

    f_title = font_or_default(r'C:\Windows\Fonts\arialbd.ttf', 32)
    f_sub   = font_or_default(r'C:\Windows\Fonts\arial.ttf', 16)
    f_label = font_or_default(r'C:\Windows\Fonts\arialbd.ttf', 22)
    f_url   = font_or_default(r'C:\Windows\Fonts\arial.ttf', 13)

    draw.text((pad, pad), f'QR PREVIEW - {title}', font=f_title, fill='#1F2937')
    draw.text((pad, pad + 42),
              'Scan each one with your phone before placing in the guide.',
              font=f_sub, fill='#6B6B6B')

    for i, row in enumerate(rows):
        col = i % cols
        r = i // cols
        x = pad + col * cell_w
        y = pad + header_h + r * cell_h

        qr_img = Image.open(os.path.join(qr_dir, f'{row["alias"]}.png'))
        qr_img.thumbnail((380, 380))
        qr_x = x + (cell_w - qr_img.width) // 2
        sheet.paste(qr_img, (qr_x, y))

        draw.text((x + 20, y + 410), row['provider'], font=f_label, fill='#1F2937')
        draw.text((x + 20, y + 444), row['url'], font=f_url, fill='#1F2937')
        if row.get('base'):
            dest = row['base'] if len(row['base']) <= 60 else row['base'][:57] + '...'
            draw.text((x + 20, y + 466), f'-> {dest}', font=f_url, fill='#8B7B5F')

    sheet.save(out_path, 'PNG', optimize=True)

def collect_reservations(meta):
    """Flatten every group under reservations.

    trip_specific and travel_essentials come first and in that order, because
    that is the order the preview sheet has always printed them in and the
    order the deck's QR pages follow. Any other group the guide defines
    (stay, eat, guided_alternative ...) follows in yaml order. Guides that
    only carry the two original groups are unaffected. Added 2026-08-13 for
    the Kuwait build, whose hotels and restaurants each need their own QR.
    """
    out = []
    res = meta.get('reservations') or {}
    named = ('trip_specific', 'travel_essentials')
    for group in named + tuple(g for g in res if g not in named):
        for row in res.get(group) or []:
            out.append({**row, '_group': group})
    return out

def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('guide_dir', help='Path to guide folder containing meta.yaml')
    ap.add_argument('--qr-dir', dest='qr_dir', default=None,
                    help='Write QRs here instead of the resolved default '
                         '(country pool for <country>/guides/<sku>/ layouts)')
    args = ap.parse_args()

    guide_dir = os.path.abspath(args.guide_dir)
    meta = load_meta(guide_dir)
    title = meta.get('title') or meta.get('slug', '')

    rows = collect_reservations(meta)
    if not rows:
        sys.exit('No reservations found in meta.yaml under reservations.{trip_specific,travel_essentials}')

    qr_dir = resolve_qr_dir(guide_dir, args.qr_dir)
    os.makedirs(qr_dir, exist_ok=True)

    print(f'Guide      : {meta.get("slug")}  ({title})')
    print(f'Output dir : {qr_dir}')
    print(f'Rows       : {len(rows)}\n')

    enriched = []
    seen = set()
    for row in rows:
        provider = (row.get('provider') or '').strip()
        alias = (row.get('alias') or '').strip().lower()
        base = (row.get('url') or '').strip()
        if not provider or not alias:
            print(f'  SKIP {provider!r}: missing provider or alias')
            continue
        if not ALIAS_RE.match(alias):
            print(f'  SKIP {provider}: invalid alias {alias!r} (lowercase, digits, hyphens only)')
            continue
        if alias in seen:
            print(f'  SKIP {provider}: duplicate alias {alias!r}')
            continue
        seen.add(alias)
        url = f'{REDIRECT_ORIGIN}/go/{alias}'
        out_path = os.path.join(qr_dir, f'{alias}.png')
        w, h = make_qr(url, out_path)
        print(f'  [{row["_group"][:5]:5s}] {provider:32s} -> /go/{alias}  ({w}x{h})')
        enriched.append({'provider': provider, 'alias': alias, 'url': url, 'base': base})

    preview_path = os.path.join(qr_dir, '_preview.png')
    make_preview_sheet(enriched, qr_dir, preview_path, title)
    print(f'\nPreview sheet: {preview_path}')
    print(f'Done. {len(enriched)} QR codes ready.')

if __name__ == '__main__':
    main()
