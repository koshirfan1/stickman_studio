"""Storybook look: a painted market-square background, an original cartoon cast
(several characters in one scene) and long cast shadows on the ground.

Enable it with  style={"look": "storybook"}. A scene may use the character library index as its "speaker".
to choose who talks.  Everything is drawn with Pillow, no image files are needed,
so the characters and the background can later be swapped for hand-made art.
"""
import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from core import scene as scn
from core.engine import Renderer, THEMES, load_font


# ------------------------------------------------------------------ small helpers
def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def dark(c, f=.58):
    return tuple(int(v * f) for v in c[:3])


def lerp(a, b, t):
    return a + (b - a) * t


class Ink:
    """ImageDraw in 'design units': every coordinate is multiplied by k."""

    def __init__(self, im, k):
        self.d = ImageDraw.Draw(im)
        self.k = k

    def _w(self, w):
        return max(1, int(round(w * self.k)))

    def _kw(self, fill, line, w):
        return dict(outline=dark(fill), width=self._w(w)) if line else {}

    def ell(self, cx, cy, rx, ry, fill, line=True, w=3):
        k = self.k
        self.d.ellipse([(cx - rx) * k, (cy - ry) * k, (cx + rx) * k, (cy + ry) * k], fill=fill, **self._kw(fill, line, w))

    def rr(self, x0, y0, x1, y1, r, fill, line=True, w=3):
        k = self.k
        self.d.rounded_rectangle([x0 * k, y0 * k, x1 * k, y1 * k], radius=r * k, fill=fill, **self._kw(fill, line, w))

    def poly(self, pts, fill, line=True, w=3):
        k = self.k
        p = [(x * k, y * k) for x, y in pts]
        self.d.polygon(p, fill=fill)
        if line:
            self.d.line(p + [p[0]], fill=dark(fill), width=self._w(w), joint="curve")

    def dome(self, cx, cy, rx, ry, fill, w=3):
        """Upper half of an ellipse (a cap)."""
        k = self.k
        self.d.pieslice([(cx - rx) * k, (cy - ry) * k, (cx + rx) * k, (cy + ry) * k], 180, 360, fill=fill, outline=dark(fill), width=self._w(w))

    def rot(self, cx, cy, rx, ry, ang, fill, line=True, w=3):
        c, s = math.cos(ang), math.sin(ang)
        pts = []
        for j in range(28):
            a = j / 28 * 2 * math.pi
            x, y = rx * math.cos(a), ry * math.sin(a)
            pts.append((cx + x * c - y * s, cy + x * s + y * c))
        self.poly(pts, fill, line, w)

    def line(self, a, b, w, fill):
        k = self.k
        self.d.line([a[0] * k, a[1] * k, b[0] * k, b[1] * k], fill=fill, width=self._w(w))
        r = w * k / 2
        for p in (a, b):
            self.d.ellipse([p[0] * k - r, p[1] * k - r, p[0] * k + r, p[1] * k + r], fill=fill)

    def limb(self, pts, w, fill):
        """A bent arm: outline pass first, then the fill, so the joint looks clean."""
        for col, ww in ((dark(fill), w + 6), (fill, w)):
            for a, b in zip(pts, pts[1:]):
                self.line(a, b, ww, col)

    def arc(self, cx, cy, rx, ry, a0, a1, w, fill):
        k = self.k
        self.d.arc([(cx - rx) * k, (cy - ry) * k, (cx + rx) * k, (cy + ry) * k], a0, a1, fill=fill, width=self._w(w))


# ------------------------------------------------------------------ the cast (all original characters)
GOLD = (222, 178, 70)
CAST = [
    dict(name="Chacha Bilal", h=1.0, bw=100, hrx=100, hry=108, skin=(233, 172, 122), hair=(48, 34, 30),
         top=(34, 118, 108), sleeve=(34, 118, 108), inner=(244, 232, 205), pants=(246, 242, 228), shoe=(122, 72, 42),
         ext=46, belly=True, dots=True, buttons=True, stache=True, teeth=True, nose=1.35, hat="topi"),
    dict(name="Gulu", h=.78, bw=62, hrx=92, hry=96, skin=(226, 160, 114), hair=(40, 28, 26),
         top=(212, 66, 58), sleeve=(212, 66, 58), pants=(58, 88, 168), shoe=(240, 240, 235),
         ext=0, stripes=True, shorts=True, short_sleeve=True, teeth=True, nose=.8, hat="cap", cap=(58, 150, 92)),
    dict(name="Khala Rukhsana", h=.95, bw=90, hrx=92, hry=100, skin=(222, 164, 124), hair=(60, 40, 36),
         top=(122, 72, 150), sleeve=(122, 72, 150), pants=(108, 60, 138), shoe=(206, 172, 62),
         ext=70, nose=.95, hat="dupatta", dup=(232, 108, 150), earring=True),
]
CW, CH, GY = 460, 700, 660   # design box of one character, feet on y = GY


from core import face as face_mod
from core import gesture as gesture_mod


def draw_char(sp, ps, i, e, talk, kind, blink, ph, face=None, gesture=None):
    """One character as an RGBA image CW*ps x CH*ps. e = voice level 0..1, ph = idle angle.
    `face` = a core/face.py id: brows, eyes and mouth come from that preset; None = the face this function always drew.
    `gesture` = a core/gesture.py pose: where the hands go; None = the arms this function always drew."""
    ss = 2
    k = ps * ss
    cwp, chp = int(CW * ps), int(CH * ps)
    im = Image.new("RGBA", (cwp * ss, chp * ss), (255, 255, 255, 0))
    ink = Ink(im, k)
    cx, h, bw = CW / 2, sp["h"], sp["bw"]
    hrx, hry, skin = sp["hrx"], sp["hry"], sp["skin"]
    leg, th = 115 * h, 215 * h
    jump = abs(math.sin(i * .3)) * 38 if (talk and kind == "ex") else 0
    if talk:
        bob, sway = -e * 6, math.sin(i * .35) * 3
    else:
        bob, sway = math.sin(ph) * 4, math.sin(ph) * 6
    gy = GY - jump
    ink.ell(cx, GY, bw * 1.05, 13, (50, 30, 20, 70), line=False)

    # legs + shoes
    hips = gy - leg
    for s in (-1, 1):
        x = cx + s * bw * .42 + s * sway * .4
        if sp.get("shorts"):
            ink.rr(x - 21 * h, hips + 40 * h, x + 21 * h, gy - 16, 8, skin)
            ink.rr(x - 27 * h, hips - 10, x + 27 * h, hips + 64 * h, 10, sp["pants"])
        else:
            ink.rr(x - 25 * h, hips - 10, x + 25 * h, gy - 14, 10, sp["pants"])
        ink.ell(x + s * 8, gy - 10, 34 * h, 15 * h, sp["shoe"])

    # torso
    ttop = hips - th + bob
    ext = sp.get("ext", 0)
    ink.rr(cx - bw, ttop, cx + bw, hips + ext, bw * .55, sp["top"])
    if sp.get("belly"):
        ink.ell(cx, ttop + th * .66, bw * 1.08, th * .46, sp["top"])
    if sp.get("inner"):
        ink.poly([(cx - 30, ttop - 2), (cx + 30, ttop - 2), (cx, ttop + 62)], sp["inner"])
    if sp.get("dots"):
        for r in range(5):
            for c in range(-2, 3):
                x, y = cx + c * bw * .38 + (r % 2) * bw * .19, ttop + th * .22 + r * th * .2
                if abs(x - cx) < bw * .82 and abs(x - cx) > 14:
                    ink.ell(x, y, 5, 5, GOLD, line=False)
    if sp.get("buttons"):
        for r in range(4):
            ink.ell(cx, ttop + 78 + r * 46, 7, 7, GOLD)
    if sp.get("stripes"):
        for r in range(3):
            ink.rr(cx - bw + 5, ttop + 34 + r * 40, cx + bw - 5, ttop + 48 + r * 40, 4, (250, 244, 232), line=False)
    if sp.get("dup"):  # dupatta drape across the chest
        ink.poly([(cx - bw * .95, ttop + 8), (cx - bw * .3, ttop - 4), (cx + bw * 1.0, hips + ext * .55), (cx + bw * .4, hips + ext * .7)], sp["dup"])
    ink.rr(cx - 26, ttop - 24, cx + 26, ttop + 24, 10, skin)  # neck

    # head
    hy = ttop - hry * .78
    if sp["hat"] == "dupatta":
        ink.ell(cx, hy - hry * .04, hrx * 1.22, hry * 1.12, sp["dup"])
    for s in (-1, 1):
        ink.ell(cx + s * hrx * .97, hy + hry * .06, hrx * .17, hry * .2, skin)
        if sp.get("earring"):
            ink.ell(cx + s * hrx * .97, hy + hry * .3, 7, 11, GOLD)
    ink.ell(cx, hy, hrx, hry, skin)
    for s in (-1, 1):
        ink.ell(cx + s * hrx * .56, hy + hry * .3, hrx * .2, hry * .12, mix(skin, (240, 120, 110), .45), line=False)
    # eyes
    look = math.sin(i * .03) * 4
    ey = hy - hry * .1
    if face is not None:
        face_mod.draw_eyes_brows(ink, sp, cx, hy, hrx, hry, face, blink or (i % 90) < 3, look)
    else:
        for s in (-1, 1):
            ex = cx + s * hrx * .38
            rx_, ry_ = hrx * .2, hrx * (.27 if kind == "ex" and talk else .24)
            if blink:
                ink.line((ex - rx_, ey + 4), (ex + rx_, ey + 4), 4, dark(skin, .35))
            else:
                ink.ell(ex, ey, rx_, ry_, (252, 250, 245))
                ink.ell(ex + look, ey + 2, hrx * .095, hrx * .095, (30, 22, 20), line=False)
                ink.ell(ex + look + 3, ey - 2, 3.2, 3.2, (255, 255, 255), line=False)
            lift = 12 + (e * 10 if talk else 0) + (10 if (kind == "q" and talk and s > 0) else 0)
            ink.line((ex - rx_, ey - ry_ - lift + 6), (ex + rx_, ey - ry_ - lift - (4 if s > 0 else 0)), 7, sp["hair"])
    # nose
    ink.ell(cx, hy + hry * .14, hrx * .13 * sp.get("nose", 1), hrx * .1 * sp.get("nose", 1), mix(skin, (190, 100, 80), .35))
    # moustache + mouth
    my = hy + hry * .5
    if sp.get("stache"):
        for s in (-1, 1):
            ink.rot(cx + s * hrx * .27, hy + hry * .36, hrx * .34, hrx * .1, s * -.25, sp["hair"])
            ink.ell(cx + s * hrx * .6, hy + hry * .27, hrx * .07, hrx * .07, sp["hair"], line=False)
    if face is not None:
        face_mod.draw_mouth(ink, sp, cx, hy, hrx, hry, face, i, e, talk)
    else:
        if talk:
            op = (6 + e * 36) * (hrx / 95)
            ink.ell(cx, my + op / 2, hrx * .21 * (1 + .15 * math.sin(i * .9)), op / 2 + 2, (112, 22, 32))
            if op > 16:
                ink.ell(cx, my + op * .8, hrx * .13, op * .22, (226, 100, 110), line=False)
            if sp.get("teeth") and op > 10:
                ink.rr(cx - hrx * .15, my + 2, cx + hrx * .15, my + 10, 3, (252, 250, 245), line=False)
        else:
            ink.arc(cx, my - 6, hrx * .24, hry * .16, 15, 165, 5, dark(skin, .4))

    # head gear
    if sp["hat"] == "topi":
        ink.rr(cx - hrx * .84, hy - hry * 1.0, cx + hrx * .84, hy - hry * .52, 16, (140, 34, 54))
        ink.rr(cx - hrx * .88, hy - hry * .66, cx + hrx * .88, hy - hry * .5, 6, GOLD)
        for s in (-1, 0, 1):
            ink.rot(cx + s * hrx * .4, hy - hry * .83, 9, 9, math.pi / 4, GOLD, line=False)
    elif sp["hat"] == "cap":
        ink.dome(cx, hy - hry * .28, hrx * 1.0, hry * .7, sp["cap"])
        ink.rot(cx + hrx * .72, hy - hry * .56, hrx * .5, hry * .13, .08, dark(sp["cap"], .8))
        ink.ell(cx, hy - hry * .98, 9, 9, (240, 240, 235))
    elif sp["hat"] == "dupatta":
        ink.ell(cx, hy - hry * .86, hrx * 1.0, hry * .36, sp["dup"])
        ink.arc(cx, hy - hry * .42, hrx * .84, hry * .35, 200, 340, 8, sp["hair"])

    # arms (drawn last so hands can reach the face)
    for s in (-1, 1):
        sx, sy = cx + s * bw * .84, ttop + 38 * h
        if gesture:
            hx, hy2 = gesture_mod.hand(gesture, s, sx, sy, cx, (hy, hrx, hry), ttop, th, bw, h, i)
        elif talk and kind == "ex":
            hx, hy2 = sx + s * 95, sy - 150 - e * 30
        elif talk and kind == "q":
            if s > 0:
                hx, hy2 = cx + hrx * .3, hy + hry * .92
            else:
                hx, hy2 = sx - 120, sy + 40 + math.sin(i * .2) * 8
        elif talk:
            if s < 0:
                hx, hy2 = sx - 85 - e * 10, sy + 55 - e * 70 + math.sin(i * .5) * 14
            else:
                hx, hy2 = sx + 100, sy + 20 - e * 80 + math.sin(i * .6 + 1) * 18
        else:
            hx, hy2 = sx + s * 18 + math.sin(ph) * 4, sy + 182 * h + math.sin(ph) * 5
        L1 = 100 * h
        dx, dy = hx - sx, hy2 - sy
        dist = math.hypot(dx, dy)
        if dist > 2 * L1 - 2:
            f = (2 * L1 - 2) / dist
            hx, hy2, dx, dy, dist = sx + dx * f, sy + dy * f, dx * f, dy * f, 2 * L1 - 2
        b = math.sqrt(max(0.0, L1 * L1 - (dist / 2) ** 2))
        nx, ny = -dy / max(dist, 1e-6), dx / max(dist, 1e-6)
        mx, my2 = sx + dx / 2, sy + dy / 2
        e1, e2 = (mx + nx * b, my2 + ny * b), (mx - nx * b, my2 - ny * b)
        el = e1 if (e1[0] - cx) * s > (e2[0] - cx) * s else e2
        if sp.get("short_sleeve"):
            ink.limb([(sx, sy), (lerp(sx, el[0], .45), lerp(sy, el[1], .45))], 42 * h, sp["sleeve"])
            ink.limb([(lerp(sx, el[0], .45), lerp(sy, el[1], .45)), el, (hx, hy2)], 34 * h, skin)
        else:
            ink.limb([(sx, sy), el, (hx, hy2)], 40 * h, sp["sleeve"])
        ink.ell(hx, hy2, 25 * h, 25 * h, skin)

    if kind == "q" and talk:
        ink.d.text(((cx + hrx * .85) * k, (hy - hry * 1.35) * k), "?", font=load_font(80 * k),
                   fill=(255, 214, 70), stroke_width=max(1, int(5 * k)), stroke_fill=(70, 40, 20))
    return im.resize((cwp, chp), Image.BOX)


_shadows = {}      # id(picture) -> (picture, feet_row, alpha, result): a character standing still keeps the same picture, so its shadow is made once


def make_shadow(char_img, feet_row, alpha):
    """Long shadow lying on the floor: the silhouette squashed and leaning to the right."""
    hit = _shadows.get(id(char_img))
    if hit and hit[0] is char_img and hit[1] == feet_row and hit[2] == alpha:
        return hit[3]
    out = _make_shadow(char_img, feet_row, alpha)
    if len(_shadows) >= 12:
        _shadows.pop(next(iter(_shadows)))
    _shadows[id(char_img)] = (char_img, feet_row, alpha, out)
    return out


def _make_shadow(char_img, feet_row, alpha):
    w, hgt = char_img.size
    squash, shear = .42, .5
    a = char_img.getchannel("A").point(lambda v: int(v * alpha))
    wo, ho = w + int(feet_row * shear) + 4, int(feet_row * squash) + 8
    gout = ho - 4
    coef = (1, shear / squash, -shear / squash * gout, 0, 1 / squash, feet_row - gout / squash)
    sh = a.transform((wo, ho), Image.AFFINE, coef, Image.BILINEAR)
    return sh.filter(ImageFilter.GaussianBlur(max(1.0, w / 160))), gout


# ------------------------------------------------------------------ painted background
def _gradient(w, h, top, bot):
    t = np.linspace(0, 1, h)[:, None, None]
    a = np.array(top, dtype=float)[None, None, :] * (1 - t) + np.array(bot, dtype=float)[None, None, :] * t
    return Image.fromarray(np.repeat(a, w, axis=1).astype(np.uint8))


def _blob(base, box, color, blur):
    lay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    ImageDraw.Draw(lay).ellipse(box, fill=color)
    return Image.alpha_composite(base.convert("RGBA"), lay.filter(ImageFilter.GaussianBlur(blur))).convert("RGB")


def paint_bazaar(W, H, look):
    """The bazaar: a warm market square (hills, big tree, stalls, wall, fountain, tiled floor). Returns the raw picture
    (no time/weather grading) and a function that adds the lamps over the stalls at night."""
    night = look.time == "night"
    BW, BH = int(W * 1.08), int(H * 1.04)
    rnd = random.Random(11)
    X = lambda f: f * BW
    Y = lambda f: f * BH
    img = Image.new("RGB", (BW, BH), (226, 188, 134))
    img.paste(_gradient(BW, int(Y(.62)), (118, 174, 206), (246, 214, 162)), (0, 0))
    d = ImageDraw.Draw(img)

    if not night:  # sun and clouds
        img = _blob(img, [X(.12), Y(.05), X(.34), Y(.05) + X(.22)], (255, 232, 160, 235), BW * .012)
        lay = Image.new("RGBA", img.size, (0, 0, 0, 0)); ld = ImageDraw.Draw(lay)
        for cxf, cyf in ((.62, .09), (.30, .17), (.86, .13)):
            for _ in range(7):
                mx, my = X(cxf) + rnd.uniform(-.07, .07) * BW, Y(cyf) + rnd.uniform(-.008, .008) * BH
                rx, ry = rnd.uniform(.03, .07) * BW, rnd.uniform(.008, .018) * BH
                ld.ellipse([mx - rx, my - ry, mx + rx, my + ry], fill=(255, 250, 240, 120))
        img = Image.alpha_composite(img.convert("RGBA"), lay.filter(ImageFilter.GaussianBlur(BW * .01))).convert("RGB")
        d = ImageDraw.Draw(img)

    # hills
    for base, amp, f1, f2, ph, col in ((.33, .035, 3.2, 7.0, .4, (122, 164, 104)), (.37, .04, 2.1, 5.3, 1.7, (92, 138, 84))):
        pts = [(x, BH * base + BH * amp * (math.sin(x / BW * f1 * math.pi + ph) + .5 * math.sin(x / BW * f2 * math.pi + ph * 2)))
               for x in range(0, BW + 16, 16)]
        d.polygon(pts + [(BW, Y(.62)), (0, Y(.62))], fill=col)

    # wall on the right with arch and shutters
    wx = X(.52)
    d.rectangle([wx, Y(.02), BW, Y(.62)], fill=(236, 204, 154))
    d.rectangle([wx, Y(.02), BW, Y(.045)], fill=(212, 176, 126))
    d.rectangle([wx - 6, Y(.02), wx + 4, Y(.62)], fill=(200, 164, 116))
    for cxf in (.66, .90):
        d.rectangle([X(cxf) - X(.05), Y(.12), X(cxf) + X(.05), Y(.26)], fill=(160, 112, 76))
        d.rectangle([X(cxf) - X(.04), Y(.13), X(cxf) + X(.04), Y(.25)], fill=(96, 70, 56))
        d.line([X(cxf), Y(.13), X(cxf), Y(.25)], fill=(160, 112, 76), width=max(2, int(BW * .006)))
    d.pieslice([X(.70), Y(.40), X(.88), Y(.58)], 180, 360, fill=(120, 80, 58))
    d.rectangle([X(.70), Y(.49), X(.88), Y(.62)], fill=(120, 80, 58))

    # market stalls
    awn = [(214, 92, 72), (244, 196, 80), (74, 146, 172), (238, 234, 222)]
    stall_w = X(.18)
    for n in range(4):
        x0 = X(-.02) + n * (stall_w + X(.005)); y0, y1 = Y(.40), Y(.60)
        if x0 > X(.56):
            break
        d.rectangle([x0, y0, x0 + stall_w, y1], fill=(188, 146, 108))
        aw = (y1 - y0) * .26; sw = stall_w / 6
        for j in range(6):
            c = awn[(n % 2) * 2] if j % 2 == 0 else awn[3]
            d.rectangle([x0 + j * sw, y0, x0 + (j + 1) * sw, y0 + aw], fill=c)
            d.ellipse([x0 + j * sw, y0 + aw - sw * .35, x0 + (j + 1) * sw, y0 + aw + sw * .35], fill=c)
        d.rectangle([x0, y1 - (y1 - y0) * .26, x0 + stall_w, y1], fill=(140, 96, 66))
        for _ in range(14):
            fx = x0 + rnd.uniform(.05, .95) * stall_w; fy = y1 - (y1 - y0) * .30
            r = stall_w * .028
            d.ellipse([fx - r, fy - r * 1.3, fx + r, fy + r * .7], fill=rnd.choice([(222, 70, 60), (246, 170, 50), (120, 170, 70), (240, 210, 80)]))

    # big tree
    tx = X(.22)
    d.polygon([(tx - X(.06), Y(.62)), (tx - X(.025), Y(.30)), (tx + X(.025), Y(.30)), (tx + X(.07), Y(.62))], fill=(122, 86, 62))
    d.polygon([(tx - X(.01), Y(.30)), (tx - X(.15), Y(.20)), (tx - X(.13), Y(.19)), (tx + X(.01), Y(.27))], fill=(122, 86, 62))
    d.polygon([(tx + X(.01), Y(.30)), (tx + X(.17), Y(.19)), (tx + X(.15), Y(.18)), (tx - X(.01), Y(.27))], fill=(122, 86, 62))
    greens = [(64, 112, 58), (88, 138, 68), (118, 160, 84), (146, 180, 100)]
    for _ in range(90):
        ang, rr_ = rnd.uniform(0, 2 * math.pi), rnd.random() ** .6
        bx, by = tx + math.cos(ang) * rr_ * X(.27), Y(.19) + math.sin(ang) * rr_ * Y(.115)
        r = rnd.uniform(.045, .085) * BW
        c = rnd.choice(greens[:3] if by > Y(.18) else greens[1:])
        d.ellipse([bx - r, by - r * .8, bx + r, by + r * .8], fill=c)

    # fountain
    fx, fy = X(.40), Y(.61)
    d.ellipse([fx - X(.2), fy - Y(.02), fx + X(.2), fy + Y(.045)], fill=(196, 176, 150))
    d.ellipse([fx - X(.17), fy - Y(.012), fx + X(.17), fy + Y(.03)], fill=(120, 176, 190))

    # tiled floor in perspective
    gy0 = int(Y(.60))
    floor = _gradient(BW, BH - gy0, (232, 198, 146), (214, 172, 120))
    img.paste(floor, (0, gy0))
    d = ImageDraw.Draw(img, "RGBA")
    vx, vy = BW * .5, Y(.46)
    for j in range(1, 16):
        y = gy0 + (BH - gy0) * (j / 15) ** 1.9
        d.line([0, y, BW, y], fill=(150, 108, 70, 70), width=max(1, int(BW * .0025)))
    for xb in np.linspace(-1.6 * BW, 2.6 * BW, 30):
        x0 = vx + (xb - vx) * (gy0 - vy) / (BH - vy)
        d.line([x0, gy0, xb, BH], fill=(150, 108, 70, 70), width=max(1, int(BW * .0025)))
    d.ellipse([fx - X(.2), fy - Y(.02), fx + X(.2), fy + Y(.045)], fill=(196, 176, 150, 255))
    d.ellipse([fx - X(.17), fy - Y(.012), fx + X(.17), fy + Y(.03)], fill=(120, 176, 190, 255))
    img = img.convert("RGB")

    stall_x = [X(-.02) + n * (stall_w + X(.005)) + stall_w / 2 for n in range(4)]

    def lights(img, look):
        if look.time != "night":
            return img
        d = ImageDraw.Draw(img)
        for _ in range(70):
            sx, sy, ss_ = rnd.uniform(0, BW), rnd.uniform(0, Y(.28)), rnd.choice((2, 2, 3))
            d.ellipse([sx, sy, sx + ss_, sy + ss_], fill=(250, 250, 235))
        img = _blob(img, [X(.12), Y(.06), X(.12) + X(.15), Y(.06) + X(.15)], (240, 238, 210, 255), BW * .004)
        for lx in stall_x:  # warm lamps over the stalls
            img = _blob(img, [lx - X(.05), Y(.44), lx + X(.05), Y(.44) + X(.1)], (255, 214, 120, 140), BW * .02)
        return img
    return img.convert("RGB"), lights


def grade(img, look):
    """Time of day and weather, the same for every location: colour cast, soft vignette, slight blur.
    (day, clear), (night, clear) and (day, rain) are exactly what the old 'theme' tints produced."""
    BW, BH = img.size
    a = np.asarray(img).astype(np.float32)
    if look.time == "night":
        a = a * np.array([.34, .40, .62]) + np.array([8, 10, 26])
    elif look.weather == "rain":
        g = a.mean(axis=2, keepdims=True)
        a = (a * .45 + g * .55) * .82 + np.array([34, 38, 44])
    elif look.time == "morning":
        a = a * np.array([.97, 1.0, 1.04]) + np.array([6, 9, 14])
    elif look.time == "evening":
        a = a * np.array([1.10, .91, .76])
    else:
        a = a * np.array([1.02, .99, .93])
    if look.weather == "rain" and look.time in ("night", "morning", "evening"):
        g = a.mean(axis=2, keepdims=True)
        a = (a * .6 + g * .4) * .92 + np.array([6, 7, 8])
    elif look.weather == "fog":
        g = a.mean(axis=2, keepdims=True)
        a = (a * .5 + g * .5) * .72 + np.array([62, 64, 68]) * (.5 if look.time == "night" else 1.0)
    elif look.weather == "cloudy":
        g = a.mean(axis=2, keepdims=True)
        a = (a * .68 + g * .32) * .9 + np.array([10, 11, 13])
    yy, xx = np.mgrid[0:BH, 0:BW].astype(np.float32)
    v = 1 - .22 * (((xx - BW / 2) / (BW / 2)) ** 2 + ((yy - BH / 2) / (BH / 2)) ** 2) / 2
    a = a * v[:, :, None]
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(max(.8, BW / 900)))


def paint_location(W, H, look):
    """Layer 1: the picture behind everything. painter -> grade (time, weather) -> lights -> paper grain."""
    img, lights = scn.painter_for(look.location)(W, H, look)
    img = grade(img, look)
    if lights:
        img = lights(img, look)
    BW, BH = img.size
    # paper grain baked into the background
    rng = np.random.RandomState(3)
    g = rng.normal(0, 5.5, (BH, BW, 1)).astype(np.float32)
    arr = np.asarray(img).astype(np.float32) + g
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def paint_background(W, H, theme):
    """Old entry point: the picture an old 'theme' project always had."""
    return paint_location(W, H, scn.from_theme(theme if theme in THEMES else "day"))


scn.register_location("bazaar", paint_bazaar, fallback=True)
from core import locations  # noqa: E402,F401  (registers street, drawing_room, school, park)


# ------------------------------------------------------------------ renderer
SLOTS = [(.30, .88, 1.0), (.64, .73, .56), (.86, .71, .50)]   # x, feet y, scale of each character
FRONT = {1: (.66, .84, .82), 2: (.77, .86, .84)}              # where a back character steps forward to talk
SELECTED_POSITIONS = ((.50, .87, .82), (.25, .75, .52), (.78, .75, .52))   # x, feet y, scale: speaker in front, two more behind
CAPTION_Y = (.31, .80)                      # where the first caption line sits: (tall video, wide video), as a fraction of the height
CAPTION_STEP, CAPTION_SIDE = 75, 160        # distance between caption lines and the empty margin of the caption, in design pixels
PROP_SLOTS = [(.76, .64), (.55, .62), (.89, .615), (.37, .60)]    # x, feet y of the 1st..4th prop of a shot: the back row, behind the cast (the right side is the least crowded)
SHADOW_ALPHA = {"day": .32, "rain": .14, "night": .20}


class StorybookRenderer(Renderer):
    """Same frame() contract as Renderer, with the storybook look and a speaker argument.

    A frame is built from layers, back to front:
      1 background (location painter, graded for time and weather)   2 props (the ones that have a drawing)
      3 characters with their shadows                                4 weather effects
      5 paper grain                                                  6 title and captions, then the scene fade
    """

    def __init__(self, W, H, title, sub, captions, style=None, cap_scale=1.0):
        super().__init__(W, H, title, sub, captions, style, cap_scale)
        self._bg = {}
        self._props = {}
        self._prop_base, self._free_cache = {}, {}
        self._character_art = {}
        self._cache = {}
        self.focus = [None] * len(CAST)
        rng = np.random.RandomState(5)
        g = Image.fromarray(np.clip(rng.normal(118, 34, (H, W)), 0, 255).astype(np.uint8), "L")
        self.grain = Image.merge("RGBA", (g, g, g, Image.new("L", (W, H), 16)))

    def bg(self, look):
        look = scn.Look(*look) if not isinstance(look, str) else scn.from_theme(look if look in THEMES else "day")
        if look not in self._bg:
            if len(self._bg) >= 12:   # a long video with many looks must not keep every picture in memory
                self._bg.pop(next(iter(self._bg)))
            self._bg[look] = paint_location(self.W, self.H, look)
        return self._bg[look]

    def _static_char(self, k, ps, i, blink, face=None, gesture=None):
        ph_i = (i % 72) // 3
        key = (k, round(ps, 3), ph_i, blink) + ((face,) if face else ()) + ((("g", gesture),) if gesture else ())
        if key not in self._cache:
            if len(self._cache) > 160:
                self._cache.clear()
            self._cache[key] = draw_char(CAST[k], ps, i, 0, False, "n", blink, 2 * math.pi * ph_i / 24 + k * 1.3, **({"face": face} if face else {}), **({"gesture": gesture} if gesture else {}))
        return self._cache[key]

    # ---- layers
    def layer_background(self, look, now):
        bg = self.bg(look)
        bw_, bh_ = bg.size
        loc = look.location if isinstance(look, scn.Look) else (look[0] if isinstance(look, (tuple, list)) else None)
        if scn.is_indoor(loc) and scn.has_painter(loc):            # a room stays put: same wall and furniture in every shot and every cut (the picture is cropped from its middle)
            ox, oy = (bw_ - self.W) // 2, (bh_ - self.H) // 2
            return bg.crop((ox, oy, ox + self.W, oy + self.H))
        ox = int(clamp01(.5 + .5 * math.sin(now * .25)) * (bw_ - self.W))
        oy = int(clamp01(.5 + .5 * math.sin(now * .17 + 1)) * (bh_ - self.H))
        return bg.crop((ox, oy, ox + self.W, oy + self.H))

    def _prop_picture(self, prop_id):
        """The drawn prop at the right size for this frame (None when it has no drawing). Kept for the whole render."""
        if prop_id not in self._props:
            from core.assets import prop_art
            h = self.H * prop_art.SIZE_HEIGHT[prop_art.size_of(prop_id)]
            self._props[prop_id] = prop_art.image(prop_id, h, max_width_px=self.W * .36)
        return self._props[prop_id]

    def layer_props(self, img, look, now, props=()):
        """The props of the shot, behind the characters: plain ids stand in the back row, prop objects are placed and moved
        freely (core/props_plan.py). A prop with no drawing is skipped."""
        if not props:
            return img
        plain = [p for p in props if isinstance(p, str)]
        if plain:
            img = self._layer_slot_props(img, look, plain)
        free = [p for p in props if isinstance(p, dict)]
        return self._layer_free_props(img, look, now, free) if free else img

    def _layer_slot_props(self, img, look, props):
        from core.assets import prop_art
        items = []
        # the smallest prop gets the best-seen spot (a book hidden behind a character is lost); tall props show anyway
        shown = sorted(list(dict.fromkeys(props))[:len(PROP_SLOTS)], key=lambda p: prop_art.SIZES.index(prop_art.size_of(p)))
        for k, pid in enumerate(shown):
            pic = self._prop_picture(pid)
            if pic is not None:
                items.append((PROP_SLOTS[k][1], PROP_SLOTS[k][0], pic))
        sa = scn.shadow_alpha(look)
        for y, x, pic in sorted(items, key=lambda t: t[0]):
            fy, fx = int(y * self.H), int(x * self.W)
            edge = pic.width // 2 + int(.02 * self.W)
            fx = max(edge, min(self.W - edge, fx))              # a wide prop moves in instead of being cut off by the frame
            sw, sh_ = int(pic.width * .95), max(6, int(pic.width * .16))
            mask = Image.new("L", (sw, sh_), 0)
            ImageDraw.Draw(mask).ellipse([0, 0, sw - 1, sh_ - 1], fill=int(255 * sa))
            mask = mask.filter(ImageFilter.GaussianBlur(max(1.0, sh_ / 5)))
            img.paste(Image.new("RGB", mask.size, (52, 32, 24)), (fx - sw // 2, fy - sh_ // 2), mask)
            img.paste(pic, (fx - pic.width // 2, fy - pic.height), pic)
        return img

    def _free_picture(self, prop_id, height_frac, scale, text=None):
        """A placed prop at the size it has right now. The prop is drawn once at full size and resized from that; an explicit
        height may be wider than the old 36% cap, it is only kept inside the frame's width."""
        from core.assets import prop_art
        if prop_id == "prop.sign":                       # a sign is drawn by code (core/sign_art.py), its words come from the shot
            from core import sign_art
            h = self.H * (height_frac or .2) * scale
            cap = self.W if height_frac else self.W * .5
            key = ("sign", text, round(h), round(cap))
            if key not in self._free_cache:
                if len(self._free_cache) > 240:
                    self._free_cache.clear()
                self._free_cache[key] = sign_art.image(text, h, max_width_px=cap)
            return self._free_cache[key]
        if prop_id not in self._prop_base:
            self._prop_base[prop_id] = prop_art.base_image(prop_id)
        base = self._prop_base[prop_id]
        if base is None:
            return None
        h = self.H * (height_frac if height_frac else prop_art.SIZE_HEIGHT[prop_art.size_of(prop_id)]) * scale
        cap = self.W if height_frac else self.W * .36
        key = (prop_id, round(h), round(cap))
        if key not in self._free_cache:
            if len(self._free_cache) > 240:
                self._free_cache.clear()
            self._free_cache[key] = prop_art.image(prop_id, h, max_width_px=cap, base=base)
        return self._free_cache[key]

    def _layer_free_props(self, img, look, now, objs):
        from core import props_plan
        sa = scn.shadow_alpha(look)
        items = []
        for o in objs:
            st = props_plan.state_at(o, now)
            if not st["visible"] or st["scale"] <= 0:
                continue
            pic = self._free_picture(st["id"], o.get("height"), st["scale"], o.get("text"))
            if pic is None and st["id"] != o["id"]:
                pic = self._free_picture(o["id"], o.get("height"), st["scale"], o.get("text"))   # the swap target has no drawing: keep the first
            if pic is not None:
                y = st["y"] + props_plan.bob_offset(o, now)
                items.append((y, st["x"], pic, o.get("shadow", True)))
        # standing props: the one lower in the picture is nearer; props in the air (shadow false) come last, in front of all of them
        for y, x, pic, shadow in sorted(items, key=lambda t: (t[3] is False, t[0])):
            fy, fx = int(y * self.H), int(x * self.W)
            if shadow:
                sw, sh_ = int(pic.width * .95), max(6, int(pic.width * .16))
                mask = Image.new("L", (sw, sh_), 0)
                ImageDraw.Draw(mask).ellipse([0, 0, sw - 1, sh_ - 1], fill=int(255 * sa))
                mask = mask.filter(ImageFilter.GaussianBlur(max(1.0, sh_ / 5)))
                img.paste(Image.new("RGB", mask.size, (52, 32, 24)), (fx - sw // 2, fy - sh_ // 2), mask)
            img.paste(pic, (fx - pic.width // 2, fy - pic.height), pic)
        return img

    def layer_characters(self, img, look, i, e, talk, kind, speaker):
        return self._layer_characters(img, look, i, e, talk, kind, speaker, None)

    def _character_picture(self, character_id, ps):
        key = (character_id, round(ps, 3))
        if key not in self._character_art:
            from core.assets import character_art
            art = character_art.image(character_id, int(GY * ps))
            if art is None:
                self._character_art[key] = None
            else:
                canvas = Image.new("RGBA", (max(1, int(CW * ps)), max(1, int(CH * ps))), (0, 0, 0, 0))
                width = min(art.width, canvas.width)
                if width < art.width:
                    art = art.resize((width, max(1, round(art.height * width / art.width))), Image.LANCZOS)
                feet = min(canvas.height, int(GY * ps))
                canvas.alpha_composite(art, ((canvas.width - art.width) // 2, max(0, feet - art.height)))
                self._character_art[key] = canvas
        return self._character_art[key]

    @staticmethod
    def _speaking_picture(picture, level):
        picture = picture.copy()
        width = max(4, round(picture.width * .14))
        height = max(2, round(picture.height * (.008 + .035 * max(0.0, min(1.0, level)))))
        x, y = picture.width // 2, round(picture.height * .26)
        ImageDraw.Draw(picture).ellipse((x - width // 2, y - height // 2, x + width // 2, y + height // 2),
                                        fill=(130, 30, 30, 255), outline=(52, 32, 24, 255), width=1)
        return picture

    def _face_kw(self, is_speaker):
        """{"face": id} for a code-drawn character when faces are on for this picture, else {} (the face it always had)."""
        f = getattr(self, "_face", None)
        got = (f[0] if is_speaker else f[1]) if f else None
        g = getattr(self, "_gesture", None) if is_speaker else None
        return {**({"face": got} if got else {}), **({"gesture": g} if g else {})}

    def _speaker_head(self):
        """(x, y) in pixels of the middle of the speaker's head as last drawn, or None (nobody on screen)."""
        got = getattr(self, "_speaker_pic", None)
        bb = got[0].getchannel("A").getbbox() if got else None
        if not bb:
            return None
        from core.layout import HEAD_PART
        return (got[1] + (bb[0] + bb[2]) / 2, got[2] + bb[1] + (bb[3] - bb[1]) * HEAD_PART / 2)

    def _layer_characters(self, img, look, i, e, talk, kind, speaker, cast_present):
        self._speaker_pic = None
        if cast_present is not None:
            return self._layer_selected_characters(img, look, i, e, talk, kind, speaker, cast_present)
        W, H = self.W, self.H
        items = []
        for k, sp in enumerate(CAST):
            want = 1.0 if (k == speaker and k > 0) else 0.0
            self.focus[k] = want if self.focus[k] is None else self.focus[k] + (want - self.focus[k]) * .2
            f = self.focus[k]
            hx, hy, hs = SLOTS[k]
            fr = FRONT.get(k, (hx, hy, hs))
            x, y, s = lerp(hx, fr[0], f) * W, lerp(hy, fr[1], f) * H, lerp(hs, fr[2], f)
            ps = (H / 1920.0) * 1.35 * s
            if k == speaker and talk:
                ci = draw_char(sp, ps, i, float(e), True, kind, False, 0.0, **self._face_kw(True))
            else:
                ci = self._static_char(k, ps, i, (i + k * 37) % 90 < 3, **self._face_kw(k == speaker))
            items.append((y, x, ci, ps))
            if k == speaker:
                self._speaker_pic = (ci, int(x - ci.width / 2), int(y - GY * ps))
        items.sort(key=lambda t: t[0])

        sa = scn.shadow_alpha(look)
        for y, x, ci, ps in items:                      # shadows first, so they lie under every character
            feet = int(GY * ps)
            sh, gout = make_shadow(ci, feet, sa)
            img.paste(Image.new("RGB", sh.size, (52, 32, 24)), (int(x - ci.width / 2), int(y - gout)), sh)
        for y, x, ci, ps in items:
            img.paste(ci, (int(x - ci.width / 2), int(y - GY * ps)), ci)
        return img

    def _layer_selected_characters(self, img, look, i, e, talk, kind, speaker, cast_present):
        from core.agents import vocab

        character_ids = list(vocab.CAST)
        speaker = max(0, min(len(character_ids) - 1, int(speaker or 0)))
        speaker_id = character_ids[speaker]
        present = cast_present if isinstance(cast_present, (list, tuple)) else ()
        if isinstance(cast_present, (list, tuple)) and not cast_present:
            return img                                     # a shot with no characters: only the place and its props
        selected = list(dict.fromkeys(cid for cid in present if cid in character_ids))
        if speaker_id not in selected:
            selected.insert(0, speaker_id)
        selected = [speaker_id] + [cid for cid in selected if cid != speaker_id]
        selected = selected[:3]
        W, H = self.W, self.H
        items = []
        for cid, (x, y, scale) in zip(selected, SELECTED_POSITIONS):
            ps = (H / 1920.0) * 1.35 * scale
            if cid in ("chacha", "gulu", "khala"):
                index = {"chacha": 0, "gulu": 1, "khala": 2}[cid]
                if cid == speaker_id and talk:
                    picture = draw_char(CAST[index], ps, i, float(e), True, kind, False, 0.0, **self._face_kw(True))
                else:
                    picture = self._static_char(index, ps, i, (i + index * 37) % 90 < 3, **self._face_kw(cid == speaker_id))
            else:
                picture = self._character_picture(cid, ps)
                if picture is None:
                    continue
                if cid == speaker_id and talk:
                    picture = self._speaking_picture(picture, float(e))
            items.append((y * H, x * W, picture, int(GY * ps)))
            if cid == speaker_id:
                self._speaker_pic = (picture, int(x * W - picture.width / 2), int(y * H - int(GY * ps)))

        shadow_alpha = scn.shadow_alpha(look)
        for y, x, picture, feet in sorted(items, key=lambda item: item[0]):
            shadow, ground = make_shadow(picture, feet, shadow_alpha)
            img.paste(shadow, (int(x - picture.width / 2), int(y - ground)), shadow)
        for y, x, picture, feet in sorted(items, key=lambda item: item[0]):
            img.paste(picture, (int(x - picture.width / 2), int(y - feet)), picture)
        return img

    def layer_weather(self, img, look):
        if look.weather == "rain":
            d = ImageDraw.Draw(img)
            r = self.r
            for dr in self.drops:
                dr[1] = (dr[1] + r(38)) % self.H; dr[0] = (dr[0] - r(8)) % self.W
                d.line([dr[0], dr[1], dr[0] - r(8), dr[1] + r(dr[2])], fill=(205, 218, 236), width=2)
        return img

    def layer_text(self, img, text):
        W, H, r = self.W, self.H, self.r
        d = ImageDraw.Draw(img)
        if self.title:
            d.text((W // 2, int(H * .12)), self.title, font=self.Ft, fill="white", anchor="mm", stroke_width=r(6), stroke_fill=(60, 36, 24))
        if self.sub:
            d.text((W // 2, int(H * .12) + r(100)), self.sub, font=self.Fs, fill=(255, 230, 120), anchor="mm", stroke_width=r(4), stroke_fill=(60, 36, 24))
        if self.captions and text:
            y = int(H * CAPTION_Y[0 if self.vertical else 1])
            for ln in self.wrap(d, text, self.Fc, W - r(CAPTION_SIDE)):
                d.text((W // 2, y), ln, font=self.Fc, fill="white", anchor="mm", stroke_width=r(6), stroke_fill=(40, 24, 16)); y += r(CAPTION_STEP)
        return img

    def frame(self, i, now, e, talk, theme, text, kind, fade, speaker=0, look=None, props=(), cast_present=None, fx=None, camera=None, face=None, gesture=None, light=None):
        """`look` wins over `theme`; props and selected cast ids add drawn layers."""
        theme = theme if theme in THEMES else "day"
        look = scn.Look(*look) if look else scn.from_theme(theme)
        from core.agents import vocab
        character_ids = list(vocab.CAST)
        speaker = max(0, min(len(character_ids) - 1, int(speaker or 0)))
        if cast_present is None and speaker >= len(CAST):
            cast_present = (character_ids[speaker],)
        self._gesture = gesture                   # the speaker's pose id or None
        self._face = face                         # (speaker's face id, the others' face id) or None: the faces it always had
        img = self.layer_background(look, now)
        img = self.layer_props(img, look, now, props)
        img = self._layer_characters(img, look, i, e, talk, kind, speaker, cast_present)
        img = self.layer_weather(img, look)
        if light:                                 # glow, beams, darker mood: on the layers, before the camera, the grain and the caption
            from core import light as light_mod
            img = light_mod.apply(img, light, now)
        if camera:                                # close-up / push / pan: on the layers, before grain, effects and caption
            from core import camera as camera_mod
            img = camera_mod.apply(img, camera_mod.window(camera, camera.get("p", 0), (self.W, self.H), self._speaker_head()))
        img.paste(self.grain, (0, 0), self.grain)
        if fx:                                    # punch-in / shake: on the finished picture, under the caption
            from core import fx as fx_mod
            img = fx_mod.apply(img, fx)
        img = self.layer_text(img, text)
        if fade > 0:
            img = Image.blend(img, Image.new("RGB", (self.W, self.H), (0, 0, 0)), min(1, fade))
        return img


def clamp01(v):
    return max(0.0, min(1.0, v))
