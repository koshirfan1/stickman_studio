"""Light for a shot: a darker mood and glowing sources (a TV, a window, a lamp), with a beam on the floor for the TV and the window.

Shot field `light`: {"dark": 0 to 0.8, "sources": [{"kind": "tv"|"window"|"lamp", "x": 0-1, "y": 0-1, "color": "#rrggbb"|[r,g,b], "radius": 0.1-1}]}
(a bare list is read as the sources). x and y are fractions of the picture, radius a fraction of its width. With sources and no "dark"
the picture is darkened a little (0.3) so the glow shows; "dark": 0 keeps it as bright as it was. A TV flickers a little, as a pure
function of time. Applied to the finished layers (background, props, characters) before the camera, the grain, the effects and the
caption, so the light moves with the scene and the caption stays readable. A shot without `light` is drawn exactly as before.
"""
import json
import math

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

KINDS = ("tv", "window", "lamp")
MAX_SOURCES = 3
DARK_MAX = 0.8
DARK_DEFAULT = 0.3
RADIUS = (0.1, 1.0)
RADIUS_DEFAULT = 0.45
COLORS = {"tv": (110, 165, 255), "window": (255, 232, 185), "lamp": (255, 198, 120)}
GLOW = {"tv": 0.55, "window": 0.6, "lamp": 0.5}
BEAM = {"tv": 0.32, "window": 0.38}
FLICKER = 0.07
_cache = {}


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v


def _color(v):
    if isinstance(v, str) and len(v) == 7 and v[0] == "#":
        try:
            return tuple(int(v[k:k + 2], 16) for k in (1, 3, 5))
        except ValueError:
            return None
    if isinstance(v, (list, tuple)) and len(v) == 3 and all(_num(c) and 0 <= c <= 255 for c in v):
        return tuple(int(c) for c in v)
    return None


def clean(raw, repairs=None, label="shot"):
    """Plain data in, a clean {"dark"?, "sources": [...]} (or None) out. Bad parts are dropped with a note. Never raises."""
    rep = repairs if repairs is not None else []
    if raw is None:
        return None
    if isinstance(raw, list):
        raw = {"sources": raw}
    if not isinstance(raw, dict):
        rep.append(f"{label}: 'light' must be an object with 'sources' and maybe 'dark'; ignored")
        return None
    out = {}
    dark = raw.get("dark")
    if dark is not None:
        if not _num(dark) or not 0 <= dark <= DARK_MAX:
            rep.append(f"{label}: light 'dark' must be a number from 0 to {DARK_MAX}; ignored")
        else:
            out["dark"] = round(float(dark), 3)
    srcs = raw.get("sources")
    if srcs is not None and not isinstance(srcs, list):
        rep.append(f"{label}: light 'sources' must be a list; ignored")
        srcs = []
    good = []
    for s in srcs or []:
        kind = str(s.get("kind")).strip().lower() if isinstance(s, dict) else None
        if kind not in KINDS:
            rep.append(f"{label}: unknown light '{str(kind)[:30]}' dropped (use one of {', '.join(KINDS)})")
            continue
        if not (_num(s.get("x")) and _num(s.get("y")) and 0 <= s["x"] <= 1 and 0 <= s["y"] <= 1):
            rep.append(f"{label}: a {kind} light needs x and y between 0 and 1; dropped")
            continue
        e = {"kind": kind, "x": round(float(s["x"]), 3), "y": round(float(s["y"]), 3)}
        if s.get("color") is not None:
            c = _color(s["color"])
            if c is None:
                rep.append(f"{label}: a {kind} light's color must be '#rrggbb' or [r, g, b]; the usual color is used")
            else:
                e["color"] = "#%02x%02x%02x" % c
        if s.get("radius") is not None:
            r = s["radius"]
            if not _num(r) or not RADIUS[0] <= r <= RADIUS[1]:
                rep.append(f"{label}: a {kind} light's radius must be {RADIUS[0]} to {RADIUS[1]}; the usual size is used")
            else:
                e["radius"] = round(float(r), 3)
        good.append(e)
    if len(good) > MAX_SOURCES:
        rep.append(f"{label}: {len(good)} lights; only the first {MAX_SOURCES} are kept")
        good = good[:MAX_SOURCES]
    if good:
        out["sources"] = good
    return out or None


def _key(light, size):
    return (size, json.dumps(light, sort_keys=True))


def _glow_layer(light, size):
    """The static light (glows and beams) as float RGB 0..1, shape (H, W, 3), and the darkness. Cached for the shot."""
    W, H = size
    k = _key(light, size)
    if k in _cache:
        return _cache[k]
    acc = np.zeros((H, W, 3), np.float32)
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    for s in light.get("sources", []):
        kind = s["kind"]
        col = np.array(_color(s.get("color")) or COLORS[kind], np.float32) / 255.0
        cx, cy, rad = s["x"] * W, s["y"] * H, s.get("radius", RADIUS_DEFAULT) * W
        d2 = ((xs - cx) ** 2 + (ys - cy) ** 2) / (rad * rad)
        g = np.exp(-2.2 * d2) * GLOW[kind]
        acc += g[..., None] * col
        if kind in BEAM:                                   # a beam on the floor: from the source down and out, fading away
            m = Image.new("L", (W, H), 0)
            d = ImageDraw.Draw(m)
            if kind == "tv":
                poly = [(cx - .07 * W, cy), (cx + .07 * W, cy), (cx + .42 * W, H), (cx - .42 * W, H)]
            else:
                lean = .26 * W * (1 if s["x"] < .5 else -1)
                poly = [(cx - .10 * W, cy), (cx + .10 * W, cy), (cx + .10 * W + lean, H), (cx - .10 * W + lean, H)]
            d.polygon(poly, fill=255)
            m = m.filter(ImageFilter.GaussianBlur(max(2, W * .02)))
            fade = np.clip(1 - (ys - cy) / max(1.0, H - cy), 0, 1) ** 1.2 * .8 + .2
            acc += (np.asarray(m, np.float32) / 255.0 * fade * BEAM[kind])[..., None] * col
    dark = light.get("dark", DARK_DEFAULT if light.get("sources") else 0.0)
    if len([c for c in _cache if c[0] != "img"]) >= 4:
        _cache.pop(next(c for c in _cache if c[0] != "img"))
    _cache[k] = (np.clip(acc, 0, 1), dark)
    return _cache[k]


GAIN_STEPS = 32            # the TV's flicker is rounded to 1/32 so each level's picture is made once and reused: still a fixed function of time


def _gain_image(light, size, gain_q):
    """The glow at one flicker level as an 8-bit picture (cached with the glow)."""
    key = ("img", _key(light, size), gain_q)
    if key not in _cache:
        glow, _ = _glow_layer(light, size)
        arr = (np.clip(glow * (gain_q / GAIN_STEPS), 0, 1) * 255 + .5).astype(np.uint8)
        if len(_cache) >= 24:
            for k in [k for k in _cache if k[0] == "img"][:8]:
                _cache.pop(k)
        _cache[key] = Image.fromarray(arr, "RGB")
    return _cache[key]


def apply(img, light, now=0.0):
    """The picture with the light on it (a pure function of the picture, the light and `now`). Done with Pillow's own blends on cached
    pictures, so a full-size frame costs a few milliseconds."""
    if not light:
        return img
    W, H = img.size
    _, dark = _glow_layer(light, (W, H))
    rgb = img.convert("RGB")
    if dark:
        ks = (1 - dark, 1 - dark * .85, 1 - dark * .6)
        rgb = rgb.point([min(255, int(round(v * ks[c] / 1.0))) for c in range(3) for v in range(256)])   # a per-colour multiply as a lookup: fast
    gain = 1.0
    if any(s["kind"] == "tv" for s in light.get("sources", [])):
        gain = 1 + FLICKER * math.sin(now * 23.0) * math.sin(now * 7.3 + 1.0)
    out = ImageChops.screen(rgb, _gain_image(light, (W, H), int(round(gain * GAIN_STEPS))))   # screen blend: light adds, never burns out
    return out.convert(img.mode)
