"""Comedy mode, step 1: sound effects. Offline: the kit is made by ffmpeg, the voice is a generated tone, no AI."""
import math
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from backend import api, studio
from core import engine, sfx
from core.agents import pipeline, schemas

SCRIPT = {"lines": [{"id": 1, "speaker": "chacha", "text": "Pehli baat."},
                    {"id": 2, "speaker": "chacha", "text": "Doosri baat."},
                    {"id": 3, "speaker": "chacha", "text": "Teesri baat."}]}
FF = engine.ffmpeg_exe()


def samples(path, rate=22050):
    """Mono float samples of a media file's audio, decoded by ffmpeg."""
    raw = subprocess.run([FF, "-loglevel", "error", "-i", path, "-f", "s16le", "-ac", "1", "-ar", str(rate), "-"],
                         capture_output=True, check=True).stdout
    return [v / 32768 for v in struct.unpack(f"<{len(raw) // 2}h", raw)], rate


def rms(x, rate, a, b):
    seg = x[int(a * rate):int(b * rate)]
    return math.sqrt(sum(v * v for v in seg) / max(1, len(seg)))


def onset(x, rate, after=0.0, thr=0.02):
    for i in range(int(after * rate), len(x)):
        if abs(x[i]) > thr:
            return i / rate
    return None


def duration(path):
    out = subprocess.run([FF.replace("ffmpeg", "ffprobe") if os.path.exists(FF.replace("ffmpeg", "ffprobe")) else "ffprobe",
                          "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path], capture_output=True, text=True)
    return float(out.stdout.strip())


def tone(path, secs, freq=220, amp=0.2, rate=22050):
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(32767 * amp * math.sin(2 * math.pi * freq * i / rate))) for i in range(int(secs * rate))))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.object(sfx, "ROOT", os.path.join(self.tmp.name, "sfx"))      # never the real ~/.stickman_studio
        p.start(); self.addCleanup(p.stop)

    def render(self, scenes, name="o.mp4", audio=None, secs=4, music=None, **kw):
        out = os.path.join(self.tmp.name, name)
        engine.generate("", out, duration=secs, audio=audio, voice="silent", size=(144, 256), fps=10, scenes=scenes, music=music, **kw)
        return out


class Kit(Base):
    def test_every_sound_is_short_and_made_the_same_way_every_time(self):
        self.assertEqual(set(sfx.IDS), {"pop", "whoosh", "boing", "thud", "slap", "ding", "record_scratch", "slurp", "gasp", "sparkle"})
        for i in sfx.IDS:
            self.assertLess(sfx.duration(i), 1.5, i)
            self.assertGreater(sfx.duration(i), 0.05, i)
        other = os.path.join(self.tmp.name, "other")
        for i in sfx.IDS:
            with open(sfx.path_for(i), "rb") as a, open(sfx.path_for(i, other), "rb") as b:
                self.assertEqual(a.read(), b.read(), i)

    def test_a_sound_is_made_once_and_the_version_is_in_its_name(self):
        p = sfx.path_for("pop")
        self.assertIn(f".v{sfx.GENERATOR_VERSION}.", os.path.basename(p))
        m = os.path.getmtime(p)
        self.assertEqual(sfx.path_for("pop"), p)
        self.assertEqual(os.path.getmtime(p), m)
        with self.assertRaises(KeyError):
            sfx.path_for("laser")

    def test_bad_cues_are_dropped_with_a_note_and_good_ones_kept(self):
        rep = []
        got = sfx.clean_cues([{"id": "Boing", "at": 1.5}, {"id": "laser", "at": 1}, {"id": "pop", "at": "soon"},
                              {"id": "pop", "at": -1}, {"id": "ding"}, {"id": "thud", "at": 2, "vol": 3}, {"id": "slap", "at": 2, "vol": 0.3},
                              "pop", {"id": "gasp", "at": True}], rep, "shot s01")
        self.assertEqual(got, [{"id": "boing", "at": 1.5}, {"id": "thud", "at": 2.0}, {"id": "slap", "at": 2.0, "vol": 0.3}])
        self.assertEqual(len(rep), 7, rep)
        self.assertEqual(sfx.clean_cues("pop", rep), [])
        self.assertEqual(sfx.clean_cues(None), [])


class Plan(Base):
    def shots(self, **extra):
        rep = []
        doc = schemas.normalize_shots({"shots": [{"line_ids": [1, 2, 3], "location": "park", **extra}]}, SCRIPT, rep)
        return doc["shots"], rep

    def test_cues_are_kept_in_the_shot_and_unknown_ids_are_reported(self):
        doc, rep = self.shots(sfx=[{"id": "boing", "at": 1.0}, {"id": "laser", "at": 2.0}])
        self.assertEqual(doc["shots"][0]["sfx"], [{"id": "boing", "at": 1.0}])
        self.assertTrue(any("laser" in r for r in rep))
        again = schemas.normalize_shots(doc, SCRIPT)["shots"]
        self.assertEqual(again["shots"][0]["sfx"], [{"id": "boing", "at": 1.0}])        # survives being normalised again

    def test_no_cues_means_no_field_and_the_same_scenes_as_before(self):
        doc, _ = self.shots()
        self.assertNotIn("sfx", doc["shots"][0])
        sc = pipeline.to_engine_scenes(SCRIPT, doc)
        self.assertTrue(all("sfx" not in s and "shot" not in s for s in sc))

    def test_cues_reach_the_engine_and_change_the_plan_fingerprint_only_while_switched_on(self):
        plain, _ = self.shots()
        cued, _ = self.shots(sfx=[{"id": "thud", "at": 1.0}])
        self.assertTrue(all(s["sfx"] == [{"id": "thud", "at": 1.0}] and s["shot"] == "s01" for s in pipeline.to_engine_scenes(SCRIPT, cued)))
        self.assertNotEqual(pipeline.plan_hash(SCRIPT, plain), pipeline.plan_hash(SCRIPT, cued))
        self.assertEqual(pipeline.plan_hash(SCRIPT, plain), pipeline.plan_hash(SCRIPT, cued, "audio", False))
        self.assertTrue(all("sfx" not in s for s in pipeline.to_engine_scenes(SCRIPT, cued, "audio", False)))


class Mix(Base):
    def scenes(self, cues, second=None):
        s = [{"text": "Pehli baat.", "shot": "s01", "sfx": cues}, {"text": "Doosri baat.", "shot": "s02"}]
        if second: s[1]["sfx"] = second
        return s

    def test_the_cue_lands_at_its_second_and_the_video_keeps_its_length(self):
        base = self.render([{"text": "Pehli baat."}, {"text": "Doosri baat."}], "plain.mp4")
        out = self.render(self.scenes([{"id": "thud", "at": 1.5, "vol": 1}]), "cued.mp4")
        self.assertAlmostEqual(duration(out), duration(base), delta=0.06)
        x, r = samples(out)
        self.assertAlmostEqual(first_sound(x, r), 1.5, delta=0.05)

    def test_overlapping_cues_both_sound_and_a_later_cue_lands_on_time(self):
        one = self.render(self.scenes([{"id": "ding", "at": 1.0, "vol": 0.5}]), "one.mp4")
        two = self.render(self.scenes([{"id": "ding", "at": 1.0, "vol": 0.5}, {"id": "ding", "at": 1.1, "vol": 0.5}]), "two.mp4")
        x1, r = samples(one); x2, _ = samples(two)
        self.assertGreater(rms(x2, r, 1.0, 1.5), rms(x1, r, 1.0, 1.5) * 1.2)
        late = self.render(self.scenes([{"id": "pop", "at": 1.2}], [{"id": "slap", "at": 3.0}]), "late.mp4")
        self.assertAlmostEqual(first_sound(samples(late)[0], r), 1.2, delta=0.05)
        x3 = samples(late)[0]
        self.assertGreater(rms(x3, r, 3.0, 3.2), 0.01)                         # the second shot's cue is there too

    def test_cues_outside_their_shot_are_dropped_and_reported(self):
        out = os.path.join(self.tmp.name, "late.mp4")
        _, msg = engine.generate("", out, duration=4, voice="silent", size=(144, 256), fps=10,
                                 scenes=self.scenes([{"id": "pop", "at": 3.9}]))
        self.assertIn("outside the shot", msg)
        x, r = samples(out)
        self.assertIsNone(onset(x, r, 0.0))

    def test_the_voice_keeps_its_level_and_nothing_changes_without_cues(self):
        voice = os.path.join(self.tmp.name, "voice.wav"); tone(voice, 4.0, amp=0.3)
        plan = lambda cues: [{"text": "Pehli baat.", "start": 0.2, "end": 1.9, "shot": "s01", **({"sfx": cues} if cues else {})},
                             {"text": "Doosri baat.", "start": 2.0, "end": 3.9}]
        plain = self.render(plan(None), "p.mp4", audio=voice)
        cued = self.render(plan([{"id": "boing", "at": 1.0, "vol": 1}]), "c.mp4", audio=voice)
        xp, r = samples(plain); xc, _ = samples(cued)
        self.assertAlmostEqual(duration(cued), duration(plain), delta=0.06)
        self.assertAlmostEqual(rms(xc, r, 0.1, 0.9), rms(xp, r, 0.1, 0.9), delta=0.004)      # before the cue
        self.assertAlmostEqual(rms(xc, r, 2.5, 3.8), rms(xp, r, 2.5, 3.8), delta=0.004)      # after it (boing is ~0.95 s long)
        self.assertGreater(rms(xc, r, 1.0, 1.6), rms(xp, r, 1.0, 1.6))
        again = self.render(plan(None), "p2.mp4", audio=voice)                                # no cues: same audio as before, sample for sample
        self.assertEqual(samples(again)[0], xp)

    def test_without_cues_ffmpeg_gets_exactly_the_old_command(self):
        for music in (None, os.path.join(self.tmp.name, "m.wav")):
            if music: tone(music, 1.0)
            seen = []
            real = subprocess.Popen
            def spy(cmd, *a, **k):
                seen.append(list(cmd)); return real(cmd, *a, **k)
            with patch.object(engine.subprocess, "Popen", spy):
                self.render([{"text": "Pehli baat."}], "x.mp4", music=music)
            cmd = seen[0]
            if music:
                self.assertEqual(cmd[cmd.index("-filter_complex") + 1],
                                 "[2:a]volume=0.15[m];[1:a][m]amix=inputs=2:duration=first:dropout_transition=0,volume=2[a]")
            else:
                self.assertNotIn("-filter_complex", cmd)
                self.assertEqual(cmd.count("-i"), 2)

    def test_cues_mix_over_music_too(self):
        music = os.path.join(self.tmp.name, "m.wav"); tone(music, 1.0, amp=0.1)
        # shot s01 (the first line) ends at ~1.78 s in a 4 s silent render, so the cue must start inside it
        out = self.render(self.scenes([{"id": "ding", "at": 1.5, "vol": 1}]), "m.mp4", music=music)
        x, r = samples(out)
        self.assertGreater(rms(x, r, 1.5, 1.9), rms(x, r, 0.6, 1.0))


def first_sound(x, rate, thr=0.01):
    return onset(x, rate, 0.0, thr)


class Brief(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        os.environ["STICKMAN_PROJECTS"] = os.path.join(self.tmp.name, "projects")
        self.addCleanup(os.environ.pop, "STICKMAN_PROJECTS", None)
        self._cfg = api.CFG_FILE; api.CFG_FILE = os.path.join(self.tmp.name, "config.json")
        self.addCleanup(setattr, api, "CFG_FILE", self._cfg)
        from core.assets import prop_art
        p = patch.object(prop_art, "ROOT", os.path.join(self.tmp.name, "props")); p.start(); self.addCleanup(p.stop)
        prop_art._cache.clear(); self.addCleanup(prop_art._cache.clear)
        self.c = api.app.test_client()
        r = self.c.post("/v2/projects", json={"script": "Chacha: Salam.\nGulu: Kya haal hai?", "name": "T"})
        self.pid = r.get_json()["id"]; self.d = studio._dir(self.pid)

    def put(self, **kw):
        return self.c.put(f"/v2/projects/{self.pid}/brief", json=kw)

    def test_switch_and_volume_are_validated_and_saved(self):
        self.assertEqual(pipeline.project_sfx(self.d), (True, 0.7))
        for bad in ({"sfx": "yes"}, {"sfx": 1}, {"sfx_vol": 2}, {"sfx_vol": -0.1}, {"sfx_vol": "loud"}, {"sfx_vol": True}):
            self.assertEqual(self.put(**bad).status_code, 400, bad)
        r = self.put(sfx=False, sfx_vol=0.4)
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(pipeline.project_sfx(self.d), (False, 0.4))

    def test_a_cue_in_a_saved_shot_plays_in_the_render_and_the_switch_makes_it_stale(self):
        self.c.post(f"/v2/projects/{self.pid}/run", json={"step": "shots"})
        shots = [dict(s) for s in self.c.get(f"/v2/projects/{self.pid}").get_json()["shots"]["shots"]]
        shots[0]["sfx"] = [{"id": "pop", "at": 1.0}, {"id": "laser", "at": 1.2}]
        r = self.c.put(f"/v2/projects/{self.pid}/shots", json={"shots": shots})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self.c.get(f"/v2/projects/{self.pid}").get_json()["shots"]["shots"][0]["sfx"], [{"id": "pop", "at": 1.0}])
        with patch.object(sfx, "ROOT", os.path.join(self.tmp.name, "sfx")):
            out = os.path.join(self.tmp.name, "v.mp4")
            res = pipeline.render(self.d, out=out, voice="silent", size=(144, 256), fps=8, duration=6)
        self.assertEqual(res["status"], "done")
        x, r_ = samples(out)
        self.assertAlmostEqual(first_sound(x, r_), 1.0, delta=0.05)
        self.assertFalse(self.c.get(f"/v2/projects/{self.pid}").get_json()["render"]["stale"])
        self.put(sfx=False)
        self.assertTrue(self.c.get(f"/v2/projects/{self.pid}").get_json()["render"]["stale"])


if __name__ == "__main__":
    unittest.main()
