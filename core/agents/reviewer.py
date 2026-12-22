"""Reviewer: deterministic checks on the finished plan (no AI call, so it is free, instant and always the same).

Besides the story checks it asks the renderer what it can really draw, so the person hears BEFORE rendering that a
hospital will look like the bazaar, or that a prop has no drawing yet. Given the video size it also measures the layout
(core/layout.py, the renderer's own numbers): a caption over a face or off the screen, characters standing on each
other or outside the picture, a prop hidden behind the cast. Every issue carries a `code` (stable, for the UI
and for other agents) and, where there is an obvious way out, a `fix` that is only ever offered, never applied.
"""
from core import comedy, direction, props_plan, voice_timing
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
PROP_OFF_FRAME = .50       # share of a placed prop that may lie outside the picture
TIME_MARGIN = .10          # seconds a prop's time may lie outside its shot
SAMPLES = 5                # moments of a shot at which placed props are measured (plus the times of their keyframes)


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
        from core import fx as fx_mod
        for f in sh.get("fx") or ():
            if f.get("type") != "label":
                continue
            where = fx_mod.place_label(f["text"], size, f.get("pos", "auto"), [w["head"] for w in people])
            box = fx_mod.label_box(f["text"], size, where)
            hit = [w["id"] for w in people if layout.area(w["head"]) and layout.overlap(box, w["head"]) / layout.area(w["head"]) > FACE_COVERED]
            if hit:
                add("warn", sh["id"], f"The label '{f['text']}' would cover the face of {names(hit)}. Pick another place (top, middle or bottom) or leave 'pos' out.",
                    "label_covers_face")
        boxes = [w["box"] for w in people]
        for prop in layout.prop_boxes(sh["props"], size):
            if boxes and layout.covered_fraction(prop["box"], boxes, size) > PROP_HIDDEN:
                add("warn", sh["id"], f"Prop '{prop['id']}' is mostly hidden behind the characters.", "prop_hidden")


def _figure_params(prop_id):
    return (default_registry().get(prop_id, "prop") or {}).get("params") or {}


def _sample_times(objs, window):
    """Seconds of a shot at which to look at its placed props: evenly spread over the shot, plus every keyframe inside it."""
    ts = set()
    if window and window[1] > window[0]:
        ts.update(window[0] + (window[1] - window[0]) * k / (SAMPLES - 1) for k in range(SAMPLES))
    for o in objs:
        ts.update(t for _, t in props_plan.times(o) if not window or window[0] <= t <= window[1])
    return sorted(round(t, 3) for t in ts)[:12] or [0.0]


def _placed_issues(add, lines, shots, windows, timing, size, cap_scale):
    """What measuring the placed props shows: one that leaves the picture, one hidden behind another, a caption over a figure's face."""
    from core import layout
    W, H = size
    for sh in shots:
        objs = props_plan.objects(sh["props"])
        if not objs:
            continue
        flagged = set()
        for t in _sample_times(objs, windows.get(sh["id"])):
            boxes = layout.placed_prop_boxes(sh["props"], t, size)
            for b in boxes:
                if layout.outside_fraction(b["box"], size) > PROP_OFF_FRAME and ("off", b["src"]) not in flagged:
                    flagged.add(("off", b["src"]))
                    add("warn", sh["id"], f"'{b['src']}' leaves the picture at about {t:g} s.", "prop_off_frame")
            for pid in {p["id"]: p for p in layout.prop_boxes(sh["props"], size)}.values():   # the back-row props are always behind
                if boxes and ("slot", pid["id"]) not in flagged and layout.covered_fraction(pid["box"], [b["box"] for b in boxes], size) > PROP_HIDDEN:
                    flagged.add(("slot", pid["id"]))
                    add("warn", sh["id"], f"'{pid['id']}' is hidden behind '{boxes[0]['src']}' at about {t:g} s.", "prop_hidden_by_prop")
            for b in boxes:
                front = [o["box"] for o in boxes if o is not b and props_plan.in_front(o, b)]
                hid = ("hid", b["src"])
                if front and hid not in flagged and layout.covered_fraction(b["box"], front, size) > PROP_HIDDEN:
                    flagged.add(hid)
                    cover = next(o["src"] for o in boxes if o is not b and props_plan.in_front(o, b))
                    add("warn", sh["id"], f"'{b['src']}' is hidden behind '{cover}' at about {t:g} s.", "prop_hidden_by_prop")
        by_time = voice_timing.by_line(timing)
        for lid in sh["line_ids"]:
            cap = layout.caption_box((lines.get(lid) or {}).get("text"), size, cap_scale)
            span = by_time.get(lid)
            if not cap or not span:
                continue
            for b in layout.placed_prop_boxes(sh["props"], (span[0] + span[1]) / 2, size):
                params = _figure_params(b["id"])
                if not params.get("base") or "back" in str(params.get("pose")).split("+"):
                    continue                                              # not a person, or seen from behind: no face to cover
                head = (b["box"][0], b["box"][1], b["box"][2], b["box"][1] + int((b["box"][3] - b["box"][1]) * layout.HEAD_PART))
                if layout.area(head) and layout.overlap(cap["box"], head) / layout.area(head) > FACE_COVERED and ("face", lid, b["src"]) not in flagged:
                    flagged.add(("face", lid, b["src"]))
                    add("warn", sh["id"], f"The caption of line {lid} covers the face of '{b['src']}'. Move the figure or split the line.",
                        "caption_covers_figure", {"action": "split_line", "line": lid})


def _motion_issues(add, shots, windows):
    """Checks that need no drawing: an empty shot, and times that fall outside the shot the prop is in."""
    for sh in shots:
        if not sh["props"] and not sh["cast_present"]:
            add("warn", sh["id"], "The shot is empty: no character and no prop.", "empty_shot")
        w = windows.get(sh["id"])
        for o in props_plan.objects(sh["props"]):
            for what, t in props_plan.times(o) if w else ():
                if t < w[0] - TIME_MARGIN or t > w[1] + TIME_MARGIN:
                    add("warn", sh["id"], f"'{o['id']}' has {what} s, but the shot is on screen from {w[0]:g} to {w[1]:g} s.",
                        "prop_time_outside")
                    break


MAX_EFFECTS_PER_SHOT = 4
MAX_BEATS_PER_SHOT = direction.MAX_BEATS_PER_SHOT
LONG_SHOT_SECONDS = 8


def _comedy_issues(add, shots, windows, style):
    """Sound and camera effects: each must start inside its shot (the render drops the others), a shot should not be crowded, and a
    comedy that has none at all, or one on every shot, is worth a second look."""
    for sh in shots:
        items = [("sound", c) for c in sh.get("sfx") or []] + [("effect", f) for f in sh.get("fx") or []]
        w = windows.get(sh["id"])
        for what, it in items:
            if w and not w[0] - 0.05 <= it["at"] <= w[1] + 0.05:
                add("warn", sh["id"], f"The {what} '{it.get('id') or it.get('type')}' is at {it['at']:g} s but the shot is on screen from "
                    f"{w[0]:g} to {w[1]:g} s: it will be left out.", "effect_outside_shot")
        if len(items) > MAX_EFFECTS_PER_SHOT:
            add("warn", sh["id"], f"{len(items)} sound and camera effects in one shot is crowded; keep the best {MAX_EFFECTS_PER_SHOT} or fewer.",
                "too_many_effects")
    if comedy.is_comedy(style) and shots:
        for sh in shots:
            w = windows.get(sh["id"])
            if w and w[1] - w[0] > LONG_SHOT_SECONDS:
                add("warn", sh["id"], f"This shot lasts about {w[1] - w[0]:.0f} s. A comedy usually cuts every 2 to 6 seconds; "
                    "consider splitting it (another angle, a cutaway, a close-up).", "comedy_long_shot")
        has = [bool(sh.get("sfx") or sh.get("fx") or any(props_plan.is_sign(p) for p in sh["props"])) for sh in shots]
        if not any(has):
            add("warn", "shots", "The style is comedy but no shot has a sound effect, a camera effect or a sign. "
                "Add a few on the punchlines (they are optional).", "comedy_no_gags")
        elif all(has) and len(shots) >= 4:
            add("warn", "shots", "Every shot has an effect, so none stands out. Keep them for the peak and the last punchline.", "comedy_effects_everywhere")


def _look_issues(add, shots, windows, drawn):
    """Camera, face, hand and light directions: the speaker must be there for a close-up, a beat must lie inside its shot, a shot should not
    be crowded with beats, and a still-picture character cannot change its face or hands."""
    static = set(vocab.CAST) - set(drawn["expressive"]) if drawn and drawn.get("expressive") is not None else set()
    for sh in shots:
        w = windows.get(sh["id"])
        cam = sh.get("camera") or {}
        if cam.get("shot") == "close" and not sh["cast_present"]:
            add("warn", sh["id"], "A close-up needs the speaker in the shot; nobody is listed, so it will aim at the middle of the picture.", "close_without_speaker")
        for key, label, what in (("expression", "face", "face"), ("gesture", "pose", "gesture")):
            beats = sh.get(key) or []
            for b in beats:
                if w and not w[0] - 0.05 <= b["at"] <= w[1] + 0.05:
                    add("warn", sh["id"], f"The {what} '{b[label]}' is at {b['at']:g} s but the shot is on screen from {w[0]:g} to {w[1]:g} s: "
                        "it will not be shown.", "beat_outside_shot")
            if len(beats) > MAX_BEATS_PER_SHOT:
                add("warn", sh["id"], f"{len(beats)} {what} changes in one shot is a lot; keep the best {MAX_BEATS_PER_SHOT} or fewer.", "too_many_beats")
            if beats and sh["speaker"] in static:
                add("warn", sh["id"], f"{sh['speaker']} is a still picture: its {what} cannot change, so this will not be shown. "
                    "Give the lines to a character drawn by code or remove it.", "static_character_beat")


def _cast_issues(add, lines):
    """A role is one character for the whole video: if the lines of one role are given to different characters, the viewer sees a new person."""
    who = {}
    for ln in lines.values():
        role, speaker = (ln.get("role") or "").strip().lower(), ln.get("speaker")
        if role and speaker:
            who.setdefault(role, {}).setdefault(speaker, ln["id"])
    for role, speakers in who.items():
        if len(speakers) > 1:
            add("warn", list(speakers.values())[1], f"The role '{role}' is played by {' and '.join(speakers)}: one role should keep one character in the whole video.", "role_changes_character")


def review(script, shots_doc, drawn=None, size=None, cap_scale=1.0, timing=None, style=None):
    """-> {"ok": bool, "issues": [{"level": "error|warn", "code", "where", "message", "fix"?}], "summary": {...}}
    `drawn` = what the renderer can draw ({"location": set, "prop": set}); asked of the renderer when not given.
    `size` = (width, height) of the video; when given, the layout checks run too (they need the renderer's geometry).
    `timing` = timing.json (core/voice_timing.py); when given, the times of moving props are checked against their shot too.
    `style` = the brief's style; "comedy" also checks the comedy effects (and asks for some when the plan has none)."""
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

    windows = voice_timing.shot_windows(shots, timing) if timing else {}
    _motion_issues(add, shots, windows)
    _comedy_issues(add, shots, windows, style)
    _look_issues(add, shots, windows, drawn)
    _cast_issues(add, lines)
    if size:
        try:
            _layout_issues(add, lines, shots, tuple(int(v) for v in size), cap_scale)
            _placed_issues(add, lines, shots, windows, timing, tuple(int(v) for v in size), cap_scale)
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
