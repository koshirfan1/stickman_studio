"""Reference quality, step 10: speed-ups that must not change a single pixel. (No timing assertions: they would be flaky.)"""
import hashlib
import os
import sys
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import light, storybook
from core.storybook import StorybookRenderer


def md5(img):
    return hashlib.md5(img.tobytes()).hexdigest()


class Shadow(unittest.TestCase):
    def pic(self, a=200):
        im = Image.new("RGBA", (40, 80), (0, 0, 0, 0))
        im.paste((200, 50, 50, a), (10, 10, 30, 78))
        return im

    def test_the_cached_shadow_is_the_one_that_was_always_made(self):
        im = self.pic()
        want, g1 = storybook._make_shadow(im, 70, .4)
        got, g2 = storybook.make_shadow(im, 70, .4)
        self.assertEqual((md5(got), g2), (md5(want), g1))
        again, _ = storybook.make_shadow(im, 70, .4)
        self.assertIs(again, got)                                   # the second time it is reused

    def test_another_picture_or_setting_never_gets_a_stale_shadow(self):
        a, b = self.pic(), self.pic(120)
        sa, _ = storybook.make_shadow(a, 70, .4)
        sb, _ = storybook.make_shadow(b, 70, .4)
        self.assertNotEqual(md5(sa), md5(sb))
        self.assertNotEqual(md5(storybook.make_shadow(a, 70, .4)[0]), md5(storybook.make_shadow(a, 70, .2)[0]))
        self.assertNotEqual(storybook.make_shadow(a, 70, .4)[1], storybook.make_shadow(a, 60, .4)[1])

    def test_the_cache_is_small(self):
        for k in range(40):
            storybook.make_shadow(self.pic(100 + k), 70, .4)
        self.assertLessEqual(len(storybook._shadows), 12)

    def test_frames_are_the_same_with_and_without_the_cache_and_standing_characters_are_blurred_once(self):
        R = StorybookRenderer(120, 200, "", "", True, {"look": "storybook"}, 1.0)
        def frames():
            return [md5(R.frame(i, 1.0 + i / 10, .5, True, "day", "Hi", "n", 0, 1, ("bazaar", "day", "clear"), (), ["gulu", "chacha", "khala"])) for i in range(12)]
        calls = []
        real = storybook._make_shadow
        storybook._shadows.clear()
        with patch.object(storybook, "_make_shadow", lambda *a: (calls.append(1), real(*a))[1]):
            cached = frames()
        storybook._shadows.clear()
        R2 = StorybookRenderer(120, 200, "", "", True, {"look": "storybook"}, 1.0)
        R = R2
        with patch.object(storybook, "_shadows", _NoCache()):
            plain = frames()
        self.assertEqual(cached, plain)
        self.assertLess(len(calls), 12 * 3)                          # far fewer than one per character per frame


class _NoCache(dict):
    def __setitem__(self, k, v):
        pass


class Light(unittest.TestCase):
    def test_the_fast_light_matches_the_reference_arithmetic(self):
        import numpy as np
        im = Image.new("RGB", (60, 100), (170, 150, 130))
        L = {"sources": [{"kind": "tv", "x": .5, "y": .4}], "dark": .5}
        got = np.asarray(light.apply(im, L, 1.0), np.float32)
        glow, dark = light._glow_layer(L, im.size)
        gain = 1 + light.FLICKER * np.sin(23.0) * np.sin(7.3 + 1.0)
        base = np.asarray(im, np.float32) / 255 * np.array([1 - dark, 1 - dark * .85, 1 - dark * .6], np.float32)
        want = (1 - (1 - base) * (1 - np.clip(glow * gain, 0, 1))) * 255
        self.assertLess(float(np.abs(got - want).max()), 4.0)       # the only differences are rounding and the 1/32 flicker steps


if __name__ == "__main__":
    unittest.main()
