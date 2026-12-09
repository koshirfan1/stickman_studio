"""Offline tests for the ElevenLabs voice integration. The network is always replaced by a fake."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from backend import api
from core import engine, tts_eleven


def make_mp3(seconds=1.2):
    """A real (silent-ish tone) mp3 so the engine can decode it like ElevenLabs audio."""
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.mp3")
        subprocess.run([engine.ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        f"sine=frequency=300:duration={seconds}", p], check=True)
        with open(p, "rb") as f:
            return f.read()


class FakeNet:
    """Records every request and answers like ElevenLabs would."""
    def __init__(self, mp3=b"ID3fake"):
        self.calls, self.mp3, self.error = [], mp3, None

    def __call__(self, method, url, headers, body=None, timeout=120):
        self.calls.append({"method": method, "url": url, "headers": headers, "body": body})
        if self.error:
            raise self.error
        if "/v1/text-to-speech/" in url:
            return 200, self.mp3
        if "/v2/voices" in url:
            if "next_page_token=" not in url:
                return 200, json.dumps({"voices": [{"voice_id": "VoiceB12345", "name": "Zed", "category": "cloned"},
                                                   {"voice_id": "VoiceA12345", "name": "Adam", "category": "premade"}],
                                        "has_more": True, "next_page_token": "tok 1"}).encode()
            return 200, json.dumps({"voices": [{"voice_id": "bad/../id", "name": "evil", "category": "premade"},
                                               {"voice_id": "VoiceC12345", "name": "Bella", "category": "premade"}],
                                    "has_more": False}).encode()
        if "/v1/models" in url:
            return 200, json.dumps([
                {"model_id": "eleven_v3", "name": "Eleven v3", "can_do_text_to_speech": True,
                 "languages": [{"language_id": "ur", "name": "Urdu"}, {"language_id": "en", "name": "English"}]},
                {"model_id": "eleven_multilingual_sts_v2", "name": "STS", "can_do_text_to_speech": False, "languages": []},
                {"model_id": "eleven_flash_v2_5", "name": "Flash", "languages": [{"language_id": "en", "name": "English"}]}]).encode()
        if "/v1/user/subscription" in url:
            return 200, json.dumps({"tier": "starter", "character_count": 1000, "character_limit": 30000,
                                    "next_character_count_reset_unix": 1800000000}).encode()
        raise AssertionError("unexpected url " + url)


class ElevenTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.net = FakeNet()
        self.patches = [patch.object(tts_eleven, "_request", self.net),
                        patch.object(tts_eleven, "CACHE_DIR", os.path.join(self.tmp.name, "cache")),
                        patch.object(tts_eleven, "_sleep", lambda s: None),
                        patch.object(api, "CFG_DIR", self.tmp.name),
                        patch.object(api, "CFG_FILE", os.path.join(self.tmp.name, "config.json"))]
        for p in self.patches:
            p.start()
        self.cfg = {"api_key": "sk_test_key", "model": "eleven_multilingual_v2"}

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()


class SpeechTests(ElevenTestBase):
    def test_per_speaker_routes_use_their_voice_and_model(self):
        self.net.mp3 = make_mp3(.5)
        cfg = {**self.cfg, "speaker_voices": {
            "chacha": {"voice_id": "VoiceA12345", "model": "eleven_v3"},
            "gulu": {"voice_id": "VoiceB12345", "model": "eleven_flash_v2_5"},
        }}
        with tempfile.TemporaryDirectory() as tmp:
            engine.tts_eleven_build(
                ["First speaker line.", "Second speaker line."],
                "VoiceA12345", 6, tmp, cfg,
                scenes=[{"speaker_id": "chacha"}, {"speaker_id": "gulu"}],
            )
        speech_calls = [c for c in self.net.calls if "/text-to-speech/" in c["url"]]
        self.assertEqual(len(speech_calls), 2)
        self.assertIn("/VoiceA12345?", speech_calls[0]["url"])
        self.assertIn("/VoiceB12345?", speech_calls[1]["url"])
        self.assertEqual(speech_calls[0]["body"]["model_id"], "eleven_v3")
        self.assertEqual(speech_calls[1]["body"]["model_id"], "eleven_flash_v2_5")

    def test_cache_status_counts_new_and_cached_characters(self):
        lines = [("VoiceA12345", "Hello there.", "eleven_v3")]
        first = tts_eleven.cache_status(self.cfg, lines)
        self.assertEqual((first["new_characters"], first["cached_characters"]), (12, 0))
        tts_eleven.synth_cached(self.cfg, "VoiceA12345", "Hello there.", "eleven_v3")
        second = tts_eleven.cache_status(self.cfg, lines)
        self.assertEqual((second["new_characters"], second["cached_characters"]), (0, 12))

    def test_request_has_key_voice_text_and_model(self):
        tts_eleven.synth(self.cfg, "VoiceA12345", "Hello there.")
        call = self.net.calls[0]
        self.assertTrue(call["url"].startswith("https://api.elevenlabs.io/v1/text-to-speech/VoiceA12345?output_format="))
        self.assertEqual(call["headers"]["xi-api-key"], "sk_test_key")
        self.assertEqual(call["body"], {"text": "Hello there.", "model_id": "eleven_multilingual_v2"})
        self.assertIn("user-agent", call["headers"])

    def test_same_sentence_is_billed_once(self):
        _, first = tts_eleven.synth_cached(self.cfg, "VoiceA12345", "Same text.")
        _, second = tts_eleven.synth_cached(self.cfg, "VoiceA12345", "Same text.")
        self.assertEqual((first, second), (False, True))
        self.assertEqual(len(self.net.calls), 1)
        tts_eleven.synth_cached(self.cfg, "VoiceA12345", "Other text.")
        tts_eleven.synth_cached(self.cfg, "VoiceB12345", "Same text.")  # another voice is a new request
        tts_eleven.synth_cached({**self.cfg, "model": "eleven_v3"}, "VoiceA12345", "Same text.")  # another model too
        self.assertEqual(len(self.net.calls), 4)

    def test_voice_id_cannot_escape_the_url(self):
        for bad in ("../x", "a/b", "voice id", "", "ab", "x" * 65, "ok?x=1"):
            with self.assertRaises(tts_eleven.ElevenError, msg=bad):
                tts_eleven.synth(self.cfg, bad, "Hi")
        self.assertEqual(self.net.calls, [])

    def test_missing_key_and_empty_text(self):
        with self.assertRaisesRegex(tts_eleven.ElevenError, "API key"):
            tts_eleven.synth({"api_key": " "}, "VoiceA12345", "Hi")
        with self.assertRaisesRegex(tts_eleven.ElevenError, "empty"):
            tts_eleven.synth(self.cfg, "VoiceA12345", "   ")

    def test_errors_are_explained(self):
        cases = [
            (402, {"detail": {"status": "payment_required", "code": "paid_plan_required", "message": "Free users cannot use library voices"}}, "paid ElevenLabs plan"),
            (401, {"detail": {"status": "quota_exceeded", "message": "You have 0 credits"}}, "credits are used up"),
            (401, {"detail": {"status": "invalid_api_key", "message": "Invalid API key"}}, "rejected the API key"),
            (404, {"detail": {"status": "voice_not_found", "message": "voice not found"}}, "not found"),
            (422, {"detail": [{"msg": "text too long"}]}, "text too long"),
        ]
        for code, payload, expect in cases:
            self.net.error = tts_eleven._http_error(code, json.dumps(payload).encode())
            with self.assertRaisesRegex(tts_eleven.ElevenError, expect):
                tts_eleven.synth(self.cfg, "VoiceA12345", "Hi")
        self.assertEqual(len(self.net.calls), len(cases))  # none of these are retried

    def test_busy_server_is_retried_then_succeeds(self):
        answers = [tts_eleven._http_error(429, b"{}"), tts_eleven._http_error(503, b"{}")]
        def flaky(method, url, headers, body=None, timeout=120):
            if answers:
                raise answers.pop(0)
            return 200, b"ID3ok"
        with patch.object(tts_eleven, "_request", flaky):
            self.assertEqual(tts_eleven.synth(self.cfg, "VoiceA12345", "Hi"), b"ID3ok")


class AccountTests(ElevenTestBase):
    def test_voices_are_paged_filtered_and_sorted(self):
        voices = tts_eleven.list_voices(self.cfg)
        self.assertEqual([v["name"] for v in voices], ["Adam", "Bella", "Zed"])  # premade first, bad id dropped
        self.assertIn("next_page_token=tok%201", self.net.calls[1]["url"])

    def test_models_keep_only_text_to_speech_and_flag_urdu(self):
        models = {m["id"]: m for m in tts_eleven.list_models(self.cfg)}
        self.assertEqual(set(models), {"eleven_v3", "eleven_flash_v2_5"})
        self.assertTrue(models["eleven_v3"]["urdu"])
        self.assertFalse(models["eleven_flash_v2_5"]["urdu"])

    def test_subscription(self):
        sub = tts_eleven.subscription(self.cfg)
        self.assertEqual((sub["tier"], sub["used"], sub["remaining"]), ("starter", 1000, 29000))


class ApiTests(ElevenTestBase):
    def setUp(self):
        super().setUp()
        self.client = api.app.test_client()

    def test_key_is_saved_masked_and_clearable(self):
        res = self.client.post("/config", json={"eleven_api_key": "sk_secret_ABCD", "eleven_model": "eleven_v3", "eleven_voice_id": "VoiceA12345"})
        view = res.get_json()
        self.assertTrue(view["has_eleven_api_key"])
        self.assertEqual(view["eleven_api_key_masked"], "••••ABCD")
        self.assertNotIn("sk_secret", json.dumps(view))
        self.assertEqual((view["eleven_model"], view["eleven_voice_id"]), ("eleven_v3", "VoiceA12345"))
        # a masked placeholder from the UI must not overwrite the real key
        self.client.post("/config", json={"eleven_api_key": "••••ABCD"})
        self.assertEqual(api.load_cfg()["eleven_api_key"], "sk_secret_ABCD")
        view = self.client.post("/config", json={"clear_eleven_api_key": True, "eleven_api_key": ""}).get_json()
        self.assertFalse(view["has_eleven_api_key"])

    def test_bad_ids_are_rejected(self):
        self.assertEqual(self.client.post("/config", json={"eleven_voice_id": "../x"}).status_code, 400)
        self.assertEqual(self.client.post("/config", json={"eleven_model": "a b"}).status_code, 400)

    def test_voices_models_and_test_routes(self):
        self.assertEqual(self.client.get("/eleven/voices").status_code, 400)  # no key yet
        self.client.post("/config", json={"eleven_api_key": "sk_secret_ABCD", "eleven_voice_id": "VoiceA12345"})
        data = self.client.get("/eleven/voices").get_json()
        self.assertEqual(len(data["voices"]), 3)
        self.assertEqual(data["default_voice_id"], "VoiceA12345")
        self.assertTrue(self.client.get("/eleven/models").get_json()["live"])
        test = self.client.post("/eleven/test", json={}).get_json()
        self.assertEqual((test["ok"], test["remaining"]), (True, 29000))

    def test_test_route_uses_typed_key_and_explains_failures(self):
        self.client.post("/eleven/test", json={"eleven_api_key": "sk_typed_key"})
        self.assertEqual(self.net.calls[-1]["headers"]["xi-api-key"], "sk_typed_key")
        self.net.error = tts_eleven._http_error(401, json.dumps({"detail": {"status": "quota_exceeded", "message": "no credits"}}).encode())
        res = self.client.post("/eleven/test", json={"eleven_api_key": "sk_typed_key"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("credits", res.get_json()["error"])

    def test_models_route_falls_back_to_a_built_in_list(self):
        data = self.client.get("/eleven/models").get_json()  # no key -> cannot ask ElevenLabs
        self.assertFalse(data["live"])
        self.assertIn("eleven_v3", [m["id"] for m in data["models"]])

    def test_generate_needs_key_and_valid_voice(self):
        body = {"scenes": [{"text": "Hello world.", "theme": "auto", "pose": "normal"}], "voice": "eleven:VoiceA12345", "out": os.path.join(self.tmp.name, "v.mp4")}
        res = self.client.post("/generate", json=body)
        self.assertEqual(res.status_code, 400)
        self.assertIn("ElevenLabs", res.get_json()["error"])
        self.client.post("/config", json={"eleven_api_key": "sk_secret_ABCD"})
        res = self.client.post("/generate", json={**body, "voice": "eleven:../x"})
        self.assertEqual(res.status_code, 400)


class RenderTests(ElevenTestBase):
    SCENES = [{"text": t, "theme": "auto", "pose": "normal"} for t in
              ("First sentence here.", "Second sentence here.", "Third one.", "And the last one.")]

    def render(self, duration, name="v.mp4"):
        self.net.mp3 = make_mp3(1.2)
        out = os.path.join(self.tmp.name, name)
        _, msg = engine.generate("", out, duration, None, "eleven:VoiceA12345", "auto", (240, 426), 10, captions=True,
                                 scenes=self.SCENES, tts_cfg=self.cfg)
        probe = subprocess.run([engine.ffmpeg_exe(), "-i", out], capture_output=True, text=True).stderr
        h, m, s = probe.split("Duration:")[1].split(",")[0].strip().split(":")
        return int(h) * 3600 + int(m) * 60 + float(s), msg

    def test_video_fits_length_without_speaking_again(self):
        length, msg = self.render(6)
        self.assertAlmostEqual(length, 6, delta=0.6)
        self.assertIn("sped up", msg)
        speech_calls = [c for c in self.net.calls if "/text-to-speech/" in c["url"]]
        self.assertEqual(len(speech_calls), 4)  # one per sentence, nothing more
        self.assertIn(f"{sum(len(s['text']) for s in self.SCENES)} new characters", msg)

    def test_second_render_is_free_even_with_another_length(self):
        self.render(6, "a.mp4")
        before = len(self.net.calls)
        length, msg = self.render(7, "b.mp4")
        self.assertEqual(len(self.net.calls), before)  # everything came from the cache
        self.assertIn("0 new characters", msg)
        self.assertAlmostEqual(length, 7, delta=0.7)

    def test_short_script_is_reported(self):
        _, msg = self.render(30)
        self.assertIn("too short", msg)

    def test_missing_key_reaches_the_user(self):
        with self.assertRaisesRegex(RuntimeError, "API key"):
            engine.generate("", os.path.join(self.tmp.name, "x.mp4"), 6, None, "eleven:VoiceA12345", "auto", (240, 426), 10,
                            scenes=self.SCENES, tts_cfg={})


if __name__ == "__main__":
    unittest.main()
