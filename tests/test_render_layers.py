"""P0: the layered renderer. Old projects must draw exactly what they always drew; new looks must work for any location."""
import hashlib
import os
import sys
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import engine
from core import scene as scn
from core import storybook
from core.assets.registry import default_registry

# sha1 of the pixels, captured from the renderer BEFORE it was split into layers (270x480 unless noted)
GOLDEN = {
        "bg-day": "feffba5f3009804c",
        "storybook-day-spk0": "a9c71956a40bf7ac",
        "storybook-day-spk1": "fce52b9123fca965",
        "storybook-day-spk2": "3d6c79eaee5c5337",
        "storybook-day-fade": "d1e3c85df3f868ee",
        "stickman-day-spk0": "fb587546f2123e2d",
        "stickman-day-spk1": "fb587546f2123e2d",
        "stickman-day-spk2": "fb587546f2123e2d",
        "stickman-day-fade": "0b38b9a159a883f4",
        "bg-night": "2392e9df28645f29",
        "storybook-night-spk0": "c2de02525d97a2e4",
        "storybook-night-spk1": "1a4cd5c15ab30d80",
        "storybook-night-spk2": "c7c97b8a8d694858",
        "storybook-night-fade": "30a37e186d5d44f9",
        "stickman-night-spk0": "37e176a60ac71f47",
        "stickman-night-spk1": "37e176a60ac71f47",
        "stickman-night-spk2": "37e176a60ac71f47",
        "stickman-night-fade": "1e37874218d00c42",
        "bg-rain": "4d36735b270bfe2c",
        "storybook-rain-spk0": "2572974ca42f1a0a",
        "storybook-rain-spk1": "a32941ab8533ae30",
        "storybook-rain-spk2": "98dc1bfa9dddfb1c",
        "storybook-rain-fade": "208d91a5e2f147b1",
        "stickman-rain-spk0": "2e90e8d393bdd4e2",
        "stickman-rain-spk1": "2e90e8d393bdd4e2",
        "stickman-rain-spk2": "2e90e8d393bdd4e2",
        "stickman-rain-fade": "2ebd316374a146ba",
}


def h(im):
    return hashlib.sha1(im.tobytes()).hexdigest()[:16]


def renderer(look="storybook", size=(270, 480)):
    return engine.make_renderer(size[0], size[1], "T", "S", True, {"look": look})


class OldProjectsRenderTheSame(unittest.TestCase):
    # The captions are drawn with the first font engine.py finds: Arial Bold on Windows, DejaVu Sans Bold elsewhere. GOLDEN was taken
    # with DejaVu, so the letters (and so the hashes) differ on a Windows computer that has Arial. Nothing else about the pictures does.
    @unittest.skipIf(os.path.exists("C:/Windows/Fonts/arialbd.ttf"), "GOLDEN was captured with DejaVu Sans Bold; this computer draws captions with Arial Bold")
    def test_backgrounds_and_frames_match_the_pre_layer_renderer(self):
        got = {}
        for th in ("day", "night", "rain"):
            got[f"bg-{th}"] = h(storybook.paint_background(270, 480, th))
            for look in ("storybook", "stickman"):
                for spk in (0, 1, 2):
                    got[f"{look}-{th}-spk{spk}"] = h(renderer(look).frame(40, 1.3, .7, True, th, "Hello there!", "ex", 0, spk))
                got[f"{look}-{th}-fade"] = h(engine.make_renderer(480, 270, "", "", False, {"look": look}).frame(12, .4, .2, False, th, "", "n", .5, 0))
        self.assertEqual(got, GOLDEN)


class LookTests(unittest.TestCase):
    def test_theme_maps_to_the_look_it_always_had(self):
        self.assertEqual(scn.from_theme("rain"), scn.Look("bazaar", "day", "rain"))
        self.assertEqual(scn.from_theme("night"), scn.Look("bazaar", "night", "clear"))
        self.assertEqual(scn.from_theme("nonsense"), scn.Look("bazaar", "day", "clear"))

    def test_scene_without_location_keeps_its_theme_look(self):
        self.assertEqual(scn.from_scene({"text": "x"}, "night"), scn.from_theme("night"))
        self.assertEqual(scn.from_scene(None, "rain"), scn.from_theme("rain"))

    def test_scene_with_location_and_bad_values_is_repaired(self):
        self.assertEqual(scn.from_scene({"location": "School", "time": "evening", "weather": "fog"}, "day"),
                         scn.Look("school", "evening", "fog"))
        self.assertEqual(scn.from_scene({"location": "school", "time": "teatime", "weather": "<b>"}, "rain"),
                         scn.Look("school", "day", "rain"))

    def test_classic_stickman_maps_down(self):
        self.assertEqual(scn.legacy_theme(scn.Look("park", "night", "fog")), "night")
        self.assertEqual(scn.legacy_theme(scn.Look("park", "evening", "rain")), "rain")
        self.assertEqual(scn.legacy_theme(scn.Look("park", "morning", "clear")), "day")


class LayerTests(unittest.TestCase):
    def test_every_time_and_weather_renders_and_differs(self):
        R = renderer()
        seen = {}
        for t in ("morning", "day", "evening", "night"):
            for w in ("clear", "cloudy", "rain", "fog"):
                seen[(t, w)] = h(R.frame(40, 1.3, .7, False, "day", "", "n", 0, 0, scn.Look("bazaar", t, w)))
        self.assertEqual(len(set(seen.values())), 16, "two combinations drew the same picture")

    def test_unknown_location_falls_back_and_is_reported(self):
        R = renderer()
        with patch.dict(scn._PAINTERS):          # every place is painted now: take one away for this test only (restored after)
            scn._PAINTERS.pop("masjid")
            a = R.frame(40, 1.3, .7, False, "day", "", "n", 0, 0, scn.Look("masjid", "day", "clear"))
            self.assertEqual(scn.missing_painters(["bazaar", "masjid", "field", "masjid", ""]), ["masjid"])
        b = R.frame(40, 1.3, .7, False, "day", "", "n", 0, 0, scn.Look("bazaar", "day", "clear"))
        self.assertEqual(h(a), h(b))
        self.assertEqual(scn.missing_painters(["bazaar", "nowhere", "elsewhere", "nowhere", ""]), ["elsewhere", "nowhere"])

    def test_a_registered_painter_is_used_for_its_location_only(self):
        from PIL import Image

        def flat(W, H, look):
            return Image.new("RGB", (int(W * 1.08), int(H * 1.04)), (10, 200, 30)), None
        scn.register_location("test_flat", flat)
        self.addCleanup(scn._PAINTERS.pop, "test_flat", None)
        R = renderer()
        mine = R.frame(40, 1.3, .7, False, "day", "", "n", 0, 0, scn.Look("test_flat", "day", "clear"))
        other = R.frame(40, 1.3, .7, False, "day", "", "n", 0, 0, scn.Look("bazaar", "day", "clear"))
        self.assertNotEqual(h(mine), h(other))
        self.assertEqual(scn.painted_locations().count("test_flat"), 1)
        self.assertTrue(scn.has_painter("test_flat"))

    def test_a_room_does_not_drift_but_an_open_air_place_still_pans(self):
        R = renderer()
        for room in sorted(scn.INDOOR):
            look = scn.Look(room, "day", "clear")
            self.assertEqual(h(R.layer_background(look, 0.0)), h(R.layer_background(look, 7.3)), room)
        out = scn.Look("bazaar", "day", "clear")           # old projects: the slow pan is kept, so they render as before
        self.assertNotEqual(h(R.layer_background(out, 0.0)), h(R.layer_background(out, 7.3)))
        self.assertTrue(scn.is_indoor("kitchen") and not scn.is_indoor("bazaar") and not scn.is_indoor(None))

    def test_every_indoor_place_is_a_library_location(self):
        self.assertLessEqual(scn.INDOOR, set(default_registry().ids("location")))

    def test_background_cache_is_bounded(self):
        R = renderer(size=(90, 160))
        for t in ("morning", "day", "evening", "night"):
            for w in ("clear", "cloudy", "rain", "fog"):
                R.bg(scn.Look("bazaar", t, w))
        self.assertLessEqual(len(R._bg), 12)

    def test_look_is_accepted_by_the_classic_renderer(self):
        im = renderer("stickman").frame(40, 1.3, .7, True, "day", "Hi", "n", 0, 0, scn.Look("park", "night", "clear"))
        ref = renderer("stickman").frame(40, 1.3, .7, True, "night", "Hi", "n", 0, 0)
        self.assertEqual(h(im), h(ref))

    def test_preview_accepts_a_look(self):
        a = engine.preview("Hi", look={"location": "bazaar", "time": "evening", "weather": "clear"}, style={"look": "storybook"})
        b = engine.preview("Hi", theme="day", style={"look": "storybook"})
        self.assertNotEqual(h(a), h(b))


class LibraryAndRendererAgree(unittest.TestCase):
    def test_report_which_library_locations_are_drawn(self):
        lib = default_registry().ids("location")
        missing = scn.missing_painters(lib)
        self.assertEqual(missing, [])            # every library location has a painter
        self.assertEqual(set(lib) - set(missing), set(lib))
        self.assertIn(scn.DEFAULT_LOCATION, lib)


class VideoUsesTheLook(unittest.TestCase):
    def test_a_short_video_with_looks_renders(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "v.mp4")
            scenes = [{"text": "Pehli baat.", "theme": "day", "pose": "normal", "speaker": 0, "location": "bazaar", "time": "morning", "weather": "clear"},
                      {"text": "Doosri baat!", "theme": "night", "pose": "excited", "speaker": 1, "location": "bazaar", "time": "night", "weather": "fog"}]
            path, _ = engine.generate(script="", out=out, duration=4, voice="silent", size=(144, 256), fps=10,
                                      scenes=scenes, style={"look": "storybook"}, use_whisper=False)
            self.assertTrue(os.path.getsize(path) > 1000)


if __name__ == "__main__":
    unittest.main()
