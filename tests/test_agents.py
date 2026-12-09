"""Offline tests for core/agents (no network, no models): vocab, schemas, retries, offline planner, reviewer, pipeline."""
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import ai
from core.agents import __main__ as agents_cli
from core.agents import director, llm, offline, pipeline, reviewer, schemas, script_writer, vocab


def script_of(*rows):
    return schemas.normalize_script({"lines": [{"text": t, "speaker": s} for t, s in rows]})


def fake_ask(*answers):
    """ask_fn that returns the given answers one by one (dicts are dumped to JSON) and counts calls."""
    calls = []

    def ask(cfg, system, user, max_tokens):
        calls.append(user)
        a = answers[min(len(calls), len(answers)) - 1]
        if isinstance(a, Exception):
            raise a
        return a if isinstance(a, str) else json.dumps(a, ensure_ascii=False)
    ask.calls = calls
    return ask


class VocabTests(unittest.TestCase):
    def test_resolve_roman_urdu_urdu_script_and_typos(self):
        self.assertEqual(vocab.resolve("location", "Gali"), "street")
        self.assertEqual(vocab.resolve("location", "بازار"), "bazaar")
        self.assertEqual(vocab.resolve("location", "bazar"), "bazaar")
        self.assertEqual(vocab.resolve("prop", "darakht"), "prop.tree")
        self.assertEqual(vocab.resolve("prop", "درخت"), "prop.tree")
        self.assertEqual(vocab.resolve("cast", "Khala Rukhsana"), "khala")
        self.assertIsNone(vocab.resolve("location", "spaceship"))
        self.assertIsNone(vocab.resolve("location", ""))

    def test_find_all_whole_words_in_order(self):
        self.assertEqual(vocab.find_all("location", "pehle school phir park gaye"), ["school", "park"])
        self.assertEqual(vocab.find_all("weather", "raat ko baarish thi"), ["rain"])
        self.assertEqual(vocab.find_all("time", "raat ko baarish thi"), ["night"])
        self.assertEqual(vocab.find_all("location", "scholarship"), [])   # 'school' must not match inside words

    def test_engine_mapping(self):
        self.assertEqual(vocab.to_engine_theme("evening", "rain"), "rain")
        self.assertEqual(vocab.to_engine_theme("night", "clear"), "night")
        self.assertEqual(vocab.to_engine_theme("morning", "fog"), "day")
        self.assertEqual(vocab.to_engine_pose("thinking"), "question")
        self.assertEqual(vocab.to_engine_pose("happy"), "excited")
        self.assertEqual(vocab.to_engine_pose("sad"), "normal")


class SchemaTests(unittest.TestCase):
    def test_script_text_speakers(self):
        s = schemas.parse_script_text("Gulu: Ye kya hai? Batao.\nChacha: Ped hai.\nNote: not a speaker\n\n")
        self.assertEqual([(ln["speaker"], ln["text"]) for ln in s["lines"]],
                         [("gulu", "Ye kya hai?"), ("gulu", "Batao."), ("chacha", "Ped hai."), ("chacha", "Note: not a speaker")])
        self.assertEqual([ln["id"] for ln in s["lines"]], [1, 2, 3, 4])
        custom = schemas.parse_script_text("Doctor: Patient theek hai?")
        self.assertEqual(custom["lines"][0]["speaker"], "doctor")

    def test_script_accepts_old_scene_shape_and_numeric_speaker(self):
        s = schemas.normalize_script({"scenes": [{"text": "hi", "speaker": 1}, "plain string"]})
        self.assertEqual([ln["speaker"] for ln in s["lines"]], ["gulu", "chacha"])

    def test_script_unknown_speaker_repaired(self):
        rep = []
        s = schemas.normalize_script({"lines": [{"text": "x", "speaker": "batman"}]}, rep)
        self.assertEqual(s["lines"][0]["speaker"], "chacha")
        self.assertTrue(rep)

    def test_script_empty_raises(self):
        for bad in ({}, {"lines": []}, {"lines": [{"text": "  "}]}, []):
            with self.assertRaises(schemas.SchemaError):
                schemas.normalize_script(bad)

    def test_shots_repairs_everything(self):
        script = script_of(("a", "chacha"), ("b", "gulu"), ("c", "gulu"), ("d", "chacha"))
        rep = []
        out = schemas.normalize_shots({
            "cast": [{"id": "chacha"}, {"id": "batman"}],
            "shots": [
                {"line_ids": [1, 2, 99], "location": "gali", "time": "raat", "weather": "baarish", "emotion": "khush",
                 "props": ["ped", "dragon", "mez", "chair", "bench", "chai"], "transition_in": "slide"},
                {"line_ids": [2, 3], "location": "spaceship"},   # line 2 already claimed
            ]}, script, rep)
        shots = out["shots"]["shots"]
        # lines 1 and 2 have different speakers -> split; line 4 had no shot -> added
        self.assertEqual([s["line_ids"] for s in shots], [[1], [2], [3], [4]])
        self.assertEqual([s["speaker"] for s in shots], ["chacha", "gulu", "gulu", "chacha"])
        self.assertEqual(shots[0]["location"], "street")
        self.assertEqual((shots[0]["time"], shots[0]["weather"], shots[0]["emotion"]), ("night", "rain", "happy"))
        self.assertEqual(shots[0]["props"], ["prop.tree", "prop.table", "prop.chair", "prop.bench"])
        self.assertTrue(all(s["speaker"] in s["cast_present"] for s in shots))
        self.assertEqual([s["id"] for s in shots], ["s01", "s02", "s03", "s04"])
        text = " ".join(rep)
        for expect in ("dragon", "batman", "spaceship", "line 4"):
            self.assertIn(expect, text)

    def test_transition_only_when_location_changes(self):
        script = script_of(("a", "chacha"), ("b", "chacha"), ("c", "chacha"))
        out = schemas.normalize_shots({"shots": [
            {"line_ids": [1], "location": "park", "transition_in": "fade"},
            {"line_ids": [2], "location": "park", "transition_in": "slide"},
            {"line_ids": [3], "location": "school", "transition_in": "slide"}]}, script)
        self.assertEqual([s["transition_in"] for s in out["shots"]["shots"]], ["cut", "cut", "slide"])

    def test_analysis_lists_cast_and_locations(self):
        script = script_of(("a", "chacha"), ("b", "gulu"))
        out = schemas.normalize_shots({"shots": [{"line_ids": [1], "location": "park"}, {"line_ids": [2], "location": "home"}]}, script)
        self.assertEqual(out["analysis"]["locations"], ["park", "home"])
        self.assertEqual([c["id"] for c in out["analysis"]["cast"]], ["chacha", "gulu"])

    def test_shots_garbage_raises(self):
        with self.assertRaises(schemas.SchemaError):
            schemas.normalize_shots([], script_of(("a", "chacha")))


class LlmTests(unittest.TestCase):
    def test_retry_with_error_then_success(self):
        ask = fake_ask("this is not json", {"lines": [{"text": "hello"}]})
        out = llm.call_json({}, "sys", "user", schemas.normalize_script, ask_fn=ask)
        self.assertEqual(out["lines"][0]["text"], "hello")
        self.assertEqual(len(ask.calls), 2)
        self.assertIn("invalid", ask.calls[1])

    def test_gives_up_after_two_retries(self):
        ask = fake_ask({"lines": []})
        with self.assertRaises(RuntimeError):
            llm.call_json({}, "sys", "user", schemas.normalize_script, ask_fn=ask)
        self.assertEqual(len(ask.calls), 3)

    def test_api_errors_are_not_retried(self):
        ask = fake_ask(ai.AIError("API key rejected", 401))
        with self.assertRaises(ai.AIError):
            llm.call_json({}, "sys", "user", schemas.normalize_script, ask_fn=ask)
        self.assertEqual(len(ask.calls), 1)

    def test_ai_available(self):
        self.assertFalse(llm.ai_available(None))
        self.assertFalse(llm.ai_available({"provider": "claude"}))
        self.assertTrue(llm.ai_available({"provider": "claude", "api_key": "k"}))
        self.assertFalse(llm.ai_available({"provider": "groq"}))
        self.assertTrue(llm.ai_available({"provider": "groq", "groq_api_key": "a b"}))
        self.assertTrue(llm.ai_available({"provider": "ollama"}))


class AgentTests(unittest.TestCase):
    def test_script_writer(self):
        ask = fake_ask({"title": "Cats", "lines": [{"text": "Cats purr.", "speaker": "chacha"}, {"text": "Why?", "speaker": "gulu"}],
                        "hashtags": ["cats", "#fun"]})
        s = script_writer.write({}, "why cats purr", minutes=.5, language="Roman Urdu (Urdu in English letters)", ask_fn=ask)
        self.assertEqual(s["lines"][1]["speaker"], "gulu")
        self.assertEqual(s["hashtags"], ["#cats", "#fun"])
        self.assertIn("Roman Urdu", ask.calls[0])

    def test_director_repairs_and_prompt_budget(self):
        script = script_of(("Ek raat gali mein", "chacha"), ("Kaun hai?", "gulu"))
        ask = fake_ask({"cast": [{"id": "chacha", "role": "narrator"}], "mood": "mystery",
                        "shots": [{"line_ids": [1], "location": "gali", "time": "night", "props": ["lamp post", "unicorn"]}]})
        out = director.plan({}, script, ask_fn=ask)
        shots = out["shots"]["shots"]
        self.assertEqual(len(shots), 2)   # line 2 had no shot
        self.assertEqual(shots[0]["props"], ["prop.lamp_post"])
        self.assertTrue(any("unicorn" in r for r in out["repairs"]))
        # Groq's free tier has a small token budget: prompt for a 14-line script must stay small
        big = script_of(*[("Yeh ek lambi si line hai jo bolne mein kaafi waqt legi.", "chacha")] * 14)
        ask2 = fake_ask({"shots": []}, {"shots": []}, {"shots": []})
        try:
            director.plan({}, big, ask_fn=ask2)
        except RuntimeError:
            pass
        self.assertLess(len(ask2.calls[0].encode("utf-8")) // 3, 2500)

    def test_offline_planner(self):
        script = schemas.parse_script_text(
            "Subah bazaar mein shor tha.\nGulu: Ye kya hai? Ye ped itna bara kyun hai?\nKhala: Baarish ho rahi hai, ghar chalo!\nGulu: Mujhe dar lag raha hai.")
        out = offline.plan(script)
        shots = out["shots"]["shots"]
        self.assertEqual(shots[0]["location"], "bazaar")
        self.assertEqual(shots[0]["time"], "morning")
        self.assertEqual(shots[1]["line_ids"], [2, 3])           # same speaker + same mood merged
        self.assertEqual(shots[1]["emotion"], "thinking")
        self.assertIn("prop.tree", shots[1]["props"])
        self.assertEqual(shots[2]["weather"], "rain")
        self.assertEqual(shots[2]["location"], "home")
        self.assertEqual(shots[3]["location"], "home")           # sticky
        self.assertEqual(shots[3]["emotion"], "scared")
        self.assertEqual(shots[2]["transition_in"], "fade")
        self.assertTrue(reviewer.review(script, out["shots"])["ok"])


class ReviewerTests(unittest.TestCase):
    def test_flags_problems(self):
        script = script_of(("word " * 30, "chacha"), ("b", "gulu"))
        good = schemas.normalize_shots({"shots": [{"line_ids": [1]}, {"line_ids": [2]}]}, script)["shots"]
        rep = reviewer.review(script, good)
        self.assertTrue(rep["ok"])
        self.assertTrue(any("Long caption" in i["message"] for i in rep["issues"]))
        broken = json.loads(json.dumps(good))
        broken["shots"].pop()                        # line 2 lost its shot
        broken["shots"][0]["cast_present"] = ["gulu"]  # speaker not visible
        rep = reviewer.review(script, broken)
        self.assertFalse(rep["ok"])
        msgs = " ".join(i["message"] for i in rep["issues"])
        self.assertIn("Lines without a shot", msgs)
        self.assertIn("speaker is not in the shot", msgs)

    def test_jumpy_locations_warn(self):
        rows = [("l", "chacha")] * 6
        script = script_of(*rows)
        locs = ["park", "home", "park", "home", "park", "home"]
        shots = schemas.normalize_shots({"shots": [{"line_ids": [i + 1], "location": l} for i, l in enumerate(locs)]}, script)["shots"]
        self.assertTrue(any("jumpy" in i["message"] for i in reviewer.review(script, shots)["issues"]))


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "proj")

    def tearDown(self):
        self.tmp.cleanup()

    def test_full_run_with_own_script_offline_and_cache(self):
        pipeline.init_project(self.dir, script="Subah gali mein.\nGulu: Kya hua?", use_ai=False)
        first = pipeline.run_all(self.dir)
        self.assertEqual([r["status"] for r in first.values()], ["done"] * 3)
        self.assertEqual(first["script"]["source"], "user")
        self.assertEqual(first["shots"]["source"], "offline")
        for f in ("brief", "script", "analysis", "shots", "review", "project"):
            self.assertTrue(os.path.exists(os.path.join(self.dir, f + ".json")), f)
        again = pipeline.run_all(self.dir)
        self.assertEqual([r["status"] for r in again.values()], ["cached"] * 3)
        forced = pipeline.run_step(self.dir, "shots", force=True)
        self.assertEqual(forced["status"], "done")

    def test_editing_a_file_reruns_only_what_depends_on_it(self):
        pipeline.init_project(self.dir, script="Ek.\nDo.", use_ai=False)
        pipeline.run_all(self.dir)
        # person edits the shot plan by hand: shots stay as edited, only the review re-runs
        shots = pipeline.read(self.dir, "shots.json")
        shots["shots"][0]["emotion"] = "sad"
        pipeline._write(self.dir, "shots.json", shots)
        res = pipeline.run_all(self.dir)
        self.assertEqual({k: r["status"] for k, r in res.items()}, {"script": "cached", "shots": "cached", "review": "done"})
        self.assertEqual(pipeline.read(self.dir, "shots.json")["shots"][0]["emotion"], "sad")
        # person edits a script line: script is NOT rewritten, shots + review are re-planned
        script = pipeline.read(self.dir, "script.json")
        script["lines"][0]["text"] = "Raat ko baarish thi."
        pipeline._write(self.dir, "script.json", script)
        res = pipeline.run_all(self.dir)
        self.assertEqual({k: r["status"] for k, r in res.items()}, {"script": "cached", "shots": "done", "review": "done"})
        self.assertEqual(pipeline.read(self.dir, "shots.json")["shots"][0]["weather"], "rain")

    def test_ai_script_and_plan(self):
        ask = fake_ask({"lines": [{"text": "Raat ko gali mein.", "speaker": "chacha"}, {"text": "Kaun hai?", "speaker": "gulu"}]},
                       {"shots": [{"line_ids": [1, 2], "location": "street", "time": "night"}]})
        pipeline.init_project(self.dir, topic="darawni raat")
        res = pipeline.run_all(self.dir, cfg={}, ask_fn=ask)
        self.assertEqual((res["script"]["source"], res["shots"]["source"]), ("ai", "ai"))
        shots = pipeline.read(self.dir, "shots.json")["shots"]
        self.assertEqual([s["speaker"] for s in shots], ["chacha", "gulu"])   # AI merged them, speakers split again
        self.assertEqual(len(ask.calls), 2)

    def test_ai_failure_falls_back_to_offline(self):
        pipeline.init_project(self.dir, script="Subah bazaar mein.", use_ai=True)
        ask = fake_ask(RuntimeError("Cannot reach the AI service"))
        res = pipeline.run_all(self.dir, cfg={}, ask_fn=ask)
        self.assertEqual(res["shots"]["source"], "offline")
        self.assertTrue(any("offline planner" in w for w in res["shots"]["warnings"]))
        self.assertEqual(pipeline.read(self.dir, "shots.json")["shots"][0]["location"], "bazaar")

    def test_topic_without_ai_gives_clear_error(self):
        pipeline.init_project(self.dir, topic="something")
        with self.assertRaises(RuntimeError) as cm:
            pipeline.run_step(self.dir, "script", cfg={})
        self.assertIn("own script", str(cm.exception))

    def test_validation_and_order(self):
        with self.assertRaises(ValueError):
            pipeline.init_project(self.dir)
        with self.assertRaises(ValueError):
            pipeline.init_project(self.dir, topic="x", minutes=0)
        with self.assertRaises(RuntimeError):
            pipeline.run_step(self.dir, "script")            # no brief yet
        pipeline.init_project(self.dir, script="Hi.", use_ai=False)
        with self.assertRaises(RuntimeError):
            pipeline.run_step(self.dir, "shots")             # script step not run
        with self.assertRaises(ValueError):
            pipeline.run_step(self.dir, "render")

    def test_unicode_survives_and_no_temp_files_left(self):
        pipeline.init_project(self.dir, script="صبح بازار میں شور تھا۔ گلو: یہ کیا ہے؟", use_ai=False)
        pipeline.run_all(self.dir)
        with open(os.path.join(self.dir, "script.json"), encoding="utf-8") as f:
            raw = f.read()
        self.assertIn("بازار", raw)
        self.assertEqual(pipeline.read(self.dir, "shots.json")["shots"][0]["location"], "bazaar")
        self.assertFalse([f for f in os.listdir(self.dir) if f.endswith(".tmp")])

    def test_engine_scenes_bridge(self):
        pipeline.init_project(self.dir, script="Raat ko baarish thi.\nGulu: Ye kya hai?\nKhala: Wah!", use_ai=False)
        pipeline.run_all(self.dir)
        scenes = pipeline.to_engine_scenes(pipeline.read(self.dir, "script.json"), pipeline.read(self.dir, "shots.json"))
        self.assertEqual([s["speaker"] for s in scenes], [0, 1, 2])
        self.assertEqual(scenes[0]["theme"], "rain")
        self.assertEqual(scenes[1]["pose"], "question")
        self.assertTrue(all(set(s) in (
            {"text", "theme", "pose", "speaker", "speaker_id", "location", "time", "weather"},
            {"text", "theme", "pose", "speaker", "speaker_id", "location", "time", "weather", "cast_present"},
        ) for s in scenes))

    def test_engine_scenes_keep_custom_characters_for_rendering(self):
        script = {"lines": [{"id": 1, "text": "Doctor:", "speaker": "doctor"}]}
        shots = {"shots": [{"line_ids": [1], "speaker": "doctor", "cast_present": ["doctor", "chacha"],
                            "location": "hospital", "time": "day", "weather": "clear", "emotion": "neutral"}]}
        scenes = pipeline.to_engine_scenes(script, shots)
        self.assertEqual(scenes[0]["speaker"], list(vocab.CAST).index("doctor"))
        self.assertEqual(scenes[0]["cast_present"], ["doctor", "chacha"])

    def test_cli_offline(self):
        p = os.path.join(self.tmp.name, "s.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write("Subah school mein.\nGulu: Kya hai?")
        self.assertEqual(agents_cli.main([self.dir, "--script-file", p, "--offline"]), 0)
        self.assertEqual(pipeline.read(self.dir, "shots.json")["shots"][0]["location"], "school")


class RenderTests(unittest.TestCase):
    OPTS = dict(size=(128, 226), fps=6, duration=4)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "proj")
        pipeline.init_project(self.dir, script="Raat ko baarish thi.\nGulu: Ye kya hai?\nKhala: Wah!", use_ai=False)
        pipeline.run_all(self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def test_render_cache_and_rerender_on_change(self):
        seen = []
        r = pipeline.render(self.dir, progress=lambda f, m: seen.append(f), **self.OPTS)
        self.assertEqual(r["status"], "done")
        self.assertEqual(r["output"], os.path.join(os.path.abspath(self.dir), "out", "video.mp4"))
        with open(r["output"], "rb") as f:
            self.assertEqual(f.read(12)[4:8], b"ftyp")   # a real MP4
        self.assertTrue(seen and seen[-1] == 1.0)
        mtime = os.path.getmtime(r["output"])
        self.assertEqual(pipeline.render(self.dir, **self.OPTS)["status"], "cached")
        self.assertEqual(os.path.getmtime(r["output"]), mtime)
        # a different option or an edited plan renders again
        self.assertEqual(pipeline.render(self.dir, look="stickman", **self.OPTS)["status"], "done")
        shots = pipeline.read(self.dir, "shots.json")
        shots["shots"][0]["emotion"] = "happy"
        pipeline._write(self.dir, "shots.json", shots)
        self.assertEqual(pipeline.render(self.dir, look="stickman", **self.OPTS)["status"], "done")
        self.assertEqual(pipeline.render(self.dir, look="stickman", force=True, **self.OPTS)["status"], "done")

    def test_changing_character_voice_assignments_invalidates_render_cache(self):
        routes = {
            "chacha": {"voice_id": "VoiceA12345", "model": "eleven_v3"},
            "gulu": {"voice_id": "VoiceB12345", "model": "eleven_v3"},
        }

        def fake_generate(script, out, **kwargs):
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with open(out, "wb") as f:
                f.write(b"video")
            return out, "done"

        with patch("core.engine.generate", side_effect=fake_generate) as generate:
            cfg = {"api_key": "test-key", "model": "eleven_v3", "speaker_voices": routes}
            first = pipeline.render(self.dir, voice="eleven:VoiceA12345", tts_cfg=cfg, **self.OPTS)
            unchanged = pipeline.render(self.dir, voice="eleven:VoiceA12345", tts_cfg=cfg, **self.OPTS)
            routes["gulu"] = {"voice_id": "VoiceC12345", "model": "eleven_v3"}
            changed = pipeline.render(self.dir, voice="eleven:VoiceA12345", tts_cfg=cfg, **self.OPTS)

        self.assertEqual((first["status"], unchanged["status"], changed["status"]), ("done", "cached", "done"))
        self.assertEqual(generate.call_count, 2)

    def test_render_needs_a_plan_and_custom_output_path(self):
        empty = os.path.join(self.tmp.name, "empty")
        pipeline.init_project(empty, script="Hi.", use_ai=False)
        with self.assertRaises(RuntimeError):
            pipeline.render(empty, **self.OPTS)
        out = os.path.join(self.tmp.name, "x", "mine.mp4")
        self.assertEqual(pipeline.render(self.dir, out=out, **self.OPTS)["output"], out)
        self.assertTrue(os.path.getsize(out) > 0)

    def test_cli_render(self):
        out = os.path.join(self.tmp.name, "cli.mp4")
        self.assertEqual(agents_cli.main([self.dir, "--render", out, "--size", "128x226", "--fps", "6", "--duration", "4"]), 0)
        self.assertTrue(os.path.getsize(out) > 0)


if __name__ == "__main__":
    unittest.main()
