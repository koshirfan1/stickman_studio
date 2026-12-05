# Stickman Studio AI — Project Status & Next Steps Handoff

This document summarizes everything already built and verified in `stickman_studio`, and lists the exact remaining tasks so another agent can continue seamlessly.

> **Important User Rule:** Do **not** download or install large models (Whisper / Ollama / HuggingFace weights) automatically unless the user explicitly asks for it. Keep automated tests offline/mocked for model downloads.

---

## 1. Current Structured Folder Layout

```text
stickman_studio/
├── .agents/
│   └── skills/
│       └── stickman-video-maker/
│           └── SKILL.md          # Antigravity workspace skill wired to `python -m core.cli`
├── core/
│   ├── __init__.py
│   ├── ai.py                     # AI Director (Claude API & local Ollama)
│   ├── engine.py                 # Stickman Renderer, Edge/pyttsx3 TTS, Faster-Whisper, FFmpeg
│   └── cli.py                    # CLI runner (`python -m core.cli ...`)
├── backend/
│   ├── __init__.py
│   ├── api.py                    # Flask HTTP API for Electron frontend
│   └── requirements.txt
├── electron/
│   ├── assets/
│   │   └── icon.ico              # Generated app icon
│   ├── renderer/
│   │   ├── index.html            # 4-tab UI (AI Director, Scenes & Whisper, Make Video, Settings)
│   │   ├── style.css
│   │   └── app.js
│   ├── main.js                   # Spawns Flask backend on free port, native dialogs & shell IPC
│   ├── preload.js                # Safe `window.api` bridge
│   └── package.json
├── tests/
│   └── test_studio.py            # Offline unit/integration tests (API, mocked Whisper, render, CLI)
├── package.json                  # `npm start` -> runs Electron app
├── requirements.txt
├── run.bat                       # Windows launcher (venv + backend deps + Electron)
└── README.txt
```

---

## 2. What Is Already Done & Verified

- **Removed Tkinter GUI:** `desktop_tk/` and root `app.py` were removed; `run.bat` and `README.txt` now target the Electron + Flask app.
- **Structured Core & CLI:**
  - `core/ai.py`: Default Claude model updated to `claude-sonnet-4-20250514`; supports `direct()`, `edit()`, `ideas()`, and `from_transcript()` (to enrich Whisper-transcribed scenes with title, subtitle, description, hashtags, themes, and poses).
  - `core/engine.py`:
    - Added `transcribe_audio()` using `faster-whisper` (`word_timestamps=True`, `vad_filter=True`, splits into <=7-word caption chunks, infers `question`/`excited`/`normal` poses, caches loaded models in `_WHISPER_CACHE`).
    - Upgraded `generate()` to support timed Whisper scenes (`start`/`end`), `use_whisper`, `whisper_model`, `whisper_lang`, automatic output parent directory creation, `wrap()` empty-text safety, and `ff.stderr.close()` cleanup.
  - `core/cli.py`: Full CLI wrapper supporting `--audio`, `--topic`, `--script`, `--whisper-model`, `--ai-enrich`, character styling, and background music.
- **Workspace Skill Integration:**
  - Moved and updated `SKILL.md` into Antigravity's standard discovery path `.agents/skills/stickman-video-maker/SKILL.md`, pointing directly to `python -m core.cli` + `ffprobe` + frame verification.
- **Flask Backend (`backend/api.py`) & Electron App (`electron/`):**
  - Added routes: `/health`, `/voices`, `/themes`, `/options`, `/config` (`GET`/`POST`), `/ai/test`, `/ai/direct`, `/ai/edit`, `/ai/ideas`, `/ai/from_transcript`, `/split_script`, `/transcribe`, `/preview`, `/generate`, `/status/<job_id>`.
  - Fixed `JOBS` thread safety + pruning (`MAX_JOBS = 30`).
  - Fixed `electron/main.js`: removed destructive `taskkill /F /IM python.exe /T`, added free-port selection (`5000` fallback to ephemeral port), `venv`/`.venv` auto-detection, guarded `icon.ico`, and native IPC handlers (`dialog:openFile`, `dialog:saveFile`, `shell:openFolder`, `file:readJson`, `file:writeJson`).
  - Upgraded `electron/renderer/` to full 4-tab UI with live frame preview, Whisper transcription button, AI Director, `.stk` project save/open, `<video>` inside `.preview-area`, and bounded status polling (`10` max consecutive poll errors).
- **Verified Passing Checks (after final edits):**
  - `python -m unittest discover -s tests -v`: **5/5 tests passed** (`test_basic_endpoints`, `test_split_and_preview`, `test_transcribe_route_with_mocked_whisper_no_download`, `test_video_generation_api_and_cli`, `test_wrap_empty_text`).

---

## 3. Remaining Work / Next Steps for the Next Agent

### Priority 1: Whisper CUDA Fallback & Offline Cache Handling (`core/engine.py`)
1. **CUDA runtime fallback during `transcribe()`:** On Windows, `WhisperModel(size, device="cuda", ...)` can sometimes initialize without error and only fail when `m.transcribe(...)` runs if CUDA/cuDNN DLLs (e.g. `cublas64_12.dll`) are missing. Wrap `m.transcribe(...)` in `transcribe_audio()` so that a CUDA runtime error automatically falls back to a CPU `int8` `WhisperModel` instead of failing the request.
2. **Prevent surprise large downloads / improve UI feedback:**
   - Check which Whisper models exist locally in `~/.cache/huggingface/hub/` and optionally expose `cached_models` in `/options` so the UI can show which models are already downloaded vs require downloading.
   - Surface Whisper loading/transcription progress cleanly in the Electron UI logs.

### Priority 2: Interactive Live Verification (Electron + Real Audio + AI)
1. **Launch Electron UI (`npm start`):**
   - Verify Python backend connects (`Backend connected` green dot).
   - Verify native file dialogs (`Browse Audio`, `Browse Music`, `Choose Output`, `Open/Save .stk`), `Frame Preview`, and `Open Folder`.
   - Render a short video and verify `<video>` playback in the Electron preview pane.
2. **Test real Whisper + AI Director with user-provided inputs:**
   - Use an already-cached Whisper model (check `%USERPROFILE%\.cache\huggingface\hub` first; `models--Systran--faster-whisper-tiny` and `models--mobiuslabsgmbh--faster-whisper-large-v3-turbo` were seen there) with a real short voice sample.
   - Configure Claude API key or local Ollama in **Settings**, test **Test AI Connection**, **Generate Plan**, **Get 10 Ideas**, **Apply Change**, and **AI Enrich Scenes**.

### Priority 3: Packaging & Repo Cleanup
1. **Electron Build Configuration (`electron/package.json`):**
   - Currently `electron-builder` only packages `electron/`. To distribute an `.exe` installer (`npm run dist`), configure `extraResources` in `electron/package.json` to bundle `core/`, `backend/`, and a portable Python environment (or document external Python requirement).
2. **Cleanup:**
   - Remove stale legacy root `__pycache__/` (`ai.cpython-313.pyc`, `app.cpython-313.pyc`, `engine.cpython-313.pyc`).
   - Add an `ffmpeg` check to `/health` (or `/options`) so the Electron UI warns immediately if `ffmpeg` is unavailable.
   - Review `git status` and commit pending updates (`core/engine.py`, `tests/test_studio.py`, `HANDOFF_NEXT_STEPS.md`).
