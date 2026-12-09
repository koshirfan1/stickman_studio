"""Offline tests for core/project (format, atomic IO, .stk migration) and the pipeline bookkeeping built on it."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.agents import pipeline, schemas
from core.project import format as fmt

# the exact shape electron/renderer/app.js collectProject() saves
LEGACY = {
    "scenes": [
        {"text": "Barish ho rahi thi.", "theme": "rain", "pose": "excited", "speaker": 1},
        {"text": "Phir dhoop nikli.", "theme": "day", "pose": "normal", "speaker": 0},
        {"text": "", "theme": "day", "pose": "normal", "speaker": 0},   # empty scene: skipped
        {"text": "Raat ho gayi, kya karein?", "theme": "night", "pose": "question", "speaker": 2},
    ],
    "hashtags": ["#baarish", "chai"], "title": "Baarish", "sub": "Chai wali shaam", "topic": "baarish aur chai",
    "description": "ek chhoti kahani",
    "opts": {"lang": "Roman Urdu (Urdu in English letters)", "style": "Funny", "dur": "90", "custom": "75",
             "voice": "ur-PK-AsadNeural", "size": "1080x1920", "theme": "auto", "look": "storybook"},
}


class FormatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "p")

    def tearDown(self):
        self.tmp.cleanup()

    def test_init_validates_and_creates_the_layout(self):
        with self.assertRaises(ValueError):
            fmt.init_project(self.dir)
        with self.assertRaises(ValueError):
            fmt.init_project(self.dir, topic="x", minutes=0.01)
        with self.assertRaises(ValueError):
            fmt.init_project(self.dir, topic="x", mode="turbo")
        b = fmt.init_project(self.dir, topic="why cats purr")
        self.assertEqual(b["schema_version"], fmt.SCHEMA_VERSION)
        for name in ("brief.json", "project.json", "audio", "cache", "out"):
            self.assertTrue(os.path.exists(os.path.join(self.dir, name)), name)

    def test_saving_the_brief_again_keeps_step_status(self):
        fmt.init_project(self.dir, script="Subah bazaar mein.", use_ai=False)
        first = fmt.read_json(self.dir, "brief.json")["created_at"]
        pipeline.run_all(self.dir)
        steps_before = fmt.load_project(self.dir)["steps"]
        self.assertTrue(steps_before["script"]["hash"])
        fmt.init_project(self.dir, script="Subah bazaar mein.", use_ai=False, notes="changed note")
        state = fmt.load_project(self.dir)
        self.assertEqual(state["steps"]["shots"], steps_before["shots"])      # cache survived
        self.assertEqual(fmt.read_json(self.dir, "brief.json")["created_at"], first)
        # ...and only the step whose input changed is out of date
        st = pipeline.status(self.dir)
        self.assertEqual((st["script"]["state"], st["shots"]["state"], st["review"]["state"]), ("stale", "fresh", "fresh"))

    def test_corrupt_files_are_an_error_not_missing(self):
        fmt.init_project(self.dir, topic="x")
        self.assertIsNone(fmt.read_json(self.dir, "script.json"))
        self.assertEqual(fmt.read_json(self.dir, "script.json", {"a": 1}), {"a": 1})
        with open(os.path.join(self.dir, "script.json"), "w", encoding="utf-8") as f:
            f.write('{"lines": [')
        with self.assertRaises(fmt.ProjectFileError) as cm:
            fmt.read_json(self.dir, "script.json")
        self.assertIn("script.json", str(cm.exception))
        with self.assertRaises(ValueError):   # the UI layer catches ValueError and shows the message
            pipeline.run_step(self.dir, "shots")

    def test_atomic_write_never_loses_the_old_file(self):
        fmt.write_json(self.dir, "a.json", {"v": 1})
        with self.assertRaises(TypeError):
            fmt.write_json(self.dir, "a.json", {"v": object()})
        self.assertEqual(fmt.read_json(self.dir, "a.json"), {"v": 1})
        self.assertEqual([f for f in os.listdir(self.dir) if f.endswith(".tmp")], [])

    def test_old_project_json_is_upgraded_and_keeps_hashes(self):
        os.makedirs(self.dir)
        old = {"schema_version": 1, "steps": {"script": {"hash": "abc", "source": "user", "warnings": []}},
               "render": {"hash": "h1", "out": "/x/video.mp4", "message": "ok", "at": 5}}
        with open(os.path.join(self.dir, "project.json"), "w", encoding="utf-8") as f:
            json.dump(old, f)
        state = fmt.load_project(self.dir)
        self.assertEqual(state["schema_version"], fmt.SCHEMA_VERSION)
        self.assertEqual(state["steps"]["script"]["hash"], "abc")
        self.assertEqual(state["steps"]["render"]["out"], "/x/video.mp4")

    def test_list_projects(self):
        fmt.init_project(os.path.join(self.dir, "one"), topic="a")
        fmt.init_project(os.path.join(self.dir, "two"), topic="b")
        os.makedirs(os.path.join(self.dir, "not_a_project"))
        self.assertEqual([os.path.basename(p) for p in fmt.list_projects(self.dir)], ["one", "two"])
        self.assertEqual(fmt.list_projects("/no/such/dir"), [])


class StkMigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.stk = os.path.join(self.tmp.name, "old.stk")
        self.write(LEGACY)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, obj, text=None):
        with open(self.stk, "w", encoding="utf-8") as f:
            f.write(text if text is not None else json.dumps(obj, ensure_ascii=False))

    def test_real_shaped_file_keeps_its_settings(self):
        out = fmt.migrate_stk_file(self.stk)
        self.assertEqual(out, os.path.join(self.tmp.name, "old_v2"))
        b, s = fmt.read_json(out, "brief.json"), fmt.read_json(out, "script.json")
        self.assertEqual((b["language"], b["style"], b["minutes"], b["size"]),
                         ("Roman Urdu (Urdu in English letters)", "Funny", 1.5, [1080, 1920]))
        self.assertEqual(b["legacy_opts"]["voice"], "ur-PK-AsadNeural")
        self.assertEqual((s["title"], s["subtitle"], s["hashtags"]), ("Baarish", "Chai wali shaam", ["#baarish", "chai"]))
        self.assertEqual([(ln["id"], ln["speaker"]) for ln in s["lines"]], [(1, "gulu"), (2, "chacha"), (3, "khala")])
        self.assertTrue(b["script"].startswith("gulu: Barish ho rahi thi.\nPhir dhoop nikli.\nkhala: "))
        self.assertFalse(b["use_ai"])
        self.assertTrue(os.path.isdir(os.path.join(out, "out")))

    def test_custom_duration_and_word_count_fallback(self):
        legacy = json.loads(json.dumps(LEGACY))
        legacy["opts"].update(dur="0", custom="45")
        self.write(legacy)
        self.assertEqual(fmt.read_json(fmt.migrate_stk_file(self.stk, os.path.join(self.tmp.name, "a")), "brief.json")["minutes"], .75)
        legacy["opts"] = {}
        self.write(legacy)
        b = fmt.read_json(fmt.migrate_stk_file(self.stk, os.path.join(self.tmp.name, "b")), "brief.json")
        self.assertEqual((b["language"], b["size"]), ("English (UK)", [720, 1280]))
        self.assertGreaterEqual(b["minutes"], .2)

    def test_old_numeric_speakers_and_bad_values(self):
        legacy = {"scenes": [{"text": "a", "speaker": 7}, {"text": "b", "speaker": 99}, {"text": "c", "speaker": "x"}]}
        self.write(legacy)
        s = fmt.read_json(fmt.migrate_stk_file(self.stk), "script.json")
        self.assertEqual([ln["speaker"] for ln in s["lines"]], ["doctor", "chacha", "chacha"])

    def test_migrated_shots_are_valid_for_the_agents(self):
        out = fmt.migrate_stk_file(self.stk)
        script, shots = fmt.read_json(out, "script.json"), fmt.read_json(out, "shots.json")
        repairs = []
        fixed = schemas.normalize_shots(shots, script, repairs)
        self.assertEqual(repairs, [])
        self.assertEqual(fixed["shots"]["shots"], [{k: v for k, v in sh.items()} for sh in shots["shots"]])

    def test_old_projects_render_the_same_scenes(self):
        out = pipeline.import_stk(self.stk)
        scenes = pipeline.to_engine_scenes(fmt.read_json(out, "script.json"), fmt.read_json(out, "shots.json"))
        want = [(s["text"], s["theme"], s["pose"], s["speaker"]) for s in LEGACY["scenes"] if s["text"]]
        self.assertEqual([(s["text"], s["theme"], s["pose"], s["speaker"]) for s in scenes], want)

    def test_import_marks_converted_steps_fresh_and_run_all_keeps_them(self):
        out = pipeline.import_stk(self.stk)
        st = pipeline.status(out)
        self.assertEqual((st["script"]["state"], st["shots"]["state"], st["review"]["state"]), ("fresh", "fresh", "missing"))
        before = fmt.read_json(out, "shots.json")
        res = pipeline.run_all(out)
        self.assertEqual([res[k]["status"] for k in ("script", "shots", "review")], ["cached", "cached", "done"])
        self.assertEqual(fmt.read_json(out, "shots.json"), before)   # the conversion was not overwritten by a new plan
        self.assertEqual(res["shots"]["source"], "migrated")

    def test_bad_input_files(self):
        with self.assertRaises(FileNotFoundError):
            fmt.migrate_stk_file(os.path.join(self.tmp.name, "nope.stk"))
        self.write({"title": "no scenes"})
        with self.assertRaises(ValueError):
            fmt.migrate_stk_file(self.stk)
        self.write({"scenes": [{"text": " "}]})
        with self.assertRaises(ValueError):
            fmt.migrate_stk_file(self.stk)
        self.write(None, text="{ broken")
        with self.assertRaises(fmt.ProjectFileError):
            fmt.migrate_stk_file(self.stk)

    def test_never_overwrites_an_existing_project(self):
        self.write(LEGACY)
        fmt.migrate_stk_file(self.stk)
        with self.assertRaises(FileExistsError):
            fmt.migrate_stk_file(self.stk)


class PipelineBookkeepingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "proj")
        pipeline.init_project(self.dir, script="Subah bazaar mein shor tha.\nGulu: Ye kya hai?", use_ai=False)

    def tearDown(self):
        self.tmp.cleanup()

    def states(self):
        return {k: v["state"] for k, v in pipeline.status(self.dir).items()}

    def test_status_lifecycle(self):
        self.assertEqual(self.states(), {"script": "missing", "shots": "blocked", "review": "blocked"})
        pipeline.run_all(self.dir)
        self.assertEqual(set(self.states().values()), {"fresh"})

    def test_script_edit_makes_shots_stale_and_shot_edit_survives(self):
        pipeline.run_all(self.dir)
        script, _ = pipeline.save_script(self.dir, {"lines": [{"text": "Raat ko baarish thi.", "speaker": "chacha"},
                                                                {"text": "Kaun hai?", "speaker": "gulu"},
                                                                {"text": "Khatam.", "speaker": "batman"}]})
        self.assertEqual(script["lines"][2]["speaker"], "chacha")   # unknown speaker repaired
        st = pipeline.status(self.dir)
        self.assertEqual((st["script"]["state"], st["script"]["source"], st["shots"]["state"]), ("fresh", "edited", "stale"))
        with self.assertRaises(RuntimeError):   # plan no longer covers line 3
            pipeline.to_engine_scenes(pipeline.read(self.dir, "script.json"), pipeline.read(self.dir, "shots.json"))
        pipeline.run_step(self.dir, "shots")
        shots = pipeline.read(self.dir, "shots.json")
        self.assertEqual(shots["shots"][0]["weather"], "rain")
        shots["shots"][0]["location"] = "park"
        shots["shots"][0]["props"] = ["tree", "dragon"]
        saved, repairs = pipeline.save_shots(self.dir, shots)
        self.assertTrue(any("dragon" in r for r in repairs))
        self.assertEqual((saved["shots"][0]["location"], saved["shots"][0]["props"]), ("park", ["prop.tree"]))
        st = pipeline.status(self.dir)
        self.assertEqual((st["shots"]["state"], st["shots"]["source"], st["review"]["state"]), ("fresh", "edited", "stale"))
        self.assertEqual(pipeline.run_step(self.dir, "shots")["status"], "cached")

    def test_save_shots_needs_a_script(self):
        with self.assertRaises(RuntimeError):
            pipeline.save_shots(self.dir, {"shots": []})

    def test_render_is_cached_across_a_brief_resave(self):
        pipeline.run_all(self.dir)
        opts = dict(size=(128, 226), fps=6, duration=4)
        r = pipeline.render(self.dir, **opts)
        self.assertEqual(r["status"], "done")
        self.assertEqual(pipeline.render_info(self.dir)["out"], r["output"])
        pipeline.init_project(self.dir, script="Subah bazaar mein shor tha.\nGulu: Ye kya hai?", use_ai=False, notes="x")
        self.assertEqual(pipeline.render(self.dir, **opts)["status"], "cached")   # the brief re-save did not wipe it
        os.remove(r["output"])
        self.assertIsNone(pipeline.render_info(self.dir))
        self.assertEqual(pipeline.render(self.dir, **opts)["status"], "done")


if __name__ == "__main__":
    unittest.main()
