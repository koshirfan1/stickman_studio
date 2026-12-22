# Stickman Studio AI — Asaan Guide & Roadmap (Kya Karna Hai aur Kya Nahi)

Ye guide bilkul seedhe aur aasaan alfaaz mein batati hai ke aap **aaj** is project ko kaise use karein, **alag-alag characters ko Voice IDs** kaise dein, **consistent background/characters** ka masla kaise solve hoga, aur reference cartoon video jaisi quality ke liye agay **kis tarteeb se** kaam karwana hai.

---

## 1. Sab Se Pehle: Project Kaise Chalayein aur Voices Kaise Dein

> **Note:** Microsoft **Edge TTS** ab project se **mukammal hata diya gaya hai**. Ab audio ke liye aapke paas 3 clean options hain:
> 1. **ElevenLabs Voice IDs** (har character ki apni alag awaaz, local disk cache ke saath)
> 2. **Apni Audio File + Whisper** (mp3/wav dein, Whisper auto-sync & captions bana dega)
> 3. **Offline (`pyttsx3`) / Silent** (bina internet testing ke liye)

### Alag-Alag Characters ko Apni Voice IDs Kaise Dein (Step-by-Step)
1. **Settings kholein** (top-right Gear icon) aur apni **ElevenLabs API key** paste karein (aur Urdu ke liye `Eleven v3` model select karein). Script/planning ke liye **Groq**, **Claude**, ya **Ollama** set karein, aur prop drawings ke liye optional **Gemini** key dein.
2. **My Voices kholein** (top-right Microphone icon):
   - Yahan apni ElevenLabs **Voice ID** paste karein -> **Look up** dabayein -> gender/age check karein -> **Save voice**.
   - Jitne characters chahiye un sab ki alag Voice IDs ek dafa save kar lein.
3. **Naya Project Banayein (Studio Wizard — `index.html`):**
   - Apni script **`Role: dialogue`** format mein likhein, maslan:
     ```text
     Chacha: Aaj subah kitchen mein kya shor macha hua hai?
     Gulu: Chacha, fridge mein mera juice kisi ne pee liya!
     Khala: Maine nahi piya, TV room mein dekho!
     ```
4. **Script Screen par "Voices for this video" Panel Use Karein:**
   - Har role (`Narrator`, `Chacha`, `Gulu`, `Khala`, etc.) ke samne aap apni saved voice chun sakte hain **ya seedha kisi bhi character ki ElevenLabs Voice ID paste kar sakte hain**.
   - **Make voices** / **Design video** dabayein — har line ek hi dafa banti hai aur `~/.stickman_studio/tts_cache` mein save rehti hai (re-render par credits dobara kharch nahi hotay).

---

## 2. Consistent Background & Character Kyun Toot'ta Hai — Aur Abhi/Agay Kya Karein

### Abhi (Bina Naya Code Likhe) Consistency Kaise Behtar Rakhein:
1. **Sirf 3 Expressive Code-Drawn Characters Use Karein:**
   - `chacha` (Chacha Bilal), `gulu` (Gulu), `khala` (Khala Rukhsana) — sirf yahi 3 characters code se draw hotay hain aur consistent reh kar expressions (`core/face.py`) aur gestures (`core/gesture.py`) kar sakte hain.
   - Baaqi 12 characters (`doctor`, `chef`, `school_boy`, etc.) abhi static pictures hain (inhein tab tak avoid karein jab tak naya unified rig na ban jaye).
2. **Ek Scene / Location ke andar Location Name Change Na Karein:**
   - Agar kitchen ka scene chal raha hai toh har consecutive shot mein `"location": "kitchen"` same rakhein.
3. **Camera Cuts Use Karein (`wide` / `medium` / `close`):**
   - Pure set ko bar-bar badalne ke bajaye `camera: {"shot": "close"}` use karein taake chehre par close-up cut ho.

### Agay Code Mein Kya Fix Karwana Hai (Exact Priority Order)
Reference video (`Recording_2026-12-19_131538.mp4`) jaisi quality ke liye agle agent se **sirf is tarteeb (1 -> 4)** mein kaam karwayein:

#### Phase 1 — Jo Engine Mein Ban Chuka Hai Use UI Mein Laana (**Step 8**) — DONE
- **Ho chuka hai:** Scenes mein "Look: faces, hands and light" controls, Brief mein "Expressive faces", Director v2 prompts (`core/direction.py`), Reviewer checks, aur `test_sfx.py::test_cues_mix_over_music_too` ka fix (cue shot ke andar `at: 1.5` par).
- Purani details (reference ke liye): `core/face.py` (12 emotions/expressions), `core/gesture.py` (6 hand poses), aur `core/light.py` (TV ki blue glow + floor light beam + dark room) backend mein ban chuke hain, lekin Studio UI screens mein inke buttons/controls abhi nahi hain.
- **Kaam:**
  1. Studio UI ke Brief & Scenes cards mein **Faces**, **Gestures**, aur **Light** ke controls add karwana.
  2. Director v2 aur Reviewer prompts mein in fields ko activate karwana taake AI khud scenes mein `expression`, `gesture`, aur `light` lagaye.
  3. `tests/test_sfx.py` ka 1 failing test (`test_cues_mix_over_music_too`) fix karwana.

#### Phase 2 — Consistent Background & Set Locking — DONE (tests chalana baaki)
- **Ho chuka hai:** `scene.INDOOR` kamron mein background drift band (`layer_background`; painter na ho to bazaar ki tarah drift). Brief ka `set_lock` switch (default off): `core/set_dressing.py` ek location ke plain props aage carry karta hai aur `locked_slots()` har prop ko apna slot deta hai. Thumbnails/preview bhi lock follow karte hain. Tests: `tests/test_set_lock.py`, `tests/test_render_layers.py`, `tests/ui/run.js`.
- Purani details (reference ke liye):
- **Masla (purana):** `StorybookRenderer.layer_background()` mein background `math.sin` se drift karta rehta hai aur har shot mein AI `props` naye sire se likhta hai, jisse fridge/table/TV apni jagah badal lete hain.
- **Kaam:**
  1. Indoor/set shots par background sine-drift band karke **world-space canvas** par room + furniture props anchor karwana.
  2. **Persistent Set Dressing:** ek location ke props/furniture ko project state mein lock rakhna taake close-up/medium cuts mein room bilkul same rahe.

#### Phase 3 — Ek Style ka Parametric 2D Character Rig (Sab Se Zaroori Visual Jump)
- **Masla:** Reference video mein har naya kirdar (curly-hair ladka, chhota bachcha, maa, baap) ek hi clean 2D ink-outline style mein hai aur har emotion/gesture karta hai. Hamare paas abhi sirf 3 expressive characters hain; baaki 12 static flat images hain.
- **Kaam:**
  1. Ek **Parametric 2D Character Rig** banwana jisme height, body shape, hairstyle, skin tone, kapde, aur accessories parameters se define hon — aur **sab characters** `core/face.py` aur `core/gesture.py` use kar sakein.
  2. Project ke `cast` mein har role ko ek locked character rig assign rakhna taake poore video mein kirdar kabhi na badle.

#### Phase 4 — Full-Body Acting, TV-in-TV aur Speed
- **Kaam:**
  1. Sit (chair/mat par baithna), walk cycle, aur character blocking (ek jagah se doosri jagah jana).
  2. **"TV ke andar TV":** aisi screen prop jis ke andar chhota scene play ho sake (jaisa aapki reference video ke TV room mein hai).
  3. Static background/prop layer caching aur multiprocessing se render speed tez karna.

---

## 3. Kya NAHI Karna Hai (Important Rules)

- **Copyrighted characters copy nahi karne:** Reference video se sirf art quality, camera cuts, lighting, aur expressiveness ka standard lena hai — characters aur scripts 100% apne original rakhne hain.
- **Bina zaroorat bare models download nahi karne:** Whisper ya Ollama ke bare models automatically install/download na karwayein jab tak aap khud na chahein; tests offline/mocked rahein.
- **Edge TTS wapas add nahi karna:** Audio ke liye sirf ElevenLabs Voice IDs, apni voice-over audio (Whisper), ya `offline`/`silent` use karein.
- **Classic Editor (`classic.html`) ko primary studio nahi banana:** Multi-character Voice IDs aur Director v2 pipeline **Studio Wizard (`index.html`)** mein hain; naye features Studio Wizard mein hi banwayein.

---

## 4. Agle Agent Ko Kya Message Dein (Copy-Paste Prompt)

Jab aap agle agent se kaam shuru karwana chahein, toh sirf ye line likh dein:

> `PROJECT_GUIDE.md` parho aur **Phase 3** (Parametric 2D Character Rig) implement karo. Edge TTS removed hai, aur koi bara model download nahi karna.
