"""VoiceCaster: who sounds like what, and how each line is delivered.

Two jobs, both deterministic (no AI call: free, instant, the same every time):
  1. cast_report()    checks the cast sheet of a project: every speaker has a voice, the voice's gender fits the
                      character, nobody shares a voice, the storyteller has a narrative one, the model can read the script.
  2. plan_delivery()  turns the feeling of each shot (happy, sad, angry...) into ElevenLabs voice settings for that line
                      (speed, stability, style), on top of the character's own base settings.
Delivery is OFF unless the person asks for it: it changes how every line is billed and cached, and how a voice reacts
to these settings depends on the model, so the person should audition a line first (see /eleven/audition).
"""
import re

from core import tts_eleven

STRENGTH = {"off": 0.0, "light": .5, "full": 1.0}

# How a feeling moves the settings, added to the character's base values. Lower stability = more varied, livelier
# speech; higher style = more exaggerated; speed is a multiplier (1.0 = normal; ElevenLabs allows 0.7 to 1.2).
DELIVERY = {
    "neutral":   {},
    "happy":     {"speed": +.05, "stability": -.15, "style": +.20},
    "sad":       {"speed": -.10, "stability": +.10, "style": +.15},
    "angry":     {"speed": +.08, "stability": -.25, "style": +.40},
    "surprised": {"speed": +.05, "stability": -.25, "style": +.30},
    "scared":    {"speed": +.10, "stability": -.20, "style": +.25},
    "thinking":  {"speed": -.08, "stability": +.15, "style": 0.0},
    "shy":       {"speed": -.07, "stability": +.10, "style": 0.0},
}
_ARABIC = re.compile("[\u0600-\u06ff]")


def strength_of(value):
    """'off' | 'light' | 'full' (or a number 0..1) -> 0.0 .. 1.0. Anything else means off."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0.0, min(1.0, float(value)))
    return STRENGTH.get(str(value or "off").lower(), 0.0)


def line_delivery(emotion, profile=None, strength=1.0):
    """Voice settings for one line: the character's base values moved by the feeling. Returns only what differs from
    ElevenLabs' defaults (so a neutral line of an untouched character sends nothing at all)."""
    profile = profile or {}
    base = {"stability": float(profile.get("stability", .5)), "style": float(profile.get("style", 0.0)),
            "speed": float(profile.get("speed", 1.0))}
    move = DELIVERY.get(emotion, {})
    s = max(0.0, min(1.0, float(strength)))
    return tts_eleven.voice_settings(base["stability"] + move.get("stability", 0.0) * s,
                                     base["style"] + move.get("style", 0.0) * s,
                                     base["speed"] + move.get("speed", 0.0) * s)


def plan_delivery(script, shots_doc, profiles, strength=1.0):
    """One entry per script line, in script order (the order the renderer speaks them):
    [{"line_id", "speaker", "emotion", "settings"}]. settings is {} when nothing differs from the defaults."""
    by_line = {}
    for sh in shots_doc.get("shots", []):
        for lid in sh["line_ids"]:
            by_line[lid] = sh
    prof = {p["id"]: p for p in profiles}
    out = []
    for ln in script.get("lines", []):
        sh = by_line.get(ln["id"]) or {}
        emotion = sh.get("emotion") or "neutral"
        # only the person speaking in the shot feels the shot's emotion; a line by someone else stays at the base
        feel = emotion if sh.get("speaker") == ln["speaker"] else "neutral"
        out.append({"line_id": ln["id"], "speaker": ln["speaker"], "emotion": feel,
                    "settings": line_delivery(feel, prof.get(ln["speaker"]), strength)})
    return out


def cast_report(script, profiles, voices=None, model=None):
    """Problems with the cast sheet of this script, plain language, most important first.
    voices: the ElevenLabs voice list (optional; without it the gender and narrative checks are skipped).
    -> {"ok": bool, "speakers": [...], "issues": [{"level", "code", "speaker", "message"}]}"""
    prof = {p["id"]: p for p in profiles}
    speakers = list(dict.fromkeys(ln["speaker"] for ln in script.get("lines", []) if ln.get("text")))
    vmap = {v["id"]: v for v in (voices or [])}
    issues, rows = [], []

    def add(level, code, speaker, msg):
        issues.append({"level": level, "code": code, "speaker": speaker, "message": msg})

    owners = {}
    for sp in speakers:
        p = prof.get(sp, {})
        vid = p.get("voice_id", "")
        v = vmap.get(vid)
        rows.append({"speaker": sp, "voice_id": vid, "voice_name": (v or {}).get("name", ""), "gender": p.get("gender", "neutral"),
                     "storyteller": bool(p.get("storyteller"))})
        if not vid:
            add("warn", "no_voice", sp, f"{sp} has no voice yet; one will be chosen automatically when you render.")
            continue
        owners.setdefault(vid, []).append(sp)
        if v and p.get("gender") in ("male", "female") and v.get("gender") in ("male", "female") and v["gender"] != p["gender"]:
            add("warn", "gender_mismatch", sp, f"{sp} is {p['gender']} but the voice '{v['name']}' is {v['gender']}.")
        if v and p.get("storyteller") and v.get("use_case") and "narrat" not in v["use_case"] and "story" not in v["use_case"]:
            add("info", "not_narrative", sp, f"{sp} tells the story, but '{v['name']}' is a {v['use_case'].replace('_', ' ')} voice.")
    for vid, who in owners.items():
        if len(who) > 1:
            add("warn", "shared_voice", ", ".join(who), f"{' and '.join(who)} share one voice; viewers will not tell them apart.")
    if model and any(_ARABIC.search(ln.get("text", "")) for ln in script.get("lines", [])):
        info = next((m for m in tts_eleven.STATIC_MODELS if m["id"] == model), None)
        if info is not None and not info.get("urdu"):
            add("warn", "model_urdu", "", f"The script is in Urdu script but '{info['name']}' does not list Urdu; use Eleven v3.")
    return {"ok": not any(i["level"] == "error" for i in issues), "speakers": rows, "issues": issues}
