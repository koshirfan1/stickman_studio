"""The Studio screens (electron/renderer) run in a headless DOM (jsdom) against the real backend with fake voices and a fake AI.

Needs node and `npm install` once in tests/ui; without them the browser run is skipped (the source rules below always run).
"""
import glob
import os
import re
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(ROOT, "tests", "ui")
JS = sorted(glob.glob(os.path.join(ROOT, "electron", "renderer", "js", "*.js")))


class Screens(unittest.TestCase):
    def test_voices_design_and_shot_cards_work_in_a_headless_dom(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        if not os.path.isdir(os.path.join(UI, "node_modules", "jsdom")):
            self.skipTest("run `npm install` in tests/ui once to run the screens in a headless DOM")
        run = subprocess.run([node, "run.js"], cwd=UI, env=dict(os.environ, PYTHON=sys.executable), capture_output=True, text=True, timeout=280)
        self.assertEqual(run.returncode, 0, run.stdout[-4000:] + run.stderr[-2000:])
        self.assertRegex(run.stdout, r"\d+ UI checks passed")


class SourceRules(unittest.TestCase):
    """Rules of the task for every screen script: DOM is built with h() (no markup from user or AI text) and failures are shown in the page."""
    def read(self, path):
        """The script without its comments (a comment may say "no alert()" without calling it)."""
        with open(path, encoding="utf-8") as f:
            code = f.read()
        code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)
        return re.sub(r"(?<![:'\"\w])//[^\n]*", "", code)

    def test_no_markup_is_assigned_from_text(self):
        for path in JS:
            code = self.read(path)
            self.assertIsNone(re.search(r"\.(innerHTML|outerHTML)\s*[+]?=|insertAdjacentHTML|document\.write\(", code), os.path.basename(path))

    def test_no_alert_confirm_or_prompt(self):
        for path in JS:
            self.assertIsNone(re.search(r"(?<![\w.$])(alert|confirm|prompt)\(", self.read(path)), os.path.basename(path))

    def test_the_voice_screens_never_touch_an_api_key(self):
        code = self.read(os.path.join(ROOT, "electron", "renderer", "js", "voices.js"))
        self.assertIsNone(re.search(r"(?<!has_eleven_)api_key|apikey|xi-api-key", code, re.I))      # has_eleven_api_key is only a yes/no flag


if __name__ == "__main__":
    unittest.main()
