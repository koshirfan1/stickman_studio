"""The "sign" prop: a board on a post with a few words on it, drawn by code (no library file). Used for sign gags
("SALE", "WET FLOOR"). It is a normal prop object in a shot: {"id": "prop.sign", "text": "SALE", "x": .7, "y": .8, ...}."""
import functools
import re

from PIL import Image, ImageDraw

MAX_TEXT = 24
BASE_H = 512            # drawn once at this height, then resized (like every other prop)
BOARD = (250, 236, 190)
EDGE = (70, 44, 28)
POST = (120, 80, 50)
INK = (60, 30, 20)


def clean_text(v):
    """Words for a sign: single spaces, no control characters. None for anything that is not 1..MAX_TEXT characters of text."""
    if not isinstance(v, str):
        return None
    t = re.sub(r"\s+", " ", "".join(ch for ch in v if ch.isprintable() or ch.isspace())).strip()
    return t if 1 <= len(t) <= MAX_TEXT else None


def _font(size):
    from core import engine
    return engine.load_font(size)


def _lines(text, d, font, max_w):
    words, lines, cur = text.split(" "), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if cur and d.textlength(trial, font=font) > max_w:
            lines.append(cur); cur = w
        else:
            cur = trial
    return lines + [cur]


@functools.lru_cache(maxsize=64)
def base_image(text):
    """The sign at full size, trimmed; its bottom edge is the ground."""
    scratch = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    size = 120
    while True:
        font = _font(size)
        lines = _lines(text, scratch, font, 520)
        widest = max(scratch.textlength(ln, font=font) for ln in lines)
        if (widest <= 520 and len(lines) <= 2) or size <= 40:
            break
        size -= 8
    pad, lh = 34, int(size * 1.2)
    bw, bh = int(widest) + 2 * pad, lh * len(lines) + 2 * pad
    post_h, post_w = int(BASE_H - bh), max(18, bw // 12)
    if post_h < 60:
        post_h = 60
    img = Image.new("RGBA", (bw, bh + post_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle([bw // 2 - post_w // 2, bh - 6, bw // 2 + post_w // 2, bh + post_h - 1], fill=POST, outline=EDGE, width=4)
    d.rounded_rectangle([0, 0, bw - 1, bh - 1], radius=22, fill=BOARD, outline=EDGE, width=8)
    y = pad + lh // 2
    for ln in lines:
        d.text((bw // 2, y), ln, font=font, fill=INK, anchor="mm")
        y += lh
    return img


def image(text, height_px, max_width_px=None):
    """The sign as an RGBA picture `height_px` tall (less if wider than max_width_px), or None when `text` is not valid."""
    t = clean_text(text)
    if t is None:
        return None
    base = base_image(t)
    h = max(2.0, float(height_px))
    w = base.width * h / base.height
    if max_width_px and w > max_width_px:
        h, w = h * max_width_px / w, float(max_width_px)
    return base.resize((max(1, round(w)), max(2, round(h))), Image.LANCZOS)
