"""Director v2, step 1a: the Voice Library (the person's own saved ElevenLabs voices). The network is always a fake."""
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
from core import character_profiles, tts_eleven, voice_casting, voice_library
from tests.test_eleven import FakeNet

KEY = "sk_secret_KEY_12345678"
V = {"narr": "VoiceNarr123", "girl": "VoiceGirl123", "girl2": "VoiceGirl456", "boy": "VoiceBoy1234", "maa": "VoiceMaa1234"}
DETAILS = {
    V["narr"]: {"voice_id": V["narr"], "name": "Adeel", "category": "professional", "description": "Deep storyteller",
                "labels": {"gender": "male", "age": "middle-aged", "use_case": "narrative_story", "accent": "pakistani"},
                "verified_languages": [{"language": "ur"}, {"language": "en"}]},
    V["girl"]: {"voice_id": V["girl"], "name": "Zara", "category": "cloned", "description": "A young girl",
                "labels": {"gender": "female", "age": "young"}, "verified_languages": []},
}


class LibNet(FakeNet):
    """FakeNet plus GET /v1/voices/<id> (the 'get voice' endpoint)."""
    def __call__(self, method, url, headers, body=None, timeout=120):
        if "/v1/voices/" in url:
            self.calls.append({"method": method, "url": url, "headers": headers, "body": body})
            if self.error:
                raise self.error
            vid = url.rsplit("/", 1)[1]
            if vid in DETAILS:
                return 200, json.dumps(DETAILS[vid]).encode()
            raise tts_eleven._http_error(404, json.dumps({"detail": {"status": "voice_not_found", "message": "no such voice"}}).encode())
        return super().__call__(method, url, headers, body, timeout)


def entry(key, **kw):
    base = {"voice_id": V[key], "name": key.title()}
    base.update(kw)
    return base


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        os.environ["STICKMAN_PROJECTS"] = os.path.join(t, "projects")
        self._cfg = api.CFG_FILE
        api.CFG_FILE = os.path.join(t, "config.json")
        self.net = LibNet()
        for p in (patch.object(tts_eleven, "_request", self.net), patch.object(tts_eleven, "_sleep", lambda s: None),
                  patch.object(tts_eleven, "CACHE_DIR", os.path.join(t, "cache")),
                  patch.object(voice_library, "LIB_FILE", os.path.join(t, "voices.json")),
                  patch.object(character_profiles, "PROFILE_DIR", t),
                  patch.object(character_profiles, "PROFILE_FILE", os.path.join(t, "profiles.json"))):
            p.start()
            self.addCleanup(p.stop)
        self.c = api.app.test_client()
        self.c.post("/config", json={"eleven_api_key": KEY, "eleven_model": "eleven_v3"})

    def tearDown(self):
        api.CFG_FILE = self._cfg
        os.environ.pop("STICKMAN_PROJECTS", None)
        self.tmp.cleanup()

    def add(self, key, **kw):
        r = self.c.post("/v2/voice-library", json=entry(key, **kw))
        self.assertEqual(r.status_code, 201, r.get_json())
        return r.get_json()["voice"]

    def library_file(self):
        with open(voice_library.LIB_FILE, encoding="utf-8") as f:
            return f.read()


class PrefillFromElevenLabs(unittest.TestCase):
    def test_labels_become_form_fields(self):
        info = dict(DETAILS[V["narr"]], verified_languages=["ur", "en"])      # the shape tts_eleven.get_voice hands over
        p = voice_library.prefill_from_api(info)
        self.assertEqual((p["name"], p["gender"], p["age"]), ("Adeel", "male", "adult"))      # "middle-aged" (with a hyphen) is adult
        self.assertEqual(p["languages"], ["ur", "en"])
        self.assertIn("narrator", p["tags"])
        self.assertEqual(p["unknown"], [])

    def test_what_elevenlabs_does_not_say_is_flagged_not_guessed(self):
        p = voice_library.prefill_from_api({"voice_id": V["maa"], "name": "Maa", "labels": {}})
        self.assertEqual(p["gender"], "unknown")
        self.assertEqual(sorted(p["unknown"]), ["age", "gender", "languages"])

    def test_a_child_voice_is_recognised(self):
        p = voice_library.prefill_from_api({"voice_id": V["boy"], "name": "Little", "labels": {"age": "child"}})
        self.assertEqual((p["age"], p["gender"]), ("child", "child"))


class AddByVoiceId(Base):
    def test_adding_by_id_fills_the_form_and_only_sends_the_id_and_the_key(self):
        r = self.c.post("/v2/voice-library/lookup", json={"voice_id": V["narr"]}).get_json()
        self.assertTrue(r["ok"])
        self.assertEqual((r["prefill"]["name"], r["prefill"]["gender"]), ("Adeel", "male"))
        call = self.net.calls[-1]
        self.assertEqual((call["method"], call["url"], call["body"]), ("GET", f"{tts_eleven.BASE}/v1/voices/{V['narr']}", None))
        self.assertEqual(call["headers"]["xi-api-key"], KEY)
        self.assertNotIn(KEY, json.dumps(r))
        saved = self.add("narr", **r["prefill"], default_narrator=True)
        self.assertEqual(self.c.get("/v2/voice-library").get_json()["default_narrator"], saved["id"])

    def test_a_bad_id_never_reaches_the_network(self):
        before = len(self.net.calls)
        for bad in ("../evil", "a b", "x", ""):
            self.assertEqual(self.c.post("/v2/voice-library/lookup", json={"voice_id": bad}).status_code, 400)
        self.assertEqual(len(self.net.calls), before)

    def test_a_failed_lookup_still_allows_saving_by_hand(self):
        r = self.c.post("/v2/voice-library/lookup", json={"voice_id": V["maa"]})          # a shared-library voice: 404
        body = r.get_json()
        self.assertEqual((r.status_code, body["ok"]), (200, False))
        self.assertIn("not found", body["error"])
        self.assertIn("still save", body["error"])
        self.assertEqual(body["prefill"], {"voice_id": V["maa"]})
        self.assertEqual(self.c.post("/v2/voice-library", json={"voice_id": V["maa"]}).status_code, 400)      # a name is needed
        voice = self.add("maa", name="Maa", gender="female", age="adult")
        self.assertEqual((voice["name"], voice["gender"]), ("Maa", "female"))

    def test_offline_lookup_and_no_key_are_explained(self):
        self.net.error = tts_eleven.ElevenError("Cannot reach ElevenLabs. Check your internet connection.")
        body = self.c.post("/v2/voice-library/lookup", json={"voice_id": V["girl"]}).get_json()
        self.assertFalse(body["ok"])
        self.assertIn("internet", body["error"])
        self.net.error = None
        self.c.post("/config", json={"eleven_api_key": "", "clear_eleven_api_key": True})
        body = self.c.post("/v2/voice-library/lookup", json={"voice_id": V["girl"]}).get_json()
        self.assertIn("No ElevenLabs API key", body["error"])

    def test_a_key_in_an_error_is_never_shown(self):
        self.net.error = tts_eleven.ElevenError(f"boom {KEY}", 500)
        body = self.c.post("/v2/voice-library/lookup", json={"voice_id": V["girl"]}).get_json()
        self.assertNotIn(KEY, json.dumps(body))


class Manage(Base):
    def test_add_edit_favourite_default_narrator_delete(self):
        a, b = self.add("girl", gender="female", age="child"), self.add("narr", gender="male", tags="narrator, deep")
        self.assertEqual(self.c.post("/v2/voice-library", json=entry("girl")).status_code, 400)       # the same voice twice
        r = self.c.put(f"/v2/voice-library/{a['id']}", json={"name": "Zara 2", "favourite": True, "tags": ["funny"]}).get_json()
        self.assertEqual((r["voice"]["name"], r["voice"]["favourite"], r["voice"]["tags"]), ("Zara 2", True, ["funny"]))
        r = self.c.put(f"/v2/voice-library/{b['id']}", json={"default_narrator": True}).get_json()
        self.assertEqual(r["default_narrator"], b["id"])
        r = self.c.delete(f"/v2/voice-library/{b['id']}", json={}).get_json()
        self.assertEqual((r["count"], r["default_narrator"]), (1, ""))
        self.assertEqual(self.c.delete("/v2/voice-library/vl-00000000", json={}).status_code, 404)

    def test_validation(self):
        for bad in ({"gender": "robot"}, {"age": "ancient"}, {"name": "  "}, {"voice_id": "../x"}):
            self.assertEqual(self.c.post("/v2/voice-library", json=dict(entry("girl"), **bad)).status_code, 400, bad)

    def test_the_file_never_contains_a_key(self):
        voice = self.add("girl", api_key=KEY, notes="my voice")                  # a key typed into the wrong box is dropped
        self.add("narr", xi_api_key=KEY)
        self.c.put(f"/v2/voice-library/{voice['id']}", json={"api_key": KEY, "eleven_api_key": KEY})
        text = self.library_file()
        self.assertNotIn(KEY, text)
        self.assertNotIn("api_key", text)
        self.assertNotIn(KEY, json.dumps(self.c.get("/v2/voice-library").get_json()))

    def test_a_damaged_file_is_an_empty_library(self):
        with open(voice_library.LIB_FILE, "wb") as f:
            f.write(b"\0" * 100)
        self.assertEqual(self.c.get("/v2/voice-library").get_json()["count"], 0)
        self.add("girl")                                                         # and the next save repairs it
        self.assertEqual(self.c.get("/v2/voice-library").get_json()["count"], 1)


class PlaySample(Base):
    def test_cost_is_shown_first_and_the_clip_is_cached(self):
        voice = self.add("girl")
        tts_calls = lambda: [c for c in self.net.calls if "/v1/text-to-speech/" in c["url"]]
        r = self.c.post("/v2/voice-library/sample", json={"id": voice["id"]}).get_json()
        self.assertEqual((r["needs_confirm"], r["characters"], r["new_characters"]), (True, len(voice_library.SAMPLE_TEXT), len(voice_library.SAMPLE_TEXT)))
        self.assertEqual(len(tts_calls()), 0)                                    # nothing was spent yet
        r = self.c.post("/v2/voice-library/sample", json={"id": voice["id"], "confirm": True}).get_json()
        self.assertEqual((r["ok"], r["cached"], len(tts_calls())), (True, False, 1))
        self.assertTrue(os.path.isfile(r["path"]))
        again = self.c.post("/v2/voice-library/sample", json={"id": voice["id"]}).get_json()
        self.assertEqual((again["new_characters"], again["cached"]), (0, True))   # the same line costs nothing the second time
        self.c.post("/v2/voice-library/sample", json={"id": voice["id"], "confirm": True})
        self.assertEqual(len(tts_calls()), 1)
        self.assertEqual(self.c.post("/v2/voice-library/sample", json={"id": voice["id"], "text": "hi"}).status_code, 400)


class Casting(Base):
    ROLES = [{"role": "Narrator", "gender": "neutral", "age_group": "adult", "storyteller": True, "text": ""},
             {"role": "Girl", "gender": "female", "age_group": "child", "storyteller": False, "text": ""},
             {"role": "Boy", "gender": "male", "age_group": "child", "storyteller": False, "text": ""}]

    def lib(self, *specs):
        return [dict(voice_library.clean_entry(dict(voice_id=V[k], name=k, **kw)), id="vl-" + V[k][-8:].lower().replace("_", "0"))
                for k, kw in specs]

    def test_each_role_gets_a_fitting_voice_and_nobody_shares_when_there_are_enough(self):
        lib = self.lib(("narr", dict(gender="male", age="adult", tags=["narrator"])),
                       ("girl", dict(gender="female", age="child")), ("girl2", dict(gender="female", age="adult")),
                       ("boy", dict(gender="male", age="child")))
        rows = voice_casting.suggest_from_library(self.ROLES, lib)
        by = {r["role"]: r for r in rows}
        self.assertEqual((by["Narrator"]["voice_id"], by["Girl"]["voice_id"], by["Boy"]["voice_id"]), (V["narr"], V["girl"], V["boy"]))
        self.assertEqual(len({r["voice_id"] for r in rows}), 3)
        self.assertEqual({r["status"] for r in rows}, {"ok"})
        self.assertEqual(rows, voice_casting.suggest_from_library(self.ROLES, lib))          # the same input gives the same cast

    def test_a_voice_is_shared_only_when_the_library_has_too_few_and_it_says_so(self):
        lib = self.lib(("girl", dict(gender="female", age="child")), ("narr", dict(gender="male", tags=["narrator"])))
        roles = self.ROLES + [{"role": "Sister", "gender": "female", "age_group": "child", "storyteller": False, "text": ""}]
        by = {r["role"]: r for r in voice_casting.suggest_from_library(roles, lib)}
        self.assertEqual({by["Girl"]["voice_id"], by["Sister"]["voice_id"]}, {V["girl"]})
        self.assertEqual({by["Girl"]["status"], by["Sister"]["status"]}, {"ok", "shared"})
        self.assertIn("shared", by["Sister"]["reason"] + by["Girl"]["reason"])

    def test_a_role_nothing_fits_needs_a_voice_and_never_gets_a_wrong_one(self):
        lib = self.lib(("girl", dict(gender="female", age="child")), ("girl2", dict(gender="female", age="adult")))
        by = {r["role"]: r for r in voice_casting.suggest_from_library(self.ROLES, lib)}
        self.assertEqual((by["Boy"]["status"], by["Boy"]["voice_id"]), ("needs_voice", ""))   # a male role is not given a female voice
        grown = [{"role": "Chacha", "gender": "male", "age_group": "older", "storyteller": False, "text": ""}]
        child_only = self.lib(("boy", dict(gender="male", age="child")))
        self.assertEqual(voice_casting.suggest_from_library(grown, child_only)[0]["status"], "needs_voice")   # nor a child's voice to a grown-up

    def test_the_persons_override_stays(self):
        lib = self.lib(("girl", dict(gender="female", age="child")), ("girl2", dict(gender="female", age="adult")))
        rows = voice_casting.suggest_from_library(self.ROLES[1:2], lib, overrides={"Girl": lib[1]["id"]})
        self.assertEqual((rows[0]["voice_id"], rows[0]["reason"]), (V["girl2"], "chosen by you"))

    def test_tags_and_the_default_narrator_break_ties(self):
        lib = self.lib(("narr", dict(gender="male", tags=["narrator"])), ("boy", dict(gender="male", tags=["narrator"])))
        rows = voice_casting.suggest_from_library(self.ROLES[:1], lib, default_narrator=lib[1]["id"])
        self.assertEqual(rows[0]["voice_id"], V["boy"])


class InAProject(Base):
    SCRIPT = "Narrator: Khelne ko wo toh... cricket ya kabaddi bhi khel sakti thi,\nGirl: lekin uski himmat toh dekho...\nke tumhare dil ke sath... khel gayi."

    def project(self):
        return self.c.post("/v2/projects", json={"script": self.SCRIPT, "language": "Roman Urdu", "name": "Park"}).get_json()["id"]

    def fill_library(self):
        return {k: self.add(k, **kw) for k, kw in (("narr", dict(gender="male", tags=["narrator"])),
                                                   ("girl", dict(gender="female", age="child")),
                                                   ("boy", dict(gender="male", age="child")))}

    def test_cast_from_the_library_saves_only_references(self):
        lib, pid = self.fill_library(), self.project()
        r = self.c.post(f"/v2/projects/{pid}/voices/cast", json={"roles": ["Narrator", "Girl"], "apply": True})
        out = r.get_json()
        self.assertEqual(r.status_code, 200, out)
        self.assertEqual(out["warnings"], [])
        self.assertTrue(out["roles_changed"])
        saved = self.c.get(f"/v2/projects/{pid}/voices").get_json()
        self.assertEqual((saved["voices"], saved["narrator"]), ({"Girl": V["girl"]}, V["narr"]))
        self.assertEqual((saved["refs"], saved["narrator_ref"]), ({"Girl": lib["girl"]["id"]}, lib["narr"]["id"]))
        with open(os.path.join(os.environ["STICKMAN_PROJECTS"], pid, "voices.json"), encoding="utf-8") as f:
            self.assertNotIn(KEY, f.read())

    def test_an_empty_library_is_explained(self):
        pid = self.project()
        r = self.c.post(f"/v2/projects/{pid}/voices/cast", json={})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Voice Library is empty", r.get_json()["error"])

    def test_a_role_with_no_fitting_voice_is_reported_and_not_saved(self):
        self.add("girl", gender="female", age="child")
        pid = self.project()
        out = self.c.post(f"/v2/projects/{pid}/voices/cast", json={"roles": ["Girl", "Boy"], "apply": True}).get_json()
        self.assertEqual(out["needs_voice"], ["Boy"])
        self.assertIn("Boy needs a voice", " ".join(out["warnings"]))
        self.assertEqual(list(self.c.get(f"/v2/projects/{pid}/voices").get_json()["voices"]), ["Girl"])

    def test_deleting_a_voice_a_project_uses_asks_first_and_the_project_then_warns(self):
        lib, pid = self.fill_library(), self.project()
        self.c.post(f"/v2/projects/{pid}/voices/cast", json={"roles": ["Girl"], "apply": True})
        r = self.c.delete(f"/v2/voice-library/{lib['girl']['id']}", json={})
        self.assertEqual((r.status_code, r.get_json()["used_by"], r.get_json()["needs_confirm"]), (409, [pid], True))
        self.assertEqual(self.c.get("/v2/voice-library").get_json()["count"], 3)                  # nothing was deleted
        self.assertEqual(self.c.delete(f"/v2/voice-library/{lib['girl']['id']}", json={"confirm": True}).status_code, 200)
        opened = self.c.get(f"/v2/projects/{pid}/voices").get_json()
        self.assertEqual([p["role"] for p in opened["problems"]], ["Girl"])
        self.assertIn("Choose another voice for Girl", opened["problems"][0]["message"])
        # a way to choose a replacement: cast the role again (or pick one by hand)
        again = self.c.post(f"/v2/projects/{pid}/voices/cast", json={"roles": ["Girl"], "apply": True}).get_json()
        self.assertEqual(again["needs_voice"], ["Girl"])                                         # no other fitting voice: say so
        self.add("girl2", gender="female", age="child")
        self.c.post(f"/v2/projects/{pid}/voices/cast", json={"roles": ["Girl"], "apply": True})
        self.assertNotIn("problems", self.c.get(f"/v2/projects/{pid}/voices").get_json())

    def test_the_screen_confirms_with_a_query_string_because_a_delete_body_may_not_arrive(self):
        lib, pid = self.fill_library(), self.project()
        self.c.post(f"/v2/projects/{pid}/voices/cast", json={"roles": ["Girl"], "apply": True})
        json_header = {"content_type": "application/json"}                                                  # as the app sends it, with no body
        self.assertEqual(self.c.delete(f"/v2/voice-library/{lib['girl']['id']}", **json_header).status_code, 409)     # no body at all: asks
        self.assertEqual(self.c.delete(f"/v2/voice-library/{lib['girl']['id']}?confirm=1", **json_header).status_code, 200)

    def test_a_voice_no_project_uses_is_deleted_without_asking(self):
        lib = self.fill_library()
        self.assertEqual(self.c.delete(f"/v2/voice-library/{lib['boy']['id']}", json={}).status_code, 200)

    def test_the_planner_gets_a_summary_of_every_role_voice(self):
        lib, pid = self.fill_library(), self.project()
        self.c.post(f"/v2/projects/{pid}/voices/cast", json={"roles": ["Narrator", "Girl"], "apply": True})
        doc = self.c.get(f"/v2/projects/{pid}/voices").get_json()
        summary = voice_library.role_voice_summary(doc, voice_library.load())
        self.assertEqual({s["role"]: (s["gender"], s["age"]) for s in summary}, {"Girl": ("female", "child"), "Narrator": ("male", "adult")})

    def test_with_a_library_the_renderer_never_falls_back_to_stock_voices(self):
        self.add("girl", gender="female", age="adult")                           # only a woman's voice
        self.net.calls.clear()
        with self.assertRaises(ValueError) as ctx:
            api.auto_cast(["chacha"])                                            # a man: nothing fits
        self.assertIn("Voice Library", str(ctx.exception))
        self.assertFalse([c for c in self.net.calls if "/v2/voices" in c["url"]])           # the stock voice list was never asked
        rows = api.auto_cast(["khala"])                                          # a woman: the saved voice, remembered
        self.assertEqual((rows[0]["voice_id"], rows[0]["changed"]), (V["girl"], True))
        self.assertEqual(next(p for p in character_profiles.load_profiles() if p["id"] == "khala")["voice_id"], V["girl"])

    def test_without_a_library_the_old_stock_voice_casting_still_works(self):
        self.net.calls.clear()
        rows = api.auto_cast(["chacha"])
        self.assertTrue(rows[0]["voice_id"])
        self.assertTrue([c for c in self.net.calls if "/v2/voices" in c["url"]])


if __name__ == "__main__":
    unittest.main()
