"""Comedy mode, step 4: `style: "comedy"`. Words for the script writer and the Director, validation with one redraw, the Reviewer's
checks, the offline fallback, and the whole thing end to end with a fake AI. No network, no real voices."""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import comedy, engine, fx, sfx, voice_timing
from core.agents import asset_builder, director_v2, offline, pipeline, reviewer, schemas, script_writer
from tests.test_director_v2 import AskLog, TmpLibrary, plan_json, script, timing_of

SC = script("Pehli baat.", "Doosri baat.", "Teesri baat.")
TM = timing_of(SC, [(.4, 2.0), (2.5, 4.0), (4.5, 6.0)], 6.35)
DRAWN = {"cast": set(), "location": {"park"}, "prop": {"prop.bench", "prop.chair"}}


def shot(ids, **extra):
    return dict({"line_ids": ids, "location": "park", "time": "day", "weather": "clear", "cast": [], "talk": False,
                 "props": ["prop.bench"], "why": "x"}, **extra)


GAGS = [shot([1]),
        shot([2], fx=[{"type": "punch", "at": 2.6, "scale": 1.4}, {"type": "label", "text": "WAIT WHAT?", "at": 2.8}],
             sfx=[{"id": "boing", "at": 2.6}], props=[{"id": "prop.sign", "text": "SALE", "x": .75, "y": .7, "height": .2}]),
        shot([3], fx=[{"type": "shake", "at": 4.6, "amp": .02}], sfx=[{"id": "thud", "at": 4.6, "vol": .9}])]


class Words(unittest.TestCase):
    def test_which_styles_are_comedy(self):
        self.assertTrue(all(comedy.is_comedy(s) for s in ("comedy", "Comedy", " COMEDY ")))
        self.assertFalse(any(comedy.is_comedy(s) for s in ("Storytelling", "", None, "comedy drama", 5)))

    def test_the_script_writer_gets_the_comedy_structure_only_for_comedy(self):
        seen = []
        def ask(cfg, system, user, max_tokens):
            seen.append(user)
            return json.dumps({"title": "T", "subtitle": "S", "lines": [{"text": "Hello", "speaker": "chacha"}]})
        script_writer.write({}, "a cat", style="comedy", ask_fn=ask)
        script_writer.write({}, "a cat", style="Storytelling", ask_fn=ask)
        self.assertIn("hook", seen[0]); self.assertIn("last punchline", seen[0]); self.assertIn("escalat", seen[0])
        self.assertNotIn("punchline", seen[1])

    def test_the_director_is_told_the_real_vocabulary_for_comedy_only(self):
        on, off = (director_v2.build_prompt(SC, TM, style=s) for s in ("comedy", "Storytelling"))
        self.assertNotIn("sfx", off); self.assertNotIn("prop.sign", off)
        for word in sfx.IDS + ("punch", "shake", "label", "prop.sign", "START OF THE VIDEO"):
            self.assertIn(word, on)
        self.assertIn(str(fx.PUNCH_SCALE[1]), on)
        self.assertEqual(director_v2.build_prompt(SC, TM), off)                      # no style: the prompt is exactly as before


class Plan(TmpLibrary):
    def run_plan(self, ai, style="comedy"):
        return director_v2.plan({}, SC, TM, None, ask_fn=ai, builder=asset_builder.Builder(self.lib.name, None, drawn=set()), style=style)

    def test_comedy_fields_are_kept_and_a_sign_is_not_a_need(self):
        self.assertEqual(director_v2.needs_of({"shots": GAGS}), [])
        out = self.run_plan(AskLog(plan_json(GAGS)))
        shots = out["shots"]["shots"]
        self.assertEqual(shots[1]["sfx"], [{"id": "boing", "at": 2.6}])
        self.assertEqual([f["type"] for f in shots[1]["fx"]], ["punch", "label"])
        self.assertEqual(shots[2]["fx"][0]["type"], "shake")
        self.assertEqual(shots[1]["props"][0]["text"], "SALE")
        self.assertEqual(out["assets"], [])                                           # nothing was asked to be drawn

    def test_only_the_vocabulary_survives(self):
        bad = [shot([1], sfx=[{"id": "laser", "at": 1.0}, {"id": "pop", "at": 1.0}], fx=[{"type": "explode", "at": 1.0}]), GAGS[1], GAGS[2]]
        out = self.run_plan(AskLog(plan_json(bad)))
        self.assertEqual(out["shots"]["shots"][0]["sfx"], [{"id": "pop", "at": 1.0}])
        self.assertNotIn("fx", out["shots"]["shots"][0])
        self.assertTrue(any("laser" in r for r in out["repairs"]) and any("explode" in r for r in out["repairs"]))

    def test_without_the_comedy_style_the_effects_are_left_out_with_a_note(self):
        out = self.run_plan(AskLog(plan_json(GAGS)), style="Storytelling")
        self.assertTrue(all("sfx" not in s and "fx" not in s for s in out["shots"]["shots"]))
        self.assertTrue(any("not comedy" in r for r in out["repairs"]))
        self.assertEqual(out["shots"]["shots"][1]["props"][0]["text"], "SALE")        # a sign is an ordinary prop: it stays

    def test_a_time_outside_the_shot_goes_back_once_then_is_moved(self):
        late = [GAGS[0], dict(GAGS[1], sfx=[{"id": "boing", "at": 5.5}]), GAGS[2]]
        ai = AskLog(plan_json(late), plan_json(GAGS))
        out = self.run_plan(ai)
        self.assertEqual(len(ai.prompts), 2)
        self.assertIn("boing", ai.prompts[1][1]); self.assertIn("5.5", ai.prompts[1][1]); self.assertIn("keep every 'at' inside the shot", ai.prompts[1][1])
        self.assertEqual(out["shots"]["shots"][1]["sfx"], [{"id": "boing", "at": 2.6}])
        stubborn = self.run_plan(AskLog(plan_json(late), plan_json(late)))
        self.assertEqual(stubborn["shots"]["shots"][1]["sfx"], [{"id": "boing", "at": 4.45}])    # pulled to the end of its shot's picture (the next shot starts at 4.5)
        self.assertTrue(any("boing" in r and "moved" in r for r in stubborn["repairs"]))

    def test_the_offline_planner_never_adds_effects(self):
        shots = offline.plan(SC)["shots"]["shots"]
        self.assertTrue(all("sfx" not in s and "fx" not in s for s in shots))
        self.assertEqual(shots, offline.plan(SC)["shots"]["shots"])


class Review(unittest.TestCase):
    def check(self, shots, style="comedy", timing=TM):
        doc = schemas.normalize_shots({"shots": shots}, SC)["shots"]
        return reviewer.review(SC, doc, DRAWN, timing=timing, style=style)

    codes = staticmethod(lambda rep: [i["code"] for i in rep["issues"]])

    def test_a_good_comedy_plan_has_nothing_to_report(self):
        rep = self.check(GAGS)
        self.assertTrue(rep["ok"])
        self.assertFalse({"effect_outside_shot", "too_many_effects", "comedy_no_gags", "comedy_effects_everywhere"} & set(self.codes(rep)), rep["issues"])

    def test_a_comedy_with_no_gags_is_told_so_but_other_styles_are_not(self):
        plain = [shot([1]), shot([2]), shot([3])]
        self.assertIn("comedy_no_gags", self.codes(self.check(plain)))
        self.assertNotIn("comedy_no_gags", self.codes(self.check(plain, style="Storytelling")))
        self.assertNotIn("comedy_no_gags", self.codes(reviewer.review(SC, schemas.normalize_shots({"shots": plain}, SC)["shots"], DRAWN, timing=TM)))

    def test_an_effect_on_every_shot_is_told_so(self):
        sc4 = script("a.", "b.", "c.", "d.")
        shots = [shot([i], sfx=[{"id": "pop", "at": .5 + i}]) for i in (1, 2, 3, 4)]
        doc = schemas.normalize_shots({"shots": shots}, sc4)["shots"]
        self.assertIn("comedy_effects_everywhere", self.codes(reviewer.review(sc4, doc, DRAWN, style="comedy")))

    def test_effects_outside_their_shot_and_crowded_shots_are_reported(self):
        crowded = shot([1], sfx=[{"id": "pop", "at": .5}, {"id": "ding", "at": .6}, {"id": "gasp", "at": .7}],
                       fx=[{"type": "punch", "at": .5}, {"type": "shake", "at": .6}])
        late = shot([2], fx=[{"type": "punch", "at": 5.0}])
        rep = self.check([crowded, late, GAGS[2]])
        self.assertIn("too_many_effects", self.codes(rep))
        row = next(i for i in rep["issues"] if i["code"] == "effect_outside_shot")
        self.assertIn("punch", row["message"]); self.assertIn("left out", row["message"])


class Inputs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.d = os.path.join(self.tmp.name, "p")

    def hashes(self, **kw):
        pipeline.init_project(self.d, script="Chacha: Salam.\nGulu: Kya haal?", **kw)
        pipeline.run_step(self.d, "script")
        return {s: pipeline._inputs(self.d, s)[1] for s in ("script", "shots")} | {"brief": pipeline._inputs(self.d, "shots")[0]["style"]}

    def test_the_style_changes_the_plan_inputs_only_for_comedy(self):
        a = self.hashes(style="Storytelling")
        b = self.hashes(style="Drama")
        c = self.hashes(style="comedy")
        self.assertEqual(a["shots"], b["shots"])                                      # other styles: the shots step is unchanged
        self.assertNotEqual(a["shots"], c["shots"])                                   # comedy: a different plan, so re-plan
        self.assertNotEqual(a["script"], c["script"])


class EndToEnd(TmpLibrary):
    """A 3-line comedy: punch + boing on line 2, shake + thud on line 3, a SALE sign in shot 2."""
    def test_plan_review_render(self):
        d = os.path.join(tempfile.mkdtemp(), "p")
        pipeline.init_project(d, script="Chacha: Pehli baat yeh hai ji.\nChacha: Doosri baat yeh hai ji.\nChacha: Teesri baat yeh hai ji.", style="comedy")
        pipeline.run_step(d, "script")
        script_doc = pipeline.read(d, "script.json")
        duration = 9.0
        timing = pipeline.save_timing(d, voice_timing.estimate(script_doc, duration))             # the silent render's own split of the time
        win = voice_timing.shot_windows([{"id": "s01", "line_ids": [1]}, {"id": "s02", "line_ids": [2]}, {"id": "s03", "line_ids": [3]}], timing)
        t2, t3 = win["s02"][0] + .3, win["s03"][0] + .3
        plan = [shot([1]),
                shot([2], fx=[{"type": "punch", "at": t2, "scale": 1.4}], sfx=[{"id": "boing", "at": t2}],
                     props=[{"id": "prop.sign", "text": "SALE", "x": .75, "y": .7, "height": .2}]),
                shot([3], fx=[{"type": "shake", "at": t3, "amp": .02}], sfx=[{"id": "thud", "at": t3, "vol": 1.0}])]
        out = director_v2.plan({}, script_doc, timing, None, ask_fn=AskLog(plan_json(plan)),
                               builder=asset_builder.Builder(self.lib.name, None, drawn=set()), style="comedy")
        self.assertEqual(out["repairs"], [])
        pipeline.save_shots(d, out["shots"])
        rev = pipeline.run_step(d, "review", force=True)
        self.assertTrue(pipeline.read(d, "review.json")["ok"], rev)
        self.assertNotIn("comedy_no_gags", [i["code"] for i in pipeline.read(d, "review.json")["issues"]])

        outs = []
        for name in ("a.mp4", "b.mp4"):
            p = os.path.join(os.path.dirname(d), name)
            with patch.object(sfx, "ROOT", os.path.join(os.path.dirname(d), "sfx")):
                res = pipeline.render(d, out=p, voice="silent", size=(144, 256), fps=10, duration=duration, force=True)
            self.assertEqual(res["status"], "done")
            outs.append(p)
        ff = engine.ffmpeg_exe()
        probe = lambda p, s: float(subprocess.run([shutil.which("ffprobe") or ff.replace("ffmpeg", "ffprobe"), "-v", "error", "-select_streams", s, "-show_entries",
                                                    "stream=duration", "-of", "csv=p=0", p], capture_output=True, text=True).stdout.strip())
        v, a = probe(outs[0], "v:0"), probe(outs[0], "a:0")
        self.assertAlmostEqual(v, a, delta=0.1)
        self.assertAlmostEqual(v, duration, delta=0.2)
        raw = subprocess.run([ff, "-loglevel", "error", "-i", outs[0], "-f", "s16le", "-ac", "1", "-ar", "22050", "-"], capture_output=True, check=True).stdout
        x = [q / 32768 for q in struct.unpack(f"<{len(raw) // 2}h", raw)]
        onset = lambda lo, hi: next(i / 22050 for i in range(int(lo * 22050), int(hi * 22050)) if abs(x[i]) > .01)
        self.assertAlmostEqual(onset(0, t3 - .5), t2, delta=0.05)                                   # the boing
        self.assertAlmostEqual(onset(t2 + 1.5, duration), t3, delta=0.05)                           # the thud
        frames = lambda p: subprocess.run([ff, "-loglevel", "error", "-i", p, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
        self.assertEqual(frames(outs[0]), frames(outs[1]))                                          # a second render is frame for frame the same


if __name__ == "__main__":
    unittest.main()


class StudioApi(unittest.TestCase):
    """What the screens need from the backend: the comedy vocabulary and when each shot is on screen."""
    def setUp(self):
        from backend import api
        from core.assets import prop_art
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        os.environ["STICKMAN_PROJECTS"] = os.path.join(self.tmp.name, "projects")
        self.addCleanup(os.environ.pop, "STICKMAN_PROJECTS", None)
        p = patch.object(api, "CFG_FILE", os.path.join(self.tmp.name, "config.json")); p.start(); self.addCleanup(p.stop)
        p = patch.object(prop_art, "ROOT", os.path.join(self.tmp.name, "props")); p.start(); self.addCleanup(p.stop)
        prop_art._cache.clear(); self.addCleanup(prop_art._cache.clear)
        self.c = api.app.test_client()

    def test_the_vocabulary_lists_what_the_screens_can_offer(self):
        cv = self.c.get("/v2/vocab").get_json()["comedy"]
        self.assertEqual([x["id"] for x in cv["sfx"]], list(sfx.IDS))
        self.assertEqual([x["id"] for x in cv["fx"]], ["punch", "shake", "label"])
        self.assertEqual((cv["style"], cv["sign_id"], cv["text_max"]), ("comedy", "prop.sign", 24))

    def test_a_project_knows_when_each_shot_is_on_screen_only_with_exact_times(self):
        pid = self.c.post("/v2/projects", json={"script": "Chacha: Pehli baat.\nChacha: Doosri baat.", "name": "T"}).get_json()["id"]
        self.assertNotIn("windows", self.c.get(f"/v2/projects/{pid}").get_json())
        from backend import studio
        d = studio._dir(pid)
        pipeline.run_step(d, "script")
        pipeline.save_timing(d, voice_timing.estimate(pipeline.read(d, "script.json"), 8.0))
        pipeline.run_step(d, "shots")
        win = self.c.get(f"/v2/projects/{pid}").get_json()["windows"]
        self.assertEqual(set(win), {s["id"] for s in pipeline.read(d, "shots.json")["shots"]})
        self.assertTrue(all(a < b for a, b in win.values()))
