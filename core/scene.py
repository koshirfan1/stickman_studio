"""Scene recipe: WHERE and WHEN a shot happens, kept apart from who is in it and what they say.

The renderer draws a shot in layers (background -> props -> characters -> weather -> light -> captions). The background
layer is chosen by a Look = (location, time, weather). Old projects only know a 'theme' (day / night / rain); those map
onto a Look that draws exactly what they always drew (the bazaar), so they render the same as before.

A location is drawn by a *painter*: a function that returns the raw, ungraded picture. Painters register themselves with
`register_location`, so adding a location means adding one painter. The shared grading step then applies time of day
and weather to every location the same way. A location with no painter yet falls back to the default painter and is
reported by `missing_painters`, so the UI can say so honestly instead of pretending.
"""
from collections import namedtuple

from core.assets.manifest import DEFAULT_LOCATION, TIMES, WEATHERS

Look = namedtuple("Look", "location time weather")

LEGACY_LOOK_LOCATION = "bazaar"   # the one place the renderer drew before locations existed
_THEME_TO_LOOK = {"day": ("day", "clear"), "night": ("night", "clear"), "rain": ("day", "rain")}

_PAINTERS = {}


def register_location(location_id, painter, fallback=False):
    """painter(W, H, look) -> (raw RGB image, lights_fn or None). lights_fn(img, look) adds night lamps etc. after grading."""
    _PAINTERS[location_id] = painter
    if fallback:
        _PAINTERS[None] = painter


def has_painter(location_id):
    return location_id in _PAINTERS


def painter_for(location_id):
    return _PAINTERS.get(location_id) or _PAINTERS[None]


def painted_locations():
    return [k for k in _PAINTERS if k is not None]


def missing_painters(locations):
    """Locations a plan uses that the renderer cannot draw yet (they are drawn with the default painter)."""
    return sorted({loc for loc in locations if loc and not has_painter(loc)})


def from_theme(theme):
    """Old projects: theme -> the Look that reproduces their picture."""
    time, weather = _THEME_TO_LOOK.get(theme, ("day", "clear"))
    return Look(LEGACY_LOOK_LOCATION, time, weather)


def from_scene(scene, theme):
    """A scene dict may carry location / time / weather (v2 plans). Anything missing or unknown is repaired quietly:
    no location -> the legacy look for `theme`; unknown time or weather -> the theme's value."""
    base = from_theme(theme)
    scene = scene if isinstance(scene, dict) else {}
    loc = str(scene.get("location") or "").strip().lower()
    if not loc:
        return base
    time = scene.get("time") if scene.get("time") in TIMES else base.time
    weather = scene.get("weather") if scene.get("weather") in WEATHERS else base.weather
    return Look(loc, time, weather)


def legacy_theme(look):
    """Look -> the nearest of rain / day / night, for the classic stickman renderer that only knows those."""
    if look.weather == "rain":
        return "rain"
    return "night" if look.time == "night" else "day"


# Rooms. Their wall, furniture and floor are one fixed picture, so the camera does not drift over them: props and characters
# are placed on the frame, and a background that slid under them made the fridge, table and TV wander between cuts.
# Open-air places (bazaar, street, park, road, field) keep the slow pan, and so do old projects, which are all bazaar.
INDOOR = frozenset({"drawing_room", "school", "home", "kitchen", "hospital", "masjid", "office", "police_station"})


def is_indoor(location_id):
    return location_id in INDOOR


def shadow_alpha(look):
    if look.weather == "rain":
        return .14
    if look.time == "night":
        return .20
    return .18 if look.weather in ("fog", "cloudy") else .32


__all__ = ["Look", "DEFAULT_LOCATION", "INDOOR", "is_indoor", "register_location", "has_painter", "painter_for", "painted_locations",
           "missing_painters", "from_theme", "from_scene", "legacy_theme", "shadow_alpha"]
