"""
Stickman Studio - Python Backend API
Wraps engine.py generate() into a simple HTTP (Flask) service
so Electron frontend can request video generation.
"""
import os
import sys
import argparse
import threading
import uuid
import time
from flask import Flask, request, jsonify, send_file
from flask_cors import CORS

# Add parent dir to path so we can import engine
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import generate

app = Flask(__name__)
CORS(app)

# In-memory job store (for MVP)
JOBS = {}

def run_generation(job_id, kwargs):
    """Run generate() in background thread and update JOBS."""
    try:
        JOBS[job_id] = {"status": "processing", "progress": 0, "message": "Starting...", "error": None, "output": None}

        def progress(f, msg):
            JOBS[job_id]["progress"] = int(f * 100)
            JOBS[job_id]["message"] = msg

        outp, msg = generate(progress=progress, **kwargs)

        JOBS[job_id] = {
            "status": "completed",
            "progress": 100,
            "message": msg,
            "error": None,
            "output": outp,
        }
    except Exception as e:
        JOBS[job_id] = {
            "status": "failed",
            "progress": 0,
            "message": "",
            "error": str(e),
            "output": None,
        }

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

@app.route("/generate", methods=["POST"])
def generate_video():
    data = request.get_json(force=True) or {}

    script = data.get("script", "") or ""
    audio = data.get("audio") or None
    duration = float(data.get("duration", 60))
    voice = data.get("voice", "en-GB-RyanNeural")
    theme = data.get("theme", "auto")
    size = tuple(data.get("size", [720, 1280]))
    fps = int(data.get("fps", 30))
    title = data.get("title", "") or ""
    sub = data.get("sub", "") or ""
    captions = bool(data.get("captions", True))
    out = data.get("out") or None

    if not script and not audio:
        return jsonify({"error": "Please enter a script or choose an audio file."}), 400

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
    )

    t = threading.Thread(target=run_generation, args=(job_id, kwargs), daemon=True)
    t.start()

    return jsonify({"job_id": job_id, "status": "processing"}), 200

@app.route("/status/<job_id>", methods=["GET"])
def status(job_id):
    job = JOBS.get(job_id)
    if not job:
        return jsonify({"error": "Job not found"}), 404
    return jsonify(job), 200

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    print(f"[Python Backend] Starting on port {args.port}...")
    app.run(host="127.0.0.1", port=args.port, debug=False)