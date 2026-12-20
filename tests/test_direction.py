"""Reference quality, step 8: the Director, the Reviewer and the pipeline know camera, faces, hands and light. Fake AI, no network."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import camera, direction, face, gesture, light
from core.agents import asset_builder, director_v2, offline, reviewer, schemas
from tests.test_comedy_style import DRAWN, SC, TM, shot
from tests.test_director_v2 import AskLog, TmpLibrary, plan_json

EXPR = [{"at": 2.6, "face": "angry"}]
LOOK = [shot([1], cast=["chacha"]),
        shot([2], cast=["chacha"], expression=EXPR, gesture=[{"at": 2.7, "pose": "point"}], light={"sources": [{"kind": "tv", "x": .7, "y": .4}], "dark": .4},
             camera={"shot": "close", "move": "slow_push"}),
        shot([3], cast=["chacha"])]


class Words(unittest.TestCase):
    def test_the_guide_is_built_from_the_code(self):
        g = direction.director_guide()
        for word in list(face.IDS) + list(gesture.POSES) + list(light.KINDS) + ["close", "slow_push", "START OF THE VIDEO", "tv_room"]:
            self.assertIn(word, g)
        self.assertIn(str(camera.CLOSE_SCALE), g)
        self.assertIn(str(light.DARK_MAX), g)

    def test_it_is_offered_for_comedy_or_expressive_faces_only(self):
        plain = director_v2.build_prompt(SC, TM)
        self.assertEqual(director_v2.build_prompt(SC, TM, style="Storytelling", expressive=False), plain)      # exactly as before
        self.assertNotIn("Picture rules", plain)
        self.assertIn("Picture rules", director_v2.build_prompt(SC, TM, expressive=True))
        self.assertIn("Picture rules", director_v2.build_prompt(SC, TM, style="comedy"))
        self.assertIn("Comedy rules", director_v2.build_prompt(SC, TM, style="comedy", expressive=True))
        self.assertNotIn("Comedy rules", director_v2.build_prompt(SC, TM, expressive=True))

    def test_the_offline_planner_never_writes_them(self):
        for sh in offline.plan(SC)["shots"]["shots"]:
            for k in direction.FIELDS:
                self.assertNotIn(k, sh)


class Plan(TmpLibrary):
    def run_plan(self, ai, **kw):
        return director_v2.plan({}, SC, TM, None, ask_fn=ai, builder=asset_builder.Builder(self.lib.name, None, drawn=set()), **kw)

    def test_expressive_keeps_the_directions(self):
        out = self.run_plan(AskLog(plan_json(LOOK)), expressive=True)
        s2 = out["shots"]["shots"][1]
        self.assertEqual(s2["expression"], EXPR)
        self.assertEqual(s2["gesture"], [{"at": 2.7, "pose": "point"}])
        self.assertEqual(s2["light"]["sources"][0]["kind"], "tv")
        self.assertEqual(s2["camera"]["shot"], "close")

    def test_comedy_keeps_them_too(self):
        out = self.run_plan(AskLog(plan_json(LOOK)), style="comedy")
        self.assertIn("expression", out["shots"]["shots"][1])

    def test_otherwise_they_are_taken_out_with_a_note_and_the_camera_stays(self):
        out = self.run_plan(AskLog(plan_json(LOOK)))
        s2 = out["shots"]["shots"][1]
        for k in direction.FIELDS:
            self.assertNotIn(k, s2)
        self.assertEqual(s2["camera"]["shot"], "close")
        self.assertTrue(any("face, hand or light" in r for r in out["repairs"]))

    def test_a_beat_outside_its_shot_gets_one_redraw_and_then_is_dropped(self):
        late = [shot([1]), shot([2], expression=[{"at": 2.6, "face": "sad"}, {"at": 9.0, "face": "angry"}]), shot([3])]
        ai = AskLog(plan_json(late), plan_json(LOOK))
        out = self.run_plan(ai, expressive=True)
        self.assertEqual(len(ai.prompts), 2)
        self.assertEqual(out["shots"]["shots"][1]["expression"], EXPR)
        stubborn = self.run_plan(AskLog(plan_json(late), plan_json(late)), expressive=True)
        self.assertEqual(stubborn["shots"]["shots"][1]["expression"], [{"at": 2.6, "face": "sad"}])


def review(shots, **kw):
    doc = schemas.normalize_shots({"shots": shots}, __import__("tests.test_director_v2", fromlist=["x"]).script("Pehli baat.", "Doosri baat.", "Teesri baat."), [])["shots"]
    return reviewer.review(SC, doc, dict(DRAWN, expressive={"chacha", "gulu", "khala"}), timing=TM, **kw)


def codes(rep):
    return [i["code"] for i in rep["issues"]]


class Review(unittest.TestCase):
    def test_a_good_plan_has_none_of_the_new_warnings(self):
        rep = review(LOOK)
        for c in ("beat_outside_shot", "too_many_beats", "static_character_beat", "close_without_speaker"):
            self.assertNotIn(c, codes(rep))

    def test_a_beat_outside_its_shot(self):
        rep = review([shot([1]), shot([2], expression=[{"at": 2.6, "face": "sad"}, {"at": 9, "face": "angry"}], gesture=[{"at": 0.5, "pose": "wave"}]), shot([3])])
        self.assertEqual(codes(rep).count("beat_outside_shot"), 2)
        self.assertTrue(rep["ok"])

    def test_too_many_beats(self):
        many = [{"at": 2.5 + k * .1, "face": "sad" if k % 2 else "angry"} for k in range(8)]
        self.assertIn("too_many_beats", codes(review([shot([1]), shot([2], expression=many), shot([3])])))

    def test_a_still_picture_cannot_change_face_or_hands(self):
        sc = SC
        for who, expect in (("chacha", False), ("doctor", True)):
            lines = [dict(l, speaker=who) if l["id"] == 2 else l for l in sc["lines"]]
            doc = schemas.normalize_shots({"shots": [shot([1]), shot([2], expression=EXPR), shot([3])]}, dict(sc, lines=lines), [])["shots"]
            rep = reviewer.review(dict(sc, lines=lines), doc, dict(DRAWN, expressive={"chacha", "gulu", "khala"}), timing=TM)
            self.assertEqual("static_character_beat" in codes(rep), expect, who)
            if expect:
                self.assertTrue(rep["ok"])                         # a warning, never an error

    def test_a_close_up_with_nobody_listed(self):
        sh = shot([2], camera={"shot": "close", "move": "none"})
        self.assertIn("close_without_speaker", codes(review([shot([1]), sh, shot([3])])))
        rep = review([shot([1]), dict(sh, cast=["chacha"]), shot([3])])
        self.assertNotIn("close_without_speaker", codes(rep))


class Pipeline(unittest.TestCase):
    def test_the_shots_step_hash_changes_with_the_faces_switch_only_when_on(self):
        import tempfile
        from core.agents import pipeline
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.join(tmp, "p")
            pipeline.init_project(d, script="Chacha: Salam.\nGulu: Kya haal?")
            pipeline.run_step(d, "script")
            base = pipeline._inputs(d, "shots")[1]
            brief = pipeline.read(d, "brief.json")
            for faces, same in (("natural", True), ("expressive", False)):
                pipeline._write(d, "brief.json", dict(brief, faces=faces))
                self.assertEqual(pipeline._inputs(d, "shots")[1] == base, same, faces)


if __name__ == "__main__":
    unittest.main()
