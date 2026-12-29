"""Raven Colonial's file. What is already built there must come back untouched."""
import json
import unittest

import colonisation_data
import colonisation_plans
import colonisation_raven as raven
from tests.support import isolated_app

NAMES = {k: f["name"] for k, f in colonisation_data.by_id().items()}
BIG = 72057594037927937     # a browser would round this


def doc(*sites, **more):
    return {"v": 6, "rev": 3, "cmdr": "someone", "name": "Test System", "id64": BIG, "pos": [1, 2, 3], "open": True, "revs": [{"rev": 1}],
            "bodies": [{"num": 0, "name": "Test System"}, {"num": 4, "name": "Test System 1"}, {"num": 9, "name": "Test System 2 a"}],
            "slots": {"4": [3, -1]}, "sites": list(sites), "deleteIDs": [], "idxCalcLimit": 2, **more}


def site(sid, kind, num=4, status="plan", **more):
    return {"id": sid, "name": sid.upper(), "bodyNum": num, "buildType": kind, "status": status, **more}


def plan(*sites, **more):
    return {"system": "Test System", "slots": {}, "sites": [
        {"uid": f"s{i}", "name": "", "status": "plan", "body": "Test System 1", **s} for i, s in enumerate(sites)], **more}


class TestRaven(unittest.TestCase):

    def test_every_facility_has_its_layouts_and_no_layout_two(self):
        self.assertEqual(set(raven.LAYOUTS), set(colonisation_data.by_id()))
        self.assertEqual(len(raven._FACILITY), sum(map(len, raven.LAYOUTS.values())))
        for fac in raven.LAYOUTS:
            self.assertEqual(raven.facility(raven._build_type(fac)), fac)

    def test_reading(self):
        d = doc(site("&1", "no_truss (primary)", status="complete"), site("x2", "angelia?", 9, "build"), site("x3", ""),
                site("x4", "vesta", status="demolish"), site("x5", "demeter", 77))
        kept = {"slots": {"Test System 1": {"surface": 2}, "Other": {"orbital": 1}}, "options": {"goal": "x"}, "sites": []}
        got, unread = raven.read(d, kept)
        self.assertEqual([(s["uid"], s["facility"], s["body"], s["status"]) for s in got["sites"]],
                         [("&1", "coriolis", "Test System 1", "built"), ("x2", "inst_satellite", "Test System 2 a", "plan"), ("x5", "inst_spacefarm", None, "plan")])
        self.assertEqual(unread, ["X3", "X4"])
        self.assertEqual((got["slots"], got["options"]), ({"Test System 1": {"orbital": 3, "surface": 2}, "Other": {"orbital": 1}}, {"goal": "x"}))

    def test_in_and_out_again_changes_nothing(self):
        d = doc(site("&1", "dual_truss", status="complete", marketId=5, buildId="b"), site("x2", "eirene", 9, "build"), site("x3", ""), site("x6", "demeter"))
        got, _ = raven.read(d)
        out, changes = raven.merge("test system", {"system": "Test System", **got}, d, NAMES)
        self.assertEqual((changes["added"], changes["changed"], changes["removed"], changes["stay"]), (0, 0, [], 1))
        self.assertEqual(sorted(map(str, out["sites"])), sorted(map(str, d["sites"])))
        self.assertEqual((out["id64"], out["slots"], out["deleteIDs"], out["idxCalcLimit"]), (BIG, d["slots"], [], None))
        self.assertFalse({"cmdr", "revs"} & set(out))

    def test_a_plan_goes_in(self):
        d = doc(site("&1", "no_truss", status="complete"), site("x2", "vesta", 9), site("x7", "demeter", 9))
        p = plan({"facility": "coriolis", "name": "Mine"}, {"facility": "outpost_civilian", "body": "Test System 2 a", "status": "built"},
                 {"facility": "inst_satellite"}, {"facility": "inst_satellite", "body": "Nowhere"}, slots={"Test System 1": {"surface": 5}})
        out, changes = raven.merge("Test System", p, d, NAMES)
        a, b, c, e = out["sites"]
        self.assertEqual(a, d["sites"][0], "built there already, so not a word of it changes")
        self.assertEqual((b["id"], b["name"], b["status"]), ("x2", "X2", "complete"))
        self.assertEqual((c["name"], c["buildType"], c["bodyNum"], c["status"]), ("Satellite", "angelia?", 4, "plan"))
        self.assertEqual((e["name"], e["bodyNum"]), ("Satellite 2", -1))
        self.assertNotEqual(c["id"], e["id"])
        self.assertEqual(changes, {"added": 2, "changed": 1, "stay": 0, "removed": ["X7"], "unplaced": ["Satellite 2"]})
        self.assertEqual((out["deleteIDs"], out["slots"]["4"]), (["x7"], [3, 5]))

    def test_what_is_built_stays_and_so_does_the_primary_port(self):
        built = [site("&1", "no_truss", status="complete"), site("&2", "vesta", status="build")]
        out, changes = raven.merge("Test System", plan({"facility": "lpp"}), doc(*built), NAMES)
        self.assertEqual((out["sites"][:2], changes["stay"], changes["removed"]), (built, 2, []))

    def test_wrong_files(self):
        for bad in ({}, [], {"plans": {}}, doc(site("", "vesta")), doc("?"), {**doc(), "bodies": [{"num": "1"}]}, {**doc(), "name": "Other System"}):
            with self.assertRaises(ValueError):
                raven.merge("Test System", plan({"facility": "lpp"}), bad, NAMES)

    def test_the_two_buttons(self):
        with isolated_app() as (client, _):
            d = doc(site("&1", "no_truss", status="complete"), site("x3", ""))
            r = client.post("/api/colonisation/plans/import", json=d).get_json()
            self.assertEqual(r, {"imported": ["Test System"], "unread": ["X3"]})
            self.assertEqual(colonisation_plans.get("Test System")["sites"][0]["uid"], "&1")
            url = "/api/colonisation/plan/Test System/raven"
            r = client.post(url, data=json.dumps(d)).get_json()
            self.assertEqual(json.loads(r["text"])["id64"], BIG)
            self.assertEqual(client.post(url, data="nope").get_json(), {"error": "That file isn't JSON."})
            self.assertEqual(client.post("/api/colonisation/plan/Nowhere/raven", data="{}").status_code, 404)
            colonisation_plans.delete("Test System")


if __name__ == "__main__":
    unittest.main()
