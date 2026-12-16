"""Stickman Studio v2 - Project format, migration, and cache bookkeeping.

THE one place that knows the project folder layout. The agents' step runner (core/agents/pipeline.py) is built on this.

  my_video/
    project.json   schema_version, mode, per-step {hash, source, warnings, at, ...}
    brief.json  script.json  analysis.json  shots.json  assets.json
    voices.json   (optional: which ElevenLabs voice speaks which role; an input, so it never makes a step stale)
    audio/  cache/  out/

Rules:
  - every JSON write is atomic (tmp file + replace), so a crash never leaves a half-written file
  - a file that exists but is not valid JSON raises ProjectFileError (it is never silently treated as 'missing',
    because people hand-edit these files and a typo must say so)
  - init_project NEVER throws away step status: re-saving the brief keeps the cache, so only changed steps re-run
"""
import hashlib
import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from core.assets.manifest import DEFAULT_LOCATION, DEFAULT_SPEAKER
from core.assets.registry import default_registry

SCHEMA_VERSION = 2

STEPS = ("brief", "script", "analysis", "shots", "assets", "audio", "render", "export")

OUTPUTS = {
    "brief": ("brief.json",),
    "script": ("script.json",),
    "analysis": ("analysis.json",),
    "shots": ("shots.json",),
    "assets": ("assets.json",),
    "audio": ("audio/",),
    "render": ("out/",),
    "export": ("out/",),
}


class ProjectFileError(ValueError):
    """A project file exists but cannot be read."""


# ---------------------------------------------------------------------------
# Paths, hashing, atomic read / write
# ---------------------------------------------------------------------------
def _path(project_dir: str, name: str) -> str:
    return os.path.join(project_dir, name)


def input_hash(*objs: Any) -> str:
    """Stable short hash of a step's inputs, used for cache invalidation."""
    payload = json.dumps(objs, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha1(payload).hexdigest()[:16]


_hash = input_hash   # old name


def read_json(project_dir: str, name: str, default: Any = None) -> Any:
    """Read a JSON file from the project folder. Missing -> default. Present but broken -> ProjectFileError."""
    try:
        with open(_path(project_dir, name), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as e:
        raise ProjectFileError(f"{name} is not valid JSON ({e}). Fix the file or delete it.") from e
    except OSError as e:
        raise ProjectFileError(f"{name} could not be read ({e}).") from e


def write_json(project_dir: str, name: str, obj: Any) -> None:
    """Atomically write a JSON file (tmp + replace, so a crash is safe)."""
    os.makedirs(project_dir, exist_ok=True)
    tmp = _path(project_dir, name) + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, _path(project_dir, name))
    except BaseException:   # the old file stays untouched and no half-written .tmp is left behind
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _new_state(mode: str = "step") -> Dict[str, Any]:
    now = int(time.time())
    return {"schema_version": SCHEMA_VERSION, "mode": mode, "steps": {}, "current_step": "brief",
            "created_at": now, "updated_at": now}


# ---------------------------------------------------------------------------
# Project state
# ---------------------------------------------------------------------------
def init_project(
    project_dir: str,
    *,
    topic: str = "",
    script: str = "",
    language: str = "English (UK)",
    style: str = "Storytelling",
    minutes: float = 1.0,
    notes: str = "",
    use_ai: bool = True,
    mode: Optional[str] = None,
    size: Tuple[int, int] = (720, 1280),
    platform: str = "shorts",
) -> Dict[str, Any]:
    """Create or update brief.json (and project.json if the project is new). Returns the brief.

    Give `topic` (AI writes the script) or `script` (your own text). An existing project keeps its step status.
    """
    topic, script_text = str(topic or "").strip(), str(script or "").strip()
    if not topic and not script_text:
        raise ValueError("Give a topic or your own script.")
    minutes = float(minutes)
    if not 0.2 <= minutes <= 30:
        raise ValueError("Length must be between 0.2 and 30 minutes.")
    if mode not in (None, "step", "auto"):
        raise ValueError("mode must be 'step' or 'auto'.")

    try:
        old_brief = read_json(project_dir, "brief.json")
    except ProjectFileError:
        old_brief = None   # a broken brief is about to be replaced anyway
    brief = {
        "schema_version": SCHEMA_VERSION, "topic": topic, "script": script_text, "language": str(language),
        "style": str(style), "minutes": minutes, "notes": str(notes or "").strip(), "use_ai": bool(use_ai),
        "mode": mode or (old_brief or {}).get("mode", "step"), "size": list(size), "platform": platform,
        "created_at": (old_brief or {}).get("created_at") or int(time.time()),
    }
    write_json(project_dir, "brief.json", brief)

    try:
        state = load_project(project_dir) if os.path.exists(_path(project_dir, "project.json")) else _new_state(brief["mode"])
    except ProjectFileError:
        state = _new_state(brief["mode"])
    if mode:
        state["mode"] = mode
    save_project_state(project_dir, state)
    for sub in ("audio", "cache", "out"):
        os.makedirs(os.path.join(project_dir, sub), exist_ok=True)
    return brief


def load_project(project_dir: str) -> Dict[str, Any]:
    """project.json state (an older schema is upgraded in memory). A project without one starts empty."""
    state = read_json(project_dir, "project.json")
    if state is None:
        return _new_state()
    if state.get("schema_version") != SCHEMA_VERSION:
        state = _migrate_project(state)
    return state


def save_project_state(project_dir: str, state: Dict[str, Any]) -> None:
    state["updated_at"] = int(time.time())
    write_json(project_dir, "project.json", state)


def step_is_cached(project_dir: str, step: str, input_hash_value: str) -> bool:
    """True if the step's outputs exist and were made from exactly these inputs."""
    info = load_project(project_dir).get("steps", {}).get(step, {})
    if info.get("hash") != input_hash_value:
        return False
    return all(os.path.exists(_path(project_dir, f)) for f in OUTPUTS.get(step, ()))


def mark_step_done(project_dir: str, step: str, hash_value: str, source: str = "",
                   warnings: Optional[List[str]] = None, extra: Optional[Dict[str, Any]] = None) -> None:
    """Record that a step finished. `extra` adds step-specific facts (e.g. the render's output path)."""
    state = load_project(project_dir)
    info = {"hash": hash_value, "source": source, "warnings": warnings or [], "at": int(time.time())}
    info.update(extra or {})
    state.setdefault("steps", {})[step] = info
    if step in STEPS and STEPS.index(step) + 1 < len(STEPS):
        state["current_step"] = STEPS[STEPS.index(step) + 1]
    save_project_state(project_dir, state)


def get_step_status(project_dir: str, step: str) -> Dict[str, Any]:
    return load_project(project_dir).get("steps", {}).get(step, {"status": "not_started"})


def _migrate_project(state: Dict[str, Any]) -> Dict[str, Any]:
    """Upgrade an older project.json: keeps step hashes (so nothing re-runs for no reason)."""
    steps = dict(state.get("steps", {}))
    legacy_render = state.get("render")   # schema 1 kept the render result at the top level
    if isinstance(legacy_render, dict) and "render" not in steps:
        steps["render"] = {"hash": legacy_render.get("hash", ""), "source": "engine", "warnings": [],
                           "at": legacy_render.get("at", 0), "out": legacy_render.get("out", ""),
                           "message": legacy_render.get("message", "")}
    return {"schema_version": SCHEMA_VERSION, "mode": state.get("mode", "step"), "steps": steps,
            "current_step": state.get("current_step", "brief"),
            "created_at": state.get("created_at", int(time.time())), "updated_at": int(time.time()),
            "_migrated_from": state.get("schema_version", "unknown")}


# ---------------------------------------------------------------------------
# Legacy .stk migration
# ---------------------------------------------------------------------------
# What the old app saved (electron/renderer/app.js collectProject): scenes[{text, theme, pose, speaker 0/1/2}],
# title, sub, topic, description, hashtags, and opts{lang, style, dur, custom, size "WxH", voice, look, ...}.
_LEGACY_THEME = {"rain": ("evening", "rain"), "night": ("night", "clear"), "day": ("day", "clear")}
_LEGACY_POSE = {"excited": "happy", "question": "thinking"}


def _legacy_size(value: Any) -> List[int]:
    m = re.match(r"^\s*(\d{2,5})\s*[x\u00d7]\s*(\d{2,5})\s*$", str(value or ""))
    return [int(m.group(1)), int(m.group(2))] if m else [720, 1280]


def migrate_stk_file(stk_path: str, target_dir: Optional[str] = None) -> str:
    """Convert a legacy .stk file into a v2 project folder (written next to it as <name>_v2 by default).

    The old renderer had no locations, so every shot gets the default location. Returns the new folder.
    Step status is left empty here; core.agents.pipeline.import_stk() also marks the converted steps as up to date.
    """
    if not os.path.exists(stk_path):
        raise FileNotFoundError(f"Project file not found: {stk_path}")
    data = read_json(os.path.dirname(stk_path) or ".", os.path.basename(stk_path))
    if not isinstance(data, dict) or not isinstance(data.get("scenes"), list):
        raise ValueError(f"{os.path.basename(stk_path)} is not a Stickman Studio project (it has no 'scenes').")
    if target_dir is None:
        target_dir = os.path.join(os.path.dirname(stk_path) or ".", os.path.splitext(os.path.basename(stk_path))[0] + "_v2")
    if os.path.exists(_path(target_dir, "project.json")):
        raise FileExistsError(f"{target_dir} already holds a project; choose another folder.")

    opts = data.get("opts") if isinstance(data.get("opts"), dict) else {}
    cast = default_registry().ids("character")   # engine order: the old numeric speaker is an index into this
    lines, shots = [], []
    for sc in data["scenes"]:
        text = str(sc.get("text", "")).strip() if isinstance(sc, dict) else ""
        if not text:
            continue
        try:
            idx = int(sc.get("speaker", 0))
        except (TypeError, ValueError):
            idx = 0
        speaker = cast[idx] if 0 <= idx < len(cast) else DEFAULT_SPEAKER
        n = len(lines) + 1
        lines.append({"id": n, "text": text, "speaker": speaker})
        time_of_day, weather = _LEGACY_THEME.get(sc.get("theme"), ("day", "clear"))
        shots.append({"id": f"s{n:02d}", "line_ids": [n], "location": DEFAULT_LOCATION, "time": time_of_day,
                      "weather": weather, "cast_present": [speaker], "speaker": speaker,
                      "emotion": _LEGACY_POSE.get(sc.get("pose"), "neutral"), "props": [],
                      "camera": {"shot": "medium", "move": "none"}, "transition_in": "cut"})
    if not lines:
        raise ValueError("The project has no scenes with text.")

    try:
        seconds = float(opts.get("dur") or 0) or float(opts.get("custom") or 0)
    except (TypeError, ValueError):
        seconds = 0
    words = sum(len(ln["text"].split()) for ln in lines)
    minutes = min(30.0, max(0.2, seconds / 60.0 if seconds > 0 else words / 150.0))
    language = str(opts.get("lang") or "English (UK)")
    now = int(time.time())
    brief = {
        "schema_version": SCHEMA_VERSION, "topic": str(data.get("topic", "")),
        "script": "\n".join(ln["text"] if ln["speaker"] == DEFAULT_SPEAKER else f"{ln['speaker']}: {ln['text']}" for ln in lines),
        "language": language, "style": str(opts.get("style") or "Storytelling"), "minutes": minutes, "notes": "",
        "use_ai": False, "mode": "step", "size": _legacy_size(opts.get("size")), "platform": "shorts", "created_at": now,
        "legacy_opts": {k: opts[k] for k in ("voice", "look", "theme", "color", "hat") if k in opts},
        "_migrated_from_stk": stk_path,
    }
    script = {"schema_version": SCHEMA_VERSION, "language": language, "title": str(data.get("title", "")),
              "subtitle": str(data.get("sub", "")), "lines": lines, "description": str(data.get("description", "")),
              "hashtags": [str(t) for t in data.get("hashtags", []) if t] if isinstance(data.get("hashtags"), list) else []}
    speakers = list(dict.fromkeys(ln["speaker"] for ln in lines))
    write_json(target_dir, "brief.json", brief)
    write_json(target_dir, "script.json", script)
    write_json(target_dir, "analysis.json", {
        "schema_version": SCHEMA_VERSION, "source": "migrated", "mood": "",
        "cast": [{"id": s, "role": "narrator" if s == DEFAULT_SPEAKER else ""} for s in speakers],
        "locations": [DEFAULT_LOCATION]})
    write_json(target_dir, "shots.json", {"schema_version": SCHEMA_VERSION, "source": "migrated", "shots": shots})
    write_json(target_dir, "assets.json", {"schema_version": SCHEMA_VERSION, "used_assets": [], "new_assets": []})
    state = _new_state("step")
    state["current_step"] = "assets"
    state["_migrated_from_stk"] = stk_path
    write_json(target_dir, "project.json", state)
    for sub in ("audio", "cache", "out"):
        os.makedirs(os.path.join(target_dir, sub), exist_ok=True)
    return target_dir


# ---------------------------------------------------------------------------
# Convenience
# ---------------------------------------------------------------------------
def load_all(project_dir: str) -> Dict[str, Any]:
    """Every project JSON file in one dict."""
    return {"project": load_project(project_dir), **{k: read_json(project_dir, f"{k}.json")
            for k in ("brief", "script", "analysis", "shots", "assets")}}


def list_projects(base_dir: str = ".") -> List[str]:
    """Folders under base_dir that look like Stickman Studio projects."""
    if not os.path.isdir(base_dir):
        return []
    return sorted(os.path.join(base_dir, e) for e in os.listdir(base_dir)
                  if os.path.exists(os.path.join(base_dir, e, "project.json")))
