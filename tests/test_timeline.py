"""Timeline: which segment, caption and fade belong to a given second."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import scene as scn
from core.timeline import Timeline

DAY, NIGHT = scn.from_theme("day"), scn.from_theme("night")


def tl():
    return Timeline.build(["one", "two", "three"], [(0.0, 1.0), (1.0, 2.0), (2.5, 3.0)], ["day", "night", "night"],
                          [DAY, NIGHT, NIGHT], ["n", "q", "ex"], [0, 1, 2])


class TimelineTests(unittest.TestCase):
    def test_segment_changes_slightly_before_its_start(self):
        t = tl()
        self.assertEqual(t.at(.5).speaker, 0)
        self.assertEqual(t.at(.94).speaker, 0)
        self.assertEqual(t.at(.96).speaker, 1)

    def test_caption_window(self):
        t = tl()
        self.assertEqual(t.at(.5).text, "one")
        self.assertEqual(t.at(2.2).text, "two")            # 0.2 s after the end: still shown
        self.assertEqual(t.at(2.3).text, "")               # a gap with no speech
        self.assertEqual(t.at(2.3).kind, "n")
        self.assertEqual(t.at(2.3).speaker, 1)             # the speaker stays (they are just between lines)
        self.assertEqual(t.at(2.6).text, "three")

    def test_fade_only_when_the_look_changes(self):
        t = tl()
        self.assertEqual(t.at(.5).fade, 0)
        self.assertGreater(t.at(1.0).fade, .9)             # day -> night
        self.assertEqual(t.at(1.4).fade, 0)
        self.assertEqual(t.at(2.5).fade, 0)                # night -> night

    def test_going_backwards_restarts(self):
        t = tl()
        t.at(2.7)
        self.assertEqual(t.at(.2).text, "one")

    def test_no_timings_means_no_captions_and_the_first_look(self):
        t = Timeline.build(["a", "b"], [], ["night", "day"], [NIGHT, DAY], ["n", "n"], [0, 0])
        m = t.at(1.0)
        self.assertEqual((m.text, m.theme, m.look, m.fade), ("", "night", NIGHT, 0))

    def test_empty_timeline_uses_the_default_theme(self):
        m = Timeline.build([], [], [], [], [], [], "rain").at(0)
        self.assertEqual((m.text, m.theme, m.look), ("", "rain", None))

    def test_duration_and_len(self):
        self.assertEqual((len(tl()), tl().duration()), (3, 3.0))

    def test_looks_for_uses_scene_values_else_theme(self):
        from core.timeline import looks_for
        plan = [{"text": "a", "location": "school", "time": "evening", "weather": "fog"}, {"text": "b"}]
        self.assertEqual(looks_for(plan, ["a", "b"], ["day", "rain"]),
                         [scn.Look("school", "evening", "fog"), scn.from_theme("rain")])
        self.assertEqual(looks_for(None, ["a"], ["night"]), [scn.from_theme("night")])
        self.assertEqual(looks_for(plan, ["only one"], ["day"]), [scn.from_theme("day")])   # plan does not match: ignored

    def test_cast_for_only_overrides_the_legacy_cast_for_custom_characters(self):
        from core.timeline import cast_for
        plan = [{"cast_present": ["doctor", "chacha"]}, {"cast_present": ["chacha", "gulu"]}]
        self.assertEqual(cast_for(plan, ["a", "b"]), [("doctor", "chacha"), None])
        self.assertEqual(cast_for(None, ["a"]), [None])


if __name__ == "__main__":
    unittest.main()
