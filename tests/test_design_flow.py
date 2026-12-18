"""Director v2 (step 5) end to end with fakes: fake voices of known lengths, a fake director, a fake drawing AI.

The acceptance script is three narrated lines. The plan the fake director returns for it is the one of the task: a park in daylight with a
batting girl; a flying ball added; then a park in the evening rain with a boy on a bench, a girl seen from behind walking away and
shrinking, and a floating heart that swaps to a broken one on the last phrase. Mouths still, nobody drawn by the engine, the render as long
as the audio, the reviewer happy, every missing figure drawn once and found again on the second run.
"""
import json
import os
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from backend import api, studio
from core import ai, tts_eleven, voice_timing
from core.agents import pipeline, vocab
from core.assets import ai_props, figures, registry
from tests.test_director_v2 import TmpLibrary, prop_json, sketch
from tests.test_eleven import FakeNet, make_mp3
from tests.test_figures import BENCH, squash
from tests.test_voice_lines import video_seconds

KEY, NARR = "sk_test_key_12345678", "VoiceNarr123"
L1 = "Khelne ko wo toh... cricket ya kabaddi bhi khel sakti thi,"
L2 = "lekin uski himmat toh dekho..."
L3 = "ke tumhare dil ke sath... khel gayi."
SCRIPT = "\n".join((L1, L2, L3))
SECONDS = {L1: 2.6, L2: 1.9, L3: 2.4}                       # the known lengths of the fake voices


class LineNet(FakeNet):
    """An ElevenLabs whose clip is as long as that line's fake voice says."""
    def __init__(self):
        super().__init__()
        self.mp3s = {t: make_mp3(s) for t, s in SECONDS.items()}

    def __call__(self, method, url, headers, body=None, timeout=120):
        if "/v1/text-to-speech/" in url:
            self.calls.append({"method": method, "url": url, "headers": headers, "body": body})
            return 200, self.mp3s[body["text"]]
        return super().__call__(method, url, headers, body, timeout)


# ---- the fake AI that draws figures and props: it edits the reference shapes it is given, like a person would ------------
def faceless(shapes):
    head = figures.head_of(shapes)
    keep = [s for s in shapes if not figures.is_face_feature(s, head)]
    hair = next((s["c"] for s in shapes if s["t"] == "ellipse" and s["c"] != "skin" and s["cy"] < head[1] and s["rx"] >= 8), "black")
    return keep + [{"t": "ellipse", "cx": head[0], "cy": head[1] - 1, "rx": head[2] + .5, "ry": head[3] + 1, "c": hair}]


class People:
    def __init__(self):
        self.calls = []

    def __call__(self, system, user):
        self.calls.append(user)
        if "REFERENCE" not in user:                                         # a plain prop: a sketch with the asked name
            name = re.search(r"Draw this prop: (.*?)\.", user).group(1)
            return prop_json(sketch("pink" if "heart" in name else "orange"), name)
        base = next(shapes for shapes in (figures.base_shapes(b["id"])[0] for b in figures.bases())
                    if json.dumps(shapes, separators=(",", ":")) in user)
        pose = re.search(r"New pose: (.*)\.\n", user).group(1)
        if "holding bat" in pose:
            out = base + [{"t": "line", "pts": [[30.5, 66.5], [14, 26]], "w": 4, "c": "wood"}]
        elif "seated" in pose:
            out = squash(base, .8) + BENCH
        else:                                                                # seen from behind (walking away)
            out = faceless(base) + [{"t": "rect", "x": 36, "y": 52, "w": 28, "h": 24, "c": "brown", "r": 3}]
        return json.dumps({"name": "person", "tags": [], "size": "small", "shapes": out})


def acceptance_plan(lines, total):
    """What a good director answers for the acceptance script (the times come from the prompt it is given)."""
    (a1, b1), (a2, b2), (a3, b3) = [(r["start"], r["end"]) for r in lines]
    last_phrase = a3 + (b3 - a3) * L3.index("khel gayi") / len(L3)          # where "khel gayi" starts, by the share of the characters
    batting = {"id": "girl batting", "x": .5, "y": .86, "height": .34}
    shots = [
        {"line_ids": [1], "location": "park", "time": "day", "weather": "clear", "cast": [], "talk": False, "props": [batting],
         "why": "a girl swings a bat in the park"},
        {"line_ids": [2], "location": "park", "time": "day", "weather": "clear", "cast": [], "talk": False,
         "props": [dict(batting, x=.35), {"id": "flying ball", "height": .06, "shadow": False,
                                           "path": [{"t": a2, "x": .5, "y": .6}, {"t": (a2 + b2) / 2, "x": .68, "y": .4}, {"t": b2, "x": .9, "y": .6}]}],
         "why": "the ball flies after the hit"},
        {"line_ids": [3], "location": "park", "time": "evening", "weather": "rain", "cast": [], "talk": False,
         "props": [{"id": "boy on bench", "x": .24, "y": .88, "height": .3},
                   {"id": "girl walking away", "height": .3, "bob": .004,
                    "path": [{"t": a3, "x": .62, "y": .88, "scale": 1.0}, {"t": b3, "x": .86, "y": .66, "scale": .5}]},
                   {"id": "whole heart", "x": .5, "y": .35, "height": .09, "shadow": False, "bob": .006,
                    "swap": {"at": round(last_phrase, 3), "to": "broken heart"}}],
         "why": "he sits, she walks away, the heart breaks"}]
    needs = [{"name": "girl batting", "kind": "figure", "base": "school_girl", "pose": "holding:bat"},
             {"name": "boy on bench", "kind": "figure", "base": "school_boy", "pose": "seated"},
             {"name": "girl walking away", "kind": "figure", "base": "school_girl", "pose": "back+walking"},
             {"name": "flying ball", "kind": "prop"}, {"name": "whole heart", "kind": "prop"}, {"name": "broken heart", "kind": "prop"}]
    return {"mood": "sad", "cast": [{"id": "chacha", "role": "narrator"}], "needs": needs, "shots": shots}


class Director:
    """A fake director that reads the lines and their times from the prompt it is given, as the real one must."""
    def __init__(self, answer=acceptance_plan):
        self.prompts, self.answer = [], answer

    def __call__(self, cfg, system, user, max_tokens):
        self.prompts.append(user)
        lines = json.loads(re.search(r"Lines \([^)]*\):\n(\[.*?\])\n\nThe video lasts", user, re.S).group(1))
        total = float(re.search(r"lasts ([\d.]+) seconds", user).group(1))
        return json.dumps(self.answer([{"start": r["start"], "end": r["end"]} for r in lines], total))


class Flow(TmpLibrary):
    def setUp(self):
        super().setUp()
        t = self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        os.environ["STICKMAN_PROJECTS"] = os.path.join(t.name, "projects")
        self.net, self.people, self.director = LineNet(), People(), Director()
        self._cfg = api.CFG_FILE
        api.CFG_FILE = os.path.join(t.name, "config.json")
        for p in (patch.object(tts_eleven, "_request", self.net), patch.object(tts_eleven, "_sleep", lambda s: None),
                  patch.object(tts_eleven, "CACHE_DIR", os.path.join(t.name, "cache")),
                  patch.object(registry, "LIBRARY_ROOT", self.lib.name), patch.object(studio, "LIBRARY_ROOT", self.lib.name),
                  patch.object(ai, "ask", self.director),
                  patch.object(ai_props, "props_ask_fn", lambda cfg, max_tokens=1500: self.people)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: (setattr(api, "CFG_FILE", self._cfg), os.environ.pop("STICKMAN_PROJECTS", None)))
        self.c = api.app.test_client()
        self.c.post("/config", json={"eleven_api_key": KEY, "eleven_model": "eleven_v3", "provider": "gemini", "gemini_api_key": "good_key_1234"})

    def project(self, script=SCRIPT):
        pid = self.c.post("/v2/projects", json={"script": script, "language": "Roman Urdu", "name": "Park"}).get_json()["id"]
        self.c.put(f"/v2/projects/{pid}/voices", json={"narrator": NARR})
        return pid

    def folder(self, pid):
        return os.path.join(os.environ["STICKMAN_PROJECTS"], pid)

    def design(self, pid, voice="eleven:" + NARR):
        r = self.c.post(f"/v2/projects/{pid}/design", json={"voice": voice})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def speech(self):
        return [c for c in self.net.calls if "/v1/text-to-speech/" in c["url"]]


class Acceptance(Flow):
    def test_a_script_and_a_voice_become_a_finished_plan_a_render_as_long_as_the_audio_and_a_happy_reviewer(self):
        pid = self.project()
        out = self.design(pid)

        # 1. the voices were made once and the times are the clip lengths
        timing = load(os.path.join(self.folder(pid), "timing.json"))
        self.assertEqual((timing["source"], len(self.speech())), ("voices", 3))
        spans = [(r["start"], r["end"]) for r in timing["lines"]]
        self.assertEqual([round(b - a, 2) for a, b in spans], [2.6, 1.9, 2.4])
        self.assertAlmostEqual(spans[0][0], .4, places=3)
        self.assertGreater(spans[2][0] - spans[1][1], .4)                      # line 2 ends in "...": a longer pause before line 3

        # 2. the director saw those times, and the plan is the one of the task
        self.assertTrue(out["used_ai_director"])
        self.assertIn(f'"start":{spans[1][0]}', self.director.prompts[0].replace(" ", ""))
        shots = load(os.path.join(self.folder(pid), "shots.json"))["shots"]
        self.assertEqual([(s["location"], s["time"], s["weather"]) for s in shots],
                         [("park", "day", "clear"), ("park", "day", "clear"), ("park", "evening", "rain")])
        by_id = lambda s: {props_id(p): p for p in s["props"]}                   # noqa: E731
        s1, s2, s3 = (by_id(s) for s in shots)
        girl = "prop.school_girl_holding_bat"
        self.assertEqual(list(s1), [girl])                                      # shot 1: the batting girl
        self.assertEqual(set(s2) - set(s1), {vocab.resolve("prop", "flying ball")})   # shot 2 adds the flying ball
        walk, boy, heart = "prop.school_girl_seen_from_behind_walking", "prop.school_boy_seated", vocab.resolve("prop", "whole heart")
        self.assertEqual(set(s3), {boy, walk, heart})
        self.assertEqual([k["scale"] for k in s3[walk]["path"]], [1.0, .5])     # she walks away and shrinks
        self.assertEqual(s3[heart]["swap"]["to"], vocab.resolve("prop", "broken heart"))
        self.assertGreater(s3[heart]["swap"]["at"], spans[2][0])                # on the last phrase, not at the start of the line
        self.assertLess(s3[heart]["swap"]["at"], spans[2][1])
        self.assertTrue(all(s["talk"] is False and s["cast_present"] == [] and s["cast"] == [] for s in shots))   # mouths still, nobody else

        # 3. every missing thing was drawn once (3 figures, 3 props), through the fake AI, and saved
        self.assertEqual(sorted(a["how"] for a in out["assets"]), ["drawn"] * 3 + ["figure_drawn"] * 3)
        self.assertEqual(len(self.people.calls), 6)
        for pid_ in (girl, boy, walk):
            with open(os.path.join(self.lib.name, "props", pid_ + ".json"), encoding="utf-8") as f:
                m = json.load(f)
            self.assertEqual((m["source"], m["origin"]), ("vector", "generated"))
            self.assertTrue(m["params"]["base"] and m["params"]["pose"])

        # 4. the reviewer is happy
        review = load(os.path.join(self.folder(pid), "review.json"))
        self.assertTrue(review["ok"], review["issues"])
        self.assertEqual([i for i in review["issues"] if i["code"].startswith("prop_") or i["code"] in ("empty_shot", "caption_covers_figure")], [])

        # 5. the render is as long as the audio, and the engine got moving props and still mouths
        scenes = pipeline.to_engine_scenes(*[load(os.path.join(self.folder(pid), f)) for f in ("script.json", "shots.json")])
        self.assertTrue(all(sc.get("talk") is False and sc["cast_present"] == [] for sc in scenes))
        self.assertTrue(any(isinstance(p, dict) and p.get("swap") for p in scenes[2]["props"]))
        before = len(self.speech())
        res = pipeline.render(self.folder(pid), out=os.path.join(self.tmp.name, "v.mp4"), voice="eleven:" + NARR, size=(360, 640), fps=10,
                              tts_cfg=dict(api._eleven_cfg(api.load_cfg()), **studio._voice_cfg(self.folder(pid)), natural_timing=True))
        self.assertEqual(len(self.speech()), before)                            # the clips were cached: the render paid nothing
        self.assertAlmostEqual(video_seconds(res["output"]), timing["total"], delta=.15)
        if os.environ.get("KEEP_ACCEPTANCE_VIDEO"):                              # to look at the result: KEEP_ACCEPTANCE_VIDEO=/tmp/a.mp4
            import shutil
            shutil.copy(res["output"], os.environ["KEEP_ACCEPTANCE_VIDEO"])

    def test_the_second_run_draws_nothing_and_asks_the_drawing_ai_zero_times(self):
        first = self.design(self.project())
        drawn = len(self.people.calls)
        self.assertEqual(drawn, 6)
        second = self.design(self.project())
        self.assertEqual(len(self.people.calls), drawn)                         # zero new AI calls for drawing
        self.assertEqual([a["how"] for a in second["assets"]], ["figure_reused"] * 3)      # the three props are simply in the library now
        self.assertEqual(len(self.speech()), 3)                                 # and the voices came from the cache too
        self.assertTrue(second["used_ai_director"])
        shots = lambda pid: load(os.path.join(self.folder(pid), "shots.json"))["shots"]   # noqa: E731
        self.assertEqual([[props_id(p) for p in s["props"]] for s in shots(os.path.basename(self.folder(first["project"]["id"])))],
                         [[props_id(p) for p in s["props"]] for s in shots(second["project"]["id"])])


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def props_id(p):
    return p["id"] if isinstance(p, dict) else p


class Routes(Flow):
    def test_timing_is_made_read_and_belongs_to_one_script(self):
        pid = self.project()
        self.assertEqual(self.c.get(f"/v2/projects/{pid}/timing").get_json()["source"], "none")
        pipeline.run_step(self.folder(pid), "script")
        doc = self.c.post(f"/v2/projects/{pid}/timing", json={"voice": "eleven:" + NARR}).get_json()
        self.assertEqual((doc["source"], len(doc["lines"])), ("voices", 3))
        self.assertEqual(self.c.get(f"/v2/projects/{pid}/timing").get_json()["total"], doc["total"])
        self.assertNotIn(KEY, json.dumps(doc))
        script = load(os.path.join(self.folder(pid), "script.json"))
        script["lines"][0]["text"] = "Kuch aur kaha gaya."                      # the words changed: the old times are not this script's
        pipeline._write(self.folder(pid), "script.json", script)
        self.assertEqual(self.c.get(f"/v2/projects/{pid}/timing").get_json()["source"], "none")

    def test_the_estimate_needs_no_voices_and_says_so(self):
        pid = self.project()
        out = self.design(pid, "estimate")
        self.assertEqual((out["timing"]["source"], len(self.speech())), ("estimate", 0))
        self.assertTrue(any("estimate" in w for w in out["warnings"]))
        self.assertTrue(out["used_ai_director"])

    def test_a_voice_batch_that_hits_the_quota_stops_cleanly_and_says_which_lines_are_done(self):
        pid = self.project()
        real = self.net.__call__
        n = {"calls": 0}

        def limited(method, url, headers, body=None, timeout=120):
            if "/v1/text-to-speech/" in url:
                n["calls"] += 1
                if n["calls"] >= 3:
                    raise tts_eleven.ElevenError("quota exceeded", 429)
            return real(method, url, headers, body, timeout)
        with patch.object(tts_eleven, "_request", limited):
            r = self.c.post(f"/v2/projects/{pid}/design", json={"voice": "eleven:" + NARR})
        self.assertEqual(r.status_code, 429)
        self.assertEqual((r.get_json()["finished_lines"], r.get_json()["stopped_at_line"]), ([1, 2], 3))
        self.assertNotIn(KEY, json.dumps(r.get_json()))
        self.assertEqual(self.director.prompts, [])                              # no plan was made on half of the times

    def test_without_an_ai_the_simple_planner_is_used_and_the_person_is_told(self):
        self.c.post("/config", json={"gemini_api_key": "", "clear_gemini_api_key": True})
        out = self.design(self.project(), "estimate")
        self.assertFalse(out["used_ai_director"])
        self.assertEqual(out["shots"]["source"], "offline")
        self.assertTrue(any("simple planner" in w for w in out["warnings"]))
        self.assertTrue(out["project"]["shots"]["shots"])                        # and the video still has its shots

    def test_a_rate_limit_while_planning_falls_back_to_the_simple_planner_with_the_reason(self):
        def limited(cfg, system, user, max_tokens):
            raise RuntimeError("Gemini rate limit reached (429)")
        with patch.object(ai, "ask", limited):
            out = self.design(self.project(), "estimate")
        self.assertFalse(out["used_ai_director"])
        self.assertTrue(any("rate limit" in w and "simple planner" in w for w in out["warnings"]))
        self.assertEqual(out["review"]["status"], "done")

    def test_the_shots_stay_cached_until_the_times_change(self):
        pid = self.project()
        self.design(pid)
        d = self.folder(pid)
        self.assertEqual(pipeline.run_step(d, "shots")["status"], "cached")
        self.assertEqual(len(self.director.prompts), 1)
        script = load(os.path.join(d, "script.json"))
        pipeline.save_timing(d, voice_timing.estimate(script))                   # other times (the estimate) = the plan is out of date
        self.assertNotEqual(pipeline.run_step(d, "shots")["status"], "cached")

    def test_a_plan_without_exact_times_is_made_by_the_older_planner_as_before(self):
        pid = self.project()
        d = self.folder(pid)
        pipeline.run_step(d, "script")
        res = pipeline.run_step(d, "shots", ask_fn=lambda cfg, system, user, max_tokens: json.dumps(
            {"shots": [{"line_ids": [1, 2, 3], "location": "park", "props": ["prop.chair"]}]}))
        self.assertIn(res["source"], ("ai", "offline"))                          # v1 or the rules, never v2: there are no times
        self.assertNotEqual(res["source"], "ai-v2")


class Jobs(Flow):
    def wait(self, job_id):
        import time
        for _ in range(400):
            j = self.c.get(f"/status/{job_id}").get_json()
            if j["status"] != "processing":
                return j
            time.sleep(.05)
        self.fail("the job did not finish")

    def test_the_design_runs_as_a_job_with_progress_and_the_same_answer(self):
        pid = self.project()
        r = self.c.post(f"/v2/projects/{pid}/design", json={"voice": "eleven:" + NARR, "async": True})
        self.assertEqual(r.status_code, 200)
        job = self.wait(r.get_json()["job_id"])
        self.assertEqual((job["status"], job["progress"], job["error"]), ("completed", 100, None))
        self.assertTrue(job["result"]["used_ai_director"])
        self.assertEqual(len(job["result"]["project"]["shots"]["shots"]), 3)
        self.assertNotIn(KEY, json.dumps(job))

    def test_the_timing_job_reports_each_line_and_returns_the_times(self):
        pid = self.project()
        pipeline.run_step(self.folder(pid), "script")
        seen = []
        real = voice_timing.from_voices

        def spy(script, scenes, cfg, fallback, progress=None):
            return real(script, scenes, cfg, fallback, lambda f, m: (seen.append(m), progress(f, m)))
        with patch.object(voice_timing, "from_voices", spy):
            job = self.wait(self.c.post(f"/v2/projects/{pid}/timing", json={"voice": "eleven:" + NARR, "async": True}).get_json()["job_id"])
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["result"]["source"], "voices")
        self.assertTrue(any("1" in m for m in seen), seen)                      # the voices said which line they were on

    def test_a_stopped_batch_in_a_job_says_which_lines_are_finished(self):
        pid = self.project()
        real = self.net.__call__
        n = {"calls": 0}

        def limited(method, url, headers, body=None, timeout=120):
            if "/v1/text-to-speech/" in url:
                n["calls"] += 1
                if n["calls"] >= 3:
                    raise tts_eleven.ElevenError("quota exceeded", 429)
            return real(method, url, headers, body, timeout)
        with patch.object(tts_eleven, "_request", limited):
            job = self.wait(self.c.post(f"/v2/projects/{pid}/design", json={"voice": "eleven:" + NARR, "async": True}).get_json()["job_id"])
        self.assertEqual((job["status"], job["done_lines"], job["stopped_at_line"]), ("failed", [1, 2], 3))
        self.assertNotIn(KEY, json.dumps(job))

    def test_a_bad_voice_is_a_failed_job_not_a_crash(self):
        job = self.wait(self.c.post(f"/v2/projects/{self.project()}/design", json={"voice": "no spaces allowed!", "async": True}).get_json()["job_id"])
        self.assertEqual(job["status"], "failed")
        self.assertIn("Invalid voice", job["error"])


if __name__ == "__main__":
    unittest.main()
