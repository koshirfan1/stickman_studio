"""Reference quality, step 7: every place is really painted, and the new TV room. Offline, deterministic."""
import hashlib
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import scene as scn, storybook
from core.agents import vocab
from core.assets import drawn
from core.assets.manifest import TIMES, WEATHERS


def sha(loc, t="day", w="clear"):
    return hashlib.sha1(storybook.paint_location(120, 200, scn.Look(loc, t, w)).tobytes()).hexdigest()


class Everything(unittest.TestCase):
    def test_every_location_in_the_library_has_its_own_painter_and_its_own_picture(self):
        locs = list(vocab.LOCATIONS)
        self.assertIn("kitchen", locs)
        self.assertIn("tv_room", locs)
        self.assertEqual(scn.missing_painters(locs), [])                  # nobody falls back to another background
        self.assertEqual(len({sha(l) for l in locs}), len(locs))          # and no two places look the same (kitchen is not the bazaar)
        self.assertEqual(set(locs), drawn.drawn()["location"])


class TvRoom(unittest.TestCase):
    def test_every_look_renders_at_the_right_size_and_deterministically(self):
        for t in TIMES:
            for w in WEATHERS:
                img = storybook.paint_location(120, 200, scn.Look("tv_room", t, w))
                self.assertEqual(img.size, (int(120 * 1.08), int(200 * 1.04)), (t, w))
        self.assertEqual(sha("tv_room", "night"), sha("tv_room", "night"))
        self.assertNotEqual(sha("tv_room", "day"), sha("tv_room", "night"))

    def test_at_night_the_screen_is_the_brightest_blue_part_of_the_room(self):
        a = np.asarray(storybook.paint_location(270, 480, scn.Look("tv_room", "night", "clear")), np.float32)
        H, W = a.shape[:2]
        screen = a[int(H * .31):int(H * .36), int(W * .66):int(W * .76)].mean(axis=(0, 1))       # the screen
        wall = a[int(H * .20):int(H * .24), int(W * .30):int(W * .40)].mean(axis=(0, 1))         # bare wall
        self.assertGreater(screen[2], wall[2] + 15)                          # bluer / brighter than the wall
        self.assertGreater(screen.sum(), wall.sum())
        day = np.asarray(storybook.paint_location(270, 480, scn.Look("tv_room", "day", "clear")), np.float32)
        self.assertLess(a.mean(), day.mean() * .7)                           # a dark room at night

    def test_a_frame_with_cast_and_the_light_field_renders(self):
        from core.storybook import StorybookRenderer
        R = StorybookRenderer(120, 200, "", "", True, {"look": "storybook"}, 1.0)
        plain = R.frame(3, 1.0, .5, True, "day", "Salam!", "n", 0, 0, ("tv_room", "night", "clear"), (), ["chacha", "gulu"])
        lit = R.frame(3, 1.0, .5, True, "day", "Salam!", "n", 0, 0, ("tv_room", "night", "clear"), (), ["chacha", "gulu"],
                      light={"sources": [{"kind": "tv", "x": .71, "y": .4}], "dark": .2})
        self.assertEqual((plain.size, lit.size), ((120, 200), (120, 200)))
        self.assertNotEqual(plain.tobytes(), lit.tobytes())

    def test_the_library_finds_it_by_name_and_tag(self):
        from core.assets.registry import default_registry
        reg = default_registry()
        self.assertEqual(reg.get("tv_room", "location")["id"], "tv_room")
        self.assertIn("indoor", reg.get("tv_room", "location")["tags"])
        for name in ("tv room", "TV Lounge", "television room"):
            self.assertEqual(reg.resolve(name, "location"), "tv_room", name)
        self.assertEqual(reg.resolve("drawing room", "location"), "drawing_room")     # the old names still go where they went
        self.assertEqual(reg.resolve("living room", "location"), "drawing_room")


if __name__ == "__main__":
    unittest.main()
