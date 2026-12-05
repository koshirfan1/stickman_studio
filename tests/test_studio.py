"""Fast offline automated tests for Stickman Studio (API, Whisper logic, CLI, and MP4 rendering)."""
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from backend import api
from core import engine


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

    def test_transcribe_route_with_mocked_whisper_no_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav = os.path.join(tmp, "tone.wav")
            t = np.linspace(0, 1.5, 24000 + 12000, dtype=np.float32)
            engine.write_wav(wav, 24000, 0.2 * np.sin(2 * np.pi * 440 * t))

            fake_words = [
                types.SimpleNamespace(word="How", start=0.1, end=0.3),
                types.SimpleNamespace(word="are", start=0.3, end=0.5),
                types.SimpleNamespace(word="you?", start=0.5, end=0.8),
                types.SimpleNamespace(word="Awesome!", start=0.9, end=1.3),
            ]
            fake_seg = types.SimpleNamespace(
                start=0.1, end=1.3, text="How are you? Awesome!", words=fake_words
            )
            fake_info = types.SimpleNamespace(language="en", duration=1.5)

            class FakeModel:
                def transcribe(self, *args, **kwargs):
                    return [fake_seg], fake_info

            with patch.object(engine, "_load_whisper_model", return_value=FakeModel()):
                res = self.client.post("/transcribe", json={"audio": wav, "model_size": "small"})
                self.assertEqual(res.status_code, 200, res.get_json())
                data = res.get_json()
                self.assertEqual(data["language"], "en")
                self.assertEqual(len(data["scenes"]), 2)
                self.assertEqual(data["scenes"][0]["pose"], "question")
                self.assertEqual(data["scenes"][1]["pose"], "excited")

    def test_video_generation_api_and_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav = os.path.join(tmp, "tone.wav")
            t = np.linspace(0, 1.5, 24000 + 12000, dtype=np.float32)
            engine.write_wav(wav, 24000, 0.2 * np.sin(2 * np.pi * 440 * t))

            out_mp4 = os.path.join(tmp, "out.mp4")
            gen_res = self.client.post(
                "/generate",
                json={
                    "audio": wav,
                    "scenes": [
                        {"text": "First timed scene!", "start": 0.0, "end": 0.7, "theme": "rain", "pose": "excited"},
                        {"text": "Second timed scene?", "start": 0.7, "end": 1.4, "theme": "night", "pose": "question"},
                    ],
                    "size": [360, 640],
                    "fps": 12,
                    "title": "Test Title",
                    "style": {"color": "#0f0f0f", "hat": "cap", "glasses": True},
                    "out": out_mp4,
                },
            )
            self.assertEqual(gen_res.status_code, 200)
            job_id = gen_res.get_json()["job_id"]

            status_data = {}
            for _ in range(120):
                status_data = self.client.get(f"/status/{job_id}").get_json()
                if status_data["status"] in ("completed", "failed"):
                    break
                time.sleep(0.1)

            self.assertEqual(status_data.get("status"), "completed", status_data)
            self.assertTrue(os.path.exists(out_mp4))
            self.assertGreater(os.path.getsize(out_mp4), 1000)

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
