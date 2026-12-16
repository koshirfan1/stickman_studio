"""Every library / voice file is flushed to disk before it replaces the old one, so a crash can never leave a
zero-filled file (that is how prop.wardrobe.json and prop.washing_machine.json were lost)."""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import character_profiles, tts_eleven
from core.assets import prop_art

SHAPES = [{"t": "rect", "x": 20, "y": 40, "w": 60, "h": 10, "c": "wood"}, {"t": "rect", "x": 25, "y": 50, "w": 8, "h": 50, "c": "dark_wood"},
          {"t": "rect", "x": 67, "y": 50, "w": 8, "h": 50, "c": "dark_wood"}]


class OrderOfCalls:
    """Records 'fsync' and 'replace' in the order they happen."""
    def __init__(self):
        self.events = []
        self._real_fsync, self._real_replace = os.fsync, os.replace

    def fsync(self, fd):
        self.events.append("fsync")
        return self._real_fsync(fd)

    def replace(self, a, b):
        self.events.append("replace")
        return self._real_replace(a, b)

    def assert_synced_before_replace(self, test):
        test.assertIn("replace", self.events)
        test.assertLess(self.events.index("fsync"), self.events.index("replace"), self.events)


class AtomicWrites(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rec = OrderOfCalls()

    def tearDown(self):
        self.tmp.cleanup()

    def test_prop_art_save(self):
        with patch.object(prop_art, "ROOT", self.tmp.name), patch("os.fsync", self.rec.fsync), patch("os.replace", self.rec.replace):
            prop_art.save("prop.test_fsync", {"name": "t", "size": "small", "shapes": SHAPES})
        self.rec.assert_synced_before_replace(self)

    def test_character_profile_save(self):
        with patch.object(character_profiles, "PROFILE_DIR", self.tmp.name), \
             patch.object(character_profiles, "PROFILE_FILE", os.path.join(self.tmp.name, "p.json")), \
             patch("os.fsync", self.rec.fsync), patch("os.replace", self.rec.replace):
            cid = character_profiles.load_profiles()[0]["id"]
            character_profiles.save_profile(cid, {"personality": "calm"})
        self.rec.assert_synced_before_replace(self)

    def test_voice_clip_cache(self):
        with patch.object(tts_eleven, "CACHE_DIR", self.tmp.name), patch.object(tts_eleven, "synth", lambda *a, **k: b"ID3clip"), \
             patch("os.fsync", self.rec.fsync), patch("os.replace", self.rec.replace):
            tts_eleven.synth_cached({"api_key": "sk_test", "model": "eleven_multilingual_v2"}, "VoiceA12345", "Hello")
        self.rec.assert_synced_before_replace(self)


if __name__ == "__main__":
    unittest.main()
