"""
extract_meta.py - Reverse a filled PPTX through a mapping into meta.yaml fields.

Usage:
  python extract_meta.py <guide-dir> --template <path.pptx> --mapping <path.yaml> [--out <path>]

For each text_binding in the mapping, finds the matching shape in the
template and reverse-engineers what meta.yaml value would render to the
current text. Writes the result to <guide-dir>/meta_extracted.yaml by default.

Use case: you have a polished filled template; this tool produces the
meta.yaml source-of-truth that the build pipeline can regenerate it from.
Run once per template-content pair (e.g. once for each of your 3 templates).

Filters (|upper, |lower, |title) are reverse-engineered with heuristics.
Image bindings are not reversed (a PPTX embed doesn't preserve the source path).

Failures are reported and require manual review.
"""
import argparse
import os
import re
import sys

import yaml
from pptx import Presentation

TOKEN_RE = re.compile(r'\{([^{}|]+?)(?:\|(\w+))?\}')


# ---- Path utilities -------------------------------------------------------
def parse_path(path):
    """'days[0].events[1].title' -> ['days', 0, 'events', 1, 'title']"""
    out = []
    for seg in path.split('.'):
        m = re.match(r'^([^\[]+)((?:\[\d+\])*)$', seg)
        if not m:
            raise ValueError(f'cannot parse path segment: {seg!r}')
        out.append(m.group(1))
        for idx_m in re.finditer(r'\[(\d+)\]', m.group(2) or ''):
            out.append(int(idx_m.group(1)))
    return out


def set_nested(data, path, value):
    """Walk dotted/indexed path through nested dict/list, creating missing
    containers as needed. Determines list-vs-dict by the next part."""
    parts = parse_path(path)
    if not parts:
        return
    cur = data
    for i, part in enumerate(parts[:-1]):
        next_part = parts[i + 1]
        next_is_int = isinstance(next_part, int)
        if isinstance(part, int):
            while len(cur) <= part:
                cur.append([] if next_is_int else {})
            if cur[part] is None:
                cur[part] = [] if next_is_int else {}
            cur = cur[part]
        else:
            if part not in cur or cur.get(part) is None:
                cur[part] = [] if next_is_int else {}
            cur = cur[part]
    last = parts[-1]
    if isinstance(last, int):
        while len(cur) <= last:
            cur.append(None)
        cur[last] = value
    else:
        cur[last] = value


# ---- Template-to-regex ----------------------------------------------------
def template_to_regex(template_str):
    """Split template into literal/token parts, then build a regex with
    non-greedy capture groups for tokens and whitespace-flexible literals."""
    parts = []
    tokens = []
    last = 0
    for m in TOKEN_RE.finditer(template_str):
        if m.start() > last:
            parts.append(('lit', template_str[last:m.start()]))
        parts.append(('tok',))
        tokens.append((m.group(1).strip(), m.group(2)))
        last = m.end()
    if last < len(template_str):
        parts.append(('lit', template_str[last:]))

    pattern_parts = []
    for p in parts:
        if p[0] == 'lit':
            # Treat \n as a HARD separator (paragraph boundary). Other
            # whitespace inside a segment is flexible.
            segments = p[1].split('\n')
            esc_segs = []
            for seg in segments:
                esc = re.escape(seg)
                # Collapse runs of non-newline whitespace into \s-but-not-\n.
                esc = re.sub(r'(?:\\\ |\\\t| |\t)+', r'[ \\t]+', esc)
                esc_segs.append(esc)
            pattern_parts.append(r'\n'.join(esc_segs))
        else:
            pattern_parts.append('(.*?)')
    return '^' + ''.join(pattern_parts) + '$', tokens


# ---- Filter reversal ------------------------------------------------------
def reverse_filter(value, filt):
    """Heuristic inverse of a filter. Round-trip-correct (re-applying the
    filter produces the same display), but may lose stylized casing."""
    if not filt or not value:
        return value
    if filt == 'upper':
        return value.title()      # always Title Case; user fixes acronyms
    if filt == 'lower':
        return value.title()
    if filt == 'title':
        return value
    return value


# ---- Slide / shape helpers ------------------------------------------------
def index_shapes(slide):
    out = {}
    for sh in slide.shapes:
        out.setdefault(sh.name, sh)
    return out

def text_of(shape):
    if not shape.has_text_frame:
        return None
    return '\n'.join(p.text for p in shape.text_frame.paragraphs)


# ---- Extraction -----------------------------------------------------------
def extract_one(template_str, current_text):
    """Returns {path: (value, filter)} dict, or None if regex did not match."""
    pattern, tokens = template_to_regex(template_str)
    m = re.match(pattern, current_text, flags=re.DOTALL)
    if not m:
        return None
    out = {}
    for (path, filt), val in zip(tokens, m.groups()):
        val = val.strip()
        val = reverse_filter(val, filt)
        out[path] = (val, filt)
    return out


# ---- YAML output ----------------------------------------------------------
def _yaml_str_representer(dumper, data):
    if isinstance(data, str) and '\n' in data:
        return dumper.represent_scalar('tag:yaml.org,2002:str', data, style='|')
    return dumper.represent_scalar('tag:yaml.org,2002:str', data)


# ---- Main -----------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('guide_dir')
    ap.add_argument('--template', required=True)
    ap.add_argument('--mapping',  required=True)
    ap.add_argument('--out',      help='Output path (default: <guide-dir>/meta_extracted.yaml)')
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    guide_dir = os.path.abspath(args.guide_dir)
    out_path = args.out or os.path.join(guide_dir, 'meta_extracted.yaml')

    with open(args.mapping, encoding='utf-8') as f:
        mapping = yaml.safe_load(f)
    prs = Presentation(args.template)

    print(f'Template : {args.template}')
    print(f'Mapping  : {args.mapping}')
    print(f'Slides   : {len(prs.slides)}')
    print(f'Output   : {out_path}')
    print()

    extracted = {}
    failed = []
    extracted_count = 0

    globals_text = (mapping.get('globals') or {}).get('text_bindings') or {}
    slide_specs = {s['index']: s for s in mapping.get('slides') or []}

    for i, slide in enumerate(prs.slides, start=1):
        spec = slide_specs.get(i, {})
        role = spec.get('role', '?')
        if spec.get('skip'):
            print(f'  [{i:2d}] {role:20s} SKIPPED')
            continue

        shapes_by_name = index_shapes(slide)
        n_ok = 0
        n_fail = 0

        bindings = {**globals_text, **(spec.get('text_bindings') or {})}

        for shape_name, template_str in bindings.items():
            sh = shapes_by_name.get(shape_name)
            if sh is None:
                continue
            txt = text_of(sh)
            if txt is None or txt == '':
                continue
            result = extract_one(template_str, txt)
            if result is None:
                failed.append((i, role, shape_name, template_str, txt))
                n_fail += 1
                continue
            for path, (val, filt) in result.items():
                set_nested(extracted, path, val)
                extracted_count += 1
            n_ok += 1

        print(f'  [{i:2d}] {role:20s} ok={n_ok}  fail={n_fail}')

    yaml.add_representer(str, _yaml_str_representer, Dumper=yaml.SafeDumper)
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write('# =============================================================================\n')
        f.write('# meta_extracted.yaml  -  auto-generated by extract_meta.py\n')
        f.write('#\n')
        f.write('# Reverse-extracted from a filled template via its mapping. REVIEW before\n')
        f.write('# merging into meta.yaml:\n')
        f.write('#  - Fields with |upper filters use a Title Case heuristic; stylized casing\n')
        f.write('#    (e.g. lowercase prepositions) is lost.\n')
        f.write('#  - Whitespace inside bound strings is normalized.\n')
        f.write('# =============================================================================\n\n')
        yaml.safe_dump(extracted, f,
                       default_flow_style=False,
                       sort_keys=False,
                       allow_unicode=True,
                       width=120)

    print(f'\nExtracted {extracted_count} field values  ->  {out_path}')

    if failed:
        print(f'\n{len(failed)} bindings failed to match. Manual review:')
        for slide_idx, role, name, tpl, txt in failed[:30]:
            tpl_short = tpl if len(tpl) < 70 else tpl[:67] + '...'
            txt_short = txt if len(txt) < 70 else txt[:67] + '...'
            print(f'  slide {slide_idx:2d} [{role}] {name!r}')
            print(f'    template: {tpl_short!r}')
            print(f'    current : {txt_short!r}')
        if len(failed) > 30:
            print(f'  ... and {len(failed) - 30} more')


if __name__ == '__main__':
    main()
