"""
Stickman Studio - Python Backend API
Wraps engine.py (video + Whisper) and ai.py (Claude / Ollama) into a local
Flask HTTP service for the Electron frontend.
"""
import argparse
import base64
import io
import json
import os
import sys
import threading
import uuid
from flask import Flask, request, jsonify

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT_DIR)

from core import ai, tts_eleven, voice_casting, voice_library


def voice_caster_delivery(emotion, profile, strength):
    from core.agents import voice_caster
    return voice_caster.line_delivery(emotion, profile, voice_caster.strength_of(strength) or 0.0)
from core.character_profiles import load_profiles, save_profile
from core.engine import (
    WHISPER_MODELS,
    cached_whisper_models,
    ffmpeg_exe,
    generate,
    preview as render_preview,
    split_script,
    transcribe_audio,
)

app = Flask(__name__)

CFG_DIR = os.path.join(os.path.expanduser("~"), ".stickman_studio")
CFG_FILE = os.path.join(CFG_DIR, "config.json")
DEFAULT_CFG = {
    "provider": "gemini",
    "api_key": "",
    "model": ai.DEFAULT_CLAUDE_MODEL,
    "groq_api_key": "",
    "groq_model": ai.DEFAULT_GROQ_MODEL,
    "gemini_api_key": "",
    "gemini_model": ai.DEFAULT_GEMINI_MODEL,
    "ollama_model": "llama3.1",
    "ollama_url": "http://localhost:11434",
    "whisper_model": "small",
    "eleven_api_key": "",
    "eleven_model": tts_eleven.DEFAULT_MODEL,
    "eleven_voice_id": "",
}

JOBS = {}
JOBS_LOCK = threading.Lock()
MAX_JOBS = 30


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    try:
        with open(CFG_FILE, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def save_cfg(data):
    cur = load_cfg()
    for k in ("provider", "model", "groq_model", "gemini_model", "ollama_model", "ollama_url", "whisper_model", "eleven_model", "eleven_voice_id"):
        if k in data and data[k] is not None:
            cur[k] = str(data[k]).strip()
    if cur.get("gemini_model") and not ai.GEMINI_MODEL_RE.fullmatch(cur["gemini_model"].removeprefix("models/")):
        raise ValueError("Gemini model name contains invalid characters")
    if cur.get("eleven_model") and not tts_eleven.MODEL_RE.fullmatch(cur["eleven_model"]):
        raise ValueError("ElevenLabs model id contains invalid characters")
    if cur.get("eleven_voice_id") and not tts_eleven.ID_RE.fullmatch(cur["eleven_voice_id"]):
        raise ValueError("ElevenLabs voice id contains invalid characters")
    for field in ("api_key", "groq_api_key", "gemini_api_key", "eleven_api_key"):
        if field in data:
            key = str(data[field] or "").strip()
            # Preserve stored key when UI sends blank or masked placeholder
            if key and not key.startswith("••"):
                # Groq keys accumulate (add one at a time); the Claude key is replaced
                cur[field] = "\n".join(ai.split_keys(f"{cur.get(field, '')} {key}")) if field in ("groq_api_key", "gemini_api_key", "eleven_api_key") else key
            elif data.get("clear_" + field):
                cur[field] = ""
    if data.get("remove_eleven_key_index") is not None:
        keys = ai.split_keys(cur.get("eleven_api_key"))
        idx = int(data["remove_eleven_key_index"])
        if 0 <= idx < len(keys):
            del keys[idx]
        cur["eleven_api_key"] = "\n".join(keys)
    if data.get("remove_gemini_key_index") is not None:
        keys = ai.split_keys(cur.get("gemini_api_key"))
        idx = int(data["remove_gemini_key_index"])
        if 0 <= idx < len(keys):
            del keys[idx]
        cur["gemini_api_key"] = "\n".join(keys)
    if len(ai.split_keys(cur.get("gemini_api_key"))) > ai.MAX_GEMINI_KEYS:
        raise ValueError(f"Too many Gemini keys (maximum {ai.MAX_GEMINI_KEYS}). Remove one first.")
    if len(ai.split_keys(cur.get("eleven_api_key"))) > tts_eleven.MAX_KEYS:
        raise ValueError(f"Too many ElevenLabs keys (maximum {tts_eleven.MAX_KEYS}). Remove one first.")
    if not cur.get("model"):
        cur["model"] = ai.DEFAULT_CLAUDE_MODEL
    if not cur.get("gemini_model"):
        cur["gemini_model"] = ai.DEFAULT_GEMINI_MODEL
    if not cur.get("eleven_model"):
        cur["eleven_model"] = tts_eleven.DEFAULT_MODEL
    if not cur.get("whisper_model"):
        cur["whisper_model"] = "small"
    os.makedirs(CFG_DIR, exist_ok=True)
    with open(CFG_FILE, "w", encoding="utf-8") as f:
        json.dump(cur, f, indent=2)
    return cur


def _mask(key):
    key = (key or "").strip()
    return ("••••" + key[-4:]) if len(key) >= 4 else ("••••" if key else "")


def safe_cfg_view(cfg):
    key = (cfg.get("api_key") or "").strip()
    groq_keys = ai.split_keys(cfg.get("groq_api_key"))
    gemini_keys = ai.split_keys(cfg.get("gemini_api_key"))
    eleven_keys = ai.split_keys(cfg.get("eleven_api_key"))
    return {
        "provider": cfg.get("provider", "claude"),
        "has_api_key": bool(key),
        "api_key_masked": _mask(key),
        "has_groq_api_key": bool(groq_keys),
        "groq_key_count": len(groq_keys),
        "groq_api_key_masked": ", ".join(_mask(k) for k in groq_keys),
        "groq_model": cfg.get("groq_model") or ai.DEFAULT_GROQ_MODEL,
        "has_gemini_api_key": bool(gemini_keys),
        "gemini_key_count": len(gemini_keys),
        "gemini_keys_masked": [_mask(k) for k in gemini_keys],
        "gemini_api_key_masked": ", ".join(_mask(k) for k in gemini_keys),
        "gemini_model": cfg.get("gemini_model") or ai.DEFAULT_GEMINI_MODEL,
        "model": ai.resolve_model(cfg.get("model")),
        "ollama_model": cfg.get("ollama_model", "llama3.1"),
        "ollama_url": cfg.get("ollama_url", "http://localhost:11434"),
        "whisper_model": cfg.get("whisper_model", "small"),
        "has_eleven_api_key": bool(eleven_keys),
        "eleven_key_count": len(eleven_keys),
        "eleven_keys_masked": [_mask(k) for k in eleven_keys],
        "eleven_api_key_masked": ", ".join(_mask(k) for k in eleven_keys),
        "eleven_model": cfg.get("eleven_model") or tts_eleven.DEFAULT_MODEL,
        "eleven_voice_id": cfg.get("eleven_voice_id", ""),
    }


def _prune_jobs():
    if len(JOBS) <= MAX_JOBS:
        return
    removable = [jid for jid, j in JOBS.items() if j.get("status") in ("completed", "failed")]
    for jid in removable[: max(0, len(JOBS) - MAX_JOBS)]:
        JOBS.pop(jid, None)


def run_generation(job_id, kwargs):
    """Run generate() in background thread and update JOBS."""
    try:
        def progress(f, msg):
            with JOBS_LOCK:
                if job_id in JOBS:
                    JOBS[job_id]["progress"] = int(f * 100)
                    JOBS[job_id]["message"] = msg

        outp, msg = generate(progress=progress, **kwargs)

        with JOBS_LOCK:
            JOBS[job_id] = {
                "status": "completed",
                "progress": 100,
                "message": msg,
                "error": None,
                "output": outp,
            }
            _prune_jobs()
    except Exception as e:
        with JOBS_LOCK:
            JOBS[job_id] = {
                "status": "failed",
                "progress": 0,
                "message": "",
                "error": str(e),
                "output": None,
            }
            _prune_jobs()


@app.before_request
def local_only():
    """Only the desktop app may talk to this server, never a web page.

    Browsers send Origin on cross-site requests, and a DNS-rebinding page shows
    up with its own Host name. The Electron main process does neither.
    """
    host = request.host.rsplit(":", 1)[0].lower()
    if host not in ("127.0.0.1", "localhost") or request.headers.get("Origin"):
        return jsonify({"error": "Forbidden"}), 403
    if request.method in ("POST", "PUT", "DELETE") and not request.is_json:
        return jsonify({"error": "Content-Type must be application/json"}), 415


@app.errorhandler(ValueError)
@app.errorhandler(TypeError)
def bad_value(e):
    return jsonify({"error": f"Invalid value: {e}"}), 400


@app.route("/health", methods=["GET"])
def health():
    try:
        ffmpeg_exe()
        has_ffmpeg = True
    except Exception:
        has_ffmpeg = False
    return jsonify({"status": "ok", "ffmpeg": has_ffmpeg}), 200


@app.route("/voices", methods=["GET"])
def voices():
    return jsonify({
        "voices": [
            {"id": "en-GB-RyanNeural", "name": "English UK - Male (Ryan)"},
            {"id": "en-GB-SoniaNeural", "name": "English UK - Female (Sonia)"},
            {"id": "en-US-GuyNeural", "name": "English US - Male (Guy)"},
            {"id": "en-US-JennyNeural", "name": "English US - Female (Jenny)"},
            {"id": "ur-PK-AsadNeural", "name": "Urdu - Male (Asad)"},
            {"id": "ur-PK-UzmaNeural", "name": "Urdu - Female (Uzma)"},
            {"id": "hi-IN-MadhurNeural", "name": "Hindi - Male (Madhur)"},
            {"id": "offline", "name": "Offline Voice (Windows, no internet)"},
            {"id": "silent", "name": "No Voice (Silent Video)"},
        ]
    })


@app.route("/themes", methods=["GET"])
def themes():
    return jsonify({
        "themes": [
            {"id": "auto", "name": "Auto (from script)"},
            {"id": "rain", "name": "Rainy London"},
            {"id": "day", "name": "Day"},
            {"id": "night", "name": "Night"},
        ]
    })


@app.route("/options", methods=["GET"])
def options():
    return jsonify({
        "languages": list(ai.LANGS.keys()),
        "styles": ai.STYLES,
        "poses": list(ai.POSES),
        "themes": list(ai.THEMES),
        "whisper_models": list(WHISPER_MODELS),
        "cached_models": cached_whisper_models(),
        "colors": [
            {"id": "#0f0f0f", "name": "Black"},
            {"id": "#1a237e", "name": "Navy blue"},
            {"id": "#8b1a1a", "name": "Dark red"},
            {"id": "#1b5e20", "name": "Dark green"},
            {"id": "#5d4037", "name": "Brown"},
        ],
        "hats": [
            {"id": "none", "name": "None"},
            {"id": "top", "name": "Top hat"},
            {"id": "cap", "name": "Red cap"},
            {"id": "party", "name": "Party hat"},
        ],
        "caption_sizes": [
            {"id": 0.8, "name": "Small"},
            {"id": 1.0, "name": "Medium"},
            {"id": 1.25, "name": "Large"},
        ],
    })


@app.route("/config", methods=["GET", "POST"])
def config_route():
    if request.method == "GET":
        return jsonify(safe_cfg_view(load_cfg())), 200
    data = request.get_json() or {}
    cfg = save_cfg(data)
    return jsonify(safe_cfg_view(cfg)), 200


def _eleven_cfg(cfg, override=None):
    """Settings for tts_eleven: the saved key/model, optionally replaced by values typed in the UI."""
    out = {"api_key": cfg.get("eleven_api_key", ""), "model": cfg.get("eleven_model", "")}
    for src, dst in (("eleven_api_key", "api_key"), ("eleven_model", "model")):
        val = str((override or {}).get(src) or "").strip()
        if val and not val.startswith("\u2022\u2022"):
            out[dst] = val
    return out


@app.route("/eleven/voices", methods=["GET"])
def eleven_voices():
    cfg = load_cfg()
    try:
        warnings = []
        voices = tts_eleven.list_voices(_eleven_cfg(cfg), warnings)
        return jsonify({"voices": voices, "warnings": warnings, "default_voice_id": cfg.get("eleven_voice_id", "")}), 200
    except Exception as e:
        return jsonify({"error": str(e), "default_voice_id": cfg.get("eleven_voice_id", "")}), 400


@app.route("/eleven/models", methods=["GET"])
def eleven_models():
    try:
        return jsonify({"models": tts_eleven.list_models(_eleven_cfg(load_cfg())), "live": True}), 200
    except Exception as e:
        return jsonify({"models": tts_eleven.STATIC_MODELS, "live": False, "error": str(e)}), 200


@app.route("/characters", methods=["GET"])
def character_profiles():
    return jsonify({"characters": load_profiles()}), 200


@app.route("/characters/<character_id>", methods=["POST"])
def character_profile(character_id):
    try:
        return jsonify({"character": save_profile(character_id, request.get_json() or {})}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400


def auto_cast(speakers, overwrite=False, cfg=None):
    """Give every listed character a voice that fits (male/female/storyteller), save it in the profile and return
    the choices. Characters that are locked or already have a voice are kept unless overwrite is set."""
    if voice_library.load()["voices"]:            # the person keeps their own voices: cast from those, never from stock voices
        return voice_library.cast_characters(speakers, overwrite)
    cfg = cfg or _eleven_cfg(load_cfg())
    voices = tts_eleven.list_voices(cfg)
    chosen = voice_casting.suggest(load_profiles(), voices, speakers=speakers, overwrite=overwrite)
    for c in chosen:
        if c["changed"] and c["voice_id"]:
            save_profile(c["id"], {"voice_id": c["voice_id"]})
    return chosen


@app.route("/characters/auto-assign", methods=["POST"])
def characters_auto_assign():
    data = request.get_json() or {}
    speakers = data.get("speakers")
    if speakers is not None and not (isinstance(speakers, list) and all(isinstance(x, str) for x in speakers)):
        return jsonify({"error": "speakers must be a list of character ids."}), 400
    try:
        chosen = auto_cast(speakers, bool(data.get("overwrite")))
        return jsonify({"assignments": chosen, "characters": load_profiles()}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/eleven/audition", methods=["POST"])
def eleven_audition():
    data = request.get_json() or {}
    cfg = _eleven_cfg(load_cfg(), data)
    voice_id = str(data.get("voice_id") or "").strip()
    text = str(data.get("text") or "").strip()
    model = str(data.get("model") or cfg.get("model") or "").strip()
    if not (cfg.get("api_key") or "").strip():
        return jsonify({"error": "No ElevenLabs API key. Open Settings and add a key."}), 400
    if not 30 <= len(text) <= 50:
        return jsonify({"error": "Audition text must be 30 to 50 characters."}), 400
    try:
        tts_eleven.check_voice_id(voice_id)
        settings = None
        if data.get("emotion"):               # hear a feeling before using it in a video: same settings the render would use
            profile = next((p for p in load_profiles() if p["id"] == data.get("speaker")), None)
            settings = voice_caster_delivery(str(data["emotion"]), profile, data.get("strength", "full")) or None
        path, cached = tts_eleven.synth_cached(cfg, voice_id, text, model or None, settings)
        return jsonify({"ok": True, "path": path, "cached": cached, "settings": settings or {}}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/eleven/test", methods=["POST"])
def eleven_test():
    data = request.get_json() or {}
    cfg = _eleven_cfg(load_cfg(), data)  # keys typed in the UI are tested instead of the saved ones
    try:
        rows = tts_eleven.subscriptions(cfg)
        good = [r for r in rows if r["ok"]]
        if not good:
            if len(rows) == 1:
                return jsonify({"error": rows[0]["error"]}), 400
            return jsonify({"error": f"None of the {len(rows)} keys worked:\n" + "\n".join(f"- key {r['key']}: {r['error']}" for r in rows)}), 400
        result = {"ok": True, "keys": rows, "tier": good[0]["tier"] if len(good) == 1 else f"{len(good)} keys",
                  "used": sum(r["used"] for r in good), "limit": sum(r["limit"] for r in good),
                  "remaining": sum(r["remaining"] for r in good)}
        if len(rows) == 1 and good[0].get("note"):
            result["note"] = "The key " + good[0]["note"] + "."
        try:
            result["models"] = tts_eleven.list_models(cfg)  # lets the UI show which models speak Urdu
        except Exception:
            pass
        return jsonify(result), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/ai/test", methods=["POST"])
def ai_test():
    data = request.get_json() or {}
    cfg = load_cfg()
    if data:
        for k in ("provider", "model", "groq_model", "gemini_model", "ollama_model", "ollama_url"):
            if data.get(k):
                cfg[k] = str(data[k]).strip()
        for k in ("api_key", "groq_api_key", "gemini_api_key"):
            if data.get(k) and not str(data[k]).startswith("••"):
                cfg[k] = str(data[k]).strip()
    try:
        reply = ai.ask(cfg, "Reply with the single word OK.", "Test", 200)
        return jsonify({"ok": True, "reply": reply.strip()[:120]}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/gemini/test", methods=["POST"])
def gemini_test():
    """Tries every Gemini key on its own (the keys typed in the box if there are any, else the saved ones) with a tiny request."""
    data = request.get_json() or {}
    cfg = load_cfg()
    typed = [k for k in ai.split_keys(data.get("gemini_api_key")) if not k.startswith("••")]
    keys = typed or ai.split_keys(cfg.get("gemini_api_key"))
    if not keys:
        return jsonify({"error": "No Gemini API key yet. Paste one from aistudio.google.com/apikey."}), 400
    model = (str(data.get("gemini_model") or "").strip()) or cfg.get("gemini_model") or ai.DEFAULT_GEMINI_MODEL
    try:
        ai.gemini_model_name({"gemini_model": model})
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 400
    results = []
    for k in keys[:ai.MAX_GEMINI_KEYS]:
        try:
            reply = ai.ask_gemini({"gemini_api_key": k, "gemini_model": model}, "Reply with the single word OK.", "Test", 200)
            results.append({"key": _mask(k), "ok": True, "reply": reply.strip()[:60]})
        except Exception as e:
            results.append({"key": _mask(k), "ok": False, "error": str(e)[:300]})
    return jsonify({"ok": all(r["ok"] for r in results), "working": sum(r["ok"] for r in results), "model": model, "keys": results}), 200


@app.route("/ai/direct", methods=["POST"])
def ai_direct():
    data = request.get_json() or {}
    topic = (data.get("topic") or "").strip()
    if not topic:
        return jsonify({"error": "Please enter a topic or idea first."}), 400
    minutes = float(data.get("minutes", 1.0))
    language = data.get("language") or list(ai.LANGS)[0]
    style = data.get("style") or ai.STYLES[0]
    notes = (data.get("notes") or "").strip()
    try:
        plan = ai.direct(load_cfg(), topic, minutes, language, style, notes)
        return jsonify(plan), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/ai/edit", methods=["POST"])
def ai_edit():
    data = request.get_json() or {}
    plan = data.get("plan") or {}
    instruction = (data.get("instruction") or "").strip()
    language = data.get("language")
    if not plan.get("scenes"):
        return jsonify({"error": "Create or add scenes first."}), 400
    if not instruction:
        return jsonify({"error": "Enter an edit instruction."}), 400
    try:
        updated = ai.edit(load_cfg(), plan, instruction, language=language)
        return jsonify(updated), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/ai/ideas", methods=["POST"])
def ai_ideas():
    data = request.get_json() or {}
    niche = (data.get("niche") or "").strip()
    if not niche:
        return jsonify({"error": "Enter a niche first."}), 400
    n = int(data.get("n", 10))
    language = data.get("language") or list(ai.LANGS)[0]
    try:
        items = ai.ideas(load_cfg(), niche, n=n, language=language)
        return jsonify({"ideas": items}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/ai/from_transcript", methods=["POST"])
def ai_from_transcript():
    data = request.get_json() or {}
    scenes = data.get("scenes") or []
    style = data.get("style") or ai.STYLES[0]
    if not scenes:
        return jsonify({"error": "No scenes to analyze."}), 400
    try:
        plan = ai.from_transcript(load_cfg(), scenes, style=style)
        return jsonify(plan), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/split_script", methods=["POST"])
def split_script_route():
    data = request.get_json() or {}
    text = (data.get("script") or "").strip()
    if not text:
        return jsonify({"error": "Script text is empty."}), 400
    sents = split_script(text)
    scenes = [
        {
            "text": s,
            "theme": "auto",
            "pose": "question" if s.rstrip().endswith(("?", "\u061f")) else "excited" if s.rstrip().endswith("!") else "normal",
        }
        for s in sents
    ]
    return jsonify({"scenes": scenes}), 200


@app.route("/transcribe", methods=["POST"])
def transcribe_route():
    data = request.get_json() or {}
    audio = (data.get("audio") or "").strip()
    if not audio or not os.path.exists(audio):
        return jsonify({"error": "Audio file not found."}), 400
    model_size = data.get("model_size") or load_cfg().get("whisper_model", "small")
    language = (data.get("language") or "").strip() or None
    max_words = int(data.get("max_words", 7))
    try:
        res = transcribe_audio(audio, model_size=model_size, language=language, max_words=max_words)
        return jsonify(res), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/preview", methods=["POST"])
def preview_route():
    data = request.get_json() or {}
    text = data.get("text") or "Preview text"
    theme = data.get("theme") or "auto"
    pose = data.get("pose") or "normal"
    from core.agents import vocab
    speaker = max(0, min(len(vocab.CAST) - 1, int(data.get("speaker") or 0)))
    size = tuple(data.get("size") or [270, 480])
    style = data.get("style") or {}
    title = data.get("title") or ""
    sub = data.get("sub") or ""
    captions = bool(data.get("captions", True))
    cap_scale = float(data.get("cap_scale", 1.0))
    try:
        look = data.get("look") if isinstance(data.get("look"), dict) else None   # location / time / weather
        img = render_preview(text, theme, pose, size, style, title, sub, captions, cap_scale, speaker=speaker,
                             look=look, cast_present=data.get("cast_present"))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return jsonify({"image": f"data:image/png;base64,{b64}"}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/generate", methods=["POST"])
def generate_video():
    data = request.get_json() or {}

    script = data.get("script", "") or ""
    scenes = data.get("scenes") or None
    audio = data.get("audio") or None
    duration = float(data.get("duration", 60))
    voice = data.get("voice", "en-GB-RyanNeural")
    theme = data.get("theme", "auto")
    size = tuple(data.get("size", [720, 1280]))
    fps = int(data.get("fps", 30))
    title = data.get("title", "") or ""
    sub = data.get("sub", "") or ""
    captions = bool(data.get("captions", True))
    cap_scale = float(data.get("cap_scale", 1.0))
    style = data.get("style") or None
    music = data.get("music") or None
    music_vol = float(data.get("music_vol", 0.15))
    use_whisper = bool(data.get("use_whisper", not scenes and not script))
    whisper_model = data.get("whisper_model") or load_cfg().get("whisper_model", "small")
    whisper_lang = (data.get("whisper_lang") or "").strip() or None
    out = data.get("out") or None

    if not script and not scenes and not audio:
        return jsonify({"error": "Please enter a script, add scenes, or choose an audio file."}), 400
    if audio and not os.path.exists(audio):
        return jsonify({"error": "Selected audio file was not found."}), 400
    if music and not os.path.exists(music):
        return jsonify({"error": "Selected background music file was not found."}), 400

    tts_cfg = None
    if str(voice).startswith("eleven:") and not audio:
        c = load_cfg()
        if not (c.get("eleven_api_key") or "").strip():
            return jsonify({"error": "No ElevenLabs API key. Open Settings and paste your key, or choose another voice."}), 400
        try:
            tts_eleven.check_voice_id(voice.split(":", 1)[1])
        except tts_eleven.ElevenError as e:
            return jsonify({"error": str(e)}), 400
        tts_cfg = _eleven_cfg(c)

    job_id = str(uuid.uuid4())

    kwargs = dict(
        script=script,
        out=out or os.path.join(os.path.expanduser("~"), "Desktop", "stickman_video.mp4"),
        duration=duration,
        audio=audio,
        voice=voice,
        theme=theme,
        size=size,
        fps=fps,
        title=title,
        sub=sub,
        captions=captions,
        scenes=scenes,
        style=style,
        music=music,
        music_vol=music_vol,
        cap_scale=cap_scale,
        use_whisper=use_whisper,
        whisper_model=whisper_model,
        whisper_lang=whisper_lang,
        tts_cfg=tts_cfg,
    )

    # register before the thread starts so an immediate /status never returns 404
    with JOBS_LOCK:
        JOBS[job_id] = {"status": "processing", "progress": 0, "message": "Starting...", "error": None, "output": None}

    t = threading.Thread(target=run_generation, args=(job_id, kwargs), daemon=True)
    t.start()

    return jsonify({"job_id": job_id, "status": "processing"}), 200


@app.route("/status/<job_id>", methods=["GET"])
def status(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return jsonify({"error": "Job not found"}), 404
        return jsonify(dict(job)), 200


from backend import studio  # noqa: E402  (v2 routes used by the redesigned frontend)

studio.register(app, sys.modules[__name__])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    print(f"[Python Backend] Starting on port {args.port}...", flush=True)
    app.run(host="127.0.0.1", port=args.port, debug=False)
