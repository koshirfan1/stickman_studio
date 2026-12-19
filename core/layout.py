"""Where things land in a picture: the characters, the caption and the props of a shot, as boxes in pixels.

The Reviewer asks this module before a video is rendered, so layout problems (a caption over a face, two characters
standing on each other, a prop hidden behind the cast) are found from the renderer's OWN numbers, never from guesses.
It uses the constants and the picture helpers of core.storybook, so it cannot drift away from what is really drawn;
tests/test_layout.py also draws real frames and checks that these boxes match them.

A box is (left, top, right, bottom). Characters use the box of the pixels that are really drawn (not the empty design
canvas around them).
"""
import functools

import numpy as np
from PIL import Image, ImageDraw

from core import engine, storybook as sb
from core.agents import vocab

ORIGINAL_CAST = {"chacha": 0, "gulu": 1, "khala": 2}      # hand-drawn with the rig; every other character is a vector drawing
HEAD_PART = .38                                          # the top part of a character that counts as the face


@functools.lru_cache(maxsize=4)
def _renderer(width, height, cap_scale=1.0):
    return engine.make_renderer(int(width), int(height), "", "", True, {"look": "storybook"}, cap_scale)


def shot_cast(cast_present, speaker):
    """The characters the renderer draws for a shot, in drawing order (speaker first, at most 3)."""
    known = list(vocab.CAST)
    chosen = list(dict.fromkeys(c for c in (cast_present or ()) if c in known))
    if speaker in known and speaker not in chosen:
        chosen.insert(0, speaker)
    if speaker in chosen:
        chosen = [speaker] + [c for c in chosen if c != speaker]
    return chosen[:len(sb.SELECTED_POSITIONS)]


def character_boxes(cast_present, speaker, size):
    """[{"id", "box", "head"}] for the characters of a shot (a character with no drawing is left out)."""
    W, H = size
    R = _renderer(W, H)
    out = []
    for cid, (x, y, scale) in zip(shot_cast(cast_present, speaker), sb.SELECTED_POSITIONS):
        ps = (H / 1920.0) * 1.35 * scale
        pic = R._static_char(ORIGINAL_CAST[cid], ps, 0, False) if cid in ORIGINAL_CAST else R._character_picture(cid, ps)
        bb = pic.getchannel("A").getbbox() if pic is not None else None
        if not bb:
            continue
        left, top = int(x * W - pic.width / 2), int(y * H - int(sb.GY * ps))
        box = (left + bb[0], top + bb[1], left + bb[2], top + bb[3])
        out.append({"id": cid, "box": box, "head": (box[0], box[1], box[2], box[1] + int((box[3] - box[1]) * HEAD_PART))})
    return out


def caption_box(text, size, cap_scale=1.0):
    """{"lines": n, "box": ...} for a caption as the renderer wraps it, or None for no text."""
    if not str(text or "").strip():
        return None
    W, H = size
    R = _renderer(W, H, cap_scale)
    d = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    lines = R.wrap(d, str(text), R.Fc, W - R.r(sb.CAPTION_SIDE))
    if not lines:
        return None
    y, step = int(H * sb.CAPTION_Y[0 if R.vertical else 1]), R.r(sb.CAPTION_STEP)
    widest = max(d.textlength(ln, font=R.Fc) for ln in lines)
    return {"lines": len(lines), "box": ((W - widest) / 2, y - step / 2, (W + widest) / 2, y + (len(lines) - 1) * step + step / 2)}


def prop_boxes(props, size):
    """[{"id", "box"}] for the props of a shot that have a drawing, placed exactly like StorybookRenderer.layer_props."""
    from core.assets import prop_art
    W, H = size
    R = _renderer(W, H)
    out = []
    shown = sorted(list(dict.fromkeys(p for p in props or () if isinstance(p, str)))[:len(sb.PROP_SLOTS)], key=lambda p: prop_art.SIZES.index(prop_art.size_of(p)))
    for k, pid in enumerate(shown):
        pic = R._prop_picture(pid)
        if pic is None:
            continue
        x, y = sb.PROP_SLOTS[k]
        edge = pic.width // 2 + int(.02 * W)
        fx, fy = max(edge, min(W - edge, int(x * W))), int(y * H)
        out.append({"id": pid, "box": (fx - pic.width // 2, fy - pic.height, fx - pic.width // 2 + pic.width, fy)})
    return out


def placed_prop_boxes(props, now, size):
    """[{"id", "src", "box", "y"}] for the placed props (objects) that are visible at second `now`, where the renderer draws them
    (id = the picture shown then, src = the prop's own id; y = its feet line, a bigger y is in front)."""
    from core import props_plan
    W, H = size
    R = _renderer(W, H)
    out = []
    for o in props_plan.objects(props):
        st = props_plan.state_at(o, now)
        if not st["visible"] or st["scale"] <= 0:
            continue
        pic = R._free_picture(st["id"], o.get("height"), st["scale"], o.get("text")) or R._free_picture(o["id"], o.get("height"), st["scale"], o.get("text"))
        if pic is None:
            continue
        y = st["y"] + props_plan.bob_offset(o, now)
        left, bottom = int(st["x"] * W) - pic.width // 2, int(y * H)
        out.append({"id": st["id"], "src": o["id"], "box": (left, bottom - pic.height, left + pic.width, bottom), "y": y,
                    "floating": o.get("shadow") is False})
    return out


# ---------------------------------------------------------------- measuring
def area(box):
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def overlap(a, b):
    """Area where two boxes cover each other."""
    return area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def covered_fraction(box, others, size):
    """How much of `box` lies under the union of the other boxes (0..1); the others may overlap each other."""
    W, H = size
    step = max(2, int(min(W, H) / 120))
    x0, y0, x1, y1 = (int(max(0, v)) for v in box)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    mine = np.zeros(((y1 - y0 + step - 1) // step, (x1 - x0 + step - 1) // step), dtype=bool)
    hit = mine.copy()
    mine[:] = True
    for o in others:
        ox0, oy0 = max(x0, int(o[0])) - x0, max(y0, int(o[1])) - y0
        ox1, oy1 = min(x1, int(o[2])) - x0, min(y1, int(o[3])) - y0
        if ox1 > ox0 and oy1 > oy0:
            hit[oy0 // step:(oy1 + step - 1) // step, ox0 // step:(ox1 + step - 1) // step] = True
    return float(hit.sum()) / float(mine.sum())


def outside_fraction(box, size):
    """Share of the box that is outside the picture (0..1)."""
    W, H = size
    inside = overlap(box, (0, 0, W, H))
    total = area(box)
    return 0.0 if total <= 0 else 1.0 - inside / total
