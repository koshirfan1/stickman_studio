"""Automated tests for Stickman Studio (API, Whisper, CLI, and MP4 rendering)."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from backend import api
from core import ai, engine


class StickmanStudioTests(unittest.TestCase):
    def setUp(self):
        self.client = api.app.test_client()

    def test_basic_endpoints(self):
        for route in ("/health", "/voices", "/themes", "/options", "/config"):
            res = self.client.get(route)
            self.assertEqual(res.status_code, 200, route)

    def test_split_and_preview(self):
        res = self.client.post(
            "/split_script",
            json={"script": "Hello world! How are you? Everything works great."},
        )
        self.assertEqual(res.status_code, 200)
        scenes = res.get_json()["scenes"]
        self.assertEqual(len(scenes), 3)
        self.assertEqual(scenes[0]["pose"], "excited")
        self.assertEqual(scenes[1]["pose"], "question")

        prev = self.client.post(
            "/preview",
            json={
                "text": "Test caption",
                "theme": "rain",
                "pose": "question",
                "style": {"color": "#1a237e", "hat": "top", "glasses": True},
            },
        )
        self.assertEqual(prev.status_code, 200)
        self.assertTrue(prev.get_json()["image"].startswith("data:image/png;base64,"))

    def test_wrap_empty_text(self):
        renderer = engine.Renderer(360, 640, "Title", "Sub", True)
        self.assertEqual(renderer.wrap(None, "", renderer.Fc, 200), [])
        self.assertEqual(renderer.wrap(None, "   ", renderer.Fc, 200), [])

    def test_whisper_and_video_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            audio_file = os.path.join(tmp, "speech.mp3")
            try:
                engine.synth_edge(
                    ["Hello Stickman Studio! How are you today?"],
                    "en-GB-RyanNeural",
                    1.0,
                    [audio_file],
                )
            except Exception:
                audio_file = os.path.join(tmp, "tone.wav")
                t = np.linspace(0, 1.5, 24000 * 1 + 12000, dtype=np.float32)
                engine.write_wav(audio_file, 24000, 0.2 * np.sin(2 * np.pi * 440 * t))

            tr_res = self.client.post(
                "/transcribe",
                json={"audio": audio_file, "model_size": "tiny"},
            )
            self.assertEqual(tr_res.status_code, 200, tr_res.get_json())
            tr_data = tr_res.get_json()
            scenes = tr_data["scenes"] or [
                {"text": "Fallback scene", "theme": "rain", "pose": "excited"}
            ]

            out_mp4 = os.path.join(tmp, "out.mp4")
            gen_res = self.client.post(
                "/generate",
                json={
                    "audio": audio_file,
                    "scenes": scenes,
                    "size": [360, 640],
                    "fps": 15,
                    "title": "Test Title",
                    "style": {"color": "#0f0f0f", "hat": "cap", "glasses": True},
                    "out": out_mp4,
                },
            )
            self.assertEqual(gen_res.status_code, 200)
            job_id = gen_res.get_json()["job_id"]

            status_data = {}
            for _ in range(180):
                status_data = self.client.get(f"/status/{job_id}").get_json()
                if status_data["status"] in ("completed", "failed"):
                    break
                time.sleep(0.25)

            self.assertEqual(status_data.get("status"), "completed", status_data)
            self.assertTrue(os.path.exists(out_mp4))
            self.assertGreater(os.path.getsize(out_mp4), 1000)

            # Verify CLI runner end-to-end as well (silent fast render)
            cli_mp4 = os.path.join(tmp, "cli_out.mp4")
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "core.cli",
                    "--script",
                    "Stickman CLI test works!",
                    "--voice",
                    "silent",
                    "--duration",
                    "2",
                    "--size",
                    "360x640",
                    "--fps",
                    "10",
                    "--out",
                    cli_mp4,
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertTrue(os.path.exists(cli_mp4), proc.stdout + proc.stderr)
            self.assertGreater(os.path.getsize(cli_mp4), 1000)


if __name__ == "__main__":
    unittest.main()
