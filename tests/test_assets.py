"""Offline tests for core/assets: manifest rules, the shipped library, registry loading and strict name matching."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.agents import vocab
from core.assets import manifest as mf
from core.assets import ai_props, character_art
from core.assets import matching
from core.assets.registry import KIND_DIR_MAP, AssetRegistry, default_registry


def good(**kw):
    m = dict(id="tea_stall", kind="prop", names=["tea stall", "dhaaba"], tags=["food"], size=[100, 80])
    m.update(kw)
    return m


class ManifestTests(unittest.TestCase):
    def test_valid_manifest_and_make(self):
        self.assertEqual(mf.validate_manifest(good()), [])
        m = mf.make_manifest(id="prop.mug", kind="prop", names=["mug"], description="a mug")
        self.assertEqual(m["source"], "procedural")
        self.assertEqual(m["description"], "a mug")
        with self.assertRaises(ValueError):
            mf.make_manifest(id="Bad Id", kind="prop", names=["x"])

    def test_the_mistakes_that_really_happened_are_rejected(self):
        cases = {
            "space in id": good(id="drawing room"),
            "upper-case id": good(id="Tea"),
            "mixed scripts in one word": good(names=["mandi", "\u0645\u0646andi"]),
            "leading space in a name": good(names=[" mosque"]),
            "upper-case name": good(names=["Drawing Room"]),
            "duplicate name": good(names=["mug", "mug"]),
            "source inside params": good(params={"source": "procedural"}),
            "unknown time": good(params={"times": ["subah"]}),
            "unknown weather": good(params={"weathers": ["saaf"]}),
            "bad size": good(size=[100, -1]),
            "bad kind": good(kind="spaceship"),
            "no names": good(names=[]),
            "non-string tag": good(tags=[1]),
            "description not a string": good(description=5),
            "bad source": good(source="magic"),
            "bad origin": good(origin="stolen"),
        }
        for label, m in cases.items():
            self.assertTrue(mf.validate_manifest(m), label)
        self.assertTrue(mf.validate_manifest([]))

    def test_separate_script_words_are_fine(self):
        self.assertEqual(mf.validate_manifest(good(names=["bazaar", "\u0628\u0627\u0632\u0627\u0631", "bawarchi khana"])), [])


class ShippedLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg = default_registry()

    def test_loads_clean(self):
        self.assertEqual(self.reg.errors, [])
        self.assertEqual(len(self.reg.ids("location")), 13)
        self.assertGreaterEqual(len(self.reg.ids("prop")), 10)
        self.assertEqual(self.reg.ids("character"), [
            "chacha", "gulu", "khala", "school_boy", "school_girl", "chai_wala", "traffic_police", "doctor",
            "grandmother", "grandfather", "farmer", "chef", "delivery_rider", "firefighter", "construction_worker",
        ])

    def test_no_name_belongs_to_two_assets(self):
        for kind in mf.VALID_KINDS:
            self.assertEqual(self.reg.name_conflicts(kind), {}, kind)

    def test_characters_keep_the_renderers_order(self):
        order = [(m["params"]["engine_index"], m["id"]) for m in self.reg.get_by_kind("character")]
        self.assertEqual(order, list(enumerate(self.reg.ids("character"))))
        self.assertEqual(list(vocab.CAST), self.reg.ids("character"))
        self.assertTrue(all(vocab.CAST_INFO[c] for c in vocab.CAST))

    def test_added_characters_have_valid_drawings(self):
        for manifest in self.reg.get_by_kind("character")[3:]:
            shapes = manifest["params"]["shapes"]
            self.assertEqual(ai_props.validate_shapes(shapes), [], manifest["id"])
            self.assertEqual(ai_props.quality_problems(shapes), [], manifest["id"])
            self.assertEqual(manifest["source"], "vector")
            self.assertIsNotNone(character_art.image(manifest["id"], 160))

    def test_defaults_exist_and_agents_use_the_library(self):
        self.assertIn(mf.DEFAULT_LOCATION, self.reg.ids("location"))
        self.assertIn(mf.DEFAULT_SPEAKER, self.reg.ids("character"))
        self.assertEqual(list(vocab.LOCATIONS), self.reg.ids("location"))
        self.assertEqual(list(vocab.PROPS), self.reg.ids("prop"))
        self.assertEqual(vocab.TIME_LIST, mf.TIMES)
        self.assertEqual(vocab.WEATHER_LIST, mf.WEATHERS)
        self.assertEqual(vocab.EMOTION_LIST, mf.EMOTIONS)

    def test_indoor_places_are_not_tagged_outdoor(self):
        for loc in ("home", "kitchen", "drawing_room", "hospital", "office", "police_station"):
            tags = self.reg.get(loc, "location")["tags"]
            self.assertIn("indoor", tags, loc)
            self.assertNotIn("outdoor", tags, loc)

    def test_urdu_script_and_roman_urdu_names_resolve(self):
        for text, want in [("\u0628\u0627\u0632\u0627\u0631", "bazaar"), ("\u06af\u0644\u06cc", "street"), ("sadak", "road"),
                           ("khet", "field"), ("ghar", "home"), ("thana", "police_station"), ("market", "bazaar"),
                           ("Drawing Room", "drawing_room"), ("drawing_room", "drawing_room")]:
            self.assertEqual(self.reg.resolve(text, "location"), want, text)

    def test_matching_is_strict(self):
        for text in ("workshop", "a", "ed", "bank", "spaceship", "", None, "school bus"):
            self.assertIsNone(self.reg.resolve(text, "location"), text)
        self.assertEqual(self.reg.resolve("masjd", "location"), "masjid")   # a close spelling still works
        self.assertEqual(self.reg.find_in_text("location", "pehle school phir park gaye"), ["school", "park"])
        self.assertEqual(self.reg.find_in_text("location", "scholarship workshop"), [])

    def test_tags_and_lookup(self):
        self.assertIn("kitchen", self.reg.by_tag("cooking", "location"))
        self.assertEqual(self.reg.get("tree", "prop"), None)
        self.assertEqual(self.reg.get("prop.tree", "prop")["kind"], "prop")
        self.assertEqual(self.reg.get("bazaar")["kind"], "location")
        self.assertIsNone(self.reg.get("nope"))

    def test_library_is_shipped_in_the_installer(self):
        with open(os.path.join(ROOT, "electron", "package.json"), encoding="utf-8") as f:
            res = json.load(f)["build"]["extraResources"]
        core = next(r for r in res if r["from"] == "../core")
        self.assertIn("**/*.json", core["filter"])   # without it the installed app has an empty library


class BrokenLibraryTests(unittest.TestCase):
    def test_problems_are_reported_not_swallowed(self):
        with tempfile.TemporaryDirectory() as root:
            loc = os.path.join(root, KIND_DIR_MAP["location"])
            os.makedirs(loc)

            def put(name, obj):
                with open(os.path.join(loc, name), "w", encoding="utf-8") as f:
                    f.write(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False))

            put("ok.json", dict(id="ok", kind="location", names=["ok"], tags=[]))
            put("broken.json", "{ not json")
            put("wrongname.json", dict(id="other", kind="location", names=["other"], tags=[]))
            put("wrongkind.json", dict(id="wrongkind", kind="prop", names=["x"], tags=[]))
            put("invalid.json", dict(id="Invalid Id", kind="location", names=["x"], tags=[]))
            reg = AssetRegistry(root).load()
            self.assertEqual(reg.ids("location"), ["ok"])   # the good one still loads
            text = "\n".join(reg.errors)
            for needle in ("broken.json: cannot read", "file name must be 'other.json'", "does not match its folder",
                           "invalid.json"):
                self.assertIn(needle, text)

    def test_missing_library_is_an_error(self):
        reg = AssetRegistry("/no/such/folder").load()
        self.assertTrue(any("not found" in e for e in reg.errors))
        self.assertEqual(reg.ids("location"), [])


class MatchingTests(unittest.TestCase):
    def test_resolve_and_find(self):
        table = {"tree": ["ped", "darakht"], "tea": ["chai"]}
        self.assertEqual(matching.resolve_in(table, "PED "), "tree")
        self.assertEqual(matching.resolve_in(table, "darkht"), "tree")
        self.assertIsNone(matching.resolve_in(table, "ca"))
        self.assertEqual(matching.find_in_text(table, "chai aur ped"), ["tea", "tree"])
        self.assertEqual(matching.find_in_text(table, "chai aur ped", skip=("ped",)), ["tea"])


if __name__ == "__main__":
    unittest.main()


class BrokenManifestDoesNotStopTheApp(unittest.TestCase):
    """An invalid manifest (for example one copied in by hand) is skipped with a warning; the backend still starts."""

    def test_backend_imports_with_a_bad_manifest_present(self):
        import shutil
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "stickman_studio")
            shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__", "tests", "electron"))
            loc = os.path.join(root, "core", "assets", "library", "locations")
            with open(os.path.join(loc, "drawing room.json"), "w", encoding="utf-8") as f:
                json.dump({"id": "drawing room", "kind": "location", "names": ["x"], "tags": [], "params": {"source": "procedural"}}, f)
            r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); import backend.api as a; "
                                "from core.agents import vocab; print(len(vocab.LOCATIONS))" % root],
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr[-600:])
            self.assertEqual(r.stdout.strip(), "13")
            self.assertIn("drawing room.json", r.stderr)   # and it said why
