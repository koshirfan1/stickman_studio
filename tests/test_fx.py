"""Comedy mode, step 2: `fx` camera effects (punch, shake). Offline, deterministic."""
import hashlib
import os
import sys
import tempfile
import unittest
import unittest.mock

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import engine, fx
from core.agents import pipeline, schemas
from core.storybook import StorybookRenderer

SCRIPT = {"lines": [{"id": 1, "speaker": "chacha", "text": "Pehli baat."}, {"id": 2, "speaker": "chacha", "text": "Doosri baat."}]}


def renderer(w=144, h=256):
    return StorybookRenderer(w, h, "", "", True, {"look": "storybook"}, 1.0)


def frame(R, now=1.0, fx_=None, text="Hello there"):
    kw = {"fx": fx_} if fx_ else {}
    return np.asarray(R.frame(10, now, 0.5, True, "day", text, "n", 0, 0, None, (), None, **kw))


class Clean(unittest.TestCase):
    def test_good_effects_are_kept_with_their_numbers(self):
        rep = []
        got = fx.clean([{"type": "Punch", "at": 1, "scale": 1.3, "hold": 0.5}, {"type": "shake", "at": 2.5, "amp": 0.02, "dur": 0.3}, {"type": "punch", "at": 4}], rep)
        self.assertEqual(got, [{"type": "punch", "at": 1.0, "scale": 1.3, "hold": 0.5},
                               {"type": "shake", "at": 2.5, "amp": 0.02, "dur": 0.3}, {"type": "punch", "at": 4.0}])
        self.assertEqual(rep, [])

    def test_bad_ones_are_dropped_with_a_note(self):
        rep = []
        got = fx.clean([{"type": "zoomzoom", "at": 1}, {"type": "punch"}, {"type": "punch", "at": 1, "scale": 2.5},
                        {"type": "punch", "at": 1, "scale": 0.5}, {"type": "shake", "at": 1, "amp": 0.5}, {"type": "shake", "at": 1, "dur": 0},
                        {"type": "shake", "at": "x"}, {"type": "shake", "at": 1, "dur": True}, 5, {"type": "punch", "at": float("nan")}], rep)
        self.assertEqual(got, [])
        self.assertEqual(len(rep), 10, rep)
        self.assertEqual(fx.clean("punch", rep), [])
        self.assertEqual(len(fx.clean([{"type": "shake", "at": i} for i in range(9)])), fx.MAX_PER_SHOT)


class Motion(unittest.TestCase):
    def test_punch_snaps_in_holds_and_eases_out(self):
        f = [{"type": "punch", "at": 1.0, "scale": 1.4, "hold": 0.5}]
        self.assertIsNone(fx.at_time(f, 0.99))
        self.assertAlmostEqual(fx.at_time(f, 1.0 + fx.PUNCH_IN + 0.2)["scale"], 1.4)
        self.assertAlmostEqual(fx.at_time(f, 1.0 + fx.PUNCH_IN + 0.5)["scale"], 1.4)
        mid = fx.at_time(f, 1.0 + fx.PUNCH_IN + 0.5 + fx.PUNCH_OUT / 2)["scale"]
        self.assertTrue(1.0 < mid < 1.4)
        self.assertIsNone(fx.at_time(f, 1.0 + fx.PUNCH_IN + 0.5 + fx.PUNCH_OUT + 0.01))

    def test_shake_is_bounded_dies_away_and_is_the_same_every_time(self):
        f = [{"type": "shake", "at": 2.0, "amp": 0.03, "dur": 0.5}]
        pts = [fx.at_time(f, 2.0 + k / 30) for k in range(15)]
        self.assertTrue(all(p["scale"] == 1.0 and abs(p["dx"]) <= 0.03 * 1.01 and abs(p["dy"]) <= 0.03 * 1.01 for p in pts))
        self.assertTrue(any(abs(p["dx"]) > 0.002 for p in pts[:5]))
        self.assertIsNone(fx.at_time(f, 2.51))
        self.assertEqual(pts, [fx.at_time(f, 2.0 + k / 30) for k in range(15)])


class Pixels(unittest.TestCase):
    def test_no_effect_is_the_old_picture_exactly(self):
        R = renderer()
        self.assertTrue(np.array_equal(frame(R), np.asarray(R.frame(10, 1.0, 0.5, True, "day", "Hello there", "n", 0, 0, None, (), None))))
        img = Image.new("RGB", (8, 8))
        self.assertIs(fx.apply(img, None), img)

    def test_punch_zooms_the_picture_but_not_the_caption(self):
        R = renderer(288, 512)
        zf = {"scale": 1.5, "dx": 0, "dy": 0, "labels": []}
        band = lambda a: a.astype(int)
        letters = lambda t, f=None: (band(frame(R, fx_=f, text=t)) != band(frame(R, fx_=f, text=""))).any(axis=2)   # pixels the caption changed
        plain, zoom = letters("Hello there"), letters("Hello there", zf)
        self.assertGreater(plain.sum(), 100)
        self.assertTrue(np.array_equal(plain, zoom))                      # same letters, same place: the caption is not zoomed
        self.assertFalse(np.array_equal(frame(R), frame(R, fx_=zf)))

    def test_shake_moves_the_picture_without_black_edges(self):
        R = renderer()
        plain = frame(R, text="")
        moved = frame(R, fx_={"scale": 1.0, "dx": 0.03, "dy": -0.02, "labels": []}, text="")
        self.assertFalse(np.array_equal(plain, moved))
        self.assertGreater(moved[0].mean(), 20)                           # edges are repeated, not black
        self.assertGreater(moved[:, 0].mean(), 20)

    def test_the_same_effect_gives_the_same_frame(self):
        R = renderer()
        f = [{"type": "shake", "at": 1.0, "amp": 0.02, "dur": 0.4}, {"type": "punch", "at": 1.0}]
        tf = fx.at_time(f, 1.1)
        h = lambda: hashlib.md5(frame(R, 1.1, tf).tobytes()).hexdigest()
        self.assertEqual(h(), h())


class Plan(unittest.TestCase):
    def shots(self, **extra):
        rep = []
        doc = schemas.normalize_shots({"shots": [{"line_ids": [1, 2], "location": "park", **extra}]}, SCRIPT, rep)
        return doc["shots"], rep

    def test_fx_is_kept_only_when_asked_for_and_reaches_the_engine(self):
        plain, _ = self.shots()
        self.assertNotIn("fx", plain["shots"][0])
        self.assertTrue(all("fx" not in s and "shot" not in s for s in pipeline.to_engine_scenes(SCRIPT, plain)))
        doc, rep = self.shots(fx=[{"type": "punch", "at": 1.0}, {"type": "wobble", "at": 1}])
        self.assertEqual(doc["shots"][0]["fx"], [{"type": "punch", "at": 1.0}])
        self.assertTrue(any("wobble" in r for r in rep))
        self.assertTrue(all(s["fx"] == [{"type": "punch", "at": 1.0}] for s in pipeline.to_engine_scenes(SCRIPT, doc)))
        self.assertNotEqual(pipeline.plan_hash(SCRIPT, plain), pipeline.plan_hash(SCRIPT, doc))
        self.assertEqual(schemas.normalize_shots(doc, SCRIPT)["shots"]["shots"][0]["fx"], [{"type": "punch", "at": 1.0}])


class Render(unittest.TestCase):
    def go(self, scenes, name):
        d = tempfile.mkdtemp()
        out = os.path.join(d, name)
        _, msg = engine.generate("", out, duration=4, voice="silent", size=(144, 256), fps=10, scenes=scenes, style={"look": "storybook"})
        return out, msg

    def hashes(self, scenes):
        """The hash of every frame the renderer is asked for (before video compression)."""
        seen, real = [], StorybookRenderer.frame
        def spy(self_, *a, **k):
            img = real(self_, *a, **k)
            seen.append(hashlib.md5(img.tobytes()).hexdigest())
            return img
        with unittest.mock.patch.object(StorybookRenderer, "frame", spy):
            self.go(scenes, "h.mp4")
        return seen

    def test_effects_change_only_their_frames_and_a_second_render_is_identical(self):
        base = [{"text": "Pehli baat.", "shot": "s01"}, {"text": "Doosri baat.", "shot": "s02"}]
        with_fx = [dict(base[0], fx=[{"type": "punch", "at": 1.0, "scale": 1.5, "hold": 0.3}, {"type": "shake", "at": 1.0, "amp": 0.03, "dur": 0.3}]), base[1]]
        fa, fb, fc = self.hashes(base), self.hashes(with_fx), self.hashes(with_fx)
        self.assertEqual(len(fa), len(fb))
        self.assertEqual(fb, fc)                                          # deterministic
        diff = [k for k in range(len(fa)) if fa[k] != fb[k]]
        self.assertEqual((min(diff), max(diff)), (10, 15), diff)          # 1.0 s .. 1.0+0.08+0.3+0.2 = 1.58 s at 10 fps
        self.assertEqual(fa[:10], fb[:10])
        self.assertEqual(fa[16:], fb[16:])

    def test_an_effect_outside_its_shot_is_dropped_and_reported(self):
        out, msg = self.go([{"text": "Pehli baat.", "shot": "s01", "fx": [{"type": "punch", "at": 3.9}]}, {"text": "Doosri baat.", "shot": "s02"}], "d.mp4")
        self.assertIn("outside the shot", msg)


if __name__ == "__main__":
    unittest.main()
