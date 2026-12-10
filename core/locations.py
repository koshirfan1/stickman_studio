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


scn.register_location("street", paint_street)
scn.register_location("drawing_room", paint_drawing_room)
scn.register_location("school", paint_school)
scn.register_location("park", paint_park)
