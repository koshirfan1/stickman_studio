"""Reference quality, step 1: the camera of a shot really changes the picture. Offline, deterministic."""
import hashlib
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import camera
from core.agents import pipeline, schemas
from core.storybook import StorybookRenderer

SIZE = (144, 256)


def renderer():
    return StorybookRenderer(SIZE[0], SIZE[1], "", "", True, {"look": "storybook"}, 1.0)


def frame(R, cam=None, speaker=0, cast=None, now=1.0):
    kw = {"camera": cam} if cam else {}
    return np.asarray(R.frame(10, now, 0.5, True, "day", "Hello there", "n", 0, speaker, None, (), cast, **kw))


def digest(a):
    return hashlib.sha1(a.tobytes()).hexdigest()


class Window(unittest.TestCase):
    def test_medium_and_wide_standing_still_change_nothing(self):
        for shot in ("wide", "medium"):
            self.assertFalse(camera.active({"shot": shot, "move": "none"}))
            self.assertIsNone(camera.window({"shot": shot, "move": "none"}, 0.5, SIZE, (70, 100)))
        self.assertFalse(camera.active(None))

    def test_close_zooms_in_and_stays_inside_the_picture(self):
        for head in [(72, 60), (5, 5), (140, 250), None]:
            l, t, r, b = camera.window({"shot": "close", "move": "none"}, 0, SIZE, head)
            self.assertGreaterEqual(l, 0); self.assertGreaterEqual(t, 0)
            self.assertLessEqual(r, SIZE[0] + 1e-6); self.assertLessEqual(b, SIZE[1] + 1e-6)
            self.assertAlmostEqual((r - l) * camera.CLOSE_SCALE, SIZE[0], places=3)

    def test_close_looks_at_the_head(self):
        l, t, r, b = camera.window({"shot": "close", "move": "none"}, 0, SIZE, (72, 70))
        self.assertTrue(l <= 72 <= r and t <= 70 <= b)

    def test_push_grows_monotonically_and_pans_move_the_right_way(self):
        widths = [camera.window({"shot": "medium", "move": "slow_push"}, p / 10, SIZE)[2] - camera.window({"shot": "medium", "move": "slow_push"}, p / 10, SIZE)[0] for p in range(11)]
        self.assertTrue(all(a >= b for a, b in zip(widths, widths[1:])))
        self.assertLess(widths[-1], widths[0])
        lefts = lambda mv: [camera.window({"shot": "medium", "move": mv}, p / 10, SIZE)[0] for p in range(11)]
        self.assertGreater(lefts("pan_right")[-1], lefts("pan_right")[0])
        self.assertLess(lefts("pan_left")[-1], lefts("pan_left")[0])
        for mv in ("pan_left", "pan_right"):
            for p in (0, 1):
                l, t, r, b = camera.window({"shot": "medium", "move": mv}, p, SIZE)
                self.assertGreaterEqual(l, 0); self.assertLessEqual(r, SIZE[0] + 1e-6)


class Track(unittest.TestCase):
    PLAN = [{"shot": "s1", "camera": {"shot": "close", "move": "none"}}, {"shot": "s1", "camera": {"shot": "close", "move": "none"}},
            {"shot": "s2"}, {"shot": "s3", "camera": {"shot": "medium", "move": "slow_push"}}]
    TIM = [(0.5, 1.5), (1.5, 2.5), (2.5, 3.5), (3.5, 4.5)]

    def test_segments_follow_the_shots(self):
        seg = camera.track(self.PLAN, self.TIM, 5.0)
        self.assertEqual(len(seg), 2)
        self.assertAlmostEqual(seg[0][0], 0.45); self.assertAlmostEqual(seg[0][1], 2.45)
        self.assertAlmostEqual(seg[1][0], 3.45); self.assertAlmostEqual(seg[1][1], 5.0)
        self.assertIsNone(camera.at(seg, 2.9))
        self.assertEqual(camera.at(seg, 1.0)["shot"], "close")
        self.assertAlmostEqual(camera.at(seg, 4.225)["p"], 0.5, places=3)

    def test_nothing_when_no_camera(self):
        self.assertEqual(camera.track([{"shot": "a"}], [(0, 1)], 1.0), [])


class Rendering(unittest.TestCase):
    def test_no_camera_is_todays_picture(self):
        a, b = digest(frame(renderer())), digest(frame(renderer(), {"shot": "medium", "move": "none", "p": 0}))
        self.assertEqual(a, b)

    def test_close_differs_and_is_repeatable(self):
        cam = {"shot": "close", "move": "none", "p": 0}
        base = frame(renderer(), cast=["chacha"])
        c1, c2 = frame(renderer(), cam, cast=["chacha"]), frame(renderer(), cam, cast=["chacha"])
        self.assertNotEqual(digest(base), digest(c1))
        self.assertEqual(digest(c1), digest(c2))

    def test_the_speaker_head_is_inside_the_close_up(self):
        R = renderer()
        frame(R, cast=["chacha"])
        head = R._speaker_head()
        self.assertIsNotNone(head)
        l, t, r, b = camera.window({"shot": "close", "move": "none"}, 0, SIZE, head)
        self.assertTrue(l <= head[0] <= r and t <= head[1] <= b)

    def test_works_for_a_picture_character_too(self):
        R = renderer()
        from core.agents import vocab
        other = [c for c in vocab.CAST if c not in ("chacha", "gulu", "khala")][0]
        sp = list(vocab.CAST).index(other)
        frame(R, {"shot": "close", "move": "none", "p": 0}, speaker=sp, cast=[other])
        self.assertIsNotNone(R._speaker_head())

    def test_push_changes_the_picture_over_time(self):
        d = {digest(frame(renderer(), {"shot": "medium", "move": "slow_push", "p": p}, cast=["chacha"])) for p in (0, .5, 1)}
        self.assertEqual(len(d), 3)

    def test_caption_does_not_zoom(self):
        cam = {"shot": "close", "move": "none", "p": 0}
        with_cap = frame(renderer(), cam, cast=["chacha"])
        R = renderer()
        no_cap = np.asarray(R.frame(10, 1.0, 0.5, True, "day", "", "n", 0, 0, None, (), ["chacha"], camera=cam))
        diff = np.abs(with_cap.astype(int) - no_cap.astype(int)).sum(axis=2) > 0
        ys = np.where(diff.any(axis=1))[0]
        self.assertGreater(len(ys), 0)
        self.assertLess(diff.mean(), 0.05)                 # only the caption's pixels changed: the zoomed picture itself is the same


class Scenes(unittest.TestCase):
    SCRIPT = {"lines": [{"id": 1, "speaker": "chacha", "text": "Hi"}]}

    def scenes(self, camera_):
        doc = schemas.normalize_shots({"shots": [{"line_ids": [1], "camera": camera_}]}, self.SCRIPT, [])
        return pipeline.to_engine_scenes(self.SCRIPT, doc["shots"])

    def test_old_plans_get_no_camera_key(self):
        for cam in (None, {"shot": "medium", "move": "none"}, {"shot": "wide", "move": "none"}):
            sc = self.scenes(cam) if cam else self.scenes({})
            self.assertTrue(all("camera" not in s for s in sc))

    def test_close_or_a_move_is_passed_on(self):
        sc = self.scenes({"shot": "close", "move": "slow_push"})
        self.assertEqual(sc[0]["camera"], {"shot": "close", "move": "slow_push"})
        self.assertTrue(sc[0]["shot"])


if __name__ == "__main__":
    unittest.main()
