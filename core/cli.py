"""Command-line interface for Stickman Studio (used by automation and SKILL.md)."""
import argparse
import json
import os
from core import ai, engine

CFG_FILE = os.path.join(os.path.expanduser("~"), ".stickman_studio", "config.json")


def _load_cfg():
    cfg = {
        "provider": "claude",
        "api_key": "",
        "model": ai.DEFAULT_CLAUDE_MODEL,
        "groq_api_key": "",
        "groq_model": ai.DEFAULT_GROQ_MODEL,
        "ollama_model": "llama3.1",
        "ollama_url": "http://localhost:11434",
        "whisper_model": "small",
        "eleven_api_key": "",
        "eleven_model": "eleven_multilingual_v2",
    }
    try:
        with open(CFG_FILE, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def main():
    ap = argparse.ArgumentParser(description="Stickman Studio CLI: audio/script/topic -> stickman MP4")
    ap.add_argument("--out", required=True, help="Output MP4 file path")
    ap.add_argument("--audio", default=None, help="Input audio file (mp3, wav, m4a, etc.)")
    ap.add_argument("--script", default="", help="Inline script text")
    ap.add_argument("--script-file", default=None, help="Path to UTF-8 text script file")
    ap.add_argument("--topic", default="", help="Generate script + scenes via AI from this topic")
    ap.add_argument("--style-prompt", default="Storytelling", help="AI style (Storytelling, Funny, etc.)")
    ap.add_argument("--lang", default="English (UK)", help="AI language")
    ap.add_argument("--duration", type=float, default=60, help="Target duration in seconds (for TTS/AI/silent)")
    ap.add_argument("--voice", default="en-GB-RyanNeural", help="TTS voice ID, 'offline', 'silent', or 'eleven:<voice_id>' (needs eleven_api_key in the config)")
    ap.add_argument("--theme", default="auto", choices=["auto", "rain", "day", "night"])
    ap.add_argument("--size", default="1080x1920", help="WxH, e.g. 1080x1920 or 1920x1080")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--title", default="")
    ap.add_argument("--sub", default="")
    ap.add_argument("--no-captions", action="store_true")
    ap.add_argument("--cap-scale", type=float, default=1.0)
    ap.add_argument("--look", default="stickman", choices=["stickman", "storybook"], help="Visual look: classic stickman or the painted storybook cast")
    ap.add_argument("--scenes-file", default=None, help="JSON file with a list of scenes: [{\"text\":..., \"theme\":..., \"pose\":..., \"speaker\":0}]")
    ap.add_argument("--color", default="#0f0f0f", help="Character hex color")
    ap.add_argument("--hat", default="none", choices=["none", "top", "cap", "party"])
    ap.add_argument("--glasses", action="store_true")
    ap.add_argument("--music", default=None, help="Optional background music path")
    ap.add_argument("--music-vol", type=float, default=0.15)
    ap.add_argument("--whisper-model", default="small", choices=list(engine.WHISPER_MODELS))
    ap.add_argument("--whisper-lang", default=None, help="Optional Whisper language code (en, ur, hi...)")
    ap.add_argument("--no-whisper", action="store_true", help="Disable Whisper transcription")
    ap.add_argument("--ai-enrich", action="store_true", help="Use AI to infer title/subtitle/poses/themes from Whisper transcript")
    a = ap.parse_args()

    cfg = _load_cfg()
    script_text = a.script or ""
    if a.script_file:
        with open(a.script_file, encoding="utf-8") as f:
            script_text = f.read()

    scenes = None
    if a.scenes_file:
        with open(a.scenes_file, encoding="utf-8") as f:
            scenes = json.load(f)
    title = a.title
    sub = a.sub

    if a.topic and not a.audio and not script_text.strip() and not scenes:
        print("[AI] Generating video plan from topic...")
        plan = ai.direct(cfg, a.topic, max(0.25, a.duration / 60.0), a.lang, a.style_prompt)
        scenes = plan["scenes"]
        title = title or plan.get("title", "")
        sub = sub or plan.get("subtitle", "")
    elif a.audio and not script_text.strip() and not a.no_whisper and not scenes:
        print(f"[Whisper] Transcribing '{a.audio}' using '{a.whisper_model}'...")
        tr = engine.transcribe_audio(a.audio, model_size=a.whisper_model, language=a.whisper_lang, log=print)
        scenes = tr["scenes"]
        print(f"[Whisper] Detected language={tr['language']}, duration={tr['duration']}s, scenes={len(scenes)}")
        if a.ai_enrich and scenes:
            try:
                print("[AI] Enriching Whisper scenes with title, poses & themes...")
                plan = ai.from_transcript(cfg, scenes, style=a.style_prompt)
                scenes = plan["scenes"]
                title = title or plan.get("title", "")
                sub = sub or plan.get("subtitle", "")
            except Exception as exc:
                print(f"[AI] Enrich skipped ({exc}); continuing with Whisper scenes.")

    w, h = map(int, a.size.lower().split("x"))
    out_path, msg = engine.generate(
        script=script_text,
        out=a.out,
        duration=a.duration,
        audio=a.audio,
        voice=a.voice,
        theme=a.theme,
        size=(w, h),
        fps=a.fps,
        title=title,
        sub=sub,
        captions=not a.no_captions,
        progress=lambda f, s: print(f"[{int(f * 100):3d}%] {s}", flush=True),
        scenes=scenes,
        style={"look": a.look, "color": a.color, "hat": a.hat, "glasses": a.glasses},
        music=a.music,
        music_vol=a.music_vol,
        cap_scale=a.cap_scale,
        use_whisper=not a.no_whisper,
        whisper_model=a.whisper_model,
        whisper_lang=a.whisper_lang,
        tts_cfg={"api_key": cfg.get("eleven_api_key", ""), "model": cfg.get("eleven_model", "")},
    )
    print(f"Done: {out_path} ({msg})")


if __name__ == "__main__":
    main()
