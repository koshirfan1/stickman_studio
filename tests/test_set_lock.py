"""Reference quality, step 3: the set lock (core/set_dressing.py, brief `set_lock`) and the Reviewer's role check. Offline, deterministic."""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import engine, props_plan, set_dressing
from core import scene as scn
from core.agents import pipeline, reviewer, vocab


def S(loc, props):
    return {"location": loc, "props": props}


class Lock(unittest.TestCase):
    def test_the_room_keeps_its_furniture_and_the_shot_keeps_its_own(self):
        got = set_dressing.locked_props([S("kitchen", ["prop.table", "prop.chair"]), S("kitchen", []), S("kitchen", ["prop.cup"])])
        self.assertEqual(got[0], ["prop.table", "prop.chair"])
        self.assertEqual(got[1], ["prop.table", "prop.chair"])
        self.assertEqual(sorted(got[2]), ["prop.chair", "prop.cup", "prop.table"])

    def test_a_new_place_starts_an_empty_room_and_coming_back_does_not_bring_the_old_one(self):
        got = set_dressing.locked_props([S("kitchen", ["prop.table"]), S("park", []), S("kitchen", [])])
        self.assertEqual(got, [["prop.table"], [], []])

    def test_signs_and_moving_objects_belong_to_one_shot(self):
        sign = {"id": "prop.sign", "text": "SALE", "x": .5, "y": .5, "height": .2}
        mover = {"id": "prop.ball", "path": [{"t": 1, "x": .2, "y": .8}, {"t": 2, "x": .6, "y": .8}]}
        got = set_dressing.locked_props([S("kitchen", ["prop.table", sign, mover]), S("kitchen", [])])
        self.assertEqual(got[1], ["prop.table"])

    def test_the_back_row_never_passes_its_limit(self):
        names = [f"prop.p{i}" for i in range(vocab.MAX_PROPS_PER_SHOT + 3)]
        shots = [S("kitchen", [n]) for n in names] + [S("kitchen", [])]
        got = set_dressing.locked_props(shots)
        self.assertLessEqual(len(got[-1]), vocab.MAX_PROPS_PER_SHOT)
        self.assertEqual(got[-1][-1], names[-1])                      # the oldest went, the newest stayed

    def test_the_plan_is_never_changed(self):
        shots = [S("kitchen", ["prop.table"]), S("kitchen", [])]
        set_dressing.locked_props(shots)
        self.assertEqual(shots[1]["props"], [])


class Brief(unittest.TestCase):
    def project(self, tmp):
        d = os.path.join(tmp, "p")
        pipeline.init_project(d, script="Chacha: Salam.\nGulu: Kya haal?")
        pipeline.run_step(d, "script"); pipeline.run_step(d, "shots")
        return d

    def test_default_is_off_and_only_true_turns_it_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = self.project(tmp)
            self.assertFalse(pipeline.project_set_lock(d))
            brief = pipeline.read(d, "brief.json")
            for val, want in ((True, True), (False, False), ("yes", False), (1, False)):
                pipeline._write(d, "brief.json", dict(brief, set_lock=val))
                self.assertEqual(pipeline.project_set_lock(d), want, val)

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
                self.assertEqual(put(set_lock=bad).status_code, 400, bad)
            self.assertEqual(put(set_lock=True).status_code, 200)
            self.assertTrue(pipeline.project_set_lock(studio._dir(pid)))
            self.assertEqual(put(set_lock=False).status_code, 200)
            self.assertFalse(pipeline.project_set_lock(studio._dir(pid)))

    def test_off_changes_nothing_on_would_and_the_stale_flag_follows(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = self.project(tmp)
            script, shots = pipeline.read(d, "script.json"), pipeline.read(d, "shots.json")
            for sh in shots["shots"]:
                sh["location"], sh["props"] = "kitchen", []
            shots["shots"][0]["props"] = ["prop.table"]
            if len(shots["shots"]) < 2:
                self.skipTest("the offline plan made one shot")
            base = pipeline.to_engine_scenes(script, shots)
            self.assertEqual(base, pipeline.to_engine_scenes(script, shots, set_lock=False))
            self.assertNotEqual(base, pipeline.to_engine_scenes(script, shots, set_lock=True))
            self.assertNotEqual(pipeline.plan_hash(script, shots), pipeline.plan_hash(script, shots, set_lock=True))


class Fallback(unittest.TestCase):
    def test_a_room_with_no_painter_is_drawn_as_the_bazaar_and_drifts_like_it(self):
        from core import scene as scn
        from core.storybook import StorybookRenderer
        R = StorybookRenderer(144, 256, "", "", True, {"look": "storybook"}, 1.0)
        at = lambda t: R.layer_background(scn.Look("masjid", "day", "clear"), t).tobytes()
        with patch.dict(scn._PAINTERS):
            scn._PAINTERS.pop("masjid")
            self.assertNotEqual(at(0.0), at(4.0))
        self.assertEqual(at(0.0), at(4.0))                       # painted again: the room stands still


class Roles(unittest.TestCase):
    def issues(self, lines):
        out = []
        reviewer._cast_issues(lambda level, where, msg, code="", fix=None: out.append((level, where, code)), {l["id"]: l for l in lines})
        return out

    def test_one_role_one_character(self):
        L = lambda i, role, sp: {"id": i, "role": role, "speaker": sp, "text": "x"}
        self.assertEqual(self.issues([L(1, "Doctor", "chacha"), L(2, "doctor", "chacha"), L(3, "Boy", "gulu")]), [])
        self.assertEqual(self.issues([L(1, "Doctor", "chacha"), L(2, "Doctor", "gulu")]), [("warn", 2, "role_changes_character")])

    def test_lines_without_a_role_are_not_checked(self):
        self.assertEqual(self.issues([{"id": 1, "speaker": "chacha", "text": "x"}, {"id": 2, "speaker": "gulu", "text": "y"}]), [])


class Slots(unittest.TestCase):
    """A locked room keeps each prop in its place, not only in the picture."""
    BIG, SMALL = "prop.auto_rickshaw", "prop.bucket"

    def where(self, props):
        from core import layout
        return {p["id"]: p["box"] for p in layout.prop_boxes(props, (360, 640))}

    def test_a_prop_does_not_move_when_another_joins_the_room(self):
        got = set_dressing.locked_slots([S("kitchen", [self.BIG]), S("kitchen", [self.SMALL]), S("kitchen", [])])
        first = self.where(got[0])[self.BIG]
        self.assertEqual(self.where(got[1])[self.BIG], first)
        self.assertEqual(self.where(got[2])[self.BIG], first)
        self.assertEqual(self.where(got[2])[self.SMALL], self.where(got[1])[self.SMALL])

    def test_the_first_shot_of_a_room_looks_like_it_did_without_the_lock(self):
        got = set_dressing.locked_slots([S("kitchen", [self.BIG, self.SMALL])])
        self.assertEqual(self.where(got[0]), self.where([self.BIG, self.SMALL]))

    def test_placed_objects_are_left_alone(self):
        sign = {"id": "prop.sign", "text": "SALE", "x": .5, "y": .5, "height": .2}
        got = set_dressing.locked_slots([S("kitchen", [self.BIG, sign])])
        self.assertEqual(props_plan.objects(got[0]), [sign])

    def test_a_full_room_gives_the_dropped_props_slot_to_the_newcomer(self):
        names = ["prop.table", "prop.chair", "prop.auto_rickshaw", "prop.wall_clock", "prop.bucket"]
        got = set_dressing.locked_slots([S("kitchen", [n]) for n in names])
        before, after = self.where(got[3]), self.where(got[4])
        self.assertEqual(len(after), 4)
        for name in ("prop.chair", "prop.auto_rickshaw", "prop.wall_clock"):
            self.assertEqual(after[name], before[name], name)

    def test_the_renderer_draws_the_kept_prop_on_the_same_pixels(self):
        from core.storybook import StorybookRenderer
        R = StorybookRenderer(360, 640, "", "", False, {"look": "storybook"}, 1.0)
        got = set_dressing.locked_slots([S("kitchen", [self.BIG]), S("kitchen", [self.SMALL])])
        area = tuple(int(v) for v in self.where(got[0])[self.BIG])
        right_of_newcomer = int(self.where(got[1])[self.SMALL][2]) + 1             # leave out where the two overlap
        area = (max(area[0], right_of_newcomer), area[1], area[2], area[3])
        def draw(props):
            return R.layer_props(Image.new("RGB", (360, 640)), scn.Look("kitchen", "day", "clear"), 0.0, props).crop(area).tobytes()
        self.assertEqual(draw(got[0]), draw(got[1]))


class Pictures(unittest.TestCase):
    """The pictures in the app show what the video will show."""
    def test_thumbnails_follow_the_lock(self):
        from backend import api, studio
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["STICKMAN_PROJECTS"] = os.path.join(tmp, "projects")
            self.addCleanup(os.environ.pop, "STICKMAN_PROJECTS", None)
            old = api.CFG_FILE; api.CFG_FILE = os.path.join(tmp, "config.json")
            self.addCleanup(setattr, api, "CFG_FILE", old)
            c = api.app.test_client()
            pid = c.post("/v2/projects", json={"script": "Chacha: Salam.\nGulu: Kya haal?", "name": "T"}).get_json()["id"]
            d = studio._dir(pid)
            pipeline.run_step(d, "script"); pipeline.run_step(d, "shots")
            shots = pipeline.read(d, "shots.json")
            first = shots["shots"][0]
            shots["shots"] = [dict(first, id="s01", line_ids=[1], location="kitchen", props=["prop.table"]),
                              dict(first, id="s02", line_ids=[2], location="kitchen", props=[])]
            pipeline._write(d, "shots.json", shots)
            thumbs = lambda: c.post(f"/v2/projects/{pid}/thumbs", json={}).get_json()["thumbs"]["s02"]
            preview = lambda: c.post(f"/v2/projects/{pid}/preview", json={"shot": "s02"}).get_json()["thumb"]
            off, off_preview = thumbs(), preview()
            self.assertEqual(c.put(f"/v2/projects/{pid}/brief", json={"set_lock": True}).status_code, 200)
            self.assertNotEqual(thumbs(), off)
            self.assertNotEqual(preview(), off_preview)


if __name__ == "__main__":
    unittest.main()
