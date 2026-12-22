STICKMAN STUDIO AI  -  topic / script / Whisper audio -> finished stick figure video
========================================================================================

PROJECT STRUCTURE
-----------------
  core/
    ai.py        AI Director (Claude API & local Ollama)
    engine.py    Stickman animation renderer, Offline/ElevenLabs TTS, Faster-Whisper & FFmpeg
    tts_eleven.py  ElevenLabs voices (speech, voice list, models, credits) with a local cache
    storybook.py Storybook look: painted market square, 3 original characters, long cast shadows
    cli.py       Command-line runner (`python -m core.cli ...`) used by SKILL.md
  backend/
    api.py       Flask HTTP backend for the Electron app (classic routes)
    studio.py    Studio v2 routes (/v2/...): projects, step runner, shot pictures, asset library, render jobs
    requirements.txt
  electron/
    main.js      Electron main process (auto-starts backend on free port, native file dialogs)
    preload.js   Safe IPC bridge
    renderer/    index.html + studio.css + js/   Studio: the step-by-step wizard (Brief, Script, Scenes, Assets, Audio, Preview, Export)
                 classic.html + app.js + style.css  Classic editor (Whisper audio, .stk projects, niche generator), opened from Studio
                 fonts/       Archivo and Noto Naskh Arabic (SIL OFL), bundled because the app allows no web fonts
    assets/      App icon (icon.ico)
  .agents/skills/stickman-video-maker/
    SKILL.md     Antigravity workspace skill wired directly to `python -m core.cli`
  tools/
    ui_smoke.py  Drives the Studio UI in headless Chromium against the real backend and saves screenshots
  tests/
    test_studio.py  Automated backend, Whisper, and MP4 render tests
    test_eleven.py  ElevenLabs tests (fake network, no key needed)

INSTALL & RUN (Windows)
-----------------------
  1. Install Python 3.10+ (tick "Add Python to PATH") and Node.js 18+.
  2. Double-click `run.bat`. It creates the Python virtual environment, installs
     backend dependencies, installs Electron dependencies if missing, and starts the app.
     To run manually from the project root:
       python -m venv venv
       venv\Scripts\python.exe -m pip install -r backend/requirements.txt
       npm --prefix electron install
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

ELEVENLABS VOICES (optional, paid or free plan)
-----------------------------------------------
  1. elevenlabs.io -> profile -> API keys -> create a key (allow text-to-speech; add "voices read" and
     "user read" if you want the voice list and the credit display).
  2. Settings tab -> ElevenLabs -> paste the key -> pick the voice model -> Save Settings.
     Several keys are allowed (max 10): paste one at a time or separated by commas; each Save adds to the list,
     and every saved key has its own Remove button.
     "Test ElevenLabs" shows your plan and credits left, and which models list Urdu.
  3. Make Video tab -> Voice -> choose one under "ElevenLabs (your account)". Use "Load ElevenLabs voices" to refresh.
     CLI:  python -m core.cli --topic "..." --voice eleven:<voice_id> --out video.mp4
  - Free plans can only use "premade" voices through the API (library voices answer "paid plan required").
  - Urdu needs a model whose language list contains Urdu (Eleven v3 or newer). Multilingual v2 and
    Flash v2.5 do not list Urdu; Hindi works there.
  - With several keys: when a key runs out of credits, is rejected, is rate-limited, or its account does not own the
    chosen voice, the next key is used automatically (the key that worked last is tried first). The log tells you
    which key was skipped and why (only the last 4 characters of a key are ever shown). Server errors or invalid text
    are NOT passed to other keys. Premade voices exist in every account; cloned voices only in their own account.
    "Test ElevenLabs" lists the credits of every key and the total.
  - Each sentence is sent once and cached in  ~/.stickman_studio/tts_cache  (max 400 MB), so rendering the same
    text again costs no credits, even for a different video length. The video length is matched afterwards by
    speeding up or slowing down the voice (about -25% to +35%); if the script is too short or long the app says so.
  - The key is stored in config.json like the other keys (plain text, this PC only). Never share that file.

VOICES FROM VOICE IDS (Director v2, step 1)
-------------------------------------------
  Give every role an ElevenLabs Voice ID, then write the script as  "Role: text"  (a line with no role uses the narrator):
    PUT /v2/projects/<id>/voices   {"voices": {"Girl": "<voice id>"}, "narrator": "<voice id>", "gap": 0.4, "model": ""}
  It is saved in the project as voices.json (ids only, never an API key). When the roles change the answer says
  "roles_changed": true: run the "script" step again so "Girl: ..." is read as a line of the role Girl.
  - One clip per line; a line starts and ends exactly where its clip does (no Whisper, no silence detection).
  - Gap between lines: 0.4 s. A line ending in [pause] (1 s), [pause 2.5] (seconds, up to 3) or "..." gets a longer gap.
    The gap is silence we add ourselves: no pause tag is ever sent to ElevenLabs (its docs: <break> does not work with
    Eleven v3 / v4, and [pause] is not a documented tag). "..." inside a line stays in the spoken text and never splits a line.
  - Cost before spending: POST /v2/projects/<id>/voice-estimate  (characters, new vs already cached, credits left).
  - A clip is cached by (text, voice, model, settings): a re-render never pays twice. If credits run out or a rate limit
    hits, the batch stops at that line, says which lines are finished (job: done_lines), and the next run continues there.
  - One finished audio file + a script: lines are found from the pauses of the audio (ffmpeg silencedetect, -35 dB, 0.25 s).
    If the number of speech blocks differs from the number of lines the times are estimated and you are told.

SILENT ACTING AND SHOTS WITH NOBODY (Director v2, step 2)
---------------------------------------------------------
  Per shot (PUT /v2/projects/<id>/shots, or written by the AI):
    "talk": false      the speaker's mouth stays still while the audio plays (true = default, mouth follows the voice)
    "cast": []         nobody is in the shot: only the place and its props are drawn, and no speaker is added
    "cast": ["gulu"]   same meaning as cast_present (the speaker is still added automatically)
  Only an explicit  "cast": []  means nobody. The older  "cast_present": []  keeps its meaning (the speaker is added),
  and a missing field still gives the default cast. A person's later non-empty cast_present edit wins over an old "cast": [].
  Project default: PUT /v2/projects/<id>/brief  {"mouth": "audio"|"still"}.  A shot's own "talk" always beats the project value.
  Plans that use none of this are stored and drawn exactly as before (no new fields are written, frame hashes unchanged).
  The fake cast id "none" is not needed any more.

SOUND EFFECTS (Comedy mode, step 1)
-----------------------------------
  Ten short sounds made by code with ffmpeg (nothing shipped or downloaded): pop, whoosh, boing, thud, slap, ding,
  record_scratch, slurp, gasp, sparkle. Each is under 1.5 s and cached in ~/.stickman_studio/sfx by id + generator version.
  A shot asks for them:  "sfx": [{"id": "boing", "at": 3.2, "vol": 0.8}]   (at = seconds from the start of the video, vol 0-1, default 0.8)
  Unknown ids, non-numbers and bad volumes are dropped with a note in the shot repairs; a cue that falls outside its shot's time on the
  audio is dropped at render and reported in the render message. At most 6 cues per shot.
  Brief:  PUT /v2/projects/<id>/brief  {"sfx": true|false, "sfx_vol": 0.7}  (default on, 0.7 = how loud effects are against the voice).
  The effects are mixed over the voice (and music) without changing the voice level or the video length. A project without cues
  renders with exactly the same ffmpeg command and audio as before.

CAMERA EFFECTS: PUNCH AND SHAKE (Comedy mode, step 2)
-----------------------------------------------------
  A shot asks for them:  "fx": [{"type": "punch", "at": 3.2, "scale": 1.3, "hold": 0.6},
                                {"type": "shake", "at": 5.0, "amp": 0.012, "dur": 0.4}]      (at = seconds from the start of the video)
  punch  snaps into the centre of the picture (scale 1.0-1.6, default 1.25) in 0.08 s, holds (0-3 s, default 0.6), eases back in 0.2 s.
  shake  slides the picture around, dying away over dur (0.05-2 s, default 0.4); amp is a fraction of the width (0-0.05, default 0.012).
         Edges are repeated, never black. The movement is a fixed function of the time, so two renders give identical frames.
  Drawn on the finished picture (background, props, characters, weather) and under the caption, which never zooms or shakes.
  Out-of-range numbers, unknown types and a missing "at" are dropped with a note; an effect that starts outside its shot is dropped at
  render. Plans without "fx" render exactly as before. Only the storybook look draws effects.

TEXT GAGS: SIGNS AND LABELS (Comedy mode, step 3)
-------------------------------------------------
  Sign   a board on a post with words on it, drawn by code (no library file needed). It is an ordinary placed prop in the shot:
         {"id": "prop.sign", "text": "SALE", "x": .7, "y": .6, "height": .2, "path": [...], "visible": [3.0, 6.0], "bob": .004}
         "sign" works as a short id. Text is 1-24 characters (spaces tidied, two lines if long); a sign with no or too long text is dropped
         with a note. x, y, height, path, bob, shadow, visible and ease work as for any prop object. Not part of the "props drawn" lists.
  Label  words that pop up over the picture:  "fx": [{"type": "label", "text": "WAIT WHAT?", "at": 4.0, "dur": 1.2, "pos": "auto"}]
         text 1-24 characters, dur 0.2-6 s (default 1.2), pos = auto (default) | top | middle | bottom.
         It pops in over 0.15 s, is drawn after punch and shake (so it does not jitter), and sits under the caption.
         auto picks the place that covers no character's head (and the least of the caption); an explicit pos is kept, and the
         Reviewer warns ("label_covers_face") when it would cover a face. Heads come from core/layout.py, the same numbers the
         caption check uses; figures that are only props are not checked.

COMEDY STYLE (Comedy mode, step 4)
----------------------------------
  Set the brief's style to "comedy" (any case; PUT /v2/projects/<id>/brief {"style": "comedy"}). Then:
  - the script writer is told the shape of a short comedy: a hook, a baseline, a chain of small scenes that escalate, one peak, and an end
    on the last punchline (core/comedy.py, SCRIPT_GUIDE). Your own pasted script is never changed.
  - the Director v2 is also told the real vocabulary (the sound ids, punch / shake / label with their ranges, the sign prop) and that
    every "at" lies inside its shot. It may fill "sfx", "fx" and signs from that vocabulary only; unknown ids and types are dropped with a
    note, a time outside its shot goes back to the AI once with the exact numbers, and if it is still wrong it is moved inside the shot.
  - any other style: nothing about comedy is sent, and sound or camera effects an AI adds anyway are left out with a note.
    The simple (offline) planner never adds effects, so a failed AI call gives a plain video.
  - the Reviewer also checks: an effect outside its shot ("effect_outside_shot", it would be left out), more than 4 effects in one shot
    ("too_many_effects"), and for comedy a plan with no gags at all ("comedy_no_gags") or an effect on every shot of 4+
    ("comedy_effects_everywhere"). Warnings only.
  Changing the style to comedy makes the shots and review steps stale (re-plan); other styles keep their old results.

COMEDY IN THE SCREENS (Comedy mode, step 5)
-------------------------------------------
  Brief      "Comedy mode" switch: sets the style to comedy (Style is greyed out while it is on; switching it off goes back to Storytelling).
  Scenes     each shot card has a "Comedy: sounds, effects and a sign" section: sound effects and camera effects (punch in, shake, pop-up words)
             as chips you click to remove, with an add row (what, at which second, words). Times count from the start of the video; when the
             voices exist the card says when the shot is on screen and refuses a time outside it. A sign is added with its words and then
             listed with the other placed props (move or remove it there). Half-typed values survive the card repainting after a save.
             The big picture on the right does not show the effects; they appear in the rendered video.
  Audio      "Sound effects" switch and volume (the brief's sfx and sfx_vol).
  Backend    GET /v2/vocab has a "comedy" block (sound ids, effect types, limits); the project view has "windows" ({shot id: [start, end]})
             when exact line times exist.
  Tests      tests/ui/run.js drives all of it in the headless DOM (29 checks); tests/test_comedy_style.py covers the two backend additions.

STUDIO SCREENS FOR VOICES AND THE DIRECTOR (Director v2, step 6)
-----------------------------------------------------------------
  My voices (microphone button, top bar)   your saved ElevenLabs voices: Voice ID + Look up (fills name, gender, age, languages, tags
       from ElevenLabs; what it cannot tell is flagged for you to check), Play sample (shows the character cost first; nothing is
       spent until you say yes; a repeated sample is free), edit, favourite, default narrator, delete (a voice that saved videos use
       asks first). A failed lookup says why and you can still save the voice by typing its name and gender.
  Script screen > Voices for this video    for each role (and the narrator): pick a saved voice or paste any Voice ID; Pick voices for me
       (casts from your library, nobody shares a voice while enough fit; a role nothing fits says "Needs a voice"); the cost; Make
       voices (progress per line; a quota stop says which lines are finished and kept, run again to continue); Design video (voices ->
       exact times -> every shot designed -> review, then the scenes open). Without an ElevenLabs key it plans with estimated times.
  Scenes screen   each shot card shows why the shot is as it is, a "Mouths move with the voice" switch, how the characters stand, the
       props, and Placed and moving props with what each one does in plain words (moves from 7.5 s to 10.2 s, gets smaller, changes
       into Broken heart at 9.4 s, in the air); across/down/height can be changed or the prop removed.
  Auto mode       with ElevenLabs voices it makes the voices, designs every shot with the director and renders, in one click.
  Everything is built with h() (no markup from user or AI text), every control has a <label for>, status areas are aria-live, failures
  are shown in the page (never alert()), and the screens never see or store an API key.
  Tests: tests/test_ui.py runs the screens in a headless DOM (jsdom) against the real backend with fake voices and a fake AI
  (tests/ui/server.py, tests/ui/run.js). One-time:  cd tests/ui && npm install   (without it the browser run is skipped).
  Background jobs: POST .../timing and .../design take {"async": true} and answer {"job_id"}; poll GET /status/<id> as for a render.
  DELETE routes: a body may not arrive (Node sends no Content-Length for DELETE; electron/main.js now sets it), so the screen confirms
  with ?confirm=1.

DIRECTOR V2: THE AI DESIGNS EVERY SHOT (Director v2, step 5)
-------------------------------------------------------------
  Script + exact line times + the voices of each role + what the library has  ->  a shot plan with motion  ->  a finished video.
    POST /v2/projects/<id>/timing  {"voice": "estimate" | "eleven:auto" | "eleven:<voice id>"}
         makes each line's voice ONCE (cached, so the render afterwards costs nothing) and saves timing.json: the exact start and
         end of every line, the ones the render will use. "estimate" = from the text length, no voices, says so. A quota or rate
         limit stops cleanly (429 + the finished lines); run again to continue. GET returns it (source "none" when the words changed).
    POST /v2/projects/<id>/design  {"voice": ...}     timing -> Director v2 -> review in one call. Answer: used_ai_director,
         warnings, assets (what was reused / drawn), the project. Without an AI the simple planner makes the shots and the answer
         says so; a rate limit or a plan that never becomes valid does the same, with the reason.
    python: pipeline.design(project_dir, cfg, timing=...), pipeline.run_step(d, "shots") (v2 whenever timing.json fits the script)
  - The AI is told: the lines with their start/end seconds, who speaks each role (voice name, gender, age), the painted places, the
    drawn props by size, the saved figures, the characters, and the story rules (one idea per shot; weather and time follow the mood;
    a shrinking figure leaves; a floating heart swaps to a broken one on the turning word; same place unless the story moves).
    It answers JSON only: shots (location, time, weather, pose, talk, cast, props incl. moving props, camera, why) and "needs".
  - Needs (things the library lacks), in this order, at most 8 NEW assets per video: the library (free), a saved figure (free),
    a colour variant made by code (free), a very similar drawn prop (free), else one AI drawing (figures: core/assets/figures.py).
    What cannot be built (no AI, the cap, a drawing that keeps failing) is left out with a note; the video is still made.
  - Checked by code, then sent back ONCE with the exact errors: every shot has a character or a prop; every time (path, visible,
    swap) lies inside its shot (a shot is on screen from just before its first line to just before the next shot's first line);
    positions stay inside the picture. Still wrong after the redraw: times and positions are pulled inside, and it is noted.
  - The reviewer (v3) also checks: a prop that leaves the picture, one hidden behind another (a figure passing behind a bench),
    times outside the shot, a caption over a figure's face (not for a figure seen from behind), an empty shot.
  - shot "pose" (normal | question | excited) and "why" (one line) are stored; "talk": false keeps the mouths still.

FIGURES: A CHARACTER IN A NEW POSE (Director v2, step 4)
---------------------------------------------------------
  A figure is a library character (one that has a vector drawing: school girl/boy, grandfather, doctor, chef ... not the three
  original code-drawn ones) redrawn by the AI in a pose it does not have. It is saved as a normal prop (source "vector", origin
  "generated", params.base = the character id, params.pose = the pose), so the library, name matching and prop_art treat it
  like any prop, and it can be placed and moved with the prop objects of step 3.
    poses:  back | seated | walking | holding:<object>   and combinations joined by "+"   (back+walking = walking away)
    POST /v2/assets/figure  {"base": "school_girl", "pose": "back+walking", "name": "girl walking away"?, "context"?}
    GET  /v2/assets/figure-bases                     the characters a figure can be made from
    python: core.assets.figures.ensure_figure(ask_fn, library_root, base, pose, name="")
  - ONE request per new figure (up to 3 redraws if the checks fail); a saved figure is never redrawn: the same character in the
    same pose returns the saved one with zero AI calls. If every attempt fails nothing is saved (a label card is returned).
  - The AI gets the base character's shapes as the reference and the rule "keep the same colours, proportions and outline style;
    change only what the pose needs", then the usual shape validation and quality checks, plus these figure checks:
      all poses     enough shapes for a person, something changed from the reference, the reference colours kept
      back          no face shapes (eyes, mouth, nose, cheeks), and the head is covered by hair (no skin showing on it)
      seated        the head is lower than standing, and the bench legs or feet reach the ground line
      other poses   the person keeps the reference height
  - The checks are structural: they cannot see whether a bat is really in the hand or the legs really stride. Look at new figures.

PLACED AND MOVING PROPS (Director v2, step 3)
---------------------------------------------
  An entry of a shot's "props" is a plain id (as always: a fixed slot in the back row) or an object:
    {"id": "prop.girl_walking_away", "x": .72, "y": .80, "height": .26,
     "path": [{"t": 7.45, "x": .72, "y": .80, "scale": 1.0}, {"t": 10.19, "x": .90, "y": .62, "scale": .5, "ease": "out"}],
     "bob": .004, "shadow": false, "visible": [7.45, 10.19], "swap": {"at": 9.35, "to": "prop.broken_heart"}}
  x, y = fraction of the frame (y = the feet line). height = fraction of the frame height (beats the size class; a wide prop
  is only kept inside the frame, not squeezed to 36% of its width). t, visible and swap.at are seconds from the start of the
  video. path = keyframes, linear between them (ease: linear | in | out | inout; a keyframe's ease is the one of the move TO
  it); before the first keyframe the prop waits there, after the last it stays. A keyframe without x, y or scale keeps the one
  before. bob = vertical sine (fraction of the frame height). swap changes the picture at that second, not the place.
  Placed props standing on the ground: the one lower in the picture is in front. Props in the air (shadow false: flying, floating)
  are in front of all of them, so a ball is never hidden by the person who hit it. Placed props are drawn behind the characters.
  Plain-id shots render exactly as before (a test pins the frame). Bad values are dropped with a note, never guessed.
  Code: core/props_plan.py (validation + motion maths), StorybookRenderer.layer_props.

VOICE LIBRARY: YOUR OWN SAVED VOICES (Director v2, step 1a)
-----------------------------------------------------------
  Add a voice once by Voice ID; every project then casts from these voices. Saved in  ~/.stickman_studio/voices.json
  (next to config.json). It holds voices only, never an API key.
    GET    /v2/voice-library                          the saved voices + the default narrator
    POST   /v2/voice-library/lookup  {voice_id}       asks ElevenLabs (GET /v1/voices/<id>) and returns form fields to correct.
                                                      A failed lookup (offline, a shared-library voice, no key) says why and you
                                                      can still save the voice with a name and gender typed by hand.
    POST   /v2/voice-library         {voice_id, name, gender, age, languages, tags, notes, favourite, default_narrator}
    PUT    /v2/voice-library/<id>    edit, favourite, default narrator
    DELETE /v2/voice-library/<id>    a voice that saved projects use answers 409 {used_by}; send {"confirm": true} to delete
    POST   /v2/voice-library/sample  {id, text?}      Play sample: first answers the character cost (nothing is spent);
                                                      with {"confirm": true} it makes the clip (cached by voice, model, text)
    POST   /v2/projects/<id>/voices/cast  {roles?, overrides?: {role: library id}, apply?}
                                                      picks a saved voice per role (gender, age, tags; the narrator voice for the
                                                      narrator). Nobody shares a voice while enough fitting voices exist; if the
                                                      library has too few, the role says "shared". A role nothing fits is
                                                      "needs_voice": it is never given a stock voice. With apply the project saves
                                                      ids only (voices.json: voices, refs, narrator, narrator_ref).
  - With at least one saved voice the renderer's automatic casting uses ONLY these voices (never the stock list).
  - A project whose library voice was deleted opens with  problems: [{role, message}]; cast the role again or pick another.

STORYBOOK LOOK (painted scene, several characters)
--------------------------------------------------
  Pick "Storybook" under Look in the app, or use the CLI:
       python -m core.cli --look storybook --scenes-file scenes.json --voice silent --duration 14 --out demo.mp4
  scenes.json can include a speaker index (the character's engine_index in core/assets/library/characters) and
  cast_present (character ids to show in that shot). Chacha Bilal, Gulu and Khala Rukhsana keep indices 0, 1 and 2;
  added vector characters such as school_boy, doctor and farmer can speak and appear when listed in the cast.
  Original characters and the painted background are drawn in code (core/storybook.py); vector character artwork
  lives in each character manifest under core/assets/library/characters/.

STUDIO (WIZARD) UI
------------------
  Home -> pick "I have a script" (lines like "Gulu: kya hua?" or "Doctor: ..." choose the speaker; Urdu script works)
  or "Write it for me" (needs an AI key).
  Then move down the rail: Script (edit lines, saved as you type) -> Scenes (storyboard strip, per-shot place/time/weather/mood, live picture)
  -> Assets (what is drawn vs only planned) -> Audio (voice, music, captions) -> Preview (render + player) -> Export (title, description, hashtags).
  "Auto" mode (top right) runs script, scenes and render in one click. "Classic editor" keeps the older all-in-one screen.
  Things the plan can name but the video cannot show yet (locations without a painter, props without artwork,
  transitions, separate voices per character) are marked "planned" in the UI.
  UI check:  pip install playwright && playwright install chromium && python tools/ui_smoke.py

CAMERA (core/camera.py)
-----------------------
  Each shot has "camera": {"shot": wide|medium|close, "move": none|slow_push|pan_left|pan_right}.
  wide and medium standing still are the picture exactly as before (all old plans say medium), so nothing changes for them.
  close zooms in 1.6x on the speaker's head (the speaker's picture is recorded while the characters are drawn).
  slow_push zooms in about 12% over the shot, pan_left / pan_right slide about 3% of the width either way (with a small
  fixed zoom so the picture's edge never shows). A move starts with the shot's first line and ends where the next shot starts.
  The camera works on the background, props, characters and weather; the grain, the comedy effects (punch, shake, label) and
  the caption are added after, so the caption never zooms. Only scenes with close or a move carry a "camera" key.
  Same plan -> same frames, a second render is identical. Tests: tests/test_camera.py.

SLIDE TRANSITION AND COMEDY PACING
----------------------------------
  transition_in: "slide" (only used when the place changes, like fade; otherwise it becomes cut) now draws: the new shot slides in
  from the right over the first 0.25 s (eased), over the old shot's last picture. Only the shot's first line carries
  "transition": "slide" in the scene, so every older plan is stored, hashed and drawn exactly as before. "cut" stays an instant cut,
  "fade" stays the 0.3 s fade. During a slide the Look fade is not used (no double effect).
  Comedy only: the Director is told that shots of about 2 to 6 seconds work well, mostly hard cuts, and to cut away and come back
  to the same place when the story allows it; the Reviewer warns (never errors) about a comedy shot longer than 8 s
  (code comedy_long_shot). Other styles get neither. Tests: tests/test_slide.py.

EXPRESSIVE FACES (core/face.py)
-------------------------------
  Off by default. Switch on per project with the brief field "faces": "expressive" (values: natural | expressive), or per shot with an
  "expression" list. Otherwise the three code-drawn characters (Chacha, Gulu, Khala) keep the face they always had and every old
  plan is stored, hashed and drawn exactly as before.
  A face is one of 12 presets: neutral, happy, sad, angry, surprised, scared, thinking, shy, smug, deadpan, shout, laugh (the first
  8 are the shot's "emotion" values, so an expressive project shows each shot's emotion on the face). A preset sets eye
  openness, pupil size, brow slope and height, the mouth at rest, and the three mouth shapes used while talking.
  Mouth shapes: closed, small, wide, oh, teeth, smile, frown, grin. While talking the shape follows the voice level in three steps
  and the middle step alternates with "small" by frame number (no randomness).
  Shot field "expression": [{"at": 7.45, "face": "angry"}, ...] changes the speaker's face at those seconds (seconds from the START of
  the video, like fx). Up to 12 beats; unknown faces and bad times are dropped with a repair note; a beat outside its shot is
  reported by the Director's check and dropped by its last-resort clamp. The speaker takes the beats, the others keep the shot's face.
  Left out on purpose: the 12 static picture characters (no face changes), real lip-sync from phonemes, eyes that follow things.
  Screens for faces (a switch in the Brief and beats on the shot card) and Director/Reviewer wording are Step 8 of the plan; until then
  the field is set in brief.json / shots.json (or through the API: PUT brief {"faces": "expressive"}). Tests: tests/test_faces.py.

GESTURES (core/gesture.py)
--------------------------
  Shot field "gesture": [{"at": 8.0, "pose": "point"}, ...] moves the SPEAKER's hands (the arms bend to reach them) at those seconds
  (from the START of the video, like fx). Poses: down (rest), point (right arm out), wide (both out), head (hands on head),
  belly (hands on belly), wave (right arm up and waving). A pose stays until the next beat; before the first beat, and for everyone who
  is not speaking, the arms do what they always did. Only the three code-drawn characters (the 12 picture characters stay as they are).
  Up to 12 beats; unknown poses and bad times are dropped with a repair note; a beat outside its shot is reported by the Director's check
  and dropped by its clamp. A hand never gets closer than 32 design units to the edge of the character's box, so arms stay in the picture.
  It works with faces (core/face.py), the camera and the effects. Upper body only: no legs, walking, sitting or in-betweens.
  Like faces, there is no screen for it yet (Step 8): set it in shots.json. Tests: tests/test_gestures.py.

WHICH CHARACTERS CAN CHANGE THEIR FACE (core/assets/drawn.py)
-------------------------------------------------------------
  Three characters are drawn by code (Chacha, Gulu, Khala): their face (core/face.py) and hands (core/gesture.py) can change. The other
  twelve are still pictures from the library: they can stand in a shot and speak (the mouth opens), but face and arms never change.
  drawn()["expressive"] lists the code-drawn ones; drawn()["cast"] now lists the characters the renderer can really show (the
  code-drawn ones plus those that have a drawing in the library), instead of always all of them. Nobody is hidden: /v2/vocab and the
  library rows keep every character and carry "expressive": true|false next to "drawn". The library card says "Drawn by code: face and
  hands can change." or "Still picture: its face and arms never change." and the Director's character list marks the static ones
  "[static picture: no face changes, no gestures]". Tests: tests/test_expressive_flag.py.

LIGHT (core/light.py)
---------------------
  Shot field "light": {"dark": 0 to 0.8, "sources": [{"kind": "tv"|"window"|"lamp", "x": 0-1, "y": 0-1, "color": "#rrggbb" or [r,g,b],
  "radius": 0.1-1}]} (a bare list is read as the sources; up to 3). x, y are fractions of the picture, radius a fraction of its width.
  Every source draws a soft glow; a "tv" and a "window" also throw a beam on the floor (the window's leans toward the middle); a TV
  flickers a little (a fixed function of time: a second render is identical). "dark" is a darker, slightly blue mood; with sources and
  no "dark" the picture is darkened by 0.3 so the glow shows ("dark": 0 keeps it as bright as it was).
  Drawn on the finished layers (place, props, characters) before the camera, the grain, the effects and the caption, so the light moves
  with the scene and the caption stays white. A shot without "light" is drawn exactly as before, and unknown kinds or bad numbers are
  dropped with a repair note. Left out: a small scene shown inside the TV screen. No screen for it yet (Step 8): set it in shots.json.
  Tests: tests/test_light.py.

THE PLACES AND THE TV ROOM (core/locations.py)
----------------------------------------------
  Checked, not assumed: all 13 old locations have their own painter and their own picture (no two renders are equal; the kitchen is a
  real kitchen, not the bazaar). tests/test_tv_room.py now guards this for every location in the library.
  New: "tv_room" (names: tv room, tv lounge, television room, lounge, tv wala kamra): a sofa, a television on a low cabinet, a window
  with curtains, a frame, a standing lamp and a rug on a wooden floor, painted in the same code-drawn style as the other places. With time
  "night" the room is dark and the screen lights it (a blue glow and a spill on the floor); the shot field "light" (core/light.py)
  adds a flickering beam on top. Pick it with location "tv_room" and time "night" for a dark TV room.
  The two library counts in tests/test_assets.py (13 -> 14 locations) were the only existing test lines changed.

DIRECTOR, REVIEWER AND SCREENS FOR CAMERA, FACES, HANDS AND LIGHT (core/direction.py)
-------------------------------------------------------------------------------------
  Brief switch "Expressive faces" (brief.json "faces": "natural" | "expressive"). With it on, or with the style comedy, the Director is
  given "Picture rules" built from the code (camera, expression, gesture, light: the real ids and limits) and may use the fields; with
  neither, expression / gesture / light are taken out of its answer with a repair note, and the offline planner never writes them.
  The camera needs no switch (close-ups and moves work for every project). The shots step re-runs when the switch changes.
  Reviewer (warnings, never errors): a close-up with nobody listed in the shot (code close_without_speaker), a face or hand beat
  outside its shot (beat_outside_shot), more than 6 face or hand beats in one shot (too_many_beats), and a still-picture speaker given a
  face or hand beat (static_character_beat: it cannot show it). The Director's own check still sends a beat outside its shot back once.
  Screens: the Brief has the switch; a shot card has a "Look: faces, hands and light" box (add / remove face changes, hand poses and
  lights, set the darkness; times are checked against the shot's window, a still-picture speaker is told it cannot change). The Transition
  field no longer says "planned": slide and fade are drawn. Tests: tests/test_direction.py and 5 new jsdom checks in tests/ui/run.js.

EVEN LOUDNESS (optional, off by default)
----------------------------------------
  Brief field "loudness": true (Audio screen: "Even out the loudness") brings the finished sound (voice + music + sound effects) to
  -16 LUFS with ffmpeg's loudnorm, two passes: the same mix is first measured, then a fixed gain is applied, so the result is exact and a
  loud sound effect cannot fool it. True peak stays under -1.5 dB. Off (the default, and anything but true) adds nothing to the ffmpeg
  command, so older videos are made exactly as before. Tests (tests/test_loudness.py) measure the output with ffmpeg's EBU R128 meter:
  plain voice, a loud voice, with music, with sound effects, at -16 and -20, all within 1 LU, and the video keeps its length.
  Not done: loudness for a video whose audio file is silent (nothing to measure, it stays silent).

Speed (reference quality, step 10)
----------------------------------
Nothing in the picture changes; frames are byte-identical to before (tests/test_speed.py).
- The long floor shadow of a character was blurred again on every frame. A character
  standing still keeps the same picture, so the shadow is now made once and reused
  (small cache, 12 entries, checked by identity, picture and settings).
- Light (core/light.py) now works on 8-bit pictures with a lookup table for the
  darkness and a cached glow per flicker level, instead of float arithmetic on every pixel.
Measured on 2 CPUs, 3 scenes, silent voice:
  720x1280   15 ms/frame (about 0.44x real time)
  1080x1920  47 -> 35 ms/frame (1.37x -> 1.06x real time); light overhead 40 -> 14 ms
What is left: the blur on the speaking character, resize, paste and the ffmpeg encode.
Rendering on several cores or on a GPU is not done (open decision D3).

Set lock and role check (reference quality, step 3)
---------------------------------------------------
tests/test_set_lock.py covers the brief option `set_lock` (core/set_dressing.py: off by default, validated by the API, plan hash and
"stale" follow it, signs and moving objects are never carried, the back row stays within its limit, a new place starts empty).
Reviewer: new warning `role_changes_character` when the lines of one role are given to different characters.
Fix: a room whose painter is missing is drawn as the bazaar, so it drifts like the bazaar (core/storybook.py layer_background);
before, the "unknown location falls back" test failed on c041486.
