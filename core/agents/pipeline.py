"""Step runner for a project folder (the layout and bookkeeping live in core/project/format.py).

  brief.json     what the person asked for         (init_project)
  script.json    lines + speaker                   (step "script")
  analysis.json  cast, locations, mood             (step "shots")
  shots.json     the shot plan                     (step "shots")
  review.json    problems found                    (step "review")
  out/video.mp4  the render                        (render(), on request)

A step only re-runs when its inputs changed (or force=True), so editing shots.json by hand is never overwritten,
and editing script.json re-plans the shots but does not re-write the script.
"""
import os

from core import props_plan, voice_timing
from core import camera as camera_mod, comedy, face as face_mod, set_dressing
from core.agents import SCHEMA_VERSION, asset_builder, director, director_v2, llm, offline, reviewer, schemas, script_writer, vocab
from core.assets import prop_art
from core.project import format as fmt

STEPS = ("script", "shots", "review")
OUTPUTS = {"script": ("script.json",), "shots": ("analysis.json", "shots.json"), "review": ("review.json",)}

read = fmt.read_json
_write = fmt.write_json
_hash = fmt.input_hash
_path = fmt._path


# ---------------------------------------------------------------- brief
def init_project(project_dir, topic="", script="", language="English (UK)", style="Storytelling",
                 minutes=1.0, notes="", use_ai=True):
    """Create/update brief.json. Give `topic` (AI writes the script) or `script` (your own text).
    An existing project keeps its step status, so only steps whose inputs changed will re-run."""
    return fmt.init_project(project_dir, topic=topic, script=script, language=language, style=style,
                            minutes=minutes, notes=notes, use_ai=use_ai)


# ---------------------------------------------------------------- steps
def _inputs(project_dir, step):
    brief = read(project_dir, "brief.json")
    if brief is None:
        raise RuntimeError("No brief.json: call init_project first.")
    if step == "script":
        mine = {k: brief[k] for k in ("topic", "script", "language", "style", "minutes", "notes")}
        roles = voice_roles(project_dir)    # a new role in the voice map changes how 'Role: text' lines are read
        return brief, (_hash(mine, roles) if roles else _hash(mine))
    script = read(project_dir, "script.json")
    if script is None:
        raise RuntimeError("No script.json yet: run the 'script' step first.")
    timing = timing_for(project_dir, script)          # exact line times, when they were made for THIS script
    when = [timing["inputs"]] if timing else []
    if step == "shots":
        return brief, _hash(script["lines"], brief.get("use_ai", True), *when, *(["comedy"] if comedy.is_comedy(brief.get("style")) else []),
                            *(["expressive"] if brief.get("faces") == "expressive" else []))
    shots = read(project_dir, "shots.json")
    if shots is None:
        raise RuntimeError("No shots.json yet: run the 'shots' step first.")
    if step == "review":      # the review also depends on what the renderer can draw: a newly drawn prop must re-run it
        return brief, _hash(script["lines"], shots["shots"], _drawn_state(shots), brief.get("size"), *when,
                            *(["comedy"] if comedy.is_comedy(brief.get("style")) else []))
    return brief, _hash(script["lines"], shots["shots"])


def _drawn_state(shots):
    """Which of the places and props this plan uses can be drawn right now (part of the review's cache key)."""
    try:
        from core.assets import drawn as drawn_mod
        d = drawn_mod.drawn()
    except Exception:
        return ""
    used_l = {s["location"] for s in shots["shots"]}
    used_p = {p for s in shots["shots"] for p in props_plan.ids(s.get("props"))}
    return sorted(used_l & d["location"]), sorted(used_p & d["prop"])


def _outputs_exist(project_dir, step):
    return all(os.path.exists(_path(project_dir, f)) for f in OUTPUTS[step])


def _done(project_dir, step, h, source, warnings=None):
    fmt.mark_step_done(project_dir, step, h, source, warnings)
    if step == "shots":   # the shots step also produces analysis.json
        fmt.mark_step_done(project_dir, "analysis", h, source, warnings)


def timing_for(project_dir, script):
    """timing.json when it belongs to this script (same lines with words), else None. With it the shots are planned by
    Director v2 against the exact seconds; without it the older planner is used."""
    try:
        doc = read(project_dir, "timing.json")
    except fmt.ProjectFileError:
        return None
    return doc if voice_timing.fits(doc, script) else None


def save_timing(project_dir, doc):
    _write(project_dir, "timing.json", doc)
    return doc


def run_step(project_dir, step, cfg=None, force=False, ask_fn=None, opts=None):
    """Run one step. Returns {"step", "status": "done"|"cached", "source", "warnings": [...]}.
    opts (all optional): {"draw_ask": the AI that draws new props and figures, "library_root": where new assets are saved}."""
    if step not in STEPS:
        raise ValueError(f"Unknown step '{step}'. Steps: {', '.join(STEPS)}")
    brief, h = _inputs(project_dir, step)
    info = fmt.get_step_status(project_dir, step)
    if not force and info.get("hash") == h and _outputs_exist(project_dir, step):
        return {"step": step, "status": "cached", "source": info.get("source", ""), "warnings": info.get("warnings", [])}

    warnings = []
    if step == "script":
        source, script = _do_script(brief, cfg, ask_fn, voice_roles(project_dir))
        _write(project_dir, "script.json", script)
    elif step == "shots":
        script = read(project_dir, "script.json")
        source, out, warnings = _do_shots(brief, script, cfg, ask_fn, timing_for(project_dir, script), project_dir, opts or {})
        _write(project_dir, "analysis.json", dict(out["analysis"], source=source, **({"assets": out["assets"]} if out.get("assets") else {})))
        _write(project_dir, "shots.json", dict(out["shots"], source=source))
    else:
        script = read(project_dir, "script.json")
        timing = timing_for(project_dir, script)
        extra = {"timing": timing} if timing else {}           # only when there are exact times, so plain projects review as before
        if comedy.is_comedy(brief.get("style")):
            extra["style"] = brief["style"]
        rep = reviewer.review(script, read(project_dir, "shots.json"), size=brief.get("size"), **extra)
        _write(project_dir, "review.json", dict(rep, schema_version=SCHEMA_VERSION))
        source = "rules"
        warnings = [f"{i['where']}: {i['message']}" for i in rep["issues"]]
    _done(project_dir, step, h, source, warnings)
    return {"step": step, "status": "done", "source": source, "warnings": warnings}


def voice_roles(project_dir):
    """Role names of the project's voice map (voices.json), sorted. Empty when the project has no voice map."""
    try:
        return sorted(((read(project_dir, "voices.json") or {}).get("voices") or {}).keys())
    except fmt.ProjectFileError:
        return []


def _do_script(brief, cfg, ask_fn, roles=()):
    if brief["script"]:
        return "user", script_writer.from_text(brief["script"], brief["language"], roles=roles)
    if not (ask_fn or (brief["use_ai"] and llm.ai_available(cfg))):
        raise RuntimeError("No AI is set up, so a script cannot be written from a topic. "
                           "Paste your own script, or add a key in Settings.")
    return "ai", script_writer.write(cfg, brief["topic"], brief["minutes"], brief["language"], brief["style"],
                                     brief["notes"], ask_fn=ask_fn)


def _plan_v2(cfg, script, timing, ask_fn, project_dir, opts, brief_style=None):
    """Director v2 for a script whose line times are known. New props and figures are built by an AI that draws (opts["draw_ask"],
    else the configured one) and saved in the library; what the library has is reused first."""
    from core import voice_library
    from core.assets import ai_props
    from core.assets.registry import LIBRARY_ROOT
    draw = opts.get("draw_ask") or (ai_props.props_ask_fn(cfg, 3000) if llm.ai_available(cfg) else None)
    builder = asset_builder.Builder(opts.get("library_root") or LIBRARY_ROOT, ask_fn=draw)
    voices = voice_library.role_voice_summary(read(project_dir, "voices.json"), voice_library.load()) if project_dir else []
    return director_v2.plan(cfg, script, timing, voices, ask_fn=ask_fn, builder=builder, style=brief_style, expressive=project_faces(project_dir))


def _do_shots(brief, script, cfg, ask_fn, timing=None, project_dir=None, opts=None):
    available = bool(ask_fn or (brief["use_ai"] and llm.ai_available(cfg)))
    if timing and available:
        try:
            out = _plan_v2(cfg, script, timing, ask_fn, project_dir, opts or {}, brief.get("style"))
            notes = ["repaired: " + r for r in out.get("repairs", [])]
            return "ai-v2", out, notes
        except Exception as e:   # whatever went wrong (rate limit, key, a plan that never became valid), the video still gets a plan
            return "offline", offline.plan(script), [f"The AI director could not plan the video ({str(e)[:160]}); the simple planner was used."]
    if timing and not available:
        return "offline", offline.plan(script), ["No AI is set up (or it is switched off), so the simple planner was used instead of the AI director."]
    if available:
        try:
            out = director.plan(cfg, script, ask_fn=ask_fn)
            return "ai", out, ["repaired: " + r for r in out.get("repairs", [])]
        except Exception as e:   # the offline planner keeps the pipeline alive whatever went wrong
            return "offline", offline.plan(script), [f"AI planning failed ({e}); the offline planner was used."]
    return "offline", offline.plan(script), []


def design(project_dir, cfg=None, ask_fn=None, timing=None, opts=None):
    """The one-click flow after the voices are made: script -> exact line times -> every shot designed (Director v2) -> review.
    `timing` = the timing document (voice_timing.from_voices when the voices were made, else None for an estimate from the text).
    A script that is not written yet is read from the brief first. If the AI is not available the simple planner makes the shots and
    `used_ai_director` is False with the reason in `warnings`. Returns {"timing", "shots", "review", "warnings", "assets", "used_ai_director"}."""
    run_step(project_dir, "script", cfg, ask_fn=ask_fn)
    script = read(project_dir, "script.json")
    save_timing(project_dir, timing if timing is not None else voice_timing.estimate(script))
    shots = run_step(project_dir, "shots", cfg, force=True, ask_fn=ask_fn, opts=opts)
    review = run_step(project_dir, "review", cfg, force=True)
    doc = read(project_dir, "timing.json")
    analysis = read(project_dir, "analysis.json") or {}
    return {"timing": {"source": doc["source"], "total": doc["total"], "lines": len(doc["lines"])},
            "shots": shots, "review": review, "used_ai_director": shots["source"] == "ai-v2",
            "warnings": list(dict.fromkeys(doc.get("warnings", []) + shots["warnings"] + review["warnings"])),
            "assets": analysis.get("assets", [])}


def run_all(project_dir, cfg=None, force=False, ask_fn=None):
    """Script -> shots -> review. Returns {step: result}."""
    return {s: run_step(project_dir, s, cfg=cfg, force=force, ask_fn=ask_fn) for s in STEPS}


# ---------------------------------------------------------------- status + hand edits (used by the UI)
def status(project_dir):
    """{step: {"state": missing|blocked|stale|fresh, "source", "warnings"}}.

    fresh = outputs exist and were made from the current inputs; stale = an input changed since (a person edited the
    script, the brief...); blocked = the step before it has not run; missing = never run.
    """
    out = {}
    for step in STEPS:
        info = fmt.get_step_status(project_dir, step)
        try:
            h = _inputs(project_dir, step)[1]
            if not _outputs_exist(project_dir, step):
                st = "missing"
            else:
                st = "fresh" if info.get("hash") == h else "stale"
        except RuntimeError:
            st = "blocked" if not _outputs_exist(project_dir, step) else "stale"
        out[step] = {"state": st, "source": info.get("source", ""), "warnings": info.get("warnings", [])}
    return out


def save_script(project_dir, data):
    """A person edited the script. Validated like AI output; the shots become 'stale' (re-planned on request)."""
    repairs = []
    old = read(project_dir, "script.json") or {}
    data = dict(data or {})
    for k in ("language", "title", "subtitle", "description", "hashtags"):
        data.setdefault(k, old.get(k, ""))
    script = schemas.normalize_script(data, repairs)
    _write(project_dir, "script.json", script)
    _done(project_dir, "script", _inputs(project_dir, "script")[1], "edited")
    return script, repairs


def save_shots(project_dir, data):
    """A person edited the shot plan. Validated against the script (unknown ids repaired, every line still covered)."""
    script = read(project_dir, "script.json")
    if script is None:
        raise RuntimeError("No script.json yet: run the 'script' step first.")
    repairs = []
    out = schemas.normalize_shots(data, script, repairs)
    _write(project_dir, "analysis.json", dict(out["analysis"], source="edited"))
    _write(project_dir, "shots.json", dict(out["shots"], source="edited"))
    _done(project_dir, "shots", _inputs(project_dir, "shots")[1], "edited")
    return out["shots"], repairs


# ---------------------------------------------------------------- assets (AssetPlanner)
def asset_plan(project_dir, can_build=False):
    """Plan what every place, character and prop of this project needs, keep it in assets.json (with the things the
    person asked for that the library may not have) and return it. Cheap and deterministic: safe to call any time."""
    from core.agents import asset_planner
    shots = read(project_dir, "shots.json")
    if shots is None:
        raise RuntimeError("No shots.json yet: run the 'shots' step first.")
    store = read(project_dir, "assets.json") or {}
    wanted = [w for w in store.get("wanted", []) if isinstance(w, dict) and w.get("name")]
    out = asset_planner.plan(shots, wanted, can_build=can_build)
    _write(project_dir, "assets.json", {"schema_version": SCHEMA_VERSION, "wanted": wanted, "plan": out})
    fmt.mark_step_done(project_dir, "assets", _hash(shots["shots"], wanted, _drawn_state(shots)), "rules",
                       [f"{e['label']}: {e.get('note') or e['status']}" for e in out["assets"] if e["status"] != "ready"])
    return out


def add_wanted(project_dir, name, shot_ids):
    """The person wants something in these shots (a name the library may not know)."""
    name = " ".join(str(name or "").split())[:40]
    if not name:
        raise ValueError("Say what you want, for example: glass showcase.")
    store = read(project_dir, "assets.json") or {}
    wanted = [w for w in store.get("wanted", []) if w.get("name", "").lower() != name.lower()]
    wanted.append({"name": name, "shots": [str(x) for x in shot_ids or []]})
    _write(project_dir, "assets.json", {"schema_version": SCHEMA_VERSION, "wanted": wanted, "plan": store.get("plan", {})})
    return wanted


def drop_wanted(project_dir, name):
    store = read(project_dir, "assets.json") or {}
    wanted = [w for w in store.get("wanted", []) if w.get("name", "").lower() != str(name).lower()]
    _write(project_dir, "assets.json", {"schema_version": SCHEMA_VERSION, "wanted": wanted, "plan": store.get("plan", {})})


def adopt_existing(project_dir, source="adopted"):
    """Mark script + shots as up to date with their current inputs.

    For files that were created outside the steps (a migrated .stk): without this they would look 'stale' and the
    first 'Run all' would overwrite them with a fresh plan.
    """
    for step in ("script", "shots"):
        _done(project_dir, step, _inputs(project_dir, step)[1], source)


def import_stk(stk_path, target_dir=None):
    """Legacy .stk file -> v2 project folder, with its script and shots kept exactly as converted. Returns the folder."""
    folder = fmt.migrate_stk_file(stk_path, target_dir)
    adopt_existing(folder, "migrated")
    return folder


# ---------------------------------------------------------------- bridge to today's renderer
def project_mouth(project_dir):
    """The project's default for how mouths move: "audio" (follow the voice, the default) or "still"."""
    try:
        return "still" if (read(project_dir, "brief.json") or {}).get("mouth") == "still" else "audio"
    except fmt.ProjectFileError:
        return "audio"


def project_sfx(project_dir):
    """(on, volume) for the project's sound effects: `sfx` (default on) and `sfx_vol` (0 to 1, default 0.7) of the brief."""
    from core import sfx
    try:
        b = read(project_dir, "brief.json") or {}
    except fmt.ProjectFileError:
        b = {}
    v = b.get("sfx_vol")
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1
    return b.get("sfx") is not False, float(v) if ok else sfx.DEFAULT_MIX


def project_loudness(project_dir):
    """The loudness target in LUFS when the brief asks for an even loudness (`loudness: true`), else None (the mix is left as it is)."""
    from core import engine
    try:
        return engine.LOUDNESS_DEFAULT if (read(project_dir, "brief.json") or {}).get("loudness") is True else None
    except fmt.ProjectFileError:
        return None


def project_faces(project_dir):
    """True when the brief asks for expressive faces (`faces: "expressive"`); the default is the faces the characters always had."""
    try:
        return (read(project_dir, "brief.json") or {}).get("faces") == "expressive"
    except fmt.ProjectFileError:
        return False


def project_set_lock(project_dir):
    """True when the brief keeps a room's furniture from shot to shot (`set_lock: true`); off by default, so older projects do not change."""
    try:
        return (read(project_dir, "brief.json") or {}).get("set_lock") is True
    except fmt.ProjectFileError:
        return False


def to_engine_scenes(script, shots_doc, mouth="audio", sfx=True, faces=False, set_lock=False):
    """v2 plan -> the scene list core.engine.generate() understands (theme/pose/speaker per line).

    Today's renderer knows 3 themes, 3 poses and 3 speakers (the storybook cast), so richer data is mapped down.
    """
    by_shot = {}
    for sh in shots_doc["shots"]:
        for lid in sh["line_ids"]:
            by_shot[lid] = sh
    order = list(vocab.CAST)
    scenes = []
    kept = ({id(sh): p for sh, p in zip(shots_doc["shots"], set_dressing.locked_slots(shots_doc["shots"]))}
            if set_lock else {})
    for ln in script["lines"]:
        sh = by_shot.get(ln["id"])
        if sh is None:
            raise RuntimeError("The shot plan does not match the script any more (a line has no shot). "
                               "Run the 'shots' step again.")
        scene = {"text": ln["text"], "theme": vocab.to_engine_theme(sh["time"], sh["weather"]),
                 **({"role": ln["role"]} if ln.get("role") else {}),
                 "pose": sh.get("pose") or vocab.to_engine_pose(sh["emotion"]), "speaker": order.index(ln["speaker"]),
                 "speaker_id": ln["speaker"],
                 "location": sh["location"], "time": sh["time"], "weather": sh["weather"]}
        cast_present = sh.get("cast_present") or []
        if sh.get("cast") == [] and not cast_present:
            scene["cast_present"] = []                     # no characters in this shot
        elif any(cid not in ("chacha", "gulu", "khala") for cid in cast_present):
            scene["cast_present"] = cast_present
        talk = sh.get("talk")                              # the shot's own choice wins over the project default
        if (mouth == "still") if talk is None else (not talk):
            scene["talk"] = False                          # only written when false: older plans stay exactly as they were
        if sfx and sh.get("sfx"):                          # only written when the shot has cues: older plans stay exactly as they were
            scene["sfx"], scene["shot"] = sh["sfx"], sh["id"]
        if sh.get("fx"):
            scene["fx"], scene["shot"] = sh["fx"], sh["id"]
        if faces or sh.get("expression"):                  # only written when asked for: older plans stay exactly as they were
            scene["face"] = face_mod.preset_for(sh.get("emotion"))
            if sh.get("expression"):
                scene["expression"], scene["shot"] = sh["expression"], sh["id"]
        if sh.get("light"):                                # only written when asked for
            scene["light"], scene["shot"] = sh["light"], sh["id"]
        if sh.get("gesture"):                              # only written when asked for
            scene["gesture"], scene["shot"] = sh["gesture"], sh["id"]
        if sh.get("transition_in") == "slide" and ln["id"] == sh["line_ids"][0]:
            scene["transition"] = "slide"                  # only the shot's first line, only when asked: older plans stay as they were
        if camera_mod.active(sh.get("camera")):          # medium and wide standing still are today's picture: nothing is written
            scene["camera"], scene["shot"] = dict(sh["camera"]), sh["id"]
        drawn = [p for p in kept.get(id(sh), sh.get("props")) or [] if props_plan.is_sign(p) or prop_art.has_art(props_plan.prop_id(p))]
        if drawn:   # only props with a drawing change the picture; `prop_art` makes a redrawn prop count as a change
            scene["props"], scene["prop_art"] = drawn, prop_art.fingerprint(props_plan.ids(drawn))
        scenes.append(scene)
    return scenes


def plan_hash(script, shots_doc, mouth="audio", sfx=True, faces=False, set_lock=False):
    """Fingerprint of everything that changes the picture or the words of a video (None if the plan cannot be rendered yet).
    A render whose fingerprint differs from the current plan is out of date."""
    try:
        return _hash(to_engine_scenes(script, shots_doc, mouth, sfx, faces, set_lock), script.get("title"), script.get("subtitle"))
    except (KeyError, ValueError, TypeError, RuntimeError):
        return None


# ---------------------------------------------------------------- render (the expensive step, run on request)
def render_info(project_dir):
    """The last render {"out", "message", ...} if its file still exists, else None."""
    info = fmt.get_step_status(project_dir, "render")
    return info if info.get("out") and os.path.exists(info["out"]) else None


def render(project_dir, out=None, voice="silent", duration=None, size=(720, 1280), fps=30, look="storybook",
           captions=True, music=None, progress=None, tts_cfg=None, force=False, music_vol=0.15, cap_scale=1.0):
    """script.json + shots.json -> MP4 through the existing engine. Cached: nothing is re-rendered if nothing changed.

    Returns {"status": "done"|"cached", "output": path, "message": str}. `duration` defaults to ~2.5 words/second.
    """
    script, shots = read(project_dir, "script.json"), read(project_dir, "shots.json")
    if script is None or shots is None:
        raise RuntimeError("Nothing to render yet: run the script and shots steps first.")
    mouth = project_mouth(project_dir)
    sfx_on, sfx_vol = project_sfx(project_dir)
    faces_on = project_faces(project_dir)
    loudness = project_loudness(project_dir)
    set_lock = project_set_lock(project_dir)
    scenes = to_engine_scenes(script, shots, mouth, sfx_on, faces_on, set_lock)
    has_sfx = any(sc.get("sfx") for sc in scenes)
    if not duration:
        duration = max(6.0, round(sum(len(sc["text"].split()) for sc in scenes) / 2.5, 1))
    out = os.path.abspath(out or os.path.join(project_dir, "out", "video.mp4"))
    size = (int(size[0]), int(size[1]))
    tts_cfg = tts_cfg or {}
    h = _hash(scenes, script.get("title"), script.get("subtitle"),
              [voice, float(duration), size, int(fps), look, bool(captions), music, float(music_vol), float(cap_scale),
               tts_cfg.get("model"), tts_cfg.get("speaker_voices", {}), tts_cfg.get("line_settings")]
              + ([tts_cfg.get("role_voices"), tts_cfg.get("narrator_voice"), tts_cfg.get("line_gap"), tts_cfg.get("natural_timing")]
                 if any(k in tts_cfg for k in ("role_voices", "narrator_voice", "line_gap", "natural_timing")) else [])
              + ([("sfx", sfx_vol)] if has_sfx else []) + ([("loudness", loudness)] if loudness is not None else []))
    last = fmt.get_step_status(project_dir, "render")
    if not force and last.get("hash") == h and last.get("out") == out and os.path.exists(out):
        return {"status": "cached", "output": out, "message": last.get("message", "")}
    from core import engine   # imported here: numpy/Pillow/ffmpeg are only needed for rendering, not for planning
    path, msg = engine.generate(
        script="", out=out, duration=float(duration), audio=None, voice=voice, theme="auto", size=size, fps=int(fps),
        title=script.get("title", ""), sub=script.get("subtitle", ""), captions=bool(captions), progress=progress,
        scenes=scenes, style={"look": look}, music=music, music_vol=float(music_vol), cap_scale=float(cap_scale),
        tts_cfg=tts_cfg, use_whisper=False, sfx_vol=sfx_vol, **({"loudness": loudness} if loudness is not None else {}))
    fmt.mark_step_done(project_dir, "render", h, "engine",
                       extra={"out": path, "message": msg, "plan": plan_hash(script, shots, mouth, sfx_on, faces_on, set_lock)})
    return {"status": "done", "output": path, "message": msg}
