"""Comedy camera effects, applied to the finished picture (after the layers, before the caption).

A shot asks for them:  "fx": [{"type": "punch", "at": 3.2, "scale": 1.3, "hold": 0.6},
                              {"type": "shake", "at": 5.0, "amp": 0.012, "dur": 0.4}]
`at` is seconds from the start of the video. Everything is a pure function of the time, so two renders give identical frames.
"""
import functools
import math

import numpy as np
from PIL import Image, ImageDraw

TYPES = ("punch", "shake", "label")
MAX_PER_SHOT = 6
PUNCH_SCALE = (1.0, 1.6)
PUNCH_DEFAULT, HOLD_DEFAULT, HOLD_MAX = 1.25, 0.6, 3.0
PUNCH_IN, PUNCH_OUT = 0.08, 0.2          # seconds: it snaps in, holds, then eases back
AMP_MAX, AMP_DEFAULT = 0.05, 0.012       # shake size as a fraction of the picture's width
DUR_MAX, DUR_DEFAULT = 2.0, 0.4
LABEL_MAX_TEXT = 24
LABEL_DUR = (0.2, 6.0)
LABEL_DUR_DEFAULT = 1.2
LABEL_POS = ("auto", "top", "middle", "bottom")
LABEL_Y = {"top": .17, "middle": .42, "bottom": .60}   # centre of the label as a fraction of the picture height
LABEL_POP = 0.15                                       # seconds it takes to pop in


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf")


def clean(raw, repairs=None, label="shot"):
    """Plain data in, plain data out. Unknown types and non-numbers are dropped with a note; sizes outside the range are
    refused (not silently clamped) so a plan never says one thing and shows another. Never raises."""
    rep = repairs if repairs is not None else []
    if raw is None:
        return []
    if not isinstance(raw, list):
        rep.append(f"{label}: 'fx' must be a list; ignored")
        return []
    out = []
    for f in raw:
        t = str(f.get("type")).strip().lower() if isinstance(f, dict) else None
        if t not in TYPES:
            rep.append(f"{label}: unknown effect '{str(f.get('type') if isinstance(f, dict) else f)[:30]}' dropped")
            continue
        at = f.get("at")
        if not _num(at) or not 0 <= at <= 3600:
            rep.append(f"{label}: effect '{t}' needs a time 'at' in seconds; dropped")
            continue
        e = {"type": t, "at": round(float(at), 3)}
        if t == "label":
            from core import sign_art
            text = sign_art.clean_text(f.get("text")) if isinstance(f.get("text"), str) else None
            if text is None or len(text) > LABEL_MAX_TEXT:
                rep.append(f"{label}: a label needs 'text' of 1 to {LABEL_MAX_TEXT} characters; dropped")
                continue
            pos = f.get("pos", "auto")
            if pos not in LABEL_POS:
                rep.append(f"{label}: label 'pos' must be one of {', '.join(LABEL_POS)}; using auto")
                pos = "auto"
            e["text"] = text
            if pos != "auto":
                e["pos"] = pos
        spec = ({"dur": LABEL_DUR} if t == "label" else {"scale": PUNCH_SCALE, "hold": (0.0, HOLD_MAX)} if t == "punch" else {"amp": (0.0, AMP_MAX), "dur": (0.05, DUR_MAX)})
        bad = False
        for k, (lo, hi) in spec.items():
            if k in f:
                v = f[k]
                if not _num(v) or not lo <= v <= hi:
                    rep.append(f"{label}: effect '{t}' {k} must be {lo} to {hi}; dropped")
                    bad = True
                    break
                e[k] = round(float(v), 4)
        if not bad:
            out.append(e)
    if len(out) > MAX_PER_SHOT:
        rep.append(f"{label}: too many effects, kept {MAX_PER_SHOT}")
        out = out[:MAX_PER_SHOT]
    return out


def _smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def _phases(at, n):
    s = (int(round(at * 1000)) * 2654435761 + n * 40503 + 12345) & 0xFFFFFFFF
    out = []
    for _ in range(4):
        s = (s * 1664525 + 1013904223) & 0xFFFFFFFF
        out.append(2 * math.pi * s / 2 ** 32)
    return out


def at_time(fxs, now):
    """The combined effect at `now`: {"scale", "dx", "dy", "labels"} (dx/dy are fractions of the picture's width; each label is
    {"text", "age", "pos"}), or None when nothing is happening."""
    scale, dx, dy, labels, live = 1.0, 0.0, 0.0, [], False
    for n, f in enumerate(fxs or ()):
        t = now - f["at"]
        if t < 0:
            continue
        if f["type"] == "label":
            if t <= f.get("dur", LABEL_DUR_DEFAULT):
                labels.append({"text": f["text"], "age": t, "pos": f.get("pos", "auto")})
                live = True
        elif f["type"] == "punch":
            hold = f.get("hold", HOLD_DEFAULT)
            if t > PUNCH_IN + hold + PUNCH_OUT:
                continue
            p = _smooth(t / PUNCH_IN) if t < PUNCH_IN + hold else 1 - _smooth((t - PUNCH_IN - hold) / PUNCH_OUT)
            scale = max(scale, 1 + (f.get("scale", PUNCH_DEFAULT) - 1) * p)
            live = True
        else:
            dur = f.get("dur", DUR_DEFAULT)
            if t > dur:
                continue
            env = (1 - t / dur) ** 2 * f.get("amp", AMP_DEFAULT)
            a, b, c, d = _phases(f["at"], n)
            dx += env * (0.6 * math.sin(2 * math.pi * 11 * t + a) + 0.4 * math.sin(2 * math.pi * 17 * t + b))
            dy += env * (0.6 * math.sin(2 * math.pi * 13 * t + c) + 0.4 * math.sin(2 * math.pi * 19 * t + d))
            live = True
    return {"scale": scale, "dx": dx, "dy": dy, "labels": labels} if live else None


# ---------------------------------------------------------------- labels (words that pop up over the picture)
@functools.lru_cache(maxsize=64)
def label_image(text, width):
    """The label as an RGBA picture for a picture `width` pixels wide: bold letters with a dark outline, on two lines if long."""
    from core import engine
    d = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    size = max(12, int(width * .11))
    while True:
        font = engine.load_font(size)
        words, lines, cur = text.split(" "), [], ""
        for w in words:
            trial = (cur + " " + w).strip()
            if cur and d.textlength(trial, font=font) > width * .86:
                lines.append(cur); cur = w
            else:
                cur = trial
        lines.append(cur)
        widest = max(d.textlength(ln, font=font) for ln in lines)
        if (widest <= width * .9 and len(lines) <= 2) or size <= 12:
            break
        size = int(size * .9)
    stroke, lh = max(2, size // 9), int(size * 1.15)
    img = Image.new("RGBA", (int(widest) + 4 * stroke + 8, lh * len(lines) + 4 * stroke + 8), (0, 0, 0, 0))
    dd = ImageDraw.Draw(img)
    y = img.height // 2 - lh * (len(lines) - 1) // 2
    for ln in lines:
        dd.text((img.width // 2, y), ln, font=font, fill=(255, 230, 90), anchor="mm", stroke_width=stroke, stroke_fill=(50, 25, 15))
        y += lh
    return img


def label_box(text, size, pos):
    """(left, top, right, bottom) in pixels of a label at one of the LABEL_Y places."""
    W, H = size
    img = label_image(text, W)
    cx, cy = W // 2, int(H * LABEL_Y[pos])
    return (cx - img.width // 2, cy - img.height // 2, cx + img.width // 2, cy + img.height // 2)


def place_label(text, size, pos="auto", heads=(), caption_box=None):
    """Which place a label takes. An explicit `pos` is kept. `auto` picks the place covering no head (and as little of the caption
    as possible); the first of top, middle, bottom wins a tie. `heads` and `caption_box` are boxes in pixels."""
    if pos in LABEL_Y:
        return pos
    def cost(p):
        b = label_box(text, size, p)
        c = sum(_overlap(b, h) / max(1.0, _area(h)) for h in heads) * 10
        return c + (_overlap(b, caption_box) / max(1.0, _area(b)) if caption_box else 0)
    return min(("top", "middle", "bottom"), key=cost)


def _area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _overlap(a, b):
    return _area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def apply(img, tf):
    """Zoom into the centre (punch), slide the picture (shake; edges are repeated, never black), then pop up the labels
    (their `pos` must already be a real place: the engine resolves `auto` with place_label)."""
    if not tf:
        return img
    scale, dx, dy = tf["scale"], tf["dx"], tf["dy"]
    W, H = img.size
    px, py = int(round(dx * W)), int(round(dy * W))
    if px or py:
        m = max(abs(px), abs(py))
        a = np.pad(np.asarray(img), ((m, m), (m, m), (0, 0)), mode="edge")
        a = a[m - py:m - py + H, m - px:m - px + W]
        img = Image.fromarray(np.ascontiguousarray(a))
    if scale > 1.0005:
        cw, ch = W / scale, H / scale
        x0, y0 = (W - cw) / 2, (H - ch) / 2
        img = img.resize((W, H), Image.BICUBIC, box=(x0, y0, x0 + cw, y0 + ch))
    for lb in tf.get("labels") or ():
        pic = label_image(lb["text"], W)
        u = min(1.0, lb["age"] / LABEL_POP)
        k = 0.4 + 0.6 * _smooth(u) + 0.12 * math.sin(math.pi * u)          # pops in, overshoots a little, settles
        if k != 1.0:
            pic = pic.resize((max(1, int(pic.width * k)), max(1, int(pic.height * k))), Image.LANCZOS)
        cx, cy = W // 2, int(H * LABEL_Y[lb["pos"] if lb["pos"] in LABEL_Y else "top"])
        img.paste(pic, (cx - pic.width // 2, cy - pic.height // 2), pic)
    return img
