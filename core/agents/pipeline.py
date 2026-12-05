"""Project folder + step runner. Every step reads/writes its own JSON file and is cached by an input hash.

my_video/
  brief.json     what the person asked for         (written by init_project)
  script.json    lines + speaker                   (step "script")
  analysis.json  cast, locations, mood             (step "shots")
  shots.json     the shot plan                     (step "shots")
  review.json    problems found                    (step "review")
  project.json   step status + input hashes

A step only re-runs when its inputs changed (or force=True), so editing shots.json by hand is never overwritten,
and editing script.json re-plans the shots but does not re-write the script.
"""
import hashlib
import json
import os
import time

from core import ai
from core.agents import SCHEMA_VERSION, director, llm, offline, reviewer, schemas, script_writer, vocab

STEPS = ("script", "shots", "review")
OUTPUTS = {"script": ("script.json",), "shots": ("analysis.json", "shots.json"), "review": ("review.json",)}


# ---------------------------------------------------------------- files
def _path(project_dir, name):
    return os.path.join(project_dir, name)


def read(project_dir, name, default=None):
    try:
        with open(_path(project_dir, name), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def _write(project_dir, name, obj):
    os.makedirs(project_dir, exist_ok=True)
    tmp = _path(project_dir, name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, _path(project_dir, name))   # a crash never leaves a half-written file


def _hash(*objs):
    return hashlib.sha1(json.dumps(objs, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- brief
def init_project(project_dir, topic="", script="", language="English (UK)", style="Storytelling",
                 minutes=1.0, notes="", use_ai=True):
    """Create/overwrite brief.json. Give `topic` (AI writes the script) or `script` (your own text)."""
    topic, script = str(topic or "").strip(), str(script or "").strip()
    if not topic and not script:
        raise ValueError("Give a topic or your own script.")
    minutes = float(minutes)
    if not 0.2 <= minutes <= 30:
        raise ValueError("Length must be between 0.2 and 30 minutes.")
    brief = {"schema_version": SCHEMA_VERSION, "topic": topic, "script": script, "language": str(language),
             "style": str(style), "minutes": minutes, "notes": str(notes or "").strip(), "use_ai": bool(use_ai)}
    _write(project_dir, "brief.json", brief)
    if read(project_dir, "project.json") is None:
        _write(project_dir, "project.json", {"schema_version": SCHEMA_VERSION, "steps": {}})
    return brief


# ---------------------------------------------------------------- steps
def _inputs(project_dir, step):
    brief = read(project_dir, "brief.json")
    if brief is None:
        raise RuntimeError("No brief.json: call init_project first.")
    if step == "script":
        return brief, _hash({k: brief[k] for k in ("topic", "script", "language", "style", "minutes", "notes")})
    script = read(project_dir, "script.json")
    if script is None:
        raise RuntimeError("No script.json yet: run the 'script' step first.")
    if step == "shots":
        return brief, _hash(script["lines"], brief.get("use_ai", True))
    shots = read(project_dir, "shots.json")
    if shots is None:
        raise RuntimeError("No shots.json yet: run the 'shots' step first.")
    return brief, _hash(script["lines"], shots["shots"])


def run_step(project_dir, step, cfg=None, force=False, ask_fn=None):
    """Run one step. Returns {"step", "status": "done"|"cached", "source", "warnings": [...]}."""
    if step not in STEPS:
        raise ValueError(f"Unknown step '{step}'. Steps: {', '.join(STEPS)}")
    brief, h = _inputs(project_dir, step)
    state = read(project_dir, "project.json", {"schema_version": SCHEMA_VERSION, "steps": {}})
    info = state["steps"].get(step, {})
    if (not force and info.get("hash") == h
            and all(os.path.exists(_path(project_dir, f)) for f in OUTPUTS[step])):
        return {"step": step, "status": "cached", "source": info.get("source", ""), "warnings": info.get("warnings", [])}

    warnings = []
    if step == "script":
        source, script = _do_script(brief, cfg, ask_fn)
        _write(project_dir, "script.json", script)
    elif step == "shots":
        script = read(project_dir, "script.json")
        source, out, warnings = _do_shots(brief, script, cfg, ask_fn)
        _write(project_dir, "analysis.json", dict(out["analysis"], source=source))
        _write(project_dir, "shots.json", dict(out["shots"], source=source))
    else:
        rep = reviewer.review(read(project_dir, "script.json"), read(project_dir, "shots.json"))
        _write(project_dir, "review.json", dict(rep, schema_version=SCHEMA_VERSION))
        source = "rules"
        warnings = [f"{i['where']}: {i['message']}" for i in rep["issues"]]
    state["steps"][step] = {"hash": h, "source": source, "warnings": warnings, "at": int(time.time())}
    _write(project_dir, "project.json", state)
    return {"step": step, "status": "done", "source": source, "warnings": warnings}


def _do_script(brief, cfg, ask_fn):
    if brief["script"]:
        return "user", script_writer.from_text(brief["script"], brief["language"])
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
            out = offline.plan(script)
            return "offline", out, [f"AI planning failed ({e}); the offline planner was used."]
    return "offline", offline.plan(script), []


def run_all(project_dir, cfg=None, force=False, ask_fn=None):
    """Script -> shots -> review. Returns {step: result}."""
    return {s: run_step(project_dir, s, cfg=cfg, force=force, ask_fn=ask_fn) for s in STEPS}


# ---------------------------------------------------------------- bridge to today's renderer
def to_engine_scenes(script, shots_doc):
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
        sh = by_shot[ln["id"]]
        scenes.append({"text": ln["text"], "theme": vocab.to_engine_theme(sh["time"], sh["weather"]),
                       "pose": vocab.to_engine_pose(sh["emotion"]), "speaker": order.index(ln["speaker"])})
    return scenes


# ---------------------------------------------------------------- render (the expensive step, run on request)
def render(project_dir, out=None, voice="silent", duration=None, size=(720, 1280), fps=30, look="storybook",
           captions=True, music=None, progress=None, tts_cfg=None, force=False):
    """script.json + shots.json -> MP4 through the existing engine. Cached: nothing is re-rendered if nothing changed.

    Returns {"status": "done"|"cached", "output": path, "message": str}. `duration` defaults to ~2.5 words/second.
    """
    script, shots = read(project_dir, "script.json"), read(project_dir, "shots.json")
    if script is None or shots is None:
        raise RuntimeError("Nothing to render yet: run the script and shots steps first.")
    scenes = to_engine_scenes(script, shots)
    if not duration:
        duration = max(6.0, round(sum(len(sc["text"].split()) for sc in scenes) / 2.5, 1))
    out = os.path.abspath(out or os.path.join(project_dir, "out", "video.mp4"))
    size = (int(size[0]), int(size[1]))
    h = _hash(scenes, script.get("title"), script.get("subtitle"), [voice, float(duration), size, int(fps), look, bool(captions), music])
    state = read(project_dir, "project.json", {"schema_version": SCHEMA_VERSION, "steps": {}})
    last = state.get("render", {})
    if not force and last.get("hash") == h and last.get("out") == out and os.path.exists(out):
        return {"status": "cached", "output": out, "message": last.get("message", "")}
    from core import engine   # imported here: numpy/Pillow/ffmpeg are only needed for rendering, not for planning
    path, msg = engine.generate(
        script="", out=out, duration=float(duration), audio=None, voice=voice, theme="auto", size=size, fps=int(fps),
        title=script.get("title", ""), sub=script.get("subtitle", ""), captions=bool(captions), progress=progress,
        scenes=scenes, style={"look": look}, music=music, tts_cfg=tts_cfg, use_whisper=False)
    state["render"] = {"hash": h, "out": path, "message": msg, "at": int(time.time())}
    _write(project_dir, "project.json", state)
    return {"status": "done", "output": path, "message": msg}
