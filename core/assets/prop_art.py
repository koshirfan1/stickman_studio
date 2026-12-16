"""Artwork for props: where a prop's drawing is kept and how the renderer gets it.

A drawing is the same plain data core/assets/ai_props.py makes: a short list of vector shapes. It lives in one of two places
  * the person's own folder  ~/.stickman_studio/props/<prop id>.json   (drawn with AI in the app; wins when both exist)
  * the library manifest of a prop that was created with AI (source "vector", the shapes are in params.shapes)
so a built-in prop such as prop.chair can get artwork without the shipped library being touched. Nothing here ever executes
what the AI wrote: the shapes are validated by ai_props.validate_shapes and drawn by our own renderer.
"""
import hashlib
import json
import os
import re

from PIL import Image

ROOT = os.path.join(os.path.expanduser("~"), ".stickman_studio", "props")
_ID = re.compile(r"^prop\.[a-z][a-z0-9_]*$")

SIZES = ("tiny", "small", "medium", "large")
SIZE_HEIGHT = {"tiny": .07, "small": .13, "medium": .21, "large": .33}      # prop height as a fraction of the frame height
BUILTIN_SIZE = {"prop.book": "tiny", "prop.chai": "tiny", "prop.chair": "small", "prop.bench": "small", "prop.table": "small",
                "prop.cart": "medium", "prop.blackboard": "medium", "prop.lamp_post": "large", "prop.rickshaw": "large",
                "prop.tree": "large",
                "prop.wall_clock": "medium", "prop.bucket": "small", "prop.chai_stall": "large",
                "prop.auto_rickshaw": "large", "prop.charpai": "large", "prop.thela": "large", "prop.school_bag": "small"}

_cache = {}   # prop id -> (file stamp, art)


def _file(prop_id):
    if not isinstance(prop_id, str) or not _ID.match(prop_id):
        raise ValueError(f"'{prop_id}' is not a prop id")
    return os.path.join(ROOT, prop_id + ".json")


def _valid(art):
    from core.assets import ai_props
    return isinstance(art, dict) and isinstance(art.get("shapes"), list) and not ai_props.validate_shapes(art["shapes"])


def _from_manifest(prop_id):
    try:
        from core.assets.registry import default_registry
        m = default_registry().get(prop_id, "prop")
    except Exception:       # noqa: BLE001  (a library problem must never stop a video)
        return None
    if not m or m.get("source") != "vector":
        return None
    art = {"shapes": (m.get("params") or {}).get("shapes"), "size": (m.get("params") or {}).get("size")}
    return art if _valid(art) else None


def load(prop_id):
    """{"shapes": [...], "size": "small"} for a prop that has a drawing, else None."""
    try:
        path = _file(prop_id)
    except ValueError:
        return None
    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError:
        stamp = None
    hit = _cache.get(prop_id)
    if hit and hit[0] == stamp and stamp is not None:
        return hit[1]
    art = None
    if stamp is not None:
        try:
            with open(path, encoding="utf-8") as f:
                art = json.load(f)
        except (OSError, ValueError):
            art = None
        art = art if _valid(art) else None
    if art is None:
        art = _from_manifest(prop_id)
    if stamp is not None:
        _cache[prop_id] = (stamp, art)
    return art


def has_art(prop_id):
    return load(prop_id) is not None


def drawn_ids(candidates):
    return {p for p in candidates if has_art(p)}


def size_of(prop_id):
    """tiny / small / medium / large: how big the real object is next to a person."""
    art = load(prop_id) or {}
    size = BUILTIN_SIZE.get(prop_id) or art.get("size")
    return size if size in SIZES else "medium"


def save(prop_id, spec):
    """Keep a drawing for `prop_id` in the person's own folder (replaces an earlier drawing of the same prop). Atomic."""
    from core.assets import ai_props
    problems = ai_props.validate_shapes(spec.get("shapes"))
    if problems:
        raise ValueError("; ".join(problems))
    path = _file(prop_id)
    os.makedirs(ROOT, exist_ok=True)
    size = spec.get("size") if spec.get("size") in SIZES else "medium"
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"id": prop_id, "name": str(spec.get("name") or "")[:60], "size": size, "origin": "generated",
                   "shapes": spec["shapes"]}, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())                                       # data on disk before the rename: no zero-filled file after a crash
    os.replace(tmp, path)
    _cache.pop(prop_id, None)


def fingerprint(prop_ids):
    """Short hash of the drawings of these props ('' when none has one). It changes when a prop is drawn or redrawn, so a
    video rendered before is known to be out of date."""
    parts = []
    for p in sorted(set(prop_ids)):
        art = load(p)
        if art:
            parts.append([p, size_of(p), art["shapes"]])
    return hashlib.sha1(json.dumps(parts, sort_keys=True).encode("utf-8")).hexdigest()[:12] if parts else ""


def base_image(prop_id):
    """The prop drawn once at full size and trimmed (None when it has no drawing). A renderer keeps it and resizes it."""
    art = load(prop_id)
    if not art:
        return None
    from core.assets import ai_props
    return ai_props.render_prop({"shapes": art["shapes"]}, 512, trim=True)


def image(prop_id, height_px, max_width_px=None, base=None):
    """The prop as an RGBA picture exactly `height_px` tall (less if it would be wider than `max_width_px`), bottom edge = ground.
    `base` = the picture base_image() gave, to skip drawing it again."""
    img = base or base_image(prop_id)
    if img is None:
        return None
    h = max(2.0, float(height_px))
    w = img.width * h / img.height
    if max_width_px and w > max_width_px:
        h, w = h * max_width_px / w, float(max_width_px)
    return img.resize((max(1, round(w)), max(2, round(h))), Image.LANCZOS)
