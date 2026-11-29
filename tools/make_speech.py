#!/usr/bin/env python3
"""Natural voice for the ▶ buttons outside the listening tasks: words, example sentences, Redemittel,
glossary entries, Kalıp examples and (from Tag 8) the long texts (reading texts, cloze texts, model texts).

    python3 tools/make_speech.py            # all days; only days whose texts changed are re-recorded
    python3 tools/make_speech.py day9       # only these days (plus the Kalıp file if it changed)
    python3 tools/make_speech.py day8 --force   # re-record even if the texts did not change (engine improved)

Writes audio/<day>/speech.mp3 (one file per day, the app plays a time range) and data/speech.js
(window.SPEECH = {list: [src…], map: {key: [file index, start, end]}}); bumps `speechV` in the manifest.
tools/speech-index.json remembers what each file contains, so unchanged days are not re-recorded.
Keys are spKey() in src/app.js = tts.key(): lower case, letters and digits only. A text without an
entry is read by the browser voice as before. Voices: headwords Thorsten (a bit slower), examples
and Redemittel Kerstin, long texts Thorsten. Engine and models: tools/tts.py, tools/make_audio.py.
Run after save_day() (and after tools/kaliplar.py when Kalıp examples changed). From Tag 8 every sentence is
checked by speech recognition (best of 4 takes, Kalıp examples best of 2); Tag 1–7 one take.
"""
import hashlib, json, os, re, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tts

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LONG_FROM = 8  # long texts get recorded from this day on
GAP = 0.35

def jload(path):
    s = open(path, encoding='utf-8').read(); return json.loads(s[s.index('{'):s.rindex('}') + 1])

def texts_of(m, day):
    """[(text, kind)] in the order the learner meets them; kind: word | sent | long."""
    out, seen = [], set()
    def add(t, kind):
        if not t or not str(t).strip(): return
        k = tts.key(t)
        if k and k not in seen: seen.add(k); out.append((str(t), kind))
    for w in m.get('words', []): add(w.get('de'), 'word'); add(w.get('ex'), 'sent')
    if day:
        for s in day['sections']:
            for w in s.get('words', []) if s.get('kind') == 'cards' else []: add(w.get('de'), 'word'); add(w.get('ex'), 'sent')
            for h in s.get('helpers', []): add(h.get('de'), 'sent')
            if m['no'] >= LONG_FROM:
                for b in s.get('blocks', []):
                    if b.get('type') == 'text': add(' '.join(p['de'] for p in b['paras']) if b.get('paras') else b.get('de'), 'long')
                    if b.get('type') == 'cloze': add(re.sub(r'\{\d+\}', '…', b['text']), 'long')
                for t in s.get('tasks', []): add(t.get('model'), 'long')
                if s.get('model'): add(s['model'], 'long')
        for g in day.get('glossary', []):
            for it in g['items']: add(it.get('de'), 'word'); add(it.get('ex'), 'sent')
    return out

def kalip_texts():
    p = os.path.join(ROOT, 'data', 'kaliplar.js')
    if not os.path.exists(p): return []
    K = jload(p); out, seen = [], set()
    for it in K['items']:
        for t in (it.get('ex'),):
            if t and tts.key(t) not in seen: seen.add(tts.key(t)); out.append((t, 'sent'))
    return out

def record(E, items, rel):
    pcm, t, cues = [tts.silence(0.25)], 0.25, {}
    for i, (txt, kind) in enumerate(items):
        if kind == 'word': x = E.turn('thorsten', txt, kind='word')
        elif kind == 'long': x = E.turn('thorsten', txt, seed=str(i))
        else: x = E.turn('kerstin', txt, seed=str(i))
        cues[tts.key(txt)] = [round(t, 2), round(t + len(x) / tts.SR, 2)]
        pcm += [x, tts.silence(GAP)]; t += len(x) / tts.SR + GAP
        print(f'  {rel} {i + 1}/{len(items)}      ', end='\r')
    os.makedirs(os.path.dirname(os.path.join(ROOT, rel)), exist_ok=True)
    tts.write_mp3(np.concatenate(pcm), os.path.join(ROOT, rel), kbps=48)
    ver = hashlib.md5(open(os.path.join(ROOT, rel), 'rb').read()).hexdigest()[:8]
    print(f'\n{rel}: {len(items)} texts, {t / 60:.1f} min, {os.path.getsize(os.path.join(ROOT, rel)) // 1024} KB')
    return ver, cues

def main(only, force=False):
    man = jload(os.path.join(ROOT, 'data', 'manifest.js'))
    sp_path, idx_path = os.path.join(ROOT, 'data', 'speech.js'), os.path.join(ROOT, 'tools', 'speech-index.json')
    files = json.load(open(idx_path, encoding='utf-8')) if os.path.exists(idx_path) else {}  # name → {src, hash, cues}
    E = tts.Engine()
    jobs = [(d['id'], texts_of(d, jload(os.path.join(ROOT, d['file'])) if d.get('file') else None), f'audio/{d["id"]}/speech.mp3') for d in man['days'] if not only or d['id'] in only]
    jobs.append(('kaliplar', kalip_texts(), 'audio/speech/kaliplar.mp3'))
    for name, items, rel in jobs:
        h = hashlib.md5(json.dumps(items, ensure_ascii=False).encode()).hexdigest()[:10]
        if not items or (not force and files.get(name, {}).get('hash') == h and os.path.exists(os.path.join(ROOT, rel))): continue
        no = next((d['no'] for d in man['days'] if d['id'] == name), 99)
        E.check, E.takes = no >= LONG_FROM, (2 if name == 'kaliplar' else 4)  # Tag 1–7: one take (only used in review)
        ver, cues = record(E, items, rel)
        files[name] = {'src': f'{rel}?v={ver}', 'hash': h, 'cues': cues}
    names = sorted(files); fmap = {}
    for fi, n in enumerate(names):
        for k, c in files[n]['cues'].items(): fmap.setdefault(k, [fi] + c)
    out = {'credit': tts.CREDIT, 'list': [files[n]['src'] for n in names], 'map': fmap}
    json.dump(files, open(idx_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
    open(sp_path, 'w', encoding='utf-8').write('window.SPEECH = ' + json.dumps(out, ensure_ascii=False, separators=(',', ':')) + ';\n')
    man['speechV'] = hashlib.md5(json.dumps(out['list']).encode()).hexdigest()[:8]
    mp = os.path.join(ROOT, 'data', 'manifest.js')
    open(mp, 'w', encoding='utf-8').write('window.MANIFEST = ' + json.dumps(man, ensure_ascii=False, indent=1) + ';\n')
    print(f'data/speech.js: {len(fmap)} texts in {len(names)} files, {os.path.getsize(sp_path) // 1024} KB; speechV {man["speechV"]}')
    if E.stats: print(f'speech check: {len(E.stats)} sentences, mean character error {sum(E.stats) / len(E.stats):.3f}, still unclear {sum(w > 0.10 for w in E.stats)}')

if __name__ == '__main__':
    a = sys.argv[1:]; main({x for x in a if not x.startswith('-')}, force='--force' in a)
