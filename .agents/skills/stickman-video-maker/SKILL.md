---
name: stickman-video-maker
description: Makes vertical (1080x1920) or horizontal (1920x1080) stick figure videos for TikTok, YouTube Shorts, Reels, and YouTube from an audio file, script, or topic using this project's Stickman Studio engine, Faster-Whisper audio transcription, and AI Director. Use whenever the user provides or mentions an audio file (mp3, wav, m4a, voice-over), script, or topic and wants a stickman / stick figure video or Shorts/Reel/TikTok created.
---

# Stickman Video Maker (Stickman Studio Skill)

Goal: turn a user's audio file, script, or topic into one finished MP4 using this repository's `core` engine (`core/engine.py`, `core/ai.py`, `core/cli.py`), `faster-whisper`, and `ffmpeg`. Do not ask unnecessary questions if sensible defaults can be chosen; report the chosen theme, title, and output path clearly at the end.

## Defaults
- **Size:** `1080x1920` (vertical), `30 fps`, `H.264 + AAC`. Use `1920x1080` if the user asks for horizontal / standard YouTube, or `720x1280` for faster drafts.
- **Audio & Captions:** Always run `faster-whisper` (`small` model by default; `tiny`/`base` if fast CPU run needed, `large-v3-turbo` on GPU) to transcribe audio into timed 6–7 word scenes with word-level timestamps and automatic pose detection (`question`, `excited`, `normal`).
- **Theme:** `auto` (selects `rain`, `day`, or `night` per scene from keywords) unless the user specifies `rain`, `day`, or `night`.
- **AI Enrichment (`--ai-enrich`):** When Claude API or Ollama is configured in `~/.stickman_studio/config.json`, pass `--ai-enrich` so `core/ai.py` picks a short 2–4 word title, subtitle, per-scene poses/themes, description, and hashtags while keeping Whisper's exact timings.

## Workflow (Use Project CLI `core.cli`)

1. **Verify audio & dependencies:**
   ```bash
   ffprobe -v error -show_entries format=duration -of csv=p=0 "INPUT_AUDIO"
   ```
   Ensure Python dependencies from `requirements.txt` are installed (`numpy`, `pillow`, `imageio-ffmpeg`, `pyttsx3`, `faster-whisper`).

2. **Generate video from Audio (Whisper + Stickman Engine):**
   ```bash
   python -m core.cli --audio "INPUT_AUDIO" --out "output.mp4" --whisper-model small --size 1080x1920 --theme auto --ai-enrich
   ```
   - To force a specific title/theme or language:
     `--title "SHORT TITLE" --sub "SUBTITLE" --theme rain --whisper-lang en`
   - To customize character look or music:
     `--color "#1a237e" --hat cap --glasses --music "bgm.mp3" --music-vol 0.15`

3. **Generate video from Topic (AI Director + ElevenLabs / Offline / Silent):**
   ```bash
   python -m core.cli --topic "Your video topic" --duration 60 --voice eleven:auto --out "output.mp4"
   ```
   - `--voice eleven:<voice_id>` or `eleven:auto` uses your ElevenLabs key from config (every sentence is cached, so a repeat render is free; free ElevenLabs plans allow premade voices; Urdu needs a model listing Urdu such as Eleven v3).
   - Use `--voice offline` for local Windows speech, or `--voice silent` for silent video.

4. **Check Output Quality:**
   - Verify both video and audio streams exist:
     ```bash
     ffprobe -v error -show_entries stream=codec_type,codec_name,width,height,duration -of default=noprint_wrappers=1 "output.mp4"
     ```
   - Extract a verification frame and inspect it:
     ```bash
     ffmpeg -y -ss 2 -i "output.mp4" -frames:v 1 "check.png"
     ```
   - Confirm captions are not clipped, the stickman is visible, and duration matches the input audio. Delete temporary `check.png` after inspection.

5. **Deliver:**
   Present the finished MP4 path and summarize in 2–3 lines: what was generated, Whisper transcription/language detected, and the theme/title chosen.

## Programmatic API (For Backend / Custom Scripts)
- **Whisper transcription:** `core.engine.transcribe_audio(path, model_size="small", language=None, max_words=7)` -> returns `{"language", "duration", "scenes": [{"text", "start", "end", "theme", "pose"}]}`.
- **AI enrichment:** `core.ai.from_transcript(cfg, scenes, style="Storytelling")` -> adds `title`, `subtitle`, `description`, `hashtags`, and per-scene `theme`/`pose`.
- **Video render:** `core.engine.generate(...)`.

## Rules and Limits
- Never overwrite the user's original audio; always write to a new MP4 file.
- Without Whisper/script, never claim captions or poses match the spoken meaning.
- Do not use copyrighted music, logos, or characters.
