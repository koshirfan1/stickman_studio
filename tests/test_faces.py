"""Reference quality, step 3: expressive faces for the three code-drawn characters. Offline, deterministic."""
import hashlib
import os
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import engine, face, timeline
from core.agents import director_v2, pipeline, schemas, vocab
from core.storybook import CAST, StorybookRenderer, draw_char
from tests.test_director_v2 import script, timing_of


def md5(img):
    return hashlib.md5(img.tobytes()).hexdigest()


def pic(f, talk=True, e=0.7, i=10, who=0):
    return draw_char(CAST[who], .5, i, e, talk, "n", False, 0.0, **({"face": f} if f else {}))


class Presets(unittest.TestCase):
    def test_every_emotion_is_a_face_and_every_face_is_complete(self):
        for emo in vocab.EMOTIONS:
            self.assertIn(emo, face.FACES)
        for f, spec in face.FACES.items():
            self.assertIn(spec["rest"], face.MOUTHS, f)
            self.assertTrue(all(m in face.MOUTHS for m in spec["talk"]), f)
        self.assertEqual(set(face.MOUTHS), {"closed", "small", "wide", "oh", "teeth", "smile", "frown", "grin"})

    def test_every_face_renders_for_every_code_drawn_character_and_they_all_differ(self):
        for who in range(3):
            seen = {md5(pic(f, who=who)) for f in face.IDS}
            self.assertEqual(len(seen), len(face.IDS), who)
            silent = {md5(pic(f, talk=False, who=who)) for f in face.IDS}
            self.assertGreater(len(silent), 6)

    def test_same_face_same_frame_and_different_voice_levels_differ(self):
        self.assertEqual(md5(pic("happy")), md5(pic("happy")))
        self.assertNotEqual(md5(pic("happy", e=0.05)), md5(pic("happy", e=0.9)))

    def test_the_mouth_alternates_by_frame_while_talking(self):
        self.assertNotEqual(md5(pic("angry", e=.3, i=0)), md5(pic("angry", e=.3, i=3)))
        self.assertEqual(face.talk_shape(face.FACES["angry"], .3, 0), "teeth")
        self.assertEqual(face.talk_shape(face.FACES["angry"], .3, 3), "small")

    def test_no_face_is_the_picture_it_always_was(self):
        self.assertEqual(md5(pic(None)), md5(draw_char(CAST[0], .5, 10, .7, True, "n", False, 0.0)))
        self.assertNotEqual(md5(pic(None)), md5(pic("neutral")))

    def test_nothing_is_drawn_outside_the_picture(self):
        for f in face.IDS:
            im = pic(f)
            self.assertEqual(im.size, draw_char(CAST[0], .5, 10, .7, True, "n", False, 0.0).size)


class Beats(unittest.TestCase):
    def test_clean_keeps_good_beats_sorted_and_drops_bad_ones(self):
        rep = []
        got = face.clean([{"at": 7.5, "face": "angry"}, {"at": 7.0, "face": "HAPPY"}, {"at": 8, "face": "wobbly"}, {"face": "sad"},
                          {"at": "x", "face": "sad"}, "no", {"at": True, "face": "sad"}], rep, "s01")
        self.assertEqual(got, [{"at": 7.0, "face": "happy"}, {"at": 7.5, "face": "angry"}])
        self.assertEqual(len(rep), 5)
        self.assertEqual(face.clean(None), [])
        rep = []
        self.assertEqual(face.clean("angry", rep), [])
        self.assertTrue(rep)
        self.assertEqual(len(face.clean([{"at": k, "face": "sad"} for k in range(30)])), face.MAX_BEATS)

    def test_at_picks_the_latest_started_beat(self):
        beats = [{"at": 2.0, "face": "angry"}, {"at": 2.4, "face": "scared"}]
        self.assertEqual([face.at("happy", beats, t) for t in (1.0, 2.0, 2.3, 2.4, 9)], ["happy", "angry", "angry", "scared", "scared"])
        self.assertEqual(face.at("nonsense", (), 1), "neutral")


SCRIPT = script("Pehli baat.", "Doosri baat.")


def doc(**extra):
    rep = []
    d = schemas.normalize_shots({"shots": [{"line_ids": [1], "location": "park", "emotion": "angry", **extra}, {"line_ids": [2], "location": "park"}]}, SCRIPT, rep)
    return d["shots"], rep


class Plan(unittest.TestCase):
    def test_older_plans_are_untouched(self):
        d, _ = doc()
        self.assertNotIn("expression", d["shots"][0])
        self.assertTrue(all("face" not in s and "expression" not in s for s in pipeline.to_engine_scenes(SCRIPT, d)))
        self.assertEqual(pipeline.plan_hash(SCRIPT, d), pipeline.plan_hash(SCRIPT, d, faces=False))

    def test_the_brief_switch_gives_every_scene_its_shots_face(self):
        d, _ = doc()
        sc = pipeline.to_engine_scenes(SCRIPT, d, faces=True)
        self.assertEqual([s["face"] for s in sc], ["angry", "neutral"])
        self.assertNotEqual(pipeline.plan_hash(SCRIPT, d), pipeline.plan_hash(SCRIPT, d, faces=True))

    def test_beats_alone_switch_faces_on_for_that_project_and_survive_normalising_twice(self):
        d, rep = doc(expression=[{"at": 1.0, "face": "scared"}, {"at": 2, "face": "zzz"}])
        self.assertEqual(d["shots"][0]["expression"], [{"at": 1.0, "face": "scared"}])
        self.assertTrue(any("zzz" in r for r in rep))
        sc = pipeline.to_engine_scenes(SCRIPT, d)
        self.assertEqual(sc[0]["expression"], [{"at": 1.0, "face": "scared"}])
        self.assertEqual(schemas.normalize_shots(d, SCRIPT)["shots"]["shots"][0]["expression"], [{"at": 1.0, "face": "scared"}])

    def test_a_beat_outside_the_shot_is_dropped_by_clamp_and_reported_by_validate(self):
        tm = timing_of(SCRIPT, [(.4, 2.0), (2.5, 4.0)], 4.3)
        d, _ = doc(expression=[{"at": 1.0, "face": "scared"}, {"at": 3.0, "face": "sad"}])
        shots = d["shots"]
        self.assertTrue(director_v2.validate(shots, tm))
        notes = director_v2.clamp(shots, tm)
        self.assertEqual(shots[0]["expression"], [{"at": 1.0, "face": "scared"}])
        self.assertTrue(any("face change" in n for n in notes))
        self.assertEqual(director_v2.validate(shots, tm), [])


class Timeline(unittest.TestCase):
    def test_face_for_is_none_without_faces(self):
        self.assertIsNone(timeline.face_for([{"text": "a"}], ["a"]))
        got = timeline.face_for([{"text": "a", "face": "sad", "expression": [{"at": 1, "face": "happy"}]}, {"text": "b"}], ["a", "b"])
        self.assertEqual(got, [("sad", ({"at": 1, "face": "happy"},)), (None, ())])


class Render(unittest.TestCase):
    def hashes(self, scenes):
        seen, real = [], StorybookRenderer.frame
        def spy(self_, *a, **k):
            img = real(self_, *a, **k)
            seen.append(md5(img))
            return img
        out = os.path.join(tempfile.mkdtemp(), "f.mp4")
        with unittest.mock.patch.object(StorybookRenderer, "frame", spy):
            engine.generate("", out, duration=4, voice="silent", size=(144, 256), fps=10, scenes=scenes, style={"look": "storybook"})
        return seen

    BASE = [{"text": "Pehli baat.", "shot": "s01"}, {"text": "Doosri baat.", "shot": "s02"}]

    def test_no_face_key_renders_as_before_and_faces_change_the_picture_repeatably(self):
        a = self.hashes(self.BASE)
        self.assertEqual(a, self.hashes([dict(s) for s in self.BASE]))
        on = [dict(self.BASE[0], face="angry", expression=[{"at": 1.0, "face": "scared"}]), dict(self.BASE[1], face="happy")]
        b, c = self.hashes(on), self.hashes(on)
        self.assertEqual(b, c)
        self.assertEqual(len(a), len(b))
        self.assertNotEqual(a, b)

    def test_a_beat_changes_only_the_frames_after_it(self):
        base = [dict(self.BASE[0], face="angry"), dict(self.BASE[1], face="angry")]
        beat = [dict(base[0], expression=[{"at": 1.5, "face": "scared"}]), base[1]]
        a, b = self.hashes(base), self.hashes(beat)
        diff = [k for k in range(len(a)) if a[k] != b[k]]
        self.assertTrue(diff)
        self.assertGreaterEqual(min(diff), 14)          # 1.5 s at 10 fps; nothing before it changes


if __name__ == "__main__":
    unittest.main()
