"""Layout checks of the Reviewer: the boxes come from the renderer's own numbers, so they are compared with real frames."""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
from PIL import Image

from core import layout, storybook as sb
from core.agents import pipeline, reviewer, schemas
from core.assets import prop_art
from core.project import format as pfmt

TALL, WIDE = (720, 1280), (1280, 720)
MAGENTA = (255, 0, 255)
LOOK = sb.scn.Look("bazaar", "day", "clear")
DRAWN = {"cast": set(), "location": {"bazaar", "street"}, "prop": set()}
LONG = " ".join(["salam dost aap kaise hain"] * 8)           # 40 words


def changed(img):
    """Bounding box of everything that is not the flat background colour."""
    a = np.asarray(img.convert("RGB")).astype(int)
    m = (np.abs(a - np.array(MAGENTA)).sum(axis=2) > 30)
    ys, xs = np.where(m)
    return (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1) if len(xs) else None


def plan(text="Salam", speaker="doctor", cast=("doctor", "gulu"), **shot):
    script = schemas.normalize_script({"lines": [{"text": text, "speaker": speaker}]})
    base = {"line_ids": [1], "location": "street", "cast_present": list(cast), "props": []}
    base.update(shot)
    return script, schemas.normalize_shots({"shots": [base]}, script)["shots"]


def codes(rep):
    return [i["code"] for i in rep["issues"]]


class MatchesTheRealPicture(unittest.TestCase):
    def test_a_character_box_starts_where_the_pixels_start(self):
        for size in (TALL, WIDE):
            R = layout._renderer(*size)
            for cid in ("doctor", "chacha", "school_girl"):
                img = Image.new("RGB", size, MAGENTA)
                R._layer_selected_characters(img, LOOK, 0, 0.0, False, "n", vocab_index(cid), [cid])
                real = changed(img)
                box = layout.character_boxes([cid], cid, size)[0]["box"]
                self.assertLessEqual(abs(box[0] - real[0]), 2, (size, cid))          # left and top are not touched by the shadow
                self.assertLessEqual(abs(box[1] - real[1]), 2, (size, cid))
                self.assertLessEqual(box[2], real[2] + 2)
                self.assertLessEqual(box[3], real[3] + 2)

    def test_the_caption_box_holds_the_drawn_text(self):
        for size in (TALL, WIDE):
            R = layout._renderer(*size)
            for text in ("Salam", "Aaj bazaar mein bohat bheed thi aur chacha ne chai pi", LONG):
                R.captions, R.title, R.sub = True, "", ""
                img = R.layer_text(Image.new("RGB", size, MAGENTA), text)
                real, cap = changed(img), layout.caption_box(text, size)
                x0, y0, x1, y1 = cap["box"]
                self.assertGreaterEqual(real[1], y0 - 12, (size, text[:10]))
                self.assertLessEqual(real[3], y1 + 12, (size, text[:10]))
                self.assertGreaterEqual(real[0], x0 - 14)
                self.assertLessEqual(real[2], x1 + 14)

    def test_a_prop_box_is_the_drawn_prop(self):
        spec = {"name": "chair", "size": "small", "shapes": [
            {"t": "rect", "x": 25, "y": 10, "w": 50, "h": 40, "c": "wood", "r": 3}, {"t": "rect", "x": 20, "y": 50, "w": 60, "h": 10, "c": "dark_wood"},
            {"t": "rect", "x": 24, "y": 60, "w": 8, "h": 40, "c": "dark_wood"}, {"t": "rect", "x": 68, "y": 60, "w": 8, "h": 40, "c": "dark_wood"}]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(prop_art, "ROOT", tmp):
            prop_art._cache.clear()
            prop_art.save("prop.chair", spec)
            prop_art.save("prop.tree", dict(spec, name="tree", size="large"))
            for size in (TALL, WIDE):
                R = layout._renderer(*size)
                R._props.clear()
                img = R.layer_props(Image.new("RGB", size, MAGENTA), LOOK, 0, ("prop.tree", "prop.chair"))
                real = changed(img)
                boxes = layout.prop_boxes(("prop.tree", "prop.chair"), size)
                self.assertEqual({b["id"] for b in boxes}, {"prop.tree", "prop.chair"})
                union = (min(b["box"][0] for b in boxes), min(b["box"][1] for b in boxes), max(b["box"][2] for b in boxes), max(b["box"][3] for b in boxes))
                self.assertLessEqual(abs(union[0] - real[0]), 2)                       # the shadow only adds below and to the sides
                self.assertLessEqual(abs(union[1] - real[1]), 2)
                self.assertLessEqual(union[3], real[3] + 2)
                R._props.clear()
            prop_art._cache.clear()
        self.assertEqual(layout.prop_boxes(["prop.has_no_drawing"], TALL), [])    # no drawing: nothing to measure


def vocab_index(cid):
    from core.agents import vocab
    return list(vocab.CAST).index(cid)


class Measuring(unittest.TestCase):
    def test_overlap_outside_and_covered(self):
        self.assertEqual(layout.overlap((0, 0, 10, 10), (5, 5, 20, 20)), 25)
        self.assertEqual(layout.overlap((0, 0, 10, 10), (10, 0, 20, 10)), 0)
        self.assertAlmostEqual(layout.outside_fraction((-50, 0, 50, 100), (200, 200)), .5)
        self.assertEqual(layout.outside_fraction((10, 10, 20, 20), (200, 200)), 0)
        self.assertAlmostEqual(layout.covered_fraction((0, 0, 100, 100), [(0, 0, 50, 100), (40, 0, 100, 100)], (200, 200)), 1.0, places=1)
        self.assertLess(layout.covered_fraction((0, 0, 100, 100), [(0, 0, 20, 20)], (200, 200)), .1)
        self.assertEqual(layout.covered_fraction((0, 0, 100, 100), [], (200, 200)), 0)

    def test_the_speaker_comes_first_and_at_most_three_are_drawn(self):
        self.assertEqual(layout.shot_cast(["gulu", "doctor", "khala", "chef"], "doctor"), ["doctor", "gulu", "khala"])
        self.assertEqual(layout.shot_cast([], "chef"), ["chef"])
        self.assertEqual(layout.shot_cast(["nobody", "gulu"], "gulu"), ["gulu"])
        self.assertIsNone(layout.caption_box("  ", TALL))


class ReviewerLayout(unittest.TestCase):
    def test_no_size_means_no_layout_checks(self):
        script, shots = plan(LONG)
        self.assertNotIn("caption_covers_face", codes(reviewer.review(script, shots, DRAWN)))

    def test_a_short_caption_is_fine_in_both_shapes(self):
        script, shots = plan("Salam dost")
        for size in (TALL, WIDE):
            rep = reviewer.review(script, shots, DRAWN, size=size)
            self.assertEqual([c for c in codes(rep) if c.startswith("caption") or c.startswith("character")], [], size)

    def test_a_long_caption_covers_the_face_in_a_tall_video(self):
        script, shots = plan(LONG)
        rep = reviewer.review(script, shots, DRAWN, size=TALL)
        row = next(i for i in rep["issues"] if i["code"] == "caption_covers_face")
        self.assertEqual((row["level"], row["where"]), ("warn", "s01"))
        self.assertIn("doctor", row["message"])
        self.assertEqual(row["fix"], {"action": "split_line", "line": 1})
        self.assertTrue(rep["ok"])                                                   # a warning: the video still renders

    def test_a_long_caption_runs_off_a_wide_video(self):
        script, shots = plan(LONG)
        self.assertNotIn("caption_off_screen", codes(reviewer.review(script, shots, DRAWN, size=WIDE)))   # 4 short lines still fit
        script, shots = plan(LONG + " " + LONG)
        rep = reviewer.review(script, shots, DRAWN, size=WIDE)
        self.assertIn("caption_off_screen", codes(rep))
        self.assertNotIn("caption_covers_face", codes(rep))                           # one clear message, not two

    def test_characters_on_top_of_each_other_or_outside_are_reported(self):
        script, shots = plan()
        boxes = [{"id": "doctor", "box": (100, 600, 400, 1100), "head": (100, 600, 400, 700)},
                 {"id": "gulu", "box": (150, 700, 380, 1100), "head": (150, 700, 380, 780)},
                 {"id": "khala", "box": (-300, 600, 100, 1100), "head": (-300, 600, 100, 700)}]
        with patch.object(layout, "character_boxes", lambda *a: boxes):
            rep = reviewer.review(script, shots, DRAWN, size=TALL)
        self.assertIn("characters_overlap", codes(rep))
        self.assertIn("character_off_screen", codes(rep))
        self.assertIn("khala is partly outside", " ".join(i["message"] for i in rep["issues"]))

    def test_a_prop_behind_the_cast_is_reported(self):
        script, shots = plan(props=["prop.tree"])
        chars = [{"id": "doctor", "box": (100, 500, 600, 1200), "head": (100, 500, 600, 700)}]
        with patch.object(layout, "character_boxes", lambda *a: chars), \
                patch.object(layout, "prop_boxes", lambda *a: [{"id": "prop.tree", "box": (200, 600, 500, 1000)}]):
            self.assertIn("prop_hidden", codes(reviewer.review(script, shots, DRAWN, size=TALL)))
        with patch.object(layout, "character_boxes", lambda *a: chars), \
                patch.object(layout, "prop_boxes", lambda *a: [{"id": "prop.tree", "box": (620, 600, 700, 1000)}]):
            self.assertNotIn("prop_hidden", codes(reviewer.review(script, shots, DRAWN, size=TALL)))

    def test_a_broken_layout_never_stops_the_review(self):
        script, shots = plan()
        with patch.object(layout, "character_boxes", side_effect=RuntimeError("boom")):
            rep = reviewer.review(script, shots, DRAWN, size=TALL)
        self.assertTrue(rep["ok"])

    def test_staying_too_long_in_one_place(self):
        def shots_of(n, change_at=None):
            script = schemas.normalize_script({"lines": [{"text": f"Line {i}", "speaker": "chacha"} for i in range(n)]})
            rows = [{"line_ids": [i + 1], "location": "street" if change_at is None or i < change_at else "park"} for i in range(n)]
            return script, schemas.normalize_shots({"shots": rows}, script)["shots"]
        self.assertIn("stuck_place", codes(reviewer.review(*shots_of(10), DRAWN)))
        self.assertNotIn("stuck_place", codes(reviewer.review(*shots_of(9), DRAWN)))
        self.assertNotIn("stuck_place", codes(reviewer.review(*shots_of(10, change_at=5), DRAWN)))


class PipelineUsesTheSize(unittest.TestCase):
    def test_the_review_depends_on_the_size_of_the_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            hashes = []
            for name, size in (("tall", TALL), ("wide", WIDE)):
                d = os.path.join(tmp, name)
                pfmt.init_project(d, script="Salam dost. Aap kaise hain?", size=size)
                pipeline.run_step(d, "script")
                pipeline.run_step(d, "shots")
                hashes.append(pipeline._inputs(d, "review")[1])
            self.assertNotEqual(*hashes)

    def test_run_step_passes_the_size_to_the_reviewer(self):
        seen = {}
        real = reviewer.review

        def spy(script, shots, drawn=None, size=None, cap_scale=1.0):
            seen["size"] = size
            return real(script, shots, drawn, size, cap_scale)
        with tempfile.TemporaryDirectory() as d, patch.object(reviewer, "review", spy):
            pfmt.init_project(d, script="Salam dost. Aap kaise hain?", size=WIDE)
            pipeline.run_step(d, "script")
            pipeline.run_step(d, "shots")
            pipeline.run_step(d, "review")
        self.assertEqual(list(seen["size"]), list(WIDE))


if __name__ == "__main__":
    unittest.main()
