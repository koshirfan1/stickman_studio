"""The painted locations: every location x time x weather renders, is deterministic and differs from the others."""
import hashlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import scene as scn, storybook
from core.assets.manifest import TIMES, WEATHERS

NEW = ("street", "drawing_room", "school", "park", "road", "home", "kitchen", "hospital", "field", "masjid", "office", "police_station")


class Painted(unittest.TestCase):
    def test_the_new_locations_are_registered_and_no_longer_fall_back(self):
        for loc in NEW + ("bazaar",):
            self.assertTrue(scn.has_painter(loc), loc)
        self.assertEqual(scn.missing_painters(NEW), [])

    def test_every_look_renders_at_the_right_size(self):
        for loc in NEW:
            for t in TIMES:
                for w in WEATHERS:
                    img = storybook.paint_location(120, 200, scn.Look(loc, t, w))
                    self.assertEqual(img.size, (int(120 * 1.08), int(200 * 1.04)), (loc, t, w))

    def test_same_look_same_picture_and_places_differ(self):
        def sha(loc, t="day", w="clear"):
            return hashlib.sha1(storybook.paint_location(120, 200, scn.Look(loc, t, w)).tobytes()).hexdigest()
        self.assertEqual(sha("park"), sha("park"))
        self.assertEqual(len({sha(l) for l in NEW + ("bazaar",)}), len(NEW) + 1)
        self.assertNotEqual(sha("school", "day"), sha("school", "night"))

    def test_a_frame_with_cast_renders_in_each_new_location(self):
        from core import engine
        for loc in NEW:
            im = engine.preview("Salam!", size=(120, 200), style={"look": "storybook"},
                                look={"location": loc, "time": "evening", "weather": "clear"}, cast_present=["chacha", "gulu"])
            self.assertEqual(im.size, (120, 200))


if __name__ == "__main__":
    unittest.main()
