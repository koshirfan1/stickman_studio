"""Director v2, step 4: figures (a library character in a new pose) drawn by a FAKE AI that edits the real base shapes,
the way the hand-made figures were made: hair over the head for a back view, a body sitting on a bench, a bat in the hands."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from backend import api, studio
from core import engine
from core.agents import vocab
from core.assets import ai_props, figures, prop_art
from core.assets.ai_props import PropError
from core.assets.registry import LIBRARY_ROOT, AssetRegistry

BASE, _ = figures.base_shapes("school_girl")
FACE = (22, 23, 24)                                   # the girl's eyes and mouth (indices into her shape list)


# ---- what the fake AI does to the reference ------------------------------------------------------------------------
def back_view(base=BASE):
    kept = [s for i, s in enumerate(base) if i not in FACE]
    return kept + [{"t": "ellipse", "cx": 50, "cy": 29, "rx": 11.5, "ry": 12.5, "c": "black"}]       # hair over the whole head


def with_bag(shapes):
    return shapes + [{"t": "rect", "x": 36, "y": 52, "w": 28, "h": 24, "c": "brown", "r": 3}]


def walking_away():
    s = [dict(x) for x in with_bag(back_view())]
    for x in s:                                                      # legs apart, shoes follow
        if x.get("t") == "rect" and x.get("x") == 41 and x.get("w") == 5:
            x["x"] = 37
        if x.get("t") == "rect" and x.get("x") == 54 and x.get("w") == 5:
            x["x"] = 58
    return s


def squash(shapes, k):
    out = []
    for s in shapes:
        s = json.loads(json.dumps(s))
        if s["t"] == "rect":
            s["y"], s["h"] = 100 - (100 - s["y"]) * k, s["h"] * k
        elif s["t"] == "ellipse":
            s["cy"], s["ry"] = 100 - (100 - s["cy"]) * k, s["ry"] * k
        else:
            s["pts"] = [[x, 100 - (100 - y) * k] for x, y in s["pts"]]
        out.append(s)
    return out


BENCH = [{"t": "rect", "x": 22, "y": 80, "w": 56, "h": 6, "c": "wood"},
         {"t": "rect", "x": 26, "y": 86, "w": 5, "h": 14, "c": "dark_wood"}, {"t": "rect", "x": 69, "y": 86, "w": 5, "h": 14, "c": "dark_wood"}]


def seated():
    return squash(BASE, .8) + BENCH


def batting():
    return BASE + [{"t": "line", "pts": [[30.5, 66.5], [14, 26]], "w": 4, "c": "wood"}]


class Painter:
    """The fake AI: answers with the shape lists given, one per request, and remembers every request."""
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, system, user):
        self.calls.append((system, user))
        a = self.answers[min(len(self.calls), len(self.answers)) - 1]
        return a if isinstance(a, str) else json.dumps({"name": "ignored name", "tags": ["person"], "size": "small", "shapes": a})


class Lib(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = self.tmp.name
        self.addCleanup(self.tmp.cleanup)

    def manifest(self, pid):
        with open(os.path.join(self.lib, "props", pid + ".json"), encoding="utf-8") as f:
            return json.load(f)


class Poses(unittest.TestCase):
    def test_a_pose_has_one_canonical_text(self):
        self.assertEqual(figures.normalize_pose(" Back + Walking "), "back+walking")
        self.assertEqual(figures.normalize_pose("walking,back"), "back+walking")
        self.assertEqual(figures.normalize_pose("HOLDING:Bat"), "holding:bat")
        self.assertEqual(figures.normalize_pose("seated"), "seated")

    def test_bad_poses_are_refused_before_any_request(self):
        for bad in ("", "flying", "seated+walking", "back+back", "holding:", "holding:a+holding:b", "holding:" + "x" * 30, None):
            with self.assertRaises(PropError, msg=repr(bad)):
                figures.normalize_pose(bad)

    def test_only_characters_with_artwork_can_be_a_base(self):
        ids = [b["id"] for b in figures.bases()]
        self.assertIn("school_girl", ids)
        self.assertNotIn("chacha", ids)                                       # the three original characters are drawn by code
        with self.assertRaises(PropError):
            figures.base_shapes("chacha")
        with self.assertRaises(PropError):
            figures.base_shapes("nobody")


class Checks(unittest.TestCase):
    """figure_problems: the rules the AI's drawing must pass (no AI, no cost)."""
    def problems(self, shapes, pose):
        return figures.figure_problems(shapes, BASE, pose)

    def test_a_good_back_view_passes_and_the_reference_does_not(self):
        self.assertEqual(self.problems(back_view(), "back"), [])
        self.assertEqual(self.problems(walking_away(), "back+walking"), [])
        self.assertTrue(any("face" in p for p in self.problems(BASE, "back")))

    def test_a_back_view_with_a_face_is_refused_and_the_shapes_are_named(self):
        face_kept = BASE + [{"t": "ellipse", "cx": 50, "cy": 29, "rx": 11.5, "ry": 12.5, "c": "black"}]    # hair added, eyes kept
        msg = " ".join(self.problems(face_kept, "back"))
        self.assertIn("no face", msg)
        self.assertIn("23", msg)                                              # the eye shapes are listed by number

    def test_a_back_view_with_the_head_still_showing_skin_is_refused(self):
        bald = [s for i, s in enumerate(BASE) if i not in FACE]                # face removed but nothing covers the head
        self.assertTrue(any("hair" in p for p in self.problems(bald, "back")))

    def test_a_good_seated_figure_passes(self):
        self.assertEqual(self.problems(seated(), "seated"), [])

    def test_a_seated_figure_must_be_lower_and_touch_the_ground(self):
        self.assertTrue(any("lower" in p for p in self.problems(BASE + BENCH, "seated")))          # still standing tall behind a bench
        floating = squash(seated(), 1.0)
        for s in floating:                                                      # everything 14 units up: nothing reaches the ground
            for k in ("y", "cy"):
                if k in s:
                    s[k] -= 14
            if "pts" in s:
                s["pts"] = [[x, y - 14] for x, y in s["pts"]]
        self.assertTrue(any("ground" in p for p in self.problems(floating, "seated")))

    def test_a_standing_or_walking_figure_keeps_its_height(self):
        self.assertTrue(any("shorter" in p for p in self.problems(squash(BASE, .6) + [BENCH[0]], "walking")))
        self.assertEqual(self.problems(batting(), "holding:bat"), [])

    def test_the_reference_unchanged_is_refused(self):
        self.assertTrue(any("unchanged" in p for p in self.problems(BASE, "walking")))

    def test_the_colours_of_the_reference_are_kept(self):
        recoloured = [dict(s, c="purple" if s["c"] != "skin" else "pink") for s in back_view()]
        self.assertTrue(any("colours" in p for p in self.problems(recoloured, "back")))

    def test_too_few_shapes_for_a_person(self):
        self.assertTrue(any("shapes" in p for p in self.problems(BASE[18:24] + [BENCH[0]], "walking")))

    def test_a_character_without_a_head_skips_the_head_checks(self):
        headless = [s for s in BASE if not (s["t"] == "ellipse" and s["c"] == "skin" and s["rx"] >= 8)]
        self.assertIsNone(figures.head_of(headless))
        self.assertFalse([p for p in figures.figure_problems(back_view(headless), headless, "back") if "face" in p or "hair" in p])


class Generation(Lib):
    def test_the_ai_gets_the_reference_and_the_rules_and_a_bad_drawing_is_redrawn(self):
        face_kept = BASE + [{"t": "ellipse", "cx": 50, "cy": 29, "rx": 11.5, "ry": 12.5, "c": "black"}]
        ai = Painter(face_kept, back_view())
        res = figures.generate_figure(ai, "school_girl", "back")
        self.assertTrue(res["ok"])
        self.assertEqual((res["attempts"], len(ai.calls)), (2, 2))
        system, first = ai.calls[0]
        self.assertIn("same colours, proportions, size", system)
        self.assertIn(json.dumps(BASE[20], separators=(",", ":")), first)       # the reference shapes are in the request
        self.assertIn("NO FACE", first)
        self.assertIn("seen from behind", first)
        retry = ai.calls[1][1]
        self.assertIn("previous drawing had these problems", retry)
        self.assertIn("no face", retry)
        self.assertEqual(res["spec"]["params"], {"base": "school_girl", "pose": "back"})
        self.assertEqual(res["spec"]["size"], "medium")                          # a person, whatever the AI called it
        self.assertEqual(res["spec"]["tags"][:3], ["figure", "school_girl", "back"])

    def test_a_pose_that_holds_something_names_it(self):
        ai = Painter(batting())
        figures.generate_figure(ai, "school_girl", "holding:bat")
        self.assertIn("HOLDING a bat", ai.calls[0][1])

    def test_a_bad_base_or_pose_never_asks_the_ai(self):
        ai = Painter(back_view())
        for base, pose in (("chacha", "back"), ("school_girl", "flying"), ("nobody", "seated")):
            with self.assertRaises(PropError):
                figures.generate_figure(ai, base, pose)
        self.assertEqual(ai.calls, [])

    def test_every_attempt_failing_gives_the_label_card_and_saves_nothing(self):
        ai = Painter("not json at all")
        res = figures.ensure_figure(ai, self.lib, "school_girl", "seated")
        self.assertFalse(res["ok"])
        self.assertEqual((res["attempts"], len(ai.calls)), (3, 3))
        self.assertEqual(res["fallback"].mode, "RGBA")
        self.assertFalse(os.path.exists(os.path.join(self.lib, "props")) and os.listdir(os.path.join(self.lib, "props")))


class Saving(Lib):
    def test_a_figure_is_saved_as_a_normal_prop_manifest(self):
        res = figures.ensure_figure(Painter(walking_away()), self.lib, "school_girl", "back+walking", name="girl walking away")
        self.assertEqual((res["ok"], res["created"], res["id"]), (True, True, "prop.school_girl_seen_from_behind_walking"))
        m = self.manifest(res["id"])
        self.assertEqual((m["kind"], m["source"], m["origin"]), ("prop", "vector", "generated"))
        self.assertEqual((m["params"]["base"], m["params"]["pose"], m["params"]["size"]), ("school_girl", "back+walking", "medium"))
        self.assertEqual(ai_props.validate_shapes(m["params"]["shapes"]), [])
        self.assertEqual(m["names"], ["school girl seen from behind walking", "girl walking away"])
        reg = AssetRegistry(self.lib).load()
        self.assertEqual(reg.resolve("girl walking away", "prop"), res["id"])               # the library finds it by name
        self.assertEqual(figures.find_figure(self.lib, "school_girl", "walking+back"), res["id"])

    def test_one_request_per_new_figure_and_a_saved_one_is_never_redrawn(self):
        ai = Painter(back_view())
        first = figures.ensure_figure(ai, self.lib, "school_girl", "back")
        self.assertEqual((first["created"], len(ai.calls)), (True, 1))
        for again in ("back", " BACK ", "Back"):
            res = figures.ensure_figure(ai, self.lib, "school_girl", again, name="another name")
            self.assertEqual((res["created"], res["id"], res["attempts"]), (False, first["id"], 0))
        self.assertEqual(len(ai.calls), 1)                                         # zero new AI calls
        self.assertEqual(len(os.listdir(os.path.join(self.lib, "props"))), 1)      # and no second file

    def test_another_pose_or_another_character_is_a_new_figure(self):
        ai = Painter(back_view(), seated())
        a = figures.ensure_figure(ai, self.lib, "school_girl", "back")
        b = figures.ensure_figure(ai, self.lib, "school_girl", "seated")
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(len(ai.calls), 2)
        boy, _ = figures.base_shapes("school_boy")
        faceless = [s for s in boy if not (s["t"] == "ellipse" and s["rx"] <= 3.5 and s["cy"] < 40 and s["c"] == "black") and not
                    (s["t"] == "line" and s["w"] <= 2 and s["pts"][0][1] < 40)]
        c = figures.ensure_figure(Painter(faceless + [{"t": "ellipse", "cx": 50, "cy": 29, "rx": 12.5, "ry": 13, "c": "dark_wood"}]),
                                  self.lib, "school_boy", "back")
        self.assertTrue(c["ok"], c)
        self.assertEqual(c["id"], "prop.school_boy_seen_from_behind")

    def test_a_name_that_belongs_to_another_prop_keeps_the_figure_under_its_own_name(self):
        other = ai_props.save_prop(self.lib, {"name": "girl batting", "size": "small", "shapes": BENCH + [BENCH[0]]})
        res = figures.ensure_figure(Painter(batting()), self.lib, "school_girl", "holding:bat", name="girl batting")
        self.assertTrue(res["ok"])
        self.assertNotEqual(res["id"], other)
        self.assertEqual(self.manifest(res["id"])["names"], ["school girl holding bat"])
        self.assertEqual(AssetRegistry(self.lib).load().resolve("girl batting", "prop"), other)    # the old prop keeps its name

    def test_plain_props_are_saved_exactly_as_before(self):
        pid = ai_props.save_prop(self.lib, {"name": "kite", "size": "small", "shapes": BENCH + [BENCH[0]]})
        self.assertNotIn("base", self.manifest(pid)["params"])
        pid = ai_props.save_prop(self.lib, {"name": "kite2", "size": "small", "shapes": BENCH + [BENCH[0]]},
                                 extra_params={"base": "x", "shapes": "never", "size": "never"})
        p = self.manifest(pid)["params"]
        self.assertEqual((p["base"], p["size"]), ("x", "small"))                 # extras never replace the shapes or the size
        self.assertIsInstance(p["shapes"], list)


class OnScreen(unittest.TestCase):
    def test_a_figure_walks_away_and_shrinks_like_the_hand_made_one(self):
        with tempfile.TemporaryDirectory() as art, patch.object(prop_art, "ROOT", art):
            prop_art._cache.clear()
            prop_art.save("prop.girl_walking_away", {"name": "girl", "size": "medium", "shapes": walking_away()})
            R = engine.make_renderer(270, 480, "", "", False, {"look": "storybook"})
            girl = {"id": "prop.girl_walking_away", "height": .26, "path": [{"t": 7.45, "x": .72, "y": .8, "scale": 1.0},
                                                                          {"t": 10.19, "x": .9, "y": .62, "scale": .5}]}
            frame = lambda props, now: R.frame(40, now, .7, False, "day", "", "n", 0, 0, ("park", "evening", "clear"), tuple(props), ())

            def box(now):
                from PIL import ImageChops
                return ImageChops.difference(frame([girl], now), frame([], now)).convert("L").point(lambda v: 255 if v > 12 else 0).getbbox()
            a, b = box(7.45), box(10.19)
            self.assertTrue(a and b)
            self.assertAlmostEqual((b[3] - b[1]) / (a[3] - a[1]), .5, delta=.08)        # smaller: she is further away
            self.assertGreater((b[0] + b[2]) / 2, (a[0] + a[2]) / 2)                    # and to the right
            prop_art._cache.clear()


class Route(unittest.TestCase):
    def setUp(self):
        self.lib = tempfile.TemporaryDirectory()
        shutil.copytree(LIBRARY_ROOT, self.lib.name, dirs_exist_ok=True)
        self.cfg = tempfile.TemporaryDirectory()
        self.ps = [patch.object(api, "CFG_DIR", self.cfg.name), patch.object(api, "CFG_FILE", os.path.join(self.cfg.name, "config.json")),
                   patch.object(studio, "LIBRARY_ROOT", self.lib.name), patch.object(vocab._lib, "library_root", self.lib.name)]
        for p in self.ps:
            p.start()
        self.client = api.app.test_client()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for p in self.ps:
            p.stop()
        for pid in [k for k in vocab.PROPS if k.startswith("prop.school_")]:
            vocab.PROPS.pop(pid, None)
        self.lib.cleanup()
        self.cfg.cleanup()

    def ask(self, painter, **body):
        with patch.object(ai_props, "props_ask_fn", lambda cfg, max_tokens=1500: painter):
            return self.client.post("/v2/assets/figure", json=body)

    def test_the_bases_and_poses_are_listed(self):
        d = self.client.get("/v2/assets/figure-bases").get_json()
        self.assertIn("school_girl", [b["id"] for b in d["bases"]])
        self.assertIn("holding:<object>", d["poses"])

    def test_bad_requests_say_what_is_wrong_and_cost_nothing(self):
        painter = Painter(back_view())
        self.client.post("/config", json={"gemini_api_key": "good_key_1234"})
        for body in ({"base": "chacha", "pose": "back"}, {"base": "school_girl", "pose": "flying"}, {"base": "", "pose": "back"}):
            r = self.ask(painter, **body)
            self.assertEqual(r.status_code, 400, body)
            self.assertTrue(r.get_json()["error"])
        self.assertEqual(painter.calls, [])

    def test_without_an_ai_the_route_says_so(self):
        r = self.ask(Painter(back_view()), base="school_girl", pose="back")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Gemini key", r.get_json()["error"])

    def test_a_new_figure_is_drawn_saved_and_reused_by_the_second_request(self):
        self.client.post("/config", json={"gemini_api_key": "good_key_1234"})
        painter = Painter(back_view())
        r = self.ask(painter, base="school_girl", pose="back", name="girl from behind")
        d = r.get_json()
        self.assertEqual((r.status_code, d["id"], d["new"]), (200, "prop.school_girl_seen_from_behind", True))
        self.assertTrue(d["image"].startswith("data:image/png;base64,"))
        self.assertIn(d["id"], vocab.PROPS)                                         # the planner can use it right away
        self.assertEqual(vocab.resolve("prop", "girl from behind"), d["id"])
        r2 = self.ask(painter, base="school_girl", pose="back")
        self.assertEqual((r2.status_code, r2.get_json()["id"], r2.get_json()["new"]), (200, d["id"], False))
        self.assertEqual(len(painter.calls), 1)
        self.assertTrue(r2.get_json()["image"])                                      # a reused figure is shown too

    def test_a_failed_drawing_is_reported_and_not_saved(self):
        self.client.post("/config", json={"gemini_api_key": "good_key_1234"})
        r = self.ask(Painter("nope"), base="school_girl", pose="seated")
        self.assertEqual(r.status_code, 422)
        self.assertIn("3 tries", r.get_json()["error"])
        self.assertFalse(any("seated" in f for f in os.listdir(os.path.join(self.lib.name, "props"))))


if __name__ == "__main__":
    unittest.main()
