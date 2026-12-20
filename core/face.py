"""Faces of the three code-drawn characters: mouth shapes, brows, eyes, and a small list of named expressions.

Only used when asked for: the brief says `faces: "expressive"`, or a shot has an `expression` list. Otherwise `draw_char` draws the
face it always drew (see core/storybook.py), so older plans are hashed and rendered exactly as before.

A face is a preset: how wide the eyes are, how big the pupils, how the brows slope, and the mouth at rest and while talking.
While talking, the mouth follows the voice level in steps and alternates between two shapes by frame number (no randomness:
the same frame is always the same picture). The twelve static picture characters have no faces to change (they stay as they are).
"""
import math

# the mouth shapes (drawn in `mouth`)
MOUTHS = ("closed", "small", "wide", "oh", "teeth", "smile", "frown", "grin")

# eye openness 0 (shut) .. 1.35 (wide), pupil size factor, brow = (height lift, inner end drop, outer end drop) in design units
# rest = mouth when silent; talk = (quiet, middle, loud) mouth shapes when talking; the middle one alternates with `small`
FACES = {
    "neutral":   dict(eye=1.00, pupil=1.0, brow=(12, 0, 0),    rest="smile", talk=("small", "small", "wide")),
    "happy":     dict(eye=0.85, pupil=1.1, brow=(16, -2, 2),   rest="grin",  talk=("smile", "grin", "wide")),
    "sad":       dict(eye=0.80, pupil=1.0, brow=(10, -14, 6),  rest="frown", talk=("frown", "small", "oh")),
    "angry":     dict(eye=0.80, pupil=0.8, brow=(2, 14, -6),   rest="frown", talk=("teeth", "teeth", "wide")),
    "surprised": dict(eye=1.35, pupil=0.7, brow=(30, -3, -3),  rest="oh",    talk=("oh", "oh", "wide")),
    "scared":    dict(eye=1.30, pupil=0.6, brow=(26, -12, 4),  rest="oh",    talk=("small", "oh", "wide")),
    "thinking":  dict(eye=0.90, pupil=1.0, brow=(18, -4, 6),   rest="closed", talk=("closed", "small", "small")),
    "shy":       dict(eye=0.70, pupil=1.1, brow=(14, -8, 4),   rest="smile", talk=("smile", "small", "small")),
    "smug":      dict(eye=0.60, pupil=1.0, brow=(10, 4, -2),   rest="smile", talk=("smile", "grin", "grin")),
    "deadpan":   dict(eye=0.55, pupil=1.0, brow=(6, 0, 0),     rest="closed", talk=("closed", "small", "small")),
    "shout":     dict(eye=1.10, pupil=0.7, brow=(4, 12, -4),   rest="teeth", talk=("wide", "wide", "wide")),
    "laugh":     dict(eye=0.45, pupil=1.0, brow=(20, -4, 4),   rest="grin",  talk=("grin", "wide", "wide")),
}
IDS = tuple(FACES)
MAX_BEATS = 12
MOUTH_RED, TEETH, TONGUE = (112, 22, 32), (252, 250, 245), (226, 100, 110)


def known(face):
    return isinstance(face, str) and face in FACES


def preset_for(emotion):
    """The face of a shot's emotion (every emotion id is also a face id)."""
    return emotion if known(emotion) else "neutral"


def clean(raw, repairs=None, label="shot"):
    """[{"at": seconds, "face": id}] -> the beats that make sense, sorted by time. Anything else is dropped with a note. Never raises."""
    rep = repairs if repairs is not None else []
    if raw is None:
        return []
    if not isinstance(raw, list):
        rep.append(f"{label}: 'expression' must be a list; ignored")
        return []
    out = []
    for b in raw:
        at = b.get("at") if isinstance(b, dict) else None
        face = str(b.get("face")).strip().lower() if isinstance(b, dict) and b.get("face") is not None else None
        if isinstance(at, bool) or not isinstance(at, (int, float)) or not 0 <= at <= 3600 or at != at:
            rep.append(f"{label}: an expression beat needs a time 'at' in seconds; dropped")
        elif not known(face):
            rep.append(f"{label}: unknown face '{str(face)[:30]}' dropped (use one of {', '.join(IDS)})")
        else:
            out.append({"at": round(float(at), 3), "face": face})
    out.sort(key=lambda b: b["at"])
    if len(out) > MAX_BEATS:
        rep.append(f"{label}: {len(out)} expression beats; only the first {MAX_BEATS} are kept")
        out = out[:MAX_BEATS]
    return out


def at(base, beats, now):
    """The face id on screen at second `now`: the latest beat that has started, else the shot's own face."""
    face = base
    for b in beats or ():
        if b["at"] <= now:
            face = b["face"]
        else:
            break
    return face if known(face) else "neutral"


def talk_shape(spec, level, i):
    """The mouth shape for a talking frame: three steps by voice level, the middle one alternating with `small`, by frame."""
    quiet, mid, loud = spec["talk"]
    if level < .12:
        return quiet
    if level < .45:
        return mid if (i // 3) % 2 == 0 else "small"
    return loud


def mouth(ink, shape, cx, my, hrx, level, skin):
    """Draw one mouth shape centred on (cx, my). `level` (0..1) opens the open shapes a little more."""
    w = hrx * .24
    dk = tuple(int(c * .6) for c in skin[:3])
    if shape == "closed":
        ink.line((cx - w * .8, my), (cx + w * .8, my), 5, dk)
    elif shape == "smile":
        ink.arc(cx, my - 6, w, hrx * .16, 15, 165, 5, dk)
    elif shape == "frown":
        ink.arc(cx, my + 12, w * .9, hrx * .13, 195, 345, 5, dk)
    elif shape == "small":
        ink.ell(cx, my + 4, w * .62, 6 + level * 8, MOUTH_RED)
    elif shape == "oh":
        r = hrx * (.11 + .04 * level)
        ink.ell(cx, my + r * .6, r * .9, r * 1.1, MOUTH_RED)
    elif shape == "wide":
        op = (14 + level * 32) * (hrx / 95)
        ink.ell(cx, my + op / 2, w * 1.0, op / 2 + 2, MOUTH_RED)
        ink.ell(cx, my + op * .78, w * .55, op * .2, TONGUE, line=False)
    elif shape == "teeth":
        ink.rr(cx - w * 1.05, my - 2, cx + w * 1.05, my + 14 + level * 10, 5, MOUTH_RED)
        ink.rr(cx - w * .95, my, cx + w * .95, my + 8, 3, TEETH, line=False)
    elif shape == "grin":
        ink.rr(cx - w * 1.25, my - 5, cx + w * 1.25, my + 15 + level * 10, 9, MOUTH_RED)
        ink.rr(cx - w * 1.15, my - 3, cx + w * 1.15, my + 7, 5, TEETH, line=False)


def draw_eyes_brows(ink, sp, cx, hy, hrx, hry, face, blink, look):
    """Brows and eyes of one character (the head is drawn by the caller). Stays inside the head."""
    spec = FACES[face if known(face) else "neutral"]
    skin, hair = sp["skin"], sp["hair"]
    ey = hy - hry * .1
    lift, inner, outer = (v * hrx / 95 for v in spec["brow"])
    for s in (-1, 1):
        ex = cx + s * hrx * .38
        rx_ = hrx * .2
        ry_ = hrx * .24 * spec["eye"]
        if blink or spec["eye"] < .2:
            ink.line((ex - rx_, ey + 4), (ex + rx_, ey + 4), 4, tuple(int(c * .65) for c in skin[:3]))
        else:
            ink.ell(ex, ey, rx_, max(3.0, ry_), (252, 250, 245))
            pr = hrx * .095 * spec["pupil"]
            ink.ell(ex + look, ey + 2, pr, pr, (30, 22, 20), line=False)
            ink.ell(ex + look + 3, ey - 2, 3.2, 3.2, (255, 255, 255), line=False)
            if spec["eye"] < .9:        # a heavy lid: the skin covers the top of the eye
                cover = ry_ * (1 - spec["eye"]) * 1.3
                ink.rr(ex - rx_ - 2, ey - ry_ - 3, ex + rx_ + 2, ey - ry_ + cover * 2, 3, skin, line=False)
                ink.line((ex - rx_, ey - ry_ + cover * 2), (ex + rx_, ey - ry_ + cover * 2), 4, tuple(int(c * .6) for c in skin[:3]))
        by = ey - max(ry_, 6) - lift
        inner_pt = (ex - s * rx_ * 1.05, by + inner)
        outer_pt = (ex + s * rx_ * 1.05, by + outer)
        ink.line(outer_pt, inner_pt, 7, hair)


def draw_mouth(ink, sp, cx, hy, hrx, hry, face, i, e, talk):
    """The mouth of one character: the preset's rest shape, or while talking a shape that follows the voice level `e`."""
    spec = FACES[face if known(face) else "neutral"]
    skin = sp["skin"]
    my = hy + hry * .5
    level = max(0.0, min(1.0, float(e)))
    shape = talk_shape(spec, level, i) if talk else spec["rest"]
    mouth(ink, shape, cx, my, hrx, level if talk else 0.0, skin)
