import json
import os

from core.assets.registry import default_registry
from core.voice_casting import AGE_GROUPS, GENDERS, infer_traits


PROFILE_DIR = os.path.join(os.path.expanduser("~"), ".stickman_studio")
PROFILE_FILE = os.path.join(PROFILE_DIR, "character_profiles.json")


def _cast():
    registry = default_registry()
    registry.load()
    return registry.get_by_kind("character")


def load_profiles():
    stored = {}
    try:
        with open(PROFILE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            stored = data
    except (OSError, json.JSONDecodeError):
        pass

    rows = []
    for manifest in _cast():
        cid = manifest["id"]
        saved = stored.get(cid) if isinstance(stored.get(cid), dict) else {}
        traits = infer_traits(manifest)
        gender = str(saved.get("gender") or traits["gender"])
        age_group = str(saved.get("age_group") or traits["age_group"])
        row = {
            "id": cid,
            "gender": gender if gender in GENDERS else "neutral",
            "age_group": age_group if age_group in AGE_GROUPS else "adult",
            "storyteller": bool(saved["storyteller"]) if "storyteller" in saved else traits["storyteller"],
            "name": manifest.get("names", [cid])[0] if manifest.get("names") else cid,
            "role": saved.get("role", manifest.get("description", cid)),
            "personality": saved.get("personality", ""),
            "speaking_style": saved.get("speaking_style", ""),
            "voice_id": saved.get("voice_id", ""),
            "model": saved.get("model", ""),
            "stability": saved.get("stability", 0.5),
            "style": saved.get("style", 0.0),
            "speed": saved.get("speed", 1.0),
            "locked": bool(saved.get("locked", False)),
            "voice_owner_key": saved.get("voice_owner_key", ""),
        }
        rows.append(row)
    return rows


def save_profile(character_id, data):
    rows = {row["id"]: row for row in load_profiles()}
    if character_id not in rows:
        raise ValueError("Unknown character")
    stored = {}
    try:
        with open(PROFILE_FILE, encoding="utf-8") as f:
            stored = json.load(f)
    except (OSError, json.JSONDecodeError):
        stored = {}
    if not isinstance(stored, dict):
        stored = {}

    profile = dict(stored.get(character_id) or {})
    for key in ("role", "personality", "speaking_style", "voice_id", "model", "voice_owner_key"):
        if key in data:
            profile[key] = str(data[key] or "").strip()
    for key, fallback in (("stability", 0.5), ("style", 0.0), ("speed", 1.0)):
        if key in data:
            try:
                profile[key] = max(0.0, min(1.0 if key != "speed" else 2.0, float(data[key])))
            except (TypeError, ValueError):
                profile[key] = fallback
    if "gender" in data:
        g = str(data["gender"] or "").strip().lower()
        if g not in GENDERS:
            raise ValueError("Gender must be male, female or neutral.")
        profile["gender"] = g
    if "age_group" in data:
        a = str(data["age_group"] or "").strip().lower()
        if a not in AGE_GROUPS:
            raise ValueError("Age group must be one of: " + ", ".join(AGE_GROUPS) + ".")
        profile["age_group"] = a
    for flag in ("locked", "storyteller"):
        if flag in data:
            profile[flag] = bool(data[flag])
    stored[character_id] = profile
    os.makedirs(PROFILE_DIR, exist_ok=True)
    tmp = PROFILE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(stored, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())                                       # data on disk before the rename: no zero-filled file after a crash
    os.replace(tmp, PROFILE_FILE)
    return next(row for row in load_profiles() if row["id"] == character_id)




def voice_route(profile):
    """What the renderer needs for one character: voice, model and only the settings that were changed."""
    from core import tts_eleven
    return {"voice_id": profile["voice_id"], "model": profile["model"],
            "settings": tts_eleven.voice_settings(profile.get("stability"), profile.get("style"), profile.get("speed"))}
