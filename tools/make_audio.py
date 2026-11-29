#!/usr/bin/env python3
"""Natural listening audio for the C1-Heft (instead of the browser's robotic voice).

    python3 tools/make_audio.py day7 [--models /home/claude/tts/models]

For every `listen` block of data/<day>.js it synthesises the script offline with neural Piper
voices, writes audio/<day>/<section>.mp3 and stores {src, cues, dur} in the block (`audio`).
The app plays that file (once only in exam mode) and falls back to the browser voice without it.

Voices (all free licences: Thorsten CC0, Kerstin CC0, Eva K and Karlsson M-AILABS):
download once from https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models
  vits-piper-de_DE-thorsten-high, vits-piper-de_DE-kerstin-low, vits-piper-de_DE-eva_k-x_low, vits-piper-de_DE-karlsson-low
(curl -L .../tts-models/<name>.tar.bz2 | tar xj). Needs `pip install piper-tts` and ffmpeg.

Roles get voices from block['voices'] ({who: 'thorsten' | 'thorsten:0.92' …}, number = pitch factor)
or, if missing, from DEFAULT in order of first appearance. Announcements ("Person 1") use the narrator.
"""
import argparse, json, os, re, subprocess, sys, tempfile, wave
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VOICES = {'thorsten': ('vits-piper-de_DE-thorsten-high', 'de_DE-thorsten-high.onnx'),
          'kerstin': ('vits-piper-de_DE-kerstin-low', 'de_DE-kerstin-low.onnx'),
          'eva': ('vits-piper-de_DE-eva_k-x_low', 'de_DE-eva_k-x_low.onnx'),
          'karlsson': ('vits-piper-de_DE-karlsson-low', 'de_DE-karlsson-low.onnx')}
DEFAULT = ['thorsten', 'kerstin', 'karlsson', 'eva', 'thorsten:1.06', 'kerstin:1.06', 'karlsson:0.95', 'thorsten:0.91']
NARRATOR = 'eva:0.97'
SR = 22050
NUM = {str(i): w for i, w in enumerate('null eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf'.split())}

def norm(t):
    t = t.replace('–', ',').replace('—', ',').replace('„', '').replace('“', '').replace('”', '').replace('‚', '').replace('‘', '')
    t = re.sub(r'\bDr\.', 'Doktor', t); t = re.sub(r'\bProf\.', 'Professor', t); t = re.sub(r'\bz\. ?B\.', 'zum Beispiel', t)
    t = re.sub(r'\bd\. ?h\.', 'das heißt', t); t = re.sub(r'\bca\.', 'circa', t); t = re.sub(r'\bKI\b', 'Ka I', t)
    t = re.sub(r'\bWLAN\b', 'W-Lan', t); t = re.sub(r'\bE-Reader\b', 'E-Ridder', t)
    return re.sub(r'\s+', ' ', t).strip()

class Synth:
    def __init__(self, models):
        from piper import PiperVoice
        self.P, self.models, self.v = PiperVoice, models, {}
    def voice(self, name):
        if name not in self.v:
            d, f = VOICES[name]; p = os.path.join(self.models, d, f)
            self.v[name] = self.P.load(p, config_path=p + '.json')
        return self.v[name]
    def say(self, spec, text):
        name, _, pitch = spec.partition(':'); pitch = float(pitch or 1.0)
        with tempfile.TemporaryDirectory() as td:
            raw, out = os.path.join(td, 'a.wav'), os.path.join(td, 'b.wav')
            with wave.open(raw, 'wb') as w: self.voice(name).synthesize_wav(norm(text), w)
            with wave.open(raw) as w: sr = w.getframerate()
            af = f'aresample={SR}' if abs(pitch - 1) < 1e-3 else f'asetrate={int(sr * pitch)},aresample={SR},atempo={1 / pitch:.4f}'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', raw, '-af', af + ',loudnorm=I=-18:TP=-2', '-ac', '1', '-ar', str(SR), out], check=True)
            with wave.open(out) as w: return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)

def silence(s): return np.zeros(int(SR * s), dtype=np.int16)

def build(day, models):
    path = os.path.join(ROOT, 'data', day + '.js'); src = open(path, encoding='utf-8').read()
    pre = src[:src.index('{')]; obj = json.loads(src[src.index('{'):].rstrip().rstrip(';'))
    S = Synth(models); n = 0
    for sec in obj['sections']:
        for b in sec.get('blocks', []):
            if b.get('type') != 'listen': continue
            roles, order = b.get('roles', {}), []
            for l in b['script']:
                if l['who'] not in order: order.append(l['who'])
            vmap = dict(b.get('voices') or {}); [vmap.setdefault(w, DEFAULT[i % len(DEFAULT)]) for i, w in enumerate(order)]
            pcm, cues, t = [silence(0.6)], [], 0.6
            for i, l in enumerate(b['script']):
                if b.get('announce'):
                    ann = re.sub(r'\d+', lambda m: NUM.get(m.group(), m.group()), roles.get(l['who'], l['who']))
                    a = S.say(NARRATOR, ann + '.'); pcm += [a, silence(0.7)]; t += len(a) / SR + 0.7
                x = S.say(vmap[l['who']], l['text']); cues.append([round(t, 2), round(t + len(x) / SR, 2)])
                gap = 2.5 if b.get('announce') else (0.45 if i + 1 < len(b['script']) and b['script'][i + 1]['who'] != l['who'] else 0.3)
                pcm += [x, silence(gap)]; t += len(x) / SR + gap
                print(f'  {sec["id"]} {i + 1}/{len(b["script"])} {l["who"]} → {vmap[l["who"]]}', end='\r')
            os.makedirs(os.path.join(ROOT, 'audio', day), exist_ok=True)
            rel = f'audio/{day}/{sec["id"]}.mp3'
            with tempfile.TemporaryDirectory() as td:
                wav = os.path.join(td, 'x.wav')
                with wave.open(wav, 'wb') as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(np.concatenate(pcm).tobytes())
                subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', wav, '-codec:a', 'libmp3lame', '-b:a', '64k', '-ac', '1', os.path.join(ROOT, rel)], check=True)
            ver = (b.get('audio') or {}).get('ver', 0) + 1
            b['audio'] = {'src': f'{rel}?v={ver}', 'ver': ver, 'cues': cues, 'dur': round(t, 1), 'voice': 'Piper (Thorsten, Kerstin, Eva K, Karlsson)', 'voices': vmap}
            size = os.path.getsize(os.path.join(ROOT, rel)) // 1024
            print(f'\n{rel}: {t / 60:.1f} min, {size} KB, voices {vmap}'); n += 1
    open(path, 'w', encoding='utf-8').write(pre + json.dumps(obj, ensure_ascii=False, separators=(',', ':')) + ';\n')
    # bump the day version so browsers fetch the new file
    mp = os.path.join(ROOT, 'data', 'manifest.js'); m = open(mp, encoding='utf-8').read()
    mo = json.loads(m[m.index('{'):].rstrip().rstrip(';'))
    for d in mo['days']:
        if d['id'] == day: d['v'] = str(int(d.get('v', 1)) + 1)
    open(mp, 'w', encoding='utf-8').write(m[:m.index('{')] + json.dumps(mo, ensure_ascii=False, indent=1) + ';\n')
    return n

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('days', nargs='+'); ap.add_argument('--models', default='/home/claude/tts/models')
    a = ap.parse_args()
    for d in a.days: print(d, build(d, a.models), 'listen block(s)')
