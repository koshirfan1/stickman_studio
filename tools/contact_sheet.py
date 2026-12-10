"""Contact sheet of every painted location x time x weather:  python tools/contact_sheet.py out.png [location ...]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw

from core import scene as scn, storybook

LOOKS = [("day", "clear"), ("evening", "clear"), ("night", "clear"), ("day", "rain"), ("day", "fog")]


def main(out, only=None, W=360, H=640):
    locs = [l for l in scn.painted_locations() if not only or l in only]
    sheet = Image.new("RGB", (W * len(LOOKS), (H + 22) * len(locs)), (30, 30, 30))
    d = ImageDraw.Draw(sheet)
    for r, loc in enumerate(locs):
        for c, (t, w) in enumerate(LOOKS):
            img = storybook.paint_location(W, H, scn.Look(loc, t, w)).crop((0, 0, W, H))
            sheet.paste(img, (c * W, r * (H + 22) + 22))
            d.text((c * W + 6, r * (H + 22) + 5), f"{loc}  {t}/{w}", fill=(240, 240, 240))
    sheet.save(out)
    return locs


if __name__ == "__main__":
    print(main(sys.argv[1], sys.argv[2:] or None))
