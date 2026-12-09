"""Storybook look: painted background, original cast, speakers, shadows. Fully offline."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
from PIL import ImageChops

from core import ai, engine, storybook
from backend import api

ST = {"look": "storybook"}


def diff(a, b):
    return float(np.asarray(ImageChops.difference(a, b)).mean())


class StorybookLook(unittest.TestCase):
    def test_preview_size_and_mode(self):
        im = engine.preview("Hello there", "day", "normal", (270, 480), ST)
        self.assertEqual(im.size, (270, 480))
        self.assertEqual(im.mode, "RGB")

    def test_landscape_works(self):
        im = engine.preview("Hello there", "day", "normal", (480, 270), ST)
        self.assertEqual(im.size, (480, 270))

    def test_differs_from_classic_stickman(self):
        a = engine.preview("Hello there", "day", "normal", (270, 480), ST)
        b = engine.preview("Hello there", "day", "normal", (270, 480), {})
        self.assertGreater(diff(a, b), 5)

    def test_themes_differ(self):
        ims = [engine.preview("Hi", t, "normal", (270, 480), ST) for t in ("day", "night", "rain")]
        self.assertGreater(diff(ims[0], ims[1]), 10)
        self.assertGreater(diff(ims[0], ims[2]), 5)

    def test_speaker_and_pose_change_the_picture(self):
        base = engine.preview("Hi", "day", "normal", (270, 480), ST, speaker=0)
        self.assertGreater(diff(base, engine.preview("Hi", "day", "normal", (270, 480), ST, speaker=1)), 1)
        self.assertGreater(diff(base, engine.preview("Hi", "day", "excited", (270, 480), ST, speaker=0)), 1)

    def test_library_character_can_be_shown_and_speak(self):
        from core.agents import vocab
        from core.assets import character_art

        doctor = vocab.resolve("cast", "doctor")
        self.assertIsNotNone(character_art.image(doctor, 240))
        speaker = list(vocab.CAST).index(doctor)
        ordinary = engine.preview("Doctor", "day", "normal", (270, 480), ST)
        custom = engine.preview("Doctor", "day", "normal", (270, 480), ST, speaker=speaker,
                                cast_present=[doctor, "chacha"])
        self.assertGreater(diff(ordinary, custom), 1)
        art = character_art.image(doctor, 240)
        silent = storybook.StorybookRenderer._speaking_picture(art, 0)
        speaking = storybook.StorybookRenderer._speaking_picture(art, 1)
        self.assertGreater(diff(silent, speaking), 0)

    def test_bad_speaker_is_clamped(self):
        engine.preview("Hi", "day", "normal", (270, 480), ST, speaker=99)
        engine.preview("Hi", "day", "normal", (270, 480), ST, speaker=-4)
        engine.preview("Hi", "day", "normal", (270, 480), ST, speaker=None)

    def test_every_cast_member_draws_every_pose(self):
        for sp in storybook.CAST:
            for kind in ("n", "q", "ex"):
                for talk in (True, False):
                    im = storybook.draw_char(sp, .4, 10, .8, talk, kind, False, 1.0)
                    self.assertEqual(im.size, (int(storybook.CW * .4), int(storybook.CH * .4)))
                    self.assertGreater(np.asarray(im.getchannel("A")).max(), 200)

    def test_shadow_leans_right_of_the_feet(self):
        ci = storybook.draw_char(storybook.CAST[0], .5, 0, 0, False, "n", False, 0)
        sh, gout = storybook.make_shadow(ci, int(storybook.GY * .5), .3)
        a = np.asarray(sh)
        self.assertGreater(a.max(), 20)
        self.assertGreater(sh.width, ci.width)                       # leaning adds width on the right
        cols = np.where(a.max(axis=0) > 5)[0]
        self.assertGreater(cols.max(), ci.width)                     # reaches past the character's own width

    def test_classic_look_is_unchanged_by_default(self):
        self.assertIsInstance(engine.make_renderer(100, 100, "", "", True, {}), engine.Renderer)
        self.assertNotIsInstance(engine.make_renderer(100, 100, "", "", True, {}), storybook.StorybookRenderer)
        self.assertIsInstance(engine.make_renderer(100, 100, "", "", True, ST), storybook.StorybookRenderer)

    def test_video_with_speakers_renders(self):
        scenes = [{"text": "Welcome to the market!", "theme": "day", "pose": "excited", "speaker": 0},
                  {"text": "How much are the mangoes?", "theme": "day", "pose": "question", "speaker": 1},
                  {"text": "They are very sweet.", "theme": "night", "pose": "normal", "speaker": 2}]
        with tempfile.TemporaryDirectory() as d:
            out, msg = engine.generate("", os.path.join(d, "v.mp4"), duration=4, voice="silent", size=(180, 320), fps=10,
                                       scenes=scenes, style=ST, title="Market")
            self.assertTrue(os.path.exists(out))
            self.assertGreater(os.path.getsize(out), 2000)

    def test_video_with_a_library_character_renders(self):
        scenes = [{"text": "Doctor, are you here?", "theme": "day", "pose": "normal",
                   "speaker": 7, "cast_present": ["doctor", "school_boy"]}]
        with tempfile.TemporaryDirectory() as d:
            out, _ = engine.generate("", os.path.join(d, "doctor.mp4"), duration=2, voice="silent",
                                     size=(180, 320), fps=10, scenes=scenes, style=ST)
            self.assertTrue(os.path.exists(out))
            self.assertGreater(os.path.getsize(out), 2000)

    def test_normalize_keeps_speaker(self):
        plan = ai.normalize({"scenes": [{"text": "a", "speaker": 2}, {"text": "b"}, {"text": "c", "speaker": "x"}, {"text": "d", "speaker": 9}]})
        self.assertEqual([s.get("speaker", 0) for s in plan["scenes"]], [2, 0, 0, 0])

    def test_api_preview_accepts_look_and_speaker(self):
        c = api.app.test_client()
        r = c.post("/preview", json={"text": "Hi", "theme": "day", "size": [180, 320], "style": ST, "speaker": 1})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["image"].startswith("data:image/png;base64,"))


if __name__ == "__main__":
    unittest.main()
