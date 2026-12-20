"""Strict schemas: turn whatever the AI (or a person) wrote into valid script / shots data.

normalize_* never trusts its input: unknown ids are replaced by the closest valid one, missing
lines get a shot, and every repair is recorded in `repairs` so the UI/log can show it.
They raise SchemaError only when nothing usable is left (e.g. zero lines).
"""
import re

from core import face as face_mod, fx as fx_mod, gesture as gesture_mod, light as light_mod, props_plan, sfx as sfx_mod
from core.agents import SCHEMA_VERSION, vocab


class SchemaError(ValueError):
    pass


def _s(v, limit=None):
    out = str(v if v is not None else "").strip()
    return out[:limit] if limit else out


def hashtags(raw):
    tags = []
    for t in raw if isinstance(raw, list) else []:
        t = "#" + _s(t).lstrip("# ").replace(" ", "")
        if len(t) > 1 and t not in tags:
            tags.append(t)
    return tags[:15]


def normalize_script(data, repairs=None):
    """{"lines": [{"text", "speaker"}], title, subtitle, description, hashtags} -> script.json content."""
    repairs = repairs if repairs is not None else []
    if not isinstance(data, dict):
        raise SchemaError("script must be a JSON object")
    lines = []
    for raw in data.get("lines") or data.get("scenes") or []:   # accept "scenes" (old ai.py shape) too
        if isinstance(raw, str):
            raw = {"text": raw}
        if not isinstance(raw, dict):
            continue
        text = _s(raw.get("text"))
        if not text:
            continue
        spk_in = raw.get("speaker", vocab.DEFAULT_SPEAKER)
        if isinstance(spk_in, int):   # old numeric speakers: 0 narrator, 1 gulu, 2 khala
            spk_in = list(vocab.CAST)[spk_in] if 0 <= spk_in < len(vocab.CAST) else None
        spk = vocab.resolve("cast", spk_in)
        if spk is None:
            repairs.append(f"line {len(lines) + 1}: unknown speaker '{spk_in}' -> {vocab.DEFAULT_SPEAKER}")
            spk = vocab.DEFAULT_SPEAKER
        line = {"id": len(lines) + 1, "text": text, "speaker": spk}
        role = _s(raw.get("role"), 40)
        if role:                       # the role as typed ('Girl'): picks the voice from the project's voice map
            line["role"] = role
        lines.append(line)
    if not lines:
        raise SchemaError("script has no lines")
    return {"schema_version": SCHEMA_VERSION, "language": _s(data.get("language")),
            "title": _s(data.get("title"), 60), "subtitle": _s(data.get("subtitle"), 80), "lines": lines,
            "description": _s(data.get("description")), "hashtags": hashtags(data.get("hashtags"))}


def _pick(kind, value, fallback, repairs, label):
    got = vocab.resolve(kind, value)
    if got is None and _s(value):
        repairs.append(f"{label}: unknown {kind} '{_s(value)}' -> {fallback}")
    return got or fallback


def normalize_shots(data, script, repairs=None):
    """AI/offline shot plan + script -> {"analysis": ..., "shots": [...]} that covers every line exactly once.

    Rules enforced here (not left to the AI): the speaker of a shot always comes from the script, one shot never
    mixes speakers, lines stay in order, and a transition is only used when the location changes.
    """
    repairs = repairs if repairs is not None else []
    if not isinstance(data, dict):
        raise SchemaError("shot plan must be a JSON object")
    by_id = {ln["id"]: ln for ln in script["lines"]}

    cast_ids = []
    for c in data.get("cast") or []:
        raw = c.get("id") if isinstance(c, dict) else c
        cid = vocab.resolve("cast", raw)
        if cid is None:
            repairs.append(f"cast: unknown character '{_s(raw)}' dropped")
        elif cid not in cast_ids:
            cast_ids.append(cid)

    # 1. keep only real line ids, each line claimed once (first claim wins)
    claimed, raw_shots = set(), []
    for sh in data.get("shots") or []:
        if not isinstance(sh, dict):
            continue
        ids = []
        for x in sh.get("line_ids") or []:
            try:
                x = int(x)
            except (TypeError, ValueError):
                continue
            if x in by_id and x not in claimed:
                ids.append(x)
                claimed.add(x)
        if ids:
            raw_shots.append((sorted(ids), sh))

    # 2. lines nobody claimed still need a shot: reuse the settings of the closest earlier shot
    for lid in by_id:
        if lid not in claimed:
            repairs.append(f"line {lid}: had no shot, added one")
            near = [s for s in raw_shots if s[0][0] < lid]
            raw_shots.append(([lid], dict(near[-1][1] if near else (raw_shots[0][1] if raw_shots else {}))))
    raw_shots.sort(key=lambda s: s[0][0])

    # 3. one shot never mixes speakers or skips over a line: split into contiguous same-speaker runs
    pieces = []
    for ids, sh in raw_shots:
        run = [ids[0]]
        for x in ids[1:]:
            same = by_id[x]["speaker"] == by_id[run[-1]]["speaker"] and x == run[-1] + 1
            if same:
                run.append(x)
            else:
                pieces.append((run, sh))
                run = [x]
        pieces.append((run, sh))

    shots, prev = [], {"location": vocab.DEFAULT_LOCATION, "time": "day", "weather": "clear"}
    for n, (ids, sh) in enumerate(pieces, 1):
        label = f"shot s{n:02d}"
        speaker = by_id[ids[0]]["speaker"]
        loc = _pick("location", sh.get("location"), prev["location"], repairs, label)
        tm = _pick("time", sh.get("time"), prev["time"], repairs, label)
        wx = _pick("weather", sh.get("weather"), prev["weather"], repairs, label)
        emo = vocab.resolve("emotion", sh.get("emotion")) or "neutral"
        # `cast` (the Director's name for it) = [] means NOBODY is on screen (voice-over over a picture of the place).
        # The older `cast_present` keeps its meaning: whatever it holds, the speaker is added. A stored no-cast shot has
        # cast_present [] and cast [], so it survives being normalised again; a non-empty cast_present (an edit) wins over it.
        new_cast = sh.get("cast") if isinstance(sh.get("cast"), list) else None
        old_cast = sh.get("cast_present") if isinstance(sh.get("cast_present"), list) else []
        nobody = new_cast is not None and not new_cast and not old_cast
        present = []
        for c in ([] if nobody else (new_cast or old_cast)):
            cid = vocab.resolve("cast", c)
            if cid and cid not in present:
                present.append(cid)
        if not nobody and speaker not in present:
            present.insert(0, speaker)
        talk = sh.get("talk")
        if isinstance(talk, str):
            talk = {"true": True, "yes": True, "false": False, "no": False}.get(talk.strip().lower(), talk)
        if talk is not None and not isinstance(talk, bool):
            repairs.append(f"{label}: 'talk' must be true or false; ignored")
            talk = None
        cues = sfx_mod.clean_cues(sh.get("sfx"), repairs, label)
        effects = fx_mod.clean(sh.get("fx"), repairs, label)
        beats = face_mod.clean(sh.get("expression"), repairs, label)
        moves = gesture_mod.clean(sh.get("gesture"), repairs, label)
        lit = light_mod.clean(sh.get("light"), repairs, label)
        pose = sh.get("pose")
        if pose is not None and pose not in vocab.ENGINE_POSES:
            repairs.append(f"{label}: 'pose' must be one of {', '.join(vocab.ENGINE_POSES)}; ignored")
            pose = None
        why = _s(sh.get("why"), 140)
        if len(present) > 3:
            repairs.append(f"{label}: at most three characters can appear; extra characters dropped")
            present = present[:3]
        props, moving = [], []          # plain ids stand in the back row; objects place and move a prop freely (core/props_plan.py)
        for p in sh.get("props") or []:
            if isinstance(p, dict):
                o = props_plan.clean_object(p, lambda v: vocab.resolve("prop", v), repairs, label)
                if o:
                    moving.append(o)
                continue
            pid = vocab.resolve("prop", p)
            if pid is None:
                repairs.append(f"{label}: unknown prop '{_s(p)}' dropped")
            elif pid not in props:
                props.append(pid)
        if len(props) > vocab.MAX_PROPS_PER_SHOT:
            repairs.append(f"{label}: too many props, kept {vocab.MAX_PROPS_PER_SHOT}")
            props = props[:vocab.MAX_PROPS_PER_SHOT]
        if len(moving) > props_plan.MAX_OBJECT_PROPS:
            repairs.append(f"{label}: too many placed props, kept {props_plan.MAX_OBJECT_PROPS}")
            moving = moving[:props_plan.MAX_OBJECT_PROPS]
        props += moving
        cam = sh.get("camera") if isinstance(sh.get("camera"), dict) else {}
        camera = {"shot": cam.get("shot") if cam.get("shot") in vocab.CAMERA_SHOTS else "medium",
                  "move": cam.get("move") if cam.get("move") in vocab.CAMERA_MOVES else "none"}
        changed = bool(shots) and loc != prev["location"]
        tr = sh.get("transition_in") if sh.get("transition_in") in vocab.TRANSITIONS else "fade"
        transition = tr if changed else "cut"
        shots.append({"id": f"s{n:02d}", "line_ids": ids, "location": loc, "time": tm, "weather": wx,
                      "cast_present": present, "speaker": speaker, "emotion": emo, "props": props,
                      "camera": camera, "transition_in": transition,
                      **({"cast": []} if nobody else {}), **({} if talk is None else {"talk": talk}),
                      **({} if pose is None else {"pose": pose}), **({"sfx": cues} if cues else {}), **({"fx": effects} if effects else {}), **({"expression": beats} if beats else {}), **({"gesture": moves} if moves else {}), **({"light": lit} if lit else {}),
                      **({"why": why} if why else {})})
        prev = {"location": loc, "time": tm, "weather": wx}
        for c in present:
            if c not in cast_ids:
                cast_ids.append(c)

    if not shots:
        raise SchemaError("shot plan has no shots")
    roles = {c.get("id"): _s(c.get("role"), 60) for c in data.get("cast") or [] if isinstance(c, dict)}
    analysis = {"schema_version": SCHEMA_VERSION,
                "cast": [{"id": c, "role": roles.get(c) or ("narrator" if c == vocab.DEFAULT_SPEAKER else "")} for c in cast_ids],
                "locations": list(dict.fromkeys(s["location"] for s in shots)),
                "mood": _s(data.get("mood"), 80)}
    return {"analysis": analysis, "shots": {"schema_version": SCHEMA_VERSION, "shots": shots}}


# ---- plain-text script input (user's own script, no AI needed) -----------------------------------------------------
_SENT = re.compile(r"(?:(?<=[!?؟۔])|(?<=[^.]\.))\s+")   # a sentence end; "..." is a pause inside a line, not an end
_PREFIX = re.compile(r"^\s*([^\W\d_][\w .'\u0600-\u06ff-]{0,30}?)\s*[:：]\s*(.+)$")


def parse_script_text(text, language="", title="", roles=()):
    """A person's own script -> script dict. 'Gulu: kya hua?' sets the speaker (only for known characters).
    `roles` = extra role names that have a voice in the project ('Girl', 'Maa'): 'Girl: hello' is then a line of the
    role 'Girl' (spoken by its own voice) instead of the words 'Girl: hello'. A line with no role uses the narrator."""
    known = {vocab_norm(r): str(r) for r in roles or () if vocab_norm(r)}
    lines = []
    for chunk in str(text or "").splitlines():
        chunk = chunk.strip()
        if not chunk:
            continue
        speaker, role = vocab.DEFAULT_SPEAKER, ""
        m = _PREFIX.match(chunk)
        if m and vocab.resolve("cast", m.group(1)) and _norm_exact(m.group(1)):
            speaker, chunk = vocab.resolve("cast", m.group(1)), m.group(2).strip()
            role = m.group(1).strip() if vocab_norm(m.group(1)) in known else ""
        elif m and vocab_norm(m.group(1)) in known:
            role, chunk = known[vocab_norm(m.group(1))], m.group(2).strip()
            speaker = vocab.resolve("cast", role) or vocab.DEFAULT_SPEAKER
        for sent in _SENT.split(chunk):
            sent = sent.strip()
            if sent:
                lines.append({"text": sent, "speaker": speaker, **({"role": role} if role else {})})
    return normalize_script({"lines": lines, "language": language, "title": title})


def vocab_norm(name):
    """Same matching as voice_lines.norm_role: case, spacing and end punctuation do not matter."""
    from core import voice_lines
    return voice_lines.norm_role(name)


def _norm_exact(name):
    """True when the prefix is really a character name/alias (rejects fuzzy matches like 'Note' -> 'gulu')."""
    n = vocab._norm(name)
    return any(n == a or n == cid for cid, al in vocab.CAST.items() for a in al + [cid])   # exact only, no fuzzy
