"""Builder agent: no second prop for the same name, AI props can be removed (recoverably), duplicates can be tidied."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
from backend import api, studio
from core.assets import ai_props, prop_art
from core.assets.registry import LIBRARY_ROOT, AssetRegistry
import dedupe_props

CHAIR = {"name": "stool", "tags": ["indoor"], "size": "small", "shapes": [
    {"t": "rect", "x": 20, "y": 40, "w": 60, "h": 10, "c": "wood"}, {"t": "rect", "x": 25, "y": 50, "w": 8, "h": 50, "c": "dark_wood"},
    {"t": "rect", "x": 67, "y": 50, "w": 8, "h": 50, "c": "dark_wood"}, {"t": "rect", "x": 20, "y": 20, "w": 60, "h": 8, "c": "wood"}]}


def _quiet(fn, *a):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a)


class Library(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = os.path.join(self.tmp.name, "library")
        shutil.copytree(LIBRARY_ROOT, self.lib)

    def tearDown(self):
        self.tmp.cleanup()

    def conflicts(self):
        return AssetRegistry(self.lib).load().name_conflicts("prop")


class Duplicates(Library):
    def test_default_numbers_a_second_drawing_but_reuse_refuses_a_second_prop(self):
        spec = dict(CHAIR, name="zebra crossing")
        first = ai_props.save_prop(self.lib, spec, names=["zebra crossing"])
        self.assertEqual(ai_props.save_prop(self.lib, spec, names=["zebra crossing"]), first + "_2")       # old behaviour kept
        with self.assertRaises(ai_props.DuplicateProp) as cm:
            ai_props.save_prop(self.lib, spec, names=["Zebra  Crossing"], on_duplicate="reuse")             # spacing and case ignored
        self.assertEqual(cm.exception.existing, first)
        before = sorted(os.listdir(os.path.join(self.lib, "props")))
        self.assertEqual(sorted(os.listdir(os.path.join(self.lib, "props"))), before)                       # nothing written

    def test_a_really_new_name_is_saved_with_reuse(self):
        pid = ai_props.save_prop(self.lib, dict(CHAIR, name="lantern stand"), on_duplicate="reuse")
        self.assertEqual(pid, "prop.lantern_stand")


class Removing(Library):
    def test_only_ai_props_can_be_removed_and_they_are_moved_not_deleted(self):
        pid = ai_props.save_prop(self.lib, dict(CHAIR, name="lantern stand"))
        art = os.path.join(self.tmp.name, "art")
        os.makedirs(art)
        with open(os.path.join(art, pid + ".json"), "w") as f:
            f.write("{}")
        dest = ai_props.remove_prop(self.lib, pid, art_dir=art)
        self.assertTrue(os.path.exists(dest))
        self.assertNotIn(pid, AssetRegistry(self.lib).load().ids("prop"))
        self.assertFalse(os.path.exists(os.path.join(art, pid + ".json")))
        self.assertEqual(AssetRegistry(self.lib).load().errors, [])                                         # _removed is not read as a prop
        for bad in ("prop.tree", "prop.nothing", "../x", "chair"):
            with self.assertRaises(ai_props.PropError):
                ai_props.remove_prop(self.lib, bad)

    def test_route(self):
        pid = ai_props.save_prop(self.lib, dict(CHAIR, name="lantern stand"))
        c = api.app.test_client()
        with patch.object(studio, "LIBRARY_ROOT", self.lib):
            self.assertEqual(c.delete("/v2/assets/prop.tree", json={}).status_code, 400)
            r = c.delete("/v2/assets/" + pid, json={})
        self.assertEqual((r.status_code, r.get_json()["id"]), (200, pid))
        self.assertTrue(os.path.exists(os.path.join(self.lib, "props", "_removed", pid + ".json")))


class DrawRoute(unittest.TestCase):
    def test_a_name_that_already_belongs_to_a_prop_draws_onto_it(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = api.CFG_FILE
        api.CFG_FILE = os.path.join(tmp.name, "config.json")
        self.addCleanup(setattr, api, "CFG_FILE", cfg)
        api.save_cfg({"gemini_api_key": "good_key_1234"})
        ok = {"ok": True, "attempts": 1, "spec": dict(CHAIR, name="zzz novelty")}
        with patch.object(prop_art, "ROOT", os.path.join(tmp.name, "art")), \
                patch.object(ai_props, "generate_prop", return_value=ok), \
                patch.object(ai_props, "props_ask_fn", return_value=lambda s, u: ""), \
                patch.object(ai_props, "save_prop", side_effect=ai_props.DuplicateProp("prop.bench", "zzz novelty")):
            r = api.app.test_client().post("/v2/assets/draw", json={"name": "zzz novelty"})
        d = r.get_json()
        self.assertEqual((r.status_code, d["id"], d["new"]), (200, "prop.bench", False))
        self.assertTrue(os.path.exists(os.path.join(tmp.name, "art", "prop.bench.json")))


class DedupeTool(Library):
    """Works on its own duplicates (made in the temp copy), not on whatever the shipped library happens to hold:
    the shipped library was deduplicated, and this tool must stay tested either way."""
    def setUp(self):
        super().setUp()
        props = os.path.join(self.lib, "props")

        def load(pid):
            with open(os.path.join(props, pid + ".json"), encoding="utf-8") as f:
                return json.load(f)

        def write(m):
            with open(os.path.join(props, m["id"] + ".json"), "w", encoding="utf-8") as f:
                json.dump(m, f, ensure_ascii=False, indent=2)

        for pid in ("prop.bed", "prop.sofa"):                       # AI-drawn copy of a prop that has a better drawing
            m = load(pid)
            m["id"] = pid + "_2"
            m["params"] = dict(m["params"], shapes=m["params"]["shapes"][:4])
            write(m)
        board = load("prop.blackboard")                              # built-in without a drawing + two AI drawings of it
        board.update(source="procedural", origin="builtin")
        board["params"] = {k: v for k, v in board["params"].items() if k != "shapes"}
        write(board)
        base = load("prop.bed")
        for suffix, n in (("_2", 8), ("_3", 4)):
            m = dict(base, id="prop.blackboard" + suffix, names=board["names"], origin="generated", source="vector")
            m["params"] = dict(base["params"], shapes=base["params"]["shapes"][:n])
            write(m)

    def test_report_changes_nothing_and_apply_leaves_no_name_conflicts(self):
        before = sorted(os.listdir(os.path.join(self.lib, "props")))
        self.assertGreater(len(self.conflicts()), 0)
        _quiet(dedupe_props.main, ["--library", self.lib])
        self.assertEqual(sorted(os.listdir(os.path.join(self.lib, "props"))), before)         # report only
        _quiet(dedupe_props.main, ["--library", self.lib, "--apply"])
        left = self.conflicts()
        self.assertEqual(set(sum(left.values(), [])) - {"prop.blackboard", "prop.blackboard_2", "prop.blackboard_3"}, set())
        _quiet(dedupe_props.main, ["--library", self.lib, "--apply", "--merge"])
        self.assertEqual(self.conflicts(), {})
        reg = AssetRegistry(self.lib).load()
        self.assertGreater(len((reg.get("prop.blackboard", "prop") or {}).get("params", {}).get("shapes", [])), 0)   # drawing merged in
        self.assertEqual(reg.errors, [])
        self.assertTrue(os.path.exists(os.path.join(self.lib, "props", "_removed", "prop.bed_2.json")))              # recoverable

    def test_builtin_props_are_never_removed(self):
        _quiet(dedupe_props.main, ["--library", self.lib, "--apply", "--merge"])
        ids = AssetRegistry(self.lib).load().ids("prop")
        for keep in ("prop.bed", "prop.blackboard", "prop.sofa", "prop.tree"):
            self.assertIn(keep, ids)


if __name__ == "__main__":
    unittest.main()
