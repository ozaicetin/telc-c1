#!/usr/bin/env python3
"""Shared speech engine for the C1-Heft recordings (offline neural Piper voices).

Used by tools/make_audio.py (listening texts) and tools/make_speech.py (words, examples, Redemittel).
What it does so the voices sound less like a machine (v2, 29.11.2026):
  * one synthesis per sentence, then real pauses: 0.5–0.8 s after a full stop, a bit longer after a
    question, ~0.3 s at a colon, longer at a paragraph or speaker change (slightly varied, like a person)
  * each sentence gets its own tempo (±4 %) and a little more prosodic variation than Piper's default
  * every voice is set to ~175 words per minute while speaking (Thorsten was ~195, too fast)
  * loudness levelled per sentence (no quiet/loud jumps between speakers)
  * pronunciation: abbreviations spelled out, English loanwords respelled (Handy, Cloud, Apps …),
    a few IPA fixes (Seminar, Story), and the "ich/nicht" bug of the low-quality voices fixed
    (their phoneme table lacks the combining cedilla, so ç was read as a hard c)
  * best take: each sentence is checked with offline speech recognition (whisper-small) and re-recorded
    when words come out garbled (Piper is random)
Models: see tools/make_audio.py (download once to /home/claude/tts/models or set C1_TTS_MODELS).
"""
import os, re, random, subprocess, tempfile, unicodedata, hashlib
import numpy as np

SR = 22050
MODELS = os.environ.get('C1_TTS_MODELS', '/home/claude/tts/models')
# name: (folder, onnx file, base length_scale so that the voice speaks at ~175 words/min)
VOICES = {'thorsten': ('vits-piper-de_DE-thorsten-high', 'de_DE-thorsten-high.onnx', 1.11),
          'kerstin': ('vits-piper-de_DE-kerstin-low', 'de_DE-kerstin-low.onnx', 1.09),
          'eva': ('vits-piper-de_DE-eva_k-x_low', 'de_DE-eva_k-x_low.onnx', 0.96),
          'karlsson': ('vits-piper-de_DE-karlsson-low', 'de_DE-karlsson-low.onnx', 1.03)}
NOISE = {'karlsson': (0.60, 0.70)}  # (noise_scale, noise_w); others (0.667, 0.85): a little livelier than Piper's default
ASR_DIR = os.environ.get('C1_ASR_MODEL', os.path.join(MODELS, 'sherpa-onnx-whisper-small'))
CREDIT = 'Piper (Thorsten CC0, Kerstin CC0, Eva K / Karlsson M-AILABS)'

ABBR = [(r'\bz\. ?B\.', 'zum Beispiel'), (r'\bd\. ?h\.', 'das heißt'), (r'\bu\. ?a\.', 'unter anderem'), (r'\bbzw\.', 'beziehungsweise'),
        (r'\busw\.', 'und so weiter'), (r'\betc\.', 'et cetera'), (r'\bca\.', 'circa'), (r'\bvgl\.', 'vergleiche'), (r'\bggf\.', 'gegebenenfalls'),
        (r'\bsog\.', 'sogenannte'), (r'\bevtl\.', 'eventuell'), (r'\binsb\.', 'insbesondere'), (r'\bNr\.', 'Nummer'), (r'\bS\. (?=\d)', 'Seite '),
        (r'\bDr\.', 'Doktor'), (r'\bProf\.', 'Professor'), (r'\bjdm\.', 'jemandem'), (r'\bjdn\.', 'jemanden'), (r'\bjds\.', 'jemandes'),
        (r'\bjd\.', 'jemand'), (r'\betw\.', 'etwas'), (r'\b(ugs|Akk|Dat|Gen|Pl|Sg|fig)\.', ''), (r'(\d) ?%', r'\1 Prozent'), (r'(\d) ?€', r'\1 Euro')]
# English loanwords: the German espeak dictionary reads them with German letters (Cloud = "Kluht", Apps = "Apps")
LEX = [(r'\bChatGPT\b', 'Tschätt Ge Pe Te'), (r'\bSocial Media\b', 'Soschel Midia'), (r'\bFake News\b', 'Fejk Njuhs'), (r'\bSmartphone', 'Smartfohn'),
       (r'\bSmartwatch', 'Smartwottsch'), (r'\bE-Mail', 'I-Mehl'), (r'\bMails\b', 'Mehls'), (r'\bMail\b', 'Mehl'), (r'\bChat', 'Tschätt'), (r'\bApps\b', 'Äpps'), (r'\bApp\b', 'Äpp'),
       (r'\bCloud', 'Klaud'), (r'\bClips\b', 'Klipps'), (r'\bClip\b', 'Klipp'), (r'\bLaptop', 'Läpptopp'), (r'\bFeedback', 'Fiedbäck'),
       (r'\bWorkshop', 'Wörkschopp'), (r'\bNewsletter', 'Njuhsletter'), (r'\bBachelor', 'Bätschelor'), (r'\bInterview', 'Interwju'),
       (r'\bKnow-how\b', 'No-hau'), (r'\bStart-up', 'Start-app'), (r'\bHomeoffice\b', 'Hohm-Offiss'), (r'\bDeadline', 'Dädlain'),
       (r'\bRanking', 'Ränking'), (r'\bJobs\b', 'Dschopps'), (r'\bJob\b', 'Dschopp'), (r'\bRecycling\b', 'Rieseikling'), (r'\bTablet', 'Täblet'),
       (r'([Ss])oftware', r'\1oftwär'), (r'\bYouTube\b', 'Juhtjuhb'), (r'\bWhatsApp\b', 'Wottsäpp'), (r'\bonline\b', 'onnlain'), (r'\bOnline', 'Onnlain'),
       (r'\bHandout', 'Händaut'), (r'\bBrainstorming\b', 'Bräinstorming'), (r'\bCoaching\b', 'Koutsching'), (r'\bUpdate', 'Apdejt'),
       (r'\bDownload', 'Daunlohd'), (r'\bWebsite', 'Websait'), (r'\bposten\b', 'pohsten'), (r'\bgepostet\b', 'gepohstet'),
       (r'\bInfluencer', 'Influenser'), (r'\bStreaming\b', 'Strieming'), (r'\bGaming\b', 'Gejming'), (r'\bFeature', 'Fietscher'),
       (r'\bMindset\b', 'Maindset'), (r'\bfair\b', 'fär'), (r'\bKI\b', 'Ka I'), (r'\bWLAN\b', 'W-Lan'), (r'\bE-Reader', 'E-Ridder')]
# words whose stress or sound espeak gets wrong: give the phonemes directly
IPA = {'Seminar': 'zeːmiːnˈɑːɾ', 'Seminare': 'zeːmiːnˈɑːɾə', 'Seminaren': 'zeːmiːnˈɑːɾən', 'Seminars': 'zeːmiːnˈɑːɾs',
       'Story': 'stˈɔriː', 'Stories': 'stˈɔriːs'}
ENGLISH = set('ɒʌæθðɹw') | {'eɪ', 'əʊ', 'oʊ', 'eə'}  # phonemes that mean espeak switched to English

def norm(t):
    t = str(t).replace(' ≠ ', ', nicht: ').replace(' = ', ', ').replace('–', ',').replace('—', ',').replace('…', ',').replace('/', ', ')
    for q in '„“”‚‘»«"': t = t.replace(q, '')
    t = re.sub(r'\(([^)]*)\)', r', \1,', t)
    for a, b in ABBR: t = re.sub(a, b, t)
    for a, b in LEX: t = re.sub(a, b, t)
    t = re.sub(r'\s+,', ',', t); t = re.sub(r',\s*,', ',', t); t = re.sub(r'^\s*,\s*|\s*,\s*$', '', t)
    return re.sub(r'\s+', ' ', t).strip()

def sentences(t):
    """[(sentence, end mark)] — end mark is . ? ! : or '' (no final punctuation); '¶' = end of a paragraph or line
    (texts with line breaks: lists a)…g), headings and paragraphs get a longer pause)."""
    out = []
    lines = [x for x in re.split(r'\n+', str(t)) if x.strip()]
    for li, line in enumerate(lines):
        parts = re.split(r'(?<!\d\.)(?<=[.!?])\s+(?=[A-ZÄÖÜ0-9])|(?<=:)\s+(?=[A-ZÄÖÜ])|(?<=[.!?])\s+(?=[a-j]\)\s)', norm(line))
        parts = [p.strip() for p in parts if p.strip()]
        for pi, p in enumerate(parts):
            mark = p[-1] if p[-1] in '.?!:' else ''
            out.append((p, '¶' if pi == len(parts) - 1 and li < len(lines) - 1 else mark))
    return out

def key(t):
    """Lookup key shared with the app (spKey in src/app.js)."""
    return re.sub(r'[\W_]+', ' ', unicodedata.normalize('NFC', str(t)).lower()).strip()

class Engine:
    def __init__(self, models=MODELS):
        from piper import PiperVoice, SynthesisConfig
        self.P, self.C, self.models, self.v, self.warned, self.seen = PiperVoice, SynthesisConfig, models, {}, set(), set()
        self._asr, self.stats, self.check, self.takes = None, [], True, 4  # check=False: one take, no recognition
    def voice(self, name):
        if name not in self.v:
            d, f, _ = VOICES[name]; p = os.path.join(self.models, d, f)
            if not os.path.exists(p): raise SystemExit(f'voice model missing: {p} (see tools/make_audio.py for the download)')
            self.v[name] = self.P.load(p, config_path=p + '.json')
        return self.v[name]

    def phonemes(self, v, text):
        idmap = v.config.phoneme_id_map; out = []
        pieces = re.split(r'\b(' + '|'.join(map(re.escape, IPA)) + r')\b', text)
        for i, piece in enumerate(pieces):
            if not piece.strip():
                if piece and out and out[-1] != ' ': out.append(' ')
                continue
            if i % 2:  # an IPA override
                if out and out[-1] != ' ': out.append(' ')
                out += list(unicodedata.normalize('NFD' if '̧' in idmap else 'NFC', IPA[piece]))
                continue
            for sent in v.phonemize(piece):
                if out and out[-1] not in ' ': out.append(' ')
                out += sent
            self.check_english(piece, v)
        # NB: the low voices were trained without the combining cedilla, so for them "ç" is written "c";
        # restoring "ç" made "ich/nicht/wichtig" worse (speech-recognition test 29.11.2026) → drop unknown marks
        return [p for p in out if p in idmap]

    def check_english(self, text, v):
        for w in re.findall(r"[\wÄÖÜäöüß'-]+", text):
            if w in self.seen or len(w) < 3: continue
            self.seen.add(w); ph = ''.join(''.join(s) for s in v.phonemize(w))
            if any(x in ph for x in ENGLISH):
                self.warned.add(w); print(f'\n  ! check pronunciation: {w} → {ph} (add to LEX/IPA in tools/tts.py)')

    def sentence(self, name, text, tempo=1.0, takes=None):
        """One sentence → float32 at the model's sample rate, trimmed and levelled.
        Piper is random: now and then a word comes out garbled. If speech recognition is available, every
        sentence of 4+ words is checked and re-recorded (up to `takes` times); the clearest take is kept."""
        v = self.voice(name); base = VOICES[name][2]; ns, nw = NOISE.get(name, (0.667, 0.85))
        ids = v.phonemes_to_ids(self.phonemes(v, text)); sr = v.config.sample_rate
        best, bw, takes = None, 9.0, takes or self.takes
        use = self.check and len(text.split()) >= 4 and self.asr()
        for k in range(takes if use else 1):
            a = level(trim(np.asarray(v.phoneme_ids_to_audio(ids, self.C(length_scale=base * tempo, noise_scale=ns, noise_w_scale=nw)), dtype=np.float32), sr))
            if not use: return a
            w = wer(text, self.hear(a, sr))
            if w < bw: best, bw = a, w
            if w <= 0.03: break
        self.stats.append(bw)
        if bw > 0.10: print(f'\n  ! still unclear ({bw:.2f}): {text[:90]}')
        return best

    def asr(self):
        if self._asr is None:
            self._asr = False
            try:
                import sherpa_onnx
                W = ASR_DIR
                if os.path.exists(os.path.join(W, 'small-encoder.int8.onnx')):
                    self._asr = sherpa_onnx.OfflineRecognizer.from_whisper(encoder=f'{W}/small-encoder.int8.onnx', decoder=f'{W}/small-decoder.int8.onnx',
                                                                          tokens=f'{W}/small-tokens.txt', language='de', task='transcribe', num_threads=4)
            except Exception as e:
                print('  (no speech-recognition check:', e, ')')
            if not self._asr: print('  (speech-recognition check off: whisper-small model not found)')
        return self._asr

    def hear(self, a, sr):
        x = a if sr == 16000 else np.interp(np.linspace(0, len(a) - 1, int(len(a) * 16000 / sr)), np.arange(len(a)), a).astype(np.float32)
        x = np.concatenate([x, np.zeros(24000, dtype=np.float32)])  # whisper here allows ~6 tokens per second of audio: pad short clips
        st = self._asr.create_stream(); st.accept_waveform(16000, x); self._asr.decode_stream(st); return st.result.text

    def turn(self, spec, text, seed='', kind='talk'):
        """A whole turn (several sentences with natural pauses) → float32 at SR."""
        name, _, pitch = spec.partition(':'); pitch = float(pitch or 1.0)
        v = self.voice(name); sr = v.config.sample_rate
        rng = random.Random(hashlib.md5((spec + seed + text).encode()).hexdigest())
        sents = sentences(text); parts = []
        for i, (s, mark) in enumerate(sents):
            tempo = 1.0 + rng.uniform(-0.04, 0.04) if kind == 'talk' else 1.04
            if kind == 'talk' and len(s.split()) > 22: tempo += 0.02  # long sentences are spoken a bit faster
            parts.append(self.sentence(name, s, tempo))
            if i + 1 < len(sents): parts.append(np.zeros(int(sr * pause(mark, s, rng)), dtype=np.float32))
        x = np.concatenate(parts) if parts else np.zeros(1, dtype=np.float32)
        return resample(x, sr, pitch)

_E = 'null eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn sechzehn siebzehn achtzehn neunzehn'.split()
_Z = {2: 'zwanzig', 3: 'dreißig', 4: 'vierzig', 5: 'fünfzig', 6: 'sechzig', 7: 'siebzig', 8: 'achtzig', 9: 'neunzig'}
def _num(n):
    if n < 20: return _E[n]
    if n < 100: return ('' if n % 10 == 0 else ('ein' if n % 10 == 1 else _E[n % 10]) + 'und') + _Z[n // 10]
    if n < 1000: return ('ein' if n // 100 == 1 else _E[n // 100]) + 'hundert' + ('' if n % 100 == 0 else _num(n % 100))
    return str(n)

def _letters(t):
    t = re.sub(r'\d+', lambda m: _num(int(m.group())), norm(t).lower())
    return re.sub(r'[^a-zäöüß]', '', t)

def wer(ref, hyp):
    """Character error rate on letters only (ignores spaces, so 'Nirgendspflicht' = 'nirgends Pflicht');
    the recognised text is respelled like the script (Clips → Klipps) and digits are read as words."""
    r, h = _letters(ref), _letters(hyp)
    if not r: return 0.0
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        p = d[:]; d[0] = i
        for j in range(1, len(h) + 1): d[j] = min(p[j] + 1, d[j - 1] + 1, p[j - 1] + (r[i - 1] != h[j - 1]))
    return d[len(h)] / len(r)

def trim(a, sr, pre=0.04, post=0.07):
    fr = max(1, int(sr * 0.01)); n = len(a) // fr
    if n < 3: return a
    e = np.sqrt((a[:n * fr].reshape(n, fr) ** 2).mean(1)); thr = max(0.004, 0.03 * e.max())
    on = np.where(e > thr)[0]
    if not len(on): return a
    s = max(0, on[0] * fr - int(sr * pre)); t = min(len(a), (on[-1] + 1) * fr + int(sr * post))
    out = a[s:t].copy(); f = min(len(out) // 4, int(sr * 0.01))
    if f > 0: out[:f] *= np.linspace(0, 1, f); out[-f:] *= np.linspace(1, 0, f)
    return out

def level(a, target=0.10):
    fr = 256; n = len(a) // fr
    if n < 2: return a
    e = np.sqrt((a[:n * fr].reshape(n, fr) ** 2).mean(1)); act = e[e > 0.2 * e.max()]
    rms = float(np.sqrt((act ** 2).mean())) if len(act) else 0
    if rms < 1e-4: return a
    g = min(target / rms, 0.95 / max(1e-4, float(np.abs(a).max())))
    return a * g

def pause(mark, sent, rng):
    """Silence after a sentence inside one turn — what a speaker needs to breathe and think."""
    if mark == '¶': return 0.85 + rng.uniform(0, 0.2)
    if mark == ':': p = 0.28 + rng.uniform(0, 0.12)
    elif mark == '?': p = 0.55 + rng.uniform(0, 0.22)
    else: p = 0.42 + rng.uniform(0, 0.26)
    if len(sent.split()) >= 16: p += 0.08
    return p

def resample(x, sr, pitch=1.0):
    """Model rate → SR; pitch factor via asetrate + atempo (duration unchanged)."""
    if sr == SR and abs(pitch - 1) < 1e-3: return x
    af = f'aresample={SR}' if abs(pitch - 1) < 1e-3 else f'asetrate={int(sr * pitch)},aresample={SR},atempo={1 / pitch:.4f}'
    with tempfile.TemporaryDirectory() as td:
        i, o = os.path.join(td, 'i.f32'), os.path.join(td, 'o.f32')
        x.astype(np.float32).tofile(i)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'f32le', '-ar', str(sr), '-ac', '1', '-i', i, '-af', af, '-f', 'f32le', '-ac', '1', '-ar', str(SR), o], check=True)
        return np.fromfile(o, dtype=np.float32)

def silence(s): return np.zeros(int(SR * s), dtype=np.float32)

def chime():
    """Neutral two-tone signal (like the signal before and after a recording in the exam)."""
    out = []
    for f in (880.0, 659.25):
        t = np.arange(int(SR * 0.42)) / SR
        out.append((0.22 * np.sin(2 * np.pi * f * t) + 0.05 * np.sin(4 * np.pi * f * t)) * np.exp(-t * 6.5) * np.minimum(1, t * 200))
    return np.concatenate([out[0][:int(SR * 0.30)], out[1]]).astype(np.float32)

def room(n, seed=7, level_db=-60):
    """Very quiet room tone, so that pauses are not 'dead' digital silence."""
    r = np.random.default_rng(seed); w = r.standard_normal(n).astype(np.float32)
    b = np.cumsum(w); b -= np.convolve(b, np.ones(2205) / 2205, mode='same')  # brown noise without drift
    b /= max(1e-6, float(np.sqrt((b ** 2).mean())))
    return b * (10 ** (level_db / 20))

def write_mp3(x, path, kbps=64):
    x = np.clip(x, -0.98, 0.98)
    with tempfile.TemporaryDirectory() as td:
        i = os.path.join(td, 'x.f32'); x.astype(np.float32).tofile(i)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'f32le', '-ar', str(SR), '-ac', '1', '-i', i, '-codec:a', 'libmp3lame', '-b:a', f'{kbps}k', '-ac', '1', path], check=True)
