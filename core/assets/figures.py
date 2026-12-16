"""Figures: a library character in a pose the character does not have (seen from behind, seated, walking, holding something).

A figure is a normal vector prop (source "vector", origin "generated") whose manifest also says where it came from:
params.base = the character id, params.pose = the canonical pose. So the library, prop_art, name matching and de-duplication
treat it like any other prop, and one figure is drawn ONCE and reused by every later video.

The AI is given the base character's shape list as the reference ("keep the same colours, proportions and outline style;
change only what the pose needs") and returns a complete new list. It goes through the same validation, quality checks and
redraw loop as every AI prop (ai_props.generate_prop), plus the figure checks below. Nothing the AI writes is executed.

Poses: back | seated | walking | holding:<object>, and combinations joined by "+" ("back+walking" = a person walking away,
"back+holding:bag"). seated cannot be combined with walking.
"""
import math
import re

from core.assets import ai_props
from core.assets.ai_props import PALETTE, PropError

ORDER = ("back", "seated", "walking")
_HOLD = re.compile(r"^holding:([a-z][a-z0-9 _-]{0,23})$")
MIN_SHAPES = 10                 # a person needs a body: far fewer shapes than the reference means parts were lost

PHRASE = {"back": "seen from behind", "seated": "seated", "walking": "walking"}

POSE_RULES = {
    "back": ("Seen from BEHIND. The person has NO FACE at all: draw no eyes, mouth, nose, cheeks, small dots or thin lines on the head. "
             "The whole visible head is hair: cover it with a hair-coloured shape and keep the hair of the reference. "
             "Show the back of the clothes (no collar tie, buttons or pockets on the front); a bag or straps may show."),
    "seated": ("SITTING on a plain bench that you draw as part of the same picture, so the bench legs reach the ground (y=100). "
               "Thighs level, lower legs hanging down, back upright. Because the person is sitting, the figure is shorter than the "
               "standing reference (the head is lower); keep the body size, do not shrink the person."),
    "walking": ("WALKING, mid-stride: one leg forward and one back, the arms swinging the opposite way to the legs, body leaning "
                "slightly forward. Both feet stay on or near the ground."),
}
HOLD_RULE = ("HOLDING a {obj}: draw the {obj} clearly in the hand(s), attached to the hand, at the size it really has next to a "
             "person. Keep the rest of the body as in the reference.")

FIGURE_SYSTEM = (
    "You redraw a cartoon person from a REFERENCE drawing in a new pose, as flat vector shapes for a video. "
    "Reply with ONE JSON object and nothing else.\n"
    "Canvas: 100 x 100 units, y grows downward, the ground is y=100 and the feet (or the bench legs) must reach it.\n"
    "The reference is a list of shapes drawn back to front. Return a COMPLETE new list: keep the same colours, proportions, size "
    "and outline style as the reference; change only what the pose needs (move, add or remove shapes). Use 12 to 40 shapes.\n"
    "Shapes: rect {t,x,y,w,h,c,r?}  ellipse {t,cx,cy,rx,ry,c}  poly {t,pts:[[x,y],...],c}  line {t,pts:[[x,y],[x,y]],w,c}\n"
    "c is a colour NAME from: " + ", ".join(PALETTE) + ".\n"
    "Do not add outlines, shadows or text; they are added for you.\n"
    'Format: {"name": "...", "tags": ["..."], "size": "medium", "shapes": [...]}'
)


# ---------------------------------------------------------------- poses and bases
def normalize_pose(pose):
    """'Back + Walking' -> 'back+walking'. The same pose always has the same text, so a figure is found again.
    Raises PropError for an unknown or impossible pose."""
    tokens = [t.strip().lower() for t in re.split(r"[+,]", str(pose or "")) if t.strip()]
    if not tokens:
        raise PropError("Say which pose: back, seated, walking or holding:<object>.")
    plain = [t for t in tokens if t in ORDER]
    holds = [t for t in tokens if _HOLD.match(t)]
    unknown = [t for t in tokens if t not in ORDER and not _HOLD.match(t)]
    if unknown:
        raise PropError(f"Unknown pose '{unknown[0][:30]}'. Use back, seated, walking or holding:<object> (for example holding:bat).")
    if len(set(plain)) != len(plain) or len(holds) > 1:
        raise PropError("Each pose can be named once, and a figure holds one thing.")
    if "seated" in plain and "walking" in plain:
        raise PropError("A figure cannot be seated and walking at once.")
    return "+".join([t for t in ORDER if t in plain] + holds)


def pose_phrase(pose):
    """'back+walking' -> 'seen from behind walking' (for names and for the request)."""
    out = []
    for t in pose.split("+"):
        m = _HOLD.match(t)
        out.append(f"holding {m.group(1)}" if m else PHRASE[t])
    return " ".join(out)


def base_shapes(character_id):
    """The shape list of a vector library character (the reference the AI redraws), and its first name."""
    from core.assets.registry import default_registry
    m = default_registry().get(str(character_id), "character")
    if not m:
        raise PropError(f"'{character_id}' is not a library character.")
    shapes = (m.get("params") or {}).get("shapes") if m.get("source") == "vector" else None
    if not shapes or ai_props.validate_shapes(shapes):
        raise PropError(f"'{character_id}' has no vector drawing to redraw. Pick a character with artwork.")
    return shapes, (m.get("names") or [character_id])[0]


def bases():
    """[{id, name}] of the characters a figure can be made from."""
    from core.assets.registry import default_registry
    out = []
    for m in default_registry().get_by_kind("character"):
        if m.get("source") == "vector" and not ai_props.validate_shapes((m.get("params") or {}).get("shapes")):
            out.append({"id": m["id"], "name": (m.get("names") or [m["id"]])[0]})
    return sorted(out, key=lambda b: b["id"])


def figure_names(base_name, pose, extra=""):
    """The names the library answers to: 'school girl seen from behind' (+ what the caller called it)."""
    names = [f"{base_name} {pose_phrase(pose)}"]
    if extra and str(extra).strip().lower() not in [n.lower() for n in names]:
        names.append(re.sub(r"\s+", " ", str(extra).strip())[:60])
    return names


# ---------------------------------------------------------------- figure checks (no AI, no cost)
def head_of(shapes):
    """(cx, cy, rx, ry) of the head: the biggest skin-coloured ellipse in the top half. None when the drawing has no such head
    (then the head checks are skipped, never guessed)."""
    heads = [s for s in shapes if s.get("t") == "ellipse" and s.get("c") == "skin" and s["cy"] < 45 and s["rx"] >= 8]
    if not heads:
        return None
    h = max(heads, key=lambda s: s["rx"] * s["ry"])
    return h["cx"], h["cy"], h["rx"], h["ry"]


def _inside(head, x, y, k=1.0):
    cx, cy, rx, ry = head
    return ((x - cx) / (rx * k)) ** 2 + ((y - cy) / (ry * k)) ** 2 <= 1.0


def is_face_feature(shape, head):
    """A small dot, a thin line or a small block inside the head: an eye, brow, mouth, nose or cheek."""
    t = shape.get("t")
    if t == "ellipse":
        return shape["rx"] <= 3.5 and shape["ry"] <= 3.5 and _inside(head, shape["cx"], shape["cy"])
    if t == "line":
        return shape["w"] <= 2.5 and all(_inside(head, x, y) for x, y in shape["pts"])
    if t == "rect":
        return shape["w"] <= 4 and shape["h"] <= 4 and _inside(head, shape["x"] + shape["w"] / 2, shape["y"] + shape["h"] / 2)
    return False


def _skin_share(shapes, head):
    """Share of the head's centre (85% of the ellipse) that shows skin colour once everything is drawn."""
    img = ai_props._draw_spec(shapes, 100)
    px, skin, hit, total = img.load(), PALETTE["skin"], 0, 0
    for y in range(100):
        for x in range(100):
            if _inside(head, x + .5, y + .5, .85):
                total += 1
                r, g, b, a = px[x, y]
                if a > 200 and max(abs(r - skin[0]), abs(g - skin[1]), abs(b - skin[2])) <= 24:
                    hit += 1
    return hit / total if total else 0.0


def figure_problems(shapes, reference, pose):
    """What is wrong with a figure drawn for `pose` from the `reference` shapes. Plain language, sent back to the AI."""
    problems, tokens = [], pose.split("+")
    if len(shapes) < max(MIN_SHAPES, len(reference) // 2):
        problems.append(f"only {len(shapes)} shapes: a person needs a head, body, arms and legs; keep the body parts of the reference")
    if not [s for s in shapes if s not in reference]:
        problems.append("this is the reference drawing unchanged; change what the pose needs")
    ref_colours, colours = {s["c"] for s in reference}, {s["c"] for s in shapes}
    if len(ref_colours & colours) < math.ceil(len(ref_colours) / 2):
        problems.append("keep the colours of the reference (skin, hair and clothes)")
    box, ref_box = ai_props._draw_spec(shapes, 100).getbbox(), ai_props._draw_spec(reference, 100).getbbox()
    if box and ref_box:
        if "seated" in tokens:
            if box[1] < ref_box[1] + 8:
                problems.append("a seated person is lower than a standing one: the head must be lower than in the reference")
            if box[3] < 90:
                problems.append("the bench legs or the feet must reach the ground line (y=100)")
        elif box[3] - box[1] < .8 * (ref_box[3] - ref_box[1]):
            problems.append("the person is much shorter than in the reference; keep the same height")
    head = head_of(reference)
    if "back" in tokens and head:
        faces = [i + 1 for i, s in enumerate(shapes) if is_face_feature(s, head)]
        if faces:
            problems.append("a person seen from behind has no face: remove the eyes, mouth, nose and cheeks "
                            f"(shape numbers {', '.join(map(str, faces[:6]))})")
        if _skin_share(shapes, head) > .12:
            problems.append("the back of the head must be covered by hair: skin colour still shows on the head")
    return problems


# ---------------------------------------------------------------- generation and reuse
def _request(reference, pose):
    rules = [HOLD_RULE.format(obj=_HOLD.match(t).group(1)) if _HOLD.match(t) else POSE_RULES[t] for t in pose.split("+")]
    import json
    return ("REFERENCE (the same person standing, facing front), shapes back to front:\n"
            + json.dumps(reference, separators=(",", ":")) + "\nNew pose: " + pose_phrase(pose) + ".\n" + "\n".join(rules))


def generate_figure(ask_fn, base, pose, name="", context="", max_attempts=3):
    """Ask the AI to redraw library character `base` in `pose`. Same result shape as ai_props.generate_prop; a good spec
    also carries `params` ({"base", "pose"}) for save_prop. Raises PropError for a bad base or pose (before any request)."""
    pose = normalize_pose(pose)
    reference, base_name = base_shapes(base)
    title = (name or f"{base_name} {pose_phrase(pose)}").strip()[:60]
    res = ai_props.generate_prop(ask_fn, title, context, max_attempts, system=FIGURE_SYSTEM, user_extra=_request(reference, pose),
                                 extra_check=lambda shapes: figure_problems(shapes, reference, pose))
    if res["ok"]:
        spec = res["spec"]
        spec["size"] = "medium"                                    # a person: the size class of an object would shrink it
        spec["tags"] = list(dict.fromkeys(["figure", base] + pose.split("+") + spec.get("tags", [])))[:8]
        spec["params"] = {"base": base, "pose": pose}
    return res


def find_figure(library_root, base, pose):
    """The id of a saved figure of this character in this pose, or None."""
    from core.assets.registry import AssetRegistry
    pose = normalize_pose(pose)
    for m in AssetRegistry(library_root).load().get_by_kind("prop"):
        p = m.get("params") or {}
        if p.get("base") == base and p.get("pose") == pose:
            return m["id"]
    return None


def ensure_figure(ask_fn, library_root, base, pose, name="", context="", max_attempts=3):
    """The figure of `base` in `pose`: the saved one when there is one (no AI call), else draw it, save it, and return it.
    -> {"ok": True, "id", "created": bool, "attempts", "spec"?}  or  {"ok": False, "errors", "attempts", "fallback"} (nothing saved).
    The caller refreshes vocab (vocab.refresh_props()) after a new figure, as for any new prop."""
    pose = normalize_pose(pose)
    have = find_figure(library_root, base, pose)
    if have:
        return {"ok": True, "id": have, "created": False, "attempts": 0}
    res = generate_figure(ask_fn, base, pose, name, context, max_attempts)
    if not res["ok"]:
        return {"ok": False, "created": False, "attempts": res["attempts"], "errors": res["errors"], "fallback": res["fallback"]}
    spec = res["spec"]
    _, base_name = base_shapes(base)
    names = figure_names(base_name, pose, name)
    spec["name"] = names[0]                                        # the id comes from the name: the same pose, the same id
    try:
        pid = ai_props.save_prop(library_root, spec, names=names, tags=spec["tags"], on_duplicate="reuse", extra_params=spec["params"])
    except ai_props.DuplicateProp:                                 # the caller's own name belongs to another prop: keep ours only
        pid = ai_props.save_prop(library_root, spec, names=names[:1], tags=spec["tags"], on_duplicate="number", extra_params=spec["params"])
    return {"ok": True, "id": pid, "created": True, "attempts": res["attempts"], "spec": spec}
