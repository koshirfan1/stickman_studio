"""Regression tests: local-only API, input validation, render safety, Whisper fallback, AI model handling."""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from backend import api
from core import ai, engine


def tone(path, seconds=1.0):
    t = np.linspace(0, seconds, int(24000 * seconds), dtype=np.float32)
    engine.write_wav(path, 24000, 0.2 * np.sin(2 * np.pi * 440 * t))
    return path


SMALL = dict(size=(128, 224), fps=8, duration=1, voice="silent")


class ApiGuardTests(unittest.TestCase):
    def setUp(self):
        self.client = api.app.test_client()

    def test_web_pages_are_blocked(self):
        self.assertEqual(self.client.get("/config", headers={"Origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(self.client.get("/config", headers={"Host": "evil.example:5000"}).status_code, 403)
        res = self.client.post("/generate", data='{"script":"x"}', content_type="text/plain")
        self.assertEqual(res.status_code, 415)
        self.assertNotIn("Access-Control-Allow-Origin", self.client.get("/health").headers)

    def test_bad_numbers_give_json_400(self):
        res = self.client.post("/generate", json={"script": "hi", "fps": "abc"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("error", res.get_json())

    def test_health_and_options_report_environment(self):
        self.assertTrue(self.client.get("/health").get_json()["ffmpeg"])
        self.assertIsInstance(self.client.get("/options").get_json()["cached_models"], list)


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def test_odd_size_and_missing_extension(self):
        out, _ = engine.generate("Hello there.", self.path("clip"), size=(129, 225), fps=8, duration=1, voice="silent")
        self.assertTrue(out.endswith("clip.mp4"))
        self.assertGreater(os.path.getsize(out), 500)

    def test_invalid_numbers_rejected(self):
        for bad in ({"fps": 0}, {"duration": 0}, {"size": (2, 2)}):
            with self.assertRaises(RuntimeError, msg=bad):
                engine.generate("Hi.", self.path("a.mp4"), **{**SMALL, **bad})

    def test_failed_encode_keeps_old_file_and_reports_ffmpeg_error(self):
        out = self.path("keep.mp4")
        with open(out, "wb") as f:
            f.write(b"old video")
        bad_music = self.path("broken.mp3")
        with open(bad_music, "wb") as f:
            f.write(b"not audio")
        with self.assertRaisesRegex(RuntimeError, "Video encoding failed: .+"):
            engine.generate("Hi.", out, music=bad_music, **SMALL)
        with open(out, "rb") as f:
            self.assertEqual(f.read(), b"old video")
        self.assertEqual([n for n in os.listdir(self.tmp.name) if n.startswith(".part-")], [])

    def test_output_cannot_replace_input_audio(self):
        src = tone(self.path("in.mp4.wav"))
        os.rename(src, self.path("in.mp4"))
        with self.assertRaisesRegex(RuntimeError, "different"):
            engine.generate("", self.path("in.mp4"), audio=self.path("in.mp4"), **SMALL)

    def test_whisper_off_is_respected(self):
        wav = tone(self.path("a.wav"))
        with patch.object(engine, "transcribe_audio", side_effect=AssertionError("called")) as spy:
            _, msg = engine.generate("", self.path("o.mp4"), audio=wav, use_whisper=False, **SMALL)
        spy.assert_not_called()
        self.assertIn("no captions", msg)

    def test_whisper_failure_is_reported(self):
        wav = tone(self.path("a.wav"))
        with patch.object(engine, "transcribe_audio", side_effect=RuntimeError("boom")):
            _, msg = engine.generate("", self.path("o.mp4"), audio=wav, use_whisper=True, **SMALL)
        self.assertIn("Captions skipped: boom", msg)

    def test_video_theme_applies_to_auto_scenes(self):
        seen = []
        real = engine.Renderer.frame

        def spy(self_, i, now, e, talk, theme, *rest):
            seen.append(theme)
            return real(self_, i, now, e, talk, theme, *rest)

        with patch.object(engine.Renderer, "frame", spy):
            engine.generate("", self.path("t.mp4"), theme="rain",
                            scenes=[{"text": "A sunny happy morning.", "theme": "auto"}], **SMALL)
        self.assertEqual(set(seen), {"rain"})


class WhisperTests(unittest.TestCase):
    def test_gpu_runtime_error_falls_back_to_cpu(self):
        class Info:
            language, duration = "en", 1.0

        class Segment:
            words, text, start, end = [], "hello", 0.0, 1.0

        class Gpu:
            def transcribe(self, *a, **k):
                def lazy():
                    raise RuntimeError("cublas64_12.dll is not found")
                    yield
                return lazy(), Info()

        class Cpu:
            def transcribe(self, *a, **k):
                return [Segment()], Info()

        calls = []

        def load(size, log=None, cpu_only=False):
            calls.append(cpu_only)
            return Cpu() if cpu_only else Gpu()

        with tempfile.TemporaryDirectory() as tmp, patch.object(engine, "_load_whisper_model", load):
            res = engine.transcribe_audio(tone(os.path.join(tmp, "a.wav")))
        self.assertEqual(calls, [False, True])
        self.assertEqual(res["scenes"][0]["text"], "hello")

    def test_cached_models_only_counts_complete_downloads(self):
        with tempfile.TemporaryDirectory() as hub, patch.dict(os.environ, {"HF_HUB_CACHE": hub}):
            done = os.path.join(hub, "models--Systran--faster-whisper-tiny", "snapshots", "abc")
            os.makedirs(done)
            open(os.path.join(done, "model.bin"), "w").close()
            os.makedirs(os.path.join(hub, "models--Systran--faster-whisper-base", "snapshots", "abc"))
            self.assertEqual(engine.cached_whisper_models(), ["tiny"])


class AiTests(unittest.TestCase):
    def test_retired_model_is_replaced_and_thinking_has_room(self):
        sent = {}

        def post(url, headers, body, timeout=0):
            sent.update(body)
            return {"content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "OK"}]}

        with patch.object(ai, "_post", post):
            reply = ai.ask({"api_key": "k", "model": "claude-sonnet-4-20250514"}, "s", "u", 20)
        self.assertEqual(reply, "OK")
        self.assertEqual(sent["model"], "claude-sonnet-5-5")
        self.assertGreater(sent["max_tokens"], 1000)

    def test_custom_model_is_kept(self):
        self.assertEqual(ai.resolve_model("claude-haiku-5-5"), "claude-haiku-5-5")

    def test_groq_request_uses_its_own_key_and_fits_free_limit(self):
        sent = {}

        def post(url, headers, body, timeout=0):
            sent.update(url=url, headers=headers, body=body)
            return {"choices": [{"message": {"content": '{"ok": true}'}}]}

        cfg = {"provider": "groq", "api_key": "claude-secret", "groq_api_key": "gsk_test"}
        with patch.object(ai, "_post", post):
            self.assertEqual(ai.ask(cfg, ai.SYSTEM, "topic", 8000), '{"ok": true}')
        self.assertEqual(sent["url"], ai.GROQ_URL)
        self.assertEqual(sent["headers"]["authorization"], "Bearer gsk_test")
        self.assertNotIn("claude-secret", str(sent))
        self.assertLessEqual(sent["body"]["max_completion_tokens"], ai.GROQ_TOKEN_BUDGET)
        self.assertEqual(sent["body"]["response_format"], {"type": "json_object"})

    def test_groq_without_key_explains_where_to_get_one(self):
        with self.assertRaisesRegex(RuntimeError, "console.groq.com"):
            ai.ask({"provider": "groq"}, "s", "u")

    def test_groq_key_is_saved_masked_and_clearable(self):
        client = api.app.test_client()
        with tempfile.TemporaryDirectory() as tmp, patch.object(api, "CFG_DIR", tmp), \
                patch.object(api, "CFG_FILE", os.path.join(tmp, "config.json")):
            view = client.post("/config", json={"provider": "groq", "groq_api_key": "gsk_abcd1234"}).get_json()
            self.assertEqual(view["groq_api_key_masked"], "••••1234")
            self.assertNotIn("gsk_abcd", str(view))
            self.assertFalse(view["has_api_key"])
            self.assertTrue(client.post("/config", json={"groq_api_key": ""}).get_json()["has_groq_api_key"])
            view = client.post("/config", json={"groq_api_key": "", "clear_groq_api_key": True}).get_json()
            self.assertFalse(view["has_groq_api_key"])

    def test_groq_moves_to_next_key_only_for_key_or_limit_errors(self):
        used = []

        def post(url, headers, body, timeout=0):
            used.append(headers["authorization"].split()[1])
            if used[-1] == "k1":
                raise ai.AIError("limit", 429)
            if used[-1] == "bad-request":
                raise ai.AIError("bad model", 400)
            return {"choices": [{"message": {"content": "OK"}}]}

        with patch.object(ai, "_post", post), patch.object(ai, "_groq_next", 0):
            cfg = {"provider": "groq", "groq_api_key": "k1, k2"}
            self.assertEqual(ai.ask(cfg, "s", "u"), "OK")
            self.assertEqual(used, ["k1", "k2"])
            used.clear()
            ai.ask(cfg, "s", "u")
            self.assertEqual(used, ["k2"])  # the working key is remembered
        used.clear()
        with patch.object(ai, "_post", post), patch.object(ai, "_groq_next", 0):
            with self.assertRaisesRegex(ai.AIError, "All 2 Groq keys failed"):
                self._all_limited()
            used.clear()
            with self.assertRaisesRegex(ai.AIError, "bad model"):
                ai.ask({"provider": "groq", "groq_api_key": "bad-request k2"}, "s", "u")
            self.assertEqual(used, ["bad-request"])

    def _all_limited(self):
        def post(*a, **k):
            raise ai.AIError("limit", 429)

        with patch.object(ai, "_post", post):
            ai.ask({"provider": "groq", "groq_api_key": "a b"}, "s", "u")

    def test_groq_keys_are_added_one_at_a_time(self):
        client = api.app.test_client()
        with tempfile.TemporaryDirectory() as tmp, patch.object(api, "CFG_DIR", tmp), \
                patch.object(api, "CFG_FILE", os.path.join(tmp, "config.json")):
            client.post("/config", json={"groq_api_key": "gsk_one_1111"})
            view = client.post("/config", json={"groq_api_key": "gsk_two_2222, gsk_one_1111"}).get_json()
            self.assertEqual(view["groq_key_count"], 2)
            self.assertEqual(view["groq_api_key_masked"], "••••1111, ••••2222")


if __name__ == "__main__":
    unittest.main()
