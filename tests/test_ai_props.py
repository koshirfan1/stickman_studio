"""AI props: validation, drawing, quality checks, the redraw loop, the fallback and saving. No network, no AI key."""
import json
import os
import tempfile
import unittest

from core.assets import ai_props as ap
from core.assets.registry import AssetRegistry

CHAIR = {"name": "chair", "tags": ["indoor"], "shapes": [
    {"t": "rect", "x": 25, "y": 10, "w": 50, "h": 40, "c": "wood", "r": 3},
    {"t": "rect", "x": 20, "y": 50, "w": 60, "h": 10, "c": "dark_wood"},
    {"t": "rect", "x": 24, "y": 60, "w": 8, "h": 40, "c": "dark_wood"},
    {"t": "rect", "x": 68, "y": 60, "w": 8, "h": 40, "c": "dark_wood"}]}


def good(_s, _u):
    return json.dumps(CHAIR)


class Validation(unittest.TestCase):
    def test_good_spec_has_no_problems(self):
        self.assertEqual(ap.validate_shapes(CHAIR["shapes"]), [])
        self.assertEqual(ap.quality_problems(CHAIR["shapes"]), [])

    def test_bad_specs_are_explained(self):
        self.assertTrue(ap.validate_shapes("nope"))
        self.assertTrue(ap.validate_shapes([{"t": "rect", "x": 0, "y": 0, "w": 10, "h": 10, "c": "neon"}] * 3))
        self.assertTrue(ap.validate_shapes([{"t": "star"}] * 3))
        self.assertTrue(ap.validate_shapes(CHAIR["shapes"] * 20))           # too many
        self.assertTrue(ap.validate_shapes([{"t": "rect", "x": 0, "y": 0, "w": -5, "h": 10, "c": "wood"}] * 3))

    def test_floating_and_blank_props_fail_quality(self):
        floating = [dict(s, y=s["y"] - 40) if s["t"] == "rect" else s for s in CHAIR["shapes"]]
        self.assertTrue(any("floats" in p for p in ap.quality_problems(floating)))
        same_colour = [dict(s, c="wood") for s in CHAIR["shapes"]]
        self.assertTrue(any("colour" in p for p in ap.quality_problems(same_colour)))


class Drawing(unittest.TestCase):
    def test_render_is_rgba_and_trimmed_to_the_ground(self):
        img = ap.render_prop(CHAIR, 200)
        self.assertEqual(img.mode, "RGBA")
        self.assertLessEqual(img.height, 200)
        self.assertGreater(img.getbbox()[3], img.height - 3)               # bottom edge is the ground line

    def test_render_refuses_invalid_specs(self):
        with self.assertRaises(ap.PropError):
            ap.render_prop({"shapes": [{"t": "rect"}]})


class Loop(unittest.TestCase):
    def test_first_try_success(self):
        r = ap.generate_prop(good, "chair")
        self.assertTrue(r["ok"]); self.assertEqual(r["attempts"], 1)

    def test_redraw_after_a_mistake_and_problems_are_sent_back(self):
        seen = []

        def ask(system, user):
            seen.append(user)
            return "this is not json" if len(seen) == 1 else json.dumps(CHAIR)
        r = ap.generate_prop(ask, "chair")
        self.assertTrue(r["ok"]); self.assertEqual(r["attempts"], 2)
        self.assertIn("previous drawing had these problems", seen[1])

    def test_gives_a_label_card_when_every_attempt_fails(self):
        r = ap.generate_prop(lambda s, u: "{}", "spaceship", max_attempts=2)
        self.assertFalse(r["ok"]); self.assertEqual(r["attempts"], 2)
        self.assertEqual(r["fallback"].mode, "RGBA")

    def test_ai_errors_do_not_escape_as_crashes_inside_validation(self):
        r = ap.generate_prop(lambda s, u: '{"shapes": "x"}', "chair", max_attempts=1)
        self.assertFalse(r["ok"])


class Saving(unittest.TestCase):
    def test_saved_prop_loads_in_the_registry_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as root:
            for k in ("characters", "locations", "props"):
                os.makedirs(os.path.join(root, k))
            pid = ap.save_prop(root, CHAIR, names=["chair", "kursi", "کرسی"])
            pid2 = ap.save_prop(root, CHAIR)
            self.assertEqual(pid, "prop.chair"); self.assertEqual(pid2, "prop.chair_2")
            reg = AssetRegistry(root).load()
            self.assertEqual(reg.errors, [])
            m = reg.get(pid, "prop")
            self.assertEqual((m["source"], m["origin"]), ("vector", "generated"))
            self.assertEqual(reg.resolve("kursi", "prop"), pid)
            self.assertEqual(ap.render_prop(m, 128).mode, "RGBA")


class AiMistakes(unittest.TestCase):
    """The AI's answer is untrusted data: odd types must become plain-language problems, never crashes."""
    def mut(self, **kw):
        shapes = json.loads(json.dumps(CHAIR["shapes"]))
        shapes[0].update(kw)
        return json.dumps({"name": "chair", "shapes": shapes})

    def test_odd_values_are_problems_not_crashes(self):
        for kw in ({"r": "abc"}, {"r": [1]}, {"r": -4}, {"c": ["red"]}, {"c": {"a": 1}}, {"c": None}):
            r = ap.generate_prop(lambda s, u, kw=kw: self.mut(**kw), "chair", max_attempts=1)
            self.assertFalse(r["ok"], kw)

    def test_tags_must_be_a_list(self):
        for tags, want in (("outdoor", []), ({"a": 1}, []), (["indoor", 5], ["indoor"])):
            r = ap.generate_prop(lambda s, u, t=tags: json.dumps(dict(CHAIR, tags=t)), "chair", max_attempts=1)
            self.assertTrue(r["ok"]); self.assertEqual(r["spec"]["tags"], want)

    def test_names_are_cleaned_up_when_saving(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "props"))
            ap.save_prop(root, CHAIR, names=["Chair", "chair", "  Wooden   Chair "])
            self.assertEqual(AssetRegistry(root).load().get("prop.chair", "prop")["names"], ["chair", "wooden chair"])


if __name__ == "__main__":
    unittest.main()
