"""
inspect_template.py - Dump the structure of a PPTX so we can wire tokens.

Usage:  python inspect_template.py <path-to-template.pptx> [--out <report.txt>]

For each slide:
  - slide layout name (if any)
  - every shape: index, type, name, dimensions, and a snippet of text (if any)

This is the diagnostic step before adding {{tokens}} or naming image shapes.
"""
import argparse
import io
import sys

from pptx import Presentation
from pptx.util import Emu


def emu_to_in(emu):
    return round(Emu(emu).inches, 2) if emu is not None else None

def snippet(text, n=80):
    if not text:
        return ''
    t = text.replace('\n', ' / ').strip()
    return t if len(t) <= n else t[:n - 1] + '…'

def shape_kind(shape):
    try:
        st = shape.shape_type
        return str(st).split('.')[-1] if st is not None else 'UNKNOWN'
    except Exception:
        return 'UNKNOWN'

def shape_text(shape):
    if shape.has_text_frame:
        return ' / '.join(p.text for p in shape.text_frame.paragraphs if p.text)
    return ''

def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('pptx_path')
    ap.add_argument('--out', help='Write to file (UTF-8) instead of stdout')
    args = ap.parse_args()

    buf = io.StringIO()
    def w(line=''):
        buf.write(line + '\n')

    prs = Presentation(args.pptx_path)
    w(f'File: {args.pptx_path}')
    w(f'Slide size: {emu_to_in(prs.slide_width)} x {emu_to_in(prs.slide_height)} in')
    w(f'Slide count: {len(prs.slides)}')
    w(f'Layouts available in masters: {[l.name for l in prs.slide_layouts]}')
    w()

    for i, slide in enumerate(prs.slides, start=1):
        layout = slide.slide_layout.name if slide.slide_layout is not None else '(none)'
        w(f'=== Slide {i}  [layout: {layout}] ===')
        for j, shape in enumerate(slide.shapes):
            name = shape.name
            kind = shape_kind(shape)
            x = emu_to_in(shape.left)
            y = emu_to_in(shape.top)
            wd = emu_to_in(shape.width)
            h = emu_to_in(shape.height)
            is_ph = shape.is_placeholder
            ph_info = ''
            if is_ph:
                try:
                    ph_info = f' PH[idx={shape.placeholder_format.idx}, type={shape.placeholder_format.type}]'
                except Exception:
                    ph_info = ' PH[?]'
            txt = snippet(shape_text(shape))
            txt_disp = f'  text="{txt}"' if txt else ''
            w(f'  [{j:2d}] {kind:18s} name={name!r:30s} pos=({x},{y}) size=({wd},{h}){ph_info}{txt_disp}')
        w()

    out = buf.getvalue()
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            f.write(out)
        print(f'Wrote {args.out}  ({len(out):,} chars)')
    else:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stdout.write(out)

if __name__ == '__main__':
    main()
