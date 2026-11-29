#!/usr/bin/env python3
"""Picture stickers for word cards (Microsoft Fluent Emoji 3D, MIT licence).

A word gets a picture with  W(..., img='💡')  (or 'img': '💡' in the dict). save_day() calls
resolve() for it: the matching 256 px WebP is copied to img/e/<codepoints>.webp and the word gets
'pic': 'img/e/<codepoints>.webp'. Only words with a clear picture get one (no picture is better
than a misleading one: "Rechnung tragen" is not a bill).

Source once per container (the npm registry is reachable, MIT):
  mkdir -p /home/claude/img && cd /home/claude/img && npm pack @lobehub/fluent-emoji-3d &&
  mkdir -p fe3d && tar xzf lobehub-fluent-emoji-3d-*.tgz -C fe3d
"""
import os, shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.environ.get('C1_STICKERS', '/home/claude/img/fe3d/package/assets')
CREDIT = 'Bilder: Microsoft Fluent Emoji 3D (MIT-Lizenz)'

def names(emoji):
    cps = [f'{ord(c):x}' for c in emoji]
    yield '-'.join(cps)
    yield '-'.join(c for c in cps if c != 'fe0f')
    if len(cps) == 1: yield cps[0] + '-fe0f'

def resolve(emoji):
    """emoji → 'img/e/<file>.webp' (copied into the repo), or raise if there is no picture for it."""
    for n in names(emoji):
        rel = f'img/e/{n}.webp'; dst = os.path.join(ROOT, rel)
        if os.path.exists(dst): return rel
        src = os.path.join(CACHE, n + '.webp')
        if os.path.exists(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True); shutil.copyfile(src, dst); return rel
    if not os.path.isdir(CACHE): raise SystemExit(f'sticker source missing ({CACHE}); see tools/stickers.py for the npm command')
    raise SystemExit(f'no sticker for {emoji!r} ({", ".join(names(emoji))})')

def apply(words):
    for w in words:
        if w.get('img'): w['pic'] = resolve(w['img'])
    return words
