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

## P0 (layered renderer) - done 2026-12-06
- **Asset library fixed:** 4 stray manifests (`drawing room`, `police station`, `gali`, `market`) made the library invalid, so
  `core.agents` could not even be imported and 3 test modules failed. They were duplicates of `drawing_room`,
  `police_station`, `street`, `bazaar` and are removed. The library now loads clean (13 locations).
- **`core/scene.py`:** a scene's `Look = (location, time, weather)`. Old themes map onto the look they always drew
  (day -> bazaar/day/clear, night -> bazaar/night/clear, rain -> bazaar/day/rain). Locations are drawn by *painters*
  (`register_location`). A location without a painter falls back to the bazaar and `missing_painters()` reports it.
- **`core/storybook.py`:** the background is split into painter (`paint_bazaar`) -> shared `grade` (morning, day, evening,
  night x clear, cloudy, rain, fog) -> night lights -> grain. A frame is built from named layers (background, props,
  characters, weather, text). The props layer is empty until P1.
- **`core/timeline.py`:** one ordered list of segments the render loop asks `at(now)`, replacing five parallel lists.
- `pipeline.to_engine_scenes` now passes location/time/weather, `/preview` accepts a `look`, `engine.preview(look=...)`.
- **Old projects render the same:** `tests/test_render_layers.py` pins sha1 hashes of day/night/rain frames for both looks
  (captured before the refactor), and the sequence of frame() calls of a real render was compared before and after.
- Tests: 164 (was 143). Electron e2e on a virtual display passes (split, preview, render, playback, save/open).
- **Not done yet:** only the bazaar is *drawn*; the other 12 library locations need painters (P1). Night stars are still
  drawn over the wall and tree (old behaviour, kept so old videos do not change).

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

## Update: painted locations (P1 started)
- `core/locations.py` paints `street`, `drawing_room`, `school`, `park` (registered from the end of `core/storybook.py`).
  Painters are safe at thumbnail sizes (`_Pen`). Contact sheet of every painted location x time x weather:
  `python tools/contact_sheet.py sheet.png [location ...]`.
- Still unpainted (fall back to the bazaar): field, home, hospital, kitchen, masjid, office, police_station, road.
- Two prop files were full of NUL bytes (`prop.wardrobe.json`, `prop.washing_machine.json`); removed, the `_2` variants cover them.
- Known open item: 21 prop names are shared by AI-made duplicates (bed / bed_2, blackboard_2 / _3 ...), so
  `test_no_name_belongs_to_two_assets` still fails. Keep one per group, delete the rest.

## Update: agents
- Reviewer v2 (`core/agents/reviewer.py`): asks the renderer what can be drawn (`core/assets/drawn.py`); issues carry a `code`
  and optional `fix`; the review cache key includes which used places/props are drawable.
- AssetPlanner (`core/agents/asset_planner.py`): library -> similar -> build. Routes: `GET /v2/projects/<id>/asset-plan`,
  `POST .../asset-plan/wanted`, `POST .../asset-plan/apply` (only choices the plan offered). Saved in `assets.json`.
  Not done: Builder for places/characters/outfits.

- Builder (`core/assets/ai_props.py`): `save_prop(..., on_duplicate="reuse")` never creates a second prop for a name
  (the app and the CLI use it); `remove_prop` + `DELETE /v2/assets/<id>` move AI props to `props/_removed/`;
  `tools/dedupe_props.py` reports / tidies existing duplicates (report only unless `--apply`).
  Palette, canvas, shape-count and quality checks with up to 3 AI retries already existed. Not done: outfits and
  accessories (need the parametric rig), effects, a vision (look-at-the-picture) retry.

- VoiceCaster (`core/agents/voice_caster.py`): `GET /v2/projects/<id>/voice-cast[?delivery=light|full]` checks the cast sheet
  (no voice, wrong gender, shared voice, not a narrative voice, Urdu script on a model without Urdu) and previews per-line
  settings. Render/estimate accept `delivery: "off"|"light"|"full"` (default off; opt-in because every line is billed and
  cached with its own settings). `/eleven/audition` accepts `emotion` (+`speaker`) to hear one line first.
  UNVERIFIED against the live service: how Eleven v3 reacts to stability/style/speed. Audition before trusting it.

## Update: Reviewer v3, layout checks (restored)
- The VoiceCaster commit (d5cbd1f) was made from a copy that was older than the layout commit (49a7c81) and silently reverted
  `reviewer.py`, `storybook.py` and the two review lines of `pipeline.py`, so `tests/test_layout.py` failed (12 tests). Restored here;
  the VoiceCaster changes (`engine.py`, `line_settings` in the render hash) were left alone. Lesson: pull before you commit.
- `core/layout.py` gives the boxes of a shot (characters = the pixels really drawn, caption as the renderer wraps it, props as
  `layer_props` places them) from the renderer's own constants (`SELECTED_POSITIONS`, `CAPTION_*`, `PROP_SLOTS` in
  `core/storybook.py`). `tests/test_layout.py` compares these boxes with real frames.
- `reviewer.review(script, shots, drawn, size=(w, h))` adds `caption_covers_face`, `caption_off_screen`, `characters_overlap`,
  `character_off_screen`, `prop_hidden` and `stuck_place`. Without `size` only the old checks run. The pipeline passes the brief's size
  and the size is part of the review's cache key. A layout error never stops a review.

## Update: AssetPlanner variants and the Assets step panel
- A wanted name that is a colour plus a prop the library has with a drawing ("neela chair", "blue bench", "chair neela") is offered as
  a **variant**: `asset_planner.variant_for / make_variant / variant_names`. The body colour of the drawing (largest paintable area,
  neutrals such as metal/black/white ignored) is replaced with the palette colour; no AI. Applying it saves a new library prop
  (`prop.blue_chair`, names in English, Roman Urdu and Urdu), a drawing, and adds it to the shots. Order of offers: variant, similar, build.
  The colour comes from the plan, never from the request body. Colour words: `asset_planner.COLOURS`.
- Assets step ("In this video") has a "Needs a decision" panel: every plan entry that is not ready (and every wanted name) with one
  button per offered choice, a "Need something that is not in the plan?" form, and the picture of the last result. Choices that need an
  AI are disabled with the reason when no key is saved. Applying a choice reloads the project so the other steps see the changed shots.
- Not done: variants other than colour (size, pattern), variants of props without a drawing, Builder for places/characters/outfits.

## Update: locations road, home, kitchen, hospital
- Painted in `core/locations.py`; 9 of 13 locations are now painted. Still falling back to the bazaar: field, masjid, office, police_station.
- Tests that need an UNPAINTED place now use `masjid` (they used `hospital` before). When masjid is painted, pick another.
- Removed the two NUL-filled props `prop.wardrobe.json` / `prop.washing_machine.json` (their `_2` twins cover them).

## Update: all 13 locations painted (field, masjid, office, police_station added)
- Tests that need an UNPAINTED place (`test_studio_api`, `test_asset_planner` Routes, `test_render_layers`) now take the
  `masjid` painter away for the duration of the test with `patch.dict(scn._PAINTERS)`; the real painter is restored after.
- Plan mentions a classroom and a chai dhaba: no manifests for them yet (new library entries + painters needed).
