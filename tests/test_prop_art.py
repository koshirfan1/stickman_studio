"""Drawn props end to end: where a drawing is kept, how the renderer shows it, how the plan notices it, and the Studio route
that asks the AI. No network and no key: the AI is faked."""
import io
import json
import os
import shutil
import tempfile
import urllib.error
import unittest
from unittest.mock import patch

from backend import api, studio
from core import engine, timeline
from core.agents import pipeline, vocab
from core.assets import ai_props, prop_art
from core.assets.registry import LIBRARY_ROOT, AssetRegistry

CHAIR = {"name": "chair", "tags": ["indoor"], "size": "small", "shapes": [
    {"t": "rect", "x": 25, "y": 10, "w": 50, "h": 40, "c": "wood", "r": 3},
    {"t": "rect", "x": 20, "y": 50, "w": 60, "h": 10, "c": "dark_wood"},
    {"t": "rect", "x": 24, "y": 60, "w": 8, "h": 40, "c": "dark_wood"},
    {"t": "rect", "x": 68, "y": 60, "w": 8, "h": 40, "c": "dark_wood"}]}
WIDE = {"name": "wide cart", "size": "large", "shapes": [
    {"t": "rect", "x": 0, "y": 40, "w": 100, "h": 40, "c": "green"},
    {"t": "ellipse", "cx": 20, "cy": 88, "rx": 12, "ry": 12, "c": "dark"},
    {"t": "ellipse", "cx": 80, "cy": 88, "rx": 12, "ry": 12, "c": "dark"}]}
LOOK = ("bazaar", "day", "clear")


class ArtDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = patch.object(prop_art, "ROOT", self.tmp.name)
        self.p.start()
        prop_art._cache.clear()

    def tearDown(self):
        self.p.stop()
        prop_art._cache.clear()
        self.tmp.cleanup()


def frame(props=None, size=(180, 320)):
    R = engine.make_renderer(size[0], size[1], "", "", False, {"look": "storybook"})
    args = (40, 1.3, .7, True, "day", "", "n", 0, 0, LOOK)
    return (R.frame(*args) if props is None else R.frame(*args, props)).tobytes()


class Store(ArtDir):
    def test_save_load_size_and_fingerprint(self):
        self.assertFalse(prop_art.has_art("prop.bench"))
        self.assertEqual(prop_art.fingerprint(["prop.bench"]), "")
        prop_art.save("prop.bench", CHAIR)
        self.assertTrue(prop_art.has_art("prop.bench"))
        self.assertEqual(prop_art.size_of("prop.bench"), "small")
        f1 = prop_art.fingerprint(["prop.bench", "prop.tree"])
        self.assertTrue(f1)
        prop_art.save("prop.bench", dict(CHAIR, shapes=CHAIR["shapes"][:3] + [dict(CHAIR["shapes"][3], c="red")]))   # redrawn
        self.assertNotEqual(prop_art.fingerprint(["prop.bench"]), f1)
        self.assertEqual(prop_art.drawn_ids(["prop.bench", "prop.tree"]), {"prop.bench"})

    def test_size_comes_from_the_ai_for_new_props_and_from_our_table_for_the_builtin_ones(self):
        prop_art.save("prop.kite", dict(CHAIR, name="kite", size="large"))
        prop_art.save("prop.tree", dict(CHAIR, name="tree", size="tiny"))          # the AI is wrong about a tree: our table wins
        self.assertEqual((prop_art.size_of("prop.kite"), prop_art.size_of("prop.tree"), prop_art.size_of("prop.none")),
                         ("large", "large", "medium"))

    def test_bad_ids_and_bad_files_are_refused_or_ignored(self):
        for bad in ("../x", "prop.", "chair", "prop.a/b", None, 5):
            self.assertFalse(prop_art.has_art(bad))
            with self.assertRaises(ValueError):
                prop_art.save(bad, CHAIR)
        with self.assertRaises(ValueError):
            prop_art.save("prop.bench", {"shapes": [{"t": "rect"}] * 3})
        with open(os.path.join(self.tmp.name, "prop.bench.json"), "w") as f:
            f.write("{ not json")
        self.assertFalse(prop_art.has_art("prop.bench"))                             # a broken file never stops a video
        with open(os.path.join(self.tmp.name, "prop.bench.json"), "w") as f:
            json.dump({"shapes": [{"t": "star"}] * 3}, f)
        prop_art._cache.clear()
        self.assertFalse(prop_art.has_art("prop.bench"))

    def test_a_vector_prop_in_the_library_has_art_and_the_users_drawing_wins(self):
        with tempfile.TemporaryDirectory() as root:
            for k in ("characters", "locations", "props"):
                os.makedirs(os.path.join(root, k))
            pid = ai_props.save_prop(root, dict(CHAIR, name="stool"))
            reg = AssetRegistry(root).load()
            with patch("core.assets.registry.default_registry", lambda: reg):
                self.assertTrue(prop_art.has_art(pid))
                self.assertEqual(prop_art.size_of(pid), "small")
                other = dict(CHAIR, shapes=[dict(s, c="red") for s in CHAIR["shapes"]])
                prop_art.save(pid, other)
                self.assertEqual(prop_art.load(pid)["shapes"][0]["c"], "red")

    def test_image_is_the_asked_height_and_never_wider_than_allowed(self):
        prop_art.save("prop.bench", CHAIR)
        prop_art.save("prop.cart", WIDE)
        self.assertEqual(prop_art.image("prop.bench", 100).height, 100)
        self.assertLessEqual(prop_art.image("prop.cart", 300, max_width_px=90).width, 90)
        self.assertIsNone(prop_art.image("prop.rickshaw", 100))


class Renderer(ArtDir):
    def test_pictures_without_props_are_exactly_what_they_always_were(self):
        base = frame()
        self.assertEqual(frame(()), base)
        self.assertEqual(frame(("prop.bench",)), base)                               # no drawing yet: nothing is drawn

    def test_a_drawn_prop_appears_and_the_rest_of_the_picture_is_unchanged_elsewhere(self):
        base = frame()
        prop_art.save("prop.bench", CHAIR)
        with_chair = frame(("prop.bench",))
        self.assertNotEqual(with_chair, base)
        self.assertEqual(frame(("prop.bench", "prop.bench")), with_chair)             # the same prop twice is drawn once

    def test_four_props_a_wide_one_and_an_unknown_one_all_stay_in_the_frame(self):
        prop_art.save("prop.bench", CHAIR)
        prop_art.save("prop.cart", WIDE)
        prop_art.save("prop.tree", dict(WIDE, name="tree"))
        prop_art.save("prop.book", dict(CHAIR, name="book", size="tiny"))
        out = frame(("prop.cart", "prop.bench", "prop.tree", "prop.book", "prop.rickshaw", "prop.chai"), size=(270, 480))
        self.assertEqual(len(out), 270 * 480 * 3)


class Plan(ArtDir):
    script = {"lines": [{"id": "l1", "text": "Salam", "speaker": "chacha"}]}

    def shots(self, props):
        return {"shots": [{"id": "s1", "line_ids": ["l1"], "time": "day", "weather": "clear", "emotion": "happy",
                           "location": "bazaar", "props": props, "speaker": "chacha", "cast_present": ["chacha"]}]}

    def test_only_drawn_props_change_the_plan_and_a_redraw_does_too(self):
        plain = pipeline.to_engine_scenes(self.script, self.shots([]))
        self.assertNotIn("props", plain[0])
        undrawn = pipeline.to_engine_scenes(self.script, self.shots(["prop.bench"]))
        self.assertEqual(undrawn, plain)                                             # nothing to draw: same fingerprint as before
        h0 = pipeline.plan_hash(self.script, self.shots(["prop.bench"]))
        prop_art.save("prop.bench", CHAIR)
        drawn = pipeline.to_engine_scenes(self.script, self.shots(["prop.bench", "prop.tree"]))
        self.assertEqual(drawn[0]["props"], ["prop.bench"])
        h1 = pipeline.plan_hash(self.script, self.shots(["prop.bench"]))
        self.assertNotEqual(h0, h1)                                                  # an old render is now out of date
        prop_art.save("prop.bench", dict(CHAIR, shapes=[dict(CHAIR["shapes"][0], c="red")] + CHAIR["shapes"][1:]))
        self.assertNotEqual(pipeline.plan_hash(self.script, self.shots(["prop.bench"])), h1)

    def test_timeline_carries_the_props_of_each_segment(self):
        plan = [{"props": ["prop.bench"]}, {}]
        self.assertEqual(timeline.props_for(plan, ["a", "b"]), [("prop.bench",), ()])
        self.assertEqual(timeline.props_for(None, ["a", "b"]), [(), ()])
        tl = timeline.Timeline.build(["a", "b"], [(0, 1), (1, 2)], ["day", "day"], [LOOK, LOOK], ["n", "n"], [0, 0], "day",
                                     timeline.props_for(plan, ["a", "b"]))
        self.assertEqual(tl.at(.5).props, ("prop.bench",))
        self.assertEqual(tl.at(1.5).props, ())
        old = timeline.Timeline.build(["a"], [(0, 1)], ["day"], [LOOK], ["n"], [0], "day")     # callers that know nothing of props
        self.assertEqual(old.at(.5).props, ())

    def test_shot_pictures_show_the_drawing(self):
        shots = self.shots(["prop.bench"])["shots"]
        before = studio._shot_pictures(self.script, shots, (180, 320), False)
        prop_art.save("prop.bench", CHAIR)
        after = studio._shot_pictures(self.script, shots, (180, 320), False)
        self.assertNotEqual(before["s1"], after["s1"])


def reply(text):
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}


class _Resp:
    def __init__(self, d):
        self.d = json.dumps(d).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.d


def gemini(handler):
    return patch("urllib.request.urlopen", lambda req, timeout=0: _Resp(handler(req)))


class Route(ArtDir):
    def setUp(self):
        super().setUp()
        self.cfgdir = tempfile.TemporaryDirectory()
        self.ps = [patch.object(api, "CFG_DIR", self.cfgdir.name), patch.object(api, "CFG_FILE", os.path.join(self.cfgdir.name, "config.json"))]
        for p in self.ps:
            p.start()
        self.client = api.app.test_client()

    def tearDown(self):
        for p in self.ps:
            p.stop()
        self.cfgdir.cleanup()
        super().tearDown()

    def draw(self, **body):
        return self.client.post("/v2/assets/draw", json=body)

    def key(self):
        self.client.post("/config", json={"gemini_api_key": "good_key_1234"})

    def test_needs_a_name_and_an_ai(self):
        self.assertEqual(self.draw(name="").status_code, 400)
        self.assertEqual(self.draw(name="x" * 41).status_code, 400)
        r = self.draw(name="chair")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Gemini key", r.get_json()["error"])

    def test_a_library_prop_gets_its_drawing_without_touching_the_library(self):
        self.key()
        before = sorted(os.listdir(os.path.join(LIBRARY_ROOT, "props")))
        with gemini(lambda req: reply(json.dumps(CHAIR))):
            r = self.draw(name="kursi")                                              # a name the library knows (Roman Urdu)
        d = r.get_json()
        self.assertEqual((r.status_code, d["id"], d["new"]), (200, "prop.chair", False))
        self.assertTrue(d["image"].startswith("data:image/png;base64,"))
        self.assertEqual(sorted(os.listdir(os.path.join(LIBRARY_ROOT, "props"))), before)
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "prop.chair.json")))
        chair = next(p for p in self.client.get("/v2/vocab").get_json()["props"] if p["id"] == "prop.chair")
        self.assertTrue(chair["drawn"])
        lib = self.client.get("/v2/assets?kind=prop&q=chair").get_json()["assets"]
        self.assertTrue(next(a for a in lib if a["id"] == "prop.chair")["drawn"])

    def test_redraw_by_id_replaces_the_drawing(self):
        self.key()
        red = dict(CHAIR, shapes=[dict(CHAIR["shapes"][0], c="red")] + CHAIR["shapes"][1:])
        with gemini(lambda req: reply(json.dumps(CHAIR))):
            self.draw(name="Chair", id="prop.chair")
        with gemini(lambda req: reply(json.dumps(red))):
            self.draw(name="Chair", id="prop.chair")
        self.assertEqual(prop_art.load("prop.chair")["shapes"][0]["c"], "red")

    def test_a_new_prop_is_added_to_the_library_and_the_vocabulary(self):
        self.key()
        with tempfile.TemporaryDirectory() as lib:
            shutil.copytree(LIBRARY_ROOT, lib, dirs_exist_ok=True)
            spec = dict(CHAIR, name="kite", size="medium")
            try:
                with patch.object(studio, "LIBRARY_ROOT", lib), patch.object(vocab._lib, "library_root", lib), \
                        gemini(lambda req: reply(json.dumps(spec))):
                    r = self.draw(name="Kite")
                    d = r.get_json()
                    self.assertEqual((r.status_code, d["id"], d["new"]), (200, "prop.kite", True))
                    self.assertTrue(os.path.exists(os.path.join(lib, "props", "prop.kite.json")))
                    self.assertIn("prop.kite", vocab.PROPS)
                    self.assertEqual(vocab.resolve("prop", "kite"), "prop.kite")
                    kite = next(p for p in self.client.get("/v2/vocab").get_json()["props"] if p["id"] == "prop.kite")
                    self.assertTrue(kite["drawn"])
                    self.assertEqual(AssetRegistry(lib).load().resolve("kite", "prop"), "prop.kite")
                    r2 = self.draw(name="kite")                                      # the same name again is a redraw, not a duplicate
                    self.assertEqual((r2.get_json()["id"], r2.get_json()["new"]), ("prop.kite", False))
            finally:
                vocab.PROPS.pop("prop.kite", None)
                vocab._lib.load(force=True)

    def test_when_the_ai_cannot_draw_it_nothing_is_saved(self):
        self.key()
        with gemini(lambda req: reply("{}")):
            r = self.draw(name="spaceship")
        self.assertEqual(r.status_code, 422)
        self.assertIn("could not draw a good spaceship", r.get_json()["error"])
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_gemini_errors_are_explained(self):
        self.key()

        def boom(req):
            raise urllib.error.HTTPError("u", 429, "x", {}, io.BytesIO(b"quota"))
        with gemini(boom):
            r = self.draw(name="chair")
        self.assertEqual(r.status_code, 502)
        self.assertIn("limit reached", r.get_json()["error"])
        with gemini(lambda req: {"promptFeedback": {"blockReason": "SAFETY"}}):
            self.assertEqual(self.draw(name="chair").status_code, 502)


if __name__ == "__main__":
    unittest.main()
