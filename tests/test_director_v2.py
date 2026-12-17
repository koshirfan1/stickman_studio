"""Director v2 (step 5), the parts: exact line times, the checks against the clock, building missing assets, the plan loop with one
redraw, and the reviewer's new checks. The AI and the voices are always fakes."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import engine, props_plan, tts_eleven, voice_timing
from core.agents import asset_builder, director_v2, reviewer, schemas, vocab
from core.agents.schemas import SchemaError
from core.assets import prop_art
from core.assets.registry import LIBRARY_ROOT
from tests.test_eleven import FakeNet, make_mp3
from tests.test_figures import Painter, back_view, batting, seated, walking_away

KEY = "sk_test_key_12345678"
NARR = "VoiceNarr123"


class TmpLibrary(unittest.TestCase):
    """A copy of the library that new props and figures are saved into (and removed from the vocabulary afterwards)."""
    def setUp(self):
        self.lib = tempfile.TemporaryDirectory()
        shutil.copytree(LIBRARY_ROOT, self.lib.name, dirs_exist_ok=True)
        self._root, self._before = vocab._lib.library_root, set(vocab.PROPS)
        vocab._lib.library_root = self.lib.name
        self.addCleanup(self._restore)

    def _restore(self):
        vocab._lib.library_root = self._root
        vocab._lib.load(force=True)
        for pid in set(vocab.PROPS) - self._before:
            vocab.PROPS.pop(pid, None)
        prop_art._cache.clear()
        self.lib.cleanup()


def script(*texts, speaker="chacha"):
    return {"title": "t", "lines": [{"id": i, "text": t, "speaker": speaker} for i, t in enumerate(texts, 1)]}


def timing_of(sc, spans, total=None):
    return {"schema_version": 1, "source": "voices", "texts": voice_timing.texts_hash(sc), "inputs": voice_timing.inputs_hash(sc), "warnings": [],
            "lines": [{"id": ln["id"], "start": a, "end": b} for ln, (a, b) in zip(sc["lines"], spans)],
            "total": total if total is not None else spans[-1][1] + .35}


def shot(sid, line_ids, props=(), cast=(), **kw):
    return dict({"id": sid, "line_ids": list(line_ids), "location": "park", "time": "day", "weather": "clear", "speaker": "chacha",
                 "emotion": "neutral", "cast_present": list(cast), "props": list(props), "camera": {"shot": "medium", "move": "none"},
                 "transition_in": "cut"}, **kw)


# ------------------------------------------------------------------------------------------------- the clock
class LineTimes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.net = FakeNet(make_mp3(1.0))
        for p in (patch.object(tts_eleven, "_request", self.net), patch.object(tts_eleven, "_sleep", lambda s: None),
                  patch.object(tts_eleven, "CACHE_DIR", os.path.join(self.tmp.name, "cache"))):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        self.cfg = {"api_key": KEY, "model": "eleven_v3", "narrator_voice": NARR, "line_gap": 0.4}

    def speech(self):
        return [c for c in self.net.calls if "/v1/text-to-speech/" in c["url"]]

    def make(self, sc):
        scenes = [{"text": ln["text"], "role": None, "speaker_id": "chacha"} for ln in sc["lines"]]
        return voice_timing.from_voices(sc, scenes, self.cfg, NARR)

    def test_the_times_are_exactly_the_ones_the_render_will_use(self):
        sc = script("Pehli line,", "Doosri line...", "Teesri line.")
        doc = self.make(sc)
        scenes = [{"text": ln["text"], "speaker_id": "chacha"} for ln in sc["lines"]]
        cleaned = [__import__("core.voice_lines", fromlist=["x"]).clean_line(ln["text"]) for ln in sc["lines"]]
        with tempfile.TemporaryDirectory() as tmp:
            audio, timings, _, _ = engine.tts_eleven_build([c[0] for c in cleaned], NARR, 60, tmp, dict(self.cfg, natural_timing=True), None,
                                                           scenes, [c[1] for c in cleaned])
        self.assertEqual([(r["start"], r["end"]) for r in doc["lines"]], [(round(a, 3), round(b, 3)) for a, b in timings])
        self.assertAlmostEqual(doc["total"], len(audio) / engine.SR, places=3)
        self.assertEqual(doc["source"], "voices")
        self.assertEqual(len(self.speech()), 3)                              # the second call paid nothing: the clips were cached
        self.assertEqual(doc["characters"]["new"], sum(len(c[0]) for c in cleaned))                    # billed once, the pause tags excluded

    def test_the_first_line_starts_after_the_lead_and_a_pause_makes_the_gap_longer(self):
        doc = self.make(script("A line.", "Dots...", "Tail."))
        a, b, c = doc["lines"]
        self.assertAlmostEqual(a["start"], voice_timing.LEAD_IN, places=3)
        self.assertAlmostEqual(b["start"] - a["end"], .4, places=3)          # the project gap
        self.assertGreater(c["start"] - b["end"], .4)                        # "..." at the end of a line: longer
        self.assertAlmostEqual(doc["total"], c["end"] + .4 + voice_timing.TAIL_OUT, places=3)       # the last gap and a tail of silence

    def test_a_stopped_batch_reports_the_lines_that_are_done(self):
        calls = {"n": 0}
        real = self.net.__call__

        def limited(method, url, headers, body=None, timeout=120):
            if "/v1/text-to-speech/" in url:
                calls["n"] += 1
                if calls["n"] >= 3:                                              # the quota stays exhausted, retries included
                    raise tts_eleven.ElevenError("quota exceeded", 429)
            return real(method, url, headers, body, timeout)
        with patch.object(tts_eleven, "_request", limited), self.assertRaises(tts_eleven.VoiceBatchStopped) as ctx:
            self.make(script("a", "b", "c", "d"))
        self.assertEqual((ctx.exception.line, ctx.exception.done), (3, [1, 2]))

    def test_estimate_without_voices_says_so(self):
        sc = script("kuch alfaz yahan hain", "aur kuch yahan", "bas")
        doc = voice_timing.estimate(sc)
        self.assertEqual(doc["source"], "estimate")
        self.assertIn("estimate", doc["warnings"][0])
        starts = [r["start"] for r in doc["lines"]]
        self.assertEqual(starts, sorted(starts))
        self.assertGreaterEqual(starts[0], .5)
        self.assertLess(doc["lines"][-1]["end"], doc["total"])
        self.assertGreater(voice_timing.estimate(sc, 20)["total"], doc["total"])

    def test_one_audio_file_is_split_by_its_pauses_or_spread_by_length_with_a_warning(self):
        path = os.path.join(self.tmp.name, "three.wav")
        tone = lambda s: f"sine=frequency=300:duration={s}"                                      # noqa: E731
        subprocess.run([engine.ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", tone(1.0), "-f", "lavfi", "-t", "0.7", "-i",
                        "anullsrc=r=44100:cl=mono", "-filter_complex",
                        "[0]aformat=sample_rates=44100:channel_layouts=mono,asplit=3[a][b][c];[1]asplit=2[s][t];[a][s][b][t][c]concat=n=5:v=0:a=1",
                        path], check=True)
        sc = script("one", "two", "three")
        doc = voice_timing.from_audio(sc, path)
        self.assertEqual((doc["source"], doc["warnings"]), ("audio", []))
        self.assertAlmostEqual(doc["lines"][1]["start"], 1.7, delta=.2)
        mismatch = voice_timing.from_audio(script("one", "two", "three", "four", "five"), path)
        self.assertIn("estimated", mismatch["warnings"][0])
        self.assertEqual(len(mismatch["lines"]), 5)

    def test_windows_run_from_just_before_a_shots_first_line_to_just_before_the_next(self):
        sc = script("a", "b", "c")
        t = timing_of(sc, [(.4, 2.0), (2.5, 4.0), (4.6, 6.0)], 6.35)
        shots = [shot("s01", [1]), shot("s02", [2, 3])]
        self.assertEqual(voice_timing.shot_windows(shots, t), {"s01": (0.0, 2.45), "s02": (2.45, 6.35)})
        self.assertEqual(voice_timing.shot_windows(shots, dict(t, lines=t["lines"][:1])), {})             # unknown times: no windows

    def test_times_belong_to_one_script(self):
        sc = script("a", "b")
        t = timing_of(sc, [(.4, 1), (1.4, 2)])
        self.assertTrue(voice_timing.fits(t, sc))
        self.assertFalse(voice_timing.fits(t, script("a", "b", "c")))
        self.assertNotEqual(voice_timing.inputs_hash(sc), voice_timing.inputs_hash(script("a", "changed")))
        self.assertFalse(voice_timing.fits(None, sc))


# ------------------------------------------------------------------------------------------------- checks against the clock
class AgainstTheClock(unittest.TestCase):
    sc = script("a", "b")
    t = timing_of(sc, [(.4, 2.0), (2.5, 4.0)], 4.35)

    def shots(self, obj):
        return [shot("s01", [1], [obj]), shot("s02", [2], ["prop.chair"])]

    def test_good_times_pass(self):
        o = {"id": "prop.chair", "x": .5, "y": .8, "path": [{"t": .5, "x": .2}, {"t": 2.0, "x": .8}], "visible": [.4, 2.0]}
        self.assertEqual(director_v2.validate(self.shots(o), self.t), [])

    def test_a_time_outside_the_shot_is_named_with_the_numbers(self):
        o = {"id": "prop.chair", "x": .5, "y": .8, "swap": {"at": 3.3, "to": "prop.bench"}, "visible": [0, 9]}
        errors = director_v2.validate(self.shots(o), self.t)
        self.assertEqual(len(errors), 2)
        self.assertIn("shot s01", errors[0])
        self.assertIn("visible 9", errors[0])
        self.assertIn("0.0 to 2.45", errors[0])
        self.assertIn("swap at 3.3", errors[1])

    def test_a_prop_outside_the_picture_and_an_empty_shot_are_errors(self):
        errors = director_v2.validate([shot("s01", [1], [{"id": "prop.chair", "x": 1.6, "y": .8}]), shot("s02", [2])], self.t)
        self.assertTrue(any("outside the picture" in e for e in errors))
        self.assertTrue(any("shot s02 is empty" in e for e in errors))
        self.assertEqual(director_v2.validate([shot("s01", [1], cast=["chacha"])], self.t), [])             # a character is enough

    def test_a_walk_out_of_the_picture_a_little_is_allowed(self):
        o = {"id": "prop.chair", "path": [{"t": .5, "x": .9, "y": .8}, {"t": 2.0, "x": 1.1, "y": .8}]}
        self.assertEqual(director_v2.validate(self.shots(o), self.t), [])

    def test_clamp_pulls_times_and_positions_inside(self):
        o = {"id": "prop.chair", "x": 1.4, "y": .8, "path": [{"t": 9.0, "x": .2}, {"t": -1.0, "x": 1.3}], "visible": [0, 9],
             "swap": {"at": 3.3, "to": "prop.bench"}}
        shots = self.shots(o)
        notes = director_v2.clamp(shots, self.t)
        self.assertTrue(notes)
        self.assertEqual(director_v2.validate(shots, self.t), [])
        self.assertEqual([k["t"] for k in o["path"]], sorted(k["t"] for k in o["path"]))
        self.assertEqual((o["x"], o["visible"]), (1.0, [0.0, 2.45]))


# ------------------------------------------------------------------------------------------------- what the plan names
class Needs(unittest.TestCase):
    def test_listed_needs_and_forgotten_names_are_collected_without_repeats(self):
        data = {"needs": [{"name": "girl batting", "kind": "figure", "base": "school_girl", "pose": "holding:bat"},
                          {"name": "Flying Ball"}, {"name": "bench"}, {"name": "flying ball"}, "junk"],
                "shots": [{"props": ["prop.bench", "broken heart", {"id": "whole heart", "swap": {"at": 1, "to": "broken heart"}},
                                     {"id": "girl batting"}, "prop.chair"]}, "not a shot"]}
        needs = director_v2.needs_of(data)
        self.assertEqual([(n["name"], n["kind"]) for n in needs],
                         [("girl batting", "figure"), ("Flying Ball", "prop"), ("broken heart", "prop"), ("whole heart", "prop")])
        self.assertEqual((needs[0]["base"], needs[0]["pose"]), ("school_girl", "holding:bat"))           # a library prop ("bench") is not a need

    def test_names_become_ids_everywhere_a_prop_is_named(self):
        data = {"shots": [{"props": ["ball", {"id": "heart", "swap": {"at": 1, "to": "broken heart"}}, "prop.bench", "unknown"]}]}
        out = director_v2.apply_mapping(data, {"ball": "prop.ball", "heart": "prop.heart", "broken heart": "prop.broken_heart"})
        props = out["shots"][0]["props"]
        self.assertEqual((props[0], props[2], props[3]), ("prop.ball", "prop.bench", "unknown"))
        self.assertEqual((props[1]["id"], props[1]["swap"]["to"]), ("prop.heart", "prop.broken_heart"))
        self.assertEqual(data["shots"][0]["props"][0], "ball")                                          # the input is not changed


# ------------------------------------------------------------------------------------------------- building what is missing
def sketch(colour="red"):
    return [{"t": "rect", "x": 10, "y": 10, "w": 80, "h": 80, "c": colour}, {"t": "rect", "x": 20, "y": 20, "w": 60, "h": 60, "c": "dark"},
            {"t": "ellipse", "cx": 50, "cy": 50, "rx": 20, "ry": 20, "c": "gold"}, {"t": "rect", "x": 30, "y": 70, "w": 40, "h": 20, "c": colour}]


def prop_json(shapes=None, name="x"):
    return json.dumps({"name": name, "tags": ["thing"], "size": "small", "shapes": shapes or sketch()})


class Builder(TmpLibrary):
    def builder(self, ai=None, **kw):
        return asset_builder.Builder(self.lib.name, ask_fn=ai, drawn={"prop.bench", "prop.chair", "prop.table"}, **kw)

    def need(self, name, kind="prop", **kw):
        return dict({"name": name, "kind": kind}, **kw)

    def test_the_library_is_asked_first_and_costs_nothing(self):
        ai = Painter(prop_json())
        b = self.builder(ai)
        self.assertEqual(b.resolve(self.need("bench")), "prop.bench")
        self.assertEqual((ai.calls, b.created, b.log[0]["how"]), ([], [], "library"))

    def test_a_colour_variant_is_made_by_code_not_by_the_ai(self):
        ai = Painter(prop_json())
        b = self.builder(ai)
        pid = b.resolve(self.need("blue chair"))
        self.assertTrue(pid and pid != "prop.chair")
        self.assertEqual((b.log[0]["how"], ai.calls), ("variant", []))
        self.assertEqual(vocab.resolve("prop", "blue chair"), pid)

    def test_something_new_is_drawn_once_saved_and_found_by_its_name(self):
        ai = Painter(prop_json(name="flying ball"))
        b = self.builder(ai)
        pid = b.resolve(self.need("flying ball"))
        self.assertEqual((b.log[0]["how"], len(ai.calls), b.created), ("drawn", 1, [pid]))
        self.assertEqual(vocab.resolve("prop", "flying ball"), pid)
        self.assertTrue(os.path.isfile(os.path.join(self.lib.name, "props", pid + ".json")))
        self.assertEqual(b.resolve(self.need("flying ball")), pid)                       # asked again (a retry): answered from memory
        self.assertEqual(len(ai.calls), 1)
        again = self.builder(ai)
        self.assertEqual(again.resolve(self.need("flying ball")), pid)                   # a later video finds it in the library
        self.assertEqual((len(ai.calls), again.log[0]["how"]), (1, "library"))

    def test_a_figure_is_drawn_once_and_reused(self):
        ai = Painter(back_view())
        b = self.builder(ai)
        need = self.need("girl from behind", "figure", base="school_girl", pose="back")
        pid = b.resolve(need)
        self.assertEqual((pid, b.log[0]["how"], len(ai.calls)), ("prop.school_girl_seen_from_behind", "figure_drawn", 1))
        later = self.builder(ai)
        self.assertEqual(later.resolve(self.need("another name", "figure", base="school_girl", pose="BACK")), pid)
        self.assertEqual((later.log[0]["how"], len(ai.calls)), ("figure_reused", 1))

    def test_an_impossible_figure_is_drawn_as_a_plain_prop_only_when_the_request_was_invalid(self):
        ai = Painter(prop_json())
        b = self.builder(ai)
        pid = b.resolve(self.need("flying person", "figure", base="chacha", pose="back"))              # chacha has no artwork to redraw
        self.assertEqual([e["how"] for e in b.log], ["figure_invalid", "drawn"])
        self.assertTrue(pid)
        failing = self.builder(Painter("not json"))
        self.assertIsNone(failing.resolve(self.need("a girl", "figure", base="school_girl", pose="seated")))
        self.assertEqual(failing.log[-1]["how"], "failed")                                          # a failed figure is NOT redrawn as a prop

    def test_at_most_eight_new_assets_per_video(self):
        ai = Painter(prop_json())
        b = self.builder(ai)
        got = [b.resolve(self.need(f"gizmo number {chr(97 + i) * 4}")) for i in range(10)]
        self.assertEqual(len([g for g in got if g]), asset_builder.MAX_NEW_ASSETS)
        self.assertEqual(len(ai.calls), 8)
        self.assertEqual([e["how"] for e in b.log].count("skipped"), 2)
        self.assertIn("limit", b.log[-1]["note"])

    def test_without_an_ai_nothing_is_drawn_and_the_reason_is_kept(self):
        b = self.builder(None)
        self.assertIsNone(b.resolve(self.need("flying ball")))
        self.assertEqual(b.log[0]["how"], "skipped")
        self.assertIn("no AI", b.log[0]["note"])
        self.assertIsNone(b.resolve(self.need("girl", "figure", base="school_girl", pose="back")))

    def test_a_drawing_that_keeps_failing_is_left_out(self):
        b = self.builder(Painter("nonsense"))
        self.assertIsNone(b.resolve(self.need("flying ball")))
        self.assertEqual(b.log[0]["how"], "failed")
        self.assertEqual(b.created, [])


# ------------------------------------------------------------------------------------------------- the plan loop
SC = script("Pehli baat.", "Doosri baat.")
TM = timing_of(SC, [(.4, 2.0), (2.5, 4.0)], 4.35)


def plan_json(shots, **more):
    return json.dumps(dict({"mood": "calm", "cast": [{"id": "chacha", "role": "narrator"}], "shots": shots}, **more))


GOOD = [{"line_ids": [1], "location": "park", "time": "day", "weather": "clear", "cast": [], "talk": False,
         "props": [{"id": "prop.bench", "x": .3, "y": .8, "path": [{"t": .5, "x": .3}, {"t": 1.9, "x": .6}]}], "why": "a bench"},
        {"line_ids": [2], "location": "park", "time": "evening", "weather": "rain", "cast": [], "talk": False,
         "props": ["prop.chair"], "pose": "question", "why": "the chair in the rain"}]
LATE = [dict(GOOD[0], props=[{"id": "prop.bench", "x": .3, "y": .8, "path": [{"t": .5, "x": .3}, {"t": 7.5, "x": .6}]}]), GOOD[1]]


class AskLog:
    """A fake director that answers from a list and keeps what it was asked."""
    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def __call__(self, cfg, system, user, max_tokens):
        self.prompts.append((system, user, max_tokens))
        a = self.answers[min(len(self.prompts), len(self.answers)) - 1]
        if isinstance(a, Exception):
            raise a
        return a


class Plan(TmpLibrary):
    def plan_with(self, ai, builder=None, voices=None):
        return director_v2.plan({}, SC, TM, voices, ask_fn=ai, builder=builder or asset_builder.Builder(self.lib.name, None, drawn=set()))

    def test_the_ai_is_given_the_times_the_voices_and_the_library(self):
        ai = AskLog(plan_json(GOOD))
        out = self.plan_with(ai, voices=[{"role": "Girl", "name": "Zara", "gender": "female", "age": "child", "tags": ["funny"]}])
        system, user, _ = ai.prompts[0]
        self.assertIn("JSON", system)
        self.assertIn('"start":0.4', user.replace(" ", ""))
        self.assertIn('"end":4.0', user.replace(" ", ""))
        self.assertIn("The video lasts 4.35 seconds", user)
        self.assertIn("Girl: Zara (female, child, funny)", user)
        self.assertIn("places (painted):", user)
        self.assertIn("prop.chair", user)
        self.assertIn("school_girl", user)                                                  # the figure bases
        self.assertIn("a distant, shrinking figure means", user.lower().replace("distant, shrinking", "distant, shrinking"))
        self.assertEqual((out["shots"]["shots"][0]["talk"], out["shots"]["shots"][1]["pose"]), (False, "question"))
        self.assertEqual(out["repairs"], [])

    def test_a_plan_with_a_time_outside_its_shot_is_sent_back_once_with_the_exact_errors(self):
        ai = AskLog(plan_json(LATE), plan_json(GOOD))
        out = self.plan_with(ai)
        self.assertEqual(len(ai.prompts), 2)
        retry = ai.prompts[1][1]
        self.assertIn("path keyframe 7.5", retry)
        self.assertIn("0.0 to 2.45", retry)
        self.assertEqual(out["shots"]["shots"][0]["props"][0]["path"][1]["t"], 1.9)
        self.assertEqual(out["repairs"], [])

    def test_if_it_is_still_wrong_after_the_redraw_the_times_are_pulled_inside_and_noted(self):
        ai = AskLog(plan_json(LATE), plan_json(LATE))
        out = self.plan_with(ai)
        self.assertEqual(len(ai.prompts), 2)                                                # never a third request
        self.assertEqual(director_v2.validate(out["shots"]["shots"], TM), [])
        self.assertTrue(any("moved" in r for r in out["repairs"]))

    def test_an_answer_that_is_not_json_is_asked_again_once_too(self):
        ai = AskLog("I think the park is nice", plan_json(GOOD))
        self.assertEqual(len(self.plan_with(ai)["shots"]["shots"]), 2)
        self.assertEqual(len(ai.prompts), 2)

    def test_a_rate_limit_is_not_hidden(self):
        with self.assertRaises(RuntimeError):
            self.plan_with(AskLog(RuntimeError("rate limit reached")))

    def test_missing_things_are_built_and_the_plan_uses_their_ids(self):
        ai = AskLog(plan_json([dict(GOOD[0], props=[{"id": "flying ball", "x": .5, "y": .5, "shadow": False}]), GOOD[1]],
                              needs=[{"name": "flying ball", "kind": "prop"}]))
        draw = Painter(prop_json(name="flying ball"))
        out = self.plan_with(ai, builder=asset_builder.Builder(self.lib.name, draw, drawn={"prop.chair"}))
        pid = vocab.resolve("prop", "flying ball")
        self.assertEqual(out["shots"]["shots"][0]["props"][0]["id"], pid)
        self.assertEqual([(a["how"], a["id"]) for a in out["assets"]], [("drawn", pid)])
        self.assertEqual(len(draw.calls), 1)

    def test_a_thing_that_cannot_be_built_is_left_out_and_the_shot_keeps_the_rest(self):
        ai = AskLog(plan_json([dict(GOOD[0], props=["prop.chair", "flying ball"]), GOOD[1]]))
        out = self.plan_with(ai)                                                                  # no AI to draw with
        self.assertEqual(out["shots"]["shots"][0]["props"], ["prop.chair"])
        self.assertTrue(any("flying ball" in r and "no AI" in r for r in out["repairs"]))

    def test_the_plan_must_belong_to_the_times(self):
        with self.assertRaises(RuntimeError):
            director_v2.plan({}, script("other", "lines"), TM, None, ask_fn=AskLog(plan_json(GOOD)))


# ------------------------------------------------------------------------------------------------- the reviewer's new checks
class Review(TmpLibrary):
    sc = script("Pehli baat hai yeh.", "Doosri baat hai yeh.")
    t = timing_of(sc, [(.4, 2.0), (2.5, 4.0)], 4.35)
    size = (270, 480)

    def issues(self, shots, **kw):
        rep = reviewer.review(self.sc, {"shots": shots}, drawn={"location": {"park"}, "prop": set(vocab.PROPS)}, size=self.size, timing=self.t, **kw)
        return {i["code"]: i for i in rep["issues"] if i["code"]}

    def test_an_empty_shot(self):
        self.assertIn("empty_shot", self.issues([shot("s01", [1]), shot("s02", [2], cast=["chacha"])]))
        self.assertNotIn("empty_shot", self.issues([shot("s01", [1], ["prop.chair"]), shot("s02", [2], cast=["chacha"])]))

    def test_times_outside_the_shot(self):
        o = {"id": "prop.chair", "x": .5, "y": .8, "path": [{"t": .5, "x": .2}, {"t": 3.5, "x": .8}]}
        got = self.issues([shot("s01", [1], [o], cast=["chacha"]), shot("s02", [2], cast=["chacha"])])
        self.assertIn("prop_time_outside", got)
        self.assertIn("0 to 2.45", got["prop_time_outside"]["message"])

    def test_a_prop_that_leaves_the_picture(self):
        o = {"id": "prop.chair", "height": .2, "path": [{"t": .5, "x": .5, "y": .8}, {"t": 2.0, "x": 1.1, "y": .8}]}
        got = self.issues([shot("s01", [1], [o], cast=["chacha"]), shot("s02", [2], cast=["chacha"])])
        self.assertIn("prop_off_frame", got)
        inside = dict(o, path=[{"t": .5, "x": .4, "y": .8}, {"t": 2.0, "x": .6, "y": .8}])
        self.assertNotIn("prop_off_frame", self.issues([shot("s01", [1], [inside], cast=["chacha"]), shot("s02", [2], cast=["chacha"])]))

    def test_one_prop_hidden_behind_another(self):
        far = {"id": "prop.school_bag", "x": .5, "y": .76, "height": .06, "shadow": False}         # a small bag...
        near = {"id": "prop.table", "x": .5, "y": .8, "height": .2, "shadow": False}               # ...right behind a table
        got = self.issues([shot("s01", [1], [far, near], cast=["chacha"]), shot("s02", [2], cast=["chacha"])])
        self.assertIn("prop_hidden_by_prop", got)
        self.assertIn("prop.school_bag", got["prop_hidden_by_prop"]["message"])
        apart = dict(far, x=.1)
        self.assertNotIn("prop_hidden_by_prop", self.issues([shot("s01", [1], [apart, near], cast=["chacha"]), shot("s02", [2], cast=["chacha"])]))

    def test_a_walking_figure_passing_behind_a_bench_is_found(self):
        figure = {"id": "prop.chair", "height": .06, "shadow": False, "path": [{"t": .5, "x": .2, "y": .76}, {"t": 2.0, "x": .5, "y": .76}]}
        bench = {"id": "prop.table", "x": .5, "y": .8, "height": .2, "shadow": False}               # the bench (a drawn prop) in front of the figure
        got = self.issues([shot("s01", [1], [figure, bench], cast=["chacha"]), shot("s02", [2], cast=["chacha"])])
        self.assertIn("prop_hidden_by_prop", got)

    def test_a_caption_over_a_figures_face_but_not_over_a_back_view(self):
        from core import layout
        from core.assets import ai_props
        for name, shapes, pose in (("girl face", batting(), "holding:bat"), ("girl back", back_view(), "back")):
            ai_props.save_prop(self.lib.name, {"name": name, "size": "medium", "shapes": shapes}, names=[name],
                               extra_params={"base": "school_girl", "pose": pose})
        vocab.refresh_props()
        cap = layout.caption_box(self.sc["lines"][0]["text"], self.size)["box"]
        height = .3
        feet = (cap[1] + 8 + height * self.size[1]) / self.size[1]           # the head (top of the figure) is under the caption
        face = {"id": "prop.girl_face", "x": .5, "y": feet, "height": height, "shadow": False}
        back = dict(face, id="prop.girl_back")
        self.assertIn("caption_covers_figure", self.issues([shot("s01", [1], [face]), shot("s02", [2], cast=["chacha"])]))
        self.assertNotIn("caption_covers_figure", self.issues([shot("s01", [1], [back]), shot("s02", [2], cast=["chacha"])]))

    def test_a_plain_project_is_reviewed_exactly_as_before(self):
        rep = reviewer.review(self.sc, {"shots": [shot("s01", [1], ["prop.chair"], cast=["chacha"]), shot("s02", [2], cast=["chacha"])]},
                              drawn={"location": {"park"}, "prop": set(vocab.PROPS)}, size=self.size)
        self.assertEqual([i["code"] for i in rep["issues"] if i["code"] in ("empty_shot", "prop_time_outside", "prop_off_frame")], [])


if __name__ == "__main__":
    unittest.main()
