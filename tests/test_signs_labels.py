"""Comedy mode, step 3: text gags. The "sign" prop (words on a board) and the `label` effect (words that pop up). Offline."""
import os
import sys
import tempfile
import unittest
import unittest.mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import engine, fx, layout, props_plan, sign_art
from core.agents import pipeline, reviewer, schemas
from core.storybook import StorybookRenderer

SCRIPT = schemas.normalize_script({"lines": [{"text": "Pehli baat.", "speaker": "chacha"}, {"text": "Doosri baat.", "speaker": "chacha"}]})
DRAWN = {"cast": set(), "location": {"park", "street"}, "prop": set()}


def shots(**extra):
    rep = []
    doc = schemas.normalize_shots({"shots": [{"line_ids": [1, 2], "location": "park", **extra}]}, SCRIPT, rep)
    return doc["shots"], rep


def sign(**kw):
    return dict({"id": "prop.sign", "text": "SALE", "x": .7, "y": .55, "height": .2}, **kw)


def frame(R, props=(), now=1.0, fx_=None, text=""):
    kw = {"fx": fx_} if fx_ else {}
    return np.asarray(R.frame(10, now, 0.5, True, "day", text, "n", 0, 0, None, tuple(props), ["chacha"], **kw))


class Sign(unittest.TestCase):
    def test_a_sign_keeps_its_words_and_every_prop_object_feature(self):
        o = sign(path=[{"t": 1, "x": .2}, {"t": 2, "x": .8}], bob=.01, shadow=False, visible=[0.5, 3])
        doc, rep = shots(props=[dict(o, text="  SALE   today ")])
        got = doc["shots"][0]["props"][0]
        self.assertEqual((got["id"], got["text"]), ("prop.sign", "SALE today"))
        self.assertEqual((got["bob"], got["shadow"], got["visible"], len(got["path"])), (.01, False, [0.5, 3.0], 2))
        self.assertEqual(rep, [])
        self.assertEqual(schemas.normalize_shots(doc, SCRIPT)["shots"]["shots"][0]["props"][0], got)       # stable when normalised again
        self.assertEqual(shots(props=[{"id": "sign", "text": "SALE"}])[0]["shots"][0]["props"][0]["id"], "prop.sign")   # the short name works

    def test_bad_signs_are_dropped_with_a_note(self):
        doc, rep = shots(props=[sign(text="x" * 25), {"id": "prop.sign"}, sign(text="   "), sign(text=5), sign(text="x" * 24)])
        self.assertEqual([p["text"] for p in doc["shots"][0]["props"]], ["x" * 24])
        self.assertEqual(len([r for r in rep if "sign needs" in r]), 4, rep)

    def test_text_on_other_props_is_ignored(self):
        doc, _ = shots(props=[{"id": "prop.tree", "text": "hi", "x": .3}])
        self.assertNotIn("text", doc["shots"][0]["props"][0])

    def test_a_sign_needs_no_drawing_and_raises_no_review_warning(self):
        doc, _ = shots(props=[sign()])
        self.assertEqual(props_plan.ids(doc["shots"][0]["props"]), [])
        rep = reviewer.review(SCRIPT, doc, DRAWN)
        self.assertNotIn("unknown_prop", [i["code"] for i in rep["issues"]])
        self.assertNotIn("no_prop_art", [i["code"] for i in rep["issues"]])
        sc = pipeline.to_engine_scenes(SCRIPT, doc)
        self.assertEqual(sc[0]["props"][0]["text"], "SALE")                      # it reaches the engine although it has no library art
        other, _ = shots(props=[sign(text="WET FLOOR")])
        self.assertNotEqual(pipeline.plan_hash(SCRIPT, doc), pipeline.plan_hash(SCRIPT, other))

    def test_the_sign_is_drawn_with_its_words_and_moves_and_hides_like_any_prop(self):
        R = StorybookRenderer(180, 320, "", "", True, {"look": "storybook"}, 1.0)
        none = frame(R)
        with_sign = frame(R, [sign()])
        self.assertFalse(np.array_equal(none, with_sign))
        self.assertFalse(np.array_equal(with_sign, frame(R, [sign(text="WET FLOOR")])))        # other words, other picture
        walk = sign(path=[{"t": 0, "x": .2}, {"t": 2, "x": .8}])
        self.assertFalse(np.array_equal(frame(R, [walk], 0.2), frame(R, [walk], 1.8)))
        self.assertTrue(np.array_equal(frame(R, [sign(visible=[5, 6])]), none))                # not on screen yet
        a = layout.placed_prop_boxes([sign()], 1.0, (180, 320))
        self.assertEqual(len(a), 1)
        self.assertTrue(0 <= a[0]["box"][0] < a[0]["box"][2] <= 180)

    def test_a_long_sign_still_fits_the_picture(self):
        pic = sign_art.image("A" * 24, 120, max_width_px=180)
        self.assertLessEqual(pic.width, 180)
        self.assertIsNone(sign_art.image("", 100))


class Label(unittest.TestCase):
    def test_a_label_is_validated(self):
        rep = []
        got = fx.clean([{"type": "label", "text": " SALE! ", "at": 1, "dur": 2, "pos": "top"}, {"type": "label", "text": "hi", "at": 2},
                        {"type": "label", "at": 1}, {"type": "label", "text": "x" * 25, "at": 1}, {"type": "label", "text": "a", "at": 1, "dur": 99},
                        {"type": "label", "text": "a", "at": 1, "pos": "left"}], rep)
        self.assertEqual(got, [{"type": "label", "at": 1.0, "text": "SALE!", "pos": "top", "dur": 2.0},
                               {"type": "label", "at": 2.0, "text": "hi"}, {"type": "label", "at": 1.0, "text": "a"}])
        self.assertEqual(len(rep), 4, rep)

    def test_it_shows_only_between_its_start_and_end(self):
        f = [{"type": "label", "text": "BOOM", "at": 1.0, "dur": 0.5}]
        self.assertIsNone(fx.at_time(f, 0.9))
        self.assertEqual(fx.at_time(f, 1.2)["labels"][0]["text"], "BOOM")
        self.assertIsNone(fx.at_time(f, 1.51))

    def test_the_label_is_on_the_picture_and_the_caption_stays_where_it_was(self):
        R = StorybookRenderer(288, 512, "", "", True, {"look": "storybook"}, 1.0)
        tf = {"scale": 1.0, "dx": 0.0, "dy": 0.0, "labels": [{"text": "BOOM", "age": 0.5, "pos": "top"}]}
        a, b = frame(R, text="Hello there"), frame(R, fx_=tf, text="Hello there")
        self.assertFalse(np.array_equal(a, b))
        x0, y0, x1, y1 = fx.label_box("BOOM", (288, 512), "top")
        outside = np.ones(a.shape[:2], bool); outside[max(0, y0 - 2):y1 + 2, max(0, x0 - 2):x1 + 2] = False
        self.assertTrue(np.array_equal(a[outside], b[outside]))                                   # only the label's box changed

    def test_auto_never_picks_a_place_that_covers_a_head(self):
        size = (360, 640)
        for cast in (["chacha"], ["chacha", "gulu"], ["chacha", "gulu", "khala"]):
            heads = [c["head"] for c in layout.character_boxes(cast, "chacha", size)]
            where = fx.place_label("WAIT WHAT", size, "auto", heads)
            box = fx.label_box("WAIT WHAT", size, where)
            self.assertTrue(all(layout.overlap(box, h) == 0 for h in heads), (cast, where, box, heads))
        self.assertEqual(fx.place_label("X", size, "bottom", []), "bottom")                       # an explicit place is kept

    def test_the_reviewer_warns_when_a_chosen_place_covers_a_face(self):
        size = (360, 640)
        head = layout.character_boxes(["chacha"], "chacha", size)[0]["head"]
        bad = next((p for p in fx.LABEL_Y if layout.overlap(fx.label_box("HELLO", size, p), head) > 0), None)
        self.assertIsNotNone(bad, "the test needs one place that covers the head")
        warn = lambda pos: [i["code"] for i in reviewer.review(SCRIPT, shots(fx=[{"type": "label", "text": "HELLO", "at": 1, "pos": pos}])[0],
                                                                DRAWN, size=size)["issues"]]
        self.assertIn("label_covers_face", warn(bad))
        self.assertNotIn("label_covers_face", warn("auto"))

    def test_the_render_shows_the_label_for_its_frames_only_and_twice_the_same(self):
        def hashes(scenes):
            seen, real = [], StorybookRenderer.frame
            def spy(self_, *a, **k):
                img = real(self_, *a, **k); seen.append(np.asarray(img).tobytes()); return img
            with unittest.mock.patch.object(StorybookRenderer, "frame", spy):
                engine.generate("", os.path.join(tempfile.mkdtemp(), "o.mp4"), duration=4, voice="silent", size=(144, 256), fps=10,
                                scenes=scenes, style={"look": "storybook"})
            return seen
        base = [{"text": "Pehli baat.", "shot": "s01"}, {"text": "Doosri baat.", "shot": "s02"}]
        lab = [dict(base[0], fx=[{"type": "label", "text": "SALE!", "at": 1.0, "dur": 0.5}]), base[1]]
        a, b, c = hashes(base), hashes(lab), hashes(lab)
        self.assertEqual(b, c)
        diff = [k for k in range(len(a)) if a[k] != b[k]]
        self.assertEqual((min(diff), max(diff)), (10, 15), diff)


if __name__ == "__main__":
    unittest.main()
