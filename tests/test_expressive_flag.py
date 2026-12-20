"""Reference quality, step 5: the library says honestly which characters can change face and hands. Offline."""
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from backend import api
from core.agents import director_v2, vocab
from core.assets import character_art, drawn
from core.storybook import CAST


class Flag(unittest.TestCase):
    def test_exactly_the_code_drawn_characters_are_expressive(self):
        got = drawn.drawn()
        self.assertEqual(got["expressive"], {"chacha", "gulu", "khala"})
        self.assertEqual(len(CAST), 3)                                  # the renderer's own list of code-drawn characters has the same size
        self.assertEqual([c for c in vocab.CAST][:3], ["chacha", "gulu", "khala"])
        self.assertTrue(got["expressive"] <= set(got["cast"]))

    def test_the_other_characters_count_as_drawn_only_when_they_have_a_picture(self):
        got = drawn.drawn()
        for c in vocab.CAST:
            if c not in drawn.CODE_DRAWN:
                self.assertEqual(c in got["cast"], character_art.has_art(c), c)
        with patch.object(character_art, "has_art", lambda c: c != "doctor"):
            now = drawn.drawn()
        self.assertNotIn("doctor", now["cast"])
        self.assertIn("chai_wala", now["cast"])
        self.assertIn("chacha", now["cast"])                            # code-drawn characters never depend on library art

    def test_nothing_else_about_what_is_drawn_changed(self):
        got = drawn.drawn()
        self.assertEqual(set(got), {"cast", "expressive", "location", "prop"})
        self.assertTrue(got["location"] and got["prop"])


class Api(unittest.TestCase):
    def setUp(self):
        self.c = api.app.test_client()

    def test_vocab_and_library_carry_the_flag_and_hide_no_one(self):
        cast = self.c.get("/v2/vocab").get_json()["cast"]
        self.assertEqual([c["id"] for c in cast], list(vocab.CAST))
        self.assertEqual({c["id"] for c in cast if c["expressive"]}, {"chacha", "gulu", "khala"})
        rows = self.c.get("/v2/assets?kind=character").get_json()["assets"]
        self.assertEqual(len(rows), len(vocab.CAST))
        self.assertEqual({r["id"] for r in rows if r["expressive"]}, {"chacha", "gulu", "khala"})


class Director(unittest.TestCase):
    def test_the_character_list_says_which_ones_are_static(self):
        text = director_v2.library_summary()
        line = [r for r in text.splitlines() if r.startswith("characters:")][0]
        self.assertEqual(line.count("static picture"), len(vocab.CAST) - 3)
        for c in ("chacha", "gulu", "khala"):
            seg = [s for s in line[len("characters: "):].split("; ") if s.startswith(c + ":")][0]
            self.assertNotIn("static", seg)
        self.assertIn("doctor", line)                                    # nobody is hidden

    def test_a_summary_given_no_flag_is_as_before(self):
        base = dict(drawn.drawn())
        base.pop("expressive")
        line = [r for r in director_v2.library_summary(base).splitlines() if r.startswith("characters:")][0]
        self.assertNotIn("static picture", line)


if __name__ == "__main__":
    unittest.main()
