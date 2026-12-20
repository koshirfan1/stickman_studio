"""Director v2: script lines WITH their exact start and end seconds -> a shot plan in JSON, motion included.

What goes to the AI: the lines and their times, who speaks each role (voice name, gender, age), and what the library has (the
painted places, the drawn props with their size, the figures, the characters). What comes back is DATA (shots, props that move,
things the library does not have). Our code validates it, finds or draws what is missing (asset_builder), checks the times against
the picture's window, and sends the exact errors back once for a redraw. The AI never writes code and nothing it returns is run.

The plan uses the schema of schemas.normalize_shots (props may be placed and moved, see core/props_plan.py). Times are seconds
from the start of the video, the same clock as timing.json.
"""
import re

from core import comedy, direction, props_plan, voice_timing
from core.agents import asset_builder, llm, schemas, vocab
from core.agents.schemas import SchemaError
from core.assets import figures, prop_art

MAX_NEEDS = 24
MARGIN = 0.1            # seconds a time may lie outside its shot before it is an error
OFF_FRAME = (-0.15, 1.15)

SYSTEM = ("You are the scene director of short cartoon videos told over a voice. You answer with ONE valid JSON object and nothing "
          "else. You only use the ids you are given; a thing the library does not have goes in \"needs\", never as an invented id.")

RULES = """Design the shots of this video. Every line has an exact start and end in seconds; plan motion against them.
Rules:
- Every line id is in exactly one shot, in order. A shot covers 1-2 consecutive lines of the same speaker. One idea per shot.
- A shot's picture is on screen from its first line's start until the next shot's first line starts (the last one until the end).
  Every time you write (path t, visible, swap at) is in seconds from the START OF THE VIDEO and must lie inside that window.
- Prefer what the library has. If you need something it does not have, name it in "needs" and use that same name in the shot.
  Ask for as few new things as the story needs (at most 8 for the whole video).
- Place and weather follow the mood of the line (rain or evening for sad, night for danger); keep the same place in consecutive
  shots unless the story moves somewhere else.
- "cast": the characters on screen ([] = nobody: the picture is the place and its props, the voice goes over it). "talk": false
  keeps the mouths still (silent acting or a voice-over); true (default) moves the speaker's mouth with the voice.
  The voices tell you who speaks: give a child's voice a child's picture, a woman's voice a woman.
- Props are ids, or objects that place and move a prop: {"id","x","y","height","path":[{"t","x","y","scale"}],"bob","shadow","visible":[t0,t1],"swap":{"at","to"}}.
  x, y are fractions of the picture (y = where the feet or the bottom stand, 0.55 far away .. 0.9 near; keep x between 0 and 1);
  height is a fraction of the picture height (a standing person about .26-.30; sizes: tiny .07, small .13, medium .21, large .33).
  Use "shadow": false for anything that flies or floats; "bob" (0.004) for walking or floating.
- Story sense: a distant, shrinking figure means someone is leaving; something floating up that swaps to a broken version lands
  exactly on the word where the meaning turns; a ball that is thrown moves along an arc over a second or two.
- No shot may be empty: it needs a character or a prop. "why" is one short line saying what the shot shows.
JSON: {"mood":"few words","cast":[{"id":"chacha","role":"narrator"}],
"needs":[{"name":"girl batting","kind":"figure","base":"school_girl","pose":"holding:bat"},{"name":"broken heart","kind":"prop"}],
"shots":[{"line_ids":[1],"location":"park","time":"day","weather":"clear","pose":"normal","talk":false,"cast":[],
"props":["prop.bench",{"id":"girl batting","x":0.5,"y":0.82,"height":0.3}],"camera":{"shot":"wide","move":"none"},
"transition_in":"cut","why":"a girl plays cricket in the park"}]}
Figures (kind "figure") are a library character in a pose: base is a character id from "figure bases", pose is back, seated, walking
or holding:<object>, joined with + (back+walking = walking away)."""


# ---------------------------------------------------------------- what the AI is told
def library_summary(drawn=None):
    """The library as the planner needs it, compact: painted places, drawn props by size, saved figures, characters."""
    from core.assets import drawn as drawn_mod
    from core.assets.registry import default_registry
    drawn = drawn or drawn_mod.drawn()
    reg = default_registry()
    figs = {m["id"]: m.get("params") or {} for m in reg.get_by_kind("prop") if (m.get("params") or {}).get("base")}
    by_size = {}
    for pid in sorted(drawn["prop"]):
        if pid not in figs:
            by_size.setdefault(prop_art.size_of(pid), []).append(pid)
    rows = ["places (painted): " + ", ".join(sorted(drawn["location"]))]
    rows += [f"{size} props: " + ", ".join(by_size[size]) for size in prop_art.SIZES if size in by_size]
    if figs:
        rows.append("figures you can place: " + ", ".join(f"{pid} ({p['base']}, {p['pose']})" for pid, p in sorted(figs.items())
                                                           if pid in drawn["prop"]))
    expressive = drawn.get("expressive")
    rows.append("characters: " + "; ".join(f"{c}: {vocab.CAST_INFO.get(c, c)[:60]}"
                                           + ("" if expressive is None or c in expressive else " [static picture: no face changes, no gestures]")
                                           for c in vocab.CAST))
    rows.append("figure bases (characters a figure can be drawn from): " + ", ".join(b["id"] for b in figures.bases()))
    rows.append(f"times: {', '.join(vocab.TIMES)}; weather: {', '.join(vocab.WEATHERS)}; emotions: {', '.join(vocab.EMOTIONS)}; "
                f"poses: {', '.join(vocab.ENGINE_POSES)}; camera shot: {', '.join(vocab.CAMERA_SHOTS)}; "
                f"move: {', '.join(vocab.CAMERA_MOVES)}; transition: {', '.join(vocab.TRANSITIONS)}")
    return "\n".join(rows)


def voices_summary(voices):
    """[{"role","name","gender","age","tags"}] -> one line per role for the prompt."""
    return "\n".join(f"{v['role']}: {v['name']} ({v['gender']}, {v['age']}" + (f", {', '.join(v['tags'])}" if v.get("tags") else "") + ")"
                     for v in voices or [])


def build_prompt(script, timing, voices=None, drawn=None, style=None, expressive=False):
    parts = [RULES, "Library:\n" + library_summary(drawn)]
    if comedy.is_comedy(style):
        parts.insert(1, comedy.director_guide())
    if direction.enabled(style, expressive):
        parts.insert(1, direction.director_guide())
    if voices:
        parts.append("Voices (who speaks each role):\n" + voices_summary(voices))
    parts.append("Lines (id, speaker, text, start and end in seconds):\n" + llm.dumps(voice_timing.line_times(script, timing)))
    parts.append(f"The video lasts {timing['total']} seconds.")
    return "\n\n".join(parts)


# ---------------------------------------------------------------- what the AI answered
def needs_of(data):
    """The things the plan says the library may not have: [{"name", "kind", "base"?, "pose"?}], cleaned. Names the shots use that
    are neither library ids nor listed here become plain prop needs, so a forgotten entry still gets its picture."""
    out, seen = [], set()

    def add(name, kind="prop", base=None, pose=None):
        name = re.sub(r"\s+", " ", str(name or "")).strip()[:60]
        if not name or vocab.resolve("prop", name) and kind == "prop":
            return
        k = asset_builder.key(name)                      # one need per name: a figure that is also named in a shot is one need
        if k in seen or len(out) >= MAX_NEEDS:
            return
        seen.add(k)
        out.append({"name": name, "kind": kind, **({"base": str(base), "pose": str(pose)} if kind == "figure" else {})})

    for n in data.get("needs") or []:
        if isinstance(n, dict):
            kind = "figure" if n.get("kind") == "figure" else "prop"
            add(n.get("name"), kind, n.get("base"), n.get("pose"))
    for sh in data.get("shots") or []:
        for p in (sh.get("props") or []) if isinstance(sh, dict) else []:
            if props_plan.is_sign(p):                    # a sign is drawn by code: it is never a need
                continue
            ref = p.get("id") if isinstance(p, dict) else p
            to = (p.get("swap") or {}).get("to") if isinstance(p, dict) and isinstance(p.get("swap"), dict) else None
            for r in (ref, to):
                if r and not vocab.resolve("prop", r):
                    add(r)
    return out


def apply_mapping(data, mapping):
    """The same plan with every prop name the library did not know replaced by the id it now has (names that could not be met
    stay and are dropped, with a note, by the schema)."""
    def fix(ref):
        return ref if not isinstance(ref, str) or vocab.resolve("prop", ref) else mapping.get(asset_builder.key(ref), ref)

    shots = []
    for sh in data.get("shots") or []:
        if not isinstance(sh, dict):
            continue
        props = []
        for p in sh.get("props") or []:
            if isinstance(p, dict):
                p = dict(p, id=fix(p.get("id")))
                if isinstance(p.get("swap"), dict):
                    p["swap"] = dict(p["swap"], to=fix(p["swap"].get("to")))
            else:
                p = fix(p)
            props.append(p)
        shots.append(dict(sh, props=props))
    return dict(data, shots=shots)


# ---------------------------------------------------------------- checks against the clock
def validate(shots, timing):
    """Errors the AI is sent back to fix (plain language, with the shot and the numbers). [] = fine."""
    windows = voice_timing.shot_windows(shots, timing)
    errors = []
    for sh in shots:
        w = windows.get(sh["id"])
        for what, item in [("sound", c) for c in sh.get("sfx") or []] + [("effect", f) for f in sh.get("fx") or []]:
            if w and not w[0] - MARGIN <= item["at"] <= w[1] + MARGIN:
                errors.append(f"shot {sh['id']}: the {what} '{item.get('id') or item.get('type')}' is at {item['at']} s but the shot is on screen "
                              f"from {w[0]} to {w[1]} s; keep every 'at' inside the shot")
        for b, what in [(x, f"face '{x['face']}'") for x in sh.get("expression") or []] + [(x, f"gesture '{x['pose']}'") for x in sh.get("gesture") or []]:
            if w and not w[0] - MARGIN <= b["at"] <= w[1] + MARGIN:
                errors.append(f"shot {sh['id']}: the {what} is at {b['at']} s but the shot is on screen from {w[0]} to {w[1]} s; "
                              "keep every 'at' inside the shot")
        objs = props_plan.objects(sh["props"])
        if not sh["props"] and not sh["cast_present"]:
            errors.append(f"shot {sh['id']} is empty: give it a character or a prop")
        for o in objs:
            if w:
                for what, t in props_plan.times(o):
                    if t < w[0] - MARGIN or t > w[1] + MARGIN:
                        errors.append(f"shot {sh['id']}: {o['id']} has {what} s but the shot is on screen from {w[0]} to {w[1]} s; "
                                      "keep every time inside the shot")
            for v, k in props_plan.coords(o):
                if not OFF_FRAME[0] <= v <= OFF_FRAME[1]:
                    errors.append(f"shot {sh['id']}: {o['id']} has {k}={v}, outside the picture; keep x and y between 0 and 1")
                    break
    return errors


def clamp(shots, timing):
    """The last resort after one redraw: pull every time inside its shot and every position into the picture. -> notes."""
    windows = voice_timing.shot_windows(shots, timing)
    notes = []
    for sh in shots:
        w = windows.get(sh["id"])
        for item in (sh.get("sfx") or []) + (sh.get("fx") or []):
            if w and not w[0] <= item["at"] <= w[1]:
                moved = round(min(max(item["at"], w[0]), w[1]), 3)
                notes.append(f"shot {sh['id']}: '{item.get('id') or item.get('type')}' was moved from {item['at']} s to {moved} s, into the shot")
                item["at"] = moved
        for key, name in (("expression", "face change"), ("gesture", "gesture")):   # outside its shot it cannot be shown: dropped, with a note
            if w and sh.get(key):
                keep = [b for b in sh[key] if w[0] <= b["at"] <= w[1]]
                if len(keep) != len(sh[key]):
                    notes.append(f"shot {sh['id']}: {len(sh[key]) - len(keep)} {name}(s) outside the shot were dropped")
                    if keep:
                        sh[key] = keep
                    else:
                        sh.pop(key)
        for o in props_plan.objects(sh["props"]):
            def cl(t, w=w):
                return t if not w else round(min(max(t, w[0]), w[1]), 3)
            for k in o.get("path") or []:
                if cl(k["t"]) != k["t"]:
                    notes.append(f"shot {sh['id']}: a keyframe of {o['id']} was moved from {k['t']} s into the shot")
                    k["t"] = cl(k["t"])
                for c in ("x", "y"):
                    if c in k and not 0 <= k[c] <= 1:
                        k[c] = min(1.0, max(0.0, k[c]))
            if o.get("path"):
                o["path"].sort(key=lambda f: f["t"])
            if o.get("visible"):
                o["visible"] = [cl(t) for t in o["visible"]]
            if o.get("swap"):
                o["swap"]["at"] = cl(o["swap"]["at"])
            for c in ("x", "y"):
                if c in o and not 0 <= o[c] <= 1:
                    o[c] = min(1.0, max(0.0, o[c]))
    return notes


# ---------------------------------------------------------------- the plan
def plan(cfg, script, timing, voices=None, ask_fn=None, builder=None, style=None, expressive=False):
    """-> {"analysis", "shots", "repairs", "assets": [log...]} (validated). `builder` (asset_builder.Builder) finds or draws what
    the plan names that the library lacks. Network, key and rate-limit errors propagate: the caller falls back to the simple
    planner. A plan with errors is sent back ONCE with the exact errors; if it is still wrong the times and positions are
    pulled inside their limits, and the reviewer will still report what looks odd."""
    if not voice_timing.fits(timing, script):
        raise RuntimeError("The line times do not match this script: make the voices (or the estimate) again.")
    from core.assets.registry import LIBRARY_ROOT
    builder = builder or asset_builder.Builder(LIBRARY_ROOT, ask_fn=None)      # nothing can be drawn without an AI: only reuse
    prompt = build_prompt(script, timing, voices, style=style, expressive=expressive)
    repairs, state = [], {"asks": 0}

    def counted(cfg_, system, user, max_tokens):
        state["asks"] += 1
        return (ask_fn or _ai_ask)(cfg_, system, user, max_tokens)

    def norm(data):
        repairs.clear()
        if not isinstance(data, dict):
            raise SchemaError("the plan must be a JSON object")
        needs = needs_of(data)
        mapping = builder.resolve_all(needs)
        for entry in builder.log:
            if entry["how"] in ("failed", "skipped", "variant_failed", "figure_invalid"):
                repairs.append(f"'{entry['name']}': {entry['note']}")
        out = schemas.normalize_shots(apply_mapping(data, mapping), script, repairs)
        if not comedy.is_comedy(style):                  # comedy effects belong to the comedy style only
            comedy.strip(out["shots"]["shots"], repairs)
        if not direction.enabled(style, expressive):     # face, hand and light directions need comedy or expressive faces
            direction.strip(out["shots"]["shots"], repairs)
        errors = validate(out["shots"]["shots"], timing)
        if errors and state["asks"] < 2:
            raise SchemaError("; ".join(errors[:6]))
        if errors:
            repairs.extend(clamp(out["shots"]["shots"], timing))
        return out

    out = llm.call_json(cfg, SYSTEM, prompt, norm, max_tokens=min(8000, 1500 + 350 * len(script["lines"])), retries=1, ask_fn=counted)
    out["repairs"] = list(dict.fromkeys(repairs))
    out["assets"] = list(builder.log)
    return out


def _ai_ask(cfg, system, user, max_tokens):
    from core import ai
    return ai.ask(cfg, system, user, max_tokens)

