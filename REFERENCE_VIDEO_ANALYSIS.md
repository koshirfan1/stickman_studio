# Reference Video Breakdown (`Recording_2026-12-19_131538.mp4`)

Ye document reference cartoon clip ke **exact observed metadata, shot cuts, art style, lighting, camera work, aur character acting** ko record karta hai, aur batata hai ke is quality ko **Stickman Studio** mein kaise achieve karna hai (bina copyrighted characters copy kiye).

---

## 1. Technical Metadata (`ffprobe` + `ffmpeg` Scene Detect)

- **Duration:** `20.54 seconds` (`20.543979s`)
- **Resolution & FPS:** `526 x 382`, `30 fps` (`30/1`)
- **Streams:** `H.264` video + `AAC` audio (`~2.62 MB`)
- **Editing Style:** 100% **hard cuts** (zero fades/slides), har shot **1.8s se 6.2s** lamba hai.

---

## 2. Shot-by-Shot Timeline (`0.00s` – `20.54s`)

| Shot | Time (`ffmpeg` scene detect) | Location & Framing | Visual & Acting Breakdown |
| :--- | :--- | :--- | :--- |
| **1** | `0.00s – 2.00s` (2.00s) | **Kitchen — Medium Shot** | Curly red-haired boy wooden chair par gol wooden table ke peeche baitha hai. Dono haath bahar phaila kar baat kar raha hai; badi aankhein, halka smile/speaking mouth. Peeche green cabinets, stove/hood, green fridge (3 sticky notes), aur khidki se aati dhoop ki diagonal kiran. |
| **2** | `2.00s – 5.50s` (3.50s) | **Kitchen — Close-Up Cut** | Seedha chehre aur upper body par **close-up zoom cut** (background same fridge-edge + sun-window par lock rehta hai). Pehle tirchi **angry** eyebrows + flat frown + haath kamar/pet par; phir achanak **shocked** badi aankhein + gol O-mouth. |
| **3** | `5.50s – 11.73s` (6.23s) | **Dark TV Room — Wide Shot** | Dim greenish-blue kamra: deewar par toota plaster, landscape painting, lakdi ke takhton se band khidki. Left par blue CRT TV table par rakha hai jo **bright blue radial glow** aur **farsh par sharp blue light cone** daalta hai. **TV screen ke andar** ek character bol raha hai aur doosra bun/glasses wala character join karta hai. Floor mat par 3 milk bottles ke beech purple onesie mein chhota bachcha baitha hai -> uth kar khada hota hai -> khushi/josh se haath utha kar wave aur shout karta hai -> TV ki taraf chalta hai. |
| **4** | `11.73s – 14.83s` (3.10s) | **Kitchen — Medium Shot** | Wapas bilkul **exact same Kitchen framing** par cut (fridge, table, window, chair sab apni jagah par). Boy pehle dono baazu phaila kar hairaan/pareshan look deta hai, phir poora muh khol kar cheekhta hai (daant, zubaan, aur sikudi eyebrows visible). |
| **5** | `14.83s – 16.63s` (1.80s) | **Outdoor Juice Stall — Wide Shot** | Dhoop wala outdoor scene: lohe ki jaali wali baar, peeche green trees aur city skyline. Left par orange juice cart (lemon & bottle graphic painted), upar ice block aur colored bottles, aur ek patla grinning vendor aage jhuk kar baat kar raha hai. Right par 5 alag-alag body shapes & heights ke log khade hain (chhota bachcha, mota bald aadmi, teal shalwar kameez & dupatta mein aurat, lamba patla aadmi, red t-shirt wala aadmi). |
| **6** | `16.63s – 20.54s` (3.91s) | **Kitchen — Medium Shot** | Phir exact same Kitchen set par cut: boy dono aankhein zor se band karke, mutthiyan bheench kar aur daant pees kar bolta hai; phir table par kohni rakh kar aadhi band (smug/tired) aankhon se **pointing finger** gesture karta hai. |

---

## 3. Art & Animation Mechanics Observed (Ye Video Itni Achhi Kyun Lagti Hai)

1. **Pure 2D Flat-Ink + Painted Background Style (3D Nahi):**
   - Characters aur foreground props par **clean dark ink outlines** aur **flat cel-shaded colors** hain (koi 3D lighting ya heavy gradients nahi).
   - Backgrounds **textured painterly 2D** hain (subtle specks, wall cracks, soft sunbeam/TV glow overlays).
   - Hamara `core/storybook.py` + Pillow pipeline isi 2D style ke liye bilkul fit hai — kisi 3D engine ki zaroorat nahi.

2. **Extreme Facial Clarity (Close-Ups + Strong Silhouette):**
   - Aankhon ke whites bade aur clear hain, pupils chhote dots hain (jisse gaze direction aur shock turant samajh aata hai).
   - Eyebrows mood ke mutabiq seedhe angle/curve badalti hain (angry V-slant, worried flat, shocked high, squinted tight).
   - Mouth sirf khulne-band hone tak mehdood nahi: **O-shape**, **wide scream with teeth & tongue**, **gritted teeth**, **flat frown**, aur **smug smirk** sab clear dikhte hain.

3. **Set & Character Consistency (Sab Se Ahem Cheez):**
   - Shot 1 -> 2 -> 4 -> 6 mein kitchen **kabhi nahi badalta**. Close-up mein bhi wahi fridge aur window frame ke edge par exact scale mein rehte hain.
   - Boy ki shirt stripes, curly hair silhouette, aur chair position poore clip mein 100% locked rehti hai.

4. **Lighting as Storytelling (`Shot 3` & `Shot 1/2/4/6`):**
   - Kitchen mein **warm yellow wall + diagonal sunlight shaft**.
   - TV room mein **desaturated dark room + blue TV halo + floor projection cone** + TV ke andar bright illuminated screen.

5. **Body Variety & Acting:**
   - Characters ke **body proportions alag-alag** hain (chubby kid, thin vendor, tall man, short child, woman) lekin **ink line style aur eyes/mouth language ek hi hai**.
   - Characters baith sakte hain (chair / floor mat), uth sakte hain, mud sakte hain, aur mutthi/pointing/spread-arms jaise readable gestures karte hain.

---

## 4. Stickman Studio Mapping: Kya Ready Hai vs Kya Banana Hai

| Element | Reference Video | Hamare Code Mein Status | Next Action (`PROJECT_GUIDE.md`) |
| :--- | :--- | :--- | :--- |
| **2D Painterly Sets (`kitchen`, `home`, etc.)** | Kitchen, Dark TV room, Outdoor street | ✅ `core/locations.py` mein 13/13 locations painted hain | **Phase 2:** Indoor sine-drift band karke props ko room par lock karna (Persistent Set Dressing). |
| **Camera Cuts (`medium` <-> `close`)** | Wide/medium se close-up zoom cuts, hard cuts | ✅ `core/camera.py` (`close`, `slow_push`, `pan`) ready | Shot 2 jaisa crisp close-up framing + static room lock verify karna. |
| **Face Presets & Emotions** | Angry, shocked, scream, squinted, smug | ✅ `core/face.py` (12 presets + beats) engine mein ready | **Phase 1 (Step 8):** Studio UI & Director v2 mein face controls connect karna. |
| **Hand Gestures** | Spread arms, fists, pointing, waving | ✅ `core/gesture.py` (6 upper-body poses) engine mein ready | **Phase 1 (Step 8):** UI + Director v2 wiring; **Phase 4:** Sit/walk full-body poses. |
| **TV Glow & Dark Room Light** | Blue TV halo + floor beam + dark mood | ✅ `core/light.py` (`dark`, `tv` flicker, `window`, `lamp` beams) ready | **Phase 1 (Step 8):** UI & Director v2 mein light controls add karna. |
| **TV ke Andar Chalta Scene** | 2 characters talking inside TV | ❌ Abhi nahi hai | **Phase 4:** Screen prop ke andar mini-render pipeline add karna. |
| **Character Variety (Same Style)** | 6+ alag body shapes, same 2D ink style | ⚠️ Sirf 3 expressive (`chacha`, `gulu`, `khala`), baaki 12 static | **Phase 3:** Unified **Parametric 2D Character Rig** banana. |
| **Per-Character Voice IDs** | Har kirdar ki apni awaaz | ✅ ElevenLabs Voice IDs per role Studio v2 mein ready (Edge removed) | Settings mein ElevenLabs key + `My voices` mein IDs save karke use karein. |

---

## 5. Copyright Reminder

Is reference video ke **characters, story, aur exact artwork ko copy nahi karna**. Is document ka maqsad sirf iski **2D animation techniques** (close-up cuts, facial clarity, consistent room locking, lighting contrast, aur varied original character rigs) ko apne **original** Stickman Studio characters (`Chacha`, `Gulu`, `Khala`, aur aane wale parametric rigs) mein lana hai.
