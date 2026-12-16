"""AssetPlanner: for every place, character and prop a plan uses, decide what has to happen before the video can show it.

Library first, AI last (plan section 6):
  1. the library has it and it can be drawn            -> ready
  2. the library has it but there is no drawing yet     -> needs_art   (offer: draw it)
  3. a place without a painting                         -> unpainted   (offer: the closest painted place)
  4. a wanted name the library does not know            -> missing     (offer, in this order: a recoloured variant of a prop
                                                          it already has ("blue bench"), similar assets, a new one built by AI)
Nothing here calls an AI and nothing changes a project by itself: this module only *plans* and offers choices. The
person (or the UI on their behalf) applies a choice; building a new prop is done by the caller with the Builder.
"""
import difflib
import math
import re

from core import props_plan
from core.agents import vocab
from core.assets import matching, prop_art
from core.assets.registry import default_registry

SCHEMA_VERSION = 1
SIMILAR_CUTOFF = .45
MAX_SIMILAR = 3


def label(asset_id):
    return re.sub(r"[_\-.]+", " ", str(asset_id).split(".", 1)[-1]).strip()


def _words(text):
    return {w for w in re.findall(r"\w+", str(text).lower()) if len(w) > 2}


def similar(name, drawn=None, kind="prop", limit=MAX_SIMILAR):
    """Library assets that are close to a name the library does not know: by spelling and by shared words / tags.
    -> [{"id", "label", "score", "drawn"}], best first. Never returns the asset itself under an exact name."""
    want, want_words = matching.norm(name), _words(name)
    rows = []
    for m in default_registry().get_by_kind(kind):
        names = [matching.norm(n) for n in (m.get("names") or [])] + [label(m["id"])]
        spell = max((difflib.SequenceMatcher(None, want, n).ratio() for n in names), default=0)
        pool = set().union(*(_words(n) for n in names)) | {t.lower() for t in (m.get("tags") or [])}
        overlap = len(want_words & pool) / max(1, len(want_words))
        score = .6 * spell + .4 * overlap
        is_drawn = drawn is None or m["id"] in drawn
        rows.append({"id": m["id"], "label": label(m["id"]), "score": round(score + (.05 if is_drawn else 0), 3), "drawn": is_drawn})
    rows = [r for r in rows if r["score"] >= SIMILAR_CUTOFF]
    rows.sort(key=lambda r: (-r["score"], r["id"]))
    return rows[:limit]


# ---------------------------------------------------------------- variants: "neela bench" = the bench in another colour
# colour -> the words that mean it (English, Roman Urdu, Urdu). The key is a name from the prop palette (core/assets/ai_props.py).
COLOURS = {
    "red": {"red", "laal", "lal", "لال", "سرخ"}, "blue": {"blue", "neela", "nila", "نیلا"},
    "green": {"green", "hara", "hari", "ہرا", "ہری", "سبز"}, "yellow": {"yellow", "peela", "pila", "پیلا"},
    "orange": {"orange", "narangi", "نارنجی"}, "purple": {"purple", "jamni", "جامنی", "بینگنی"},
    "pink": {"pink", "gulabi", "گلابی"}, "white": {"white", "safaid", "safed", "سفید"},
    "black": {"black", "kala", "kaala", "کالا"}, "brown": {"brown", "bhura", "بھورا"},
    "grey": {"grey", "gray", "سرمئی"}, "gold": {"gold", "golden", "sunehri", "سنہری"},
}
_COLOUR_OF = {w: key for key, words in COLOURS.items() for w in words}
NEUTRAL = {"white", "cream", "black", "dark", "metal", "grey", "skin", "sand", "sky"}   # never the "body" colour of a prop
MAX_VARIANT_NAMES = 8


def split_colour(name):
    """('blue', 'bench') for 'blue bench' / 'neela bench' / 'bench neela'; (None, name) when there is not exactly one colour word."""
    words = matching.norm(name).split(" ")
    keys = {_COLOUR_OF[w] for w in words if w in _COLOUR_OF}
    if len(keys) != 1:
        return None, matching.norm(name)
    return next(iter(keys)), " ".join(w for w in words if w not in _COLOUR_OF)


def _shape_area(s):
    t = s.get("t")
    if t == "rect":
        return s["w"] * s["h"]
    if t == "ellipse":
        return math.pi * s["rx"] * s["ry"]
    pts = s.get("pts") or []
    if t == "poly":
        return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2
    if t == "line":
        return sum(math.dist(a, b) for a, b in zip(pts, pts[1:])) * s.get("w", 1)
    return 0.0


def main_colour(shapes):
    """The colour that covers most of the prop (its 'body'), ignoring neutrals such as metal, white or black."""
    total = {}
    for s in shapes:
        total[s["c"]] = total.get(s["c"], 0.0) + _shape_area(s)
    paintable = {c: a for c, a in total.items() if c not in NEUTRAL}
    pool = paintable or total
    return max(sorted(pool), key=lambda c: pool[c]) if pool else None


def recolor(shapes, colour):
    """A copy of the shapes with the body colour replaced; everything else (outline, legs, metal parts) stays."""
    main = main_colour(shapes)
    return [dict(s, c=colour) if s["c"] == main else dict(s) for s in shapes]


def variant_for(name, drawn_props=None):
    """{"base": prop id, "color": palette colour} when `name` is a colour plus a prop the library has with a drawing."""
    colour, rest = split_colour(name)
    if not colour or not rest:
        return None
    base = vocab.resolve("prop", rest)
    art = prop_art.load(base) if base else None
    if not art or (drawn_props is not None and base not in drawn_props) or main_colour(art["shapes"]) == colour:
        return None
    return {"base": base, "color": colour}


def make_variant(base_id, colour):
    """The spec of `base_id` in another colour, checked like any drawing. Raises ValueError with a plain reason."""
    from core.assets import ai_props
    art = prop_art.load(base_id)
    if not art:
        raise ValueError(f"The {label(base_id)} has no drawing to recolour yet. Draw it first.")
    if colour not in COLOURS:
        raise ValueError(f"'{colour}' is not a colour I know.")
    if main_colour(art["shapes"]) == colour:
        raise ValueError(f"The {label(base_id)} is already {colour}.")
    shapes = recolor(art["shapes"], colour)
    problems = ai_props.validate_shapes(shapes) or ai_props.quality_problems(shapes)
    if problems:
        raise ValueError(f"The {colour} {label(base_id)} would not look right: {'; '.join(problems)}")
    tags = list((default_registry().get(base_id, "prop") or {}).get("tags") or [])
    return {"name": f"{colour} {label(base_id)}", "tags": list(dict.fromkeys(tags + ["variant"]))[:6],
            "size": art.get("size") or "medium", "shapes": shapes, "base": base_id}


def variant_names(typed, base_id, colour):
    """Every way to say it (English, Roman Urdu, Urdu) so scripts in any spelling find the new prop. Names the library
    already answers to are left out: two props must never share a name."""
    base_names = [n for n in vocab.PROPS.get(base_id, [])[:3]] or [label(base_id)]
    names = [matching.norm(typed)] + [matching.norm(f"{c} {b}") for c in sorted(COLOURS[colour]) for b in base_names]
    return [n for n in dict.fromkeys(names) if n and not vocab.resolve("prop", n)][:MAX_VARIANT_NAMES]


def nearest_painted(location, painted):
    from core.agents.reviewer import nearest_drawn_location
    return nearest_drawn_location(location, painted)


def plan(shots_doc, wanted=None, drawn=None, can_build=False):
    """-> {"schema_version", "assets": [entry...], "summary": {...}}.
    wanted: [{"name": "glass showcase", "shots": ["s02"]}] - things the person asked for that may not be in the library.
    drawn: {"cast", "location", "prop"} sets of what the renderer can draw (asked of the renderer when not given).
    can_build: an AI is set up, so a missing prop can be built (changes only what is offered)."""
    if drawn is None:
        from core.assets import drawn as drawn_mod
        drawn = drawn_mod.drawn()
    used = {"character": {}, "location": {}, "prop": {}}
    for sh in (shots_doc or {}).get("shots", []):
        for c in sh.get("cast_present") or []:
            used["character"].setdefault(c, []).append(sh["id"])
        used["location"].setdefault(sh["location"], []).append(sh["id"])
        for p in props_plan.ids(sh.get("props")):
            used["prop"].setdefault(p, []).append(sh["id"])
    entries = []
    for kind, key in (("character", "cast"), ("location", "location"), ("prop", "prop")):
        for ident, shots in used[kind].items():
            e = {"id": ident, "kind": kind, "label": label(ident), "shots": shots, "status": "ready", "options": []}
            if ident not in drawn[key]:
                if kind == "location":
                    near = nearest_painted(ident, drawn["location"])
                    e["status"] = "unpainted"
                    e["note"] = f"'{ident}' is drawn like the bazaar until it is painted."
                    if near:
                        e["options"].append({"action": "use_location", "to": near, "label": f"Use {near} instead"})
                else:
                    e["status"] = "needs_art"
                    e["note"] = "In the library, but it has no drawing yet; it will not appear in the video."
                    e["options"].append({"action": "draw", "label": "Draw it", "needs_ai": True, "available": can_build})
            entries.append(e)
    for w in wanted or []:
        name = re.sub(r"\s+", " ", str(w.get("name") or "")).strip()
        if not name:
            continue
        shots = [s for s in (w.get("shots") or [])]
        pid = vocab.resolve("prop", name)
        e = {"id": "want:" + name.lower(), "kind": "prop", "label": name, "shots": shots, "wanted": True, "options": []}
        if pid:                                                         # step 1: the library already has it
            e.update(resolved_to=pid, how="library", status="ready" if pid in drawn["prop"] else "needs_art")
            e["options"].append({"action": "use_similar", "id": pid, "label": f"Use {label(pid)}", "drawn": pid in drawn["prop"]})
            if pid not in drawn["prop"]:
                e["options"].append({"action": "draw", "id": pid, "label": "Draw it", "needs_ai": True, "available": can_build})
        else:                                                           # steps 2 and 3: something similar, else build
            e.update(status="missing", how="none")
            var = variant_for(name, drawn["prop"])                     # step 2: the same prop in another colour
            if var:
                e.update(how="variant")
                e["options"].append({"action": "variant", "base": var["base"], "color": var["color"], "needs_ai": False, "available": True,
                                     "label": f"Make a {var['color']} {label(var['base'])} (the {label(var['base'])} in {var['color']})"})
            near = similar(name, drawn["prop"])
            for s in near:
                e["options"].append({"action": "use_similar", "id": s["id"], "label": f"Use {s['label']}", "drawn": s["drawn"]})
            e["options"].append({"action": "build", "name": name, "label": f"Build a new '{name}'", "needs_ai": True, "available": can_build})
            if not near and not var:
                e["note"] = "Nothing in the library is like this."
        entries.append(e)
    todo = [e for e in entries if e["status"] != "ready"]
    return {"schema_version": SCHEMA_VERSION, "assets": entries,
            "summary": {"total": len(entries), "ready": len(entries) - len(todo), "todo": len(todo),
                        "needs_art": sum(e["status"] == "needs_art" for e in entries),
                        "unpainted": sum(e["status"] == "unpainted" for e in entries),
                        "missing": sum(e["status"] == "missing" for e in entries)}}


# ---------------------------------------------------------------- applying a choice (pure: returns a new shots document)
def swap_location(shots_doc, old, new, shot_ids=None):
    if new not in vocab.LOCATIONS:
        raise ValueError(f"Unknown location '{new}'.")
    out = {**shots_doc, "shots": [dict(s) for s in shots_doc["shots"]]}
    hit = 0
    for s in out["shots"]:
        if s["location"] == old and (shot_ids is None or s["id"] in shot_ids):
            s["location"], hit = new, hit + 1
    if not hit:
        raise ValueError(f"No shot uses '{old}'.")
    return out


def attach_prop(shots_doc, prop_id, shot_ids):
    """Add a prop to the given shots (at most vocab.MAX_PROPS_PER_SHOT each; a full shot is skipped, never trimmed)."""
    if prop_id not in vocab.PROPS:
        raise ValueError(f"Unknown prop '{prop_id}'.")
    out = {**shots_doc, "shots": [dict(s) for s in shots_doc["shots"]]}
    added, full = [], []
    for s in out["shots"]:
        if s["id"] in (shot_ids or []):
            props = list(s.get("props") or [])
            if prop_id in props_plan.ids(props):
                continue
            if len(props_plan.plain(props)) >= vocab.MAX_PROPS_PER_SHOT:
                full.append(s["id"])
                continue
            s["props"] = props + [prop_id]
            added.append(s["id"])
    return out, added, full
