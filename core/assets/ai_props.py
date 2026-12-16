"""AI-drawn props: the AI describes a prop as a short list of vector shapes, the code checks and draws it.

Why shapes and not code or pictures
  * Safe: nothing the AI writes is ever executed. It is plain data that is validated, then drawn by our own renderer.
  * Cheap: one small request (about 400-800 tokens out) per prop, and every prop is saved once and reused for ever.
  * Consistent: colours come from one named palette and every shape gets the same dark outline, so AI props sit
    next to the hand-made storybook art without looking pasted in.

Flow
    generate_prop()   ask the AI -> parse -> validate -> draw -> quality checks; on any problem the exact problems are
                      sent back and the AI redraws (up to max_attempts). If every attempt fails it returns a plain
                      label card, so a video never stops because one prop is missing.
    save_prop()       writes library/props/<id>.json (source "vector", origin "generated"); the registry picks it up.
    render_prop()     draws a saved prop (or any spec) as an RGBA image anchored bottom-centre.

Spec format (canvas is 100 x 100 units, y grows downward, y=100 is the ground line):
    {"name": "chai stall", "shapes": [
        {"t": "rect",    "x": 10, "y": 40, "w": 80, "h": 50, "c": "wood", "r": 3},
        {"t": "ellipse", "cx": 50, "cy": 30, "rx": 20, "ry": 8, "c": "cream"},
        {"t": "poly",    "pts": [[10, 40], [50, 15], [90, 40]], "c": "red"},
        {"t": "line",    "pts": [[20, 90], [20, 100]], "w": 4, "c": "dark"}]}
"""
import json
import os
import re

from PIL import Image, ImageDraw, ImageFont

from core import ai

from . import manifest as mf

CANVAS = 100.0
MAX_SHAPES = 40
MIN_SHAPES = 3
SUPERSAMPLE = 4
OUTLINE = (52, 32, 24)            # the same dark brown the storybook uses for outlines and shadows

# Named palette: the AI picks a NAME, never a raw colour. Keeps every prop in the same warm storybook range.
PALETTE = {
    "wood": (150, 100, 60), "dark_wood": (105, 68, 42), "cream": (240, 226, 190), "white": (248, 246, 240),
    "red": (190, 62, 52), "orange": (222, 128, 48), "gold": (222, 178, 70), "yellow": (240, 210, 90),
    "green": (84, 140, 78), "dark_green": (52, 96, 60), "teal": (50, 118, 108), "blue": (70, 110, 170),
    "sky": (140, 190, 220), "purple": (130, 84, 150), "pink": (214, 120, 140), "brown": (120, 80, 52),
    "sand": (214, 184, 138), "grey": (140, 140, 140), "dark": (60, 52, 50), "black": (30, 26, 26),
    "metal": (170, 176, 182), "skin": (205, 150, 112),
}

SIZES = ("tiny", "small", "medium", "large")      # the same list prop_art uses to scale a prop in the picture

SYSTEM_PROMPT = (
    "You draw simple flat storybook props as vector shapes for a cartoon video. Reply with ONE JSON object and nothing else.\n"
    "Canvas: 100 x 100 units, y grows downward, the ground is y=100 and the prop must stand on it (lowest point near 100).\n"
    "Keep it simple, front view, one object. Use 6 to 25 shapes, drawn back to front.\n"
    "Shapes: rect {t,x,y,w,h,c,r?}  ellipse {t,cx,cy,rx,ry,c}  poly {t,pts:[[x,y],...],c}  line {t,pts:[[x,y],[x,y]],w,c}\n"
    "c is a colour NAME from: " + ", ".join(PALETTE) + ".\n"
    "Do not add outlines, shadows or text; they are added for you.\n"
    "size is how big the real object is next to a person: tiny (fits in a hand), small (below the waist), medium (about as tall as a person), large (taller than a person).\n"
    'Format: {"name": "...", "tags": ["..."], "size": "small", "shapes": [...]}\n'
    'Example, a bench: {"name":"bench","tags":["outdoor"],"size":"small","shapes":['
    '{"t":"rect","x":8,"y":38,"w":84,"h":10,"c":"wood"},{"t":"rect","x":8,"y":22,"w":84,"h":8,"c":"dark_wood"},'
    '{"t":"rect","x":14,"y":48,"w":7,"h":50,"c":"dark_wood"},{"t":"rect","x":79,"y":48,"w":7,"h":50,"c":"dark_wood"},'
    '{"t":"rect","x":14,"y":30,"w":7,"h":10,"c":"dark_wood"},{"t":"rect","x":79,"y":30,"w":7,"h":10,"c":"dark_wood"}]}'
)


class PropError(ValueError):
    pass


class DuplicateProp(PropError):
    """save_prop(on_duplicate="reuse") found a prop that already owns one of the names: draw onto that one instead."""

    def __init__(self, existing, name):
        super().__init__(f"'{name}' is already the library prop {existing}")
        self.existing, self.name = existing, name


# ---------------------------------------------------------------- validation
def _num(v, lo=-20.0, hi=120.0):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi


def validate_shapes(shapes):
    """Return a list of plain-language problems (empty list = the shapes are fine to draw)."""
    errors = []
    if not isinstance(shapes, list):
        return ["'shapes' must be a list"]
    if len(shapes) < MIN_SHAPES:
        errors.append(f"too few shapes ({len(shapes)}); use at least {MIN_SHAPES}")
    if len(shapes) > MAX_SHAPES:
        errors.append(f"too many shapes ({len(shapes)}); use at most {MAX_SHAPES}")
    for i, s in enumerate(shapes[:MAX_SHAPES]):
        tag = f"shape {i + 1}"
        if not isinstance(s, dict):
            errors.append(f"{tag}: must be an object")
            continue
        c = s.get("c")
        if not isinstance(c, str) or c not in PALETTE:
            errors.append(f"{tag}: colour '{c}' is not in the palette")
        t = s.get("t")
        if t == "rect":
            if not all(_num(s.get(k)) for k in ("x", "y", "w", "h")) or s.get("w", 0) <= 0 or s.get("h", 0) <= 0:
                errors.append(f"{tag}: rect needs numbers x,y and positive w,h inside the 100x100 canvas")
            elif s["x"] + s["w"] > 120 or s["y"] + s["h"] > 120:
                errors.append(f"{tag}: rect leaves the canvas")
            if s.get("r") is not None and not _num(s.get("r"), 0, 50):
                errors.append(f"{tag}: corner radius r must be a number between 0 and 50")
        elif t == "ellipse":
            if not all(_num(s.get(k)) for k in ("cx", "cy", "rx", "ry")) or s.get("rx", 0) <= 0 or s.get("ry", 0) <= 0:
                errors.append(f"{tag}: ellipse needs numbers cx,cy and positive rx,ry")
        elif t in ("poly", "line"):
            pts = s.get("pts")
            need = 3 if t == "poly" else 2
            if not (isinstance(pts, list) and len(pts) >= need and len(pts) <= 40
                    and all(isinstance(p, (list, tuple)) and len(p) == 2 and _num(p[0]) and _num(p[1]) for p in pts)):
                errors.append(f"{tag}: {t} needs at least {need} [x,y] points inside the canvas")
            if t == "line" and not (_num(s.get("w"), 0.5, 20)):
                errors.append(f"{tag}: line needs a width w between 0.5 and 20")
        else:
            errors.append(f"{tag}: unknown shape type '{t}' (use rect, ellipse, poly or line)")
    return errors


# ---------------------------------------------------------------- drawing
def _draw_spec(shapes, px):
    """Draw onto a transparent square canvas of px*SUPERSAMPLE pixels, then shrink. Returns RGBA, px x px."""
    n = px * SUPERSAMPLE
    k = n / CANVAS
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ow = max(2, int(1.3 * k))                     # outline width, in the supersampled pixels

    def P(x, y):
        return (x * k, y * k)

    for s in shapes:
        fill = PALETTE[s["c"]] + (255,)
        t = s["t"]
        if t == "rect":
            box = [*P(s["x"], s["y"]), *P(s["x"] + s["w"], s["y"] + s["h"])]
            r = float(s.get("r", 0) or 0) * k
            if r > 0:
                d.rounded_rectangle(box, radius=r, fill=fill, outline=OUTLINE + (255,), width=ow)
            else:
                d.rectangle(box, fill=fill, outline=OUTLINE + (255,), width=ow)
        elif t == "ellipse":
            d.ellipse([*P(s["cx"] - s["rx"], s["cy"] - s["ry"]), *P(s["cx"] + s["rx"], s["cy"] + s["ry"])],
                      fill=fill, outline=OUTLINE + (255,), width=ow)
        elif t == "poly":
            pts = [P(*p) for p in s["pts"]]
            d.polygon(pts, fill=fill)
            d.line(pts + [pts[0]], fill=OUTLINE + (255,), width=ow, joint="curve")
        elif t == "line":
            pts = [P(*p) for p in s["pts"]]
            w = max(1, int(s["w"] * k))
            d.line(pts, fill=OUTLINE + (255,), width=w + 2 * ow, joint="curve")   # outline first, colour on top
            d.line(pts, fill=fill, width=w, joint="curve")
    return img.resize((px, px), Image.LANCZOS)


def render_prop(spec, height_px=256, trim=True):
    """Draw a prop spec ({"shapes": [...]} or a saved manifest) as RGBA. With trim=True the empty margin is cut off,
    so the bottom edge of the image is the ground line and the caller can anchor it bottom-centre."""
    shapes = spec.get("shapes")
    if shapes is None:
        shapes = (spec.get("params") or {}).get("shapes")
    errs = validate_shapes(shapes)
    if errs:
        raise PropError("; ".join(errs))
    img = _draw_spec(shapes, max(32, int(height_px)))
    if trim:
        box = img.getbbox()
        if box:
            img = img.crop(box)
    return img


# ---------------------------------------------------------------- quality checks (no AI, no cost)
def quality_problems(shapes):
    """Things that make a prop look wrong even though it is valid. Plain-language, so they can be sent back to the AI."""
    problems = []
    if len({s["c"] for s in shapes}) < 2:
        problems.append("use at least two different colours")
    img = _draw_spec(shapes, 100)
    box = img.getbbox()
    if not box:
        return ["nothing is visible"]
    alpha = img.split()[3]
    covered = sum(alpha.histogram()[41:]) / (100.0 * 100.0)
    if covered < 0.06:
        problems.append("the prop is too small or too thin; make it fill more of the canvas")
    if covered > 0.88:
        problems.append("the prop fills the whole canvas like a wall; leave empty space around a single object")
    if box[3] < 88:
        problems.append("the prop floats; its lowest point should be near y=100 (the ground)")
    if box[1] > 60:
        problems.append("the prop is only in the bottom of the canvas; make it taller")
    w, h = box[2] - box[0], box[3] - box[1]
    if w < 12 or h < 12:
        problems.append("the prop is too tiny to see")
    return problems


def _label_card(name):
    """Last-resort fallback: a plain card with the prop's name, so a shot is never left without something."""
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([20, 90, 236, 250], radius=18, fill=PALETTE["cream"] + (255,), outline=OUTLINE + (255,), width=5)
    try:
        font = ImageFont.load_default(size=26)
    except TypeError:
        font = ImageFont.load_default()
    d.text((128, 170), str(name)[:18], fill=OUTLINE + (255,), font=font, anchor="mm")
    return img


# ---------------------------------------------------------------- generation
def _slug(name):
    s = re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")
    return s if s and s[0].isalpha() else ("p_" + s if s else "item")


def _parse(text):
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise PropError("the reply was not a JSON object")
    try:
        return json.loads(t[a:b + 1])
    except Exception:
        raise PropError("the reply was broken JSON")


def generate_prop(ask_fn, name, context="", max_attempts=3, *, system=None, user_extra="", extra_check=None):
    """Ask the AI to draw `name`, check it, and have it redraw if anything is wrong.

    Figures (core/assets/figures.py) reuse this loop with three optional hooks: `system` replaces the system prompt,
    `user_extra` is added to the request (the reference drawing), and `extra_check(shapes) -> [problems]` runs after the
    usual checks, so its problems are sent back to the AI like any other.

    ask_fn(system, user) -> str is the AI call (pass `lambda s, u: ai.ask(cfg, s, u, 1500)`); it is injected so tests
    and offline runs need no network. Returns a dict:
        {"ok": True,  "spec": {...}, "attempts": n}                    a good drawing
        {"ok": False, "spec": None, "attempts": n, "errors": [...],
         "fallback": <RGBA label card>}                                 every attempt failed
    """
    user = f"Draw this prop: {name}." + (f" Scene context: {context}." if context else "") + (f"\n{user_extra}" if user_extra else "")
    last = []
    for attempt in range(1, max(1, int(max_attempts)) + 1):
        prompt = user if not last else (user + "\nYour previous drawing had these problems, fix them and redraw:\n- "
                                        + "\n- ".join(last[:6]))
        try:
            data = _parse(ask_fn(system or SYSTEM_PROMPT, prompt))
            shapes = data.get("shapes")
            problems = validate_shapes(shapes)
            if not problems:
                problems = quality_problems(shapes)
            if not problems and extra_check:
                problems = list(extra_check(shapes))
        except PropError as e:
            problems = [str(e)]
        if not problems:
            raw_tags = data.get("tags")
            tags = [str(t)[:24] for t in raw_tags[:6] if isinstance(t, str)] if isinstance(raw_tags, list) else []
            size = data.get("size") if data.get("size") in SIZES else "medium"
            return {"ok": True, "attempts": attempt,
                    "spec": {"name": str(data.get("name") or name)[:60], "tags": tags, "size": size, "shapes": shapes}}
        last = problems
    return {"ok": False, "spec": None, "attempts": max(1, int(max_attempts)), "errors": last, "fallback": _label_card(name)}


def props_ask_fn(cfg, max_tokens=1500):
    """The AI call for props, as generate_prop expects it: ask_fn(system, user) -> str.
    Gemini is used for props whenever a Gemini key is saved (it is used for nothing else); with no Gemini key the
    saved script provider (Claude, Groq or Ollama) draws the prop instead."""
    c = dict(cfg or {})
    if ai.split_keys(c.get("gemini_api_key")):
        return lambda system, user: ai.ask_gemini(c, system, user, max_tokens)
    return lambda system, user: ai.ask(c, system, user, max_tokens)


def save_prop(library_root, spec, names=None, tags=None, on_duplicate="number", extra_params=None):
    """Write a good spec into the library as a vector prop manifest. Returns the new id. Never overwrites a prop.
    on_duplicate: "number" (default) gives a second drawing of the same name its own numbered id (prop.chair_2);
    "reuse" raises DuplicateProp(existing id) when a prop already owns one of the names, so the caller draws onto that
    prop and the library never gets two props that answer to the same name (which makes name matching ambiguous).
    extra_params (e.g. a figure's {"base": ..., "pose": ...}) are stored in params next to the shapes; they never replace them."""
    if on_duplicate == "reuse":
        from core.assets.registry import AssetRegistry
        owners = {}
        for m in AssetRegistry(library_root).load().get_by_kind("prop"):
            for n in m["names"]:
                owners.setdefault(re.sub(r"\s+", " ", str(n).strip().lower()), m["id"])
        for n in (names or [spec.get("name", "")]):
            key = re.sub(r"\s+", " ", str(n).strip().lower())
            if key and key in owners:
                raise DuplicateProp(owners[key], key)
    pid = "prop." + _slug(spec.get("name", "item"))
    folder = os.path.join(library_root, "props")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, pid + ".json")
    n = 2
    base = pid
    while os.path.exists(path):                    # a different drawing with the same name gets a numbered id
        pid = f"{base}_{n}"
        path = os.path.join(folder, pid + ".json")
        n += 1
    nm = list(dict.fromkeys(re.sub(r"\s+", " ", str(x).strip().lower())
                            for x in (names or [spec.get("name", "")]) if str(x).strip()))
    m = mf.make_manifest(id=pid, kind="prop", names=nm, tags=list(tags or spec.get("tags") or []),
                         params={**{k: v for k, v in (extra_params or {}).items() if k not in ("shapes", "size", "scale")},
                                 "scale": [0.5, 2.0], "shapes": spec["shapes"],
                                 "size": spec.get("size") if spec.get("size") in SIZES else "medium"},
                         source="vector", origin="generated",
                         description=f"AI-drawn prop: {spec.get('name', '')}")
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:                    # write then rename, like the video output does
        json.dump(m, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())                                       # data on disk before the rename: no zero-filled file after a crash
    os.replace(tmp, path)
    return pid


REMOVED_DIR = "_removed"


def remove_prop(library_root, prop_id, art_dir=None):
    """Take an AI-made prop out of the library ("Library se hata do"). Only props the AI generated can be removed (the
    built-in and the person's own ones never); the file is MOVED to props/_removed/, not deleted, so it can be put back.
    The person's saved drawing for it goes too. Returns the new location of the manifest."""
    path = os.path.join(library_root, "props", prop_id + ".json")
    if not re.fullmatch(r"prop\.[a-z0-9_]+", str(prop_id)) or not os.path.isfile(path):
        raise PropError(f"There is no prop '{prop_id}' in the library.")
    with open(path, encoding="utf-8") as f:
        origin = json.load(f).get("origin")
    if origin != "generated":
        raise PropError("Only props drawn by the AI can be removed from the library.")
    dest_dir = os.path.join(library_root, "props", REMOVED_DIR)
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, prop_id + ".json")
    os.replace(path, dest)
    from core.assets import prop_art
    try:
        os.remove(prop_art._file(prop_id) if art_dir is None else os.path.join(art_dir, prop_id + ".json"))
    except OSError:
        pass
    prop_art._cache.pop(prop_id, None)
    return dest


# ---------------------------------------------------------------- command line (used by the ai-props-creator skill)
def _library_root():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, "library")


def _load_config():
    """The same settings file the app uses (~/.stickman_studio/config.json); {} when there is none."""
    try:
        with open(os.path.join(os.path.expanduser("~"), ".stickman_studio", "config.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _generate_cmd(a):
    from core.assets.registry import AssetRegistry
    lib = a.library or _library_root()
    if not a.redraw:                                        # never draw what the library already has
        have = AssetRegistry(lib).load().resolve(a.name, "prop")
        if have:
            print("already in the library:", have, "(use --redraw to draw another)")
            return 0
    cfg = _load_config()
    try:
        res = generate_prop(props_ask_fn(cfg), a.name, a.context)
    except Exception as e:                                  # no key, no internet, key rejected...
        print("ERROR:", e)
        if not ai.split_keys(cfg.get("gemini_api_key")):
            print("Tip: add a Gemini key in Stickman Studio's Settings (Gemini draws props), then run this again.")
        return 2
    if not res["ok"]:
        print(f"FAILED after {res['attempts']} attempts, nothing saved:\n- " + "\n- ".join(res["errors"]))
        return 1
    if a.preview:
        render_prop(res["spec"], 512).save(a.preview)
        print("preview", a.preview)
    try:
        pid = save_prop(lib, res["spec"], names=list(dict.fromkeys([a.name, *(a.names or [])])), on_duplicate="reuse")
    except DuplicateProp as e:
        print(f"nothing saved: '{e.name}' is already {e.existing}. Use --redraw from the app to give it a new drawing.")
        return 0
    print("saved", pid, f"({res['attempts']} attempt(s))")
    return 0


def main(argv=None):
    """python -m core.assets.ai_props generate "chai stall" | check|render|save SPEC.json ...
    check   print the problems (exit 1 if there are any)      render  draw SPEC.json to a PNG
    save    check, then write the prop into the library       """
    import argparse
    ap_ = argparse.ArgumentParser(prog="python -m core.assets.ai_props", description=main.__doc__)
    sub = ap_.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate", help="ask the AI (Gemini if a key is saved) to draw a prop, check it and save it")
    g.add_argument("name", help="what to draw, e.g. \"chai stall\"")
    g.add_argument("--context", default="", help="a few words about the scene, e.g. \"street market in Lahore\"")
    g.add_argument("--names", nargs="*", default=None, help="other names, e.g. Roman Urdu and Urdu script")
    g.add_argument("--library", default=None, help="library folder (default: core/assets/library)")
    g.add_argument("--preview", default=None, help="also write a PNG preview to this path")
    g.add_argument("--redraw", action="store_true", help="draw it even if the library already has a prop with this name")
    for name in ("check", "render", "save"):
        sp = sub.add_parser(name)
        sp.add_argument("spec", help="path to a spec JSON file: {\"name\": ..., \"shapes\": [...]}")
        if name == "render":
            sp.add_argument("out", help="output PNG path")
            sp.add_argument("--height", type=int, default=512)
        if name == "save":
            sp.add_argument("--names", nargs="*", default=None, help="other names for the prop, e.g. Urdu and Roman Urdu")
            sp.add_argument("--library", default=None, help="library folder (default: core/assets/library)")
    a = ap_.parse_args(argv)
    if a.cmd == "generate":
        return _generate_cmd(a)
    with open(a.spec, encoding="utf-8") as f:
        spec = json.load(f)
    problems = validate_shapes(spec.get("shapes")) or quality_problems(spec["shapes"])
    if a.cmd == "check" or problems:
        print("OK" if not problems else "PROBLEMS:\n- " + "\n- ".join(problems))
        return 1 if problems else 0
    if a.cmd == "render":
        render_prop(spec, a.height).save(a.out)
        print("wrote", a.out)
    else:
        print("saved", save_prop(a.library or _library_root(), spec, names=a.names))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
