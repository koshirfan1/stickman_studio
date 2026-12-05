"""Offline tests: several ElevenLabs API keys, automatic switching, per-key credit check."""
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from backend import api
from core import engine, tts_eleven
from tests.test_eleven import make_mp3

A, B, C = "sk_aaaa_1111", "sk_bbbb_2222", "sk_cccc_3333"


def err(code, status="", message=""):
    return tts_eleven._http_error(code, json.dumps({"detail": {"status": status, "message": message}}).encode())


QUOTA = err(401, "quota_exceeded", "no credits")
BAD_KEY = err(401, "invalid_api_key", "Invalid API key")
NO_VOICE = err(404, "voice_not_found", "voice not found")


class KeyedNet:
    """Fake ElevenLabs where every key can have its own behaviour: answers[(key, kind)] is bytes/dict or an error."""
    def __init__(self):
        self.calls, self.answers, self.mp3 = [], {}, b"ID3fake"

    def set(self, key, kind, value):
        self.answers[(key, kind)] = value

    def kind(self, url):
        for part, kind in (("/text-to-speech/", "speech"), ("/v2/voices", "voices"), ("/v1/models", "models"), ("/v1/user/subscription", "sub")):
            if part in url:
                return kind
        raise AssertionError(url)

    def __call__(self, method, url, headers, body=None, timeout=120):
        key, kind = headers["xi-api-key"], self.kind(url)
        self.calls.append((key, kind))
        value = self.answers.get((key, kind))
        if isinstance(value, Exception):
            raise value
        if kind == "speech":
            return 200, value or self.mp3
        if value is None:
            value = {"voices": [{"voice_id": "VoiceA12345", "name": "Adam", "category": "premade"}], "has_more": False} if kind == "voices" \
                else [{"model_id": "eleven_v3", "name": "v3", "languages": [{"name": "Urdu"}]}] if kind == "models" \
                else {"tier": "starter", "character_count": 1000, "character_limit": 10000}
        return 200, json.dumps(value).encode()

    def speech_keys(self):
        return [k for k, kind in self.calls if kind == "speech"]


class KeysBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.net = KeyedNet()
        self.sleeps = []
        self.patches = [patch.object(tts_eleven, "_request", self.net),
                        patch.object(tts_eleven, "CACHE_DIR", os.path.join(self.tmp.name, "cache")),
                        patch.object(tts_eleven, "_sleep", self.sleeps.append),
                        patch.object(tts_eleven, "_last_ok", 0),
                        patch.object(api, "CFG_DIR", self.tmp.name),
                        patch.object(api, "CFG_FILE", os.path.join(self.tmp.name, "config.json"))]
        for p in self.patches:
            p.start()
        tts_eleven.pop_notes()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def cfg(self, *keys):
        return {"api_key": "\n".join(keys), "model": "eleven_multilingual_v2"}

    def speak(self, *keys, text="Hello there."):
        return tts_eleven.synth(self.cfg(*keys), "VoiceA12345", text)


class SwitchingTests(KeysBase):
    def test_keys_can_be_separated_by_commas_spaces_and_lines(self):
        self.assertEqual(tts_eleven.get_keys({"api_key": f"{A}, {B}\n{C} {A}"}), [A, B, C])
        with self.assertRaisesRegex(tts_eleven.ElevenError, "No ElevenLabs API key"):
            tts_eleven.get_keys({"api_key": " ,\n "})

    def test_empty_key_hands_over_to_the_next_one_and_remembers_it(self):
        self.net.set(A, "speech", QUOTA)
        self.speak(A, B)
        self.assertEqual(self.net.speech_keys(), [A, B])
        self.speak(A, B, text="Another one.")
        self.assertEqual(self.net.speech_keys(), [A, B, B])  # starts with the key that worked last
        notes = tts_eleven.pop_notes()
        self.assertEqual(len(notes), 1)
        self.assertIn("\u2022\u2022\u2022\u20221111", notes[0])
        self.assertIn("\u2022\u2022\u2022\u20222222", notes[0])
        self.assertNotIn("aaaa", notes[0])  # keys are never printed in full
        self.assertEqual(tts_eleven.pop_notes(), [])

    def test_wraps_around_to_the_first_key(self):
        self.speak(A, B)                       # A works, so A is remembered
        self.net.set(A, "speech", QUOTA)
        self.net.set(B, "speech", QUOTA)
        with self.assertRaises(tts_eleven.ElevenError):
            self.speak(A, B, text="x y z")
        self.net.set(A, "speech", None)        # A got new credits (monthly reset)
        self.net.answers.pop((A, "speech"))
        self.speak(A, B, text="after reset")
        self.assertEqual(self.net.speech_keys()[-1], A)

    def test_voice_that_lives_in_another_account_is_found(self):
        self.net.set(A, "speech", NO_VOICE)
        self.speak(A, B)
        self.assertEqual(self.net.speech_keys(), [A, B])

    def test_paid_only_voice_tries_the_next_key(self):
        self.net.set(A, "speech", err(402, "payment_required", "paid_plan_required"))
        self.speak(A, B)
        self.assertEqual(self.net.speech_keys(), [A, B])

    def test_rate_limit_switches_at_once_instead_of_waiting(self):
        self.net.set(A, "speech", err(429, "too_many_concurrent_requests", "slow down"))
        self.speak(A, B)
        self.assertEqual(self.net.speech_keys(), [A, B])
        self.assertEqual(self.sleeps, [])

    def test_problems_that_every_key_would_have_are_not_passed_around(self):
        self.net.set(A, "speech", err(422, "", "text too long"))
        with self.assertRaisesRegex(tts_eleven.ElevenError, "text too long"):
            self.speak(A, B)
        self.assertEqual(self.net.speech_keys(), [A])
        self.net.set(A, "speech", err(503, "", "busy"))
        self.net.calls.clear()
        with self.assertRaises(tts_eleven.ElevenError):
            self.speak(A, B, text="second text")
        self.assertEqual(set(self.net.speech_keys()), {A})  # retried on A, B never asked

    def test_when_every_key_fails_each_reason_is_listed(self):
        self.net.set(A, "speech", QUOTA)
        self.net.set(B, "speech", BAD_KEY)
        with self.assertRaises(tts_eleven.ElevenError) as ctx:
            self.speak(A, B)
        text = str(ctx.exception)
        self.assertIn("All 2 ElevenLabs keys failed", text)
        self.assertIn("\u2022\u2022\u2022\u20221111: Your ElevenLabs credits are used up", text)
        self.assertIn("\u2022\u2022\u2022\u20222222: ElevenLabs rejected the API key", text)
        self.assertNotIn("sk_", text)

    def test_single_key_keeps_the_plain_message(self):
        self.net.set(A, "speech", QUOTA)
        with self.assertRaises(tts_eleven.ElevenError) as ctx:
            self.speak(A)
        self.assertTrue(str(ctx.exception).startswith("Your ElevenLabs credits are used up"))

    def test_cached_sentences_need_no_key_at_all(self):
        self.speak(A, B)
        tts_eleven.synth_cached(self.cfg(A, B), "VoiceA12345", "Cached one.")
        before = len(self.net.calls)
        path, cached = tts_eleven.synth_cached(self.cfg(A, B), "VoiceA12345", "Cached one.")
        self.assertTrue(cached)
        self.assertEqual(len(self.net.calls), before)


class AccountTests(KeysBase):
    def test_voices_of_all_keys_are_merged(self):
        self.net.set(A, "voices", {"voices": [{"voice_id": "VoiceA12345", "name": "Adam", "category": "premade"}], "has_more": False})
        self.net.set(B, "voices", {"voices": [{"voice_id": "VoiceA12345", "name": "Adam", "category": "premade"},
                                              {"voice_id": "OwnVoice9999", "name": "My clone", "category": "cloned"}], "has_more": False})
        voices = tts_eleven.list_voices(self.cfg(A, B))
        self.assertEqual([v["name"] for v in voices], ["Adam", "My clone"])  # Adam only once

    def test_a_broken_key_is_reported_but_does_not_hide_the_others(self):
        self.net.set(A, "voices", BAD_KEY)
        warnings = []
        voices = tts_eleven.list_voices(self.cfg(A, B), warnings)
        self.assertEqual(len(voices), 1)
        self.assertEqual(len(warnings), 1)
        self.assertIn("\u2022\u2022\u2022\u20221111", warnings[0])

    def test_voice_list_fails_only_when_every_key_fails(self):
        self.net.set(A, "voices", BAD_KEY)
        self.net.set(B, "voices", BAD_KEY)
        with self.assertRaisesRegex(tts_eleven.ElevenError, "All 2"):
            tts_eleven.list_voices(self.cfg(A, B))
        with self.assertRaisesRegex(tts_eleven.ElevenError, "rejected the API key"):
            tts_eleven.list_voices(self.cfg(A))

    def test_credits_are_shown_for_every_key(self):
        self.net.set(B, "sub", {"tier": "creator", "character_count": 100000, "character_limit": 110000})
        self.net.set(C, "sub", BAD_KEY)
        self.net.set(C, "voices", BAD_KEY)
        rows = tts_eleven.subscriptions(self.cfg(A, B, C))
        self.assertEqual([r["ok"] for r in rows], [True, True, False])
        self.assertEqual(rows[0]["remaining"], 9000)
        self.assertEqual(rows[1]["remaining"], 10000)
        self.assertIn("rejected", rows[2]["error"])
        self.assertEqual(rows[2]["key"], "\u2022\u2022\u2022\u20223333")

    def test_key_that_cannot_read_credits_still_counts_as_working(self):
        self.net.set(A, "sub", err(401, "missing_permissions", "no user_read"))
        rows = tts_eleven.subscriptions(self.cfg(A))
        self.assertTrue(rows[0]["ok"])
        self.assertIn("cannot read", rows[0]["note"])
        self.net.set(A, "sub", QUOTA)  # an empty key reports its balance as an error here: not working
        self.assertFalse(tts_eleven.subscriptions(self.cfg(A))[0]["ok"])


class ApiTests(KeysBase):
    def setUp(self):
        super().setUp()
        self.client = api.app.test_client()

    def keys(self):
        return api.safe_cfg_view(api.load_cfg())

    def test_keys_are_added_one_by_one_without_duplicates(self):
        self.client.post("/config", json={"eleven_api_key": A})
        self.client.post("/config", json={"eleven_api_key": f"{B}, {A}"})
        view = self.keys()
        self.assertEqual(view["eleven_key_count"], 2)
        self.assertEqual(view["eleven_keys_masked"], ["\u2022\u2022\u2022\u20221111", "\u2022\u2022\u2022\u20222222"])
        self.assertNotIn("sk_", json.dumps(view))
        self.client.post("/config", json={"eleven_api_key": "\u2022\u2022\u2022\u20221111"})  # masked placeholder is ignored
        self.assertEqual(self.keys()["eleven_key_count"], 2)

    def test_one_key_can_be_removed(self):
        self.client.post("/config", json={"eleven_api_key": f"{A} {B} {C}"})
        view = self.client.post("/config", json={"remove_eleven_key_index": 1}).get_json()
        self.assertEqual(view["eleven_keys_masked"], ["\u2022\u2022\u2022\u20221111", "\u2022\u2022\u2022\u20223333"])
        self.assertEqual(api.load_cfg()["eleven_api_key"].split(), [A, C])
        self.client.post("/config", json={"remove_eleven_key_index": 99})  # out of range: nothing happens
        self.assertEqual(self.keys()["eleven_key_count"], 2)
        view = self.client.post("/config", json={"clear_eleven_api_key": True, "eleven_api_key": ""}).get_json()
        self.assertFalse(view["has_eleven_api_key"])

    def test_number_of_keys_is_limited(self):
        many = " ".join(f"sk_key_number_{i:03d}" for i in range(tts_eleven.MAX_KEYS + 1))
        self.assertEqual(self.client.post("/config", json={"eleven_api_key": many}).status_code, 400)
        self.assertFalse(self.keys()["has_eleven_api_key"])  # nothing half-saved

    def test_credit_test_reports_each_key_and_the_total(self):
        self.net.set(B, "sub", {"tier": "creator", "character_count": 0, "character_limit": 100000})
        self.net.set(C, "sub", BAD_KEY)
        self.net.set(C, "voices", BAD_KEY)
        data = self.client.post("/eleven/test", json={"eleven_api_key": f"{A} {B} {C}"}).get_json()
        self.assertTrue(data["ok"])
        self.assertEqual((data["remaining"], data["limit"]), (9000 + 100000, 110000))
        self.assertEqual([k["ok"] for k in data["keys"]], [True, True, False])
        self.assertEqual(data["tier"], "2 keys")
        self.assertIn("models", data)

    def test_credit_test_fails_clearly_when_no_key_works(self):
        for k in (A, B):
            self.net.set(k, "sub", BAD_KEY)
            self.net.set(k, "voices", BAD_KEY)
        res = self.client.post("/eleven/test", json={"eleven_api_key": f"{A} {B}"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("None of the 2 keys worked", res.get_json()["error"])

    def test_voices_route_names_the_keys_that_failed(self):
        self.client.post("/config", json={"eleven_api_key": f"{A} {B}"})
        self.net.set(A, "voices", BAD_KEY)
        data = self.client.get("/eleven/voices").get_json()
        self.assertEqual(len(data["voices"]), 1)
        self.assertEqual(len(data["warnings"]), 1)


class RenderTests(KeysBase):
    def test_render_continues_on_the_second_key_and_says_so(self):
        self.net.mp3 = make_mp3(1.2)
        self.net.set(A, "speech", QUOTA)
        scenes = [{"text": t, "theme": "auto", "pose": "normal"} for t in ("First sentence here.", "Second sentence here.", "Third one.")]
        out = os.path.join(self.tmp.name, "v.mp4")
        _, msg = engine.generate("", out, 6, None, "eleven:VoiceA12345", "auto", (240, 426), 10, scenes=scenes, tts_cfg=self.cfg(A, B))
        self.assertTrue(os.path.getsize(out) > 0)
        self.assertEqual(self.net.speech_keys(), [A, B, B, B])  # A failed once, then B did everything
        self.assertIn("Used key \u2022\u2022\u2022\u20222222 instead", msg)
        self.assertNotIn("sk_", msg)

    def test_generate_route_hands_all_keys_to_the_engine(self):
        client = api.app.test_client()
        client.post("/config", json={"eleven_api_key": f"{A} {B}"})
        with patch.object(api, "generate", side_effect=RuntimeError("stop here")) as gen:
            client.post("/generate", json={"scenes": [{"text": "Hello.", "theme": "auto", "pose": "normal"}], "voice": "eleven:VoiceA12345",
                                           "out": os.path.join(self.tmp.name, "x.mp4")})
            import time
            for _ in range(50):
                if gen.called:
                    break
                time.sleep(0.05)
        self.assertEqual(tts_eleven.get_keys(gen.call_args.kwargs["tts_cfg"]), [A, B])


if __name__ == "__main__":
    unittest.main()
