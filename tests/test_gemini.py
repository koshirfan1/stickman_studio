"""Gemini (Google AI Studio) planning, request shape, several keys, settings and props helpers.
Fake network, no key needed."""
import io
import json
import os
import tempfile
import unittest
import urllib.error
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


def http_error(code, body="x"):
    return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(body.encode()))


class _Resp:
    def __init__(self, data):
        self.data = json.dumps(data).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.data


def fake_net(handler):
    """Patch the network below ai._post. handler(key, body) returns a reply dict or raises http_error(...)."""
    def urlopen(req, timeout=0):
        return _Resp(handler(req.get_header("X-goog-api-key"), json.loads(req.data)))
    return patch("urllib.request.urlopen", urlopen)


class Request(unittest.TestCase):
    def test_request_shape_and_key_in_header_only(self):
        sent = {}

        def post(url, headers, body, timeout=0):
            sent.update(url=url, headers=headers, body=body)
            return reply('{"ok": true}')
        cfg = {"gemini_api_key": "AIza-secret", "api_key": "claude-secret"}
        with patch.object(ai, "_post", post), patch.object(ai, "_gemini_next", 0):
            self.assertEqual(ai.ask_gemini(cfg, "Reply with JSON", "hello", 800), '{"ok": true}')
        self.assertEqual(sent["url"], "https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent")
        self.assertEqual(sent["headers"]["x-goog-api-key"], "AIza-secret")
        self.assertNotIn("AIza-secret", sent["url"] + json.dumps(sent["body"]))
        self.assertNotIn("claude-secret", str(sent))
        self.assertEqual(sent["body"]["systemInstruction"]["parts"][0]["text"], "Reply with JSON")
        self.assertEqual(sent["body"]["contents"][0]["parts"][0]["text"], "hello")
        gen = sent["body"]["generationConfig"]
        self.assertEqual(gen["responseMimeType"], "application/json")
        self.assertGreater(gen["maxOutputTokens"], 800)        # room for thinking tokens

    def test_custom_model_and_models_prefix(self):
        urls = []
        with patch.object(ai, "_post", lambda u, h, b, timeout=0: urls.append(u) or reply("x")):
            ai.ask_gemini({"gemini_api_key": "k", "gemini_model": "models/gemini-2.5-flash"}, "s", "u")
        self.assertTrue(urls[0].endswith("/models/gemini-2.5-flash:generateContent"))

    def test_model_name_cannot_change_the_url(self):
        for bad in ("x/../y", "a?key=1", "a b", "a#b", "../../v1/files"):
            with self.assertRaisesRegex(RuntimeError, "invalid characters"):
                ai.ask_gemini({"gemini_api_key": "k", "gemini_model": bad}, "s", "u")

    def test_no_key_explains_where_to_get_one(self):
        with self.assertRaisesRegex(RuntimeError, "aistudio.google.com"):
            ai.ask_gemini({}, "s", "u")

    def test_gemini_provider_uses_gemini_and_falls_back_to_groq(self):
        cfg = {"provider": "gemini", "gemini_api_key": "k", "groq_api_key": "gsk_fallback"}
        with patch.object(ai, "ask_gemini", return_value="Gemini answer") as gemini:
            self.assertEqual(ai.ask(cfg, "s", "u"), "Gemini answer")
            gemini.assert_called_once()
        with patch.object(ai, "ask_gemini", side_effect=ai.AIError("quota", 429)), \
                patch.object(ai, "_ask_groq", return_value="Groq answer") as groq:
            self.assertEqual(ai.ask(cfg, "s", "u"), "Groq answer")
            groq.assert_called_once()
        self.assertTrue(llm.ai_available({"provider": "claude", "api_key": "k", "gemini_api_key": "g"}))
        self.assertFalse(llm.ai_available({"provider": "claude", "gemini_api_key": "g"}))
        self.assertTrue(llm.ai_available({"provider": "gemini", "groq_api_key": "gsk_fallback"}))

    def test_gemini_without_key_uses_available_groq_fallback(self):
        with patch.object(ai, "_ask_groq", return_value="Groq answer") as groq:
            self.assertEqual(ai.ask({"provider": "gemini", "groq_api_key": "gsk_fallback"}, "s", "u"), "Groq answer")
            groq.assert_called_once()


class Answer(unittest.TestCase):
    cfg = {"gemini_api_key": "k"}

    def ask(self, response):
        with patch.object(ai, "_post", lambda *a, **k: response), patch.object(ai, "_gemini_next", 0):
            return ai.ask_gemini(self.cfg, "s", "u")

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


class SeveralKeys(unittest.TestCase):
    def run_keys(self, keys, outcomes, start=0):
        """outcomes: {key: reply dict, or (status, body) for an HTTP error}; returns (text or exception, keys tried in order)"""
        tried = []

        def handler(k, body):
            tried.append(k)
            o = outcomes[k]
            if isinstance(o, tuple):
                raise http_error(*o)
            return o
        with fake_net(handler), patch.object(ai, "_gemini_next", start):
            try:
                out = ai.ask_gemini({"gemini_api_key": keys}, "s", "u")
            except Exception as e:                                   # noqa: BLE001
                out = e
        return out, tried

    def test_next_key_is_used_when_one_is_limited_rejected_or_expired(self):
        for status, body in ((429, "quota"), (403, "denied"), (401, "no"),
                             (400, '{"error":{"message":"API key not valid. Please pass a valid API key.","status":"INVALID_ARGUMENT"}}'),
                             (400, '{"error":{"message":"API key expired. Please renew the API key."}}')):
            out, tried = self.run_keys("k1 k2", {"k1": (status, body), "k2": reply("drawn")})
            self.assertEqual((out, tried), ("drawn", ["k1", "k2"]), status)

    def test_other_errors_are_not_passed_to_other_keys(self):
        out, tried = self.run_keys("k1 k2", {"k1": (500, "server"), "k2": reply("x")})
        self.assertIsInstance(out, ai.AIError)
        self.assertEqual(tried, ["k1"])
        out, tried = self.run_keys("k1 k2", {"k1": (400, "Invalid JSON payload"), "k2": reply("x")})
        self.assertEqual(tried, ["k1"])
        out, tried = self.run_keys("k1 k2", {"k1": {"promptFeedback": {"blockReason": "SAFETY"}}, "k2": reply("x")})
        self.assertEqual(tried, ["k1"])

    def test_all_keys_failing_says_so(self):
        out, tried = self.run_keys("k1 k2 k3", {k: (429, "quota") for k in ("k1", "k2", "k3")})
        self.assertRegex(str(out), "All 3 Gemini keys failed")
        self.assertEqual(tried, ["k1", "k2", "k3"])

    def test_single_key_failure_keeps_its_own_message(self):
        out, _ = self.run_keys("k1", {"k1": (429, "quota")})
        self.assertRegex(str(out), "limit reached")

    def test_the_key_that_worked_last_is_tried_first(self):
        out, tried = self.run_keys("k1 k2", {"k1": (429, "quota"), "k2": reply("a")})
        self.assertEqual(tried, ["k1", "k2"])
        with fake_net(lambda k, b: reply("a")), patch.object(ai, "_gemini_next", 1):
            ai.ask_gemini({"gemini_api_key": "k1 k2"}, "s", "u")
            self.assertEqual(ai._gemini_next, 1)
        out, tried = self.run_keys("k1 k2", {"k1": reply("a"), "k2": reply("b")}, start=1)
        self.assertEqual((out, tried), ("b", ["k2"]))


class Settings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = [patch.object(api, "CFG_DIR", self.tmp.name), patch.object(api, "CFG_FILE", os.path.join(self.tmp.name, "config.json"))]
        for p in self.p:
            p.start()
        self.client = api.app.test_client()

    def tearDown(self):
        for p in self.p:
            p.stop()
        self.tmp.cleanup()

    def post(self, **body):
        return self.client.post("/config", json=body).get_json()

    def test_keys_are_added_one_at_a_time_masked_and_removable(self):
        view = self.post(gemini_api_key="AIzaOne__1111")
        self.assertEqual((view["gemini_key_count"], view["gemini_keys_masked"]), (1, ["••••1111"]))
        self.assertNotIn("AIzaOne", str(view))
        view = self.post(gemini_api_key="AIzaTwo__2222, AIzaOne__1111")          # a duplicate is ignored
        self.assertEqual(view["gemini_keys_masked"], ["••••1111", "••••2222"])
        self.assertEqual(self.post(gemini_api_key="••••2222")["gemini_key_count"], 2)   # the masked placeholder changes nothing
        view = self.post(remove_gemini_key_index=0)
        self.assertEqual(view["gemini_keys_masked"], ["••••2222"])
        self.assertEqual(self.post(remove_gemini_key_index=9)["gemini_key_count"], 1)   # out of range: nothing removed
        view = self.post(gemini_api_key="", clear_gemini_api_key=True)
        self.assertFalse(view["has_gemini_api_key"])
        self.assertEqual(view["gemini_model"], ai.DEFAULT_GEMINI_MODEL)

    def test_at_most_ten_keys(self):
        r = self.client.post("/config", json={"gemini_api_key": " ".join(f"key{i:02d}" for i in range(11))})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Too many Gemini keys", r.get_json()["error"])

    def test_bad_model_name_is_refused(self):
        self.assertGreaterEqual(self.client.post("/config", json={"gemini_model": "a/b?c"}).status_code, 400)

    def test_gemini_can_be_chosen_as_the_planning_provider(self):
        self.assertEqual(self.post(provider="gemini", gemini_api_key="k")["provider"], "gemini")
        with open(api.CFG_FILE, "w", encoding="utf-8") as f:                       # an old config saved by an earlier build
            json.dump({"provider": "gemini"}, f)
        self.assertEqual(api.load_cfg()["provider"], "gemini")

    def test_test_route_checks_every_key_on_its_own(self):
        self.post(gemini_api_key="good__1111 bad___2222")

        def handler(k, body):
            if k.startswith("bad"):
                raise http_error(400, '{"error":{"message":"API key not valid."}}')
            return reply("OK")
        with fake_net(handler):
            d = self.client.post("/gemini/test", json={}).get_json()
        self.assertFalse(d["ok"])
        self.assertEqual(d["working"], 1)
        self.assertEqual([k["key"] for k in d["keys"]], ["••••1111", "••••2222"])
        self.assertTrue(d["keys"][0]["ok"])
        self.assertIn("not valid", d["keys"][1]["error"])
        self.assertNotIn("good__1111", json.dumps(d))

    def test_test_route_uses_typed_keys_before_saved_ones_and_needs_a_key(self):
        self.assertEqual(self.client.post("/gemini/test", json={}).status_code, 400)
        self.post(gemini_api_key="saved_9999")
        seen = []
        with fake_net(lambda k, b: seen.append(k) or reply("OK")):
            d = self.client.post("/gemini/test", json={"gemini_api_key": "typed_1234", "gemini_model": "gemini-2.5-flash"}).get_json()
        self.assertEqual(seen, ["typed_1234"])
        self.assertTrue(d["ok"])
        self.assertEqual(d["model"], "gemini-2.5-flash")
        self.assertEqual(self.client.post("/gemini/test", json={"gemini_api_key": "k", "gemini_model": "../x"}).status_code, 400)


class Props(unittest.TestCase):
    def test_gemini_draws_props_only_when_a_gemini_key_exists(self):
        seen = []
        with patch.object(ai, "ask_gemini", lambda cfg, s, u, n: seen.append("gemini") or "x"), \
                patch.object(ai, "ask", lambda cfg, s, u, n: seen.append(cfg["provider"]) or "x"):
            ap.props_ask_fn({"provider": "claude", "api_key": "c", "gemini_api_key": "g1 g2"})("s", "u")
            ap.props_ask_fn({"provider": "groq", "groq_api_key": "k"})("s", "u")        # no Gemini key: the script provider draws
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
