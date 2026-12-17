"""Director v2, step 3: props placed and moved freely (path, bob, shadow, visible, swap), and plain ids that stay exactly
as they were. Drawings are tiny fake props saved in a temporary folder; nothing is drawn by an AI."""
import hashlib
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import engine, props_plan, timeline
from core.agents import pipeline, reviewer, schemas
from core.assets import prop_art

W, H = 270, 480
LOOK = ("bazaar", "day", "clear")
BOX = lambda colour: {"name": "box", "size": "medium", "shapes": [
    {"t": "rect", "x": 10, "y": 10, "w": 80, "h": 80, "c": colour},
    {"t": "rect", "x": 20, "y": 20, "w": 60, "h": 60, "c": "dark"},
    {"t": "rect", "x": 30, "y": 30, "w": 40, "h": 40, "c": colour}]}
CHAIR = {"name": "chair", "size": "small", "shapes": [
    {"t": "rect", "x": 25, "y": 10, "w": 50, "h": 40, "c": "wood", "r": 3},
    {"t": "rect", "x": 20, "y": 50, "w": 60, "h": 10, "c": "dark_wood"},
    {"t": "rect", "x": 24, "y": 60, "w": 8, "h": 40, "c": "dark_wood"}]}
CART = {"name": "wide cart", "size": "large", "shapes": [
    {"t": "rect", "x": 0, "y": 40, "w": 100, "h": 40, "c": "green"},
    {"t": "ellipse", "cx": 20, "cy": 88, "rx": 12, "ry": 12, "c": "dark"},
    {"t": "ellipse", "cx": 80, "cy": 88, "rx": 12, "ry": 12, "c": "dark"}]}
# sha1 of a frame with the plain ids ("prop.chair", "prop.cart"), captured from the renderer BEFORE step 3 (270x480)
PLAIN_FRAME = "c608811e4d9ec6a6"


class Drawn(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = patch.object(prop_art, "ROOT", self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        prop_art._cache.clear()
        for pid, art in (("prop.red_box", BOX("red")), ("prop.blue_box", BOX("blue")), ("prop.chair", CHAIR), ("prop.cart", CART)):
            prop_art.save(pid, art)
        self.R = engine.make_renderer(W, H, "", "", False, {"look": "storybook"})

    def tearDown(self):
        prop_art._cache.clear()
        self.tmp.cleanup()

    def frame(self, props, now=1.3, renderer=None):
        return (renderer or self.R).frame(40, now, .7, True, "day", "", "n", 0, 0, LOOK, tuple(props), ())

    def bbox(self, props, now):
        """Box of the pixels the props add to the picture (the same frame without them is the reference)."""
        a, b = self.frame(props, now), self.frame((), now)
        box = _diff(a, b).getbbox()
        return box

    def centre_x(self, props, now):
        b = self.bbox(props, now)
        return (b[0] + b[2]) / 2


def _diff(a, b):
    from PIL import ImageChops
    return ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > 12 else 0)


class PlainIdsStayAsTheyWere(Drawn):
    def test_the_frame_of_plain_ids_is_unchanged(self):
        im = self.R.frame(40, 1.3, .7, True, "day", "", "n", 0, 0, LOOK, ("prop.chair", "prop.cart"), None)
        self.assertEqual(hashlib.sha1(im.tobytes()).hexdigest()[:16], PLAIN_FRAME)

    def test_a_plain_scene_is_planned_exactly_as_before(self):
        shots = {"shots": [{"id": "s01", "line_ids": [1], "location": "park", "time": "day", "weather": "clear", "cast_present": ["chacha"],
                            "speaker": "chacha", "emotion": "neutral", "props": ["prop.chair", "prop.cart"]}]}
        script = {"title": "t", "lines": [{"id": 1, "text": "hi", "speaker": "chacha"}]}
        scene = pipeline.to_engine_scenes(script, shots)[0]
        self.assertEqual(scene["props"], ["prop.chair", "prop.cart"])
        self.assertEqual(scene["prop_art"], prop_art.fingerprint(["prop.chair", "prop.cart"]))


class Motion(Drawn):
    PATH = [{"t": 1.0, "x": .3, "y": .8, "scale": 1.0}, {"t": 3.0, "x": .7, "y": .6, "scale": .5}]

    def walker(self, **kw):
        return dict({"id": "prop.red_box", "height": .2, "path": self.PATH}, **kw)

    def test_a_prop_moves_between_two_times(self):
        w = self.walker()
        x0, xm, x1 = (self.centre_x([w], t) for t in (1.0, 2.0, 3.0))
        self.assertAlmostEqual(x0, .3 * W, delta=4)
        self.assertAlmostEqual(xm, .5 * W, delta=4)                         # half way in time = half way in space (linear)
        self.assertAlmostEqual(x1, .7 * W, delta=4)
        self.assertAlmostEqual(self.centre_x([w], .2), x0, delta=1)         # before the first keyframe it waits at it
        self.assertAlmostEqual(self.centre_x([w], 9.0), x1, delta=1)        # after the last it stays

    def test_it_shrinks_as_it_walks_away(self):
        w = self.walker()
        a, b = self.bbox([w], 1.0), self.bbox([w], 3.0)
        self.assertAlmostEqual((b[3] - b[1]) / (a[3] - a[1]), .5, delta=.06)
        self.assertAlmostEqual((a[3] - a[1]) / H, .2, delta=.03)            # `height` is a fraction of the frame height

    def test_ease_changes_the_speed_not_the_ends(self):
        slow_start = self.walker(ease="in")
        self.assertLess(self.centre_x([slow_start], 1.5), self.centre_x([self.walker()], 1.5) - 3)
        self.assertAlmostEqual(self.centre_x([slow_start], 3.0), .7 * W, delta=4)

    def test_it_is_drawn_only_while_visible(self):
        w = self.walker(visible=[1.5, 2.5])
        self.assertIsNone(self.bbox([w], 1.0))
        self.assertIsNotNone(self.bbox([w], 2.0))
        self.assertIsNone(self.bbox([w], 2.6))

    def test_a_floating_prop_has_no_shadow_and_a_standing_one_has(self):
        stand = {"id": "prop.red_box", "x": .5, "y": .7, "height": .2}
        float_ = dict(stand, shadow=False)
        a, b = self.bbox([stand], 1.3), self.bbox([float_], 1.3)
        self.assertGreater(a[3], b[3])                                      # the shadow reaches below the feet line

    def test_bob_moves_the_prop_up_and_down(self):
        still = {"id": "prop.red_box", "x": .5, "y": .7, "height": .2}
        bobbing = dict(still, bob=.03)
        tops = {self.bbox([bobbing], t)[1] for t in (1.0, 1.0 + .25 / props_plan.BOB_HZ, 1.0 + .75 / props_plan.BOB_HZ)}
        self.assertGreater(len(tops), 1)
        self.assertEqual(self.bbox([still], 1.0)[1], self.bbox([still], 1.4)[1])

    def test_swap_happens_at_the_right_frame(self):
        heart = {"id": "prop.red_box", "x": .5, "y": .7, "height": .2, "swap": {"at": 5.0, "to": "prop.blue_box"}}
        red, blue = {"id": "prop.red_box", "x": .5, "y": .7, "height": .2}, {"id": "prop.blue_box", "x": .5, "y": .7, "height": .2}
        same = lambda a, b: _diff(a, b).getbbox() is None
        self.assertTrue(same(self.frame([heart], 4.99), self.frame([red], 4.99)))
        self.assertTrue(same(self.frame([heart], 5.0), self.frame([blue], 5.0)))
        self.assertFalse(same(self.frame([heart], 4.99), self.frame([blue], 4.99)))

    def test_a_swap_target_without_a_drawing_keeps_the_first_picture(self):
        o = {"id": "prop.red_box", "x": .5, "y": .7, "height": .2, "swap": {"at": 1.0, "to": "prop.nothing_drawn"}}
        self.assertIsNotNone(self.bbox([o], 2.0))

    def test_a_wide_prop_with_an_explicit_height_is_not_squeezed_to_the_old_width_cap(self):
        wide = {"id": "prop.cart", "x": .5, "y": .8, "height": .3, "shadow": False}
        b = self.bbox([wide], 1.3)
        self.assertGreater(b[2] - b[0], .36 * W + 10)
        self.assertLessEqual(b[2] - b[0], W)                                # but it stays inside the frame
        capped = self.bbox([{"id": "prop.cart", "x": .5, "y": .8, "shadow": False}], 1.3)          # no height: the old cap holds
        self.assertLessEqual(capped[2] - capped[0], .36 * W + 2)

    def test_plain_and_placed_props_share_a_shot(self):
        both = self.frame(["prop.chair", {"id": "prop.red_box", "x": .2, "y": .9, "height": .15}])
        self.assertIsNotNone(_diff(both, self.frame(["prop.chair"])).getbbox())
        self.assertIsNotNone(_diff(both, self.frame([{"id": "prop.red_box", "x": .2, "y": .9, "height": .15}])).getbbox())

    def test_the_one_lower_in_the_picture_is_in_front(self):
        near = {"id": "prop.red_box", "x": .5, "y": .85, "height": .2, "shadow": False}
        far = {"id": "prop.blue_box", "x": .5, "y": .75, "height": .2, "shadow": False}
        self.assertTrue(_diff(self.frame([near, far]), self.frame([far, near])).getbbox() is None)    # the order of the list is not the order of depth


class InFront(Drawn):
    PERSON = {"id": "prop.blue_box", "x": .5, "y": .85, "height": .3}                          # standing on the ground
    BALL = {"id": "prop.red_box", "x": .5, "y": .62, "height": .06}                              # high up, inside the person's box

    def centre_pixel(self, props):
        return self.frame(props).getpixel((int(.5 * W), int(.62 * H) - int(.03 * H)))

    def test_a_prop_in_the_air_is_in_front_of_one_on_the_ground_even_when_it_is_higher_in_the_picture(self):
        alone = self.centre_pixel([self.PERSON])
        flying = dict(self.BALL, shadow=False)
        self.assertNotEqual(self.centre_pixel([self.PERSON, flying]), alone)                   # the ball shows on top of the person
        self.assertEqual(self.centre_pixel([self.PERSON, flying]), self.centre_pixel([flying, self.PERSON]))   # the list order never decides

    def test_the_same_ball_standing_on_the_ground_is_behind_the_person(self):
        standing = self.BALL                                                                     # shadow true (the default): on the ground
        self.assertEqual(self.centre_pixel([self.PERSON, standing]), self.centre_pixel([self.PERSON]))

    def test_the_rule_in_one_place(self):
        self.assertTrue(props_plan.in_front({"y": .55, "floating": True}, {"y": .85}))
        self.assertFalse(props_plan.in_front({"y": .55}, {"y": .85}))
        self.assertTrue(props_plan.in_front({"y": .85}, {"y": .55}))
        self.assertFalse(props_plan.in_front({"y": .55, "floating": True}, {"y": .85, "floating": True}))   # two in the air: by height


class Maths(unittest.TestCase):
    def test_keyframes_without_x_or_scale_keep_the_one_before(self):
        o = {"id": "prop.a", "x": .1, "y": .9, "path": [{"t": 0, "scale": .8}, {"t": 2, "y": .5}]}
        st = props_plan.state_at(o, 1.0)
        self.assertAlmostEqual((st["x"], st["y"], st["scale"]), (.1, .7, .8))

    def test_a_swap_changes_the_picture_not_the_place(self):
        o = {"id": "prop.a", "x": .4, "y": .6, "swap": {"at": 2.0, "to": "prop.b"}}
        self.assertEqual(props_plan.state_at(o, 1.99)["id"], "prop.a")
        self.assertEqual((props_plan.state_at(o, 2.0)["id"], props_plan.state_at(o, 2.0)["x"]), ("prop.b", .4))

    def test_ids_lists_every_picture_a_shot_needs(self):
        props = ["prop.a", {"id": "prop.b", "swap": {"at": 1, "to": "prop.c"}}, "prop.a"]
        self.assertEqual(props_plan.ids(props), ["prop.a", "prop.b", "prop.c"])
        self.assertEqual(props_plan.ids(props, swaps=False), ["prop.a", "prop.b"])
        self.assertEqual((props_plan.plain(props), len(props_plan.objects(props))), (["prop.a", "prop.a"], 1))

    def test_first_moment_is_where_a_thumbnail_should_look(self):
        self.assertEqual(props_plan.first_moment(["prop.a", {"id": "prop.b", "path": [{"t": 7.45}, {"t": 9}]}], 1.3), 7.45)
        self.assertEqual(props_plan.first_moment(["prop.a"], 1.3), 1.3)


class Validation(unittest.TestCase):
    RESOLVE = staticmethod(lambda v: v if v in ("prop.girl", "prop.heart", "prop.broken_heart") else None)

    def clean(self, raw):
        rep = []
        return props_plan.clean_object(raw, self.RESOLVE, rep, "shot s01"), rep

    def test_a_good_object_is_kept_and_its_keyframes_are_ordered(self):
        out, rep = self.clean({"id": "prop.girl", "x": .72, "y": .8, "height": .26, "bob": .004, "shadow": True,
                               "visible": [7.45, 10.19], "path": [{"t": 10.19, "x": .9, "scale": .5}, {"t": 7.45, "x": .72}]})
        self.assertEqual(rep, [])
        self.assertEqual([k["t"] for k in out["path"]], [7.45, 10.19])
        self.assertEqual(out["visible"], [7.45, 10.19])

    def test_bad_values_are_dropped_with_a_note_never_guessed(self):
        out, rep = self.clean({"id": "prop.girl", "x": "left", "height": float("nan"), "shadow": "yes", "visible": [5, 1],
                               "swap": {"at": 2}, "path": [{"x": .5}, {"t": "soon"}, {"t": 1, "x": 9, "scale": -3}]})
        self.assertEqual(out["path"], [{"t": 1.0, "x": 1.5, "scale": .01}])     # numbers are limited; keyframes with no time are dropped
        for gone in ("x", "height", "shadow", "visible", "swap"):
            self.assertNotIn(gone, out)
        self.assertEqual(len(rep), 7)

    def test_an_unknown_prop_is_dropped(self):
        out, rep = self.clean({"id": "prop.dragon"})
        self.assertIsNone(out)
        self.assertIn("unknown prop", rep[0])

    def test_a_swap_target_must_be_a_known_prop(self):
        out, rep = self.clean({"id": "prop.heart", "swap": {"at": 9.35, "to": "prop.broken_heart"}})
        self.assertEqual(out["swap"], {"at": 9.35, "to": "prop.broken_heart"})
        out, rep = self.clean({"id": "prop.heart", "swap": {"at": 9.35, "to": "prop.dragon"}})
        self.assertNotIn("swap", out)

    def test_too_many_keyframes_are_cut(self):
        out, rep = self.clean({"id": "prop.girl", "path": [{"t": i} for i in range(props_plan.MAX_KEYFRAMES + 5)]})
        self.assertEqual(len(out["path"]), props_plan.MAX_KEYFRAMES)


class InThePlan(Drawn):
    SCRIPT = {"title": "t", "lines": [{"id": 1, "text": "a", "speaker": "chacha"}, {"id": 2, "text": "b", "speaker": "chacha"}]}

    def shots(self, props):
        return {"shots": [{"id": "s01", "line_ids": [1, 2], "location": "park", "time": "day", "weather": "clear", "cast_present": [],
                           "cast": [], "speaker": "chacha", "emotion": "neutral", "props": props}]}

    def test_the_schema_keeps_objects_and_plain_ids_side_by_side(self):
        rep = []
        out = schemas.normalize_shots({"shots": [{"line_ids": [1, 2], "location": "park", "props": [
            "prop.chair", {"id": "prop.bench", "x": .5, "y": .8, "path": [{"t": 1, "x": .1}, {"t": 2, "x": .9}]}, {"id": "dragon"}]}]},
            self.SCRIPT, rep)
        props = out["shots"]["shots"][0]["props"]
        self.assertEqual(props[0], "prop.chair")
        self.assertEqual((props[1]["id"], props[1]["path"][1]["x"]), ("prop.bench", .9))
        self.assertTrue(any("dragon" in r for r in rep))

    def test_plain_only_props_normalise_as_before(self):
        out = schemas.normalize_shots({"shots": [{"line_ids": [1, 2], "location": "park", "props": ["prop.chair", "prop.chair", "prop.cart"]}]},
                                      self.SCRIPT, [])
        self.assertEqual(out["shots"]["shots"][0]["props"], ["prop.chair", "prop.cart"])

    def test_the_engine_scene_carries_the_object_and_the_fingerprint_covers_the_swap_target(self):
        heart = {"id": "prop.red_box", "x": .5, "y": .7, "swap": {"at": 2.0, "to": "prop.blue_box"}}
        scene = pipeline.to_engine_scenes(self.SCRIPT, self.shots(["prop.chair", heart]))[0]
        self.assertEqual(scene["props"], ["prop.chair", heart])
        self.assertEqual(scene["prop_art"], prop_art.fingerprint(["prop.chair", "prop.red_box", "prop.blue_box"]))
        prop_art.save("prop.blue_box", BOX("purple"))                          # redrawing the swap target is a change of the picture
        self.assertNotEqual(scene["prop_art"], pipeline.to_engine_scenes(self.SCRIPT, self.shots(["prop.chair", heart]))[0]["prop_art"])

    def test_the_timeline_hands_objects_to_the_renderer(self):
        heart = {"id": "prop.red_box", "x": .5, "y": .7}
        tl = timeline.Timeline.build(["a", "b"], [(0, 1), (1, 2)], ["day"] * 2, [None] * 2, ["n"] * 2, [0] * 2, "day",
                                     timeline.props_for([{"props": ["prop.chair", heart]}, {"props": []}], ["a", "b"]))
        self.assertEqual(tl.at(.5).props, ("prop.chair", heart))

    def test_a_placed_prop_that_is_not_drawn_is_dropped_from_the_scene(self):
        scene = pipeline.to_engine_scenes(self.SCRIPT, self.shots([{"id": "prop.nothing_drawn", "x": .5, "y": .7}]))[0]
        self.assertNotIn("props", scene)

    def test_the_reviewer_reads_ids_out_of_objects(self):
        shots = self.shots(["prop.chair", {"id": "prop.bench", "x": .5, "y": .7, "swap": {"at": 1, "to": "prop.table"}}])
        out = reviewer.review(self.SCRIPT, shots, drawn={"location": {"park"}, "prop": {"prop.chair", "prop.bench"}})
        self.assertFalse([i for i in out["issues"] if i["code"] in ("unknown_prop", "duplicate_prop")])
        self.assertEqual(out["summary"]["undrawn_props"], ["prop.table"])      # the picture it swaps to must be drawn too


if __name__ == "__main__":
    unittest.main()
