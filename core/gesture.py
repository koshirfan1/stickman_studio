"""Gestures of the three code-drawn characters: where the hands go (the arms bend to reach them).

Only used when a shot has a `gesture` list: [{"at": 8.0, "pose": "point"}, ...] (seconds from the START of the video, like fx). Before the
first beat, and for everyone who is not speaking, the arms do what they always did, so older plans are hashed and drawn as before.
A pose stays until the next beat; "down" brings the arms back to rest. Poses are drawn for the upper body first (they are the ones a
close-up shows); legs and walking are not part of this.
"""
import math

POSES = ("down", "point", "wide", "head", "belly", "wave")
MAX_BEATS = 12


def known(pose):
    return isinstance(pose, str) and pose in POSES


def clean(raw, repairs=None, label="shot"):
    """[{"at": seconds, "pose": id}] -> the beats that make sense, sorted by time; anything else is dropped with a note. Never raises."""
    rep = repairs if repairs is not None else []
    if raw is None:
        return []
    if not isinstance(raw, list):
        rep.append(f"{label}: 'gesture' must be a list; ignored")
        return []
    out = []
    for b in raw:
        at = b.get("at") if isinstance(b, dict) else None
        pose = str(b.get("pose")).strip().lower() if isinstance(b, dict) and b.get("pose") is not None else None
        if isinstance(at, bool) or not isinstance(at, (int, float)) or not 0 <= at <= 3600 or at != at:
            rep.append(f"{label}: a gesture beat needs a time 'at' in seconds; dropped")
        elif not known(pose):
            rep.append(f"{label}: unknown gesture '{str(pose)[:30]}' dropped (use one of {', '.join(POSES)})")
        else:
            out.append({"at": round(float(at), 3), "pose": pose})
    out.sort(key=lambda b: b["at"])
    if len(out) > MAX_BEATS:
        rep.append(f"{label}: {len(out)} gesture beats; only the first {MAX_BEATS} are kept")
        out = out[:MAX_BEATS]
    return out


def at(beats, now):
    """The pose at second `now`: the latest beat that has started, or None before the first (the arms do what they always did)."""
    pose = None
    for b in beats or ():
        if b["at"] <= now:
            pose = b["pose"]
        else:
            break
    return pose if known(pose) else None


BOX = (460, 700)                           # the design box of one character (core/storybook.py CW, CH)
MARGIN = 32                                # a hand never gets closer to the edge of its box than this (hand radius + outline)


def hand(pose, s, sx, sy, cx, head, ttop, th, bw, h, i):
    """Where the hand of arm `s` (-1 left, +1 right) goes, in design units. `head` = (hy, hrx, hry). Always inside the design box."""
    x, y = _target(pose, s, sx, sy, cx, head, ttop, th, bw, h, i)
    return min(max(x, MARGIN), BOX[0] - MARGIN), min(max(y, MARGIN), BOX[1] - MARGIN)


def _target(pose, s, sx, sy, cx, head, ttop, th, bw, h, i):
    hy, hrx, hry = head
    if pose == "point":                      # the right arm points out and a little up, the left rests
        return (sx + 135, sy - 35) if s > 0 else (sx - 18, sy + 182 * h)
    if pose == "wide":                       # both arms thrown out
        return sx + s * 150, sy - 45
    if pose == "head":                       # both hands on the head
        return cx + s * hrx * .8, hy - hry * .5
    if pose == "belly":
        return cx + s * bw * .38, ttop + th * .72
    if pose == "wave":                       # the right arm up, waving; the left rests
        return (sx + 70 + math.sin(i * .55) * 28, sy - 165) if s > 0 else (sx - 18, sy + 182 * h)
    return sx + s * 18, sy + 182 * h         # down
