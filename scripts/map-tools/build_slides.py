"""
build_slides.py - Fill a PPTX template from meta.yaml using a shape-mapping.

Usage:
  python build_slides.py <guide-dir> --template <path.pptx> --mapping <path.yaml>

Reads <guide-dir>/meta.yaml, opens the template, replaces text and images by
shape name as specified in the mapping, writes <guide-dir>/generated/slides.pptx.

Pipeline (run in this order):
    1.  build_overview_map.py   <guide-dir>
    2.  build_hike_map.py       <guide-dir>
    3.  build_qr_codes.py       <guide-dir>
    4.  (AI fill day events/callouts/etc. into meta.yaml - separate tool)
    5.  build_slides.py         <guide-dir> --template ... --mapping ...

The template file is NEVER modified; output goes to <guide-dir>/generated/slides.pptx.
"""
import argparse
import io
import os
import re
import sys

import yaml
from pptx import Presentation
from pptx.util import Emu


TOKEN_RE = re.compile(r'\{([^{}|]+?)(?:\|(\w+))?\}')


# ---- meta.yaml IO ---------------------------------------------------------
def load_meta(guide_dir):
    path = os.path.join(guide_dir, 'meta.yaml')
    if not os.path.exists(path):
        sys.exit(f'meta.yaml not found at {path}')
    with open(path, encoding='utf-8') as f:
        return yaml.safe_load(f)

def load_mapping(path):
    with open(path, encoding='utf-8') as f:
        return yaml.safe_load(f)


# ---- Path resolution: {a.b[0].c} ------------------------------------------
PATH_SPLIT = re.compile(r'\.|\[(\d+)\]')

def lookup(ctx, path):
    """Walk dotted/indexed path through nested dict/list. Returns None if any
    step misses (so missing fields render as empty rather than crashing)."""
    parts = [p for p in PATH_SPLIT.split(path) if p is not None and p != '']
    cur = ctx
    for p in parts:
        if p.isdigit():
            try:
                cur = cur[int(p)]
            except (IndexError, TypeError):
                return None
        else:
            if not isinstance(cur, dict):
                return None
            cur = cur.get(p)
        if cur is None:
            return None
    return cur

FILTERS = {
    'upper': lambda s: s.upper(),
    'lower': lambda s: s.lower(),
    'title': lambda s: s.title(),
}

def render(template_str, ctx, missing_log):
    """Substitute every {path|filter} in template_str using ctx. Missing
    fields render as empty and get appended to missing_log."""
    if template_str is None:
        return ''
    if not isinstance(template_str, str):
        return str(template_str)

    def repl(m):
        path = m.group(1).strip()
        filt = m.group(2)
        val = lookup(ctx, path)
        if val is None:
            missing_log.append(path)
            return ''
        s = str(val)
        if filt:
            fn = FILTERS.get(filt)
            if fn is None:
                missing_log.append(f'(unknown filter |{filt})')
            else:
                s = fn(s)
        return s

    return TOKEN_RE.sub(repl, template_str)


# ---- Shape manipulation ---------------------------------------------------
def set_text_preserving_basic_format(shape, new_text):
    """Replace a text frame's content. Multi-line by \\n.

    Note: this preserves the first run's font/size/colour (because we mutate
    in-place) but drops any per-run formatting variation (bold/italic *inside*
    a paragraph). For our templates, run-level styling is set on the text box,
    not per-run, so this is fine.
    """
    if not shape.has_text_frame:
        return False
    tf = shape.text_frame
    lines = new_text.split('\n') if new_text else ['']
    # Clear paragraphs past the first; keep first para's run formatting.
    p0 = tf.paragraphs[0]
    # Wipe all but the first run of paragraph 0, then set its text.
    for r in list(p0.runs)[1:]:
        r._r.getparent().remove(r._r)
    if p0.runs:
        p0.runs[0].text = lines[0]
    else:
        p0.text = lines[0]
    # Remove paragraphs after the first.
    for para in list(tf.paragraphs)[1:]:
        para._p.getparent().remove(para._p)
    # Re-add subsequent lines as new paragraphs (style inherits from p0 in PPT).
    for line in lines[1:]:
        new_p = tf.add_paragraph()
        new_p.text = line
    return True

def replace_picture(shape, new_image_path):
    """Swap a picture shape's image, keeping its position and size."""
    if not os.path.exists(new_image_path):
        return False, f'image file missing: {new_image_path}'
    slide_part = shape.part
    # Add new image as a fresh picture at the same bounds, then delete original.
    parent = shape._element.getparent()
    left, top, width, height = shape.left, shape.top, shape.width, shape.height
    # We need the slide object, not the part - reach via the shape's relation.
    # Workaround: traverse up from the element to find the SlideShapes.
    slide = _find_slide_for_shape(shape)
    if slide is None:
        return False, 'could not locate parent slide for picture'
    parent.remove(shape._element)
    slide.shapes.add_picture(new_image_path, left, top, width=width, height=height)
    return True, None

def _find_slide_for_shape(shape):
    """python-pptx doesn't give shape.slide directly; walk the parent."""
    # The shape's .part is the SlidePart; we can find its Slide via the part.
    try:
        slide_part = shape.part
        return slide_part.slide  # available in modern python-pptx
    except AttributeError:
        return None


# ---- Slide processing -----------------------------------------------------
def index_shapes(slide):
    """Return {shape.name: shape}. If duplicates, keep first; warn caller."""
    out = {}
    dupes = []
    for sh in slide.shapes:
        if sh.name in out:
            dupes.append(sh.name)
            continue
        out[sh.name] = sh
    return out, dupes

def apply_text_bindings(slide, bindings, meta, missing_log, warn_log, ctx_label):
    by_name, dupes = index_shapes(slide)
    for shape_name, template_str in bindings.items():
        sh = by_name.get(shape_name)
        if sh is None:
            warn_log.append(f'{ctx_label}: shape {shape_name!r} not found')
            continue
        new_text = render(template_str, meta, missing_log)
        ok = set_text_preserving_basic_format(sh, new_text)
        if not ok:
            warn_log.append(f'{ctx_label}: shape {shape_name!r} has no text frame')
    if dupes:
        warn_log.append(f'{ctx_label}: duplicate shape names: {sorted(set(dupes))}')

def apply_image_bindings(slide, bindings, meta, guide_dir, missing_log, warn_log, ctx_label):
    by_name, _ = index_shapes(slide)
    for shape_name, template_path in bindings.items():
        sh = by_name.get(shape_name)
        if sh is None:
            warn_log.append(f'{ctx_label}: image shape {shape_name!r} not found')
            continue
        rel = render(template_path, meta, missing_log)
        if not rel:
            warn_log.append(f'{ctx_label}: image {shape_name!r} has empty path (missing meta fields?)')
            continue
        abs_path = os.path.join(guide_dir, 'generated', rel)
        ok, err = replace_picture(sh, abs_path)
        if not ok:
            warn_log.append(f'{ctx_label}: {err}')


# ---- Main -----------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('guide_dir')
    ap.add_argument('--template', required=True, help='Path to .pptx template')
    ap.add_argument('--mapping',  required=True, help='Path to mapping .yaml')
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    guide_dir = os.path.abspath(args.guide_dir)
    meta = load_meta(guide_dir)
    mapping = load_mapping(args.mapping)

    prs = Presentation(args.template)

    print(f'Guide    : {meta.get("slug")}  ({meta.get("title")})')
    print(f'Template : {args.template}')
    print(f'Mapping  : {args.mapping}')
    print(f'Slides   : {len(prs.slides)}')
    print()

    missing_log = []
    warn_log = []

    # ---- Globals: applied to every slide ----
    globals_block = mapping.get('globals') or {}
    g_text = globals_block.get('text_bindings') or {}
    g_image = globals_block.get('image_bindings') or {}

    # ---- Iterate slides per mapping index (1-based) ----
    slide_specs = {s['index']: s for s in mapping.get('slides') or []}

    for i, slide in enumerate(prs.slides, start=1):
        spec = slide_specs.get(i, {})
        role = spec.get('role', '?')
        ctx = f'slide {i} [{role}]'

        if spec.get('skip'):
            print(f'  [{i:2d}] {role:20s} SKIPPED')
            continue

        # Globals first (so per-slide can override).
        apply_text_bindings(slide, g_text, meta, missing_log, warn_log, ctx + ' globals')
        apply_image_bindings(slide, g_image, meta, guide_dir, missing_log, warn_log, ctx + ' globals')

        text_b = spec.get('text_bindings') or {}
        image_b = spec.get('image_bindings') or {}
        apply_text_bindings(slide, text_b, meta, missing_log, warn_log, ctx)
        apply_image_bindings(slide, image_b, meta, guide_dir, missing_log, warn_log, ctx)

        print(f'  [{i:2d}] {role:20s} text={len(text_b)} img={len(image_b)}')

    # ---- Write output ----
    out_dir = os.path.join(guide_dir, 'generated')
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, mapping.get('output_name', 'slides.pptx'))
    prs.save(out_path)
    print(f'\nWrote {out_path}')

    # ---- Diagnostics ----
    if missing_log:
        # Dedupe but keep order.
        seen = set()
        uniq = [p for p in missing_log if not (p in seen or seen.add(p))]
        print(f'\nMissing meta.yaml fields ({len(uniq)} unique):')
        for p in uniq:
            print(f'  - {p}')
    if warn_log:
        print(f'\nWarnings ({len(warn_log)}):')
        for w in warn_log:
            print(f'  - {w}')


if __name__ == '__main__':
    main()
