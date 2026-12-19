"""The camera of a shot: how close it is (`wide`, `medium`, `close`) and whether it moves (`slow_push`, `pan_left`, `pan_right`).

`wide` and `medium` are the picture exactly as it has always been drawn, so every old plan (they all say `medium`) is unchanged.
`close` zooms in on the speaker's head. A move starts at the beginning of the shot and ends at its end. Everything is a pure
function of time and the head position, so a second render is identical. Applied to the layered picture (background, props,
characters, weather), before the grain, the effects (punch, shake, label) and the caption, so those never zoom with it.
"""
import math

from PIL import Image

CLOSE_SCALE = 1.6        # how far `close` zooms in
PUSH = 0.12              # `slow_push` ends this much closer than it began
PAN = 0.03               # `pan_*` slides this fraction of the width, either side of the middle
PAN_MIN_SCALE = 1.08     # a pan needs a little zoom, else the picture's edge would show
FOCUS = 0.62             # `close` looks at the head: the window's centre sits this far (0 = middle of frame, 1 = on the head's centre)
LEAD = 0.05              # the timeline's pictures start this early (core/timeline.py LEAD)


def active(cam):
    """Does this camera change the picture at all? (medium or wide, standing still, is today's picture.)"""
    return bool(cam) and (cam.get("shot") == "close" or cam.get("move", "none") != "none")


def _smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def window(cam, p, size, head=None):
    """The part of the picture to show: (left, top, right, bottom) in pixels, or None for the whole picture.
    `p` = how far through the shot, 0 to 1. `head` = (x, y) of the speaker's head in pixels, or None."""
    if not active(cam):
        return None
    W, H = size
    p = max(0.0, min(1.0, p))
    move = cam.get("move", "none")
    scale = CLOSE_SCALE if cam.get("shot") == "close" else 1.0
    if move == "slow_push":
        scale *= 1 + PUSH * _smooth(p)
    elif move in ("pan_left", "pan_right"):
        scale = max(scale, PAN_MIN_SCALE)
    cx, cy = W / 2, H / 2
    if cam.get("shot") == "close" and head:
        cx, cy = cx + (head[0] - cx) * FOCUS, cy + (head[1] - cy) * FOCUS
    if move in ("pan_left", "pan_right"):
        sign = -1 if move == "pan_left" else 1
        cx += sign * (p - 0.5) * 2 * PAN * W              # pan_right: the view slides to the right as the shot goes on
    w, h = W / scale, H / scale
    left = min(max(cx - w / 2, 0.0), W - w)
    top = min(max(cy - h / 2, 0.0), H - h)
    return (left, top, left + w, top + h)


def apply(img, box):
    """Show only `box` of the picture, scaled back up to the full size (None = unchanged)."""
    if box is None:
        return img
    return img.resize(img.size, Image.BICUBIC, box=box)


def track(plan, timings, total):
    """The camera segments of a scene plan: [(start, end, camera)] in seconds. A segment is a run of scenes that share a shot id
    and a camera; it starts when its first line's picture does and ends where the next scene's picture starts."""
    out = []
    for k, sc in enumerate(plan):
        cam, shot = sc.get("camera"), sc.get("shot")
        if not (shot and active(cam)):
            continue
        if out and out[-1][3] == shot and out[-1][4] == k - 1:
            out[-1][4] = k
            continue
        out.append([max(0.0, timings[k][0] - LEAD), 0.0, cam, shot, k])
    res = []
    for a, _, cam, shot, last in out:
        end = max(0.0, timings[last + 1][0] - LEAD) if last + 1 < len(plan) else total
        res.append((a, max(end, a + 1e-6), cam))
    return res


def at(segments, now):
    """(camera, progress) for the segment containing `now`, or None."""
    for a, b, cam in segments:
        if a <= now < b:
            return {"shot": cam.get("shot", "medium"), "move": cam.get("move", "none"), "p": (now - a) / (b - a)}
    return None
