"""The library vocabulary agents may use. Ids here must match what the renderer will support.

Right now it only lists what exists today (the 3 storybook characters, 5 starter locations, a few props).
Adding a location/prop later = adding one entry here (names in English, Roman Urdu and Urdu script).
"""
import difflib
import re

# id -> names/aliases (lowercase). Roman Urdu spellings vary, so several are listed.
CAST = {
    "chacha": ["chacha", "chacha bilal", "bilal", "uncle", "narrator", "چچا"],
    "gulu": ["gulu", "boy", "bacha", "bachcha", "child", "گلو", "بچہ"],
    "khala": ["khala", "khala rukhsana", "rukhsana", "aunty", "auntie", "خالہ"],
}
DEFAULT_SPEAKER = "chacha"
CAST_INFO = {
    "chacha": "Chacha Bilal: older man with a topi and moustache, the narrator",
    "gulu": "Gulu: small boy with a green cap",
    "khala": "Khala Rukhsana: woman with a pink dupatta",
}

LOCATIONS = {
    "street": ["street", "road", "gali", "sadak", "rasta", "highway", "lane", "گلی", "سڑک", "راستہ"],
    "bazaar": ["bazaar", "bazar", "market", "dukaan", "dukan", "shop", "mandi", "بازار", "دکان", "منڈی"],
    "home": ["home", "house", "ghar", "kitchen", "room", "kamra", "kamray", "drawing room", "گھر", "کمرہ", "باورچی خانہ"],
    "school": ["school", "class", "classroom", "madrasa", "teacher", "سکول", "اسکول", "کلاس", "مدرسہ"],
    "park": ["park", "garden", "bagh", "khet", "khait", "field", "باغ", "پارک", "کھیت"],
}
DEFAULT_LOCATION = "street"

PROPS = {
    "prop.tree": ["tree", "ped", "darakht", "neem", "peepal", "درخت", "پیڑ"],
    "prop.rickshaw": ["rickshaw", "riksha", "rikshaw", "رکشہ"],
    "prop.bench": ["bench", "bunch", "بینچ"],
    "prop.lamp_post": ["lamp post", "streetlight", "street light", "khamba", "khambay", "کھمبا"],
    "prop.table": ["table", "mez", "میز"],
    "prop.chair": ["chair", "kursi", "کرسی"],
    "prop.chai": ["chai", "tea", "چائے"],
    "prop.cart": ["cart", "rehri", "thela", "ریڑھی", "ٹھیلہ"],
    "prop.book": ["book", "kitab", "kitaab", "kitabein", "کتاب"],
    "prop.blackboard": ["blackboard", "board", "تختہ"],
}
MAX_PROPS_PER_SHOT = 4

TIMES = {
    "morning": ["morning", "subah", "sawera", "fajr", "صبح", "سویرا"],
    "day": ["day", "din", "dopahar", "afternoon", "noon", "دن", "دوپہر"],
    "evening": ["evening", "shaam", "sham", "sunset", "شام"],
    "night": ["night", "raat", "andhera", "midnight", "رات", "اندھیرا"],
}
WEATHERS = {
    "rain": ["rain", "raining", "baarish", "barish", "barsat", "بارش", "برسات"],
    "fog": ["fog", "mist", "dhund", "دھند"],
    "cloudy": ["cloudy", "cloud", "badal", "badlon", "بادل"],
    "clear": [],
}
EMOTIONS = {
    "happy": ["happy", "khush", "khushi", "maza", "mazay", "great", "خوش", "خوشی"],
    "sad": ["sad", "udaas", "udas", "dukh", "afsos", "roya", "rona", "اداس", "دکھ", "افسوس"],
    "angry": ["angry", "gussa", "ghussa", "غصہ"],
    "scared": ["scared", "afraid", "dar", "darr", "dara", "khauf", "bhoot", "ڈر", "خوف"],
    "surprised": ["surprised", "wow", "hairan", "hairat", "shock", "حیران"],
    "thinking": ["think", "socho", "sochna", "kyun", "kyon", "why", "kaise", "how", "سوچو", "کیوں"],
    "shy": ["shy", "sharm", "sharmeela", "شرم"],
    "neutral": [],
}
EMOTION_LIST = tuple(EMOTIONS)
TIME_LIST = tuple(TIMES)
WEATHER_LIST = tuple(WEATHERS)
CAMERA_SHOTS = ("wide", "medium", "close")
CAMERA_MOVES = ("none", "slow_push", "pan_left", "pan_right")
TRANSITIONS = ("cut", "fade", "slide")

_KINDS = {"cast": CAST, "location": LOCATIONS, "prop": PROPS, "time": TIMES, "weather": WEATHERS, "emotion": EMOTIONS}


def _norm(text):
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def _alias_re(alias):
    return re.compile(r"(?<!\w)" + re.escape(alias) + r"(?!\w)")


def resolve(kind, value):
    """Map a free-form value (an id, an alias, a slightly misspelt word) to a valid id, or None."""
    table = _KINDS[kind]
    v = _norm(value)
    if not v:
        return None
    if v in table:
        return v
    for _id, aliases in table.items():
        if v in aliases:
            return _id
    names = {a: _id for _id, al in table.items() for a in list(al) + [_id]}
    close = difflib.get_close_matches(v, list(names), n=1, cutoff=.78)
    return names[close[0]] if close else None


def find_all(kind, text, skip=()):
    """Ids of `kind` mentioned in a sentence, in order of appearance (whole-word match)."""
    t = _norm(text)
    hits = []
    for _id, aliases in _KINDS[kind].items():
        pos = [m.start() for a in aliases if a not in skip for m in _alias_re(a).finditer(t)]
        if pos:
            hits.append((min(pos), _id))
    return [i for _, i in sorted(hits)]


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
