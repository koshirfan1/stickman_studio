# Stickman Studio AI — 10-Step Complete Build Plan (Reference Cartoon Quality)

Ye document ek **complete 10-step engineering roadmap** hai jisko follow karke hamara system [REFERENCE_VIDEO_ANALYSIS.md](file:///c:/Users/CHAND%20COMPUTER/Desktop/stickman_studio/REFERENCE_VIDEO_ANALYSIS.md) jaisi **2D expressive, consistent, multi-character, multi-voice cartoon videos** khud bana sakega (apne original characters aur art ke saath — copyright copy kiye baghair).

> **Fixed Project Rules:**
> - **Edge TTS removed hai:** Audio ke liye sirf **ElevenLabs Voice IDs** (per character), **user audio + Whisper**, ya **`offline` / `silent`** use honge.
> - **No surprise model downloads:** Tests offline/mocked rahein; bare models bina user ki ijazat ke download na hon.
> - **No copyright copying:** Reference video se sirf technique (camera cuts, close-up faces, set locking, lighting, body variety) leni hai; characters 100% apne original rahein.

---

## Step 1: Fix Current Test Failure & Backend Hygiene
**Goal:** Bunnayadi codebase 100% green aur clean ho taake aage koi hidden regression na aaye.

- **Tasks:**
  1. Fix failing test in [tests/test_sfx.py](file:///c:/Users/CHAND%20COMPUTER/Desktop/stickman_studio/tests/test_sfx.py#L188-L193) (`test_cues_mix_over_music_too`, jahan `rms(2.0..2.4)` `0.0106046` vs `0.0106048` aaya) — check karein `sfx.py` aur `engine.py` mein music ke sath SFX mix volume/timing sahi hai ya test window/amplitude adjust honi chahiye.
  2. [backend/api.py](file:///c:/Users/CHAND%20COMPUTER/Desktop/stickman_studio/backend/api.py) `/health` endpoint mein `ffmpeg` aur `ffprobe` availability status add karein taake Electron UI startup par clear warning dikha sake agar FFmpeg missing ho.
  3. [core/engine.py](file:///c:/Users/CHAND%20COMPUTER/Desktop/stickman_studio/core/engine.py#L703) ke `__main__` block mein file open ko `with open(...)` se clean karein, aur purane legacy `tests` warnings (`ResourceWarning` in `test_voice_lines.py`) close karein.
- **Files:** `tests/test_sfx.py`, `core/sfx.py`, `core/engine.py`, `backend/api.py`, `tests/test_voice_lines.py`.
- **Done When:** `venv\Scripts\python.exe -m unittest discover -s tests` **0 failures** ke sath pass ho.

---

## Step 2: Expose Faces, Gestures & Lighting in Studio UI + AI Director ("Step 8")
**Goal:** Jo features engine mein ALREADY ban chuke hain (`core/face.py`, `core/gesture.py`, `core/light.py`), unhein Studio UI aur AI Director se connect karna.

- **Tasks:**
  1. **Brief Screen ([electron/renderer/js/steps.js](file:///c:/Users/CHAND%20COMPUTER/Desktop/stickman_studio/electron/renderer/js/steps.js)):** `faces` switch add karein (`natural` vs `expressive`) jo `PUT /v2/projects/<id>/brief` save kare.
  2. **Scenes Screen (`steps.js`):** Har shot card par 3 collapsible/clean sections add karein:
     - **Face Expressions (`expression` beats):** `at` (seconds) + 12 presets (`neutral`, `happy`, `angry`, `surprised`, `scared`, `thinking`, `shy`, `smug`, `deadpan`, `shout`, `laugh`, `sad`).
     - **Gestures (`gesture` beats):** `at` (seconds) + 6 poses (`down`, `point`, `wide`, `head`, `belly`, `wave`).
     - **Lighting (`light`):** `dark` level (`0.0`–`0.8`) + light sources (`tv`, `window`, `lamp` with `x`, `y`, `color`, `radius`).
  3. **Live Shot Thumbnail ([backend/studio.py](file:///c:/Users/CHAND%20COMPUTER/Desktop/stickman_studio/backend/studio.py)):** Shot thumbnail endpoint mein `face`, `gesture`, aur `light` pass karein taake preview card par turant effect dikhe.
  4. **AI Director & Reviewer ([core/agents/director_v2.py](file:///c:/Users/CHAND%20COMPUTER/Desktop/stickman_studio/core/agents/director_v2.py), [reviewer.py](file:///c:/Users/CHAND%20COMPUTER/Desktop/stickman_studio/core/agents/reviewer.py)):** Director v2 prompt ko `expression`, `gesture`, aur `light` schema batayein aur Reviewer mein validation rules add karein.
- **Done When:** User Studio UI se khud (ya AI Director se auto) expressive faces, gestures, aur TV/window lighting generate aur preview kar sake.

---

## Step 3: Persistent Set Dressing & World-Anchored Backgrounds (Consistency Fix)
**Goal:** Ek hi kamra (jaise Kitchen ya TV Room) poore video aur har close-up/medium cut mein **100% consistent** rahe — fridge, table, window, ya characters drift na karein.

- **Tasks:**
  1. **Indoor Background Drift Band Karein ([core/storybook.py](file:///c:/Users/CHAND%20COMPUTER/Desktop/stickman_studio/core/storybook.py#L510-L515)):** `layer_background()` mein `math.sin(now * .25)` drift indoor/set scenes ke liye disable karein (camera movement sirf `core/camera.py` handle kare).
  2. **Persistent Room/Set State ([core/project/format.py](file:///c:/Users/CHAND%20COMPUTER/Desktop/stickman_studio/core/project/format.py), [director_v2.py](file:///c:/Users/CHAND%20COMPUTER/Desktop/stickman_studio/core/agents/director_v2.py)):**
     - `sets.json` (ya `analysis.json` mein `sets`) introduce karein: har `location` ke liye fixed furniture/props coordinates (`x`, `y`, `height`) store hon.
     - Jab consecutive shots same `location` par hon, toh same set props automatically inherit hon jab tak explicitly remove/move na kiye jayein.
  3. **Locked Cast Mapping:** `analysis.json` mein `role -> character_id` lock karein; AI/Reviewer kabhi kisi role ka character ID beech video mein change na kare.
- **Done When:** Ek hi room ke 4 consecutive shots (wide -> close-up -> wide) mein furniture aur characters ki position aur shakal bilkul locked rahe.

---

## Step 4: Crisp Close-Up Camera Framing & Hard-Cut Pacing
**Goal:** Reference video jaisa **Medium <-> Close-Up hard cut** jo sharp dikhe aur chehre par full focus laye.

- **Tasks:**
  1. **High-Res / Supersampled Close-Up Rendering ([core/camera.py](file:///c:/Users/CHAND%20COMPUTER/Desktop/stickman_studio/core/camera.py), [core/storybook.py](file:///c:/Users/CHAND%20COMPUTER/Desktop/stickman_studio/core/storybook.py)):**
     - Abhi `close` shot final frame ko 1.6x crop-zoom karta hai, jisse close-up soft/blurry ho sakta hai. Camera transform ko **2x supersampled world canvas** (ya speaker ke hisaab se dynamic zoom `1.5x–2.2x`) par render karke downsample karein taake ink lines close-up mein bhi razor-sharp rahein.
  2. **Smart Framing Target:** `close` shot mein camera speaker ke `head + upper torso` par center ho (aur screen edges bahar na jayein).
  3. **Hard-Cut Pacing Rules (`director_v2.py`):** Same room ke andar reaction/emotional lines par `transition_in: "cut"` aur `camera.shot: "close"` ko encourage karein (reference video ki tarah 2–4s shots).
- **Done When:** Same kitchen shot par `medium` se `close` cut karne par ladke ka chehra sharp aur centered dikhe aur background props proportional rahein.

---

## Step 5: Unified Parametric 2D Character Rig (Replace Static Mismatch)
**Goal:** Reference video mein har kirdar (mota bachcha, patla stall wala, curly-hair boy, aurat, lamba aadmi) ek hi ink-outline style mein expressive hai. Hamare paas abhi sirf 3 expressive characters hain; baaki 12 static images hain. Is mismatch ko khatam karna.

- **Tasks:**
  1. **Build `core/rig.py` (Parametric 2D Character Engine):**
     - Ek single data-driven rig jo JSON character definition se character draw kare:
       - `proportions`: `height`, `torso_w`, `torso_h`, `head_rx`, `head_ry`, `belly`, `neck_len`
       - `colors`: `skin`, `hair`, `top`, `pants`, `shoes`, `accent`
       - `features`: `hair_style` (`curly`, `bun`, `short`, `bald`, `hijab/dupatta`, `cap`, `topi`), `outfit_style` (`kurta`, `striped_tee`, `onesie`, `coat`, `apron`, `shalwar_kameez`), `glasses`, `mustache`
       - `outline_width`: consistent dark-ink outline across ALL characters.
  2. **Attach `core/face.py` & `core/gesture.py` to Every Rigged Character:** Is se **har character** (15 library characters + naye custom characters) 12 emotions aur gestures kar sakega.
  3. **Migrate the 12 Static Characters + Update `core/assets/drawn.py`:** `drawn()["expressive"]` mein sab rigged characters aayein; AI Director/Character Creator naye parametric JSON characters bana sake.
- **Done When:** Doctor, Chef, School Boy/Girl, aur custom characters sab ek hi 2D ink-outline style mein bol sakein, aankhein/bhaunein chala sakein, aur haath hila sakein.

---

## Step 6: Upgraded Facial Expression & Mouth/Viseme System
**Goal:** Reference video jaisi high-contrast, funny, aur emotional facial acting.

- **Tasks:**
  1. **Upgrade `core/face.py`:**
     - Bade crisp eye-whites + variable pupil size (tiny dot for shock, half-lidded for smug/tired, tight arc-lines for squinted/laughing).
     - Stronger eyebrow shapes (deep angry V-slant, worried curves, high shock arches).
     - Expressive mouth shapes: `O-shock`, `wide-scream` (inner dark mouth + teeth + tongue), `gritted-teeth` (clenched jaw), `flat-frown`, `smug-smirk`.
  2. **Smarter Audio-Driven Mouth Shapes (`core/engine.py`):**
     - Sirf 3 volume steps ke bajaye audio envelope + zero-crossing/spectral energy (ya Whisper word timing) se 5–6 mouth shapes (`closed`, `small`, `oh`, `wide`, `teeth`, `smile`) drive karein taake dialogue natural lage.
- **Done When:** Ek hi character 5-second clip mein angry -> shocked -> scream -> squinted -> smug cleanly dikha sake.

---

## Step 7: Full-Body Acting, Sitting, Walking & Character Blocking
**Goal:** Characters sirf seedhe khade na rahein — chair/floor par baithein, uthein, mudein, aur scene mein chalein.

- **Tasks:**
  1. **Posture Support in `core/rig.py` & `core/gesture.py`:**
     - `posture`: `stand`, `sit_chair` (hips bent, knees forward, table ke peeche render), `sit_floor` (legs forward on mat), `lean` (counter/table par jhukna), `walk` (frame-driven leg/arm stride + subtle vertical bob).
     - `facing`: `front`, `3/4_left`, `3/4_right`, `back`.
  2. **Keyframed Character Blocking (`core/timeline.py` + `schemas.py`):**
     - Har character per shot ya keyframe `path` (`t, x, y, posture, facing`) follow kar sake (bilkul `core/props_plan.py` ki tarah).
  3. **True Depth Layering (`core/storybook.py`):**
     - Props aur characters ko `y` (ground contact line) par **ek saath depth-sort** karein: chair ke upar baithe character ke peeche chair backrest ho aur aage table top ho!
- **Done When:** Kitchen shot mein character chair par table ke peeche baitha dikhe, aur TV room mein bachcha mat par baith kar uth kar TV ki taraf chal sake.

---

## Step 8: Interior Lighting, Sunbeams & "TV-Within-TV"
**Goal:** Reference video ke Kitchen sunbeam aur Dark TV Room (blue glow + TV screen ke andar mini-scene) ko match karna.

- **Tasks:**
  1. **Upgrade `kitchen` & `home` in `core/locations.py`:**
     - `kitchen`: crisp yellow wall, cabinets/hood, window with curtain, diagonal warm sunlight shaft option.
     - `home` (dark TV room variant): cracked plaster option, boarded window / dim interior, floor mat.
  2. **Upgrade `core/light.py`:**
     - Window sunbeams + TV blue radial halo + sharp trapezoidal floor light projection (with subtle TV flicker).
  3. **TV-Within-TV / Screen Prop (`core/storybook.py` + `core/props_plan.py`):**
     - `prop.tv_screen` (ya koi screen prop) mein `"screen": {"location": ..., "cast": [...], "talk": true, ...}` support add karein: engine pehle chhote canvas par TV ke andar wale characters render kare, TV glass frame ke andar paste kare, aur phir room ki blue glow & floor cone upar lagaye.
- **Done When:** Dark TV room mein TV ke andar 2 characters bolte dikhein aur TV ki neeli roshni farsh aur saamne khade character par padti dikhe.

---

## Step 9: Complete Audio Pipeline (Voice IDs + SFX + Music Ducking + Urdu Captions)
**Goal:** Har character ki apni crisp Voice ID, automatic background music ducking, SFX cues, aur clean Urdu/Roman-Urdu/English video captions.

- **Tasks:**
  1. **Multi-Character Voice IDs Polish (`voices.js`, `steps.js`, `tts_eleven.py`, `voice_casting.py`):**
     - Studio v2 mein role-based ElevenLabs Voice IDs flow + error messages + quota recovery aur crystal clear karein.
     - Audition & cost estimate har role ke liye instant kaam kare; re-render hamesha `tts_cache` use kare.
  2. **Royalty-Free Music Library & Auto-Ducking (`core/engine.py`):**
     - `core/assets/library/music/` mein kuch built-in procedural/royalty-free background loops (comedy, suspense, warm, happy) add karein.
     - FFmpeg `sidechaincompress` (ya envelope-based volume ducking) lagayein taaki jab character bole toh music automatically halka ho jaye.
  3. **Urdu Script Caption Shaping (`core/engine.py`):**
     - Check karein ke Urdu/Arabic script captions Pillow mein sahi jud kar right-to-left render hon (bundled `Noto Naskh Arabic` font `electron/renderer/fonts/` mein already hai — zaroorat ho toh `arabic-reshaper` + `python-bidi` add karein aur video render test se verify karein).
- **Done When:** Ek Urdu/Roman-Urdu multi-character dialogue video alag-alag Voice IDs, ducked background music, SFX, aur clean non-broken captions ke sath render ho.

---

## Step 10: Render Speed Optimization, Golden Benchmark Test & Packaging
**Goal:** Fast renders, automated visual regression benchmark, aur easy Windows launch/packaging.

- **Tasks:**
  1. **Render Speedup (`core/storybook.py` + `core/engine.py`):**
     - Static room + static background props ko per-shot composite cache mein rakhein (har frame par sirf animated characters, moving props, light flicker, camera crop, aur captions draw hon).
     - `StorybookRenderer` aur `ffmpeg` pipe mein unnecessary full-frame `.copy()` / conversions kam karein (target: 720p 30fps render **faster than real-time**, `< 1x` duration).
  2. **Golden Benchmark Integration Test (`tests/test_reference_benchmark.py`):**
     - Reference video jaisa ek 4-shot test render (Kitchen wide -> Kitchen close-up -> Dark TV room with TV-within-TV + glow -> Street stall with 5 parametric characters) automated test mein chalayein (mocked ElevenLabs/Whisper ke sath, zero network/model downloads).
     - Verify: H.264 + AAC streams, zero layout overlaps, camera zoom works, expressive faces/gestures differ between frames.
  3. **Windows Packaging (`electron/package.json` + `electron/main.js`):**
     - `npm run dist` test karein aur missing Python/FFmpeg checks clear startup dialog mein show karein.
- **Done When:** `tests/` ka poora suite (including golden benchmark) fast pass ho aur `npm start` / `run.bat` se user bina technical help ke reference-quality cartoon videos bana sake.
