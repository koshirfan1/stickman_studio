"""Props of a shot: each entry is a plain id ("prop.bench", today's behaviour: a fixed slot in the back row) or an object
that places and moves the prop freely:

    {"id": "prop.girl_walking_away", "x": .72, "y": .80, "height": .26,
     "path": [{"t": 7.45, "x": .72, "y": .80, "scale": 1.0}, {"t": 10.19, "x": .90, "y": .62, "scale": .5, "ease": "out"}],
     "bob": .004, "shadow": true, "visible": [7.45, 10.19], "swap": {"at": 9.35, "to": "prop.broken_heart"}}

x, y = fraction of the frame (y is the feet line); height = fraction of the frame height (beats the size class);
t, visible and swap.at = seconds from the start of the video. Pure functions: no drawing, no files.
"""
import math

SIGN_ID = "prop.sign"       # a sign with words on it, drawn by code (core/sign_art.py): {"id": "prop.sign", "text": "SALE", ...}
SIGN_ALIASES = ("prop.sign", "sign")

MAX_OBJECT_PROPS = 8        # animated props per shot (plain ids keep the old limit of vocab.MAX_PROPS_PER_SHOT)
MAX_KEYFRAMES = 24
EASES = ("linear", "in", "out", "inout")
BOB_HZ = 1.8                # a walking or floating prop bobs this many times a second


def prop_id(p):
    """The id of a prop entry (plain string or object); '' for anything else."""
    return p if isinstance(p, str) else str(p.get("id") or "") if isinstance(p, dict) else ""


def is_sign(p):
    """True for a sign entry (an object whose id is the sign)."""
    return isinstance(p, dict) and str(p.get("id") or "").strip().lower() in SIGN_ALIASES


def ids(props, swaps=True):
    """Every prop id a shot needs drawn from the library, in order, without repeats. swaps=True includes the picture a prop
    swaps to. A sign is drawn by code, so it is never in this list."""
    out = []
    for p in props or ():
        for pid in (prop_id(p), (p.get("swap") or {}).get("to") if swaps and isinstance(p, dict) and isinstance(p.get("swap"), dict) else ""):
            if pid and pid != SIGN_ID and pid not in out:
                out.append(pid)
    return out


def plain(props):
    """The plain-id entries (they stand in the back row exactly as before)."""
    return [p for p in props or () if isinstance(p, str)]


def is_slot(p):
    """True for a back-row prop pinned to one place by the set lock: {"id": ..., "slot": n} (core/set_dressing.py).
    A plan never carries this: clean_object() does not keep a "slot" key."""
    return isinstance(p, dict) and isinstance(p.get("slot"), int)


def objects(props):
    return [p for p in props or () if isinstance(p, dict) and not is_slot(p)]


def back_row(props, count):
    """[(slot, id)] for the back-row props of a shot. Pinned entries keep their slot. Plain ids are handed out by size:
    the smallest prop gets the best-seen spot (a book hidden behind a character is lost); tall props show anyway."""
    from core.assets import prop_art
    pinned = [(p["slot"], prop_id(p)) for p in props or () if is_slot(p) and 0 <= p["slot"] < count]
    if pinned:
        return sorted(pinned)
    shown = sorted(list(dict.fromkeys(plain(props)))[:count], key=lambda p: prop_art.SIZES.index(prop_art.size_of(p)))
    return list(enumerate(shown))


def _num(v, lo, hi):
    """A finite number clamped to [lo, hi], else None (a bool is not a number here)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return max(lo, min(hi, float(v)))


def _clean_sign(raw, resolve, repairs, label):
    from core import sign_art
    text = sign_art.clean_text(raw.get("text"))
    if text is None:
        repairs.append(f"{label}: a sign needs 'text' of 1 to {sign_art.MAX_TEXT} characters; dropped")
        return None
    out = clean_object(dict(raw, id="__sign__"), lambda v: SIGN_ID if v == "__sign__" else resolve(v), repairs, label)
    out["text"] = text
    return out


def clean_object(raw, resolve, repairs, label):
    """Validate one prop object from a plan (written by a person or the AI). Returns the clean object or None.
    resolve(value) -> a known prop id or None. Problems that can be mended are mended and noted in `repairs`; a prop
    whose id is unknown is dropped. Times are never invented: a bad keyframe is dropped, not guessed."""
    if is_sign(raw):
        return _clean_sign(raw, resolve, repairs, label)
    pid = resolve(raw.get("id"))
    if pid is None:
        repairs.append(f"{label}: unknown prop '{str(raw.get('id'))[:40]}' dropped")
        return None
    out = {"id": pid}
    for key, lo, hi in (("x", -.5, 1.5), ("y", -.5, 1.5), ("height", .02, 1.0), ("bob", 0.0, .05)):
        if key in raw:
            v = _num(raw[key], lo, hi)
            if v is None:
                repairs.append(f"{label}: '{key}' of {pid} must be a number; ignored")
            else:
                out[key] = round(v, 4)
    if "shadow" in raw:
        if isinstance(raw["shadow"], bool):
            out["shadow"] = raw["shadow"]
        else:
            repairs.append(f"{label}: 'shadow' of {pid} must be true or false; ignored")
    if raw.get("ease") in EASES:
        out["ease"] = raw["ease"]
    vis = raw.get("visible")
    if vis is not None:
        a = _num(vis[0], 0, 36000) if isinstance(vis, (list, tuple)) and len(vis) == 2 else None
        b = _num(vis[1], 0, 36000) if a is not None else None
        if b is None or b < a:
            repairs.append(f"{label}: 'visible' of {pid} must be [start, end] in seconds; ignored")
        else:
            out["visible"] = [round(a, 3), round(b, 3)]
    swap = raw.get("swap")
    if swap is not None:
        at = _num(swap.get("at"), 0, 36000) if isinstance(swap, dict) else None
        to = resolve(swap.get("to")) if isinstance(swap, dict) else None
        if at is None or to is None:
            repairs.append(f"{label}: 'swap' of {pid} needs a time ('at') and a known prop ('to'); ignored")
        else:
            out["swap"] = {"at": round(at, 3), "to": to}
    path = raw.get("path")
    if path is not None:
        frames = []
        for k in path if isinstance(path, list) else []:
            t = _num(k.get("t"), 0, 36000) if isinstance(k, dict) else None
            if t is None:
                repairs.append(f"{label}: a keyframe of {pid} has no valid time 't'; dropped")
                continue
            fr = {"t": round(t, 3)}
            for key, lo, hi in (("x", -.5, 1.5), ("y", -.5, 1.5), ("scale", .01, 4.0)):
                if key in k:
                    v = _num(k[key], lo, hi)
                    if v is not None:
                        fr[key] = round(v, 4)
            if k.get("ease") in EASES:
                fr["ease"] = k["ease"]
            frames.append(fr)
        if len(frames) > MAX_KEYFRAMES:
            repairs.append(f"{label}: {pid} has too many keyframes, kept {MAX_KEYFRAMES}")
            frames = frames[:MAX_KEYFRAMES]
        if frames:
            out["path"] = sorted(frames, key=lambda f: f["t"])
        elif path:
            repairs.append(f"{label}: the path of {pid} had no usable keyframe; ignored")
    return out


# ---------------------------------------------------------------- motion (used by the renderer and the layout checks)
def _ease(u, kind):
    u = max(0.0, min(1.0, u))
    if kind == "in":
        return u * u
    if kind == "out":
        return 1 - (1 - u) * (1 - u)
    if kind == "inout":
        return 3 * u * u - 2 * u ** 3
    return u


def state_at(obj, now, default_xy=(.5, .75)):
    """Where a prop object is at second `now`: {"id", "x", "y", "scale", "visible"}. The picture shown is the prop's own id,
    or its swap target from swap.at on. Before the first keyframe the prop waits at it, after the last it stays there.
    A keyframe without x, y or scale keeps the value of the keyframe before it (the object's own x, y, then 1)."""
    x0 = obj.get("x", default_xy[0])
    y0 = obj.get("y", default_xy[1])
    frames, cur = [], {"x": x0, "y": y0, "scale": 1.0}
    for k in obj.get("path") or ():
        cur = {"x": k.get("x", cur["x"]), "y": k.get("y", cur["y"]), "scale": k.get("scale", cur["scale"])}
        frames.append((k["t"], cur["x"], cur["y"], cur["scale"], k.get("ease") or obj.get("ease") or "linear"))
    if not frames:
        x, y, s = x0, y0, 1.0
    elif now <= frames[0][0]:
        _, x, y, s, _ = frames[0]
    elif now >= frames[-1][0]:
        _, x, y, s, _ = frames[-1]
    else:
        i = max(j for j in range(len(frames) - 1) if frames[j][0] <= now)
        a, b = frames[i], frames[i + 1]
        u = _ease((now - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 1.0, b[4])      # the ease of the keyframe the prop moves TO
        x, y, s = (a[1] + (b[1] - a[1]) * u, a[2] + (b[2] - a[2]) * u, a[3] + (b[3] - a[3]) * u)
    vis = obj.get("visible")
    swap = obj.get("swap") or {}
    shown = swap["to"] if swap and now >= swap["at"] else obj["id"]
    return {"id": shown, "x": x, "y": y, "scale": s, "visible": not vis or vis[0] <= now <= vis[1]}


def in_front(a, b):
    """Is placed prop `a` (id, y, shadow) drawn in front of `b`? Things that stand on the ground are ordered by their feet line (the
    one lower in the picture is nearer); things that fly or float (shadow: false) are in the air, so they are always in front of the
    ones on the ground: a ball is never hidden by the person who hit it."""
    key = lambda o: (o.get("floating", False), o["y"])      # noqa: E731
    return key(a) > key(b)


def bob_offset(obj, now):
    """Vertical shift in fractions of the frame height (a small sine; 0 when the prop does not bob)."""
    amp = obj.get("bob") or 0.0
    return amp * math.sin(2 * math.pi * BOB_HZ * now) if amp else 0.0


def first_moment(props, default):
    """The second at which a picture of the shot (a thumbnail) shows its moving props at the start of their motion; `default`
    when no prop has a time."""
    times = []
    for o in objects(props):
        if o.get("path"):
            times.append(o["path"][0]["t"])
        elif o.get("visible"):
            times.append(o["visible"][0])
    return min(times) if times else default


def times(o):
    """[(what, seconds)] a prop object says about time: its keyframes, its visible range and its swap."""
    out = [(f"path keyframe {k['t']}", k["t"]) for k in o.get("path") or []]
    out += [(f"visible {t}", t) for t in o.get("visible") or []]
    if o.get("swap"):
        out.append((f"swap at {o['swap']['at']}", o["swap"]["at"]))
    return out


def coords(o):
    """[(value, 'x' | 'y')] of every position a prop object names."""
    out = [(o[k], k) for k in ("x", "y") if k in o]
    for kf in o.get("path") or []:
        out += [(kf[k], k) for k in ("x", "y") if k in kf]
    return out
