"""Male voices for men, female voices for women, a narrative voice for the storyteller. Offline: no network."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from backend import api, studio
from core import character_profiles as cp, tts_eleven, voice_casting

VOICES = [
    {"id": "VoiceAdam1", "name": "Adam", "category": "premade", "gender": "male", "age": "middle_aged", "use_case": "narrative_story"},
    {"id": "VoiceJosh1", "name": "Josh", "category": "premade", "gender": "male", "age": "young", "use_case": "characters_animation"},
    {"id": "VoiceBell1", "name": "Bella", "category": "premade", "gender": "female", "age": "middle_aged", "use_case": "conversational"},
    {"id": "VoiceRach1", "name": "Rachel", "category": "premade", "gender": "female", "age": "young", "use_case": "characters_animation"},
    {"id": "VoiceNone1", "name": "Mystery", "category": "premade", "gender": "", "age": "", "use_case": ""},
]


def prof(cid, gender, age="adult", story=False, voice="", locked=False):
    return {"id": cid, "gender": gender, "age_group": age, "storyteller": story, "voice_id": voice, "locked": locked}


class Traits(unittest.TestCase):
    def test_library_characters_get_the_right_gender(self):
        with tempfile.TemporaryDirectory() as d, patch.object(cp, "PROFILE_FILE", os.path.join(d, "p.json")):
            rows = {r["id"]: r for r in cp.load_profiles()}
        self.assertEqual(rows["chacha"]["gender"], "male")
        self.assertTrue(rows["chacha"]["storyteller"])
        self.assertEqual((rows["khala"]["gender"], rows["gulu"]["gender"]), ("female", "male"))
        self.assertEqual(rows["school_girl"]["gender"], "female")
        self.assertEqual(rows["grandmother"]["age_group"], "elderly")
        self.assertEqual(rows["doctor"]["gender"], "neutral")      # never guessed

    def test_person_can_override_and_bad_values_are_refused(self):
        with tempfile.TemporaryDirectory() as d, patch.object(cp, "PROFILE_DIR", d), patch.object(cp, "PROFILE_FILE", os.path.join(d, "p.json")):
            row = cp.save_profile("doctor", {"gender": "female", "storyteller": True})
            self.assertEqual((row["gender"], row["storyteller"]), ("female", True))
            with self.assertRaises(ValueError):
                cp.save_profile("doctor", {"gender": "robot"})


class Suggest(unittest.TestCase):
    def test_men_get_male_women_get_female_and_nobody_shares(self):
        got = {c["id"]: c for c in voice_casting.suggest(
            [prof("chacha", "male", "older", True), prof("gulu", "male", "child"), prof("khala", "female", "older")], VOICES)}
        genders = {v["id"]: v["gender"] for v in VOICES}
        self.assertEqual(genders[got["chacha"]["voice_id"]], "male")
        self.assertEqual(genders[got["gulu"]["voice_id"]], "male")
        self.assertEqual(genders[got["khala"]["voice_id"]], "female")
        self.assertEqual(len({c["voice_id"] for c in got.values()}), 3)

    def test_storyteller_gets_the_narrative_voice(self):
        got = voice_casting.suggest([prof("chacha", "male", "older", True), prof("gulu", "male", "child")], VOICES)
        self.assertEqual({c["id"]: c["voice_id"] for c in got}["chacha"], "VoiceAdam1")

    def test_locked_and_already_chosen_voices_are_kept(self):
        got = {c["id"]: c for c in voice_casting.suggest(
            [prof("a", "female", voice="VoiceAdam1", locked=True), prof("b", "female", voice="VoiceJosh1"), prof("c", "female")], VOICES)}
        self.assertFalse(got["a"]["changed"]); self.assertFalse(got["b"]["changed"])
        self.assertEqual(got["c"]["voice_id"] in ("VoiceBell1", "VoiceRach1"), True)
        over = {c["id"]: c for c in voice_casting.suggest(
            [prof("a", "female", voice="VoiceAdam1", locked=True), prof("b", "female", voice="VoiceJosh1")], VOICES, overwrite=True)}
        self.assertFalse(over["a"]["changed"])       # locked is never touched
        self.assertTrue(over["b"]["changed"])

    def test_a_wrong_gender_voice_is_last_resort_only(self):
        only_male = [v for v in VOICES if v["gender"] == "male"]
        got = voice_casting.suggest([prof("khala", "female")], only_male)
        self.assertIn("male voice for a female", got[0]["reason"])

    def test_same_input_same_cast(self):
        ps = [prof("x", "male"), prof("y", "female"), prof("z", "male")]
        self.assertEqual(voice_casting.suggest(ps, VOICES), voice_casting.suggest(ps, list(reversed(VOICES))))


class Settings(unittest.TestCase):
    def test_only_changed_settings_are_sent_and_speed_is_limited(self):
        self.assertEqual(tts_eleven.voice_settings(0.5, 0.0, 1.0), {})
        self.assertEqual(tts_eleven.voice_settings(0.3, 0.4, 5), {"stability": 0.3, "style": 0.4, "speed": 1.2})

    def test_cache_is_unchanged_without_settings_and_separate_with_them(self):
        base = tts_eleven._cache_name("m", "VoiceAdam1", "hello")
        import hashlib
        self.assertEqual(base, hashlib.sha256("\x1f".join([tts_eleven.OUTPUT_FORMAT, "m", "VoiceAdam1", "hello"]).encode()).hexdigest() + ".mp3")
        self.assertNotEqual(base, tts_eleven._cache_name("m", "VoiceAdam1", "hello", {"speed": 0.9}))

    def test_settings_reach_elevenlabs_in_the_request(self):
        calls = []
        def fake(method, url, headers, body=None, timeout=120):
            calls.append(body); return 200, b"ID3x"
        with patch.object(tts_eleven, "_request", fake):
            tts_eleven.synth({"api_key": "k" * 20}, "VoiceAdam1", "salam", "eleven_v3", {"speed": 0.9})
            tts_eleven.synth({"api_key": "k" * 20}, "VoiceAdam1", "salam", "eleven_v3")
        self.assertEqual(calls[0]["voice_settings"], {"speed": 0.9})
        self.assertNotIn("voice_settings", calls[1])

    def test_voice_list_keeps_gender_labels(self):
        raw = json.dumps({"voices": [{"voice_id": "VoiceAdam1", "name": "Adam", "category": "premade",
                                      "labels": {"gender": "Male", "age": "middle_aged", "use_case": "narrative_story"}}]}).encode()
        with patch.object(tts_eleven, "_request", lambda *a, **k: (200, raw)):
            v = tts_eleven.list_voices({"api_key": "k" * 20})[0]
        self.assertEqual((v["gender"], v["age"], v["use_case"]), ("male", "middle_aged", "narrative_story"))


class RenderCasts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        os.environ["STICKMAN_PROJECTS"] = os.path.join(d, "projects")
        self._cfg = api.CFG_FILE
        api.CFG_FILE = os.path.join(d, "config.json")
        self.patches = [patch.object(cp, "PROFILE_DIR", d), patch.object(cp, "PROFILE_FILE", os.path.join(d, "profiles.json")),
                        patch.object(tts_eleven, "list_voices", lambda cfg, errors=None: VOICES)]
        for p in self.patches: p.start()
        self.c = api.app.test_client()
        api.save_cfg({"eleven_api_key": "sk_test_cast"})

    def tearDown(self):
        for p in self.patches: p.stop()
        api.CFG_FILE = self._cfg
        os.environ.pop("STICKMAN_PROJECTS", None)
        self.tmp.cleanup()

    def project(self):
        script = "Chacha: Assalam o alaikum! Aaj hum bazaar jayenge.\nGulu: Kya hum aam bhi layenge?\nKhala: Haan beta, zaroor."
        p = self.c.post("/v2/projects", json={"script": script, "language": "Roman Urdu", "name": "t"}).get_json()
        self.c.post(f"/v2/projects/{p['id']}/run", json={"step": "shots"})
        return p["id"]

    def test_auto_assign_endpoint_saves_by_gender(self):
        r = self.c.post("/characters/auto-assign", json={"speakers": ["chacha", "gulu", "khala"]}).get_json()
        by = {c["id"]: c for c in r["characters"]}
        g = {v["id"]: v["gender"] for v in VOICES}
        self.assertEqual(g[by["khala"]["voice_id"]], "female")
        self.assertEqual(g[by["chacha"]["voice_id"]], "male")
        self.assertEqual(by["chacha"]["voice_id"], "VoiceAdam1")           # the storyteller
        # and it is remembered
        self.assertEqual({c["id"]: c["voice_id"] for c in self.c.get("/characters").get_json()["characters"]}["khala"], by["khala"]["voice_id"])

    def test_render_with_eleven_auto_casts_every_character_once(self):
        pid = self.project()
        with patch.object(studio.pipeline, "render", return_value={"status": "done", "output": "x.mp4", "message": "ok"}) as render:
            r = self.c.post(f"/v2/projects/{pid}/render", json={"voice": "eleven:auto"})
            self.assertEqual(r.status_code, 200, r.get_json())
            for _ in range(100):
                if self.c.get(f"/status/{r.get_json()['job_id']}").get_json()["status"] != "processing": break
                time.sleep(.1)
        routes = render.call_args.kwargs["tts_cfg"]["speaker_voices"]
        self.assertEqual(set(routes), {"chacha", "gulu", "khala"})
        self.assertEqual(len({v["voice_id"] for v in routes.values()}), 3)
        g = {v["id"]: v["gender"] for v in VOICES}
        self.assertEqual(g[routes["khala"]["voice_id"]], "female")

    def test_estimate_counts_credits_and_unassigned_characters(self):
        pid = self.project()
        with patch.object(tts_eleven, "subscriptions", lambda cfg: [{"ok": True, "limit": 100000, "remaining": 50, "used": 99950}]):
            e = self.c.post(f"/v2/projects/{pid}/voice-estimate", json={"voice": "eleven:auto"}).get_json()
        self.assertEqual(sorted(e["unassigned_speakers"]), ["chacha", "gulu", "khala"])
        self.assertGreater(e["estimated_credits"], 50)
        self.assertFalse(e["enough_credits"])


if __name__ == "__main__":
    unittest.main()
