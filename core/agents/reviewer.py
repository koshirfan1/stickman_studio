"""Reviewer: deterministic checks on the finished plan (no AI call, so it is free, instant and always the same).

Besides the story checks it asks the renderer what it can really draw, so the person hears BEFORE rendering that a
hospital will look like the bazaar, or that a prop has no drawing yet. Given the video size it also measures the layout
(core/layout.py, the renderer's own numbers): a caption over a face or off the screen, characters standing on each
other or outside the picture, a prop hidden behind the cast. Every issue carries a `code` (stable, for the UI
and for other agents) and, where there is an obvious way out, a `fix` that is only ever offered, never applied.
"""
from core import props_plan
from core.agents import vocab
from core.assets.manifest import EMOTIONS, TIMES, WEATHERS
from core.assets.registry import default_registry

MAX_WORDS_PER_LINE = 22
MAX_CAPTION_CHARS = 140
FACE_COVERED = .10         # share of a face a caption may cover before it is reported
CHARACTERS_OVERLAP = .50   # share of the smaller character that lies under the other one
OFF_SCREEN = .05           # share of a character / caption that may stick out of the picture
PROP_HIDDEN = .70          # share of a prop that may lie behind the characters
STUCK_SHOTS = 10           # this many shots in a row in the same place and at the same time of day


def _tags(kind, ident):
    return set((default_registry().get(ident, kind) or {}).get("tags") or [])


def nearest_drawn_location(location, drawn_locations):
    """The drawn location whose library tags overlap most with this one (None when nothing is similar)."""
    mine = _tags("location", location)
    best, score = None, 0
    for cand in sorted(drawn_locations):
        s = len(mine & _tags("location", cand))
        if s > score:
            best, score = cand, s
    return best


def _no_cast(sh):
    """True for a shot the plan made on purpose with nobody on screen (a voice-over over the place and its props)."""
    return sh.get("cast") == [] and not sh.get("cast_present")


def _layout_issues(add, lines, shots, size, cap_scale):
    from core import layout
    W, H = size
    for sh in shots:
        people = [] if _no_cast(sh) else layout.character_boxes(sh["cast_present"], sh["speaker"], size)
        names = lambda ids: " and ".join(ids)      # noqa: E731
        for who in people:
            if layout.outside_fraction(who["box"], size) > OFF_SCREEN:
                add("warn", sh["id"], f"{who['id']} is partly outside the picture.", "character_off_screen")
        for i, a in enumerate(people):
            for b in people[i + 1:]:
                small = min(layout.area(a["box"]), layout.area(b["box"]))
                if small and layout.overlap(a["box"], b["box"]) / small > CHARACTERS_OVERLAP:
                    add("warn", sh["id"], f"{names([a['id'], b['id']])} stand on top of each other.", "characters_overlap",
                        {"action": "fewer_characters", "shots": [sh["id"]]})
        for lid in sh["line_ids"]:
            cap = layout.caption_box((lines.get(lid) or {}).get("text"), size, cap_scale)
            if not cap:
                continue
            x0, y0, x1, y1 = cap["box"]
            covered = [w["id"] for w in people if layout.area(w["head"]) and layout.overlap(cap["box"], w["head"]) / layout.area(w["head"]) > FACE_COVERED]
            if y1 > H * (1 + OFF_SCREEN) or y0 < -H * OFF_SCREEN:
                add("warn", sh["id"], f"The caption of line {lid} wraps to {cap['lines']} lines and runs off the picture. Split the line.",
                    "caption_off_screen", {"action": "split_line", "line": lid})
            elif covered:
                add("warn", sh["id"], f"The caption of line {lid} ({cap['lines']} lines) reaches the head of {names(covered)}. Shorten or split the line.",
                    "caption_covers_face", {"action": "split_line", "line": lid})
        boxes = [w["box"] for w in people]
        for prop in layout.prop_boxes(sh["props"], size):
            if boxes and layout.covered_fraction(prop["box"], boxes, size) > PROP_HIDDEN:
                add("warn", sh["id"], f"Prop '{prop['id']}' is mostly hidden behind the characters.", "prop_hidden")


def review(script, shots_doc, drawn=None, size=None, cap_scale=1.0):
    """-> {"ok": bool, "issues": [{"level": "error|warn", "code", "where", "message", "fix"?}], "summary": {...}}
    `drawn` = what the renderer can draw ({"location": set, "prop": set}); asked of the renderer when not given.
    `size` = (width, height) of the video; when given, the layout checks run too (they need the renderer's geometry)."""
    if drawn is None:
        try:
            from core.assets import drawn as drawn_mod
            drawn = drawn_mod.drawn()
        except Exception:                       # no renderer available: skip the "can it be drawn" checks
            drawn = None
    issues = []

    def add(level, where, msg, code="", fix=None):
        row = {"level": level, "where": where, "message": msg, "code": code}
        if fix:
            row["fix"] = fix
        issues.append(row)

    shots = shots_doc.get("shots", [])
    lines = {ln["id"]: ln for ln in script.get("lines", [])}
    if not lines:
        add("error", "script", "The script has no lines.")
    if not shots:
        add("error", "shots", "There are no shots.")

    seen = []
    for sh in shots:
        seen.extend(sh["line_ids"])
        if sh["speaker"] not in sh["cast_present"] and not _no_cast(sh):
            add("error", sh["id"], "The speaker is not in the shot.")
        if sh["location"] not in vocab.LOCATIONS:
            add("error", sh["id"], f"Unknown location '{sh['location']}'.")
        if len(props_plan.plain(sh["props"])) > vocab.MAX_PROPS_PER_SHOT or len(props_plan.objects(sh["props"])) > props_plan.MAX_OBJECT_PROPS:
            add("warn", sh["id"], "Too many props in one shot.")
        if len(sh["cast_present"]) > 3:
            add("warn", sh["id"], "More characters than fit on screen.")
    for sh in shots:
        for c in sh["cast_present"]:
            if c not in vocab.CAST:
                add("error", sh["id"], f"Unknown character '{c}'.", "unknown_cast")
        for p in props_plan.ids(sh["props"]):
            if p not in vocab.PROPS:
                add("warn", sh["id"], f"Unknown prop '{p}'; it will not be shown.", "unknown_prop")
        if len(set(props_plan.plain(sh["props"]))) != len(props_plan.plain(sh["props"])):
            add("warn", sh["id"], "The same prop is listed twice in one shot.", "duplicate_prop")
        for field, allowed in (("time", TIMES), ("weather", WEATHERS), ("emotion", EMOTIONS)):
            if sh.get(field) not in allowed:
                add("warn", sh["id"], f"Unknown {field} '{sh.get(field)}'.", "bad_value")

    unpainted, undrawn = {}, {}
    if drawn is not None:
        for sh in shots:
            if sh["location"] in vocab.LOCATIONS and sh["location"] not in drawn["location"]:
                unpainted.setdefault(sh["location"], []).append(sh["id"])
            for p in props_plan.ids(sh["props"]):
                if p in vocab.PROPS and p not in drawn["prop"]:
                    undrawn.setdefault(p, []).append(sh["id"])
        for loc, where in unpainted.items():
            near = nearest_drawn_location(loc, drawn["location"])
            add("warn", ", ".join(where), f"'{loc}' has no painting yet: it will look like the bazaar."
                + (f" '{near}' is the closest place that is painted." if near else ""), "no_painter",
                {"action": "use_location", "from": loc, "to": near, "shots": where} if near else None)
        for prop, where in undrawn.items():
            add("warn", ", ".join(where), f"Prop '{prop}' has no drawing yet: it will not appear in the video.", "no_prop_art",
                {"action": "draw_prop", "prop": prop, "shots": where})

    missing = [i for i in lines if i not in seen]
    if missing:
        add("error", "shots", f"Lines without a shot: {missing}")
    if len(seen) != len(set(seen)):
        add("error", "shots", "A line appears in more than one shot.")
    if seen != sorted(seen):
        add("error", "shots", "Shots are out of order.")

    for ln in lines.values():
        words = len(ln["text"].split())
        if words > MAX_WORDS_PER_LINE or len(ln["text"]) > MAX_CAPTION_CHARS:
            add("warn", f"line {ln['id']}", f"Long caption ({words} words); it may not fit the screen. Consider splitting it.")

    if size:
        try:
            _layout_issues(add, lines, shots, tuple(int(v) for v in size), cap_scale)
        except Exception:                       # the layout checks are a bonus: never let them stop the review
            pass
    run = best = 0
    for a, b in zip([None] + shots, shots):
        run = run + 1 if a is not None and (a["location"], a["time"]) == (b["location"], b["time"]) else 1
        best = max(best, run)
    if best >= STUCK_SHOTS:
        add("warn", "shots", f"{best} shots in a row stay in the same place at the same time of day; "
            "a change of place or time would keep the story moving.", "stuck_place")

    jumps = sum(1 for a, b in zip(shots, shots[1:]) if a["location"] != b["location"])
    if len(shots) >= 4 and jumps > len(shots) // 2:
        add("warn", "shots", f"The location changes {jumps} times in {len(shots)} shots; it may feel jumpy.")
    if len(shots) >= 6 and len({s["location"] for s in shots}) == 1 and len({s["time"] for s in shots}) == 1 \
            and not any(s["props"] for s in shots):
        add("warn", "shots", "Every shot looks the same (one place, one time, no props).")
    return {"ok": not any(i["level"] == "error" for i in issues), "issues": issues,
            "summary": {"shots": len(shots), "unpainted_locations": sorted(unpainted), "undrawn_props": sorted(undrawn)}}
