"""Voice Library: the person's own saved ElevenLabs voices, added once by Voice ID.

One file, ~/.stickman_studio/voices.json (next to config.json). It holds voices and a default narrator, and NEVER an API
key: keys stay in config.json or the environment. A project keeps only references to these voices (see
`project_problems`). Pure functions plus an atomic file write; the network lookup lives in tts_eleven.get_voice.
"""
import json
import os
import re
import secrets
import time

from core import tts_eleven
from core.voice_casting import infer_traits
from core.voice_lines import norm_role

LIB_DIR = os.path.join(os.path.expanduser("~"), ".stickman_studio")
LIB_FILE = os.path.join(LIB_DIR, "voices.json")

GENDERS = ("male", "female", "child", "unknown")
AGES = ("child", "young", "adult", "old")
MAX_VOICES = 200
SAMPLE_TEXT = "Hello, this is how I sound in your story."
_ENTRY_KEYS = ("id", "voice_id", "name", "gender", "age", "languages", "tags", "notes", "favourite", "added_at")


# ------------------------------------------------------------------ the file
def _empty():
    return {"version": 1, "voices": [], "default_narrator": ""}


def load():
    """{"version", "voices": [entry...], "default_narrator": local id or ""}. A missing or damaged file is an empty
    library (the damaged file is left alone until the next save)."""
    try:
        with open(LIB_FILE, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return _empty()
    if not isinstance(raw, dict):
        return _empty()
    voices = []
    for v in raw.get("voices") or []:
        if isinstance(v, dict) and v.get("id") and tts_eleven.ID_RE.fullmatch(str(v.get("voice_id") or "")):
            voices.append({k: v.get(k) for k in _ENTRY_KEYS if k in v})
    default = str(raw.get("default_narrator") or "")
    return {"version": 1, "voices": voices, "default_narrator": default if any(v["id"] == default for v in voices) else ""}


def save(doc):
    """Write the library: data on disk before the rename, so a crash never leaves a zero-filled file."""
    clean = {"version": 1, "voices": [{k: v[k] for k in _ENTRY_KEYS if k in v} for v in doc["voices"]],
             "default_narrator": doc.get("default_narrator") or ""}
    os.makedirs(os.path.dirname(LIB_FILE), exist_ok=True)
    tmp = LIB_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(clean, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, LIB_FILE)


# ------------------------------------------------------------------ one entry
def _words(value, limit, size):
    """A list or a comma separated string -> short, lower-case, unique words."""
    items = value.split(",") if isinstance(value, str) else value if isinstance(value, (list, tuple)) else []
    out = []
    for x in items:
        x = re.sub(r"\s+", " ", str(x or "")).strip().lower()[:size]
        if x and x not in out:
            out.append(x)
    return out[:limit]


def clean_entry(data, base=None):
    """Validate what the form sent. `base` = the saved entry being edited (missing fields keep their value).
    Unknown fields (an api_key typed into the wrong box, say) are dropped, never stored."""
    cur = dict(base or {})
    cur.update({k: data[k] for k in ("voice_id", "name", "gender", "age", "languages", "tags", "notes", "favourite") if k in data})
    voice_id = tts_eleven.check_voice_id(cur.get("voice_id"))
    name = re.sub(r"\s+", " ", str(cur.get("name") or "")).strip()
    if not name:
        raise ValueError("Give the voice a name.")
    gender = str(cur.get("gender") or "unknown").strip().lower()
    age = str(cur.get("age") or "adult").strip().lower()
    if gender not in GENDERS:
        raise ValueError("Gender must be one of: " + ", ".join(GENDERS) + ".")
    if age not in AGES:
        raise ValueError("Age must be one of: " + ", ".join(AGES) + ".")
    return {"id": cur.get("id") or "vl-" + secrets.token_hex(4), "voice_id": voice_id, "name": name[:60], "gender": gender,
            "age": age, "languages": _words(cur.get("languages"), 12, 24), "tags": _words(cur.get("tags"), 16, 24),
            "notes": str(cur.get("notes") or "").strip()[:300], "favourite": bool(cur.get("favourite")),
            "added_at": cur.get("added_at") or time.strftime("%Y-%m-%dT%H:%M:%S")}


def find(doc, key):
    """A saved voice by its local id or its ElevenLabs voice id."""
    key = str(key or "")
    return next((v for v in doc["voices"] if v["id"] == key or v["voice_id"] == key), None)


def add(data):
    doc = load()
    if len(doc["voices"]) >= MAX_VOICES:
        raise ValueError(f"The library holds at most {MAX_VOICES} voices.")
    entry = clean_entry({k: v for k, v in data.items() if k != "id"})
    twin = find(doc, entry["voice_id"])
    if twin:
        raise ValueError(f"This voice is already in your library as '{twin['name']}'.")
    doc["voices"].append(entry)
    if data.get("default_narrator"):
        doc["default_narrator"] = entry["id"]
    save(doc)
    return entry


def update(lid, data):
    doc = load()
    old = find(doc, lid)
    if not old:
        raise LookupError("That voice is not in your library.")
    entry = clean_entry({k: v for k, v in data.items() if k not in ("id", "added_at")}, base=old)
    clash = find(doc, entry["voice_id"])
    if clash and clash["id"] != old["id"]:
        raise ValueError(f"The voice id belongs to '{clash['name']}' already.")
    doc["voices"][doc["voices"].index(old)] = entry
    if "default_narrator" in data:
        if data["default_narrator"]:
            doc["default_narrator"] = entry["id"]
        elif doc["default_narrator"] == entry["id"]:
            doc["default_narrator"] = ""
    save(doc)
    return entry


def delete(lid):
    doc = load()
    old = find(doc, lid)
    if not old:
        raise LookupError("That voice is not in your library.")
    doc["voices"].remove(old)
    if doc["default_narrator"] == old["id"]:
        doc["default_narrator"] = ""
    save(doc)
    return old


# ------------------------------------------------------------------ ElevenLabs details -> the form
def _age_from(label, text):
    label = str(label or "").lower()
    if any(w in label for w in ("child", "kid")) or re.search(r"\b(child|kid|little (boy|girl))\b", text.lower()):
        return "child"
    if "middle" in label or "adult" in label:
        return "adult"
    if "young" in label or "teen" in label:
        return "young"
    if "old" in label or "elder" in label or "senior" in label:
        return "old"
    return ""


def prefill_from_api(info):
    """ElevenLabs' answer (tts_eleven.get_voice) -> the form fields, plus `unknown`: the fields ElevenLabs could not tell,
    so the screen can ask the person to check them. The person can correct everything before saving."""
    labels = {str(k).lower(): str(v) for k, v in (info.get("labels") or {}).items()}
    desc = str(info.get("description") or "")
    gender = labels.get("gender", "").lower()
    gender = gender if gender in ("male", "female") else ""
    age = _age_from(labels.get("age"), desc + " " + labels.get("description", ""))
    use_case = labels.get("use_case") or labels.get("usecase") or ""
    tags = _words(re.split(r"[;,]", use_case.replace("_", " ")) + [labels.get("descriptive") or labels.get("description") or "",
                                                                    labels.get("accent") or ""], 8, 24)
    if re.search(r"narrat|story", use_case, re.I) and "narrator" not in tags:
        tags.insert(0, "narrator")
    langs = _words(list(info.get("verified_languages") or []) + ([labels["language"]] if labels.get("language") else []), 12, 24)
    unknown = [f for f, v in (("gender", gender), ("age", age), ("languages", langs)) if not v]
    return {"voice_id": info.get("voice_id", ""), "name": str(info.get("name") or ""),
            "gender": gender or ("child" if age == "child" else "unknown"), "age": age or "adult", "languages": langs,
            "tags": tags, "notes": desc, "category": info.get("category", ""), "preview_url": info.get("preview_url", ""),
            "unknown": unknown}


# ------------------------------------------------------------------ who speaks in a project
def profile_for_role(role, characters=()):
    """What the caster needs to know about a role: gender, age group, storyteller, and words (for tag matches).
    A role that is a known character ('Gulu') uses that character's saved profile; 'Girl' or 'Chacha' is read from the
    word; 'Narrator' is the storyteller; anything else stays neutral rather than guessed."""
    key = norm_role(role)
    if key == "narrator":
        return {"role": role, "gender": "neutral", "age_group": "adult", "storyteller": True, "text": ""}
    for p in characters:
        if key in (norm_role(p.get("id")), norm_role(p.get("name"))):
            return {"role": role, "gender": p.get("gender") or "neutral", "age_group": p.get("age_group") or "adult",
                    "storyteller": bool(p.get("storyteller")),
                    "text": " ".join(str(p.get(k) or "") for k in ("role", "personality", "speaking_style"))}
    t = infer_traits({"id": str(role), "names": [str(role)], "tags": [], "description": ""})
    return {"role": role, "gender": t["gender"], "age_group": t["age_group"], "storyteller": t["storyteller"], "text": ""}


def project_problems(voices_doc, lib):
    """Warnings for a project whose voice map points at library voices that are gone: [{role, library_id, message}].
    The person opens the project, sees the warning and picks another voice for that role."""
    out = []
    refs = dict((voices_doc or {}).get("refs") or {})
    if (voices_doc or {}).get("narrator_ref"):
        refs["Narrator"] = voices_doc["narrator_ref"]
    for role, lid in refs.items():
        if not find(lib, lid):
            out.append({"role": role, "library_id": lid,
                        "message": f"The voice saved for {role} was deleted from your Voice Library. Choose another voice for {role}."})
    return out


def role_voice_summary(voices_doc, lib):
    """[{role, name, gender, age, tags}] for the AI that plans the video, so shots match the speaker (a child voice
    with a child character). Only roles whose voice is in the library are described."""
    out = []
    pairs = list(((voices_doc or {}).get("voices") or {}).items())
    if (voices_doc or {}).get("narrator"):
        pairs.append(("Narrator", voices_doc["narrator"]))
    for role, vid in pairs:
        v = find(lib, vid)
        if v:
            out.append({"role": role, "name": v["name"], "gender": v["gender"], "age": v["age"], "tags": list(v["tags"])})
    return out


def used_by(projects_root, entry):
    """Project folders whose voice map uses this library voice (by reference or by its ElevenLabs id)."""
    users = []
    try:
        names = sorted(os.listdir(projects_root))
    except OSError:
        return users
    for name in names:
        try:
            with open(os.path.join(projects_root, name, "voices.json"), encoding="utf-8") as f:
                v = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(v, dict):
            continue
        ids = list((v.get("voices") or {}).values()) + [v.get("narrator")]
        refs = list((v.get("refs") or {}).values()) + [v.get("narrator_ref")]
        if entry["voice_id"] in ids or entry["id"] in refs:
            users.append(name)
    return users


# ------------------------------------------------------------------ characters cast from the library (renderer's auto-cast)
def cast_characters(speakers=None, overwrite=False):
    """Give characters that have no voice one of the person's SAVED voices (never a stock voice) and remember it in the
    character profile, so the same character keeps its voice. Locked characters and ones that already have a voice are
    kept unless overwrite is set. Raises ValueError listing the characters nothing in the library fits.
    Returns [{id, voice_id, voice_name, reason, changed}]."""
    from core.character_profiles import load_profiles, save_profile
    from core.voice_casting import suggest_from_library
    lib = load()
    profiles = load_profiles()
    wanted = set(speakers) if speakers is not None else None
    taken, rows = set(), []
    for p in profiles:
        in_scope = wanted is None or p["id"] in wanted
        fixed = p.get("locked") or (p.get("voice_id") and not overwrite) or not in_scope
        saved = find(lib, p.get("voice_id")) if p.get("voice_id") else None
        if fixed and saved:
            taken.add(saved["id"])                           # a voice that stays put is taken: nobody else is given it
        if fixed and in_scope:
            rows.append({"id": p["id"], "voice_id": p.get("voice_id", ""), "voice_name": (saved or {}).get("name", ""),
                         "reason": "kept", "changed": False})
    done = {r["id"] for r in rows}
    todo = [p for p in profiles if (wanted is None or p["id"] in wanted) and p["id"] not in done]
    chosen = suggest_from_library([{"role": p["id"], "gender": p.get("gender"), "age_group": p.get("age_group"),
                                    "storyteller": p.get("storyteller"),
                                    "text": " ".join(str(p.get(k) or "") for k in ("role", "personality", "speaking_style"))}
                                   for p in todo], lib["voices"], lib["default_narrator"], taken=taken)
    missing = []
    for c in chosen:
        if c["voice_id"]:
            save_profile(c["role"], {"voice_id": c["voice_id"]})
            rows.append({"id": c["role"], "voice_id": c["voice_id"], "voice_name": c["voice_name"], "reason": c["reason"], "changed": True})
        else:
            missing.append(c["role"])
    if missing:
        raise ValueError("These characters need a voice from your Voice Library: " + ", ".join(missing) +
                         ". Pick one for each, or add a voice that fits.")
    return rows
