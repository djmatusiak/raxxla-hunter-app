"""colonisation_plans.py — plans are hours of decisions; nothing may lose one."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import colonisation_data
import colonisation_plans as cp
from tests.support import fixture_model, isolated_app, system_record

KNOWN = set(colonisation_data.by_id())


def plan(system, *facilities):
    return cp.clean(system, {"sites": [{"facility": f} for f in facilities]}, KNOWN)


class StoreCase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (cp.STORE, cp.LEGACY)
        cp.STORE = Path(self.tmp.name) / "plans" / "colonisation_plans.json"
        cp.LEGACY = Path(self.tmp.name) / "cache" / "colonisation_plans.json"

    def tearDown(self):
        cp.STORE, cp.LEGACY = self.saved
        self.tmp.cleanup()


class TestHistory(StoreCase):

    def test_every_save_keeps_the_version_it_replaces(self):
        cp.put("S", plan("S", "coriolis"))
        cp.put("S", plan("S", "coriolis", "inst_satellite"), reason="generate")
        hist = cp.history("S")
        self.assertEqual(len(hist), 1)
        self.assertEqual((hist[0]["reason"], hist[0]["sites"]), ("generate", 1))

    def test_delete_is_restorable(self):
        cp.put("S", plan("S", "coriolis", "inst_satellite"))
        self.assertTrue(cp.delete("S"))
        self.assertIsNone(cp.get("S"))
        self.assertEqual(cp.deleted_systems(), ["S"])
        restored = cp.restore("S", cp.history("S")[0]["id"])
        self.assertEqual(len(restored["sites"]), 2)
        self.assertEqual(len(cp.get("S")["sites"]), 2)
        self.assertEqual(cp.deleted_systems(), [])

    def test_snapshots_survive_pruning(self):
        cp.put("S", plan("S", "coriolis"))
        self.assertTrue(cp.snapshot("S", "before Dodec"))
        for _ in range(cp.KEEP_AUTO + 5):
            cp.put("S", plan("S", "coriolis"))
        hist = cp.history("S")
        self.assertEqual(sum(1 for h in hist if not h["label"]), cp.KEEP_AUTO)
        self.assertEqual([h["label"] for h in hist if h["label"]], ["before Dodec"])

    def test_restore_keeps_current_version_too(self):
        cp.put("S", plan("S", "coriolis"))
        cp.put("S", plan("S", "orbis"))
        old = next(h for h in cp.history("S") if h["sites"] == 1)
        cp.restore("S", old["id"])
        self.assertEqual(cp.get("S")["sites"][0]["facility"], "coriolis")
        self.assertTrue(any(h["reason"].startswith("restoring") for h in cp.history("S")))


class TestSafety(StoreCase):

    def test_corrupt_file_is_set_aside_not_overwritten(self):
        cp.STORE.parent.mkdir(parents=True)
        cp.STORE.write_text("{not json", encoding="utf-8")
        self.assertEqual(cp.all_plans(), {})
        aside = list(cp.STORE.parent.glob("colonisation_plans.json.corrupt-*"))
        self.assertEqual(len(aside), 1)
        self.assertEqual(aside[0].read_text(encoding="utf-8"), "{not json")

    def test_plans_copied_from_cache_once_and_old_file_left(self):
        cp.LEGACY.parent.mkdir(parents=True)
        cp.LEGACY.write_text(json.dumps({"S": plan("S", "coriolis")}), encoding="utf-8")
        self.assertEqual(list(cp.all_plans()), ["S"])
        self.assertTrue(cp.STORE.exists())
        self.assertTrue(cp.LEGACY.exists())

    def test_daily_backup(self):
        cp.put("S", plan("S", "coriolis"))
        cp.put("S", plan("S", "orbis"))
        backups = list((cp.STORE.parent / "backups").glob("colonisation_plans-*.json"))
        self.assertEqual(len(backups), 1)


class TestExportImport(unittest.TestCase):

    def test_round_trip_and_import_keeps_replaced_plan(self):
        model = fixture_model({"S": system_record("S", bodies={})})
        with isolated_app(model) as (client, _tmp):
            client.put("/api/colonisation/plan/S", json={"sites": [{"facility": "coriolis"}]})
            r = client.get("/api/colonisation/plans/export")
            self.assertIn("attachment", r.headers["Content-Disposition"])
            doc = r.get_json()
            self.assertEqual(list(doc["plans"]), ["S"])
            client.put("/api/colonisation/plan/S", json={"sites": [{"facility": "orbis"}]})
            r = client.post("/api/colonisation/plans/import", json=doc)
            self.assertEqual(r.get_json(), {"imported": ["S"], "unread": []})
            self.assertEqual(client.get("/api/colonisation/plan/S").get_json()["plan"]["sites"][0]["facility"],
                             "coriolis")
            hist = client.get("/api/colonisation/plan/S/history").get_json()
            self.assertEqual(hist[0]["reason"], "import")
            self.assertEqual(client.post("/api/colonisation/plans/import", json={"x": 1}).status_code, 400)

    def test_plans_list_shows_progress_and_deleted(self):
        model = fixture_model({"S": system_record("S", bodies={})})
        with isolated_app(model) as (client, _tmp):
            client.put("/api/colonisation/plan/S", json={"sites": [{"facility": "coriolis"},
                                                                    {"facility": "inst_satellite", "status": "built"}]})
            [row] = client.get("/api/colonisation/plans").get_json()
            self.assertEqual((row["sites"], row["built"]), (2, 1))
            client.delete("/api/colonisation/plan/S")
            [row] = client.get("/api/colonisation/plans").get_json()
            self.assertTrue(row["deleted"])
            self.assertEqual(client.post("/api/colonisation/plan/S/snapshot", json={"label": "x"}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
