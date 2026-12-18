"""The v2 Studio API used by the redesigned frontend. Offline: no AI, silent video."""
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from backend import api, studio

SCRIPT = "Chacha: Assalam o alaikum! Aaj hum bazaar jayenge.\nGulu: Kya hum aam bhi layenge?\nChacha: Haan, raat se pehle wapis aayenge."


class StudioApi(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        from core import scene as scene_mod, storybook  # noqa: F401  (registers every painter before one is taken away)
        patcher = patch.dict(scene_mod._PAINTERS)      # all places are painted now: 'masjid' is unpainted inside these tests only
        patcher.start()
        self.addCleanup(patcher.stop)
        scene_mod._PAINTERS.pop("masjid", None)
        self._setup()

    def _setup(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["STICKMAN_PROJECTS"] = os.path.join(self.tmp.name, "projects")
        self._cfg = api.CFG_FILE
        api.CFG_FILE = os.path.join(self.tmp.name, "config.json")      # never read the real settings (and its keys)
        studio._THUMBS.clear()
        from core.assets import prop_art
        self._props = patch.object(prop_art, "ROOT", os.path.join(self.tmp.name, "my_props"))     # not the props this computer drew itself
        self._props.start()
        prop_art._cache.clear()
        self.c = api.app.test_client()

    def tearDown(self):
        api.CFG_FILE = self._cfg
        self._props.stop()
        from core.assets import prop_art
        prop_art._cache.clear()
        os.environ.pop("STICKMAN_PROJECTS", None)
        self.tmp.cleanup()

    def make(self, **kw):
        r = self.c.post("/v2/projects", json=dict({"script": SCRIPT, "language": "Roman Urdu", "name": "Bazaar"}, **kw))
        self.assertEqual(r.status_code, 201, r.get_json())
        return r.get_json()

    def planned(self):
        p = self.make()
        r = self.c.post(f"/v2/projects/{p['id']}/run", json={"step": "shots"})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()["project"]

    # ---- projects
    def test_vocab_lists_what_is_drawn_and_what_is_only_planned(self):
        v = self.c.get("/v2/vocab").get_json()
        self.assertEqual([c["id"] for c in v["cast"]], [
            "chacha", "gulu", "khala", "school_boy", "school_girl", "chai_wala", "traffic_police", "doctor",
            "grandmother", "grandfather", "farmer", "chef", "delivery_rider", "firefighter", "construction_worker",
        ])
        drawn = {l["id"]: l["drawn"] for l in v["locations"]}
        self.assertTrue(drawn["bazaar"])
        self.assertFalse(drawn["masjid"])
        self.assertIn("rain", v["weathers"])

    def test_create_with_own_script_splits_lines_and_speakers(self):
        p = self.make()
        self.assertEqual(p["id"], "Bazaar")
        self.assertEqual([l["speaker"] for l in p["script"]["lines"]][:3], ["chacha", "chacha", "gulu"])
        self.assertEqual(p["steps"]["script"]["status"], "done")
        self.assertEqual(p["steps"]["shots"]["status"], "todo")

    def test_urdu_script_project_end_to_end(self):
        urdu = "چاچا: السلام علیکم دوستو! آج ہم بازار کی سیر کریں گے۔\nگلو: چاچا، یہ آم کتنے کے ہیں؟"
        p = self.c.post("/v2/projects", json={"script": urdu, "language": "Urdu (Urdu script)", "name": "چاچا کا بازار"}).get_json()
        self.assertTrue(p["id"].isascii())                      # ids stay safe for URLs and Windows folders
        self.assertEqual([l["speaker"] for l in p["script"]["lines"]], ["chacha", "chacha", "gulu"])
        self.assertIn("السلام", p["script"]["lines"][0]["text"])
        planned = self.c.post(f"/v2/projects/{p['id']}/run", json={"step": "shots"}).get_json()["project"]
        self.assertTrue(planned["review"]["ok"])
        self.assertEqual(self.c.get("/v2/projects").get_json()["projects"][0]["title"], "السلام علیکم دوستو!")
        self.assertEqual(len(self.c.post(f"/v2/projects/{p['id']}/thumbs", json={}).get_json()["thumbs"]), len(planned["shots"]["shots"]))

    def test_reserved_windows_names_are_not_used_as_ids(self):
        self.assertEqual(self.make(name="CON")["id"], "v-CON")

    def test_same_name_gets_a_new_id(self):
        self.assertEqual(self.make()["id"], "Bazaar")
        self.assertEqual(self.make()["id"], "Bazaar-2")

    def test_create_needs_topic_or_script(self):
        r = self.c.post("/v2/projects", json={"name": "x"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.c.get("/v2/projects").get_json()["projects"], [])   # nothing half-created is left behind

    def test_topic_without_ai_gives_a_clear_error(self):
        p = self.c.post("/v2/projects", json={"topic": "Why cats purr"}).get_json()
        r = self.c.post(f"/v2/projects/{p['id']}/run", json={"step": "script"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("AI", r.get_json()["error"])

    def test_list_and_delete(self):
        p = self.make()
        rows = self.c.get("/v2/projects").get_json()["projects"]
        self.assertEqual([r["id"] for r in rows], [p["id"]])
        self.assertEqual(self.c.delete(f"/v2/projects/{p['id']}", json={}).status_code, 200)
        self.assertEqual(self.c.get(f"/v2/projects/{p['id']}").status_code, 404)

    def test_ids_cannot_escape_the_projects_folder(self):
        for bad in ("..", "a.b", "..%2F..%2Fetc", "x%5Cy"):
            self.assertIn(self.c.get(f"/v2/projects/{bad}").status_code, (400, 404))
        self.assertIn(self.c.delete("/v2/projects/..", json={}).status_code, (400, 404, 405))
        self.assertEqual(os.path.isdir(studio.projects_root()), True)

    def test_non_json_writes_are_refused(self):
        p = self.make()
        r = self.c.put(f"/v2/projects/{p['id']}/script", data="x", content_type="text/plain")
        self.assertEqual(r.status_code, 415)

    # ---- steps
    def test_planning_makes_shots_and_a_review(self):
        p = self.planned()
        self.assertGreaterEqual(len(p["shots"]["shots"]), 3)
        self.assertEqual(p["steps"]["shots"]["status"], "done")
        self.assertEqual(p["steps"]["review"]["status"], "done")
        self.assertTrue(p["review"]["ok"])

    def test_changing_the_brief_marks_the_script_stale(self):
        p = self.planned()
        r = self.c.put(f"/v2/projects/{p['id']}/brief", json={"script": SCRIPT + "\nGulu: Theek hai!"}).get_json()
        self.assertEqual(r["steps"]["script"]["status"], "stale")

    def test_brief_validation(self):
        p = self.make()
        self.assertEqual(self.c.put(f"/v2/projects/{p['id']}/brief", json={"minutes": 99}).status_code, 400)

    # ---- editing
    def test_editing_a_shot_is_saved_and_repaired(self):
        p = self.planned()
        shots = p["shots"]["shots"]
        shots[0].update(location="school", time="night", weather="rain", emotion="scared", props=["prop.tree", "prop.nonsense"])
        r = self.c.put(f"/v2/projects/{p['id']}/shots", json={"shots": shots})
        self.assertEqual(r.status_code, 200, r.get_json())
        got = r.get_json()
        first = got["shots"]["shots"][0]
        self.assertEqual((first["location"], first["time"], first["weather"], first["emotion"]), ("school", "night", "rain", "scared"))
        self.assertEqual(first["props"], ["prop.tree"])
        self.assertTrue(any("prop.nonsense" in x or "nonsense" in x for x in got["repairs"]))
        self.assertEqual(got["steps"]["shots"]["status"], "done")          # an edit is never reported as stale

    def test_script_edit_keeps_shot_settings_of_unchanged_lines(self):
        p = self.planned()
        shots = p["shots"]["shots"]
        shots[1].update(location="park", time="evening")
        self.c.put(f"/v2/projects/{p['id']}/shots", json={"shots": shots})
        cur = self.c.get(f"/v2/projects/{p['id']}").get_json()
        lines = [dict(text=l["text"], speaker=l["speaker"], prev_id=l["id"]) for l in cur["script"]["lines"]]
        lines.insert(0, {"text": "Ek nayi pehli line.", "speaker": "chacha"})        # new line at the top: every id shifts by one
        r = self.c.put(f"/v2/projects/{p['id']}/script", json={"lines": lines, "title": "Naya"}).get_json()
        self.assertEqual(r["script"]["title"], "Naya")
        by_text = {l["id"]: l["text"] for l in r["script"]["lines"]}
        edited = [s for s in r["shots"]["shots"] if by_text[s["line_ids"][0]] == cur["script"]["lines"][1]["text"]]
        self.assertEqual((edited[0]["location"], edited[0]["time"]), ("park", "evening"))
        covered = sorted(i for s in r["shots"]["shots"] for i in s["line_ids"])
        self.assertEqual(covered, [l["id"] for l in r["script"]["lines"]])         # every line still has a shot
        self.assertEqual(r["steps"]["shots"]["status"], "done")

    def test_deleting_a_line_drops_its_shot_and_keeps_the_plan_valid(self):
        p = self.planned()
        cur = self.c.get(f"/v2/projects/{p['id']}").get_json()
        lines = [dict(text=l["text"], speaker=l["speaker"], prev_id=l["id"]) for l in cur["script"]["lines"]][1:]
        r = self.c.put(f"/v2/projects/{p['id']}/script", json={"lines": lines}).get_json()
        self.assertEqual(len(r["script"]["lines"]), len(cur["script"]["lines"]) - 1)
        self.assertTrue(r["review"]["ok"])

    def test_empty_script_is_refused(self):
        p = self.planned()
        self.assertEqual(self.c.put(f"/v2/projects/{p['id']}/script", json={"lines": [{"text": "  "}]}).status_code, 400)

    # ---- pictures
    def test_thumbs_and_preview(self):
        p = self.planned()
        t = self.c.post(f"/v2/projects/{p['id']}/thumbs", json={}).get_json()["thumbs"]
        self.assertEqual(sorted(t), sorted(s["id"] for s in p["shots"]["shots"]))
        self.assertTrue(all(v.startswith("data:image/jpeg;base64,") for v in t.values()))
        sid = p["shots"]["shots"][0]["id"]
        r = self.c.post(f"/v2/projects/{p['id']}/preview", json={"shot": sid, "time": "night"})
        self.assertTrue(r.get_json()["image"].startswith("data:image/png;base64,"))
        self.assertTrue(r.get_json()["thumb"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(self.c.post(f"/v2/projects/{p['id']}/preview", json={"shot": "s99"}).status_code, 404)
        self.assertEqual(self.c.post(f"/v2/projects/{p['id']}/preview", json={"shot": sid, "time": "teatime"}).status_code, 400)

    def test_night_preview_differs_from_day(self):
        import numpy as np
        from PIL import Image
        import io, base64
        p = self.planned()
        sid = p["shots"]["shots"][0]["id"]
        def px(**kw):
            d = self.c.post(f"/v2/projects/{p['id']}/preview", json=dict(shot=sid, **kw)).get_json()["image"].split(",", 1)[1]
            return np.asarray(Image.open(io.BytesIO(base64.b64decode(d))).convert("RGB")).astype(int)
        self.assertGreater(abs(px(time="day") - px(time="night")).mean(), 10)

    # ---- library
    def test_library_search_in_three_spellings(self):
        def ids(q, kind=""):
            return {a["id"] for a in self.c.get("/v2/assets", query_string={"q": q, "kind": kind}).get_json()["assets"]}
        self.assertIn("street", ids("gali"))   # Roman Urdu alias of the street location (P0 renamed gali -> street)
        self.assertIn("prop.tree", ids("ped"))
        self.assertIn("prop.tree", ids("درخت"))
        self.assertIn("chacha", ids("uncle", "character"))
        self.assertEqual(ids("zzzzqq"), set())
        self.assertTrue(all(a["kind"] == "location" for a in self.c.get("/v2/assets?kind=location").get_json()["assets"]))

    def test_project_assets_say_what_can_be_drawn(self):
        p = self.planned()
        edited = p["shots"]["shots"]
        edited[0].update(location="masjid", props=["prop.tree"])
        self.c.put(f"/v2/projects/{p['id']}/shots", json={"shots": edited})
        a = self.c.get(f"/v2/projects/{p['id']}/assets").get_json()
        by = {(x["kind"], x["id"]): x for x in a["assets"]}
        self.assertTrue(by[("character", "chacha")]["drawn"])
        self.assertFalse(by[("location", "masjid")]["drawn"])
        self.assertFalse(by[("prop", "prop.tree")]["drawn"])
        self.assertGreaterEqual(a["planned"], 2)

    # ---- render
    def wait(self, job_id, seconds=90):
        end = time.time() + seconds
        while time.time() < end:
            j = self.c.get(f"/status/{job_id}").get_json()
            if j["status"] != "processing":
                return j
            time.sleep(.2)
        self.fail("render did not finish")

    def test_render_then_cached_then_stale_after_an_edit(self):
        p = self.planned()
        body = {"voice": "silent", "size": [144, 256], "fps": 8, "duration": 6}
        j = self.wait(self.c.post(f"/v2/projects/{p['id']}/render", json=body).get_json()["job_id"])
        self.assertEqual(j["status"], "completed", j)
        self.assertTrue(os.path.getsize(j["output"]) > 1000)
        v = self.c.get(f"/v2/projects/{p['id']}").get_json()
        self.assertTrue(v["render"]["exists"])
        self.assertFalse(v["render"]["stale"])
        j2 = self.wait(self.c.post(f"/v2/projects/{p['id']}/render", json=body).get_json()["job_id"])
        self.assertTrue(j2["cached"])
        shots = v["shots"]["shots"]
        shots[0]["time"] = "night"
        self.c.put(f"/v2/projects/{p['id']}/shots", json={"shots": shots})
        self.assertTrue(self.c.get(f"/v2/projects/{p['id']}").get_json()["render"]["stale"])

    def test_render_validates_its_input(self):
        p = self.planned()
        url = f"/v2/projects/{p['id']}/render"
        for bad in ({"size": [10, 10]}, {"fps": 500}, {"look": "oil-painting"}, {"voice": "../../x"}, {"music": "/nope/none.mp3"},
                    {"voice": "eleven:abc123"}):
            self.assertEqual(self.c.post(url, json=bad).status_code, 400, bad)

    def _render_kwargs(self, body):
        p = self.planned()
        api.save_cfg({"eleven_api_key": "sk_test_auto_voice"})
        with patch.object(studio.pipeline, "render",
                          return_value={"status": "done", "output": os.path.join(tempfile.gettempdir(), "x.mp4"),
                                        "message": "done"}) as render:
            r = self.c.post(f"/v2/projects/{p['id']}/render", json=body)
            self.assertEqual(r.status_code, 200, r.get_json())
            self.wait(r.get_json()["job_id"])
        return render.call_args.kwargs

    def test_a_chosen_edge_voice_is_never_switched_to_elevenlabs(self):
        """Saved character voices must not silently spend ElevenLabs credits when the person chose another voice."""
        kwargs = self._render_kwargs({"voice": "ur-PK-AsadNeural", "speaker_voices": {
            "chacha": {"voice_id": "VoiceA12345", "model": "eleven_v3"}}})
        self.assertEqual(kwargs["voice"], "ur-PK-AsadNeural")
        self.assertNotIn("tts_cfg", kwargs)

    def test_elevenlabs_voice_uses_each_characters_own_voice(self):
        kwargs = self._render_kwargs({"voice": "eleven:VoiceZ12345", "speaker_voices": {
            "chacha": {"voice_id": "VoiceA12345", "model": "eleven_v3"},
            "gulu": {"voice_id": "VoiceB12345", "model": "eleven_v3"}}})
        routes = kwargs["tts_cfg"]["speaker_voices"]
        self.assertEqual(routes["gulu"]["voice_id"], "VoiceB12345")
        self.assertEqual(routes["chacha"]["voice_id"], "VoiceA12345")

    def test_render_needs_a_plan(self):
        p = self.make()
        self.assertEqual(self.c.post(f"/v2/projects/{p['id']}/render", json={}).status_code, 400)


    # ---- merged with the layered renderer + project format (P0)
    def test_drawn_comes_from_the_renderer_not_from_a_list(self):
        from PIL import Image
        from core import scene as scene_mod, storybook  # noqa: F401
        locs = lambda: {l["id"]: l["drawn"] for l in self.c.get("/v2/vocab").get_json()["locations"]}
        self.assertEqual({k for k, v in locs().items() if v}, set(scene_mod.painted_locations()))
        self.assertFalse(locs()["masjid"])
        try:   # a painter registered for 'masjid' shows up as drawn, in vocab and in the library, with no UI change
            scene_mod.register_location("masjid", lambda W, H, look: (Image.new("RGB", (W, H), (200, 30, 30)), None))
            self.assertTrue(locs()["masjid"])
            lib = {a["id"]: a["drawn"] for a in self.c.get("/v2/assets?kind=location").get_json()["assets"]}
            self.assertTrue(lib["masjid"])
        finally:
            scene_mod._PAINTERS.pop("masjid", None)
        self.assertFalse(locs()["masjid"])

    def test_shot_picture_shows_the_shots_own_location(self):
        import base64, io
        import numpy as np
        from PIL import Image
        from core import scene as scene_mod, storybook  # noqa: F401
        p = self.planned()
        shots = p["shots"]["shots"]
        sid = shots[0]["id"]

        def picture(loc):
            r = self.c.post(f"/v2/projects/{p['id']}/preview", json={"shot": sid, "location": loc, "captions": False}).get_json()
            return np.asarray(Image.open(io.BytesIO(base64.b64decode(r["image"].split(",", 1)[1]))).convert("RGB")).astype(int)

        before = picture("masjid")
        try:
            scene_mod.register_location("masjid", lambda W, H, look: (Image.new("RGB", (W, H), (200, 30, 30)), None))
            after = picture("masjid")
        finally:
            scene_mod._PAINTERS.pop("masjid", None)
        self.assertGreater(abs(after - before).mean(), 10)            # the red 'masjid' really is what is drawn
        self.assertGreater((after[..., 0] - after[..., 2]).mean(), (before[..., 0] - before[..., 2]).mean() + 20)

    def test_a_render_is_remembered_in_the_project_format(self):
        p = self.planned()
        body = {"voice": "silent", "size": [144, 256], "fps": 8, "duration": 6}
        j = self.wait(self.c.post(f"/v2/projects/{p['id']}/render", json=body).get_json()["job_id"])
        self.assertEqual(j["status"], "completed", j)
        import json
        from core.project import format as pfmt
        d = studio._dir(p["id"])
        info = pfmt.get_step_status(d, "render")
        self.assertEqual((info["out"], info["source"]), (j["output"], "engine"))
        self.assertTrue(info["plan"])                                   # the fingerprint that decides 'out of date'
        with open(os.path.join(d, "project.json"), encoding="utf-8") as f:
            self.assertNotIn("render", json.load(f))                    # no second, top-level copy of it
        self.assertTrue(self.c.get("/v2/projects").get_json()["projects"][0]["has_video"])

    def test_one_unreadable_project_does_not_hide_the_others(self):
        good, bad = self.make(name="Good"), self.make(name="Bad")
        with open(os.path.join(studio._dir(bad["id"]), "script.json"), "w", encoding="utf-8") as f:
            f.write('{"lines": [')
        rows = {r["id"]: r for r in self.c.get("/v2/projects").get_json()["projects"]}
        self.assertEqual(set(rows), {"Good", "Bad"})
        self.assertTrue(rows["Bad"].get("broken"))
        self.assertIn("cannot be read", rows["Bad"]["title"])
        r = self.c.get(f"/v2/projects/{bad['id']}")
        self.assertEqual(r.status_code, 400)
        self.assertIn("script.json", r.get_json()["error"])             # says which file, not a stack trace
        self.assertEqual(self.c.get(f"/v2/projects/{good['id']}").status_code, 200)

    def test_extra_urdu_spellings_of_the_cast_work(self):
        urdu = "چاچو: السلام علیکم!\nخالا: کیا حال ہے؟\nبچّہ: ٹھیک ہوں۔"
        p = self.c.post("/v2/projects", json={"script": urdu, "language": "Urdu (Urdu script)", "name": "spellings"}).get_json()
        self.assertEqual([l["speaker"] for l in p["script"]["lines"]], ["chacha", "khala", "gulu"])


if __name__ == "__main__":
    unittest.main()
