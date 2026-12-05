# Stickman Studio AI: Status & Next Steps

> **Rule:** Do **not** download large models (Whisper / Ollama / HuggingFace) unless the user explicitly asks. Keep tests offline.

## Done and verified (2026-12-05, Linux)
- **UI crash fixed:** `const api = window.api;` threw a SyntaxError, so no button in the Electron app worked.
- **Security:** local-only API (no CORS, Host/Origin check, JSON only), no HTML injection from `.stk`/AI values,
  CSP, navigation blocked, project file IPC limited to `.stk`.
- **Default Claude model:** `claude-sonnet-5-5`; retired IDs saved in old configs are replaced automatically.
- **Engine:** input validation, atomic output (a failed render keeps the old file), real ffmpeg errors,
  "Use Whisper" off is respected, video-wide theme applies to `auto` scenes, timed scenes sorted.
- **Whisper:** CPU fallback when GPU transcription fails, `cached_models` in `/options` and in the UI.
- **Packaging:** `core/` and `backend/` bundled through `extraResources` (Python itself is not bundled).
- **Checks:** `python -m unittest discover -s tests` = 66/66 (24 studio + 19 ElevenLabs + 23 multi-key). Electron run on a virtual display (script split,
  preview, render, playback, save/open) and an unpacked Linux package connecting to its backend.

- **ElevenLabs voices (`core/tts_eleven.py`), several keys supported:** speech, voice list, model list (Urdu flag), credit check, 402/401/429
  explained, sentence cache, length matched with ffmpeg `atempo` (one billed request per sentence). Settings card,
  voice list in Make Video, character estimate. Verified with a fake network and in the real Electron UI on a
  virtual display (voices load, test shows credits, a video rendered with an `eleven:` voice).
  Keys: saved one by one (max 10), removable one by one, switched automatically on 401/402/404/429 only,
  voices of all keys merged, per-key credit test. Tests: `tests/test_eleven_keys.py`.

## Still needs a person (Windows PC / real accounts)
1. `run.bat` on Windows: native file dialogs, Open Folder, offline voice, `npm run dist` installer.
2. Real Whisper transcription with an already downloaded model and a voice sample (GPU fallback is only mock-tested).
3. Groq key, Claude API key or Ollama (Groq is only mock-tested): Test Connection, Generate Plan, Ideas, Apply Change, AI Enrich.
4. Online voices (edge-tts).
5. **ElevenLabs with a real key:** Test button, voice list, one render, then the same render again (log must say
   "0 new characters billed"). Check which of your models list Urdu and listen to a Urdu sentence.
   With 2+ real keys: empty one key (or use a free key with a library voice) and confirm the next key takes over.
   Request/response shapes follow the ElevenLabs docs but were never run against the live service.

## Known limitations
- Adding a new scene to a timed Whisper transcript makes all timings get re-estimated.
- Hindi (Devanagari) and Urdu-script captions are untested; the caption font may not support them.
