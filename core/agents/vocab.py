"""The vocabulary agents may use.

Cast, locations and props come from the asset library (core/assets/library), so there is ONE list: add a manifest
there and the agents can use it. What stays here are the language keywords that only agents need (how a sentence hints
at a time of day, weather or feeling) and the camera/transition choices.
"""
from core.assets import matching
from core.assets.manifest import DEFAULT_LOCATION, DEFAULT_SPEAKER, EMOTIONS as _EMOTION_IDS, TIMES as _TIME_IDS, WEATHERS as _WEATHER_IDS
from core.assets.registry import default_registry

_lib = default_registry()
if _lib.errors:
    # One bad manifest must not stop the whole app from starting: the registry has already skipped it, so say so loudly
    # and carry on with the rest. (tests/test_assets.py fails when the shipped library has any error, so it cannot ship;
    # a library that is missing or has no default location/speaker still stops here, at the assert below.)
    import sys
    print("WARNING: some asset library files were skipped:\n  " + "\n  ".join(_lib.errors), file=sys.stderr)

# ---- from the library (id -> names) -------------------------------------------------------------------------------
CAST = _lib.table("character")          # order = stable engine speaker index from each manifest
CAST_INFO = {m["id"]: m.get("description", m["id"]) for m in _lib.get_by_kind("character")}
LOCATIONS = _lib.table("location")
PROPS = _lib.table("prop")
MAX_PROPS_PER_SHOT = 4


def refresh_props():
    """Pick up props saved since the app started (a prop drawn with AI) without a restart. Updates PROPS in place, so
    everything that already holds it (the resolver tables) sees the new props too."""
    _lib.load(force=True)
    PROPS.update(_lib.table("prop"))


def refresh_cast():
    """Pick up character manifests added while the app is running without invalidating cast references."""
    _lib.load(force=True)
    CAST.clear()
    CAST.update(_lib.table("character"))
    CAST_INFO.clear()
    CAST_INFO.update({m["id"]: m.get("description", m["id"]) for m in _lib.get_by_kind("character")})


assert DEFAULT_LOCATION in LOCATIONS and DEFAULT_SPEAKER in CAST, "library must contain the default location and speaker"

# ---- language keywords for the scene vocabulary (ids come from core.assets.manifest) -----------------------------------
_TIME_WORDS = {
    "morning": ["morning", "subah", "sawera", "fajr", "صبح", "سویرا"],
    "day": ["day", "din", "dopahar", "afternoon", "noon", "دن", "دوپہر"],
    "evening": ["evening", "shaam", "sham", "sunset", "شام"],
    "night": ["night", "raat", "andhera", "midnight", "رات", "اندھیرا"],
}
_WEATHER_WORDS = {
    "rain": ["rain", "raining", "baarish", "barish", "barsat", "بارش", "برسات"],
    "fog": ["fog", "mist", "dhund", "دھند"],
    "cloudy": ["cloudy", "cloud", "badal", "badlon", "بادل"],
    "clear": [],
}
_EMOTION_WORDS = {
    "happy": ["happy", "khush", "khushi", "maza", "mazay", "great", "خوش", "خوشی"],
    "sad": ["sad", "udaas", "udas", "dukh", "afsos", "roya", "rona", "اداس", "دکھ", "افسوس"],
    "angry": ["angry", "gussa", "ghussa", "غصہ"],
    "scared": ["scared", "afraid", "dar", "darr", "dara", "khauf", "bhoot", "ڈر", "خوف"],
    "surprised": ["surprised", "wow", "hairan", "hairat", "shock", "حیران"],
    "thinking": ["think", "socho", "sochna", "kyun", "kyon", "why", "kaise", "how", "سوچو", "کیوں"],
    "shy": ["shy", "sharm", "sharmeela", "شرم"],
    "neutral": [],
}
TIMES = {t: _TIME_WORDS[t] for t in _TIME_IDS}
WEATHERS = {w: _WEATHER_WORDS[w] for w in _WEATHER_IDS}
EMOTIONS = {e: _EMOTION_WORDS[e] for e in _EMOTION_IDS}
EMOTION_LIST, TIME_LIST, WEATHER_LIST = tuple(EMOTIONS), tuple(TIMES), tuple(WEATHERS)
ENGINE_POSES = ("normal", "question", "excited")      # how the characters of a shot stand (a shot may name one; else the emotion decides)
CAMERA_SHOTS = ("wide", "medium", "close")
CAMERA_MOVES = ("none", "slow_push", "pan_left", "pan_right")
TRANSITIONS = ("cut", "fade", "slide")

_KINDS = {"cast": CAST, "location": LOCATIONS, "prop": PROPS, "time": TIMES, "weather": WEATHERS, "emotion": EMOTIONS}
_norm = matching.norm   # kept for callers that used the old private helper


def resolve(kind, value):
    """Map a free-form value (an id, a name, a slightly misspelt word) to a valid id, or None."""
    return matching.resolve_in(_KINDS[kind], value)


def find_all(kind, text, skip=()):
    """Ids of `kind` mentioned in a sentence, in order of appearance (whole-word match)."""
    return matching.find_in_text(_KINDS[kind], text, skip)


def to_engine_theme(time, weather):
    """Today's renderer only knows rain/day/night, so v2 plans are mapped onto those."""
    if weather == "rain":
        return "rain"
    return "night" if time == "night" else "day"


def to_engine_pose(emotion):
    """Today's renderer only knows normal/question/excited."""
    if emotion == "thinking":
        return "question"
    return "excited" if emotion in ("happy", "surprised", "angry", "scared") else "normal"


def ids_prompt():
    """Compact vocabulary block for prompts (kept short: Groq's free tier has a small token budget)."""
    return (f"cast ids: {', '.join(CAST)}\nlocations: {', '.join(LOCATIONS)}\nprops: {', '.join(PROPS)}\n"
            f"times: {', '.join(TIMES)}\nweather: {', '.join(WEATHERS)}\nemotions: {', '.join(EMOTIONS)}\n"
            f"camera shot: {', '.join(CAMERA_SHOTS)}; move: {', '.join(CAMERA_MOVES)}; transition: {', '.join(TRANSITIONS)}")
