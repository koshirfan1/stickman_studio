STICKMAN STUDIO AI  -  topic -> script -> scenes -> finished stick figure video
===============================================================================
INSTALL (Windows)
 1. Install Python 3.10+ from python.org (tick "Add Python to PATH").
 2. Double-click run.bat (first time installs everything, about 2 minutes).
 3. Open the "Settings" tab, paste your Claude API key (console.anthropic.com), press Save.
    Free alternative: install Ollama (ollama.com), run "ollama pull llama3.1", choose Ollama in Settings.

HOW TO USE
 Tab 1  AI Director : write a topic, choose length / language / style, press Generate.
                      AI writes the script, splits it into scenes, picks title, description, hashtags.
                      "Get ideas" gives 10 video ideas for a niche. "Apply change" lets you tell the AI
                      things like "make it funnier", "shorten to 1 minute", "translate to Roman Urdu".
 Tab 2  Scenes      : full control. Edit every scene text, theme (rain/day/night/auto), pose
                      (normal/question/excited), add, delete, reorder, and preview each scene.
                      You can also paste your own script and split it into scenes.
 Tab 3  Make video  : your own audio (optional), length, voice, format (Shorts/TikTok or YouTube),
                      character colour / hat / glasses, captions, title, background music, save path.
 File menu          : save and open projects (.stk) so you can continue later.

AUDIO RULES
 - Your own audio given  -> video length = audio length.
 - No audio              -> an AI voice (Microsoft Edge voices, needs internet) reads the scenes and its
                            speed is fitted to the length you chose (limits +-40%). If the script is too
                            short/long the app tells you. 150 words = about 1 minute.
 - "No voice"            -> silent video of exactly the chosen length.

NOTES
 - 1080x1920 is slower than 720x1280. About 1-3 minutes of rendering per minute of video.
 - Urdu/Hindi in their own script may look broken in captions on some PCs; Roman Urdu or English is safest.
 - The API key is stored as plain text in  C:\Users\<you>\.stickman_studio\config.json . Do not share that file.
 - Use only music that you own or that is royalty-free.
 - Make an .exe:  pip install pyinstaller  then  pyinstaller --onefile --windowed app.py
