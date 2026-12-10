"""VoiceCaster agent: cast-sheet checks and per-line delivery. Offline: ElevenLabs is faked."""
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from backend import api, studio
from core import character_profiles as cp, engine, tts_eleven
from core.agents import schemas, voice_caster as vc
from tests.test_eleven import ElevenTestBase, make_mp3

VOICES = [
    {"id": "VoiceAdam1", "name": "Adam", "category": "premade", "gender": "male", "age": "middle_aged", "use_case": "narrative_story"},
    {"id": "VoiceJosh1", "name": "Josh", "category": "premade", "gender": "male", "age": "young", "use_case": "characters_animation"},
    {"id": "VoiceBell1", "name": "Bella", "category": "premade", "gender": "female", "age": "middle_aged", "use_case": "conversational"},
]


def prof(cid, gender="neutral", voice="", story=False, **kw):
    return {"id": cid, "gender": gender, "voice_id": voice, "storyteller": story, **kw}


def story(emotion="angry", speaker_line2="gulu"):
    script = schemas.normalize_script({"lines": [{"text": "Yeh kya hai!", "speaker": "chacha"},
                                                 {"text": "Maaf kijiye.", "speaker": speaker_line2}]})
    shots = schemas.normalize_shots({"shots": [{"line_ids": [1], "speaker": "chacha", "emotion": emotion},
                                               {"line_ids": [2], "speaker": speaker_line2, "emotion": "shy"}]}, script)["shots"]
    return script, shots


class Delivery(unittest.TestCase):
    def test_neutral_sends_nothing_and_other_feelings_move_the_right_way(self):
        self.assertEqual(vc.line_delivery("neutral"), {})
        angry, sad = vc.line_delivery("angry"), vc.line_delivery("sad")
        self.assertGreater(angry["speed"], 1.0)
        self.assertLess(sad["speed"], 1.0)
        self.assertLess(angry["stability"], .5)            # angrier = more varied
        self.assertGreater(sad["stability"], .5)

    def test_strength_scales_and_off_means_nothing(self):
        full, light = vc.line_delivery("angry", strength=1), vc.line_delivery("angry", strength=.5)
        self.assertLess(abs(light["style"]), abs(full["style"]))
        self.assertEqual(vc.line_delivery("angry", strength=0), {})
        self.assertEqual([vc.strength_of(x) for x in ("off", "light", "full", "nonsense", None, .3)], [0, .5, 1, 0, 0, .3])

    def test_the_characters_own_settings_are_the_starting_point_and_limits_hold(self):
        out = vc.line_delivery("angry", {"stability": .9, "style": .8, "speed": 1.15})
        self.assertEqual((out["style"], out["speed"]), (1.0, 1.2))      # style max 1, speed max 1.2
        self.assertEqual(vc.line_delivery("neutral", {"stability": .3}), {"stability": .3})
        self.assertGreaterEqual(vc.line_delivery("sad", {"speed": .72})["speed"], .7)

    def test_one_entry_per_line_and_only_the_speaker_of_the_shot_feels_it(self):
        script, shots = story()
        plan = vc.plan_delivery(script, shots, [prof("chacha"), prof("gulu")], 1.0)
        self.assertEqual([e["line_id"] for e in plan], [1, 2])
        self.assertEqual((plan[0]["emotion"], plan[1]["emotion"]), ("angry", "shy"))
        script, shots = story(speaker_line2="khala")
        shots["shots"][1]["speaker"] = "chacha"                          # shot is about chacha, but khala speaks
        plan = vc.plan_delivery(script, shots, [], 1.0)
        self.assertEqual((plan[1]["emotion"], plan[1]["settings"]), ("neutral", {}))


class Report(unittest.TestCase):
    def script(self, text="Salam"):
        return {"lines": [{"id": 1, "speaker": "chacha", "text": text}, {"id": 2, "speaker": "gulu", "text": "Haan"},
                          {"id": 3, "speaker": "khala", "text": "Theek"}]}

    def codes(self, rep):
        return sorted(i["code"] for i in rep["issues"])

    def test_a_good_cast_has_no_issues(self):
        ps = [prof("chacha", "male", "VoiceAdam1", True), prof("gulu", "male", "VoiceJosh1"), prof("khala", "female", "VoiceBell1")]
        rep = vc.cast_report(self.script(), ps, VOICES, "eleven_v3")
        self.assertEqual((rep["ok"], rep["issues"]), (True, []))
        self.assertEqual([r["voice_name"] for r in rep["speakers"]], ["Adam", "Josh", "Bella"])

    def test_missing_wrong_gender_shared_and_not_narrative(self):
        ps = [prof("chacha", "male", "VoiceBell1", True), prof("gulu", "male", "VoiceBell1"), prof("khala", "female")]
        rep = vc.cast_report(self.script(), ps, VOICES)
        self.assertEqual(self.codes(rep), ["gender_mismatch", "gender_mismatch", "no_voice", "not_narrative", "shared_voice"])

    def test_without_the_voice_list_only_the_cheap_checks_run(self):
        ps = [prof("chacha", "male", "VoiceBell1"), prof("gulu"), prof("khala")]
        self.assertEqual(self.codes(vc.cast_report(self.script(), ps, None)), ["no_voice", "no_voice"])

    def test_urdu_script_on_a_model_without_urdu_is_flagged_but_roman_urdu_is_not(self):
        ps = [prof("chacha", "male", "VoiceAdam1"), prof("gulu", "male", "VoiceJosh1"), prof("khala", "female", "VoiceBell1")]
        self.assertIn("model_urdu", self.codes(vc.cast_report(self.script("سلام"), ps, VOICES, "eleven_multilingual_v2")))
        self.assertNotIn("model_urdu", self.codes(vc.cast_report(self.script("سلام"), ps, VOICES, "eleven_v3")))
        self.assertNotIn("model_urdu", self.codes(vc.cast_report(self.script("Salam"), ps, VOICES, "eleven_multilingual_v2")))


class Speaking(ElevenTestBase):
    def test_each_lines_delivery_reaches_elevenlabs_and_neutral_lines_send_none(self):
        self.net.mp3 = make_mp3(.5)
        cfg = {**self.cfg, "line_settings": [{"speed": 1.08, "style": .4}, {}]}
        with tempfile.TemporaryDirectory() as tmp:
            engine.tts_eleven_build(["Yeh kya hai!", "Theek hai."], "VoiceA12345", 6, tmp, cfg,
                                    scenes=[{"speaker_id": "chacha"}, {"speaker_id": "gulu"}])
        calls = [c for c in self.net.calls if "/text-to-speech/" in c["url"]]
        self.assertEqual(calls[0]["body"]["voice_settings"], {"speed": 1.08, "style": .4})
        self.assertNotIn("voice_settings", calls[1]["body"])

    def test_the_same_line_with_another_feeling_is_a_different_clip(self):
        a = tts_eleven._cache_name("m", "VoiceA12345", "Yeh kya hai!", {"speed": 1.08})
        b = tts_eleven._cache_name("m", "VoiceA12345", "Yeh kya hai!", {"speed": .9})
        self.assertNotEqual(a, b)

    def test_audition_can_use_a_feeling_and_says_what_it_sent(self):
        self.net.mp3 = make_mp3(.5)
        api.save_cfg({"eleven_api_key": "sk_test_key"})
        r = api.app.test_client().post("/eleven/audition", json={
            "voice_id": "VoiceA12345", "text": "Main is kahani mein apni awaaz sun raha hoon.", "emotion": "angry"})
        self.assertEqual(r.status_code, 200, r.get_json())
        sent = [c for c in self.net.calls if "/text-to-speech/" in c["url"]][0]["body"]["voice_settings"]
        self.assertEqual(r.get_json()["settings"], sent)
        self.assertGreater(sent["speed"], 1.0)


class Routes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        os.environ["STICKMAN_PROJECTS"] = os.path.join(d, "projects")
        self._cfg = api.CFG_FILE
        api.CFG_FILE = os.path.join(d, "config.json")
        self.patches = [patch.object(cp, "PROFILE_DIR", d), patch.object(cp, "PROFILE_FILE", os.path.join(d, "profiles.json")),
                        patch.object(tts_eleven, "list_voices", lambda cfg, errors=None: VOICES)]
        for p in self.patches:
            p.start()
        self.c = api.app.test_client()
        api.save_cfg({"eleven_api_key": "sk_test_cast"})
        script = "Chacha: Yeh kya hai!\nGulu: Maaf kijiye.\nKhala: Theek hai."
        self.pid = self.c.post("/v2/projects", json={"script": script, "language": "Roman Urdu", "name": "t"}).get_json()["id"]
        self.c.post(f"/v2/projects/{self.pid}/run", json={"step": "shots"})

    def tearDown(self):
        for p in self.patches:
            p.stop()
        api.CFG_FILE = self._cfg
        os.environ.pop("STICKMAN_PROJECTS", None)
        self.tmp.cleanup()

    def render(self, **body):
        with patch.object(studio.pipeline, "render", return_value={"status": "done", "output": "x.mp4", "message": "ok"}) as render:
            r = self.c.post(f"/v2/projects/{self.pid}/render", json={"voice": "eleven:auto", **body})
            self.assertEqual(r.status_code, 200, r.get_json())
            for _ in range(100):
                if self.c.get(f"/status/{r.get_json()['job_id']}").get_json()["status"] != "processing":
                    break
                time.sleep(.1)
        return render.call_args.kwargs["tts_cfg"]

    def test_delivery_is_off_unless_asked_for(self):
        self.assertNotIn("line_settings", self.render())
        self.assertNotIn("line_settings", self.render(delivery="off"))

    def test_delivery_adds_one_settings_entry_per_line(self):
        cfg = self.render(delivery="full")
        self.assertEqual(len(cfg["line_settings"]), 3)
        self.assertTrue(all(isinstance(x, dict) for x in cfg["line_settings"]))

    def test_cast_route_reports_and_previews_delivery_without_spending_anything(self):
        calls = []
        with patch.object(tts_eleven, "_request", lambda *a, **k: calls.append(a) or (200, b"")):
            r = self.c.get(f"/v2/projects/{self.pid}/voice-cast?delivery=light").get_json()
        self.assertTrue(r["voices_checked"])
        self.assertEqual(sorted({i["code"] for i in r["issues"]}), ["no_voice"])
        self.assertEqual(len(r["delivery"]), 3)
        self.assertEqual([c for c in calls if "text-to-speech" in str(c)], [])


if __name__ == "__main__":
    unittest.main()
