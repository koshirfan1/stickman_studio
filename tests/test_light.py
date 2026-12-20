"""Reference quality, step 6: light (glow, floor beam, darker mood). Offline, deterministic."""
import hashlib
import os
import sys
import tempfile
import unittest
import unittest.mock

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import engine, light, timeline
from core.agents import pipeline, schemas
from core.storybook import StorybookRenderer
from tests.test_director_v2 import script

TV = {"sources": [{"kind": "tv", "x": .5, "y": .4}], "dark": .5}


def grey(w=120, h=200, v=170):
    return Image.new("RGB", (w, h), (v, v, v))


def lum(img, x, y):
    return float(np.asarray(img, np.float32)[y, x].mean())


class Draw(unittest.TestCase):
    def test_no_light_is_the_same_picture(self):
        im = grey()
        self.assertIs(light.apply(im, None), im)
        self.assertIs(light.apply(im, {}), im)

    def test_near_the_source_is_brighter_and_the_far_corner_darker(self):
        im = grey()
        out = light.apply(im, TV, 1.0)
        self.assertGreater(lum(out, 60, 80), lum(im, 60, 80))            # at the TV
        self.assertLess(lum(out, 5, 195), lum(im, 5, 195))               # far corner
        self.assertLess(lum(out, 5, 5), lum(im, 5, 5))
        self.assertGreater(lum(out, 60, 80), lum(out, 5, 5))

    def test_a_tv_throws_a_beam_on_the_floor_a_lamp_does_not(self):
        im = grey()
        beam = light.apply(im, {"sources": [{"kind": "tv", "x": .5, "y": .3, "radius": .1}], "dark": 0}, 1.0)
        lamp = light.apply(im, {"sources": [{"kind": "lamp", "x": .5, "y": .3, "radius": .1}], "dark": 0}, 1.0)
        self.assertGreater(lum(beam, 60, 160), lum(im, 60, 160) + 3)     # below the TV, far outside its glow
        self.assertAlmostEqual(lum(lamp, 60, 160), lum(im, 60, 160), delta=1.0)

    def test_dark_zero_keeps_it_as_bright_and_the_default_darkens_a_little(self):
        im = grey()
        s = [{"kind": "lamp", "x": .5, "y": .5, "radius": .1}]
        self.assertAlmostEqual(lum(light.apply(im, {"sources": s, "dark": 0}, 0), 3, 3), lum(im, 3, 3), delta=.5)
        self.assertLess(lum(light.apply(im, {"sources": s}, 0), 3, 3), lum(im, 3, 3) - 10)
        self.assertLess(lum(light.apply(im, {"dark": .6}, 0), 60, 100), lum(im, 60, 100) - 40)     # a mood alone, no sources

    def test_a_pure_function_of_time_and_the_tv_flickers(self):
        im = grey()
        a, b = light.apply(im, TV, 1.0), light.apply(im, TV, 1.0)
        self.assertEqual(a.tobytes(), b.tobytes())
        self.assertNotEqual(light.apply(im, TV, 1.0).tobytes(), light.apply(im, TV, 1.13).tobytes())
        lamp = {"sources": [{"kind": "lamp", "x": .5, "y": .5}]}
        self.assertEqual(light.apply(im, lamp, 1.0).tobytes(), light.apply(im, lamp, 1.13).tobytes())

    def test_the_picture_keeps_its_size_and_mode(self):
        im = Image.new("RGBA", (50, 80), (100, 100, 100, 255))
        out = light.apply(im, TV)
        self.assertEqual((out.size, out.mode), (im.size, "RGBA"))


class Clean(unittest.TestCase):
    def test_good_light_is_kept_and_a_bare_list_means_sources(self):
        got = light.clean([{"kind": "TV", "x": .5, "y": .4, "color": [10, 20, 255], "radius": .6}])
        self.assertEqual(got, {"sources": [{"kind": "tv", "x": .5, "y": .4, "color": "#0a14ff", "radius": .6}]})
        self.assertEqual(light.clean({"dark": .4}), {"dark": .4})
        self.assertIsNone(light.clean(None))
        self.assertIsNone(light.clean({}))

    def test_bad_parts_are_dropped_with_a_note(self):
        rep = []
        got = light.clean({"dark": 2, "sources": [{"kind": "sun", "x": .5, "y": .5}, {"kind": "tv", "x": 3, "y": .5},
                                                  {"kind": "lamp", "x": .1, "y": .1, "color": "red", "radius": 9}, "x"]}, rep, "s01")
        self.assertEqual(got, {"sources": [{"kind": "lamp", "x": .1, "y": .1}]})
        self.assertEqual(len(rep), 6)
        rep = []
        self.assertIsNone(light.clean("dark", rep))
        self.assertTrue(rep)
        many = [{"kind": "lamp", "x": .1 * k, "y": .5} for k in range(1, 7)]
        self.assertEqual(len(light.clean(many)["sources"]), light.MAX_SOURCES)


SCRIPT = script("Pehli baat.", "Doosri baat.")


class Plan(unittest.TestCase):
    def doc(self, **extra):
        rep = []
        return schemas.normalize_shots({"shots": [{"line_ids": [1], "location": "park", **extra}, {"line_ids": [2], "location": "park"}]}, SCRIPT, rep)["shots"], rep

    def test_older_plans_untouched_and_light_reaches_only_its_shot(self):
        d, _ = self.doc()
        self.assertNotIn("light", d["shots"][0])
        self.assertTrue(all("light" not in s for s in pipeline.to_engine_scenes(SCRIPT, d)))
        d2, rep = self.doc(light=TV)
        sc = pipeline.to_engine_scenes(SCRIPT, d2)
        self.assertEqual(sc[0]["light"], TV)
        self.assertNotIn("light", sc[1])
        self.assertNotEqual(pipeline.plan_hash(SCRIPT, d), pipeline.plan_hash(SCRIPT, d2))
        self.assertEqual(schemas.normalize_shots(d2, SCRIPT)["shots"]["shots"][0]["light"], TV)

    def test_timeline_light_for(self):
        self.assertIsNone(timeline.light_for([{"text": "a"}], ["a"]))
        self.assertEqual(timeline.light_for([{"text": "a", "light": TV}, {"text": "b"}], ["a", "b"]), [TV, None])


class Render(unittest.TestCase):
    def hashes(self, scenes):
        seen, real = [], StorybookRenderer.frame
        def spy(self_, *a, **k):
            img = real(self_, *a, **k)
            seen.append(hashlib.md5(img.tobytes()).hexdigest())
            return img
        out = os.path.join(tempfile.mkdtemp(), "l.mp4")
        with unittest.mock.patch.object(StorybookRenderer, "frame", spy):
            engine.generate("", out, duration=4, voice="silent", size=(144, 256), fps=10, scenes=scenes, style={"look": "storybook"})
        return seen

    BASE = [{"text": "Pehli baat.", "shot": "s01"}, {"text": "Doosri baat.", "shot": "s02"}]

    def test_only_the_lit_shot_changes_and_a_second_render_is_identical(self):
        a = self.hashes(self.BASE)
        lit = [dict(self.BASE[0], light=TV), self.BASE[1]]
        b, c = self.hashes(lit), self.hashes(lit)
        self.assertEqual(b, c)
        diff = [k for k in range(len(a)) if a[k] != b[k]]
        self.assertTrue(diff)
        self.assertLess(max(diff), len(a) - 5)          # the second shot's last frames are the ones it always had
        self.assertEqual(a[-3:], b[-3:])

    def test_the_caption_is_not_darkened(self):
        R = StorybookRenderer(144, 256, "", "", True, {"look": "storybook"}, 1.0)
        on = np.asarray(R.frame(10, 1.0, .5, True, "day", "Hello there", "n", 0, 0, None, (), None, light={"dark": .8}), np.float32)
        off = np.asarray(R.frame(10, 1.0, .5, True, "day", "", "n", 0, 0, None, (), None, light={"dark": .8}), np.float32)
        changed = np.abs(on - off).sum(axis=2) > 0
        self.assertGreater(on[changed].max(), 230)       # the caption's white is still white


if __name__ == "__main__":
    unittest.main()
