"""AssetPlanner agent: library first, offers choices, changes a project only when one is applied."""
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from backend import api, studio
from core.agents import asset_planner as ap, schemas

DRAWN = {"cast": {"chacha", "gulu"}, "location": {"bazaar", "street", "park", "drawing_room"}, "prop": {"prop.tree"}}


def shots_doc(location="street", props=(), cast=("chacha",)):
    script = schemas.normalize_script({"lines": [{"text": "Salam", "speaker": "chacha"}]})
    return schemas.normalize_shots({"shots": [{"line_ids": [1], "location": location, "props": list(props), "cast_present": list(cast)}]},
                                   script)["shots"]


def by_id(plan):
    return {e["id"]: e for e in plan["assets"]}


class Planning(unittest.TestCase):
    def test_everything_drawn_is_ready(self):
        p = ap.plan(shots_doc("park", ["prop.tree"]), drawn=DRAWN)
        self.assertEqual(p["summary"]["todo"], 0)
        self.assertTrue(all(e["status"] == "ready" for e in p["assets"]))

    def test_unpainted_place_offers_the_closest_painted_one_and_an_undrawn_prop_offers_drawing(self):
        e = by_id(ap.plan(shots_doc("masjid", ["prop.rickshaw"]), drawn=DRAWN, can_build=False))
        self.assertEqual(e["masjid"]["status"], "unpainted")
        self.assertEqual(e["masjid"]["options"][0]["action"], "use_location")
        self.assertIn(e["masjid"]["options"][0]["to"], DRAWN["location"])
        self.assertEqual(e["prop.rickshaw"]["status"], "needs_art")
        self.assertEqual(e["prop.rickshaw"]["options"][0], {"action": "draw", "label": "Draw it", "needs_ai": True, "available": False})

    def test_wanted_name_the_library_knows_resolves_without_building(self):
        p = ap.plan(shots_doc(), wanted=[{"name": "kursi", "shots": ["s01"]}], drawn=dict(DRAWN, prop={"prop.chair"}))
        e = by_id(p)["want:kursi"]
        self.assertEqual((e["status"], e["resolved_to"], e["how"]), ("ready", "prop.chair", "library"))

    def test_unknown_wanted_name_offers_similar_assets_before_building(self):
        e = by_id(ap.plan(shots_doc(), wanted=[{"name": "banana tree", "shots": ["s01"]}], drawn=DRAWN, can_build=True))["want:banana tree"]
        acts = [o["action"] for o in e["options"]]
        self.assertEqual(e["status"], "missing")
        self.assertEqual(acts[-1], "build")                 # building is always the LAST resort
        self.assertIn("use_similar", acts)
        self.assertTrue(e["options"][-1]["available"])

    def test_nothing_similar_means_only_build_is_offered(self):
        e = by_id(ap.plan(shots_doc(), wanted=[{"name": "zxqv gadget", "shots": ["s01"]}], drawn=DRAWN))["want:zxqv gadget"]
        self.assertEqual([o["action"] for o in e["options"]], ["build"])
        self.assertFalse(e["options"][0]["available"])      # no AI set up: shown, but not available

    def test_planning_changes_nothing(self):
        doc = shots_doc("masjid")
        before = json.dumps(doc, sort_keys=True)
        ap.plan(doc, wanted=[{"name": "x tree", "shots": ["s01"]}], drawn=DRAWN)
        self.assertEqual(json.dumps(doc, sort_keys=True), before)


class Applying(unittest.TestCase):
    def test_swap_location_only_in_the_chosen_shots_and_rejects_nonsense(self):
        doc = shots_doc("masjid")
        out = ap.swap_location(doc, "masjid", "park", ["s01"])
        self.assertEqual(out["shots"][0]["location"], "park")
        self.assertEqual(doc["shots"][0]["location"], "masjid")        # the original is untouched
        with self.assertRaises(ValueError):
            ap.swap_location(doc, "masjid", "atlantis")
        with self.assertRaises(ValueError):
            ap.swap_location(doc, "bazaar", "park")

    def test_attach_prop_respects_the_limit_and_never_duplicates(self):
        doc = shots_doc(props=["prop.tree", "prop.chair", "prop.bench", "prop.cart"])
        out, added, full = ap.attach_prop(doc, "prop.book", ["s01"])
        self.assertEqual((added, full), ([], ["s01"]))                   # full shot: skipped, never trimmed
        out, added, full = ap.attach_prop(shots_doc(props=["prop.tree"]), "prop.tree", ["s01"])
        self.assertEqual(out["shots"][0]["props"], ["prop.tree"])


class Routes(unittest.TestCase):
    def setUp(self):
        from core import scene as scene_mod, storybook  # noqa: F401
        patcher = patch.dict(scene_mod._PAINTERS)        # every place is painted now: 'masjid' is unpainted in these tests only
        patcher.start()
        self.addCleanup(patcher.stop)
        scene_mod._PAINTERS.pop("masjid", None)
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["STICKMAN_PROJECTS"] = os.path.join(self.tmp.name, "projects")
        self._cfg = api.CFG_FILE
        api.CFG_FILE = os.path.join(self.tmp.name, "config.json")
        self.c = api.app.test_client()
        p = self.c.post("/v2/projects", json={"script": "Chacha: Hospital chalte hain.", "language": "Roman Urdu", "name": "t"}).get_json()
        self.pid = p["id"]
        self.c.post(f"/v2/projects/{self.pid}/run", json={"step": "shots"})
        doc = self.c.get(f"/v2/projects/{self.pid}").get_json()["shots"]
        for s in doc["shots"]:
            s.update(location="masjid", props=["prop.rickshaw"])
        self.c.put(f"/v2/projects/{self.pid}/shots", json=doc)

    def tearDown(self):
        api.CFG_FILE = self._cfg
        os.environ.pop("STICKMAN_PROJECTS", None)
        self.tmp.cleanup()

    def plan(self):
        return self.c.get(f"/v2/projects/{self.pid}/asset-plan").get_json()

    def apply(self, **body):
        return self.c.post(f"/v2/projects/{self.pid}/asset-plan/apply", json=body)

    def test_plan_is_saved_in_assets_json(self):
        p = self.plan()
        self.assertEqual(by_id(p)["masjid"]["status"], "unpainted")
        with open(os.path.join(os.environ["STICKMAN_PROJECTS"], self.pid, "assets.json"), encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["plan"]["summary"], p["summary"])

    def test_applying_the_offered_location_changes_the_shots(self):
        to = by_id(self.plan())["masjid"]["options"][0]["to"]
        r = self.apply(asset="masjid", action="use_location", to=to)
        self.assertEqual(r.status_code, 200, r.get_json())
        locs = {s["location"] for s in self.c.get(f"/v2/projects/{self.pid}").get_json()["shots"]["shots"]}
        self.assertEqual(locs, {to})
        self.assertNotIn("masjid", by_id(r.get_json()["plan"]))

    def test_only_offered_choices_are_accepted(self):
        self.assertEqual(self.apply(asset="masjid", action="use_location", to="atlantis").status_code, 400)
        self.assertEqual(self.apply(asset="masjid", action="build").status_code, 400)
        self.assertEqual(self.apply(asset="prop.nothing", action="draw").status_code, 404)
        locs = {s["location"] for s in self.c.get(f"/v2/projects/{self.pid}").get_json()["shots"]["shots"]}
        self.assertEqual(locs, {"masjid"})                              # nothing changed

    def test_drawing_without_an_ai_says_so_and_changes_nothing(self):
        r = self.apply(asset="prop.rickshaw", action="draw")
        self.assertEqual(r.status_code, 400)
        self.assertIn("AI", r.get_json()["error"])

    def test_wanted_then_use_similar_adds_the_prop_and_forgets_the_want(self):
        r = self.c.post(f"/v2/projects/{self.pid}/asset-plan/wanted", json={"name": "banana tree", "shots": ["s01"]})
        self.assertEqual(r.status_code, 201)
        e = by_id(r.get_json())["want:banana tree"]
        sim = next(o for o in e["options"] if o["action"] == "use_similar")
        r = self.apply(asset="want:banana tree", action="use_similar", id=sim["id"])
        self.assertEqual(r.status_code, 200, r.get_json())
        props = self.c.get(f"/v2/projects/{self.pid}").get_json()["shots"]["shots"][0]["props"]
        self.assertIn(sim["id"], props)
        self.assertNotIn("want:banana tree", by_id(r.get_json()["plan"]))

    def test_build_and_draw_go_through_the_builder_and_attach_the_new_prop(self):
        self.c.post(f"/v2/projects/{self.pid}/asset-plan/wanted", json={"name": "zxqv gadget", "shots": ["s01"]})
        fake = ({"ok": True, "id": "prop.bench", "label": "bench", "new": True, "attempts": 1, "image": "data:image/png;base64,"}, 200)
        with patch.object(studio, "_draw_prop", return_value=fake) as draw, patch.object(studio, "_can_build", return_value=True):
            r = self.apply(asset="want:zxqv gadget", action="build")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(draw.call_args.args[0]["name"], "zxqv gadget")
        self.assertIn("prop.bench", self.c.get(f"/v2/projects/{self.pid}").get_json()["shots"]["shots"][0]["props"])
        with patch.object(studio, "_draw_prop", return_value=fake) as draw:
            r = self.apply(asset="prop.rickshaw", action="draw")
        self.assertEqual(draw.call_args.args[0]["id"], "prop.rickshaw")      # a redraw of the library prop, not a new prop


if __name__ == "__main__":
    unittest.main()
