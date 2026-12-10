"""Pick a fitting ElevenLabs voice for every character: men get male voices, women female voices, a storyteller a
narrative voice, and no two characters share a voice while there are enough voices to go round.

Pure functions (no network): the caller passes the voice list from tts_eleven.list_voices().
"""
import re

MALE_WORDS = {"man", "boy", "male", "uncle", "chacha", "chaacha", "baba", "grandfather", "dada", "nana", "mard", "he", "his",
              "chai wala", "sir", "bhai", "abu", "abbu", "papa"}
FEMALE_WORDS = {"woman", "girl", "female", "khala", "aunty", "auntie", "grandmother", "dadi", "nani", "she", "her", "madam",
                "baji", "bibi", "ammi", "mama", "dupatta", "aurat"}
CHILD_WORDS = {"boy", "girl", "child", "kid", "small", "school", "bacha", "bachi"}
ELDER_WORDS = {"grandfather", "grandmother", "dadi", "dada", "nani", "nana", "elderly", "old"}
OLDER_WORDS = {"older", "chacha", "uncle", "khala", "aunty"}

GENDERS = ("male", "female", "neutral")
AGE_GROUPS = ("child", "young", "adult", "older", "elderly")
# what ElevenLabs calls the age of a voice, per character age group
_TARGET_AGE = {"child": "young", "young": "young", "adult": "middle_aged", "older": "middle_aged", "elderly": "old"}
_AGE_ORDER = ["young", "middle_aged", "old"]


def _words(manifest):
    text = " ".join([manifest.get("id", ""), " ".join(manifest.get("names") or []), " ".join(manifest.get("tags") or []),
                     manifest.get("description", "")]).lower()
    return set(re.findall(r"[a-z]+", text)), text


def infer_traits(manifest):
    """Best guess from a character manifest: {gender, age_group, storyteller}. Everything can be overridden by the
    person in the character profile; an unknown gender stays "neutral" (never guessed)."""
    w, text = _words(manifest)
    male, female = len(w & MALE_WORDS), len(w & FEMALE_WORDS)
    gender = "male" if male > female else "female" if female > male else "neutral"
    if w & ELDER_WORDS:
        age = "elderly"
    elif w & CHILD_WORDS:
        age = "child"
    elif w & OLDER_WORDS or "older" in text:
        age = "older"
    else:
        age = "adult"
    storyteller = "narrator" in w or "storyteller" in w
    return {"gender": gender, "age_group": age, "storyteller": storyteller}


def _voice_gender(v):
    g = str(v.get("gender") or "").lower()
    return g if g in ("male", "female") else ""


def _score(profile, voice, used):
    gender = profile.get("gender") or "neutral"
    vg = _voice_gender(voice)
    score, why = 0, []
    if gender in ("male", "female"):
        if vg == gender:
            score += 100
            why.append(gender)
        elif vg:
            score -= 200            # a wrong-gender voice is never preferred over a right one
            why.append(f"{vg} voice for a {gender} character")
        else:
            score -= 20             # voice has no gender label: possible, but not preferred
    if voice["id"] in used:
        score -= 60                 # share a voice only when there is no other choice
    target = _TARGET_AGE.get(profile.get("age_group") or "adult", "middle_aged")
    va = str(voice.get("age") or "")
    if va in _AGE_ORDER:
        d = abs(_AGE_ORDER.index(va) - _AGE_ORDER.index(target))
        score += {0: 20, 1: 8}.get(d, 0)
        if d == 0:
            why.append(va.replace("_", " "))
    use = f"{voice.get('use_case', '')} {voice.get('descriptive', '')}"
    if profile.get("storyteller"):
        if "narrat" in use or "story" in use:
            score += 40
            why.append("narrative voice")
    elif "character" in use or "animation" in use or "conversational" in use:
        score += 10
    if str(voice.get("category") or "") == "premade":
        score += 5                  # works on every plan, in every account
    return score, why


def suggest(profiles, voices, speakers=None, used=None, overwrite=False):
    """Assign voices. profiles: character_profiles.load_profiles() rows. voices: [{id, name, gender, age, ...}].
    speakers: only these character ids (default: all). Characters that are locked, or already have a voice, are kept
    unless overwrite=True (locked ones are never changed). Returns [{id, voice_id, voice_name, reason, changed}]."""
    used = set(used or [])
    wanted = set(speakers) if speakers is not None else None
    rows = [p for p in profiles if wanted is None or p["id"] in wanted]
    for p in profiles:                                  # voices that stay put count as taken
        keeps = p.get("locked") or (p.get("voice_id") and not overwrite) or (wanted is not None and p["id"] not in wanted)
        if keeps and p.get("voice_id"):
            used.add(p["voice_id"])
    out = []
    # storyteller first, then characters with a known gender (they have the fewest good voices to choose from)
    order = sorted(rows, key=lambda p: (not p.get("storyteller"), (p.get("gender") or "neutral") == "neutral", p["id"]))
    for p in order:
        if p.get("locked") or (p.get("voice_id") and not overwrite):
            out.append({"id": p["id"], "voice_id": p.get("voice_id", ""), "voice_name": "", "reason": "kept", "changed": False})
            continue
        best = None
        for v in sorted(voices, key=lambda x: (x["name"].lower(), x["id"])):   # fixed order: same input, same cast
            sc, why = _score(p, v, used)
            if best is None or sc > best[0]:
                best = (sc, v, why)
        if best is None:
            out.append({"id": p["id"], "voice_id": "", "voice_name": "", "reason": "no voices available", "changed": False})
            continue
        v = best[1]
        used.add(v["id"])
        reason = ", ".join(best[2]) or "best available"
        if (p.get("gender") or "neutral") == "neutral":
            reason += " (gender not set for this character)"
        out.append({"id": p["id"], "voice_id": v["id"], "voice_name": v["name"], "reason": reason, "changed": True})
    return out
