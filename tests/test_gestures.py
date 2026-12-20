"""Reference quality, step 4: gestures for the three code-drawn characters. Offline, deterministic."""
import hashlib
import os
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import engine, gesture, timeline
from core.agents import director_v2, pipeline, schemas
from core.storybook import CAST, CW, CH, StorybookRenderer, draw_char
from tests.test_director_v2 import script, timing_of


def md5(img):
    return hashlib.md5(img.tobytes()).hexdigest()


def pic(g, talk=True, who=0, i=10, e=.5):
    return draw_char(CAST[who], .5, i, e, talk, "n", False, 0.0, **({"gesture": g} if g else {}))


class Poses(unittest.TestCase):
    def test_every_pose_renders_for_every_character_and_they_differ(self):
        for who in range(3):
            self.assertEqual(len({md5(pic(g, who=who)) for g in gesture.POSES}), len(gesture.POSES), who)

    def test_no_gesture_is_the_arms_it_always_drew_and_the_same_pose_gives_the_same_frame(self):
        self.assertEqual(md5(pic(None)), md5(draw_char(CAST[0], .5, 10, .5, True, "n", False, 0.0)))
        self.assertEqual(md5(pic("wave")), md5(pic("wave")))
        self.assertNotEqual(md5(pic("wave", i=0)), md5(pic("wave", i=3)))      # the wave moves with the frame number

    def test_hands_and_arms_never_leave_the_picture(self):
        for who in range(3):
            sp = CAST[who]
            for g in gesture.POSES:
                im = pic(g, who=who)
                a = im.getchannel("A")
                bb = a.getbbox()
                self.assertGreater(bb[0], 0, (g, who)); self.assertLess(bb[2], im.width, (g, who))   # nothing touches the left or right edge
                self.assertGreater(bb[1], 0, (g, who))
                for i in range(0, 12):
                    x, y = gesture.hand(g, 1, CW / 2 + sp["bw"] * .84, 300, CW / 2, (200, sp["hrx"], sp["hry"]), 250, 215 * sp["h"], sp["bw"], sp["h"], i)
                    self.assertTrue(gesture.MARGIN <= x <= CW - gesture.MARGIN and gesture.MARGIN <= y <= CH - gesture.MARGIN, (g, who, x, y))

    def test_a_still_speaker_can_gesture_too(self):
        self.assertNotEqual(md5(pic("belly", talk=False)), md5(pic(None, talk=False)))


class Beats(unittest.TestCase):
    def test_clean(self):
        rep = []
        got = gesture.clean([{"at": 9, "pose": "wave"}, {"at": 8.0, "pose": "POINT"}, {"at": 1, "pose": "dance"}, {"pose": "head"}, "x"], rep, "s01")
        self.assertEqual(got, [{"at": 8.0, "pose": "point"}, {"at": 9.0, "pose": "wave"}])
        self.assertEqual(len(rep), 3)
        self.assertEqual(gesture.clean(None), [])
        self.assertEqual(len(gesture.clean([{"at": k, "pose": "down"} for k in range(30)])), gesture.MAX_BEATS)

    def test_at_is_none_before_the_first_beat(self):
        b = [{"at": 2.0, "pose": "point"}, {"at": 3.0, "pose": "down"}]
        self.assertEqual([gesture.at(b, t) for t in (1, 2, 2.9, 3, 8)], [None, "point", "point", "down", "down"])


SCRIPT = script("Pehli baat.", "Doosri baat.")


def doc(**extra):
    rep = []
    d = schemas.normalize_shots({"shots": [{"line_ids": [1], "location": "park", **extra}, {"line_ids": [2], "location": "park"}]}, SCRIPT, rep)
    return d["shots"], rep


class Plan(unittest.TestCase):
    def test_older_plans_untouched_and_beats_reach_the_scene(self):
        d, _ = doc()
        self.assertTrue(all("gesture" not in s for s in pipeline.to_engine_scenes(SCRIPT, d)))
        d2, rep = doc(gesture=[{"at": 1.0, "pose": "point"}, {"at": 2.0, "pose": "moonwalk"}])
        self.assertTrue(any("moonwalk" in r for r in rep))
        sc = pipeline.to_engine_scenes(SCRIPT, d2)
        self.assertEqual(sc[0]["gesture"], [{"at": 1.0, "pose": "point"}])
        self.assertNotIn("gesture", sc[1])
        self.assertNotEqual(pipeline.plan_hash(SCRIPT, d), pipeline.plan_hash(SCRIPT, d2))
        self.assertEqual(schemas.normalize_shots(d2, SCRIPT)["shots"]["shots"][0]["gesture"], [{"at": 1.0, "pose": "point"}])

    def test_a_gesture_outside_the_shot_is_reported_then_dropped(self):
        tm = timing_of(SCRIPT, [(.4, 2.0), (2.5, 4.0)], 4.3)
        d, _ = doc(gesture=[{"at": 1.0, "pose": "wave"}, {"at": 3.5, "pose": "head"}])
        self.assertTrue(director_v2.validate(d["shots"], tm))
        notes = director_v2.clamp(d["shots"], tm)
        self.assertTrue(any("gesture" in n for n in notes))
        self.assertEqual(d["shots"][0]["gesture"], [{"at": 1.0, "pose": "wave"}])
        self.assertEqual(director_v2.validate(d["shots"], tm), [])

    def test_timeline_gesture_for(self):
        self.assertIsNone(timeline.gesture_for([{"text": "a"}], ["a"]))
        self.assertEqual(timeline.gesture_for([{"text": "a", "gesture": [{"at": 1, "pose": "wave"}]}, {"text": "b"}], ["a", "b"]),
                         [({"at": 1, "pose": "wave"},), ()])


class Render(unittest.TestCase):
    def hashes(self, scenes):
        seen, real = [], StorybookRenderer.frame
        def spy(self_, *a, **k):
            img = real(self_, *a, **k)
            seen.append(md5(img))
            return img
        out = os.path.join(tempfile.mkdtemp(), "g.mp4")
        with unittest.mock.patch.object(StorybookRenderer, "frame", spy):
            engine.generate("", out, duration=4, voice="silent", size=(144, 256), fps=10, scenes=scenes, style={"look": "storybook"})
        return seen

    BASE = [{"text": "Pehli baat.", "shot": "s01"}, {"text": "Doosri baat.", "shot": "s02"}]

    def test_a_beat_changes_only_the_frames_after_it_and_a_second_render_is_identical(self):
        a = self.hashes(self.BASE)
        with_g = [dict(self.BASE[0], gesture=[{"at": 1.5, "pose": "wide"}]), self.BASE[1]]
        b, c = self.hashes(with_g), self.hashes(with_g)
        self.assertEqual(b, c)
        diff = [k for k in range(len(a)) if a[k] != b[k]]
        self.assertTrue(diff)
        self.assertGreaterEqual(min(diff), 14)

    def test_gestures_and_faces_work_together(self):
        both = [dict(self.BASE[0], gesture=[{"at": 1.0, "pose": "point"}], face="angry", expression=[{"at": 1.2, "face": "shout"}]), self.BASE[1]]
        self.assertEqual(self.hashes(both), self.hashes(both))
        self.assertNotEqual(self.hashes(both), self.hashes(self.BASE))


if __name__ == "__main__":
    unittest.main()
