"""Reviewer agent: it knows what the renderer can draw, tells the person early and only offers fixes."""
import copy
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.agents import reviewer, schemas

DRAWN = {"cast": set(), "location": {"bazaar", "street", "park"}, "prop": {"prop.tree"}}


def plan(**shot):
    script = schemas.normalize_script({"lines": [{"text": "Salam", "speaker": "chacha"}]})
    base = {"line_ids": [1], "location": "street", "props": []}
    base.update(shot)
    return script, schemas.normalize_shots({"shots": [base]}, script)["shots"]     # the shots document: {"shots": [...]}


def codes(rep):
    return [i["code"] for i in rep["issues"]]


class DrawnChecks(unittest.TestCase):
    def test_a_painted_place_and_drawn_props_raise_nothing(self):
        script, shots = plan(location="park", props=["prop.tree"])
        rep = reviewer.review(script, shots, DRAWN)
        self.assertTrue(rep["ok"])
        self.assertNotIn("no_painter", codes(rep))
        self.assertNotIn("no_prop_art", codes(rep))

    def test_an_unpainted_place_is_a_warning_with_the_closest_painted_one(self):
        script, shots = plan(location="hospital")
        rep = reviewer.review(script, shots, DRAWN)
        self.assertTrue(rep["ok"])                                   # warning only: the video still renders
        row = next(i for i in rep["issues"] if i["code"] == "no_painter")
        self.assertEqual(row["level"], "warn")
        self.assertIn("bazaar", row["message"])
        self.assertEqual(rep["summary"]["unpainted_locations"], ["hospital"])
        if "fix" in row:                                             # only ever offered, never applied
            self.assertEqual((row["fix"]["action"], row["fix"]["from"]), ("use_location", "hospital"))
            self.assertIn(row["fix"]["to"], DRAWN["location"])
        self.assertEqual(shots["shots"][0]["location"], "hospital")

    def test_a_prop_without_a_drawing_is_reported_once_per_prop(self):
        script, shots = plan(props=["prop.tree", "prop.chair"])
        rep = reviewer.review(script, shots, DRAWN)
        rows = [i for i in rep["issues"] if i["code"] == "no_prop_art"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["fix"], {"action": "draw_prop", "prop": "prop.chair", "shots": ["s01"]})

    def test_unknown_cast_is_an_error_and_a_repeated_prop_a_warning(self):
        script, shots = plan()
        shots = copy.deepcopy(shots)
        shots["shots"][0]["cast_present"] = ["chacha", "nobody"]
        shots["shots"][0]["props"] = ["prop.tree", "prop.tree"]
        rep = reviewer.review(script, shots, DRAWN)
        self.assertFalse(rep["ok"])
        self.assertIn("unknown_cast", codes(rep))
        self.assertIn("duplicate_prop", codes(rep))

    def test_without_a_renderer_the_story_checks_still_run(self):
        script, shots = plan(location="hospital")
        with patch("core.assets.drawn.drawn", side_effect=RuntimeError("no renderer")):
            rep = reviewer.review(script, shots)
        self.assertTrue(rep["ok"])
        self.assertNotIn("no_painter", codes(rep))

    def test_every_issue_has_a_code(self):
        script, shots = plan(location="hospital", props=["prop.chair"])
        self.assertTrue(all(i["code"] for i in reviewer.review(script, shots, DRAWN)["issues"]))


class ReviewCache(unittest.TestCase):
    def test_drawing_a_prop_or_painting_a_place_re_runs_the_review(self):
        from core.agents import pipeline
        script, shots = plan(location="hospital", props=["prop.chair"])
        before = {"cast": set(), "location": {"bazaar"}, "prop": set()}
        after = {"cast": set(), "location": {"bazaar", "hospital"}, "prop": {"prop.chair"}}
        with patch("core.assets.drawn.drawn", return_value=before):
            a = pipeline._drawn_state(shots)
        with patch("core.assets.drawn.drawn", return_value=after):
            b = pipeline._drawn_state(shots)
        self.assertNotEqual(a, b)
        with patch("core.assets.drawn.drawn", return_value=dict(before, location={"bazaar", "park"})):
            self.assertEqual(pipeline._drawn_state(shots), a)     # an unrelated painter does not invalidate it


if __name__ == "__main__":
    unittest.main()
