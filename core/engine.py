"""Stickman Studio engine: script (+ optional audio) -> finished stick figure video."""
import json, math, os, random, re, shutil, subprocess, sys, tempfile, uuid, wave
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from core import scene as scene_mod
from core import voice_lines
from core import timeline as timeline_mod
from core import sfx as sfx_mod
from core import fx as fx_mod
from core import camera as camera_mod
from core import face as face_mod
from core import gesture as gesture_mod

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SR = 24000

# ------------------------------------------------------------------ helpers
def ffmpeg_exe():
    p = shutil.which("ffmpeg")
    if p: return p
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()

def run(cmd):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NOWIN)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg error: " + r.stderr.decode(errors="ignore")[-600:])

def to_wav(src, dst, sr=SR):
    run([ffmpeg_exe(), "-y", "-loglevel", "error", "-i", src, "-ac", "1", "-ar", str(sr), dst])

def read_wav(path):
    with wave.open(path) as w:
        sr = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    return sr, x

def write_wav(path, sr, x):
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())

def clamp(v, a, b): return max(a, min(b, v))

def hex_rgb(h):
    h = h.lstrip("#"); return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

POSES = {"normal": "n", "question": "q", "excited": "ex"}

def split_script(text):
    text = re.sub(r"[ \t]+", " ", text.strip())
    out = []
    for p in re.split(r"(?<=[.!?\u06d4\u061f])\s+|\n+", text):
        p = p.strip()
        while len(p) > 130:
            c = max(p.rfind(",", 0, 130), p.rfind("\u060c", 0, 130), p.rfind(" ", 0, 130))
            if c < 40: c = 130
            out.append(p[:c].strip(" ,\u060c")); p = p[c:].strip(" ,\u060c")
        if p: out.append(p)
    return out

# ------------------------------------------------------------------ voices
def synth_pyttsx3(sents, voice, speed, files):
    import pyttsx3
    eng = pyttsx3.init(); eng.setProperty("rate", int(175 * speed))
    for s, f in zip(sents, files): eng.save_to_file(s, f)
    eng.runAndWait()

def tts_build(sents, voice, speed, tmp):
    """Synthesize sentence by sentence using the offline voice, returning audio array + (start, end) per sentence."""
    if voice != "offline":
        raise RuntimeError(
            f"Unsupported voice '{voice}'. Edge TTS has been removed; use an ElevenLabs voice ('eleven:<voice_id>'), 'offline', 'silent', or your own audio file."
        )
    files = [os.path.join(tmp, f"s{i}.wav") for i in range(len(sents))]
    synth_pyttsx3(sents, voice, speed, files)
    parts, timings, t = [np.zeros(int(SR * 0.4), dtype=np.float32)], [], 0.4
    gap = np.zeros(int(SR * 0.25), dtype=np.float32)
    for i, f in enumerate(files):
        if not os.path.exists(f) or os.path.getsize(f) == 0:
            raise RuntimeError("Offline voice generation failed (no audio created).")
        w = os.path.join(tmp, f"w{i}.wav"); to_wav(f, w)
        _, x = read_wav(w); d = len(x) / SR
        timings.append((t, t + d)); parts += [x, gap]; t += d + 0.25
    parts.append(np.zeros(int(SR * 0.35), dtype=np.float32))
    return np.concatenate(parts), timings

def speech_blocks(audio_path, total, noise_db=-35, min_silence=0.25):
    """[(start, end)] of the speech in one finished audio file, found from the pauses (ffmpeg silencedetect).
    Returns [] when ffmpeg cannot read it."""
    try:
        r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-nostats", "-i", audio_path, "-af",
                            f"silencedetect=noise={noise_db}dB:d={min_silence}", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError):
        return []
    return voice_lines.silence_blocks(r.stderr or "", total)

def tts_eleven_build(sents, voice_id, duration, tmp, cfg, progress=None, scenes=None, pauses=None):
    """ElevenLabs voice: one clip per line, each billed once (cached afterwards). The start and end of a line are the
    exact length of its decoded clip, so no speech recognition or silence detection is needed.

    cfg (all optional): role_voices / narrator_voice (project voice map, see voice_lines.pick_voice), speaker_voices
    (saved character voices), line_settings, line_gap (seconds between lines; 0.25 when absent, as it always was),
    natural_timing (True: speak at the natural speed and let the video follow the audio, instead of squeezing the
    voice by up to 35% to fit `duration`). `pauses` = extra silence after a line (from voice_lines.clean_line)."""
    from core import tts_eleven
    P = progress or (lambda f, m: None)
    lead, tail = 0.4, 0.35
    gap_s = voice_lines.clean_gap(cfg.get("line_gap"), 0.25) if cfg.get("line_gap") is not None else 0.25
    gaps = [voice_lines.line_gap((pauses[i] if pauses and i < len(pauses) else None), gap_s) for i in range(len(sents))]
    natural, chars = [], {"new": 0, "cached": 0}
    tts_eleven.pop_notes()  # forget messages of earlier renders
    routes = cfg.get("speaker_voices") if isinstance(cfg.get("speaker_voices"), dict) else {}
    for i, s in enumerate(sents):
        P(.03 + .15 * i / max(1, len(sents)), f"ElevenLabs voice {i + 1}/{len(sents)}...")
        scene = scenes[i] if scenes and i < len(scenes) else {}
        route = voice_lines.pick_voice(scene, cfg, routes, voice_id)
        try:
            if not route.get("voice_id"):
                raise tts_eleven.ElevenError(f"No voice is set for {scene.get('role') or scene.get('speaker_id') or 'this line'}.")
            line_voice = tts_eleven.check_voice_id(str(route.get("voice_id") or ""))
            line_model = str(route.get("model") or "").strip() or None
            line_settings = route.get("settings") if isinstance(route.get("settings"), dict) else None
            per_line = cfg.get("line_settings")       # VoiceCaster's delivery for this line (already includes the character's own)
            if isinstance(per_line, list) and i < len(per_line) and isinstance(per_line[i], dict):
                line_settings = per_line[i]
            path, cached = tts_eleven.synth_cached(cfg, line_voice, s, line_model, line_settings or None)
        except tts_eleven.ElevenError as e:           # quota, rate limit, rejected voice: stop cleanly, finished lines stay saved
            raise tts_eleven.VoiceBatchStopped(i + 1, len(sents), str(e), e.status_code) from e
        chars["cached" if cached else "new"] += len(s)
        w = os.path.join(tmp, f"e{i}.wav"); to_wav(path, w)
        natural.append(read_wav(w)[1])
    speech = sum(len(x) for x in natural) / SR
    room = duration - (lead + tail + sum(gaps))
    if cfg.get("natural_timing"):
        f = 1.0
    else:
        f = clamp(speech / room, .75, 1.35) if room > 0.5 else 1.35  # >1 = faster
        if abs(f - 1) < .03: f = 1.0
    parts, timings, t = [np.zeros(int(SR * lead), dtype=np.float32)], [], lead
    for i, x in enumerate(natural):
        if f != 1.0:
            a, b = os.path.join(tmp, f"n{i}.wav"), os.path.join(tmp, f"t{i}.wav")
            write_wav(a, SR, x); run([ffmpeg_exe(), "-y", "-loglevel", "error", "-i", a, "-filter:a", f"atempo={f:.4f}", b])
            x = read_wav(b)[1]
        d = len(x) / SR; timings.append((t, t + d)); parts += [x, np.zeros(int(SR * gaps[i]), dtype=np.float32)]; t += d + gaps[i]
    parts.append(np.zeros(int(SR * tail), dtype=np.float32))
    chars["notes"] = tts_eleven.pop_notes()
    return np.concatenate(parts), timings, f, chars

# ------------------------------------------------------------------ envelope
def envelope(x, sr, fps, n):
    hop = sr / fps
    e = np.array([np.sqrt(np.mean(x[int(i * hop):max(int((i + 1) * hop), int(i * hop) + 1)] ** 2) + 1e-12) for i in range(n)])
    e = np.clip(e / (np.percentile(e, 95) + 1e-9), 0, 1)
    return np.convolve(e, [.25, .5, .25], mode="same")

WHISPER_MODELS = ("tiny", "base", "small", "medium", "large-v3-turbo")
_WHISPER_CACHE = {}
_WHISPER_DEVICE = {}
WHISPER_REPOS = {m: f"Systran/faster-whisper-{m}" for m in WHISPER_MODELS}
WHISPER_REPOS["large-v3-turbo"] = "mobiuslabsgmbh/faster-whisper-large-v3-turbo"

def cached_whisper_models():
    """Model sizes already in the Hugging Face cache (never downloads anything)."""
    hub = os.environ.get("HF_HUB_CACHE") or os.path.join(
        os.environ.get("HF_HOME") or os.path.join(os.path.expanduser("~"), ".cache", "huggingface"), "hub")
    found = []
    for size, repo in WHISPER_REPOS.items():
        snaps = os.path.join(hub, "models--" + repo.replace("/", "--"), "snapshots")
        if os.path.isdir(snaps) and any(os.path.isfile(os.path.join(snaps, d, "model.bin")) for d in os.listdir(snaps)):
            found.append(size)
    return found

def _load_whisper_model(model_size="small", log=None, cpu_only=False):
    from faster_whisper import WhisperModel
    size = model_size if model_size in WHISPER_MODELS else "small"
    if size in _WHISPER_CACHE and not cpu_only:
        return _WHISPER_CACHE[size]
    attempts = [("cuda", "int8_float16"), ("cuda", "float16"), ("cuda", "float32"), ("cpu", "int8")]
    if cpu_only:
        attempts = attempts[-1:]
    last_err = None
    for dev, ct in attempts:
        try:
            if log: log(f"Loading Whisper '{size}' on {dev} ({ct})...")
            m = WhisperModel(size, device=dev, compute_type=ct)
            _WHISPER_CACHE[size] = m
            _WHISPER_DEVICE[size] = dev
            return m
        except Exception as e:
            last_err = e
            continue
    raise RuntimeError(f"Could not load Whisper model '{size}': {last_err}")

def _infer_pose(text):
    t = text.rstrip()
    if t.endswith(("?", "\u061f")): return "question"
    if t.endswith("!"): return "excited"
    return "normal"

def transcribe_audio(path, model_size="small", language=None, max_words=7, log=None):
    """Transcribe audio with faster-whisper into timed stickman scenes."""
    if not path or not os.path.exists(path):
        raise RuntimeError("Audio file not found for Whisper transcription.")
    try:
        m = _load_whisper_model(model_size, log=log)
    except ImportError:
        raise RuntimeError("faster-whisper is not installed. Run: pip install faster-whisper")
    lang = (language or "").strip() or None
    if log: log("Transcribing audio with Whisper...")
    def attempt(model):
        # segments are lazy: list() is where decoding (and missing CUDA DLLs) actually fail
        try:
            segs, info = model.transcribe(path, language=lang, vad_filter=True, word_timestamps=True)
            return list(segs), info
        except Exception:
            segs, info = model.transcribe(path, language=lang, word_timestamps=False)
            return list(segs), info

    try:
        segs, info = attempt(m)
    except Exception as e:
        size = model_size if model_size in WHISPER_MODELS else "small"
        if _WHISPER_DEVICE.get(size) == "cpu":
            raise
        if log: log(f"Whisper failed on GPU ({e}). Retrying on CPU...")
        _WHISPER_CACHE.pop(size, None)
        segs, info = attempt(_load_whisper_model(size, log=log, cpu_only=True))

    scenes = []
    for s in segs:
        words = getattr(s, "words", None) or []
        if words:
            chunk = []
            c_start = None
            for w in words:
                wt = (w.word or "").strip()
                if not wt: continue
                if c_start is None: c_start = float(w.start)
                chunk.append(wt)
                c_end = float(w.end)
                end_punct = wt.endswith((".", "!", "?", "\u06d4", "\u061f"))
                if len(chunk) >= max_words or (end_punct and len(chunk) >= 3):
                    txt = " ".join(chunk).strip()
                    scenes.append({"text": txt, "start": round(c_start, 3), "end": round(max(c_end, c_start + 0.2), 3),
                                   "theme": "auto", "pose": _infer_pose(txt)})
                    chunk, c_start = [], None
            if chunk:
                txt = " ".join(chunk).strip()
                c_end = float(getattr(s, "end", c_start + 0.5))
                scenes.append({"text": txt, "start": round(c_start, 3), "end": round(max(c_end, c_start + 0.2), 3),
                               "theme": "auto", "pose": _infer_pose(txt)})
        else:
            txt = (s.text or "").strip()
            if txt:
                scenes.append({"text": txt, "start": round(float(s.start), 3), "end": round(max(float(s.end), float(s.start) + 0.2), 3),
                               "theme": "auto", "pose": _infer_pose(txt)})

    return {
        "language": getattr(info, "language", lang or "unknown"),
        "duration": round(float(getattr(info, "duration", 0.0)), 2),
        "scenes": scenes,
    }

def whisper_segments(path, log, model_size="small", language=None, errors=None):
    try:
        res = transcribe_audio(path, model_size=model_size, language=language, log=log)
        return [(sc["start"], sc["end"], sc["text"]) for sc in res["scenes"]]
    except Exception as e:
        if log: log(f"Auto captions skipped ({e}).")
        if errors is not None: errors.append(str(e))
        return []

# ------------------------------------------------------------------ look
THEMES = {"rain": dict(top=(90, 105, 125), bot=(150, 165, 180), win=(230, 215, 150), bld=(95, 100, 110)),
          "day": dict(top=(110, 180, 235), bot=(200, 230, 250), win=(190, 220, 240), bld=(130, 140, 155)),
          "night": dict(top=(15, 18, 45), bot=(50, 55, 95), win=(250, 220, 120), bld=(30, 32, 50))}
KEYS = {"rain": r"rain|london|uk\b|britain|british|england|sad|alone|cold|storm|grey|gray|baarish|barish|udaas",
        "night": r"night|dark|sleep|ghost|horror|mystery|scary|moon|dream|raat|andhera",
        "day": r"sun|happy|morning|summer|success|money|win|bright|day\b|subah|khush"}

def pick_theme(sentence, prev):
    s = sentence.lower()
    for th, pat in KEYS.items():
        if re.search(pat, s): return th
    return prev

def load_font(sz):
    for p in ["C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"]:
        try: return ImageFont.truetype(p, max(8, int(sz)))
        except Exception: pass
    return ImageFont.load_default()

class Renderer:
    def __init__(self, W, H, title, sub, captions, style=None, cap_scale=1.0):
        self.W, self.H, self.title, self.sub, self.captions = W, H, title, sub, captions
        st = style or {}
        self.col = hex_rgb(st.get("color", "#0f0f0f")); self.hat = st.get("hat", "none"); self.glasses = bool(st.get("glasses", False))
        self.S = W / 1080.0 if H >= W else H / 1080.0 * 0.9
        self.vertical = H >= W
        S = self.S
        self.Ft, self.Fs, self.Fc, self.Fq = load_font(90 * S), load_font(46 * S), load_font(58 * S * cap_scale), load_font(110 * S)
        random.seed(7)
        self.stars = [(random.randint(0, W), random.randint(0, int(H * .5)), random.randint(2, 4)) for _ in range(70)]
        self.drops = [[random.randint(0, W), random.randint(0, H), random.randint(25, 45)] for _ in range(150)]
        self.sky = {}
        for k, th in THEMES.items():
            im = Image.new("RGB", (W, H)); d = ImageDraw.Draw(im)
            for y in range(H):
                t = y / H; d.line([0, y, W, y], fill=tuple(int(th["top"][i] + (th["bot"][i] - th["top"][i]) * t) for i in range(3)))
            self.sky[k] = im

    def r(self, v): return int(v * self.S)

    def man(self, d, cx, gy, t, e, talk, i, kind):
        r = self.r; col = self.col; lw = max(4, r(9))
        jump = abs(math.sin(t * .3)) * r(45) if (kind == "ex" and talk) else 0
        gy -= jump
        sw = 0 if talk else math.sin(t * .45) * r(50)
        bob = 0 if talk else abs(math.sin(t * .45)) * r(8)
        hy = gy - r(300) - bob; sh = hy + r(80)
        d.line([cx, hy + r(38), cx, hy + r(170)], fill=col, width=lw)
        d.line([cx, hy + r(170), cx - sw - r(20), gy - bob], fill=col, width=lw)
        d.line([cx, hy + r(170), cx + sw + r(20), gy - bob], fill=col, width=lw)
        if talk and kind == "ex":
            d.line([cx, sh, cx - r(85), sh - r(90) - e * r(30)], fill=col, width=lw)
            d.line([cx, sh, cx + r(85), sh - r(90) - e * r(30)], fill=col, width=lw)
        elif talk and kind == "q":
            d.line([cx, sh, cx + r(45), sh + r(40)], fill=col, width=lw); d.line([cx + r(45), sh + r(40), cx + r(22), hy + r(48)], fill=col, width=lw)
            d.line([cx, sh, cx - r(60), sh + r(70)], fill=col, width=lw)
            d.text((cx + r(70), hy - r(120)), "?", font=self.Fq, fill=(255, 220, 60), stroke_width=r(5), stroke_fill=col)
        elif talk:
            g = math.sin(t * .9) * r(30) * (.4 + e)
            d.line([cx, sh, cx - r(70) - g, sh + r(40) - e * r(60)], fill=col, width=lw)
            d.line([cx, sh, cx + r(70) + g, sh + r(30) - e * r(80)], fill=col, width=lw)
        else:
            d.line([cx, sh, cx + sw * .8, sh + r(65)], fill=col, width=lw); d.line([cx, sh, cx - sw * .8, sh + r(65)], fill=col, width=lw)
        d.ellipse([cx - r(42), hy - r(42), cx + r(42), hy + r(42)], fill="white", outline=col, width=lw)
        for ex in (-r(15), r(15)):
            if (i % 90) < 3: d.line([cx + ex - r(6), hy - r(8), cx + ex + r(6), hy - r(8)], fill=col, width=r(4))
            else: d.ellipse([cx + ex - r(5), hy - r(13), cx + ex + r(5), hy - r(3)], fill=col)
        mo = r(4) + e * r(20) if talk else r(3)
        d.ellipse([cx - r(13), hy + r(14), cx + r(13), hy + r(14) + mo], fill=(150, 30, 30) if talk else col)
        if self.glasses:
            for ex in (-r(15), r(15)): d.ellipse([cx + ex - r(14), hy - r(22), cx + ex + r(14), hy + r(6)], outline=col, width=r(4))
            d.line([cx - r(1), hy - r(10), cx + r(1), hy - r(10)], fill=col, width=r(4))
        if self.hat == "top":
            d.rectangle([cx - r(58), hy - r(46), cx + r(58), hy - r(36)], fill=col); d.rectangle([cx - r(36), hy - r(105), cx + r(36), hy - r(40)], fill=col)
            d.rectangle([cx - r(36), hy - r(62), cx + r(36), hy - r(52)], fill=(190, 40, 40))
        elif self.hat == "cap":
            d.pieslice([cx - r(44), hy - r(48), cx + r(44), hy + r(20)], 180, 360, fill=(200, 35, 35)); d.rectangle([cx, hy - r(10), cx + r(60), hy - r(2)], fill=(150, 20, 20))
        elif self.hat == "party":
            d.polygon([(cx - r(30), hy - r(38)), (cx + r(30), hy - r(38)), (cx, hy - r(110))], fill=(240, 190, 40), outline=col)
            d.ellipse([cx - r(8), hy - r(122), cx + r(8), hy - r(106)], fill=(220, 50, 120))

    def wrap(self, d, text, f, maxw):
        words = (text or "").split()
        if not words: return []
        lines, cur = [], ""
        for w in words:
            tst = (cur + " " + w).strip()
            if d.textlength(tst, font=f) <= maxw: cur = tst
            else:
                if cur: lines.append(cur)
                cur = w
        if cur: lines.append(cur)
        return lines

    def frame(self, i, now, e, talk, theme, text, kind, fade, speaker=0, look=None, props=(), cast_present=None, fx=None, camera=None, face=None, gesture=None, light=None):
        # (props and the extended cast are only drawn by the storybook look)
        # the classic stickman only knows rain / day / night: a v2 `look` is mapped down to the nearest one
        if look: theme = scene_mod.legacy_theme(scene_mod.Look(*look))
        W, H, r = self.W, self.H, self.r
        th = THEMES[theme]; img = self.sky[theme].copy(); d = ImageDraw.Draw(img)
        if theme == "night":
            for sx, sy, ss in self.stars: d.ellipse([sx, sy, sx + ss, sy + ss], fill="white")
            d.ellipse([W - r(260), int(H * .2), W - r(160), int(H * .2) + r(100)], fill=(240, 240, 215))
        if theme == "day": d.ellipse([r(120), int(H * .22), r(260), int(H * .22) + r(140)], fill=(255, 225, 90))
        sp = .6 if talk else 1.0
        off = int(i * 2 * sp) % r(400); top = int(H * .60)
        for k in range(-1, int(W / r(400)) + 3):
            bx = k * r(400) - off
            d.rectangle([bx, top, bx + r(300), int(H * .78)], fill=th["bld"])
            for rr in range(6):
                for cc in range(3):
                    lit = (rr + cc + k) % 3
                    d.rectangle([bx + r(30 + cc * 90), top + r(30 + rr * 50), bx + r(70 + cc * 90), top + r(60 + rr * 50)],
                                fill=th["win"] if lit else tuple(max(0, v - 30) for v in th["bld"]))
        off2 = int(i * 5 * sp) % r(520)
        for k in range(-1, int(W / r(520)) + 3):
            bx = k * r(520) - off2; d.rectangle([bx, int(H * .69), bx + r(420), int(H * .81)], fill=(120, 85, 70))
        d.rectangle([0, int(H * .78), W, H], fill=(55, 55, 60)); d.rectangle([0, int(H * .78), W, int(H * .78) + r(70)], fill=(150, 150, 150))
        ld = int(i * 10 * sp) % r(200)
        for k in range(-1, int(W / r(200)) + 3): d.rectangle([k * r(200) - ld, int(H * .91), k * r(200) + r(110) - ld, int(H * .91) + r(14)], fill=(230, 230, 230))
        self.man(d, int(W * .42), int(H * .78) + r(25), i, e, talk, i, kind)
        if theme == "rain":
            for dr in self.drops:
                dr[1] = (dr[1] + r(38)) % H; dr[0] = (dr[0] - r(8)) % W
                d.line([dr[0], dr[1], dr[0] - r(8), dr[1] + r(dr[2])], fill=(200, 215, 235), width=2)
        if self.title: d.text((W // 2, int(H * .12)), self.title, font=self.Ft, fill="white", anchor="mm", stroke_width=r(6), stroke_fill=(20, 20, 30))
        if self.sub: d.text((W // 2, int(H * .12) + r(100)), self.sub, font=self.Fs, fill=(255, 230, 120), anchor="mm", stroke_width=r(4), stroke_fill=(20, 20, 30))
        if self.captions and text:
            y = int(H * (.40 if self.vertical else .84))
            for ln in self.wrap(d, text, self.Fc, W - r(160)):
                d.text((W // 2, y), ln, font=self.Fc, fill="white", anchor="mm", stroke_width=r(6), stroke_fill=(0, 0, 0)); y += r(75)
        if fade > 0: img = Image.blend(img, Image.new("RGB", (W, H), (0, 0, 0)), min(1, fade))
        return img

def make_renderer(W, H, title, sub, captions, style=None, cap_scale=1.0):
    """Classic stickman, or the storybook look when style = {"look": "storybook"}."""
    if (style or {}).get("look") == "storybook":
        from core.storybook import StorybookRenderer
        return StorybookRenderer(W, H, title, sub, captions, style, cap_scale)
    return Renderer(W, H, title, sub, captions, style, cap_scale)

def _shot_items(plan, timings, total, field, what):
    """The `field` items (sfx cues or fx) of a scene plan, in time order, plus notes about dropped ones.
    An item belongs to a shot (all its lines); it must start inside the shot's time on the audio, else it is dropped."""
    shots, notes = {}, []
    for sc, (a, b) in zip(plan, timings):
        if not sc.get(field): continue
        k = sc.get("shot") or id(sc)
        w = shots.setdefault(k, {"items": sc[field], "a": a, "b": b})
        w["a"], w["b"] = min(w["a"], a), max(w["b"], b)
    out = []
    for k, w in shots.items():
        kept = sfx_mod.in_window(w["items"], w["a"], min(w["b"], total), notes, f"shot {k}", what)
        out += [c for c in kept if c["at"] < total]
    out.sort(key=lambda c: c["at"])
    return out, notes

def label_place(lb, size, moment, cache):
    """Where a label goes in this moment: an explicit place is kept; `auto` avoids the heads of the characters on screen and the caption."""
    if lb["pos"] in fx_mod.LABEL_Y: return lb["pos"]
    from core import layout
    from core.agents import vocab
    ids = list(vocab.CAST)
    sp = ids[moment.speaker] if 0 <= int(moment.speaker or 0) < len(ids) else ids[0]
    key = (tuple(moment.cast_present) if moment.cast_present is not None else None, sp, moment.text)
    if key not in cache:
        cast = list(moment.cast_present) if moment.cast_present is not None else [sp]
        heads = [c["head"] for c in layout.character_boxes(cast, sp, size)] if (moment.cast_present is None or cast) else []
        cap = layout.caption_box(moment.text, size)
        cache[key] = (heads, cap["box"] if cap else None)
    heads, cap = cache[key]
    return fx_mod.place_label(lb["text"], size, "auto", heads, cap)

def sfx_cues_for(plan, timings, total):
    """The sound-effect cues of a scene plan: [{"id","at","vol"}] in time order, plus notes about dropped ones."""
    out, notes = _shot_items(plan, timings, total, "sfx", "sound")
    if len(out) > sfx_mod.MAX_CUES: notes.append(f"only the first {sfx_mod.MAX_CUES} effects are used"); out = out[:sfx_mod.MAX_CUES]
    return out, notes

def fx_for(plan, timings, total):
    """The camera effects (punch, shake) of a scene plan in time order, plus notes about dropped ones."""
    return _shot_items(plan, timings, total, "fx", "effect")

def face_kw(m, now):
    """{"face": (speaker's face, the others' face)} for a moment whose scene asks for faces, else {} (the picture is unchanged)."""
    out = {}
    if m.face:
        out["face"] = (face_mod.at(m.face, m.beats, now), face_mod.at(m.face, (), now))
    pose = gesture_mod.at(m.gestures, now) if m.gestures else None
    if pose:
        out["gesture"] = pose
    if m.light:
        out["light"] = m.light
    return out


LOUDNESS_DEFAULT = -16.0           # LUFS: a common level for online video (speech sounds neither faint nor shouted)


def loud_filter(target, measured=None):
    """ffmpeg's loudness normaliser to `target` LUFS (true peak at most -1.5 dB), then back to a normal sample rate (loudnorm works at 192 kHz).
    With `measured` (the numbers of a first pass over the same sound) the gain is fixed (linear), which lands on the target exactly."""
    f = f"loudnorm=I={float(target):.1f}:TP=-1.5:LRA=11"
    if measured:
        f += (f":measured_I={measured['input_i']}:measured_TP={measured['input_tp']}:measured_LRA={measured['input_lra']}"
              f":measured_thresh={measured['input_thresh']}:offset={measured['target_offset']}:linear=true")
    return f + ",aresample=48000"


def measure_loudness(inputs, graph, target, total):
    """First pass: run the finished audio (the same filter graph the video gets, minus the normaliser) through loudnorm and read what it
    measured. `inputs` are the audio inputs after a dummy input 0 (the video's place); `graph` ends in [a] or is None for a plain [1:a].
    -> the numbers, or None if ffmpeg could not measure (then the single-pass normaliser is used)."""
    head = (graph[:-3] + "[pre];[pre]") if graph else "[1:a]"
    cmd = [ffmpeg_exe(), "-hide_banner", "-nostats", "-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=48000:cl=mono", *inputs,
           "-filter_complex", f"{head}loudnorm=I={float(target):.1f}:TP=-1.5:LRA=11:print_format=json[o]", "-map", "[o]", "-f", "null", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, creationflags=NOWIN)
        got = json.loads(r.stderr[r.stderr.rindex("{"):r.stderr.rindex("}") + 1])
        return got if all(k in got for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")) and float(got["input_i"]) > -70 else None
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None


def sfx_filter(cues, first, base, mix):
    """ffmpeg filter graph: the voice (and music, built by `base`) plus every cue delayed to its second. Ends in [a].
    Each cue is padded with silence so all inputs stay active, which keeps amix's 1/N scaling constant; volume=N undoes it."""
    n, parts = len(cues), []
    for j, c in enumerate(cues):
        ms = int(round(c["at"] * 1000))
        vol = clamp(float(c.get("vol", sfx_mod.DEFAULT_VOL)) * clamp(float(mix), 0.0, 1.0), 0.0, 1.0)
        parts.append(f"[{first + j}:a]volume={vol:.4f},adelay={ms}|{ms},apad[x{j}]")
    head = (base + "[v0];[v0]") if base else "[1:a]"
    ins = "".join(f"[x{j}]" for j in range(n))
    parts.append(f"{head}{ins}amix=inputs={n + 1}:duration=first:dropout_transition=0,volume={n + 1}[a]")
    return ";".join(parts)

# ------------------------------------------------------------------ main
def generate(script, out, duration=60, audio=None, voice="silent", theme="auto",
             size=(1080, 1920), fps=30, title="", sub="", captions=True, progress=None,
             scenes=None, style=None, music=None, music_vol=0.15, cap_scale=1.0,
             use_whisper=False, whisper_model="small", whisper_lang=None, tts_cfg=None, sfx_vol=sfx_mod.DEFAULT_MIX, loudness=None):
    P = progress or (lambda f, m: None)
    W, H = (int(v) // 2 * 2 for v in size)  # libx264 needs even dimensions
    if not (64 <= W <= 4096 and 64 <= H <= 4096): raise RuntimeError("Video size must be between 64 and 4096 pixels.")
    fps, duration = int(fps), float(duration)
    if not 1 <= fps <= 60: raise RuntimeError("FPS must be between 1 and 60.")
    if not 1 <= duration <= 3600: raise RuntimeError("Duration must be between 1 and 3600 seconds.")
    outp = os.path.abspath(out)
    if os.path.splitext(outp)[1].lower() not in (".mp4", ".mov", ".mkv"): outp += ".mp4"
    for src in (audio, music):
        if src and os.path.exists(src) and os.path.exists(outp) and os.path.samefile(src, outp):
            raise RuntimeError("Output file must be different from the input audio and music files.")
    tmp = tempfile.mkdtemp(prefix="stickman_")
    try:
        script = (script or "").strip()
        plan = None
        if scenes:
            plan = [sc for sc in scenes if (sc.get("text") or "").strip()]
            if audio and plan and all(sc.get("start") is not None for sc in plan):
                plan.sort(key=lambda sc: float(sc["start"]))  # the render loop needs time order
            sents = [sc["text"].strip() for sc in plan]; script = " ".join(sents)
        else:
            sents = split_script(script)
        if not sents and not audio: raise RuntimeError("Please enter a script or choose an audio file.")
        cleaned = [voice_lines.clean_line(x) for x in sents]
        for k_, (spoken, _) in enumerate(cleaned):
            if not spoken: raise RuntimeError(f"Line {k_ + 1} has only a pause marker. Put [pause] at the end of the line before it.")
        sents, pauses = [c[0] for c in cleaned], [c[1] for c in cleaned]   # captions and voices never show or say a [pause] tag
        msg = ""
        # ---- 1. audio + timings
        if audio:
            P(.02, "Reading audio...")
            w = os.path.join(tmp, "in.wav"); to_wav(audio, w); sr0, x = read_wav(w)
            total = max(0.1, len(x) / sr0)
            n = max(1, int(math.ceil(total * fps))); env = envelope(x, sr0, fps, n)
            has_ts = bool(plan) and all(sc.get("start") is not None and sc.get("end") is not None for sc in plan)
            blocks = speech_blocks(audio, total) if sents and not has_ts else []
            by_silence = voice_lines.timings_from_blocks(blocks, len(sents)) if sents else None
            if has_ts:
                timings = [(clamp(float(sc["start"]), 0.0, total), clamp(float(sc["end"]), 0.0, total)) for sc in plan]
            elif by_silence:   # one speech block per line: the pauses of the audio say where each line is
                timings = by_silence; msg = f" Lines placed by the pauses in the audio ({len(sents)} blocks)."
            elif not sents and not use_whisper:
                timings = []
                msg = " Whisper is off, so there are no captions."
            elif not sents:
                P(.05, f"Transcribing audio with Whisper ({whisper_model})...")
                errors = []
                segs = whisper_segments(audio, lambda m: P(.05, m), model_size=whisper_model, language=whisper_lang, errors=errors)
                sents = [s[2] for s in segs]; timings = [(s[0], s[1]) for s in segs]; plan = None
                if errors: msg = f" Captions skipped: {errors[0]}"
                elif not segs: msg = " No speech found, so there are no captions."
            elif use_whisper:
                P(.05, f"Syncing audio with Whisper ({whisper_model})...")
                segs = whisper_segments(audio, lambda m: P(.05, m), model_size=whisper_model, language=whisper_lang)
                if segs:
                    a0, a1 = segs[0][0], segs[-1][1]
                    if a1 <= a0: a0, a1 = 0.0, total
                else:
                    act = np.where(env > .12)[0]; a0 = act[0] / fps if len(act) else .3; a1 = (act[-1] + 1) / fps if len(act) else total
                wts = np.array([max(len(s), 1) for s in sents], dtype=float); cum = np.concatenate([[0], np.cumsum(wts)]) / wts.sum()
                timings = [(a0 + (a1 - a0) * cum[i], a0 + (a1 - a0) * cum[i + 1] - .05) for i in range(len(sents))]
            else:
                act = np.where(env > .12)[0]; a0 = act[0] / fps if len(act) else .3; a1 = (act[-1] + 1) / fps if len(act) else total
                wts = np.array([max(len(s), 1) for s in sents], dtype=float); cum = np.concatenate([[0], np.cumsum(wts)]) / wts.sum()
                timings = [(a0 + (a1 - a0) * cum[i], a0 + (a1 - a0) * cum[i + 1] - .05) for i in range(len(sents))]
                if blocks: msg = f" The audio has {len(blocks)} speech blocks for {len(sents)} lines, so the line times are estimated."
            audio_path = audio; msg = f"Audio length used: {total:.0f}s." + msg
        elif voice == "silent":
            total = float(duration); n = max(1, int(math.ceil(total * fps)))
            wts = np.array([max(len(s), 1) for s in sents], dtype=float); cum = np.concatenate([[0], np.cumsum(wts)]) / wts.sum()
            timings = [(.5 + (total - 1.0) * cum[i], .5 + (total - 1.0) * cum[i + 1] - .15) for i in range(len(sents))]
            x = np.zeros(int(SR * total), dtype=np.float32); audio_path = os.path.join(tmp, "silent.wav"); write_wav(audio_path, SR, x)
            env = np.zeros(n); rng = np.random.RandomState(1)
            for (a, b) in timings:
                for f in range(int(a * fps), min(n, int(b * fps))): env[f] = .45 + .45 * abs(math.sin(f * .55 + rng.rand()))
            sr0 = SR
        else:
            extra = ""
            if str(voice).startswith("eleven:"):
                x, timings, f_, chars = tts_eleven_build(sents, voice.split(":", 1)[1], duration, tmp, tts_cfg or {}, P, plan, pauses)
                total = len(x) / SR
                extra = f" ElevenLabs: {chars['new']} new characters billed, {chars['cached']} reused from cache."
                if chars.get("notes"): extra += " " + " ".join(chars["notes"])
                if f_ != 1.0: extra += f" Voice {'sped up' if f_ > 1 else 'slowed down'} by {abs(f_ - 1) * 100:.0f}% to fit the length."
            else:
                words = len(script.split()); speed = clamp(words / (duration / 60.0) / 155.0, .7, 1.4)
                for attempt in range(2):
                    P(.03 + attempt * .1, f"Generating voice (try {attempt + 1})...")
                    x, timings = tts_build(sents, voice, speed, tmp); total = len(x) / SR
                    if abs(total - duration) / duration < .06: break
                    speed = clamp(speed * total / duration, .7, 1.4)
            audio_path = os.path.join(tmp, "voice.wav"); write_wav(audio_path, SR, x)
            n = max(1, int(math.ceil(total * fps))); env = envelope(x, SR, fps, n); sr0 = SR
            msg = f"Video length {total:.0f}s (target {duration:.0f}s)." + extra
            if abs(total - duration) / duration > .12:
                msg += " Script is too " + ("short" if total < duration else "long") + " for that duration; add/remove text to match."
        # ---- 2. scene plan
        th_list, prev = [], (theme if theme in THEMES else "day")
        for k_, s in enumerate(sents):
            t_ = plan[k_].get("theme", "auto") if (plan and len(plan) == len(sents)) else theme
            if t_ in (None, "", "auto"): t_ = theme  # fall back to the video-wide theme
            if t_ in THEMES: prev = t_
            else: prev = pick_theme(s, prev)
            th_list.append(prev)
        # v2 plans also carry location / time / weather; older scenes only have a theme (-> the look they always had)
        look_list = timeline_mod.looks_for(plan, sents, th_list)
        props_list = timeline_mod.props_for(plan, sents)
        cast_list = timeline_mod.cast_for(plan, sents)
        talk_list = timeline_mod.talk_for(plan, sents)
        slide_list = timeline_mod.slide_for(plan, sents)
        face_list = timeline_mod.face_for(plan, sents)
        gesture_list = timeline_mod.gesture_for(plan, sents)
        light_list = timeline_mod.light_for(plan, sents)
        if plan and len(plan) == len(sents):
            kinds = [POSES.get(sc.get("pose", "normal"), "n") for sc in plan]
        else:
            kinds = ["q" if s.rstrip().endswith(("?", "\u061f")) else "ex" if s.rstrip().endswith("!") else "n" for s in sents]
        speaking = np.convolve((env > .12).astype(float), np.ones(6) / 6, mode="same") > .4
        # ---- 3. render
        speakers = [int(sc.get("speaker") or 0) for sc in plan] if (plan and len(plan) == len(sents)) else [0] * len(sents)
        R = make_renderer(W, H, title, sub, captions, style, cap_scale)
        os.makedirs(os.path.dirname(outp), exist_ok=True)
        cmd = [ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-i", audio_path]
        part = os.path.join(os.path.dirname(outp), f".part-{uuid.uuid4().hex}{os.path.splitext(outp)[1]}")
        has_music = bool(music and os.path.exists(music))
        sfx_cues = []
        if plan and len(plan) == len(sents):
            sfx_cues, notes = sfx_cues_for(plan, timings, total)
            if notes: msg += " Sound effects: " + " ".join(notes[:3]) + (f" (+{len(notes) - 3} more)" if len(notes) > 3 else "")
        fx_list = []
        if plan and len(plan) == len(sents):
            fx_list, fnotes = fx_for(plan, timings, total)
            if fnotes: msg += " Camera effects: " + " ".join(fnotes[:3]) + (f" (+{len(fnotes) - 3} more)" if len(fnotes) > 3 else "")
        cam_track = camera_mod.track(plan, timings, total) if plan and len(plan) == len(sents) else []
        mus = (f"[2:a]volume={clamp(float(music_vol), 0.0, 1.0)}[m];[1:a][m]amix=inputs=2:duration=first:dropout_transition=0,volume=2"
               if has_music else "")
        if has_music: cmd += ["-stream_loop", "-1", "-i", music]
        if sfx_cues:   # laid over the voice (and music): the voice keeps its level and the video keeps its length
            for c in sfx_cues: cmd += ["-i", sfx_mod.path_for(c["id"])]
            graph = sfx_filter(sfx_cues, 3 if has_music else 2, mus, sfx_vol)
        elif has_music:
            graph = mus + "[a]"
        else:
            graph = None
        if loudness is not None:        # two passes: measure the finished mix, then apply a fixed gain (exact, and a transient cannot fool it)
            P(.04, "Measuring the loudness...")
            ins = ["-i", audio_path] + (["-stream_loop", "-1", "-i", music] if has_music else []) + [a for c in sfx_cues for a in ("-i", sfx_mod.path_for(c["id"]))]
            lf = loud_filter(loudness, measure_loudness(ins, graph, loudness, total))
            if graph: graph = graph[:-3] + "[pre];[pre]" + lf + "[a]"
        if graph:
            cmd += ["-filter_complex", graph, "-map", "0:v", "-map", "[a]"]
        elif loudness is not None:
            cmd += ["-af", lf]
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", part]
        head_cache = {}
        errlog = open(os.path.join(tmp, "ffmpeg.log"), "w+b")
        ff = None
        try:
            ff = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=errlog, creationflags=NOWIN)
            tl = timeline_mod.Timeline.build(sents, timings, th_list, look_list, kinds, speakers,
                                             theme if theme in THEMES else "day", props_list, cast_list, talk_list,
                                             slide_list if any(slide_list) else None, face_list, gesture_list, light_list)
            try:
                for i in range(n):
                    now = i / fps
                    m = tl.at(now)
                    tf = fx_mod.at_time(fx_list, now) if fx_list else None
                    if tf and tf["labels"]:
                        for lb in tf["labels"]:
                            lb["pos"] = label_place(lb, (W, H), m, head_cache)
                    cam = camera_mod.at(cam_track, now)
                    sl = tl.slide_at(now) if any(slide_list) else None
                    if sl:                         # the new shot slides in over the old one (which keeps its own picture and caption)
                        old, x = sl
                        im_old = R.frame(i, now, float(env[i]), bool(speaking[i]) and old.talk, old.theme, old.text, old.kind, 0,
                                         old.speaker, old.look, old.props, old.cast_present, **face_kw(old, now))
                        im_new = R.frame(i, now, float(env[i]), bool(speaking[i]) and m.talk, m.theme, m.text, m.kind, 0,
                                         m.speaker, m.look, m.props, m.cast_present, **({"fx": tf} if tf else {}),
                                         **({"camera": cam} if cam else {}), **face_kw(m, now))
                        im = im_old.copy()
                        im.paste(im_new, (int(round(W * (1 - x))), 0))
                    else:
                        im = R.frame(i, now, float(env[i]), bool(speaking[i]) and m.talk, m.theme, m.text, m.kind, m.fade,
                                     m.speaker, m.look, m.props, m.cast_present, **({"fx": tf} if tf else {}),
                                     **({"camera": cam} if cam else {}), **face_kw(m, now))
                    ff.stdin.write(im.tobytes())
                    if i % 15 == 0: P(.2 + .75 * i / n, f"Rendering video... {int(100 * i / n)}%")
                ff.stdin.close()
            except (BrokenPipeError, OSError):
                pass  # ffmpeg exited early; its own message is reported below
            if ff.wait() != 0:
                errlog.seek(0)
                raise RuntimeError("Video encoding failed: " + errlog.read().decode(errors="ignore")[-500:])
            os.replace(part, outp)
        finally:
            if ff and ff.poll() is None: ff.kill(); ff.wait()
            errlog.close()
            if os.path.exists(part): os.remove(part)
        P(1.0, "Done! " + msg)
        return outp, msg
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def preview(text, theme="auto", pose="normal", size=(360, 640), style=None, title="", sub="", captions=True,
            cap_scale=1.0, speaker=0, look=None, props=(), cast_present=None):
    """One still frame to check how a scene looks (fast)."""
    th = theme if theme in THEMES else pick_theme(text or "", "day")
    R = make_renderer(size[0], size[1], title, sub, captions, style, cap_scale)
    return R.frame(40, 1.3, .7, True, th, text or "", POSES.get(pose, "n"), 0, speaker,
                   scene_mod.from_scene(look, th) if look else None, props, cast_present)

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(); ap.add_argument("script_file"); ap.add_argument("out")
    ap.add_argument("--audio"); ap.add_argument("--duration", type=float, default=60); ap.add_argument("--voice", default="silent")
    ap.add_argument("--size", default="720x1280"); ap.add_argument("--theme", default="auto"); ap.add_argument("--title", default="")
    a = ap.parse_args()
    o, m = generate(open(a.script_file, encoding="utf-8").read(), a.out, a.duration, a.audio, a.voice, a.theme,
                    tuple(map(int, a.size.split("x"))), 30, a.title, "", True, lambda f, s: print(f"{int(f*100):3d}% {s}", end="\r"))
    print("\n", o, m)
