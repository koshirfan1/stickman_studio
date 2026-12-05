"""
Stickman Studio v2 - Project file format & migration.

Schema version: 2
All project files are JSON with a `schema_version` field so that future
format changes can auto-migrate legacy projects.

Project folder layout:
    my_video/
      project.json        # version, mode (auto/step), step statuses, hashes
      brief.json          # user intent: topic, language, style, duration, size, platform
      script.json         # lines with speaker, title, subtitle, description, hashtags
      analysis.json       # cast, locations, mood (from Analyst agent)
      shots.json          # shot plan: timeline of shots with theme/pose/camera
      assets.json         # resolved asset ids + newly built assets
      audio/              # wav/mp3 files, mix
      cache/              # preview frames keyed by hash
      out/                # final MP4, SRT captions, thumbnail
"""

import hashlib
import json
import os
import time
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Schema version
# ---------------------------------------------------------------------------
SCHEMA_VERSION = 2

# Valid step names in order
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

# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------

def _path(project_dir: str, name: str) -> str:
    return os.path.join(project_dir, name)


def _hash(*objs: Any) -> str:
    """Stable short hash of inputs for cache invalidation."""
    payload = json.dumps(objs, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha1(payload).hexdigest()[:16]

# ---------------------------------------------------------------------------
# Atomic read / write
# ---------------------------------------------------------------------------

def read_json(project_dir: str, name: str, default: Any = None) -> Any:
    """Read a JSON file from the project folder. Returns default if missing."""
    try:
        with open(_path(project_dir, name), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (json.JSONDecodeError, OSError):
        return default


def write_json(project_dir: str, name: str, obj: Any) -> None:
    """Atomically write a JSON file (tmp + replace so crashes are safe)."""
    os.makedirs(project_dir, exist_ok=True)
    tmp = _path(project_dir, name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, _path(project_dir, name))



# ---------------------------------------------------------------------------
# Project initialization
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
    mode: str = "step",
    size: Tuple[int, int] = (720, 1280),
    platform: str = "shorts",
) -> Dict[str, Any]:
    """
    Create/overwrite brief.json and project.json.
    Give `topic` (AI writes the script) or `script` (your own text).
    Returns the brief dict.
    """
    topic = str(topic or "").strip()
    script_text = str(script or "").strip()
    if not topic and not script_text:
        raise ValueError("Give a topic or your own script.")
    minutes = float(minutes)
    if not 0.2 <= minutes <= 30:
        raise ValueError("Length must be between 0.2 and 30 minutes.")
    if mode not in ("step", "auto"):
        mode = "step"

    brief = {
        "schema_version": SCHEMA_VERSION,
        "topic": topic,
        "script": script_text,
        "language": str(language),
        "style": str(style),
        "minutes": minutes,
        "notes": str(notes or "").strip(),
        "use_ai": bool(use_ai),
        "mode": mode,
        "size": list(size),
        "platform": platform,
        "created_at": int(time.time()),
    }
    write_json(project_dir, "brief.json", brief)

    project_state = {
        "schema_version": SCHEMA_VERSION,
        "mode": mode,
        "steps": {},
        "current_step": "brief",
        "created_at": int(time.time()),
        "updated_at": int(time.time()),
    }
    write_json(project_dir, "project.json", project_state)

    # Ensure subfolders exist
    for sub in ("audio", "cache", "out"):
        os.makedirs(os.path.join(project_dir, sub), exist_ok=True)

    return brief


def load_project(project_dir: str) -> Dict[str, Any]:
    """Load project.json state. Returns empty state if missing."""
    state = read_json(project_dir, "project.json")
    if state is None:
        return {
            "schema_version": SCHEMA_VERSION,
            "mode": "step",
            "steps": {},
            "current_step": "brief",
            "created_at": int(time.time()),
            "updated_at": int(time.time()),
        }
    if state.get("schema_version") != SCHEMA_VERSION:
        state = _migrate_project(state)
    return state


def save_project_state(project_dir: str, state: Dict[str, Any]) -> None:
    """Save project.json with updated timestamp."""
    state["updated_at"] = int(time.time())
    write_json(project_dir, "project.json", state)


# ---------------------------------------------------------------------------
# Step execution with caching
# ---------------------------------------------------------------------------

def step_is_cached(project_dir: str, step: str, input_hash: str) -> bool:
    """Return True if step outputs exist and hash matches."""
    state = load_project(project_dir)
    info = state.get("steps", {}).get(step, {})
    if info.get("hash") != input_hash:
        return False
    for fname in OUTPUTS.get(step, ()):
        if not os.path.exists(_path(project_dir, fname)):
            return False
    return True


def mark_step_done(
    project_dir: str,
    step: str,
    input_hash: str,
    source: str = "",
    warnings: Optional[List[str]] = None,
) -> None:
    """Record that a step completed successfully."""
    state = load_project(project_dir)
    state.setdefault("steps", {})[step] = {
        "hash": input_hash,
        "source": source,
        "warnings": warnings or [],
        "at": int(time.time()),
    }
    step_order = list(STEPS)
    if step in step_order:
        idx = step_order.index(step)
        next_idx = idx + 1
        if next_idx < len(step_order):
            state["current_step"] = step_order[next_idx]
        else:
            state["current_step"] = step
    save_project_state(project_dir, state)


def get_step_status(project_dir: str, step: str) -> Dict[str, Any]:
    """Get cached status for a step."""
    state = load_project(project_dir)
    return state.get("steps", {}).get(step, {"status": "not_started"})


# ---------------------------------------------------------------------------
# Legacy .stk migration
# ---------------------------------------------------------------------------

def _migrate_project(state: Dict[str, Any]) -> Dict[str, Any]:
    """Migrate an older project.json to current schema_version."""
    migrated = {
        "schema_version": SCHEMA_VERSION,
        "mode": state.get("mode", "step"),
        "steps": state.get("steps", {}),
        "current_step": state.get("current_step", "brief"),
        "created_at": state.get("created_at", int(time.time())),
        "updated_at": int(time.time()),
        "_migrated_from": state.get("schema_version", "unknown"),
    }
    return migrated


def migrate_stk_file(stk_path: str, target_dir: Optional[str] = None) -> str:
    """
    Convert a legacy .stk project file into the new v2 project folder format.
    Returns the path to the new project folder.
    """
    if not os.path.exists(stk_path):
        raise FileNotFoundError(f"Project file not found: {stk_path}")

    data = read_json(os.path.dirname(stk_path) or ".", os.path.basename(stk_path))
    if data is None:
        raise ValueError(f"Could not read .stk file: {stk_path}")

    base_name = os.path.splitext(os.path.basename(stk_path))[0]
    if target_dir is None:
        target_dir = os.path.join(os.path.dirname(stk_path) or ".", base_name + "_v2")
    os.makedirs(target_dir, exist_ok=True)

    brief = {
        "schema_version": SCHEMA_VERSION,
        "topic": data.get("topic", ""),
        "script": data.get("script", ""),
        "language": data.get("language", "English (UK)"),
        "style": data.get("style", "Storytelling"),
        "minutes": data.get("duration", 60) / 60.0,
        "notes": data.get("notes", ""),
        "use_ai": data.get("use_ai", True),
        "mode": "step",
        "size": data.get("size", [720, 1280]),
        "platform": "shorts",
        "created_at": int(time.time()),
        "_migrated_from_stk": stk_path,
    }
    write_json(target_dir, "brief.json", brief)

    legacy_scenes = data.get("scenes", [])
    lines = []
    for i, sc in enumerate(legacy_scenes, 1):
        lines.append({
            "id": i,
            "text": sc.get("text", ""),
            "speaker": sc.get("speaker", "chacha"),
        })
    script = {
        "schema_version": SCHEMA_VERSION,
        "language": brief["language"],
        "title": data.get("title", ""),
        "subtitle": data.get("subtitle", ""),
        "lines": lines,
        "description": data.get("description", ""),
        "hashtags": data.get("hashtags", []),
    }
    write_json(target_dir, "script.json", script)

    shots = []
    for i, sc in enumerate(legacy_scenes, 1):
        shots.append({
            "id": f"s{i:02d}",
            "line_ids": [i],
            "location": sc.get("theme", "auto"),
            "time": "day",
            "weather": "clear",
            "cast_present": ["chacha"],
            "speaker": sc.get("speaker", "chacha"),
            "emotion": "neutral",
            "props": [],
            "camera": {"shot": "medium", "move": "none"},
            "transition_in": "cut",
        })
    shots_doc = {
        "schema_version": SCHEMA_VERSION,
        "shots": shots,
    }
    write_json(target_dir, "shots.json", shots_doc)

    write_json(target_dir, "analysis.json", {
        "schema_version": SCHEMA_VERSION,
        "cast": [],
        "locations": [],
        "mood": "",
    })
    write_json(target_dir, "assets.json", {
        "schema_version": SCHEMA_VERSION,
        "used_assets": [],
        "new_assets": [],
    })
    project_state = {
        "schema_version": SCHEMA_VERSION,
        "mode": "step",
        "steps": {
            "brief": {"hash": _hash(brief), "source": "migrated", "warnings": [], "at": int(time.time())},
            "script": {"hash": _hash(script), "source": "migrated", "warnings": [], "at": int(time.time())},
            "shots": {"hash": _hash(shots_doc), "source": "migrated", "warnings": [], "at": int(time.time())},
        },
        "current_step": "assets",
        "created_at": int(time.time()),
        "updated_at": int(time.time()),
        "_migrated_from_stk": stk_path,
    }
    write_json(target_dir, "project.json", project_state)

    for sub in ("audio", "cache", "out"):
        os.makedirs(os.path.join(target_dir, sub), exist_ok=True)

    return target_dir




# ---------------------------------------------------------------------------
# Convenience: full project data load
# ---------------------------------------------------------------------------

def load_all(project_dir: str) -> Dict[str, Any]:
    """Load all project JSON files into one dict."""
    return {
        "project": load_project(project_dir),
        "brief": read_json(project_dir, "brief.json"),
        "script": read_json(project_dir, "script.json"),
        "analysis": read_json(project_dir, "analysis.json"),
        "shots": read_json(project_dir, "shots.json"),
        "assets": read_json(project_dir, "assets.json"),
    }


def list_projects(base_dir: str = ".") -> List[str]:
    """List folders that look like Stickman Studio v2 projects."""
    projects = []
    if not os.path.isdir(base_dir):
        return projects
    for entry in os.listdir(base_dir):
        full = os.path.join(base_dir, entry)
        if os.path.isdir(full) and os.path.exists(os.path.join(full, "project.json")):
            projects.append(full)
    return sorted(projects)
