"""AssetPlanner variants: 'neela bench' is the bench in another colour (no AI), offered before similar props and building."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from backend import api, studio
from core.agents import asset_planner as ap, schemas, vocab
from core.assets import ai_props, prop_art
from core.assets.registry import LIBRARY_ROOT, AssetRegistry

CHAIR = {"name": "chair", "tags": ["indoor"], "size": "small", "shapes": [
    {"t": "rect", "x": 25, "y": 10, "w": 50, "h": 40, "c": "wood", "r": 3},
    {"t": "rect", "x": 20, "y": 50, "w": 60, "h": 10, "c": "dark_wood"},
    {"t": "rect", "x": 24, "y": 60, "w": 8, "h": 40, "c": "dark_wood"},
    {"t": "rect", "x": 68, "y": 60, "w": 8, "h": 40, "c": "dark_wood"}]}


class WithChairArt(unittest.TestCase):
    """prop.chair gets a known drawing in a private art folder, so nothing depends on the shipped library."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = patch.object(prop_art, "ROOT", self.tmp.name)
        self.p.start()
        prop_art._cache.clear()
        prop_art.save("prop.chair", CHAIR)

    def tearDown(self):
        self.p.stop()
        prop_art._cache.clear()
        self.tmp.cleanup()


def shots_doc():
    script = schemas.normalize_script({"lines": [{"text": "Salam", "speaker": "chacha"}]})
    return schemas.normalize_shots({"shots": [{"line_ids": [1], "location": "street", "props": [], "cast_present": ["chacha"]}]}, script)["shots"]


class Colours(unittest.TestCase):
    def test_one_colour_word_in_any_language_and_order(self):
        for name in ("blue chair", "neela chair", "chair neela", "نیلا chair", "Nila   Chair"):
            self.assertEqual(ap.split_colour(name), ("blue", "chair"), name)
        self.assertEqual(ap.split_colour("laal kursi"), ("red", "kursi"))
        self.assertEqual(ap.split_colour("chair"), (None, "chair"))
        self.assertEqual(ap.split_colour("red blue chair")[0], None)         # two colours: no guess

    def test_the_body_colour_ignores_neutrals_and_counts_area(self):
        self.assertEqual(ap.main_colour(CHAIR["shapes"]), "wood")
        black_cart = [{"t": "rect", "x": 0, "y": 40, "w": 100, "h": 50, "c": "black"}, {"t": "ellipse", "cx": 20, "cy": 90, "rx": 8, "ry": 8, "c": "red"},
                      {"t": "line", "pts": [[0, 0], [50, 0]], "w": 2, "c": "metal"}]
        self.assertEqual(ap.main_colour(black_cart), "red")                   # black is neutral, so the red wheel is the only paintable colour
        self.assertEqual(ap.main_colour([{"t": "poly", "pts": [[0, 0], [100, 0], [0, 100]], "c": "green"},
                                         {"t": "rect", "x": 0, "y": 0, "w": 10, "h": 10, "c": "gold"}]), "green")
        only_neutral = [{"t": "rect", "x": 0, "y": 0, "w": 50, "h": 50, "c": "grey"}, {"t": "rect", "x": 0, "y": 0, "w": 5, "h": 5, "c": "black"}]
        self.assertEqual(ap.main_colour(only_neutral), "grey")

    def test_recolor_changes_only_the_body(self):
        out = ap.recolor(CHAIR["shapes"], "blue")
        self.assertEqual([s["c"] for s in out], ["blue", "dark_wood", "dark_wood", "dark_wood"])
        self.assertEqual(CHAIR["shapes"][0]["c"], "wood")                      # the original is untouched


class Variants(WithChairArt):
    def test_a_colour_plus_a_drawn_prop_is_a_variant(self):
        self.assertEqual(ap.variant_for("neela chair"), {"base": "prop.chair", "color": "blue"})
        self.assertIsNone(ap.variant_for("neela spaceship"))                   # not a library prop
        self.assertIsNone(ap.variant_for("neela"))                             # only a colour
        self.assertIsNone(ap.variant_for("neela chair", drawn_props={"prop.tree"}))
        self.assertIsNone(ap.variant_for("neela rickshaw_without_art"))

    def test_a_prop_already_that_colour_is_not_offered(self):
        self.assertIsNone(ap.variant_for("wood chair"))                        # 'wood' is not a colour word: no variant
        prop_art.save("prop.chair", dict(CHAIR, shapes=ap.recolor(CHAIR["shapes"], "blue")))
        self.assertIsNone(ap.variant_for("blue chair"))
        with self.assertRaisesRegex(ValueError, "already blue"):
            ap.make_variant("prop.chair", "blue")

    def test_make_variant_gives_a_checked_spec(self):
        spec = ap.make_variant("prop.chair", "red")
        self.assertEqual((spec["name"], spec["size"], spec["base"]), ("red chair", "small", "prop.chair"))
        self.assertIn("variant", spec["tags"])
        self.assertEqual(ai_props.validate_shapes(spec["shapes"]), [])
        self.assertEqual(ai_props.quality_problems(spec["shapes"]), [])
        with self.assertRaisesRegex(ValueError, "no drawing"):
            ap.make_variant("prop.has_no_art", "red")
        with self.assertRaisesRegex(ValueError, "not a colour"):
            ap.make_variant("prop.chair", "plaid")

    def test_names_cover_every_spelling_and_skip_taken_ones(self):
        names = ap.variant_names("Neela Chair", "prop.chair", "blue")
        self.assertEqual(names[0], "neela chair")
        for want in ("blue chair", "blue kursi", "nila chair", "blue کرسی"):
            self.assertIn(want, names)
        self.assertEqual(len(names), len(set(names)))
        self.assertLessEqual(len(names), ap.MAX_VARIANT_NAMES)
        with patch.object(vocab, "resolve", lambda kind, n: "prop.x" if n == "blue chair" else None):
            self.assertNotIn("blue chair", ap.variant_names("neela chair", "prop.chair", "blue"))

    def test_the_plan_offers_the_variant_first_and_building_last(self):
        drawn = {"cast": {"chacha"}, "location": {"street"}, "prop": {"prop.chair"}}
        e = {x["id"]: x for x in ap.plan(shots_doc(), wanted=[{"name": "neela chair", "shots": ["s01"]}], drawn=drawn, can_build=True)["assets"]}["want:neela chair"]
        acts = [o["action"] for o in e["options"]]
        self.assertEqual((e["status"], e["how"]), ("missing", "variant"))
        self.assertEqual((acts[0], acts[-1]), ("variant", "build"))
        first = e["options"][0]
        self.assertEqual((first["base"], first["color"], first["needs_ai"], first["available"]), ("prop.chair", "blue", False, True))
        self.assertIn("blue chair", first["label"].lower())
        self.assertNotIn("note", e)                                            # something fitting was found
        no_ai = {x["id"]: x for x in ap.plan(shots_doc(), wanted=[{"name": "neela chair", "shots": ["s01"]}], drawn=drawn, can_build=False)["assets"]}["want:neela chair"]
        self.assertTrue(no_ai["options"][0]["available"])                      # a variant never needs an AI


class Routes(WithChairArt):
    def setUp(self):
        super().setUp()
        self.proj = tempfile.TemporaryDirectory()
        os.environ["STICKMAN_PROJECTS"] = os.path.join(self.proj.name, "projects")
        self._cfg = api.CFG_FILE
        api.CFG_FILE = os.path.join(self.proj.name, "config.json")
        self.c = api.app.test_client()
        self.pid = self.c.post("/v2/projects", json={"script": "Chacha: Salam dost.", "language": "Roman Urdu", "name": "t"}).get_json()["id"]
        self.c.post(f"/v2/projects/{self.pid}/run", json={"step": "shots"})
        self.lib = os.path.join(self.proj.name, "library")
        shutil.copytree(LIBRARY_ROOT, self.lib)
        self.ps = [patch.object(studio, "LIBRARY_ROOT", self.lib), patch.object(vocab._lib, "library_root", self.lib)]
        for p in self.ps:
            p.start()

    def tearDown(self):
        for p in self.ps:
            p.stop()
        for pid in [p for p in vocab.PROPS if p.endswith("_chair") and p != "prop.chair"]:
            vocab.PROPS.pop(pid, None)
        vocab._lib.load(force=True)
        api.CFG_FILE = self._cfg
        os.environ.pop("STICKMAN_PROJECTS", None)
        self.proj.cleanup()
        super().tearDown()

    def test_applying_a_variant_creates_a_prop_attaches_it_and_forgets_the_want(self):
        self.c.post(f"/v2/projects/{self.pid}/asset-plan/wanted", json={"name": "neela chair", "shots": ["s01"]})
        before = len(os.listdir(os.path.join(self.lib, "props")))
        r = self.c.post(f"/v2/projects/{self.pid}/asset-plan/apply", json={"asset": "want:neela chair", "action": "variant", "base": "prop.chair"})
        self.assertEqual(r.status_code, 200, r.get_json())
        d = r.get_json()
        self.assertTrue(d["image"].startswith("data:image/png;base64,"))
        self.assertIn("added to 1 shot", d["applied"])
        self.assertNotIn("want:neela chair", {e["id"] for e in d["plan"]["assets"]})
        self.assertEqual(len(os.listdir(os.path.join(self.lib, "props"))), before + 1)
        props = self.c.get(f"/v2/projects/{self.pid}").get_json()["shots"]["shots"][0]["props"]
        self.assertEqual(props, ["prop.blue_chair"])
        self.assertEqual(vocab.resolve("prop", "neela kursi"), "prop.blue_chair")       # found in every spelling
        self.assertEqual([e for e in AssetRegistry(self.lib).load().errors if "blue_chair" in e], [])    # (other files may have problems of their own)
        self.assertEqual(prop_art.load("prop.blue_chair")["shapes"][0]["c"], "blue")
        self.assertEqual(prop_art.load("prop.chair")["shapes"][0]["c"], "wood")         # the original drawing is untouched
        self.assertIn("prop.blue_chair", [p["id"] for p in self.c.get("/v2/vocab").get_json()["props"]])

    def test_only_a_variant_the_plan_offered_is_accepted(self):
        self.c.post(f"/v2/projects/{self.pid}/asset-plan/wanted", json={"name": "neela chair", "shots": ["s01"]})
        r = self.c.post(f"/v2/projects/{self.pid}/asset-plan/apply", json={"asset": "want:neela chair", "action": "variant", "base": "prop.tree"})
        self.assertEqual(r.status_code, 400)
        r = self.c.post(f"/v2/projects/{self.pid}/asset-plan/apply", json={"asset": "want:neela chair", "action": "variant", "base": "prop.chair", "color": "plaid"})
        self.assertEqual(r.status_code, 200)                       # the colour comes from the plan, not from the request body
        self.assertEqual(self.c.get(f"/v2/projects/{self.pid}").get_json()["shots"]["shots"][0]["props"], ["prop.blue_chair"])


if __name__ == "__main__":
    unittest.main()
