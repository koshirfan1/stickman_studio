"""Director v2, step 2: silent acting (`talk`, project `mouth`) and shots with nobody in them (`cast: []`).
Older plans must come out exactly as before: only a false `talk` and an explicit empty `cast` are ever written."""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import numpy as np
from PIL import ImageChops

from backend import api
from core import engine, storybook, timeline as tl
from core.agents import pipeline, reviewer, schemas, vocab

SCRIPT = {"lines": [{"text": "Pehli baat.", "speaker": "chacha"}, {"text": "Doosri baat.", "speaker": "gulu"},
                    {"text": "Teesri baat.", "speaker": "gulu"}]}
TEXT = "Chacha: Pehli baat.\nGulu: Doosri baat.\nGulu: Teesri baat."


def diff(a, b):
    return float(np.asarray(ImageChops.difference(a, b)).mean())


def plan(shots):
    script = schemas.normalize_script(SCRIPT)
    repairs = []
    out = schemas.normalize_shots({"shots": shots}, script, repairs)["shots"]["shots"]
    return script, out, repairs


def one(**shot):
    base = {"line_ids": [1], "location": "park", "cast_present": ["chacha"], "props": []}
    return plan([dict(base, **shot)])


class Schema(unittest.TestCase):
    def test_old_plans_are_untouched(self):
        _, shots, _ = one()
        self.assertEqual(shots[0]["cast_present"], ["chacha"])
        self.assertNotIn("cast", shots[0])
        self.assertNotIn("talk", shots[0])                                   # nothing new is written unless it was asked for

    def test_an_empty_cast_means_nobody_and_survives_being_normalised_again(self):
        script, shots, _ = one(cast=[], cast_present=[])
        self.assertEqual((shots[0]["cast_present"], shots[0]["cast"]), ([], []))
        again = schemas.normalize_shots({"shots": shots}, script)["shots"]["shots"]      # what an edit / put_script does
        self.assertEqual((again[0]["cast_present"], again[0]["cast"]), ([], []))
        only_cast = plan([{"line_ids": [1], "location": "park", "cast": []}])[1]          # the field alone is enough
        self.assertEqual(only_cast[0]["cast_present"], [])

    def test_the_old_field_keeps_its_old_meaning(self):
        # the AI prompt says "the speaker is added automatically", so an empty cast_present must still add the speaker
        self.assertEqual(one(cast_present=[])[1][0]["cast_present"], ["chacha"])
        self.assertEqual(one(cast_present=None)[1][0]["cast_present"], ["chacha"])
        self.assertEqual(plan([{"line_ids": [1], "location": "park"}])[1][0]["cast_present"], ["chacha"])     # absent: default

    def test_a_non_empty_list_behaves_as_before_whatever_it_is_called(self):
        self.assertEqual(one(cast=["gulu"], cast_present=[])[1][0]["cast_present"], ["chacha", "gulu"])      # speaker still added
        script, shots, _ = one(cast=[], cast_present=[])
        edited = [dict(shots[0], cast_present=["gulu"])]                      # a person picks someone in the UI
        got = schemas.normalize_shots({"shots": edited}, script)["shots"]["shots"][0]
        self.assertEqual(got["cast_present"], ["chacha", "gulu"])             # the edit wins over the old empty `cast`
        self.assertNotIn("cast", got)

    def test_talk_is_a_real_boolean_or_it_is_ignored_with_a_note(self):
        self.assertIs(one(talk=False)[1][0]["talk"], False)
        self.assertIs(one(talk=True)[1][0]["talk"], True)
        self.assertIs(one(talk="no")[1][0]["talk"], False)
        shots, repairs = one(talk="maybe")[1], one(talk="maybe")[2]
        self.assertNotIn("talk", shots[0])
        self.assertTrue(any("'talk' must be true or false" in r for r in repairs))


class Scenes(unittest.TestCase):
    def scenes(self, shots, mouth="audio"):
        script = schemas.normalize_script(SCRIPT)
        doc = schemas.normalize_shots({"shots": shots}, script)["shots"]
        return pipeline.to_engine_scenes(script, doc, mouth)

    def test_an_old_plan_gives_the_same_scenes_as_before(self):
        sc = self.scenes([{"line_ids": [1, 2, 3], "location": "park", "cast_present": ["chacha"]}])
        self.assertTrue(all(set(s) == {"text", "theme", "pose", "speaker", "speaker_id", "location", "time", "weather"} for s in sc))

    def test_silent_acting_and_empty_cast_are_written_only_when_asked_for(self):
        sc = self.scenes([{"line_ids": [1], "location": "park", "cast": [], "cast_present": [], "talk": False},
                          {"line_ids": [2, 3], "location": "park", "cast_present": ["gulu"]}])
        self.assertEqual((sc[0]["cast_present"], sc[0]["talk"]), ([], False))
        self.assertNotIn("talk", sc[1])
        self.assertNotIn("cast_present", sc[1])

    def test_project_default_and_the_shots_own_choice(self):
        shots = [{"line_ids": [1], "location": "park"}, {"line_ids": [2], "location": "park", "talk": True},
                 {"line_ids": [3], "location": "park", "talk": False}]
        self.assertEqual([s.get("talk", True) for s in self.scenes(shots, "still")], [False, True, False])   # shot beats project
        self.assertEqual([s.get("talk", True) for s in self.scenes(shots, "audio")], [True, True, False])

    def test_the_plan_hash_follows_both_new_options(self):
        script = schemas.normalize_script(SCRIPT)
        doc = lambda **k: schemas.normalize_shots({"shots": [dict({"line_ids": [1, 2, 3], "location": "park"}, **k)]}, script)["shots"]
        base = pipeline.plan_hash(script, doc())
        self.assertEqual(base, pipeline.plan_hash(script, doc(), "audio"))
        self.assertNotEqual(base, pipeline.plan_hash(script, doc(), "still"))
        self.assertNotEqual(base, pipeline.plan_hash(script, doc(talk=False)))
        self.assertNotEqual(base, pipeline.plan_hash(script, doc(cast=[], cast_present=[])))


class Timeline(unittest.TestCase):
    def test_empty_cast_and_talk_reach_the_frame_loop(self):
        plan_ = [{"text": "a"}, {"text": "b", "cast_present": [], "talk": False}, {"text": "c", "cast_present": ["doctor"]}]
        sents = ["a", "b", "c"]
        self.assertEqual(tl.cast_for(plan_, sents), [None, (), ("doctor",)])      # () is "nobody", None is "the default three"
        self.assertEqual(tl.talk_for(plan_, sents), [True, False, True])
        t = tl.Timeline.build(sents, [(0, 1), (1, 2), (2, 3)], ["day"] * 3, [None] * 3, ["n"] * 3, [0, 0, 0], "day", None,
                              tl.cast_for(plan_, sents), tl.talk_for(plan_, sents))
        self.assertEqual([(t.at(x).cast_present, t.at(x).talk) for x in (.5, 1.5, 2.5)], [(None, True), ((), False), (("doctor",), True)])
        self.assertEqual(tl.talk_for(None, sents), [True, True, True])            # no plan: as always


class Pictures(unittest.TestCase):
    def setUp(self):
        self.R = engine.make_renderer(270, 480, "", "", False, {"look": "storybook"})

    def frame(self, talk=True, e=1.0, cast=None, speaker=0):
        return self.R.frame(40, 1.3, e, talk, "day", "", "n", 0, speaker, None, (), cast)

    def test_a_shot_with_nobody_is_just_the_place(self):
        with patch.object(self.R, "_layer_characters", lambda img, *a, **k: img):
            place_only = self.frame()
        self.assertEqual(diff(self.frame(cast=()), place_only), 0.0)               # same pixels: no character was drawn
        self.assertEqual(diff(self.frame(cast=(), speaker=1), place_only), 0.0)    # even when somebody is the speaker
        self.assertGreater(diff(self.frame(cast=None), place_only), 1)             # the default still draws the cast
        self.assertGreater(diff(self.frame(cast=("chacha",)), place_only), 1)

    def test_a_still_mouth_ignores_the_voice(self):
        loud, quiet = self.frame(talk=False, e=1.0, speaker=1), self.frame(talk=False, e=0.0, speaker=1)
        self.assertEqual(diff(loud, quiet), 0.0)                                   # the audio no longer moves the mouth
        self.assertGreater(diff(self.frame(talk=True, e=1.0, speaker=1), self.frame(talk=True, e=0.0, speaker=1)), 0)   # it did before

    def test_a_custom_character_also_keeps_its_mouth_still(self):
        doc = vocab.resolve("cast", "doctor")
        speaker = list(vocab.CAST).index(doc)
        a = self.frame(talk=False, e=1.0, cast=(doc,), speaker=speaker)
        b = self.frame(talk=False, e=0.0, cast=(doc,), speaker=speaker)
        self.assertEqual(diff(a, b), 0.0)
        self.assertGreater(diff(self.frame(talk=True, e=1.0, cast=(doc,), speaker=speaker), a), 0)

    def test_there_is_no_fake_none_character(self):
        self.assertNotIn("none", vocab.CAST)                                       # the old hack needed one; now cast=[] does it


class Reviewer(unittest.TestCase):
    def test_a_no_cast_shot_is_not_an_error(self):
        script, shots, _ = one(cast=[], cast_present=[], props=["prop.tree"])
        rep = reviewer.review(script, {"shots": shots}, size=(270, 480))
        self.assertEqual([i for i in rep["issues"] if i["level"] == "error"], [])
        self.assertFalse(any("speaker is not in the shot" in i["message"].lower() for i in rep["issues"]))

    def test_the_old_check_still_fires_for_a_normal_shot(self):
        script, shots, _ = one()
        shots[0]["cast_present"] = ["gulu"]                                        # the speaker (chacha) is missing, no `cast: []`
        rep = reviewer.review(script, {"shots": shots}, size=(270, 480))
        self.assertTrue(any("speaker is not in the shot" in i["message"].lower() for i in rep["issues"]))


class Project(unittest.TestCase):
    """The whole way: brief -> script -> shots -> edit -> silent render."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["STICKMAN_PROJECTS"] = os.path.join(self.tmp.name, "projects")
        self._cfg = api.CFG_FILE
        api.CFG_FILE = os.path.join(self.tmp.name, "config.json")
        self.c = api.app.test_client()
        self.pid = self.c.post("/v2/projects", json={"script": TEXT, "language": "Roman Urdu", "name": "Quiet"}).get_json()["id"]
        self.d = os.path.join(os.environ["STICKMAN_PROJECTS"], self.pid)
        self.assertEqual(self.c.post(f"/v2/projects/{self.pid}/run", json={"step": "shots"}).status_code, 200)

    def tearDown(self):
        api.CFG_FILE = self._cfg
        os.environ.pop("STICKMAN_PROJECTS", None)
        self.tmp.cleanup()

    def shots(self):
        return self.c.get(f"/v2/projects/{self.pid}").get_json()["shots"]["shots"]

    def test_brief_mouth_is_validated_and_saved(self):
        self.assertEqual(self.c.put(f"/v2/projects/{self.pid}/brief", json={"mouth": "loud"}).status_code, 400)
        r = self.c.put(f"/v2/projects/{self.pid}/brief", json={"mouth": "still"})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["brief"]["mouth"], "still")
        self.assertEqual(pipeline.project_mouth(self.d), "still")

    def test_a_no_cast_silent_shot_is_saved_edited_rendered_and_makes_the_render_stale_when_the_default_changes(self):
        edited = [dict(s) for s in self.shots()]
        edited[0].update(cast=[], cast_present=[], talk=False)
        r = self.c.put(f"/v2/projects/{self.pid}/shots", json={"shots": edited})
        self.assertEqual(r.status_code, 200, r.get_json())
        first = self.shots()[0]
        self.assertEqual((first["cast_present"], first["cast"], first["talk"]), ([], [], False))
        self.assertTrue(r.get_json()["review"]["ok"], r.get_json()["review"])

        out = os.path.join(self.tmp.name, "quiet.mp4")
        res = pipeline.render(self.d, out=out, voice="silent", size=(144, 256), fps=8, duration=6)
        self.assertEqual(res["status"], "done")
        self.assertTrue(os.path.getsize(out) > 0)
        self.assertFalse(self.c.get(f"/v2/projects/{self.pid}").get_json()["render"]["stale"])
        self.c.put(f"/v2/projects/{self.pid}/brief", json={"mouth": "still"})
        self.assertTrue(self.c.get(f"/v2/projects/{self.pid}").get_json()["render"]["stale"])     # the default changed the picture


if __name__ == "__main__":
    unittest.main()
