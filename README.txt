STICKMAN STUDIO AI  -  topic / script / Whisper audio -> finished stick figure video
========================================================================================

PROJECT STRUCTURE
-----------------
  core/
    ai.py        AI Director (Claude API & local Ollama)
    engine.py    Stickman animation renderer, Edge/Offline TTS, Faster-Whisper & FFmpeg
    cli.py       Command-line runner (`python -m core.cli ...`) used by SKILL.md
  backend/
    api.py       Flask HTTP backend for the Electron app
    requirements.txt
  electron/
    main.js      Electron main process (auto-starts backend on free port, native file dialogs)
    preload.js   Safe IPC bridge
    renderer/    4-tab modern UI (AI Director, Scenes & Whisper, Make Video, Settings)
    assets/      App icon (icon.ico)
  .agents/skills/stickman-video-maker/
    SKILL.md     Antigravity workspace skill wired directly to `python -m core.cli`
  tests/
    test_studio.py  Automated backend, Whisper, and MP4 render tests

INSTALL & RUN (Windows)
-----------------------
  1. Install Python 3.10+ (tick "Add Python to PATH") and Node.js 18+.
  2. Double-click `run.bat` OR run manually:
       pip install -r backend/requirements.txt
       npm run install:electron
       npm start
  3. CLI / Skill usage:
       python -m core.cli --audio voice.mp3 --out video.mp4 --whisper-model small --ai-enrich
       python -m core.cli --topic "Why cats purr" --duration 60 --out video.mp4

BUILD A WINDOWS INSTALLER
-------------------------
  cd electron && npm run dist      (output: electron/release/)
  The installer bundles core/ and backend/ but NOT Python. The target PC needs
  Python 3.10+ on PATH with:  pip install -r resources/backend/requirements.txt

AI & WHISPER SETTINGS
---------------------
  - Free option: Settings tab -> Groq -> paste a key from console.groq.com/keys -> Save Settings.
    Save again with another key to add it; the app switches keys when one is limited or rejected.
  - Or paste a Claude API key (console.anthropic.com), or select Ollama.
  - Settings are stored locally in  C:\Users\<you>\.stickman_studio\config.json .
  - Whisper (`faster-whisper`) runs locally on GPU (CUDA) when available or CPU (`int8`).
