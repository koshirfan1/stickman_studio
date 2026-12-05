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
from flask_cors import CORS

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT_DIR)

from core import ai
from core.engine import (
    WHISPER_MODELS,
    generate,
    preview as render_preview,
    split_script,
    transcribe_audio,
)

app = Flask(__name__)
CORS(app)

CFG_DIR = os.path.join(os.path.expanduser("~"), ".stickman_studio")
CFG_FILE = os.path.join(CFG_DIR, "config.json")
DEFAULT_CFG = {
    "provider": "claude",
    "api_key": "",
    "model": ai.DEFAULT_CLAUDE_MODEL,
    "ollama_model": "llama3.1",
    "ollama_url": "http://localhost:11434",
    "whisper_model": "small",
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
    for k in ("provider", "model", "ollama_model", "ollama_url", "whisper_model"):
        if k in data and data[k] is not None:
            cur[k] = str(data[k]).strip()
    if "api_key" in data:
        key = str(data["api_key"] or "").strip()
        # Preserve stored key when UI sends blank or masked placeholder
        if key and not key.startswith("••"):
            cur["api_key"] = key
        elif data.get("clear_api_key"):
            cur["api_key"] = ""
    if not cur.get("model"):
        cur["model"] = ai.DEFAULT_CLAUDE_MODEL
    if not cur.get("whisper_model"):
        cur["whisper_model"] = "small"
    os.makedirs(CFG_DIR, exist_ok=True)
    with open(CFG_FILE, "w", encoding="utf-8") as f:
        json.dump(cur, f, indent=2)
    return cur


def safe_cfg_view(cfg):
    key = (cfg.get("api_key") or "").strip()
    masked = ("••••" + key[-4:]) if len(key) >= 4 else ("••••" if key else "")
    return {
        "provider": cfg.get("provider", "claude"),
        "has_api_key": bool(key),
        "api_key_masked": masked,
        "model": cfg.get("model") or ai.DEFAULT_CLAUDE_MODEL,
        "ollama_model": cfg.get("ollama_model", "llama3.1"),
        "ollama_url": cfg.get("ollama_url", "http://localhost:11434"),
        "whisper_model": cfg.get("whisper_model", "small"),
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
        with JOBS_LOCK:
            JOBS[job_id] = {
                "status": "processing",
                "progress": 0,
                "message": "Starting...",
                "error": None,
                "output": None,
            }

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


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"}), 200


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
    data = request.get_json(force=True) or {}
    cfg = save_cfg(data)
    return jsonify(safe_cfg_view(cfg)), 200


@app.route("/ai/test", methods=["POST"])
def ai_test():
    data = request.get_json(force=True) or {}
    cfg = load_cfg()
    if data:
        for k in ("provider", "model", "ollama_model", "ollama_url"):
            if data.get(k):
                cfg[k] = str(data[k]).strip()
        if data.get("api_key") and not str(data["api_key"]).startswith("••"):
            cfg["api_key"] = str(data["api_key"]).strip()
    try:
        reply = ai.ask(cfg, "Reply with the single word OK.", "Test", 20)
        return jsonify({"ok": True, "reply": reply.strip()[:120]}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/ai/direct", methods=["POST"])
def ai_direct():
    data = request.get_json(force=True) or {}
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
    data = request.get_json(force=True) or {}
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
    data = request.get_json(force=True) or {}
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
    data = request.get_json(force=True) or {}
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
    data = request.get_json(force=True) or {}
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
    data = request.get_json(force=True) or {}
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
    data = request.get_json(force=True) or {}
    text = data.get("text") or "Preview text"
    theme = data.get("theme") or "auto"
    pose = data.get("pose") or "normal"
    size = tuple(data.get("size") or [270, 480])
    style = data.get("style") or {}
    title = data.get("title") or ""
    sub = data.get("sub") or ""
    captions = bool(data.get("captions", True))
    cap_scale = float(data.get("cap_scale", 1.0))
    try:
        img = render_preview(text, theme, pose, size, style, title, sub, captions, cap_scale)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return jsonify({"image": f"data:image/png;base64,{b64}"}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/generate", methods=["POST"])
def generate_video():
    data = request.get_json(force=True) or {}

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
    use_whisper = bool(data.get("use_whisper", False))
    whisper_model = data.get("whisper_model") or load_cfg().get("whisper_model", "small")
    whisper_lang = (data.get("whisper_lang") or "").strip() or None
    out = data.get("out") or None

    if not script and not scenes and not audio:
        return jsonify({"error": "Please enter a script, add scenes, or choose an audio file."}), 400
    if audio and not os.path.exists(audio):
        return jsonify({"error": "Selected audio file was not found."}), 400
    if music and not os.path.exists(music):
        return jsonify({"error": "Selected background music file was not found."}), 400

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
    )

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


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    print(f"[Python Backend] Starting on port {args.port}...", flush=True)
    app.run(host="127.0.0.1", port=args.port, debug=False)
