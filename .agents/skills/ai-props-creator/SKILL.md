---
name: ai-props-creator
description: Draws a missing prop (chair, chai stall, lamp post, cart, rickshaw, books, bucket, any simple object) as safe vector shapes for Stickman Studio's storybook look, checks it, redraws it if it is wrong, and saves it into the asset library so every later video can reuse it. Use whenever a script, shot plan or reviewer reports a prop that is "not drawn yet" or missing from the library, or when the user asks to create, draw, add or redraw a prop or object for their videos.
---

# AI Props Creator (Stickman Studio Skill)

Goal: when a video needs an object the library does not have, draw it once, check it, save it, and never draw it again. Work without asking questions when the prop name is clear. Report what was saved at the end.

Everything runs through `core/assets/ai_props.py`. You draw the prop as **data** (a short list of shapes). The code validates it, draws it and saves it. Never write code that draws a prop, and never put code inside a spec.

## When not to use this skill
- **Characters** (people, animals that act and speak): they belong to the cast, not to props.
- **Whole places** (a stadium, a station, a street): those are locations. Say so and suggest the closest existing location instead.
- **Complicated or very detailed objects** (a car engine, a crowd, a building facade): shapes cannot do them well. Draw a simplified single object, or tell the user it is too complex and offer a label card.

## Workflow

1. **Look in the library first.** Never draw what already exists (names include Urdu and Roman Urdu spellings):
   ```bash
   python -c "from core.assets.registry import default_registry as r; print(r().resolve('NAME', 'prop'))"
   ```
   If it prints an id (not `None`), reuse it and stop.

2. **Write the spec** to a temporary file, for example `prop_spec.json` (format below).

3. **Check it** (free, no AI):
   ```bash
   python -m core.assets.ai_props check prop_spec.json
   ```
   It prints `OK` or a list of plain-language problems and exits with 1 on problems.

4. **Look at it.** Draw a PNG and open it:
   ```bash
   python -m core.assets.ai_props render prop_spec.json prop_preview.png --height 512
   ```
   Judge it yourself using the checklist below. A drawing can pass the automatic check and still look wrong.

5. **Redraw if anything is wrong.** Fix exactly the problems reported by the check and the problems you can see, then go back to step 3. **At most 3 attempts in total.** Change the drawing each time; do not resubmit the same one.

6. **Save when it is good:**
   ```bash
   python -m core.assets.ai_props save prop_spec.json --names "english name" "roman urdu name" "اردو نام"
   ```
   It writes `core/assets/library/props/prop.<name>.json` (`source: vector`, `origin: generated`). It never overwrites an existing prop; a second drawing with the same name gets a numbered id.

7. **Clean up** `prop_spec.json` and `prop_preview.png`, then report: the prop id, the names saved, how many attempts it took, and the preview image.

8. **If all 3 attempts fail:** do not save anything. Say what went wrong and offer a label card (a plain card showing the prop's name) or the closest existing prop. A shot must never be left without something to show.

## Drawing with Gemini (one command)
Gemini is used for **props only**. When one or more Gemini keys are saved in Stickman Studio's Settings (free keys from aistudio.google.com/apikey; up to 10), the code can draw the prop itself. It checks, redraws up to 3 times, and saves:
```bash
python -m core.assets.ai_props generate "chai stall" --context "street market" --names "chai ka stall" "چائے کا اسٹال" --preview prop_preview.png
```
- With several keys, the next key is used when one is limited, expired or rejected. Other errors (blocked text, server errors) are reported, not retried on other keys.
- It skips props the library already has (add `--redraw` to force another drawing) and saves nothing if all attempts fail (exit code 1). A missing key, no internet or a rejected key prints `ERROR: ...` (exit code 2).
- The model is `gemini_model` in the same settings (default `gemini-flash-latest`). Without a Gemini key the saved script provider (Claude, Groq or Ollama) draws the prop instead. Scripts and scenes never use Gemini.
- Still look at the preview and judge it with the checklist below; Gemini's drawing can pass the check and look wrong.

## Spec format
The canvas is **100 x 100 units**. `y` grows downward and **`y = 100` is the ground**. The prop must stand on it.

```json
{"name": "chai stall", "tags": ["outdoor", "market"], "shapes": [
  {"t": "rect",    "x": 14, "y": 46, "w": 72, "h": 10, "c": "wood", "r": 2},
  {"t": "ellipse", "cx": 36, "cy": 42, "rx": 6, "ry": 4, "c": "white"},
  {"t": "poly",    "pts": [[6, 28], [50, 8], [94, 28]], "c": "red"},
  {"t": "line",    "pts": [[16, 34], [16, 46]], "w": 3, "c": "dark_wood"}
]}
```

| Shape | Fields |
|---|---|
| `rect` | `x, y, w, h, c`, optional `r` (corner radius) |
| `ellipse` | `cx, cy, rx, ry, c` |
| `poly` | `pts` (at least 3 `[x, y]` points), `c` |
| `line` | `pts` (at least 2 points), `w` (0.5 to 20), `c` |

`c` is a colour **name**, never a hex value. The palette: `wood, dark_wood, cream, white, red, orange, gold, yellow, green, dark_green, teal, blue, sky, purple, pink, brown, sand, grey, dark, black, metal, skin`.

Do not add outlines, shadows or text. Every shape automatically gets the same dark outline, which keeps AI props consistent with the hand-made art.

## Drawing guidelines
- **One object, front view, flat colours.** Think children's book illustration, not realism.
- **6 to 25 shapes**, drawn back to front (later shapes cover earlier ones). The limits are 3 and 40.
- **Fill 60 to 90 percent of the canvas height** and stay inside it. The renderer trims the empty margin and scales the prop later.
- **Stand it on the ground:** the lowest point should be near `y = 100`. Floating props fail the check.
- **Use at least two colours** and a clear main shape first (body), then details (legs, handles, trim).
- **Keep it culturally natural for the story.** A chai stall, rickshaw or charpai should look like those, not like a generic version.

## Naming
- `names` must include the English name, a Roman Urdu spelling if there is a common one, and the Urdu script name. This is what lets future scripts in any of those spellings find the prop.
- Names are lowercase with no leading or trailing spaces. The id is made from `name` automatically.
- Add 1 to 3 `tags` (`outdoor`, `indoor`, `market`, `school`, `home`, `vehicle`...).

## Rules
- Never put code, URLs or text strings to draw inside a spec. Shapes and palette names only.
- No logos, brand names, or copyrighted characters or objects.
- Do not save a drawing that fails the check or that you can see is wrong.
- Never delete or overwrite an existing prop. To replace one, save the new drawing under a new name and tell the user.
- One drawing per prop. Do not generate extra variants or "options" unless the user asks.
- Keep requests small: draw only the props the script actually needs.

## Programmatic API (for backend code and the Assets tab)
- `ai_props.generate_prop(ask_fn, name, context="", max_attempts=3)` runs the whole draw, check and redraw loop. `ask_fn(system, user) -> str` is the AI call; use `ai_props.props_ask_fn(cfg)`, which uses the saved Gemini keys when there are any. It returns `{"ok": True, "spec": ..., "attempts": n}` or `{"ok": False, "errors": [...], "fallback": <label card image>}`.
- `ai_props.save_prop(library_root, spec, names=None, tags=None)` returns the new prop id.
- `ai_props.render_prop(spec_or_manifest, height_px)` returns an RGBA image, trimmed so its bottom edge is the ground line.
- `ai_props.validate_shapes(shapes)` and `ai_props.quality_problems(shapes)` return lists of problems.

## How a saved prop reaches the video
- The Assets step of Stickman Studio has a **Draw with AI** button on every prop and a **Draw a new asset with AI** button. They call the same code as this skill (`POST /v2/assets/draw`).
- A drawing of a built-in prop (chair, tree...) is kept in the person's own folder (`~/.stickman_studio/props/<prop id>.json`) and wins over the library; a brand-new prop is also added to `core/assets/library/props/`. Both are used by `layer_props` in `core/storybook.py`, which stands up to 4 props of a shot in the back row behind the characters, sized by the `size` the AI gave (tiny, small, medium, large).
- Only props with a drawing change the picture. Redrawing a prop marks videos rendered earlier as out of date.

## Current limits
- AI-drawn shapes are simple. Say so honestly if a user expects detailed artwork.
- Only the bazaar is drawn as a location so far, so props are placed for that picture.
