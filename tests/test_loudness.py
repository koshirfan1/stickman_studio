"""Reference quality, step 9: an optional final loudness step. Measured with ffmpeg's EBU R128 meter, not by ear. Off by default."""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import engine, sfx
from core.agents import pipeline


def tone(path, level=0.03, seconds=6.0):
    sr = engine.SR
    t = np.arange(int(sr * seconds)) / sr
    engine.write_wav(path, sr, (np.sin(2 * np.pi * 220 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 3 * t)) * level).astype(np.float32))


def lufs(path):
    r = subprocess.run([engine.ffmpeg_exe(), "-hide_banner", "-nostats", "-i", path, "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True)
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)[-1])


def duration(path):
    r = subprocess.run([engine.ffmpeg_exe(), "-hide_banner", "-i", path], capture_output=True, text=True)
    h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr).groups()
    return int(h) * 3600 + int(m) * 60 + float(s)


class Measured(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.audio = os.path.join(self.tmp.name, "a.wav")
        tone(self.audio)

    def make(self, name, **kw):
        out = os.path.join(self.tmp.name, name + ".mp4")
        engine.generate("Salam. Kya haal hai.", out, audio=self.audio, size=(144, 256), fps=10, style={"look": "storybook"}, **kw)
        return out

    def test_off_leaves_the_mix_alone_and_adds_nothing_to_the_command(self):
        seen = []
        real = subprocess.Popen
        def spy(cmd, *a, **k):
            seen.append(list(cmd))
            return real(cmd, *a, **k)
        with patch.object(subprocess, "Popen", spy):
            out = self.make("off")
        self.assertFalse(any("loudnorm" in " ".join(c) for c in seen))
        self.assertLess(lufs(out), -30)                                        # the quiet voice stays quiet

    def test_on_brings_it_to_the_target(self):
        for target in (engine.LOUDNESS_DEFAULT, -20.0):
            self.assertAlmostEqual(lufs(self.make(f"t{target}", loudness=target)), target, delta=1.0)

    def test_a_loud_voice_is_eased_down_too(self):
        tone(self.audio, level=0.9)
        self.assertGreater(lufs(self.make("loud")), -12)
        self.assertAlmostEqual(lufs(self.make("loud16", loudness=-16.0)), -16.0, delta=1.0)

    def test_with_music_and_with_sound_effects(self):
        music = os.path.join(self.tmp.name, "m.wav")
        tone(music, level=0.05)
        self.assertAlmostEqual(lufs(self.make("music", loudness=-16.0, music=music, music_vol=0.3)), -16.0, delta=1.0)
        scenes = [{"text": "Salam.", "sfx": [{"id": "boing", "at": 1.0}], "shot": "s01"}, {"text": "Kya haal hai.", "shot": "s02"}]
        self.assertAlmostEqual(lufs(self.make("sfx", loudness=-16.0, scenes=scenes)), -16.0, delta=1.0)

    def test_the_video_keeps_its_length(self):
        a, b = self.make("len_off"), self.make("len_on", loudness=-16.0)
        self.assertAlmostEqual(duration(a), duration(b), delta=0.15)


class Brief(unittest.TestCase):
    def test_default_is_off_and_only_true_turns_it_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.join(tmp, "p")
            pipeline.init_project(d, script="Chacha: Salam.")
            self.assertIsNone(pipeline.project_loudness(d))
            brief = pipeline.read(d, "brief.json")
            for val, want in ((True, engine.LOUDNESS_DEFAULT), (False, None), ("yes", None), (1, None)):
                pipeline._write(d, "brief.json", dict(brief, loudness=val))
                self.assertEqual(pipeline.project_loudness(d), want, val)

    def test_the_api_validates_and_saves_it(self):
        from backend import api, studio
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["STICKMAN_PROJECTS"] = os.path.join(tmp, "projects")
            self.addCleanup(os.environ.pop, "STICKMAN_PROJECTS", None)
            old = api.CFG_FILE; api.CFG_FILE = os.path.join(tmp, "config.json")
            self.addCleanup(setattr, api, "CFG_FILE", old)
            c = api.app.test_client()
            pid = c.post("/v2/projects", json={"script": "Chacha: Salam.", "name": "T"}).get_json()["id"]
            put = lambda **kw: c.put(f"/v2/projects/{pid}/brief", json=kw)
            for bad in ("yes", 1, 0, None, "true"):
                self.assertEqual(put(loudness=bad).status_code, 400, bad)
            self.assertEqual(put(loudness=True).status_code, 200)
            self.assertEqual(pipeline.project_loudness(studio._dir(pid)), engine.LOUDNESS_DEFAULT)
            self.assertEqual(put(loudness=False).status_code, 200)
            self.assertIsNone(pipeline.project_loudness(studio._dir(pid)))


class Render(unittest.TestCase):
    def test_the_render_hash_changes_only_when_it_is_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.join(tmp, "p")
            pipeline.init_project(d, script="Chacha: Salam.\nGulu: Kya haal?")
            pipeline.run_step(d, "script"); pipeline.run_step(d, "shots")
            brief = pipeline.read(d, "brief.json")
            seen = []
            def fake(**kw):
                seen.append(kw)
                with open(kw["out"], "wb") as f:
                    f.write(b"x")
                return kw["out"], "ok"
            def go(loud):
                pipeline._write(d, "brief.json", dict(brief, **({"loudness": loud} if loud is not None else {})))
                with patch.object(engine, "generate", fake):
                    return pipeline.render(d, voice="silent", size=(144, 256), fps=10, force=False)
            go(None); go(None)
            self.assertEqual(len(seen), 1)                                      # cached
            go(False)
            self.assertEqual(len(seen), 1)                                      # explicit off = unchanged
            go(True)
            self.assertEqual(len(seen), 2)
            self.assertEqual(seen[1]["loudness"], engine.LOUDNESS_DEFAULT)
            self.assertNotIn("loudness", seen[0])


if __name__ == "__main__":
    unittest.main()
