"""Director v2, step 1: one clip per line, voices from a role -> voice map, pause markers, exact timing, clean stop on
quota, keys never leak, and finding lines in one finished audio file. The network is always a fake."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import numpy as np
from backend import api, studio
from core import engine, tts_eleven, voice_lines
from core.agents import pipeline, schemas
from tests.test_eleven import FakeNet, make_mp3

KEY = "sk_secret_KEY_12345678"
NARR, GIRL, BOY = "VoiceNarr123", "VoiceGirl123", "VoiceBoy1234"


def video_seconds(path):
    probe = subprocess.run([engine.ffmpeg_exe(), "-i", path], capture_output=True, text=True).stderr
    h, m, s = probe.split("Duration:")[1].split(",")[0].strip().split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


class Pure(unittest.TestCase):
    def test_pause_markers(self):
        self.assertEqual(voice_lines.clean_line("Hello there."), ("Hello there.", None))
        self.assertEqual(voice_lines.clean_line("Wait [pause]"), ("Wait", 1.0))
        self.assertEqual(voice_lines.clean_line("Wait [pause 2.5]"), ("Wait", 2.5))
        self.assertEqual(voice_lines.clean_line("Wait [PAUSE=9s]"), ("Wait", 3.0))                 # never longer than 3 s
        self.assertEqual(voice_lines.clean_line("One [pause] two three"), ("One two three", None))  # in the middle: no pause
        self.assertEqual(voice_lines.clean_line("Toh... dekho..."), ("Toh... dekho...", 0.8))        # dots stay in the speech
        self.assertEqual(voice_lines.clean_line("Ruko…")[1], 0.8)
        self.assertEqual(voice_lines.clean_line("Ruko... [pause 2]"), ("Ruko...", 2.0))             # the longer one wins
        self.assertEqual(voice_lines.clean_line("[pause]")[0], "")

    def test_gap_is_the_longer_of_project_gap_and_pause(self):
        self.assertEqual(voice_lines.line_gap(None), 0.4)
        self.assertEqual(voice_lines.line_gap(0.8), 0.8)
        self.assertEqual(voice_lines.line_gap(0.2, 0.5), 0.5)
        self.assertEqual(voice_lines.clean_gap("nope"), 0.4)
        self.assertEqual(voice_lines.clean_gap(99), 3.0)

    def test_which_voice_speaks_a_line(self):
        cfg = {"role_voices": {"girl": GIRL, "gulu": BOY}, "narrator_voice": NARR}
        routes = {"chacha": {"voice_id": "VoiceProf12", "settings": {"speed": 1.1}}}
        pick = lambda **sc: voice_lines.pick_voice(sc, cfg, routes, "VoiceFall123").get("voice_id")
        self.assertEqual(pick(role=" Girl. ", speaker_id="chacha"), GIRL)              # role, any case / spacing
        self.assertEqual(pick(role="Narrator", speaker_id="gulu"), NARR)
        self.assertEqual(pick(speaker_id="gulu"), BOY)                                 # character id in the map
        self.assertEqual(pick(speaker_id="chacha"), NARR)                              # no role -> narrator
        self.assertEqual(pick(role="Stranger", speaker_id="khala"), "VoiceFall123")    # unknown role -> fallback
        self.assertEqual(voice_lines.pick_voice({"speaker_id": "chacha"}, {}, routes, "x")["settings"], {"speed": 1.1})
        self.assertEqual(voice_lines.pick_voice({"speaker_id": "chacha"}, {}, {}, ""), {})
        self.assertEqual(voice_lines.uncovered([{"speaker_id": "chacha"}, {"speaker_id": "khala"}], {}, routes), ["khala"])

    def test_script_roles(self):
        s = schemas.parse_script_text("Narrator: Salam.\nGirl: Hello! Kaise ho?\nNote: no role here\nKhelne ko toh... dekho.",
                                      roles=["Girl", "Narrator"])
        self.assertEqual([(l.get("role"), l["text"]) for l in s["lines"]], [
            ("Narrator", "Salam."), ("Girl", "Hello!"), ("Girl", "Kaise ho?"), (None, "Note: no role here"),
            (None, "Khelne ko toh... dekho.")])                                       # '...' does not cut a line in two
        plain = schemas.parse_script_text("Girl: Hello there.")                        # no voice map: the old reading
        self.assertEqual(plain["lines"][0]["text"], "Girl: Hello there.")
        self.assertEqual(schemas.normalize_script({"lines": [{"text": "Hi", "role": " Girl "}]})["lines"][0]["role"], "Girl")

    def test_speech_blocks_from_silencedetect(self):
        err = ("silence_start: 1.0\nsilence_end: 1.6 | silence_duration: 0.6\nsilence_start: 2.8\n"
               "silence_end: 3.4 | silence_duration: 0.6\nsilence_start: 4.2\n")
        blocks = voice_lines.silence_blocks(err, 4.6)
        self.assertEqual(blocks, [(0.0, 1.0), (1.6, 2.8), (3.4, 4.2)])
        self.assertEqual(voice_lines.timings_from_blocks(blocks, 3), [(0.0, 1.0), (1.55, 2.8), (3.35, 4.2)])   # 0.05 s early
        self.assertIsNone(voice_lines.timings_from_blocks(blocks, 4))
        self.assertEqual(voice_lines.silence_blocks("silence_start: 0\nsilence_end: 0.5\n", 2.0), [(0.5, 2.0)])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.net = FakeNet(make_mp3(1.0))
        for p in (patch.object(tts_eleven, "_request", self.net), patch.object(tts_eleven, "_sleep", lambda s: None),
                  patch.object(tts_eleven, "CACHE_DIR", os.path.join(self.tmp.name, "cache"))):
            p.start()
            self.addCleanup(p.stop)
        self.cfg = {"api_key": KEY, "model": "eleven_v3", "role_voices": {"girl": GIRL}, "narrator_voice": NARR,
                    "line_gap": 0.4, "natural_timing": True}

    def tearDown(self):
        self.tmp.cleanup()

    def speech(self):
        return [c for c in self.net.calls if "/v1/text-to-speech/" in c["url"]]

    def build(self, texts, roles, pauses=None, cfg=None):
        scenes = [{"text": t, "role": r, "speaker_id": "chacha"} for t, r in zip(texts, roles)]
        with tempfile.TemporaryDirectory() as tmp:
            return engine.tts_eleven_build(texts, "VoiceFall123", 60, tmp, cfg or self.cfg, None, scenes, pauses)


class Timing(Base):
    def test_each_line_gets_its_own_voice_and_the_times_are_the_clip_lengths(self):
        x, timings, f, chars = self.build(["Salam.", "Hello.", "Phir milenge."], ["Narrator", "Girl", None])
        urls = [c["url"] for c in self.speech()]
        self.assertEqual([next(v for v in (NARR, GIRL) if v in u) for u in urls], [NARR, GIRL, NARR])   # roleless line = narrator
        self.assertEqual(f, 1.0)                                                                       # natural speed, never squeezed
        self.assertAlmostEqual(timings[0][0], 0.4, places=3)                                           # the first line starts after the lead
        lengths = [b - a for a, b in timings]
        self.assertAlmostEqual(lengths[0], lengths[1], places=3)                                       # same clip, same length
        for (a0, b0), (a1, b1) in zip(timings, timings[1:]):
            self.assertAlmostEqual(a1 - b0, 0.4, places=3)                                             # the project gap, exactly
        self.assertAlmostEqual(len(x) / engine.SR, 0.4 + sum(lengths) + 3 * 0.4 + 0.35, places=3)       # audio = what the timings say

    def test_a_pause_marker_or_dots_make_the_gap_longer(self):
        _, timings, _, _ = self.build(["A line.", "Dots...", "Tagged"], [None] * 3, pauses=[None, 0.8, 1.5])
        self.assertAlmostEqual(timings[1][0] - timings[0][1], 0.4, places=3)
        self.assertAlmostEqual(timings[2][0] - timings[1][1], 0.8, places=3)
        _, t2, _, _ = self.build(["One", "Two"], [None] * 2, pauses=[0.1, None])                        # a pause never shortens the gap
        self.assertAlmostEqual(t2[1][0] - t2[0][1], 0.4, places=3)

    def test_the_old_way_is_unchanged_when_nothing_new_is_asked(self):
        old = {"api_key": KEY, "model": "eleven_v3"}
        _, timings, f, _ = self.build(["First one.", "Second one.", "Third."], [None] * 3, cfg=old)
        self.assertAlmostEqual(timings[1][0] - timings[0][1], 0.25, places=3)                           # the old 0.25 s gap
        self.assertNotEqual(f, 1.0)                                                                     # still fitted to 60 s

    def test_no_pause_tag_reaches_the_api_and_the_video_is_as_long_as_the_audio(self):
        scenes = [{"text": "Khelne ko toh... dekho. [pause]", "theme": "auto", "pose": "normal", "role": "Narrator", "speaker_id": "chacha"},
                  {"text": "Hello [pause 2] there!", "theme": "auto", "pose": "normal", "role": "Girl", "speaker_id": "chacha"}]
        out = os.path.join(self.tmp.name, "v.mp4")
        _, msg = engine.generate("", out, 60, None, "eleven:VoiceFall123", "auto", (240, 426), 10, captions=True,
                                 scenes=scenes, tts_cfg=self.cfg)
        texts = [c["body"]["text"] for c in self.speech()]
        self.assertEqual(texts, ["Khelne ko toh... dekho.", "Hello there!"])
        self.assertFalse(any("[" in t or "<break" in t for t in texts))
        self.assertTrue(all("voice_settings" not in c["body"] for c in self.speech()))
        # lead 0.4 + clip + gap (pause 1.0 on line 1) + clip + gap 0.4 + tail 0.35; the clip is about 1 s
        clip = 1.0
        self.assertAlmostEqual(video_seconds(out), 0.4 + clip + 1.0 + clip + 0.4 + 0.35, delta=0.35)
        self.assertNotIn("sped up", msg)

    def test_a_line_that_is_only_a_pause_is_refused_clearly(self):
        scenes = [{"text": "[pause]", "theme": "auto", "pose": "normal"}]
        with self.assertRaises(RuntimeError) as cm:
            engine.generate("", os.path.join(self.tmp.name, "x.mp4"), 6, None, "eleven:VoiceFall123", "auto", (240, 426), 10,
                            scenes=scenes, tts_cfg=self.cfg)
        self.assertIn("only a pause marker", str(cm.exception))


class Failures(Base):
    def quota(self):
        return tts_eleven._http_error(401, json.dumps({"detail": {"status": "quota_exceeded", "message": "no credits"}}).encode())

    def test_quota_stops_the_batch_and_the_second_run_only_pays_for_the_rest(self):
        real = self.net.__call__
        state = {"n": 0}

        def flaky(method, url, headers, body=None, timeout=120):
            if "/v1/text-to-speech/" in url:
                state["n"] += 1
                if state["n"] == 3:
                    raise self.quota()
            return real(method, url, headers, body, timeout)

        texts = ["One.", "Two.", "Three.", "Four."]
        with patch.object(tts_eleven, "_request", flaky), self.assertRaises(tts_eleven.VoiceBatchStopped) as cm:
            self.build(texts, [None] * 4)
        e = cm.exception
        self.assertEqual((e.line, e.total, e.done), (3, 4, [1, 2]))
        self.assertIn("Lines 1-2 are finished and saved", str(e))
        self.assertIn("credits are used up", str(e))
        before = len(self.speech())
        self.build(texts, [None] * 4)                                           # credits are back: continue
        self.assertEqual(len(self.speech()) - before, 2)                        # lines 3 and 4 only, 1 and 2 came from the cache

    def test_a_rate_limit_is_handled_the_same_way(self):
        self.net.error = tts_eleven._http_error(429, b"{}")
        with self.assertRaises(tts_eleven.VoiceBatchStopped) as cm:
            self.build(["One."], [None])
        self.assertEqual((cm.exception.line, cm.exception.status_code, cm.exception.done), (1, 429, []))

    def test_a_line_without_any_voice_says_which_one(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(tts_eleven.VoiceBatchStopped) as cm:
            engine.tts_eleven_build(["Hi."], "", 60, tmp, {"api_key": KEY}, None, [{"text": "Hi.", "speaker_id": "gulu"}])
        self.assertIn("No voice is set for gulu", str(cm.exception))

    def test_the_api_key_never_appears_in_an_error(self):
        self.net.error = tts_eleven.ElevenError(f"upstream said: bad key {KEY} for this account", 401)
        with self.assertRaises(tts_eleven.VoiceBatchStopped) as cm:
            self.build(["One."], [None])
        self.assertNotIn(KEY, str(cm.exception))
        self.assertIn("••••5678", str(cm.exception))        # only the short label


class OneAudioFile(unittest.TestCase):
    """The fallback: one finished audio file + a script. Lines are found from the pauses of the audio."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = np.arange(int(engine.SR * 1.0)) / engine.SR
        tone = lambda s: (0.5 * np.sin(2 * np.pi * 300 * t[:int(engine.SR * s)])).astype(np.float32)
        quiet = lambda s: np.zeros(int(engine.SR * s), dtype=np.float32)
        self.wav = os.path.join(self.tmp.name, "talk.wav")      # tone 1.0 | silence 0.6 | tone 0.9 | silence 0.6 | tone 0.8
        engine.write_wav(self.wav, engine.SR, np.concatenate([tone(1.0), quiet(.6), tone(.9), quiet(.6), tone(.8)]))

    def tearDown(self):
        self.tmp.cleanup()

    def scenes(self, n):
        return [{"text": f"Line number {i + 1}.", "theme": "auto", "pose": "normal"} for i in range(n)]

    def test_blocks_are_found_in_the_real_file(self):
        blocks = engine.speech_blocks(self.wav, 3.9)
        self.assertEqual(len(blocks), 3)
        self.assertAlmostEqual(blocks[1][0], 1.6, delta=0.1)
        self.assertAlmostEqual(blocks[2][1], 3.9, delta=0.1)

    def test_matching_count_places_every_line_by_its_pause(self):
        _, msg = engine.generate("", os.path.join(self.tmp.name, "a.mp4"), 6, self.wav, "silent", "auto", (240, 426), 10,
                                 scenes=self.scenes(3))
        self.assertIn("placed by the pauses in the audio (3 blocks)", msg)

    def test_a_different_count_is_estimated_and_the_person_is_told(self):
        _, msg = engine.generate("", os.path.join(self.tmp.name, "b.mp4"), 6, self.wav, "silent", "auto", (240, 426), 10,
                                 scenes=self.scenes(2))
        self.assertIn("3 speech blocks for 2 lines", msg)
        self.assertIn("estimated", msg)


class VoiceMapApi(unittest.TestCase):
    SCRIPT = "Narrator: Khelne ko wo toh... cricket ya kabaddi bhi khel sakti thi,\nGirl: lekin uski himmat toh dekho... [pause]\nke tumhare dil ke sath... khel gayi."

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["STICKMAN_PROJECTS"] = os.path.join(self.tmp.name, "projects")
        self._cfg = api.CFG_FILE
        api.CFG_FILE = os.path.join(self.tmp.name, "config.json")
        self.c = api.app.test_client()
        self.net = FakeNet(make_mp3(1.0))
        for p in (patch.object(tts_eleven, "_request", self.net), patch.object(tts_eleven, "_sleep", lambda s: None),
                  patch.object(tts_eleven, "CACHE_DIR", os.path.join(self.tmp.name, "cache"))):
            p.start()
            self.addCleanup(p.stop)
        self.c.post("/config", json={"eleven_api_key": KEY, "eleven_model": "eleven_v3"})
        self.pid = self.c.post("/v2/projects", json={"script": self.SCRIPT, "language": "Roman Urdu", "name": "Park"}).get_json()["id"]

    def tearDown(self):
        api.CFG_FILE = self._cfg
        os.environ.pop("STICKMAN_PROJECTS", None)
        self.tmp.cleanup()

    def put(self, body):
        return self.c.put(f"/v2/projects/{self.pid}/voices", json=body)

    def test_voice_map_is_validated_saved_and_never_holds_a_key(self):
        self.assertEqual(self.c.get(f"/v2/projects/{self.pid}/voices").get_json()["gap"], 0.4)           # nothing saved yet: defaults
        self.assertEqual(self.put({"voices": {"Girl": "../evil"}}).status_code, 400)
        self.assertEqual(self.put({"voices": {"": GIRL}}).status_code, 400)
        self.assertEqual(self.put({"voices": {"Girl": GIRL}, "model": "a b"}).status_code, 400)
        r = self.put({"voices": {"Girl": GIRL, "Narrator": NARR}, "narrator": NARR, "gap": 9})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual((r.get_json()["gap"], r.get_json()["roles_changed"]), (3.0, True))
        self.assertFalse(self.put({"voices": {"Girl": GIRL, "Narrator": NARR}, "narrator": NARR}).get_json()["roles_changed"])
        on_disk = open(os.path.join(os.environ["STICKMAN_PROJECTS"], self.pid, "voices.json"), encoding="utf-8").read()
        for text in (on_disk, json.dumps(self.c.get(f"/v2/projects/{self.pid}/voices").get_json())):
            self.assertNotIn(KEY, text)

    def test_roles_in_the_script_estimate_and_render(self):
        self.assertTrue(self.put({"voices": {"Girl": GIRL, "Narrator": NARR}, "narrator": NARR, "gap": 0.4}).get_json()["roles_changed"])
        self.assertEqual(self.c.post(f"/v2/projects/{self.pid}/run", json={"step": "script"}).get_json()["result"]["status"], "done")   # roles changed: read the script again
        run = self.c.post(f"/v2/projects/{self.pid}/run", json={"step": "shots"})
        self.assertEqual(run.status_code, 200, run.get_json())
        script = json.load(open(os.path.join(os.environ["STICKMAN_PROJECTS"], self.pid, "script.json"), encoding="utf-8"))
        self.assertEqual([(l.get("role"), l["text"]) for l in script["lines"]], [
            ("Narrator", "Khelne ko wo toh... cricket ya kabaddi bhi khel sakti thi,"),
            ("Girl", "lekin uski himmat toh dekho... [pause]"),
            (None, "ke tumhare dil ke sath... khel gayi.")])

        est = self.c.post(f"/v2/projects/{self.pid}/voice-estimate", json={"voice": "eleven:auto"}).get_json()
        spoken = ["Khelne ko wo toh... cricket ya kabaddi bhi khel sakti thi,", "lekin uski himmat toh dekho...", "ke tumhare dil ke sath... khel gayi."]
        self.assertEqual(est["new_characters"], sum(len(t) for t in spoken))            # the [pause] tag is not billed
        # only line 2 ends in a pause ([pause] and trailing dots); dots in the middle of a line are just speech
        self.assertEqual((est["lines"], est["lines_with_longer_pause"], est["unassigned_speakers"]), (3, 1, []))
        self.assertNotIn(KEY, json.dumps(est))

        out = os.path.join(self.tmp.name, "v.mp4")
        res = pipeline.render(os.path.join(os.environ["STICKMAN_PROJECTS"], self.pid), out=out, voice="eleven:" + NARR,
                              size=(240, 426), fps=10, tts_cfg=dict(api._eleven_cfg(api.load_cfg()), **studio._voice_cfg(
                                  os.path.join(os.environ["STICKMAN_PROJECTS"], self.pid)), natural_timing=True))
        urls = [c["url"] for c in self.net.calls if "/v1/text-to-speech/" in c["url"]]
        self.assertEqual([next(v for v in (NARR, GIRL) if v in u) for u in urls], [NARR, GIRL, NARR])
        self.assertEqual([c["body"]["text"] for c in self.net.calls if "/v1/text-to-speech/" in c["url"]], spoken)
        self.assertNotIn("sped up", res["message"])


if __name__ == "__main__":
    unittest.main()
