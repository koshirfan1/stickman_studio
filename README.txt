STICKMAN STUDIO  -  script (+ optional audio) -> stick figure video
=====================================================================
INSTALL (Windows)
 1. Install Python 3.10+ from python.org (tick "Add Python to PATH").
 2. Double-click run.bat  (first time it installs everything, ~2 minutes).
 3. The app window opens. Write script, choose length, press "Create Video".

HOW IT WORKS
 - Script only  : an AI voice (Microsoft Edge voices, needs internet) reads it.
                  Speed is adjusted so the video matches the length you chose.
                  If your script is too short/long for that length, the app tells you.
                  (Rule of thumb: 150 words = 1 minute.)
 - Script+audio : your audio is used as is. Video length = audio length.
 - Audio only   : needs optional faster-whisper (pip install faster-whisper) for captions.
 - "No voice"   : silent video of exactly the chosen length (add music later).
 - Scenes change by keywords in each sentence (rain/london = rainy, night/dark = night,
   sun/happy = day). "?" sentences: thinking pose, "!" sentences: jumps and raised arms.

TIPS
 - 1080x1920 takes longer. Use 720x1280 for tests. Roughly 1 min of video = 1-3 min render.
 - Write short sentences. Each sentence = one caption on screen.
 - Urdu/Hindi script captions may look broken on some PCs (font shaping). Roman Urdu or English captions are safest.
 - Make a single .exe:  pip install pyinstaller  then  pyinstaller --onefile --windowed app.py
