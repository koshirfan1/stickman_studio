"""Gemini (Google AI Studio) as an AI provider and as the drawing AI for props. Fake network, no key needed."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from backend import api
from core import ai
from core.agents import llm
from core.assets import ai_props as ap
from core.assets.registry import AssetRegistry

CHAIR = {"name": "chair", "tags": ["indoor"], "shapes": [
    {"t": "rect", "x": 25, "y": 10, "w": 50, "h": 40, "c": "wood", "r": 3},
    {"t": "rect", "x": 20, "y": 50, "w": 60, "h": 10, "c": "dark_wood"},
    {"t": "rect", "x": 24, "y": 60, "w": 8, "h": 40, "c": "dark_wood"},
    {"t": "rect", "x": 68, "y": 60, "w": 8, "h": 40, "c": "dark_wood"}]}


def reply(text):
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}


class Request(unittest.TestCase):
    def test_request_shape_and_key_in_header_only(self):
        sent = {}

        def post(url, headers, body, timeout=0):
            sent.update(url=url, headers=headers, body=body)
            return reply('{"ok": true}')
        cfg = {"provider": "gemini", "gemini_api_key": "AIza-secret", "api_key": "claude-secret"}
        with patch.object(ai, "_post", post):
            self.assertEqual(ai.ask(cfg, "Reply with JSON", "hello", 800), '{"ok": true}')
        self.assertEqual(sent["url"], "https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent")
        self.assertEqual(sent["headers"]["x-goog-api-key"], "AIza-secret")
        self.assertNotIn("AIza-secret", sent["url"] + json.dumps(sent["body"]))
        self.assertNotIn("claude-secret", str(sent))
        self.assertEqual(sent["body"]["systemInstruction"]["parts"][0]["text"], "Reply with JSON")
        self.assertEqual(sent["body"]["contents"][0]["parts"][0]["text"], "hello")
        gen = sent["body"]["generationConfig"]
        self.assertEqual(gen["responseMimeType"], "application/json")
        self.assertGreater(gen["maxOutputTokens"], 800)        # room for thinking tokens

    def test_no_json_mime_when_the_prompt_does_not_ask_for_json(self):
        sent = {}
        with patch.object(ai, "_post", lambda u, h, b, timeout=0: sent.update(b=b) or reply("hi")):
            ai.ask({"provider": "gemini", "gemini_api_key": "k"}, "Be brief", "hi")
        self.assertNotIn("responseMimeType", sent["b"]["generationConfig"])

    def test_custom_model_and_models_prefix(self):
        urls = []
        with patch.object(ai, "_post", lambda u, h, b, timeout=0: urls.append(u) or reply("x")):
            ai.ask({"provider": "gemini", "gemini_api_key": "k", "gemini_model": "models/gemini-2.5-flash"}, "s", "u")
        self.assertTrue(urls[0].endswith("/models/gemini-2.5-flash:generateContent"))

    def test_model_name_cannot_change_the_url(self):
        for bad in ("x/../y", "a?key=1", "a b", "a#b", "../../v1/files"):
            with self.assertRaisesRegex(RuntimeError, "invalid characters"):
                ai.ask({"provider": "gemini", "gemini_api_key": "k", "gemini_model": bad}, "s", "u")

    def test_no_key_explains_where_to_get_one(self):
        with self.assertRaisesRegex(RuntimeError, "aistudio.google.com"):
            ai.ask({"provider": "gemini"}, "s", "u")


class Answer(unittest.TestCase):
    cfg = {"provider": "gemini", "gemini_api_key": "k"}

    def ask(self, response):
        with patch.object(ai, "_post", lambda *a, **k: response):
            return ai.ask(self.cfg, "s", "u")

    def test_parts_are_joined_and_thoughts_skipped(self):
        r = {"candidates": [{"content": {"parts": [{"text": "secret thinking", "thought": True},
                                                   {"text": '{"a":'}, {"text": " 1}"}]}}]}
        self.assertEqual(self.ask(r), '{"a": 1}')

    def test_blocked_prompt_is_explained(self):
        with self.assertRaisesRegex(RuntimeError, "blocked.*SAFETY"):
            self.ask({"promptFeedback": {"blockReason": "SAFETY"}})

    def test_empty_and_truncated_answers_are_explained(self):
        with self.assertRaisesRegex(RuntimeError, "ran out of room"):
            self.ask({"candidates": [{"content": {"parts": []}, "finishReason": "MAX_TOKENS"}]})
        with self.assertRaisesRegex(RuntimeError, "empty answer"):
            self.ask({"candidates": []})

    def test_http_errors_use_the_shared_messages(self):
        import io
        import urllib.error

        def boom(*a, **k):
            raise urllib.error.HTTPError("u", 429, "x", {}, io.BytesIO(b"quota"))
        with patch("urllib.request.urlopen", boom), self.assertRaisesRegex(ai.AIError, "limit reached"):
            ai.ask(self.cfg, "s", "u")


class Settings(unittest.TestCase):
    def test_key_saved_masked_replaced_and_clearable(self):
        client = api.app.test_client()
        with tempfile.TemporaryDirectory() as tmp, patch.object(api, "CFG_DIR", tmp), \
                patch.object(api, "CFG_FILE", os.path.join(tmp, "config.json")):
            view = client.post("/config", json={"provider": "gemini", "gemini_api_key": "AIzaSyABCD1234"}).get_json()
            self.assertEqual(view["gemini_api_key_masked"], "••••1234")
            self.assertTrue(view["has_gemini_api_key"])
            self.assertNotIn("AIzaSyABCD", str(view))
            self.assertEqual(view["gemini_model"], ai.DEFAULT_GEMINI_MODEL)
            view = client.post("/config", json={"gemini_api_key": "AIzaSyNEW__9999"}).get_json()   # replaced, not added
            self.assertEqual(view["gemini_api_key_masked"], "••••9999")
            self.assertTrue(client.post("/config", json={"gemini_api_key": "••••9999"}).get_json()["has_gemini_api_key"])
            view = client.post("/config", json={"gemini_api_key": "", "clear_gemini_api_key": True}).get_json()
            self.assertFalse(view["has_gemini_api_key"])

    def test_bad_model_name_is_refused(self):
        client = api.app.test_client()
        with tempfile.TemporaryDirectory() as tmp, patch.object(api, "CFG_DIR", tmp), \
                patch.object(api, "CFG_FILE", os.path.join(tmp, "config.json")):
            r = client.post("/config", json={"gemini_model": "a/b?c"})
            self.assertGreaterEqual(r.status_code, 400)

    def test_ai_available(self):
        self.assertFalse(llm.ai_available({"provider": "gemini"}))
        self.assertTrue(llm.ai_available({"provider": "gemini", "gemini_api_key": "k"}))


class Props(unittest.TestCase):
    def test_props_use_gemini_when_a_gemini_key_exists_even_if_scripts_use_claude(self):
        seen = []
        with patch.object(ai, "ask", lambda cfg, s, u, n: seen.append(cfg["provider"]) or "x"):
            ap.props_ask_fn({"provider": "claude", "api_key": "c", "gemini_api_key": "g"})("s", "u")
            ap.props_ask_fn({"provider": "groq", "groq_api_key": "k"})("s", "u")
        self.assertEqual(seen, ["gemini", "groq"])

    def test_generate_prop_end_to_end_through_the_gemini_request(self):
        calls = []

        def post(url, headers, body, timeout=0):
            calls.append(body)
            return reply(json.dumps(CHAIR))
        with patch.object(ai, "_post", post):
            r = ap.generate_prop(ap.props_ask_fn({"gemini_api_key": "k"}), "chair")
        self.assertTrue(r["ok"])
        self.assertEqual(len(calls), 1)
        self.assertIn("Draw this prop: chair", calls[0]["contents"][0]["parts"][0]["text"])
        self.assertEqual(calls[0]["generationConfig"]["responseMimeType"], "application/json")

    def test_cli_generate_saves_once_and_does_not_redraw_existing_props(self):
        with tempfile.TemporaryDirectory() as root:
            for k in ("characters", "locations", "props"):
                os.makedirs(os.path.join(root, k))
            with patch.object(ai, "_post", lambda *a, **k: reply(json.dumps(CHAIR))), \
                    patch.object(ap, "_load_config", lambda: {"gemini_api_key": "k"}):
                self.assertEqual(ap.main(["generate", "chair", "--library", root, "--names", "kursi", "کرسی"]), 0)
                reg = AssetRegistry(root).load()
                self.assertEqual(reg.errors, [])
                self.assertEqual(reg.resolve("kursi", "prop"), "prop.chair")
                self.assertEqual(ap.main(["generate", "chair", "--library", root]), 0)       # already there
                self.assertEqual(len(os.listdir(os.path.join(root, "props"))), 1)

    def test_cli_generate_reports_a_missing_key_and_saves_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "props"))
            with patch.object(ap, "_load_config", lambda: {}):
                self.assertEqual(ap.main(["generate", "lamp post", "--library", root]), 2)
            self.assertEqual(os.listdir(os.path.join(root, "props")), [])


if __name__ == "__main__":
    unittest.main()
