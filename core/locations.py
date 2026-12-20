"""More painted locations for the storybook look: street, drawing_room, school, park.

Every painter follows the contract of core.scene.register_location:
    painter(W, H, look) -> (raw RGB picture, lights_fn or None)
The picture is 1.08 W x 1.04 H (the camera drifts a little over it). The ground starts at 60% of the height, because
that is where the cast and the props stand (see storybook.SLOTS / PROP_SLOTS). Time of day and weather are NOT painted
here: the shared grade() does that for every location; the painter only adds what grading cannot (stars, lamps).
"""
import math
import random

from PIL import Image, ImageDraw
from PIL import ImageFilter

from core import scene as scn
from core.storybook import _blob, _gradient

class _Pen(ImageDraw.ImageDraw):
    """ImageDraw that never crashes on a box whose corners came out the wrong way round: at thumbnail sizes tiny
    shapes (a window pane, a shutter) can shrink below their own inset. Such shapes are simply drawn in the right order."""

    @staticmethod
    def _fix(xy):
        if isinstance(xy, (list, tuple)) and len(xy) == 4 and not isinstance(xy[0], (list, tuple)):
            x0, y0, x1, y1 = xy
            return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
        return xy

    def rectangle(self, xy, *a, **k):
        return super().rectangle(self._fix(xy), *a, **k)

    def ellipse(self, xy, *a, **k):
        return super().ellipse(self._fix(xy), *a, **k)

    def pieslice(self, xy, *a, **k):
        return super().pieslice(self._fix(xy), *a, **k)


def _pen(img, mode=None):
    return _Pen(img, mode)


HORIZON = .60
SKY_TOP, SKY_LOW = (118, 174, 206), (246, 214, 162)


def _canvas(W, H):
    BW, BH = int(W * 1.08), int(H * 1.04)
    return BW, BH, (lambda f: f * BW), (lambda f: f * BH)


def _sky(img, BW, BH, night, rnd, bottom=HORIZON):
    """The same sunny sky as the bazaar: gradient, a soft sun and a few clouds (no sun at night)."""
    img.paste(_gradient(BW, int(bottom * BH), SKY_TOP, SKY_LOW), (0, 0))
    if night:
        return img
    img = _blob(img, [BW * .12, BH * .05, BW * .34, BH * .05 + BW * .22], (255, 232, 160, 235), BW * .012)
    lay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ld = _pen(lay)
    for cx, cy in ((.62, .09), (.30, .17), (.86, .13)):
        for _ in range(7):
            mx, my = BW * cx + rnd.uniform(-.07, .07) * BW, BH * cy + rnd.uniform(-.008, .008) * BH
            rx, ry = rnd.uniform(.03, .07) * BW, rnd.uniform(.008, .018) * BH
            ld.ellipse([mx - rx, my - ry, mx + rx, my + ry], fill=(255, 250, 240, 120))
    return Image.alpha_composite(img.convert("RGBA"), lay.filter(ImageFilter.GaussianBlur(BW * .01))).convert("RGB")


def _stars_and_moon(img, BW, BH, seed, moon=(.12, .06), sky=.28):
    rnd = random.Random(seed)
    d = _pen(img)
    for _ in range(70):
        sx, sy, s = rnd.uniform(0, BW), rnd.uniform(0, BH * sky), rnd.choice((2, 2, 3))
        d.ellipse([sx, sy, sx + s, sy + s], fill=(250, 250, 235))
    return _blob(img, [BW * moon[0], BH * moon[1], BW * moon[0] + BW * .15, BH * moon[1] + BW * .15],
                 (240, 238, 210, 255), BW * .004)


def _glow(img, cx, cy, r, color=(255, 214, 120, 140), blur=.02):
    return _blob(img, [cx - r, cy - r, cx + r, cy + r], color, r * .42)


def _tree(d, rnd, tx, base, top, spread, trunk=(122, 86, 62), greens=((64, 112, 58), (88, 138, 68), (118, 160, 84), (146, 180, 100)),
          BW=1000, n=70):
    w = spread * .12
    d.polygon([(tx - w, base), (tx - w * .45, top + (base - top) * .25), (tx + w * .45, top + (base - top) * .25), (tx + w * 1.1, base)], fill=trunk)
    for _ in range(n):
        ang, r_ = rnd.uniform(0, 2 * math.pi), rnd.random() ** .6
        bx, by = tx + math.cos(ang) * r_ * spread, top + math.sin(ang) * r_ * (base - top) * .38
        r = rnd.uniform(.05, .09) * BW
        c = rnd.choice(greens[:3] if by > top else greens[1:])
        d.ellipse([bx - r, by - r * .8, bx + r, by + r * .8], fill=c)


def _perspective_floor(img, BW, BH, gy0, top, bottom, line, vp_y, spokes=26, rows=14, span=1.7, alpha=70):
    img.paste(_gradient(BW, BH - gy0, top, bottom), (0, gy0))
    d = _pen(img, "RGBA")
    for j in range(1, rows + 1):
        y = gy0 + (BH - gy0) * (j / rows) ** 1.9
        d.line([0, y, BW, y], fill=line + (alpha,), width=max(1, int(BW * .0025)))
    import numpy as np
    for xb in np.linspace(-span * BW, (1 + span) * BW, spokes):
        x0 = BW * .5 + (xb - BW * .5) * (gy0 - vp_y) / (BH - vp_y)
        d.line([x0, gy0, xb, BH], fill=line + (alpha,), width=max(1, int(BW * .0025)))
    return img


# ------------------------------------------------------------------ street (gali)
def paint_street(W, H, look):
    """A lane in a town: houses with balconies on the left, shops with shutters on the right, wires, a tarmac road."""
    night = look.time == "night"
    BW, BH, X, Y = _canvas(W, H)
    rnd = random.Random(21)
    img = Image.new("RGB", (BW, BH), (150, 150, 150))
    img = _sky(img, BW, BH, night, rnd)
    d = _pen(img)
    gy0 = int(Y(HORIZON))

    # far buildings, hazy, between the two rows
    x = X(.28)
    while x < X(.72):
        w, h = rnd.uniform(.035, .06) * BW, rnd.uniform(.14, .26) * BH
        col = rnd.choice(((200, 176, 156), (190, 170, 160), (206, 186, 160)))
        d.rectangle([x, gy0 - h, x + w, gy0], fill=col)
        for wy in range(int(gy0 - h + 8), int(gy0 - 10), 20):
            d.rectangle([x + w * .2, wy, x + w * .4, wy + 9], fill=(150, 130, 120))
            d.rectangle([x + w * .6, wy, x + w * .8, wy + 9], fill=(150, 130, 120))
        x += w + BW * .004

    # left row: houses (flat roofs, windows with shutters, balcony, door)
    cols = [(214, 168, 128), (226, 196, 150), (196, 150, 118)]
    hx = X(-.02)
    n = 0
    while hx < X(.30):
        w = X(.17)
        col = cols[n % 3]
        top = Y(.06 + .03 * (n % 2))
        d.rectangle([hx, top, hx + w, gy0], fill=col)
        d.rectangle([hx - 4, top - Y(.018), hx + w + 4, top], fill=(150, 112, 88))
        for row in range(3):
            wy = top + Y(.05) + row * Y(.14)
            for k in (.18, .62):
                wx = hx + w * k
                d.rectangle([wx, wy, wx + w * .2, wy + Y(.08)], fill=(90, 70, 60))
                d.rectangle([wx + 4, wy + 4, wx + w * .2 - 4, wy + Y(.08) - 4], fill=(150, 196, 214))
                d.rectangle([wx - w * .05, wy, wx, wy + Y(.08)], fill=(70, 120, 90))
                d.rectangle([wx + w * .2, wy, wx + w * .25, wy + Y(.08)], fill=(70, 120, 90))
            if row == 1:
                d.rectangle([hx + w * .1, wy + Y(.085), hx + w * .9, wy + Y(.10)], fill=(120, 84, 62))
                for bx in range(int(hx + w * .12), int(hx + w * .9), 12):
                    d.line([bx, wy + Y(.10), bx, wy + Y(.12)], fill=(120, 84, 62), width=2)
        d.rectangle([hx + w * .38, gy0 - Y(.12), hx + w * .62, gy0], fill=(110, 76, 56))
        hx += w + BW * .004
        n += 1

    # right row: shops with rolled shutters, awnings and signboards
    sx = X(.64)
    n = 0
    while sx < BW:
        w = X(.19)
        top = Y(.09 + .03 * ((n + 1) % 2))
        col = [(186, 208, 196), (230, 210, 170), (204, 190, 214)][n % 3]
        d.rectangle([sx, top, sx + w, gy0], fill=col)
        d.rectangle([sx - 4, top - Y(.016), sx + w + 4, top], fill=(140, 120, 104))
        for k in (.2, .6):
            wx = sx + w * k
            d.rectangle([wx, top + Y(.05), wx + w * .2, top + Y(.13)], fill=(96, 80, 72))
            d.rectangle([wx + 4, top + Y(.054), wx + w * .2 - 4, top + Y(.126)], fill=(160, 204, 218))
        sy0 = gy0 - Y(.17)
        d.rectangle([sx + w * .06, sy0, sx + w * .94, gy0], fill=(168, 168, 176))
        for sy in range(int(sy0), int(gy0), 9):
            d.line([sx + w * .06, sy, sx + w * .94, sy], fill=(140, 140, 150), width=2)
        sign = [(214, 92, 72), (244, 196, 80), (74, 146, 172)][n % 3]
        d.rectangle([sx + w * .1, sy0 - Y(.05), sx + w * .9, sy0 - Y(.012)], fill=sign)
        for k in range(5):
            aw = (238, 234, 222) if k % 2 else sign
            d.rectangle([sx + w * (.06 + k * .176), sy0 - Y(.012), sx + w * (.06 + (k + 1) * .176), sy0 + Y(.02)], fill=aw)
        sx += w + BW * .004
        n += 1

    # electricity wires
    for y0, sag in ((.20, .035), (.235, .03)):
        pts = [(X(-.02) + t * (BW * 1.04), Y(y0) + math.sin(t * math.pi) * Y(sag)) for t in [i / 40 for i in range(41)]]
        d.line(pts, fill=(60, 56, 56), width=2)

    # ground: pavements and a tarmac road in perspective
    d = _pen(img, "RGBA")
    d.rectangle([0, gy0, BW, BH], fill=(150, 150, 150))
    road = [(X(.43), gy0), (X(.57), gy0), (BW * 1.35, BH), (-BW * .35, BH)]
    d.polygon([(0, gy0), (X(.43), gy0), (-BW * .35, BH), (0, BH)], fill=(206, 190, 166))
    d.polygon([(X(.57), gy0), (BW, gy0), (BW, BH), (BW * 1.35, BH)], fill=(206, 190, 166))
    d.polygon(road, fill=(104, 106, 112))
    img2 = img.convert("RGB")
    road_img = _gradient(BW, BH - gy0, (112, 114, 120), (86, 88, 94))
    mask = Image.new("L", (BW, BH), 0)
    _pen(mask).polygon(road, fill=255)
    img2.paste(road_img, (0, gy0), mask.crop((0, gy0, BW, BH)))
    img = img2
    d = _pen(img, "RGBA")
    # kerbs and the dashed middle line
    d.line([X(.43), gy0, -BW * .35, BH], fill=(236, 226, 206, 255), width=max(3, int(BW * .006)))
    d.line([X(.57), gy0, BW * 1.35, BH], fill=(236, 226, 206, 255), width=max(3, int(BW * .006)))
    for j in range(0, 9):
        t0, t1 = (j / 9) ** 1.9, ((j + .5) / 9) ** 1.9
        y0, y1 = gy0 + (BH - gy0) * t0, gy0 + (BH - gy0) * t1
        w0, w1 = BW * (.003 + .012 * t0), BW * (.003 + .012 * t1)
        d.polygon([(BW * .5 - w0, y0), (BW * .5 + w0, y0), (BW * .5 + w1, y1), (BW * .5 - w1, y1)], fill=(244, 226, 150, 235))
    img = img.convert("RGB")
    wins = [(rnd.uniform(.02, .28), rnd.uniform(.12, .46)) for _ in range(9)]

    def lights(img, look):
        if look.time != "night":
            return img
        img = _stars_and_moon(img, BW, BH, 5, moon=(.46, .05), sky=.2)
        for fx, fy in wins:
            img = _glow(img, X(fx), Y(fy), X(.03), (255, 214, 120, 150))
        for fx in (.20, .80):                       # street lamps on both pavements
            img = _glow(img, X(fx), Y(.30), X(.09), (255, 220, 140, 120))
        return img
    return img, lights


# ------------------------------------------------------------------ drawing room
def paint_drawing_room(W, H, look):
    """A drawing room: striped wall, wooden panelling, a window with curtains, frames, a door and a rug on a wooden floor."""
    night = look.time == "night"
    BW, BH, X, Y = _canvas(W, H)
    img = Image.new("RGB", (BW, BH), (230, 208, 176))
    gy0 = int(Y(HORIZON))
    img.paste(_gradient(BW, gy0, (240, 224, 196), (226, 200, 166)), (0, 0))
    d = _pen(img, "RGBA")
    for x in range(0, BW, int(BW * .03)):                           # wallpaper stripes
        d.rectangle([x, 0, x + int(BW * .012), gy0], fill=(255, 255, 255, 40))
    d.rectangle([0, 0, BW, Y(.04)], fill=(250, 240, 222, 255))      # cornice
    d.rectangle([0, Y(.04), BW, Y(.05)], fill=(206, 178, 140, 255))
    d.rectangle([0, Y(.42), BW, gy0], fill=(150, 104, 72, 255))      # wooden panelling
    for x in range(0, BW, int(BW * .09)):
        d.rectangle([x + 8, Y(.44), x + int(BW * .09) - 8, gy0 - Y(.025)], outline=(112, 74, 50, 255), width=3)
    d.rectangle([0, Y(.415), BW, Y(.43)], fill=(120, 80, 54, 255))
    d.rectangle([0, gy0 - Y(.02), BW, gy0], fill=(110, 74, 50, 255))   # skirting board

    # window with curtains (left)
    wx0, wx1, wy0, wy1 = X(.12), X(.42), Y(.10), Y(.40)
    d.rectangle([wx0 - 10, wy0 - 10, wx1 + 10, wy1 + 14], fill=(250, 246, 238, 255))
    img.paste(_gradient(int(wx1 - wx0), int(wy1 - wy0), SKY_TOP, SKY_LOW), (int(wx0), int(wy0)))
    d = _pen(img, "RGBA")
    d.rectangle([(wx0 + wx1) / 2 - 4, wy0, (wx0 + wx1) / 2 + 4, wy1], fill=(250, 246, 238, 255))
    d.rectangle([wx0, (wy0 + wy1) / 2 - 4, wx1, (wy0 + wy1) / 2 + 4], fill=(250, 246, 238, 255))
    d.rectangle([wx0 - 16, wy1 + 10, wx1 + 16, wy1 + 24], fill=(236, 226, 208, 255))
    for side, (a, b) in (("l", (wx0 - X(.05), wx0 + X(.06))), ("r", (wx1 - X(.06), wx1 + X(.05)))):
        d.polygon([(a, wy0 - 22), (b, wy0 - 22), (b, wy1 + 4), (a, wy1 + 4)], fill=(150, 40, 52, 255))
        for k in range(1, 5):
            xx = a + (b - a) * k / 5
            d.line([xx, wy0 - 20, xx, wy1], fill=(110, 26, 38, 200), width=3)
        d.ellipse([(a + b) / 2 - 10, (wy0 + wy1) / 2 - 10, (a + b) / 2 + 10, (wy0 + wy1) / 2 + 10], fill=(222, 178, 70, 255))
    d.rectangle([wx0 - X(.06), wy0 - 30, wx1 + X(.06), wy0 - 14], fill=(110, 76, 52, 255))   # curtain rod

    # wall frames (right of the window)
    for fx, fw, fh, inner in ((.50, .09, .14, (84, 140, 96)), (.62, .06, .10, (214, 170, 96)), (.70, .08, .12, (92, 132, 170))):
        x0, y0 = X(fx), Y(.12)
        d.rectangle([x0 - 8, y0 - 8, x0 + X(fw) + 8, y0 + Y(fh) + 8], fill=(222, 178, 70, 255))
        d.rectangle([x0, y0, x0 + X(fw), y0 + Y(fh)], fill=inner + (255,))
        d.ellipse([x0 + X(fw) * .25, y0 + Y(fh) * .25, x0 + X(fw) * .75, y0 + Y(fh) * .7], fill=(250, 244, 226, 200))

    # door (far right)
    dx0, dx1 = X(.85), X(.98)
    d.rectangle([dx0 - 10, Y(.07), dx1 + 10, gy0], fill=(96, 62, 44, 255))
    d.rectangle([dx0, Y(.08), dx1, gy0], fill=(140, 96, 66, 255))
    for ry0, ry1 in ((.10, .27), (.30, .56)):
        d.rectangle([dx0 + 12, Y(ry0), dx1 - 12, Y(ry1)], outline=(104, 70, 48, 255), width=4)
    d.ellipse([dx0 + 16, Y(.38), dx0 + 32, Y(.38) + 16], fill=(222, 178, 70, 255))

    # hanging lamp
    lx = X(.60)
    d.line([lx, 0, lx, Y(.07)], fill=(90, 70, 56, 255), width=3)
    d.polygon([(lx - X(.03), Y(.115)), (lx + X(.03), Y(.115)), (lx + X(.015), Y(.07)), (lx - X(.015), Y(.07))], fill=(222, 178, 70, 255))

    # wooden floor in perspective + a rug
    img = _perspective_floor(img.convert("RGB"), BW, BH, gy0, (178, 130, 90), (150, 104, 70), (96, 64, 42), Y(.40), spokes=22, rows=10, span=1.4, alpha=90)
    d = _pen(img, "RGBA")
    rug = [(X(.20), Y(.70)), (X(.80), Y(.70)), (X(.96), Y(.97)), (X(.04), Y(.97))]
    d.polygon(rug, fill=(150, 38, 48, 255))
    inner = [(X(.24), Y(.725)), (X(.76), Y(.725)), (X(.90), Y(.945)), (X(.10), Y(.945))]
    d.polygon(inner, outline=(222, 178, 70, 255), fill=(128, 30, 42, 255), width=4)
    d.ellipse([X(.40), Y(.78), X(.60), Y(.90)], outline=(222, 178, 70, 255), fill=(170, 60, 60, 255), width=4)
    for k in range(7):
        xx = X(.27 + k * .077)
        d.polygon([(xx, Y(.75)), (xx + X(.012), Y(.77)), (xx, Y(.79)), (xx - X(.012), Y(.77))], fill=(222, 178, 70, 220))
    img = img.convert("RGB")

    def lights(img, look):
        if look.time != "night":
            return img
        img = _glow(img, lx, Y(.12), X(.28), (255, 214, 140, 120))      # the room stays lit at night
        img = _glow(img, X(.5), Y(.60), X(.5), (255, 206, 130, 70))
        return img
    return img, lights


# ------------------------------------------------------------------ tv room
def paint_tv_room(W, H, look):
    """A family TV room: a sofa, a television on a low cabinet, a window with curtains, a frame, a lamp and a rug on a wooden floor.
    At night the screen lights the room (a blue glow and a spill on the floor): use time "night" for the dark TV room."""
    BW, BH, X, Y = _canvas(W, H)
    img = Image.new("RGB", (BW, BH), (190, 198, 196))
    gy0 = int(Y(HORIZON))
    img.paste(_gradient(BW, gy0, (196, 206, 204), (176, 188, 188)), (0, 0))
    d = _pen(img, "RGBA")
    d.rectangle([0, 0, BW, Y(.035)], fill=(232, 228, 216, 255))                 # cornice
    d.rectangle([0, gy0 - Y(.03), BW, gy0], fill=(236, 232, 220, 255))          # skirting board
    d.rectangle([0, gy0 - Y(.034), BW, gy0 - Y(.028)], fill=(200, 194, 180, 255))

    # window with curtains (far left)
    wx0, wx1, wy0, wy1 = X(.04), X(.26), Y(.10), Y(.36)
    d.rectangle([wx0 - 8, wy0 - 8, wx1 + 8, wy1 + 10], fill=(244, 240, 230, 255))
    img.paste(_gradient(int(wx1 - wx0), int(wy1 - wy0), SKY_TOP, SKY_LOW), (int(wx0), int(wy0)))
    d = _pen(img, "RGBA")
    d.rectangle([(wx0 + wx1) / 2 - 3, wy0, (wx0 + wx1) / 2 + 3, wy1], fill=(244, 240, 230, 255))
    for a, b in ((wx0 - X(.03), wx0 + X(.04)), (wx1 - X(.04), wx1 + X(.03))):
        d.polygon([(a, wy0 - 16), (b, wy0 - 16), (b, wy1 + 6), (a, wy1 + 6)], fill=(70, 112, 104, 255))
        for k in range(1, 4):
            xx = a + (b - a) * k / 4
            d.line([xx, wy0 - 14, xx, wy1], fill=(48, 84, 80, 200), width=3)
    d.rectangle([wx0 - X(.04), wy0 - 24, wx1 + X(.04), wy0 - 12], fill=(112, 84, 60, 255))

    # sofa (left, against the wall): back, arms, seat, cushions
    sx0, sx1, sy0, sy1 = X(.05), X(.46), Y(.40), Y(.62)
    d.rounded_rectangle([sx0, sy0, sx1, sy1 - Y(.06)], radius=22, fill=(150, 78, 70, 255), outline=(104, 52, 48, 255), width=4)
    d.rounded_rectangle([sx0 - X(.02), sy0 + Y(.06), sx0 + X(.05), sy1], radius=16, fill=(132, 66, 60, 255), outline=(104, 52, 48, 255), width=4)
    d.rounded_rectangle([sx1 - X(.05), sy0 + Y(.06), sx1 + X(.02), sy1], radius=16, fill=(132, 66, 60, 255), outline=(104, 52, 48, 255), width=4)
    d.rounded_rectangle([sx0 + X(.04), sy0 + Y(.10), sx1 - X(.04), sy1 - Y(.005)], radius=14, fill=(166, 90, 80, 255), outline=(104, 52, 48, 255), width=3)
    mid = (sx0 + sx1) / 2
    d.line([mid, sy0 + Y(.11), mid, sy1 - Y(.01)], fill=(104, 52, 48, 255), width=3)
    d.rounded_rectangle([sx0 + X(.06), sy0 + Y(.035), sx0 + X(.14), sy0 + Y(.13)], radius=10, fill=(226, 184, 92, 255), outline=(150, 112, 50, 255), width=3)
    for lx in (sx0 + X(.02), sx1 - X(.01)):
        d.rectangle([lx, sy1, lx + X(.015), sy1 + Y(.02)], fill=(86, 58, 42, 255))

    # the television on a low cabinet (centre-right)
    cx0, cx1 = X(.52), X(.90)
    cab_top = Y(.50)
    d.rectangle([cx0, cab_top, cx1, gy0 - Y(.03)], fill=(132, 92, 64, 255), outline=(92, 62, 44, 255), width=4)
    d.line([(cx0 + cx1) / 2, cab_top + 4, (cx0 + cx1) / 2, gy0 - Y(.03)], fill=(92, 62, 44, 255), width=3)
    for kx in ((cx0 * 3 + cx1) / 4, (cx0 + cx1 * 3) / 4):
        d.ellipse([kx - 7, cab_top + Y(.04), kx + 7, cab_top + Y(.04) + 14], fill=(222, 178, 70, 255))
    tx0, tx1, ty1 = X(.55), X(.87), cab_top - Y(.02)
    ty0 = ty1 - (tx1 - tx0) * .62                                              # a wide screen, whatever the picture's shape
    d.rectangle([(tx0 + tx1) / 2 - 8, ty1, (tx0 + tx1) / 2 + 8, cab_top], fill=(40, 40, 46, 255))
    d.rectangle([(tx0 + tx1) / 2 - X(.06), cab_top - 8, (tx0 + tx1) / 2 + X(.06), cab_top], fill=(40, 40, 46, 255))
    d.rounded_rectangle([tx0, ty0, tx1, ty1], radius=8, fill=(34, 34, 40, 255), outline=(20, 20, 24, 255), width=4)
    sw, sh = int(tx1 - tx0 - 20), int(ty1 - ty0 - 20)
    img.paste(_gradient(sw, sh, (92, 148, 214), (46, 92, 170)), (int(tx0 + 10), int(ty0 + 10)))
    d = _pen(img, "RGBA")
    d.polygon([(tx0 + 14, ty0 + 12), (tx0 + 14 + sw * .42, ty0 + 12), (tx0 + 14 + sw * .22, ty0 + 10 + sh)], fill=(255, 255, 255, 34))
    d.ellipse([tx1 - 22, ty1 - 14, tx1 - 12, ty1 - 6], fill=(220, 60, 50, 255))   # standby light

    # a frame and a standing lamp (right edge)
    d.rectangle([X(.60), Y(.07), X(.80), Y(.17)], fill=(222, 178, 70, 255))
    d.rectangle([X(.61), Y(.08), X(.79), Y(.16)], fill=(92, 132, 150, 255))
    d.polygon([(X(.61), Y(.16)), (X(.69), Y(.10)), (X(.74), Y(.14)), (X(.79), Y(.11)), (X(.79), Y(.16))], fill=(70, 100, 84, 255))
    lx = X(.945)
    d.line([lx, Y(.30), lx, gy0 - Y(.03)], fill=(84, 60, 44, 255), width=5)
    d.polygon([(lx - X(.04), Y(.30)), (lx + X(.04), Y(.30)), (lx + X(.025), Y(.20)), (lx - X(.025), Y(.20))], fill=(246, 222, 160, 255), outline=(190, 160, 100, 255))

    # wooden floor in perspective + a rug in front of the TV
    img = _perspective_floor(img.convert("RGB"), BW, BH, gy0, (176, 134, 96), (148, 108, 74), (96, 68, 46), Y(.40), spokes=22, rows=10, span=1.4, alpha=90)
    d = _pen(img, "RGBA")
    d.polygon([(X(.22), Y(.72)), (X(.78), Y(.72)), (X(.93), Y(.97)), (X(.07), Y(.97))], fill=(70, 98, 118, 255))
    d.polygon([(X(.26), Y(.745)), (X(.74), Y(.745)), (X(.87), Y(.95)), (X(.13), Y(.95))], outline=(226, 196, 120, 255), width=4)
    img = img.convert("RGB")
    screen_x, screen_y = (tx0 + tx1) / 2, (ty0 + ty1) / 2

    def lights(img, look):
        if look.time != "night":
            return img
        img = _glow(img, screen_x, screen_y, X(.34), (110, 160, 255, 175))         # the screen lights the room
        img = _glow(img, screen_x, Y(.70), X(.40), (100, 150, 245, 95))             # and the floor in front of it
        return _glow(img, lx, Y(.22), X(.10), (255, 220, 150, 50))
    return img, lights


# ------------------------------------------------------------------ school
def paint_school(W, H, look):
    """A school: brick building with two rows of windows, entrance and clock tower, a flag, trees and a paved yard."""
    night = look.time == "night"
    BW, BH, X, Y = _canvas(W, H)
    rnd = random.Random(31)
    img = Image.new("RGB", (BW, BH), (210, 196, 170))
    img = _sky(img, BW, BH, night, rnd)
    d = _pen(img)
    gy0 = int(Y(HORIZON))

    # building
    bx0, bx1, by0 = X(.04), X(.96), Y(.20)
    d.rectangle([bx0, by0, bx1, gy0], fill=(226, 196, 146))
    d.rectangle([bx0, Y(.50), bx1, gy0], fill=(176, 88, 66))                    # brick band
    for ry in range(int(Y(.50)), gy0, 12):
        d.line([bx0, ry, bx1, ry], fill=(150, 70, 54), width=2)
    d.rectangle([bx0 - 8, Y(.16), bx1 + 8, by0], fill=(134, 70, 58))            # roof edge
    d.rectangle([bx0 - 8, Y(.20), bx1 + 8, Y(.215)], fill=(190, 150, 110))
    for row in (.26, .38):
        for k in range(8):
            wx = bx0 + X(.04) + k * ((bx1 - bx0 - X(.08)) / 8)
            if X(.41) < wx < X(.57):
                continue
            ww = X(.065)
            d.rectangle([wx, Y(row), wx + ww, Y(row) + Y(.075)], fill=(250, 246, 238))
            d.rectangle([wx + 5, Y(row) + 5, wx + ww - 5, Y(row) + Y(.075) - 5], fill=(140, 190, 214))
            d.line([wx + ww / 2, Y(row), wx + ww / 2, Y(row) + Y(.075)], fill=(250, 246, 238), width=4)
    # central block with a clock and entrance
    cx0, cx1 = X(.42), X(.58)
    d.rectangle([cx0, Y(.07), cx1, gy0], fill=(236, 206, 156))
    d.polygon([(cx0 - 10, Y(.07)), ((cx0 + cx1) / 2, Y(.02)), (cx1 + 10, Y(.07))], fill=(134, 70, 58))
    d.ellipse([(cx0 + cx1) / 2 - X(.025), Y(.085), (cx0 + cx1) / 2 + X(.025), Y(.085) + X(.05)], fill=(250, 246, 238), outline=(110, 76, 52), width=4)
    mx, my = (cx0 + cx1) / 2, Y(.085) + X(.025)
    d.line([mx, my, mx, my - X(.018)], fill=(60, 50, 44), width=3)
    d.line([mx, my, mx + X(.012), my], fill=(60, 50, 44), width=3)
    d.pieslice([cx0 + X(.035), Y(.40), cx1 - X(.035), Y(.56)], 180, 360, fill=(110, 76, 56))
    d.rectangle([cx0 + X(.035), Y(.48), cx1 - X(.035), gy0], fill=(110, 76, 56))
    d.line([mx, Y(.40), mx, gy0], fill=(226, 196, 146), width=4)
    for s in range(3):
        d.rectangle([cx0 - s * 12, gy0 - 8 + 0, cx1 + s * 12, gy0], fill=(200, 188, 168))

    # flag
    fx = X(.22)
    d.rectangle([fx, Y(.02), fx + 5, gy0 - Y(.01)], fill=(190, 190, 196))
    d.rectangle([fx + 5, Y(.02), fx + 5 + X(.09), Y(.02) + Y(.07)], fill=(24, 110, 60))
    d.rectangle([fx + 5, Y(.02), fx + 5 + X(.022), Y(.02) + Y(.07)], fill=(250, 250, 250))
    ccx, ccy = fx + 5 + X(.058), Y(.055)
    d.ellipse([ccx - 16, ccy - 16, ccx + 16, ccy + 16], fill=(250, 250, 250))
    d.ellipse([ccx - 8, ccy - 18, ccx + 22, ccy + 14], fill=(24, 110, 60))

    # trees at both sides
    _tree(d, rnd, X(.03), gy0 + 6, Y(.16), X(.13), BW=BW, n=60)
    _tree(d, rnd, X(.97), gy0 + 6, Y(.16), X(.13), BW=BW, n=60)

    # grass edge and the paved yard in perspective
    d.rectangle([0, gy0 - 6, BW, gy0 + Y(.025)], fill=(104, 150, 76))
    img = _perspective_floor(img, BW, BH, gy0 + int(Y(.025)), (214, 200, 176), (190, 172, 146), (140, 120, 96), Y(.50), spokes=24, rows=12)
    d = _pen(img, "RGBA")
    d.polygon([(X(.30), Y(.66)), (X(.70), Y(.66)), (X(.90), Y(.93)), (X(.10), Y(.93))], outline=(250, 250, 244, 200), width=5)  # painted court lines
    d.line([X(.5), Y(.66), X(.5), Y(.93)], fill=(250, 250, 244, 200), width=5)
    img = img.convert("RGB")
    wins = [(.04 + .1 * i, row) for i in range(8) for row in (.29, .41)]

    def lights(img, look):
        if look.time != "night":
            return img
        img = _stars_and_moon(img, BW, BH, 9, moon=(.70, .04), sky=.14)
        for fx_, fy in wins:
            img = _glow(img, X(fx_ + .03), Y(fy + .03), X(.026), (255, 214, 120, 120))
        img = _glow(img, mx, Y(.52), X(.06), (255, 220, 140, 130))
        return img
    return img, lights


# ------------------------------------------------------------------ park
def paint_park(W, H, look):
    """A park: trees, a hedge, striped lawn, flower beds and a winding path in perspective."""
    night = look.time == "night"
    BW, BH, X, Y = _canvas(W, H)
    rnd = random.Random(41)
    img = Image.new("RGB", (BW, BH), (110, 160, 80))
    img = _sky(img, BW, BH, night, rnd)
    d = _pen(img)
    gy0 = int(Y(HORIZON))

    for base, amp, f1, f2, ph, col in ((.36, .03, 3.0, 7.0, .8, (122, 164, 104)), (.40, .035, 2.2, 5.0, 2.1, (92, 138, 84))):
        pts = [(x, BH * base + BH * amp * (math.sin(x / BW * f1 * math.pi + ph) + .5 * math.sin(x / BW * f2 * math.pi + ph * 2)))
               for x in range(0, BW + 16, 16)]
        d.polygon(pts + [(BW, gy0), (0, gy0)], fill=col)
    for k in range(14):                                                    # far tree line
        _tree(d, rnd, X(.02 + k * .075), gy0 - Y(.03), Y(.30) + rnd.uniform(0, Y(.05)), X(.05), BW=BW, n=9,
              greens=((54, 100, 52), (70, 120, 60), (84, 132, 66), (100, 146, 76)))
    d.rectangle([0, Y(.52), BW, gy0], fill=(78, 128, 64))                 # hedge
    for x in range(0, BW, 28):
        d.ellipse([x - 4, Y(.50), x + 36, Y(.56)], fill=(70, 120, 58))
    _tree(d, rnd, X(.14), gy0 + 4, Y(.12), X(.20), BW=BW, n=90)
    _tree(d, rnd, X(.88), gy0 + 4, Y(.10), X(.20), BW=BW, n=90)

    # lawn with mowing stripes, a winding path and flowers
    img.paste(_gradient(BW, BH - gy0, (126, 178, 88), (92, 140, 64)), (0, gy0))
    d = _pen(img, "RGBA")
    for j in range(0, 14, 2):
        y0 = gy0 + (BH - gy0) * (j / 14) ** 1.7
        y1 = gy0 + (BH - gy0) * ((j + 1) / 14) ** 1.7
        d.rectangle([0, y0, BW, y1], fill=(255, 255, 255, 18))
    pts_l, pts_r = [], []
    for i in range(0, 25):
        t = i / 24
        y = gy0 + (BH - gy0) * t ** 1.5
        cx = BW * (.5 + .16 * math.sin(t * 3.2 + .5) * t)
        hw = BW * (.025 + .17 * t ** 1.4)
        pts_l.append((cx - hw, y)); pts_r.append((cx + hw, y))
    d.polygon(pts_l + pts_r[::-1], fill=(226, 204, 160, 255))
    d.line(pts_l, fill=(184, 160, 118, 255), width=4)
    d.line(pts_r, fill=(184, 160, 118, 255), width=4)
    for _ in range(150):
        t = rnd.random() ** .8
        y = gy0 + 10 + (BH - gy0 - 14) * t
        x = rnd.uniform(0, BW)
        i = min(24, int(((y - gy0) / (BH - gy0)) ** (1 / 1.5) * 24))
        if pts_l[i][0] - 8 < x < pts_r[i][0] + 8:
            continue
        r = 2 + 5 * t
        d.ellipse([x - r, y - r * .7, x + r, y + r * .7], fill=rnd.choice([(222, 70, 60, 255), (250, 214, 80, 255), (240, 130, 170, 255), (250, 250, 244, 255)]))
    img = img.convert("RGB")

    def lights(img, look):
        if look.time != "night":
            return img
        img = _stars_and_moon(img, BW, BH, 13, moon=(.62, .06), sky=.24)
        for fx in (.30, .70):
            img = _glow(img, X(fx), Y(.45), X(.07), (255, 220, 140, 110))
        return img
    return img, lights


# ------------------------------------------------------------------ road (highway)
def paint_road(W, H, look):
    """A highway between fields: hills, far trees, a wide tarmac road with lane lines, a guard rail, poles and a road sign."""
    night = look.time == "night"
    BW, BH, X, Y = _canvas(W, H)
    rnd = random.Random(51)
    img = Image.new("RGB", (BW, BH), (150, 170, 120))
    img = _sky(img, BW, BH, night, rnd)
    d = _pen(img)
    gy0 = int(Y(HORIZON))
    for base, amp, f1, f2, ph, col in ((.34, .045, 2.0, 5.0, .4, (140, 172, 140)), (.42, .04, 3.0, 7.0, 1.7, (112, 156, 104))):
        pts = [(x, BH * base + BH * amp * (math.sin(x / BW * f1 * math.pi + ph) + .5 * math.sin(x / BW * f2 * math.pi + ph * 2)))
               for x in range(0, BW + 16, 16)]
        d.polygon(pts + [(BW, gy0), (0, gy0)], fill=col)
    for k in range(18):                                              # far trees along the road
        tx = X(.02 + k * .056)
        if X(.40) < tx < X(.60):
            continue
        _tree(d, rnd, tx, gy0 - Y(.01), Y(.40) + rnd.uniform(0, Y(.04)), X(.035), BW=BW, n=6,
              greens=((58, 108, 56), (76, 126, 64), (92, 140, 72), (110, 154, 84)))
    d.rectangle([0, int(Y(.50)), BW, gy0], fill=(176, 190, 132))        # fields
    for fx in range(0, BW, int(BW * .09)):
        d.polygon([(fx, Y(.50)), (fx + BW * .04, Y(.50)), (fx + BW * .06, gy0), (fx, gy0)], fill=(158, 178, 112))

    # ground: grass verges and a wide road in perspective
    d.rectangle([0, gy0, BW, BH], fill=(110, 156, 84))
    road = [(X(.44), gy0), (X(.56), gy0), (BW * 1.45, BH), (-BW * .45, BH)]
    d.polygon(road, fill=(96, 98, 104))
    img = img.convert("RGB")
    mask = Image.new("L", (BW, BH), 0)
    _pen(mask).polygon(road, fill=255)
    img.paste(_gradient(BW, BH - gy0, (118, 120, 126), (82, 84, 90)), (0, gy0), mask.crop((0, gy0, BW, BH)))
    d = _pen(img, "RGBA")

    def edge(t, side):                                              # a point on the road edge, t=0 horizon .. 1 bottom
        y = gy0 + (BH - gy0) * t
        half = BW * (.06 + 1.0 * t)
        return BW * .5 + side * half, y
    for k, side in ((-.66, -1), (-.33, -1), (.33, 1), (.66, 1)):         # white lane lines
        for j in range(0, 10):
            t0, t1 = (j / 10) ** 1.8, ((j + .5) / 10) ** 1.8
            (x0, y0), (x1, y1) = [(BW * .5 + k * (BW * (.06 + 1.0 * t)), gy0 + (BH - gy0) * t) for t in (t0, t1)]
            w0, w1 = BW * (.002 + .008 * t0), BW * (.002 + .008 * t1)
            d.polygon([(x0 - w0, y0), (x0 + w0, y0), (x1 + w1, y1), (x1 - w1, y1)], fill=(246, 244, 236, 235))
    for t0, t1 in ((0, 1),):
        for off in (-.012, .012):                                    # double yellow centre line
            pts = [(BW * .5 + off * BW * (.06 + 1.0 * t) / .06 * .06, gy0 + (BH - gy0) * t) for t in (0, 1)]
            w0, w1 = BW * .0015, BW * .009
            d.polygon([(pts[0][0] - w0, pts[0][1]), (pts[0][0] + w0, pts[0][1]), (pts[1][0] + w1, pts[1][1]), (pts[1][0] - w1, pts[1][1])],
                      fill=(244, 206, 70, 245))
    for side in (-1, 1):                                            # solid edge lines
        (x0, y0), (x1, y1) = edge(0, side), edge(1, side)
        x0, x1 = BW * .5 + side * (x0 - BW * .5) * .93, BW * .5 + side * abs(x1 - BW * .5) * .93
        d.line([x0, y0, x1, y1], fill=(246, 244, 236, 235), width=max(3, int(BW * .006)))
    # guard rail on the right, poles on the left, a road sign
    for side, col in ((1, (186, 190, 196, 255)),):
        d.polygon([(X(.585), gy0 - 6), (X(.60), gy0 - 6), (BW * 1.2, BH - Y(.18)), (BW * 1.2, BH - Y(.12))], fill=col)
    for k in range(7):
        t = (k / 7) ** 1.6
        x = X(.40) - (X(.40) + BW * .1) * t * .5
        y = gy0 + (BH - gy0) * t * .12
        d.rectangle([x, y - Y(.20) * (1 - t * .5), x + 4 + 6 * t, y], fill=(96, 74, 56, 255))
    sx, sy = X(.84), gy0 + Y(.01)
    d.rectangle([sx - 5, sy - Y(.20), sx + 5, sy], fill=(168, 170, 176, 255))
    d.rectangle([sx - X(.07), sy - Y(.33), sx + X(.07), sy - Y(.17)], fill=(34, 112, 70, 255), outline=(250, 250, 244, 255), width=4)
    d.polygon([(sx - X(.03), sy - Y(.21)), (sx, sy - Y(.29)), (sx + X(.03), sy - Y(.21))], fill=(250, 250, 244, 255))
    img = img.convert("RGB")

    def lights(img, look):
        if look.time != "night":
            return img
        img = _stars_and_moon(img, BW, BH, 17, moon=(.20, .05), sky=.26)
        for fx in (.30, .70):
            img = _glow(img, X(fx), Y(.50), X(.06), (255, 226, 160, 105))
        return img
    return img, lights


# ------------------------------------------------------------------ home (a family room)
def paint_home(W, H, look):
    """A family room: sage walls, a bright window with sheer curtains, a book shelf, a calendar, a door, a round rug."""
    night = look.time == "night"
    BW, BH, X, Y = _canvas(W, H)
    img = Image.new("RGB", (BW, BH), (214, 226, 200))
    gy0 = int(Y(HORIZON))
    img.paste(_gradient(BW, gy0, (222, 232, 208), (200, 216, 188)), (0, 0))
    d = _pen(img, "RGBA")
    d.rectangle([0, 0, BW, Y(.035)], fill=(246, 244, 236, 255))                        # ceiling edge
    d.rectangle([0, gy0 - Y(.035), BW, gy0], fill=(246, 244, 236, 255))                # skirting
    d.rectangle([0, Y(.44), BW, Y(.455)], fill=(246, 244, 236, 255))                   # dado rail
    d.rectangle([0, Y(.455), BW, gy0 - Y(.035)], fill=(176, 198, 168, 255))

    wx0, wx1, wy0, wy1 = X(.58), X(.88), Y(.10), Y(.40)                              # window (right)
    d.rectangle([wx0 - 10, wy0 - 10, wx1 + 10, wy1 + 12], fill=(250, 248, 240, 255))
    img.paste(_gradient(int(wx1 - wx0), int(wy1 - wy0), SKY_TOP, SKY_LOW), (int(wx0), int(wy0)))
    d = _pen(img, "RGBA")
    d.line([(wx0 + wx1) / 2, wy0, (wx0 + wx1) / 2, wy1], fill=(250, 248, 240, 255), width=8)
    d.line([wx0, (wy0 + wy1) / 2, wx1, (wy0 + wy1) / 2], fill=(250, 248, 240, 255), width=8)
    d.polygon([(wx0 - 14, wy0 - 14), (wx0 + X(.07), wy0 - 14), (wx0 + X(.03), wy1 + 10), (wx0 - 14, wy1 + 10)], fill=(255, 255, 255, 150))
    d.polygon([(wx1 + 14, wy0 - 14), (wx1 - X(.07), wy0 - 14), (wx1 - X(.03), wy1 + 10), (wx1 + 14, wy1 + 10)], fill=(255, 255, 255, 150))

    sx0, sy0 = X(.08), Y(.12)                                                        # shelf with books (left)
    d.rectangle([sx0, sy0, sx0 + X(.30), sy0 + Y(.30)], fill=(150, 108, 76, 255))
    for row in range(3):
        ry = sy0 + 8 + row * Y(.095)
        d.rectangle([sx0 + 8, ry, sx0 + X(.30) - 8, ry + Y(.085)], fill=(110, 78, 54, 255))
        bx = sx0 + 14
        rnd = random.Random(row + 7)
        while bx < sx0 + X(.30) - 24:
            bw = rnd.uniform(.012, .022) * BW
            d.rectangle([bx, ry + Y(.085) - rnd.uniform(.05, .08) * BH, bx + bw, ry + Y(.085)],
                        fill=rnd.choice([(196, 76, 66, 255), (70, 120, 170, 255), (232, 190, 80, 255), (90, 150, 100, 255), (150, 100, 160, 255)]))
            bx += bw + 3
    cx, cy = X(.46), Y(.12)                                                          # wall calendar
    d.rectangle([cx, cy, cx + X(.06), cy + Y(.12)], fill=(250, 248, 240, 255), outline=(150, 108, 76, 255), width=4)
    d.rectangle([cx, cy, cx + X(.06), cy + Y(.03)], fill=(196, 76, 66, 255))
    for r_ in range(3):
        for c_ in range(4):
            d.rectangle([cx + 6 + c_ * X(.012), cy + Y(.04) + r_ * Y(.02), cx + 6 + c_ * X(.012) + 5, cy + Y(.04) + r_ * Y(.02) + 5],
                        fill=(120, 120, 120, 255))
    d.rectangle([X(.92), Y(.08), X(.99), gy0], fill=(150, 108, 76, 255))                # door edge
    d.rectangle([X(.935), Y(.10), X(.985), gy0], fill=(176, 130, 92, 255))

    img = _perspective_floor(img.convert("RGB"), BW, BH, gy0, (200, 160, 116), (172, 130, 92), (120, 88, 60), Y(.40), spokes=20, rows=9, span=1.4, alpha=80)
    d = _pen(img, "RGBA")
    d.ellipse([X(.22), Y(.72), X(.78), Y(.96)], fill=(54, 120, 128, 255))               # round rug
    d.ellipse([X(.27), Y(.745), X(.73), Y(.94)], outline=(236, 214, 150, 255), width=5)
    d.ellipse([X(.40), Y(.79), X(.60), Y(.89)], fill=(236, 214, 150, 200))
    img = img.convert("RGB")

    def lights(img, look):
        if look.time != "night":
            return img
        img = _glow(img, X(.50), Y(.10), X(.30), (255, 214, 140, 115))
        img = _glow(img, X(.5), Y(.62), X(.5), (255, 206, 130, 60))
        return img
    return img, lights


# ------------------------------------------------------------------ kitchen
def paint_kitchen(W, H, look):
    """A kitchen: tiled splash-back, wall cabinets, a window over the sink, a range hood, jars, a counter and a tiled floor."""
    night = look.time == "night"
    BW, BH, X, Y = _canvas(W, H)
    img = Image.new("RGB", (BW, BH), (240, 236, 224))
    gy0 = int(Y(HORIZON))
    d = _pen(img, "RGBA")
    d.rectangle([0, 0, BW, gy0], fill=(244, 240, 228, 255))
    # tiled splash-back
    ty0, ty1 = Y(.27), Y(.46)
    d.rectangle([0, ty0, BW, ty1], fill=(236, 246, 246, 255))
    step = max(6, int(BW * .035))
    for x in range(0, BW, step):
        d.line([x, ty0, x, ty1], fill=(176, 206, 210, 255), width=2)
    for y in range(int(ty0), int(ty1), step):
        d.line([0, y, BW, y], fill=(176, 206, 210, 255), width=2)
    # wall cabinets (teal) with a gap for the window and one for the hood
    cab = (58, 130, 134, 255)
    for x0, x1 in ((0, X(.09)), (X(.34), X(.60)), (X(.84), BW)):
        d.rectangle([x0, Y(.04), x1, Y(.26)], fill=cab, outline=(36, 90, 96, 255), width=3)
        n = max(1, int((x1 - x0) / X(.085)))
        for k in range(1, n):
            xx = x0 + (x1 - x0) * k / n
            d.line([xx, Y(.04), xx, Y(.26)], fill=(36, 90, 96, 255), width=3)
        for k in range(n):
            hx = x0 + (x1 - x0) * (k + .5) / n
            d.ellipse([hx - 5, Y(.235) - 5, hx + 5, Y(.235) + 5], fill=(236, 214, 150, 255))
    wx0, wx1, wy0, wy1 = X(.12), X(.31), Y(.07), Y(.25)                                  # window over the sink
    d.rectangle([wx0 - 8, wy0 - 8, wx1 + 8, wy1 + 8], fill=(250, 248, 240, 255))
    img.paste(_gradient(int(wx1 - wx0), int(wy1 - wy0), SKY_TOP, SKY_LOW), (int(wx0), int(wy0)))
    d = _pen(img, "RGBA")
    d.line([(wx0 + wx1) / 2, wy0, (wx0 + wx1) / 2, wy1], fill=(250, 248, 240, 255), width=6)
    hx0, hx1 = X(.64), X(.80)                                                           # range hood
    d.polygon([(hx0, Y(.24)), (hx1, Y(.24)), (hx1 - X(.02), Y(.08)), (hx0 + X(.02), Y(.08))], fill=(190, 194, 200, 255), outline=(140, 144, 150, 255))
    d.rectangle([(hx0 + hx1) / 2 - X(.012), Y(.02), (hx0 + hx1) / 2 + X(.012), Y(.08)], fill=(160, 164, 170, 255))
    # hanging utensils and jars on the counter
    for k, col in enumerate(((190, 194, 200), (200, 140, 70), (190, 194, 200), (150, 150, 156))):
        ux = X(.62) + k * X(.045)
        d.line([ux, Y(.255), ux, Y(.36)], fill=col + (255,), width=4)
        d.ellipse([ux - 8, Y(.355), ux + 8, Y(.40)], fill=col + (255,))
    d.line([X(.60), Y(.252), X(.84), Y(.252)], fill=(120, 120, 126, 255), width=4)
    for k, col in enumerate(((232, 190, 80), (196, 76, 66), (90, 150, 100))):
        jx = X(.34) + k * X(.07)
        d.rectangle([jx, Y(.39), jx + X(.05), Y(.46)], fill=col + (255,), outline=(120, 100, 80, 255), width=2)
        d.rectangle([jx - 2, Y(.375), jx + X(.05) + 2, Y(.392)], fill=(236, 230, 214, 255))
    # counter and lower cabinets
    d.rectangle([0, Y(.46), BW, Y(.50)], fill=(206, 200, 190, 255))
    d.rectangle([0, Y(.50), BW, gy0], fill=(48, 112, 118, 255))
    for k in range(10):
        xx = BW * k / 9.5
        d.rectangle([xx + 6, Y(.52), xx + BW / 9.5 - 6, gy0 - 10], outline=(36, 90, 96, 255), width=3)
        d.ellipse([xx + BW / 19 - 5, Y(.535), xx + BW / 19 + 5, Y(.535) + 10], fill=(236, 214, 150, 255))
    d.rectangle([0, gy0 - 10, BW, gy0], fill=(30, 76, 82, 255))
    # tiled floor: checkerboard in perspective
    img = _perspective_floor(img.convert("RGB"), BW, BH, gy0, (232, 226, 214), (200, 192, 178), (140, 130, 116), Y(.40), spokes=18, rows=9, span=1.3, alpha=110)
    d = _pen(img, "RGBA")
    for j in range(0, 9, 2):
        t0, t1 = (j / 9) ** 1.9, ((j + 1) / 9) ** 1.9
        y0, y1 = gy0 + (BH - gy0) * t0, gy0 + (BH - gy0) * t1
        d.rectangle([0, y0, BW, y1], fill=(90, 100, 110, 28))
    img = img.convert("RGB")

    def lights(img, look):
        if look.time != "night":
            return img
        img = _glow(img, X(.5), Y(.28), X(.6), (255, 232, 180, 95))
        img = _glow(img, X(.5), Y(.62), X(.5), (255, 226, 170, 40))
        img = _glow(img, (hx0 + hx1) / 2, Y(.26), X(.07), (255, 236, 190, 130))
        return img
    return img, lights


# ------------------------------------------------------------------ hospital (a clinic corridor)
def paint_hospital(W, H, look):
    """A clinic: pale walls with a green band, double doors, a green medical cross, notice board, ceiling lights, shiny floor."""
    night = look.time == "night"
    BW, BH, X, Y = _canvas(W, H)
    img = Image.new("RGB", (BW, BH), (236, 242, 242))
    gy0 = int(Y(HORIZON))
    img.paste(_gradient(BW, gy0, (244, 248, 248), (228, 238, 238)), (0, 0))
    d = _pen(img, "RGBA")
    d.rectangle([0, Y(.40), BW, gy0 - Y(.03)], fill=(120, 190, 176, 255))                 # green wall band
    d.rectangle([0, Y(.40), BW, Y(.415)], fill=(250, 250, 246, 255))
    d.rectangle([0, gy0 - Y(.03), BW, gy0], fill=(96, 150, 140, 255))                     # skirting
    for k in range(4):                                                                    # ceiling light panels
        lx = X(.08 + k * .26)
        d.rectangle([lx, Y(.015), lx + X(.16), Y(.05)], fill=(255, 255, 250, 255), outline=(200, 210, 210, 255), width=3)

    dx0, dx1 = X(.38), X(.62)                                                             # double doors in the middle
    d.rectangle([dx0 - 12, Y(.10), dx1 + 12, gy0 - Y(.03)], fill=(176, 190, 192, 255))
    for a, b in ((dx0, (dx0 + dx1) / 2 - 3), ((dx0 + dx1) / 2 + 3, dx1)):
        d.rectangle([a, Y(.12), b, gy0 - Y(.03)], fill=(214, 226, 228, 255), outline=(150, 166, 170, 255), width=3)
        d.rectangle([a + X(.012), Y(.16), b - X(.012), Y(.33)], fill=(176, 214, 226, 255), outline=(150, 166, 170, 255), width=3)
        d.rectangle([a + X(.012), Y(.43), b - X(.012), Y(.52)], outline=(176, 190, 192, 255), width=3)
    cx, cy, r = X(.50), Y(.06), X(.022)                                                   # green medical cross above the doors
    d.rectangle([cx - r, cy - r / 3, cx + r, cy + r / 3], fill=(40, 150, 110, 255))
    d.rectangle([cx - r / 3, cy - r, cx + r / 3, cy + r], fill=(40, 150, 110, 255))

    nx0, ny0 = X(.08), Y(.12)                                                             # notice board (left)
    d.rectangle([nx0, ny0, nx0 + X(.20), ny0 + Y(.20)], fill=(176, 130, 92, 255))
    d.rectangle([nx0 + 8, ny0 + 8, nx0 + X(.20) - 8, ny0 + Y(.20) - 8], fill=(236, 214, 170, 255))
    rnd = random.Random(61)
    for k in range(5):
        px, py = nx0 + 16 + (k % 3) * X(.06), ny0 + 16 + (k // 3) * Y(.085)
        d.rectangle([px, py, px + X(.045), py + Y(.07)], fill=rnd.choice([(250, 250, 244, 255), (196, 226, 236, 255), (250, 232, 180, 255)]))
        d.ellipse([px + X(.02), py - 3, px + X(.026), py + 3], fill=(196, 76, 66, 255))
    sx = X(.76)                                                                           # sanitizer dispenser + sign (right)
    d.rectangle([sx, Y(.20), sx + X(.04), Y(.30)], fill=(250, 250, 244, 255), outline=(176, 190, 192, 255), width=3)
    d.rectangle([sx + X(.012), Y(.215), sx + X(.028), Y(.245)], fill=(120, 190, 176, 255))
    d.rectangle([X(.84), Y(.12), X(.94), Y(.24)], fill=(250, 250, 244, 255), outline=(40, 150, 110, 255), width=4)
    d.rectangle([X(.865), Y(.15), X(.915), Y(.165)], fill=(40, 150, 110, 255))
    d.rectangle([X(.865), Y(.185), X(.905), Y(.197)], fill=(150, 166, 170, 255))

    img = _perspective_floor(img.convert("RGB"), BW, BH, gy0, (224, 234, 232), (196, 212, 210), (150, 172, 170), Y(.40), spokes=20, rows=11, span=1.3, alpha=90)
    d = _pen(img, "RGBA")
    d.polygon([(X(.485), gy0), (X(.515), gy0), (X(.60), BH), (X(.40), BH)], fill=(40, 150, 110, 70))        # green guide line to the doors
    img = img.convert("RGB")

    def lights(img, look):
        if look.time != "night":
            return img
        img = _glow(img, X(.5), Y(.08), X(.55), (236, 246, 255, 95))       # a hospital stays lit at night
        img = _glow(img, X(.5), Y(.62), X(.5), (236, 246, 255, 40))
        return img
    return img, lights


# ------------------------------------------------------------------ field (khet)
def paint_field(W, H, look):
    """A village field: crop rows running to the horizon, a mud path, mud houses, a tube-well hut, tall sugarcane and trees."""
    night = look.time == "night"
    BW, BH, X, Y = _canvas(W, H)
    rnd = random.Random(71)
    img = Image.new("RGB", (BW, BH), (150, 170, 100))
    img = _sky(img, BW, BH, night, rnd)
    d = _pen(img)
    gy0 = int(Y(HORIZON))
    pts = [(x, BH * .43 + BH * .03 * (math.sin(x / BW * 2.4 * math.pi + .6) + .4 * math.sin(x / BW * 6 * math.pi))) for x in range(0, BW + 16, 16)]
    d.polygon(pts + [(BW, gy0), (0, gy0)], fill=(132, 164, 132))
    for k in range(16):                                                   # distant trees
        _tree(d, rnd, X(.01 + k * .066), gy0 - Y(.02), Y(.47) + rnd.uniform(0, Y(.03)), X(.045), BW=BW, n=7,
              greens=((62, 108, 58), (80, 128, 66), (96, 142, 74), (114, 156, 86)))
    for k, (hx, hw) in enumerate(((.06, .10), (.19, .08), (.30, .09))):  # mud houses with flat roofs
        x0, w = X(hx), X(hw)
        top = gy0 - Y(.10 + .015 * (k % 2))
        d.rectangle([x0, top, x0 + w, gy0 - Y(.01)], fill=(196, 160, 118))
        d.rectangle([x0 - 5, top - Y(.012), x0 + w + 5, top], fill=(150, 112, 80))
        d.rectangle([x0 + w * .38, gy0 - Y(.06), x0 + w * .62, gy0 - Y(.01)], fill=(96, 70, 52))
    tx = X(.80)                                                           # tube-well hut and water tank
    d.rectangle([tx, gy0 - Y(.13), tx + X(.09), gy0 - Y(.01)], fill=(206, 190, 160))
    d.polygon([(tx - 6, gy0 - Y(.13)), (tx + X(.09) + 6, gy0 - Y(.13)), (tx + X(.045), gy0 - Y(.18))], fill=(168, 84, 66))
    d.rectangle([tx + X(.03), gy0 - Y(.07), tx + X(.06), gy0 - Y(.01)], fill=(96, 70, 52))
    d.rectangle([tx + X(.10), gy0 - Y(.17), tx + X(.135), gy0 - Y(.10)], fill=(150, 170, 186))
    # crop rows in perspective (golden wheat on the left, green on the right), a mud path in the middle
    vx, vy = BW * .5, gy0
    d.rectangle([0, gy0, BW, BH], fill=(176, 160, 84))
    d.polygon([(BW * .5, gy0), (BW, gy0), (BW, BH), (BW * .62, BH)], fill=(98, 150, 70))
    d = _pen(img, "RGBA")
    import numpy as np
    for k, xb in enumerate(np.linspace(-BW * .5, BW * 1.5, 34)):
        left = xb < BW * .5
        col = (206, 176, 86, 120) if left else (60, 120, 60, 120)
        d.line([vx + (xb - vx) * .04, gy0, xb, BH], fill=col, width=max(2, int(BW * (.004 + .006 * (k % 2)))))
    path = [(BW * .485, gy0), (BW * .515, gy0), (BW * .90, BH), (BW * .24, BH)]
    d.polygon(path, fill=(186, 150, 110, 255))
    d.line([BW * .485, gy0, BW * .24, BH], fill=(150, 116, 82, 255), width=4)
    d.line([BW * .515, gy0, BW * .90, BH], fill=(150, 116, 82, 255), width=4)
    for sx_ in (.04, .96):                                                # tall sugarcane at the edges
        for k in range(14):
            cx_ = X(sx_) + rnd.uniform(-.05, .05) * BW
            d.line([cx_, gy0 + Y(.04), cx_ + rnd.uniform(-8, 8), gy0 - Y(.12) - rnd.uniform(0, Y(.05))], fill=(88, 138, 62, 255), width=6)
            d.polygon([(cx_, gy0 - Y(.10)), (cx_ - 26, gy0 - Y(.07)), (cx_ + 2, gy0 - Y(.09))], fill=(110, 160, 76, 255))
    img = img.convert("RGB")

    def lights(img, look):
        if look.time != "night":
            return img
        img = _stars_and_moon(img, BW, BH, 23, moon=(.66, .05), sky=.30)
        return _glow(img, tx + X(.045), gy0 - Y(.07), X(.04), (255, 214, 120, 130))
    return img, lights


# ------------------------------------------------------------------ masjid (the courtyard)
def paint_masjid(W, H, look):
    """A mosque courtyard: a cream facade with a big arch, a green dome, two minarets, side arcades and a marble floor."""
    night = look.time == "night"
    BW, BH, X, Y = _canvas(W, H)
    rnd = random.Random(81)
    img = Image.new("RGB", (BW, BH), (226, 220, 204))
    img = _sky(img, BW, BH, night, rnd)
    d = _pen(img)
    gy0 = int(Y(HORIZON))
    cream, shade, green = (240, 232, 210), (214, 200, 170), (40, 130, 92)
    for mx in (.12, .88):                                                 # minarets
        x0 = X(mx)
        d.rectangle([x0 - X(.028), Y(.14), x0 + X(.028), gy0], fill=cream)
        d.rectangle([x0 - X(.028), Y(.14), x0 - X(.012), gy0], fill=shade)
        for by in (.20, .32):
            d.rectangle([x0 - X(.042), Y(by), x0 + X(.042), Y(by) + Y(.02)], fill=shade)
        d.polygon([(x0 - X(.03), Y(.14)), (x0 + X(.03), Y(.14)), (x0, Y(.06))], fill=green)
        d.line([x0, Y(.06), x0, Y(.035)], fill=(222, 178, 70), width=4)
    bx0, bx1 = X(.22), X(.78)                                             # main hall
    d.rectangle([bx0, Y(.28), bx1, gy0], fill=cream)
    d.rectangle([bx0, Y(.28), bx1, Y(.30)], fill=shade)
    cx = X(.5)
    d.ellipse([cx - X(.17), Y(.07), cx + X(.17), Y(.07) + X(.34)], fill=green)           # dome
    d.rectangle([cx - X(.17), Y(.20), cx + X(.17), Y(.28)], fill=cream)
    d.ellipse([cx - X(.13), Y(.10), cx - X(.07), Y(.10) + X(.07)], fill=(255, 255, 255, 40))
    d.line([cx, Y(.07), cx, Y(.035)], fill=(222, 178, 70), width=5)
    d.arc([cx - 11, Y(.012), cx + 11, Y(.012) + 22], 35, 325, fill=(222, 178, 70), width=5)    # crescent finial
    d.pieslice([cx - X(.09), Y(.30), cx + X(.09), Y(.30) + X(.18)], 180, 360, fill=(60, 96, 84))
    d.rectangle([cx - X(.09), Y(.30) + X(.09), cx + X(.09), gy0], fill=(60, 96, 84))       # the big arch
    d.pieslice([cx - X(.065), Y(.34), cx + X(.065), Y(.34) + X(.13)], 180, 360, fill=(240, 232, 210))
    d.rectangle([cx - X(.065), Y(.34) + X(.065), cx + X(.065), gy0], fill=(232, 224, 200))
    for ax in (.30, .39, .61, .70):                                       # side arches
        x0 = X(ax)
        d.pieslice([x0 - X(.03), Y(.40), x0 + X(.03), Y(.40) + X(.06)], 180, 360, fill=(60, 96, 84))
        d.rectangle([x0 - X(.03), Y(.40) + X(.03), x0 + X(.03), gy0 - Y(.02)], fill=(60, 96, 84))
    d.rectangle([0, gy0 - Y(.02), BW, gy0], fill=(206, 192, 164))
    img = _perspective_floor(img.convert("RGB"), BW, BH, gy0, (236, 230, 214), (206, 198, 178), (150, 140, 116), Y(.45), spokes=22, rows=11, span=1.4, alpha=90)
    d = _pen(img, "RGBA")
    d.polygon([(X(.44), gy0), (X(.56), gy0), (X(.80), BH), (X(.20), BH)], fill=(40, 130, 92, 40))   # a green carpet strip
    img = img.convert("RGB")

    def lights(img, look):
        if look.time != "night":
            return img
        img = _stars_and_moon(img, BW, BH, 29, moon=(.40, .02), sky=.20)
        for ax in (.30, .39, .61, .70, .5):
            img = _glow(img, X(ax), Y(.52), X(.05), (150, 255, 200, 120))
        return _glow(img, X(.5), Y(.18), X(.2), (150, 255, 210, 55))
    return img, lights


# ------------------------------------------------------------------ office
def paint_office(W, H, look):
    """An office: cool grey walls, a window onto a city skyline, a glass partition, a wall clock, shelves and a carpet."""
    night = look.time == "night"
    BW, BH, X, Y = _canvas(W, H)
    rnd = random.Random(91)
    img = Image.new("RGB", (BW, BH), (226, 230, 234))
    gy0 = int(Y(HORIZON))
    img.paste(_gradient(BW, gy0, (232, 236, 240), (210, 216, 224)), (0, 0))
    d = _pen(img, "RGBA")
    d.rectangle([0, 0, BW, Y(.035)], fill=(246, 247, 249, 255))
    d.rectangle([0, gy0 - Y(.03), BW, gy0], fill=(120, 130, 144, 255))
    wx0, wx1, wy0, wy1 = X(.10), X(.52), Y(.08), Y(.46)                            # big window with a skyline
    d.rectangle([wx0 - 10, wy0 - 10, wx1 + 10, wy1 + 10], fill=(120, 130, 144, 255))
    img.paste(_gradient(int(wx1 - wx0), int(wy1 - wy0), SKY_TOP, SKY_LOW), (int(wx0), int(wy0)))
    d = _pen(img, "RGBA")
    x = wx0
    while x < wx1:
        w, h = rnd.uniform(.03, .06) * BW, rnd.uniform(.06, .22) * BH
        d.rectangle([x, wy1 - h, min(x + w, wx1), wy1], fill=rnd.choice([(150, 166, 184, 255), (132, 150, 170, 255), (166, 180, 196, 255)]))
        for wy in range(int(wy1 - h + 8), int(wy1 - 6), 16):
            for k in range(2):
                d.rectangle([x + 6 + k * w * .45, wy, x + 6 + k * w * .45 + 6, wy + 8], fill=(214, 226, 236, 255))
        x += w + 4
    for k in (1, 2):
        d.line([wx0 + (wx1 - wx0) * k / 3, wy0, wx0 + (wx1 - wx0) * k / 3, wy1], fill=(120, 130, 144, 255), width=6)
    d.rectangle([wx0 - 14, wy1 + 10, wx1 + 14, wy1 + 22], fill=(246, 247, 249, 255))
    cx, cy, r = X(.64), Y(.14), X(.04)                                                # wall clock
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(250, 250, 248, 255), outline=(60, 66, 76, 255), width=5)
    d.line([cx, cy, cx, cy - r * .7], fill=(60, 66, 76, 255), width=4)
    d.line([cx, cy, cx + r * .5, cy + r * .2], fill=(60, 66, 76, 255), width=4)
    for k in range(2):                                                                # framed charts
        fx = X(.58 + k * .12)
        d.rectangle([fx, Y(.24), fx + X(.10), Y(.38)], fill=(250, 250, 248, 255), outline=(120, 130, 144, 255), width=5)
        for b in range(4):
            d.rectangle([fx + 12 + b * X(.02), Y(.36) - (b + 2) * Y(.016), fx + 12 + b * X(.02) + X(.012), Y(.36)],
                        fill=((70, 120, 170, 255), (232, 190, 80, 255), (90, 150, 100, 255), (196, 76, 66, 255))[b])
    d.rectangle([X(.84), Y(.08), X(.98), gy0 - Y(.03)], fill=(176, 186, 198, 200), outline=(120, 130, 144, 255), width=6)   # glass partition
    d.rectangle([X(.84), Y(.08), X(.98), Y(.12)], fill=(120, 130, 144, 255))
    img = _perspective_floor(img.convert("RGB"), BW, BH, gy0, (96, 112, 134), (74, 88, 110), (54, 66, 86), Y(.40), spokes=22, rows=10, span=1.4, alpha=70)
    d = _pen(img, "RGBA")
    d.polygon([(X(.30), Y(.66)), (X(.70), Y(.66)), (X(.84), Y(.93)), (X(.16), Y(.93))], outline=(236, 190, 90, 150), width=4)
    img = img.convert("RGB")

    def lights(img, look):
        if look.time != "night":
            return img
        for k in range(3):
            img = _glow(img, X(.2 + k * .3), Y(.04), X(.14), (236, 246, 255, 120))
        return _glow(img, X(.5), Y(.62), X(.55), (236, 246, 255, 60))
    return img, lights


# ------------------------------------------------------------------ police station (thana)
def paint_police_station(W, H, look):
    """A police station front room: khaki walls, a navy sign with a star shield, notice boards, cell bars and a tiled floor."""
    night = look.time == "night"
    BW, BH, X, Y = _canvas(W, H)
    rnd = random.Random(101)
    img = Image.new("RGB", (BW, BH), (226, 214, 184))
    gy0 = int(Y(HORIZON))
    img.paste(_gradient(BW, gy0, (232, 222, 194), (214, 200, 166)), (0, 0))
    d = _pen(img, "RGBA")
    d.rectangle([0, 0, BW, Y(.035)], fill=(246, 240, 224, 255))
    d.rectangle([0, Y(.42), BW, gy0 - Y(.03)], fill=(46, 72, 112, 255))                  # navy lower wall
    d.rectangle([0, Y(.42), BW, Y(.435)], fill=(236, 214, 150, 255))
    d.rectangle([0, gy0 - Y(.03), BW, gy0], fill=(28, 46, 76, 255))
    sx, sy, sw, sh = X(.30), Y(.07), X(.40), Y(.15)                                     # sign board with a star shield
    d.rectangle([sx, sy, sx + sw, sy + sh], fill=(46, 72, 112, 255), outline=(236, 214, 150, 255), width=6)
    mx, my = sx + sw / 2, sy + sh / 2
    shield = [(mx - X(.04), my - Y(.05)), (mx + X(.04), my - Y(.05)), (mx + X(.04), my + Y(.01)), (mx, my + Y(.06)), (mx - X(.04), my + Y(.01))]
    d.polygon(shield, fill=(236, 214, 150, 255))
    star = [(mx + math.cos(a * math.pi / 5 - math.pi / 2) * (X(.022) if a % 2 == 0 else X(.009)),
             my - Y(.01) + math.sin(a * math.pi / 5 - math.pi / 2) * (X(.022) if a % 2 == 0 else X(.009))) for a in range(10)]
    d.polygon(star, fill=(46, 72, 112, 255))
    for bx in (.06, .72):                                                               # notice boards with "wanted" posters
        x0 = X(bx)
        d.rectangle([x0, Y(.26), x0 + X(.20), Y(.40)], fill=(150, 108, 76, 255))
        d.rectangle([x0 + 8, Y(.265), x0 + X(.20) - 8, Y(.395)], fill=(236, 218, 176, 255))
        for k in range(3):
            px = x0 + 14 + k * X(.062)
            d.rectangle([px, Y(.28), px + X(.048), Y(.375)], fill=(250, 248, 240, 255), outline=(120, 100, 80, 255), width=2)
            d.ellipse([px + X(.012), Y(.295), px + X(.036), Y(.295) + X(.024)], fill=(110, 96, 86, 255))
            d.rectangle([px + 5, Y(.345), px + X(.043), Y(.355)], fill=(150, 140, 130, 255))
    cx0, cx1 = X(.40), X(.60)                                                           # cell bars (middle)
    d.rectangle([cx0 - 10, Y(.26), cx1 + 10, gy0 - Y(.03)], fill=(40, 40, 46, 255))
    d.rectangle([cx0, Y(.28), cx1, gy0 - Y(.03)], fill=(70, 70, 78, 255))
    for k in range(9):
        bxx = cx0 + (cx1 - cx0) * k / 8
        d.rectangle([bxx - 3, Y(.28), bxx + 3, gy0 - Y(.03)], fill=(150, 154, 162, 255))
    for by in (.34, .50):
        d.rectangle([cx0, Y(by), cx1, Y(by) + Y(.014)], fill=(150, 154, 162, 255))
    fx = X(.90)                                                                         # flag
    d.rectangle([fx, Y(.12), fx + 5, gy0 - Y(.03)], fill=(190, 190, 196, 255))
    d.rectangle([fx + 5, Y(.12), fx + 5 + X(.07), Y(.12) + Y(.06)], fill=(24, 110, 60, 255))
    d.rectangle([fx + 5, Y(.12), fx + 5 + X(.018), Y(.12) + Y(.06)], fill=(250, 250, 250, 255))
    img = _perspective_floor(img.convert("RGB"), BW, BH, gy0, (196, 184, 160), (166, 152, 124), (120, 108, 84), Y(.40), spokes=20, rows=10, span=1.3, alpha=90)
    img = img.convert("RGB")

    def lights(img, look):
        if look.time != "night":
            return img
        img = _glow(img, X(.5), Y(.10), X(.6), (255, 236, 180, 130))
        return _glow(img, X(.5), Y(.62), X(.5), (255, 228, 170, 60))
    return img, lights


scn.register_location("street", paint_street)
scn.register_location("drawing_room", paint_drawing_room)
scn.register_location("school", paint_school)
scn.register_location("park", paint_park)
scn.register_location("road", paint_road)
scn.register_location("home", paint_home)
scn.register_location("kitchen", paint_kitchen)
scn.register_location("tv_room", paint_tv_room)
scn.register_location("hospital", paint_hospital)
scn.register_location("field", paint_field)
scn.register_location("masjid", paint_masjid)
scn.register_location("office", paint_office)
scn.register_location("police_station", paint_police_station)
