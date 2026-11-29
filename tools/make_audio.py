#!/usr/bin/env python3
"""Natural listening audio for the C1-Heft (instead of the browser's robotic voice).

    python3 tools/make_audio.py day8 [--models /home/claude/tts/models]

For every `listen` block of data/<day>.js it synthesises the script offline with neural Piper
voices (engine: tools/tts.py), writes audio/<day>/<section>.mp3 and stores
{src, ver, cues, start, dur, voices} in the block (`audio`). The app plays that file (once only in
exam mode) and falls back to the browser voice without it.

Block fields used here:
  voices   {who: 'thorsten' | 'kerstin:1.06' …}   number = pitch factor; missing roles get DEFAULT
  announce true → the narrator says the role name ("Person eins") before each turn (Hören 1)
  intro    narrator text read first, like the instructions on the exam recording (optional)
  readSec  reading time in seconds after the intro (silence; the app shows "Lesezeit")
  outro    narrator text at the very end (optional, e.g. "Ende des Hörverstehens, Teil 1.")
With intro a signal tone comes before the texts and after them, as in the exam.

Voices (all free licences: Thorsten CC0, Kerstin CC0, Eva K and Karlsson M-AILABS), download once from
https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models:
  vits-piper-de_DE-thorsten-high, vits-piper-de_DE-kerstin-low, vits-piper-de_DE-eva_k-x_low, vits-piper-de_DE-karlsson-low
  mkdir -p /home/claude/tts/models && cd /home/claude/tts/models &&
  for v in thorsten-high kerstin-low eva_k-x_low karlsson-low; do curl -L https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-de_DE-$v.tar.bz2 | tar xj; done
Needs `pip install piper-tts --break-system-packages` and ffmpeg.
Every sentence is checked by offline speech recognition and re-recorded if unclear (tools/tts.py); for that
download once: curl -L https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-small.tar.bz2 | tar xj
(into the models folder; pip install sherpa-onnx soundfile). Without it the audio is built unchecked.
"""
import argparse, hashlib, json, os, re, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tts

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT = ['thorsten', 'kerstin', 'karlsson', 'eva', 'thorsten:1.06', 'kerstin:1.06', 'karlsson:0.95', 'thorsten:0.91']
NARRATORS = ['karlsson:1.02', 'eva:0.97', 'kerstin:0.95', 'thorsten:0.94']
NUM = {str(i): w for i, w in enumerate('null eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf'.split())}

def load(day):
    path = os.path.join(ROOT, 'data', day + '.js'); src = open(path, encoding='utf-8').read()
    return path, src[:src.index('{')], json.loads(src[src.index('{'):].rstrip().rstrip(';'))

def bump(day):
    mp = os.path.join(ROOT, 'data', 'manifest.js'); m = open(mp, encoding='utf-8').read()
    mo = json.loads(m[m.index('{'):].rstrip().rstrip(';'))
    for d in mo['days']:
        if d['id'] == day: d['v'] = str(int(d.get('v', 1)) + 1)
    open(mp, 'w', encoding='utf-8').write(m[:m.index('{')] + json.dumps(mo, ensure_ascii=False, indent=1) + ';\n')

def render(E, b, sec_id):
    roles, order = b.get('roles', {}), []
    for l in b['script']:
        if l['who'] not in order: order.append(l['who'])
    vmap = dict(b.get('voices') or {}); [vmap.setdefault(w, DEFAULT[i % len(DEFAULT)]) for i, w in enumerate(order)]
    used = {v.split(':')[0] for v in vmap.values()}
    narr = next((n for n in NARRATORS if n.split(':')[0] not in used), NARRATORS[0])
    pcm, t = [tts.silence(0.7)], 0.7
    def add(x):
        nonlocal t; pcm.append(x); t += len(x) / tts.SR
    if b.get('intro'):
        add(E.turn(narr, b['intro'], kind='narr'))
        add(tts.silence(1.0))
        if b.get('readSec'): add(tts.silence(b['readSec']))
        add(tts.chime()); add(tts.silence(1.2))
    start, cues, script = round(t, 2), [], b['script']
    for i, l in enumerate(script):
        if b.get('announce'):
            ann = re.sub(r'\d+', lambda m: NUM.get(m.group(), m.group()), roles.get(l['who'], l['who']))
            add(E.turn(narr, ann + '.', kind='narr')); add(tts.silence(0.9))
        x = E.turn(vmap[l['who']], l['text'], seed=sec_id + str(i))
        cues.append([round(t, 2), round(t + len(x) / tts.SR, 2)]); add(x)
        if i + 1 < len(script):
            if b.get('announce'): gap = 3.0
            elif script[i + 1]['who'] == l['who']: gap = 0.9
            else: gap = 0.55 + (hash(l['text']) % 35) / 100
            add(tts.silence(gap))
        print(f'  {sec_id} {i + 1}/{len(script)} {l["who"]} → {vmap[l["who"]]}      ', end='\r')
    if b.get('intro'):
        add(tts.silence(1.5)); add(tts.chime())
    if b.get('outro'):
        add(tts.silence(0.8)); add(E.turn(narr, b['outro'], kind='narr'))
    add(tts.silence(1.0))
    x = np.concatenate(pcm); x = x + tts.room(len(x))
    return x, cues, start, vmap, narr

def build(day, models):
    path, pre, obj = load(day); E = tts.Engine(models); n = 0
    for sec in obj['sections']:
        for b in sec.get('blocks', []):
            if b.get('type') != 'listen': continue
            x, cues, start, vmap, narr = render(E, b, sec['id'])
            os.makedirs(os.path.join(ROOT, 'audio', day), exist_ok=True)
            rel = f'audio/{day}/{sec["id"]}.mp3'; tts.write_mp3(x, os.path.join(ROOT, rel))
            dur = len(x) / tts.SR; ver = hashlib.md5(open(os.path.join(ROOT, rel), 'rb').read()).hexdigest()[:8]
            b['audio'] = {'src': f'{rel}?v={ver}', 'ver': ver, 'cues': cues, 'start': start, 'dur': round(dur, 1), 'engine': 2,
                          'voice': tts.CREDIT, 'voices': vmap, 'narrator': narr}
            print(f'\n{rel}: {dur / 60:.1f} min (texts from {start:.0f} s), {os.path.getsize(os.path.join(ROOT, rel)) // 1024} KB, voices {vmap}, narrator {narr}'); n += 1
    open(path, 'w', encoding='utf-8').write(pre + json.dumps(obj, ensure_ascii=False, separators=(',', ':')) + ';\n')
    bump(day)
    if E.stats: print(f'speech check: {len(E.stats)} sentences, mean character error {sum(E.stats) / len(E.stats):.3f}, still unclear (>0.10) {sum(w > 0.10 for w in E.stats)}')
    return n

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('days', nargs='+'); ap.add_argument('--models', default=tts.MODELS)
    a = ap.parse_args()
    for d in a.days: print(d, build(d, a.models), 'listen block(s)')
