"""Reference quality, step 2: the `slide` transition and the comedy cut rhythm. Offline, deterministic."""
import hashlib
import os
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import comedy, engine, timeline
from core.agents import director_v2, pipeline, reviewer, schemas
from core.storybook import StorybookRenderer
from tests.test_comedy_style import DRAWN, SC, TM, shot
from tests.test_director_v2 import script, timing_of


def tl(slide_second=True):
    segs = [timeline.Segment(0.5, 2.0, "A", "n", 0, "day", "L1"),
            timeline.Segment(2.5, 4.0, "B", "n", 1, "day", "L2", slide=slide_second)]
    return timeline.Timeline(segs)


class Timing(unittest.TestCase):
    def test_slide_window_is_the_first_quarter_second_of_the_new_shot(self):
        t = tl()
        self.assertIsNone(t.slide_at(2.0))
        self.assertIsNone(t.slide_at(2.44))
        old, x = t.slide_at(2.46)
        self.assertEqual((old.look, old.speaker), ("L1", 0))        # the old shot, not the new one
        self.assertTrue(0 < x < 0.1)
        self.assertGreater(t.slide_at(2.6)[1], x)
        self.assertIsNone(t.slide_at(2.71))
        self.assertIsNone(t.slide_at(3.5))

    def test_same_second_same_answer_and_no_slide_means_none(self):
        t = tl()
        self.assertEqual(t.slide_at(2.55)[1], t.slide_at(2.55)[1])
        self.assertIsNone(tl(False).slide_at(2.55))
        self.assertEqual(t.at(3.0).text, "B")                  # the normal lookup is unchanged

    def test_slide_for(self):
        plan = [{"text": "a"}, {"text": "b", "transition": "slide"}]
        self.assertEqual(timeline.slide_for(plan, ["a", "b"]), [False, True])
        self.assertEqual(timeline.slide_for(None, ["a", "b"]), [False, False])


class Plan(unittest.TestCase):
    SCRIPT = script("a.", "b.", "c.")

    def doc(self, trans):
        shots = [{"line_ids": [1], "location": "park"}, {"line_ids": [2, 3], "location": "market", "transition_in": trans}]
        return schemas.normalize_shots({"shots": shots}, self.SCRIPT)["shots"]

    def test_only_a_slide_shot_first_line_is_marked(self):
        sc = pipeline.to_engine_scenes(self.SCRIPT, self.doc("slide"))
        self.assertEqual(["transition" in s for s in sc], [False, True, False])
        for t in ("cut", "fade"):
            self.assertTrue(all("transition" not in s for s in pipeline.to_engine_scenes(self.SCRIPT, self.doc(t))))

    def test_a_slide_changes_the_hash_nothing_else_does(self):
        self.assertNotEqual(pipeline.plan_hash(self.SCRIPT, self.doc("slide")), pipeline.plan_hash(self.SCRIPT, self.doc("cut")))

    def test_slide_without_a_change_of_place_becomes_cut(self):
        shots = [{"line_ids": [1], "location": "park"}, {"line_ids": [2, 3], "location": "park", "transition_in": "slide"}]
        doc = schemas.normalize_shots({"shots": shots}, self.SCRIPT)["shots"]
        self.assertTrue(all("transition" not in s for s in pipeline.to_engine_scenes(self.SCRIPT, doc)))


class Words(unittest.TestCase):
    def test_pacing_words_only_for_comedy(self):
        on, off = (director_v2.build_prompt(SC, TM, style=s) for s in ("comedy", "Storytelling"))
        self.assertIn("2 to 6 seconds", on)
        self.assertIn("hard cuts", on)
        self.assertNotIn("2 to 6 seconds", off)
        self.assertNotIn("2 to 6 seconds", director_v2.build_prompt(SC, TM))

    def test_a_long_comedy_shot_gets_a_warning_not_an_error(self):
        sc = script("Ek lambi baat.", "Doosri.")
        tm = timing_of(sc, [(.4, 11.0), (11.5, 13.0)], 13.3)
        doc = schemas.normalize_shots({"shots": [shot([1]), shot([2])]}, sc)["shots"]
        rep = reviewer.review(sc, doc, DRAWN, timing=tm, style="comedy")
        row = [i for i in rep["issues"] if i["code"] == "comedy_long_shot"]
        self.assertEqual([r["where"] for r in row], ["s01"])
        self.assertEqual(row[0]["level"], "warn")
        self.assertTrue(rep["ok"])
        rep2 = reviewer.review(sc, doc, DRAWN, timing=tm, style="Storytelling")
        self.assertNotIn("comedy_long_shot", [i["code"] for i in rep2["issues"]])


class Render(unittest.TestCase):
    def hashes(self, scenes):
        seen, real = [], StorybookRenderer.frame
        def spy(self_, *a, **k):
            img = real(self_, *a, **k)
            seen.append(hashlib.md5(img.tobytes()).hexdigest())
            return img
        out = os.path.join(tempfile.mkdtemp(), "s.mp4")
        with unittest.mock.patch.object(StorybookRenderer, "frame", spy):
            engine.generate("", out, duration=4, voice="silent", size=(144, 256), fps=10, scenes=scenes, style={"look": "storybook"})
        return seen, out

    BASE = [{"text": "Pehli baat.", "location": "park", "time": "day", "weather": "clear"},
            {"text": "Doosri baat.", "location": "market", "time": "day", "weather": "clear"}]

    def test_slide_changes_only_the_transition_frames_and_is_repeatable(self):
        slid = [self.BASE[0], dict(self.BASE[1], transition="slide")]
        a, _ = self.hashes(self.BASE)
        b, out = self.hashes(slid)
        c, _ = self.hashes(slid)
        self.assertEqual(b, c)
        self.assertTrue(os.path.getsize(out) > 0)
        extra = len(b) - len(a)                     # the slide frames ask the renderer twice (old shot, new shot): 0.25 s at 10 fps = 2 or 3 frames
        self.assertIn(extra, (2, 3))
        self.assertEqual(a[:10], b[:10])            # before the second shot: untouched
        self.assertEqual(a[-10:], b[-10:])          # after the slide: untouched

    def test_a_plan_without_slide_renders_as_before(self):
        a, _ = self.hashes(self.BASE)
        b, _ = self.hashes([dict(s) for s in self.BASE])
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
