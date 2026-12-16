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

from core import props_plan
from core.agents import SCHEMA_VERSION, director, llm, offline, reviewer, schemas, script_writer, vocab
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
    if step == "shots":
        return brief, _hash(script["lines"], brief.get("use_ai", True))
    shots = read(project_dir, "shots.json")
    if shots is None:
        raise RuntimeError("No shots.json yet: run the 'shots' step first.")
    if step == "review":      # the review also depends on what the renderer can draw: a newly drawn prop must re-run it
        return brief, _hash(script["lines"], shots["shots"], _drawn_state(shots), brief.get("size"))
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


def run_step(project_dir, step, cfg=None, force=False, ask_fn=None):
    """Run one step. Returns {"step", "status": "done"|"cached", "source", "warnings": [...]}."""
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
        source, out, warnings = _do_shots(brief, script, cfg, ask_fn)
        _write(project_dir, "analysis.json", dict(out["analysis"], source=source))
        _write(project_dir, "shots.json", dict(out["shots"], source=source))
    else:
        rep = reviewer.review(read(project_dir, "script.json"), read(project_dir, "shots.json"), size=brief.get("size"))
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


def _do_shots(brief, script, cfg, ask_fn):
    if ask_fn or (brief["use_ai"] and llm.ai_available(cfg)):
        try:
            out = director.plan(cfg, script, ask_fn=ask_fn)
            return "ai", out, ["repaired: " + r for r in out.get("repairs", [])]
        except Exception as e:   # the offline planner keeps the pipeline alive whatever went wrong
            return "offline", offline.plan(script), [f"AI planning failed ({e}); the offline planner was used."]
    return "offline", offline.plan(script), []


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


def to_engine_scenes(script, shots_doc, mouth="audio"):
    """v2 plan -> the scene list core.engine.generate() understands (theme/pose/speaker per line).

    Today's renderer knows 3 themes, 3 poses and 3 speakers (the storybook cast), so richer data is mapped down.
    """
    by_shot = {}
    for sh in shots_doc["shots"]:
        for lid in sh["line_ids"]:
            by_shot[lid] = sh
    order = list(vocab.CAST)
    scenes = []
    for ln in script["lines"]:
        sh = by_shot.get(ln["id"])
        if sh is None:
            raise RuntimeError("The shot plan does not match the script any more (a line has no shot). "
                               "Run the 'shots' step again.")
        scene = {"text": ln["text"], "theme": vocab.to_engine_theme(sh["time"], sh["weather"]),
                 **({"role": ln["role"]} if ln.get("role") else {}),
                 "pose": vocab.to_engine_pose(sh["emotion"]), "speaker": order.index(ln["speaker"]),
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
        drawn = [p for p in sh.get("props") or [] if prop_art.has_art(props_plan.prop_id(p))]
        if drawn:   # only props with a drawing change the picture; `prop_art` makes a redrawn prop count as a change
            scene["props"], scene["prop_art"] = drawn, prop_art.fingerprint(props_plan.ids(drawn))
        scenes.append(scene)
    return scenes


def plan_hash(script, shots_doc, mouth="audio"):
    """Fingerprint of everything that changes the picture or the words of a video (None if the plan cannot be rendered yet).
    A render whose fingerprint differs from the current plan is out of date."""
    try:
        return _hash(to_engine_scenes(script, shots_doc, mouth), script.get("title"), script.get("subtitle"))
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
    scenes = to_engine_scenes(script, shots, mouth)
    if not duration:
        duration = max(6.0, round(sum(len(sc["text"].split()) for sc in scenes) / 2.5, 1))
    out = os.path.abspath(out or os.path.join(project_dir, "out", "video.mp4"))
    size = (int(size[0]), int(size[1]))
    tts_cfg = tts_cfg or {}
    h = _hash(scenes, script.get("title"), script.get("subtitle"),
              [voice, float(duration), size, int(fps), look, bool(captions), music, float(music_vol), float(cap_scale),
               tts_cfg.get("model"), tts_cfg.get("speaker_voices", {}), tts_cfg.get("line_settings")]
              + ([tts_cfg.get("role_voices"), tts_cfg.get("narrator_voice"), tts_cfg.get("line_gap"), tts_cfg.get("natural_timing")]
                 if any(k in tts_cfg for k in ("role_voices", "narrator_voice", "line_gap", "natural_timing")) else []))
    last = fmt.get_step_status(project_dir, "render")
    if not force and last.get("hash") == h and last.get("out") == out and os.path.exists(out):
        return {"status": "cached", "output": out, "message": last.get("message", "")}
    from core import engine   # imported here: numpy/Pillow/ffmpeg are only needed for rendering, not for planning
    path, msg = engine.generate(
        script="", out=out, duration=float(duration), audio=None, voice=voice, theme="auto", size=size, fps=int(fps),
        title=script.get("title", ""), sub=script.get("subtitle", ""), captions=bool(captions), progress=progress,
        scenes=scenes, style={"look": look}, music=music, music_vol=float(music_vol), cap_scale=float(cap_scale),
        tts_cfg=tts_cfg, use_whisper=False)
    fmt.mark_step_done(project_dir, "render", h, "engine",
                       extra={"out": path, "message": msg, "plan": plan_hash(script, shots, mouth)})
    return {"status": "done", "output": path, "message": msg}
