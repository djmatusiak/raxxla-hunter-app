"""The squad, job and mission systems on the Galaxy Map (map_places.py)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import map_places
import net_gateway
from tests.support import fake_network, isolated_app, no_network

OK = {"X-Raxxla-Control": "1"}
LINK = {
    "key": "never-shown",
    "orders": [{"id": "o", "who": "Squad", "system": "Alpha", "needs": ["map"], "note": "", "sent_at": None}],
    "jobs": [{"id": "j", "title": "War", "system": "ALPHA", "side": "Us", "rates": {"any": 2}, "closed_at": None},
             {"id": "old", "title": "Over", "system": "Gamma", "side": "Us", "closed_at": "2026-12-01"}],
    "pushes": [{"id": "p", "title": "Go", "system": "Beta"}],
    "faction": {"name": "Us", "seen": {"Beta": "2026-12-28T00:00:00Z", "Delta": "2026-12-28T00:00:00Z"}},
}
MISSIONS = [{"mission_id": 1, "name": "Kill", "category": "combat", "ready": False, "go": {"system": "alpha", "station": "Dock", "settlement": None}},
            {"mission_id": 2, "expired": True, "go": {"system": "Epsilon"}}, {"mission_id": 3, "go": {"system": None}}]
found = lambda *rows: json.dumps([{"name": n, "coords": dict(zip("xyz", at))} for n, at in rows]).encode()


class TestGather(unittest.TestCase):
    def setUp(self):
        self.store = Path(tempfile.mkdtemp(prefix="rh-test-")) / "places.json"
        net_gateway._cooldown_until.clear()

    def gather(self, link=LINK, missions=MISSIONS):
        return map_places.gather(link, missions, lambda n: (1, 2, 3) if n.casefold() == "alpha" else None, self.store)

    def test_one_place_for_each_system(self):
        out = self.gather()
        self.assertEqual([p["name"] for p in out["places"]], ["alpha"], "however the name was typed")
        alpha = out["places"][0]
        self.assertEqual([len(alpha[k]) for k in ("missions", "jobs", "orders", "pushes")], [1, 1, 1, 0])
        self.assertEqual(alpha["missions"][0]["station"], "Dock")
        self.assertEqual(alpha["star_pos"], [1, 2, 3])
        self.assertEqual((out["missing"], out["asked"]), (["Beta", "Delta"], 0), "nothing that's over, no made-up positions")
        self.assertNotIn("never-shown", json.dumps(out))

    def test_open_jobs(self):
        job = {"id": "n", "ref": "J-1", "title": "Haul", "system": "Alpha", "side": "", "target": "", "station": "", "ends_on": None,
               "joined": False, "work": [{"kind": "haul", "item": "Steel", "rate": 5000}]}
        board = {"jobs": [job, {**job, "id": "j", "joined": True}], "hidden": 3}
        out = self.gather({**LINK, "board": board})
        place = out["places"][0]
        self.assertEqual(([x["id"] for x in place["open"]], [x["id"] for x in place["jobs"]], out["hidden_jobs"]), (["n"], ["j"], 3), "a job you're on shows once")
        self.assertEqual(place["open"][0]["work"][0]["rate"], 5000)

    def test_without_a_link(self):
        out = self.gather({})
        self.assertEqual((len(out["places"]), out["missing"]), (1, []))

    def test_what_edsm_says_is_kept(self):
        with fake_network(found(("BETA", (4, 5.5, 6)), ("Junk", (None, 1, 1)))) as asked:
            map_places.look_up(["Beta", "Delta"], self.store, 5)
        self.assertEqual(len(asked), 1)
        self.assertEqual(asked[0], "https://www.edsm.net/api-v1/systems?systemName%5B%5D=Beta&systemName%5B%5D=Delta&showCoordinates=1")
        with no_network():
            out = self.gather()
        self.assertEqual({p["name"]: p["star_pos"] for p in out["places"]}["Beta"], [4, 5.5, 6])
        self.assertEqual((out["missing"], out["asked"]), (["Delta"], 1))

    def test_a_failure_forgets_nothing(self):
        with fake_network(found(("Beta", (4, 5, 6)))):
            map_places.look_up(["Beta"], self.store, 5)
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("down")), self.assertRaises(OSError):
            map_places.look_up(["Delta"], self.store, 5)
        out = self.gather()
        self.assertEqual((len(out["places"]), out["missing"], out["asked"]), (2, ["Delta"], 0))


class TestRoutes(unittest.TestCase):
    def test_only_a_press_asks(self):
        net_gateway._cooldown_until.clear()
        with isolated_app() as (client, _), mock.patch("lighthouse.load", return_value=LINK):
            with no_network() as sent:
                got = client.get("/api/map-places").get_json()
                self.assertEqual(client.post("/api/map-places/find").status_code, 403, "another page can't press it")
            self.assertEqual((sent, got["connected"]), ([], True))
            self.assertEqual(got["missing"], ["ALPHA", "Beta", "Delta"])
            with fake_network(found(("Beta", (4, 5, 6)))) as asked:
                now = client.post("/api/map-places/find", headers=OK).get_json()
            self.assertEqual((len(asked), now["missing"], now["places"][0]["region"]), (1, ["ALPHA", "Delta"], "Inner Orion Spur"))

    def test_edsm_switched_off(self):
        with isolated_app() as (client, _), mock.patch("lighthouse.load", return_value=LINK), \
                mock.patch.object(net_gateway, "allowed", return_value=False), no_network() as sent:
            r = client.post("/api/map-places/find", headers=OK)
        self.assertEqual((r.status_code, sent), (400, []))
        self.assertIn("Nothing was sent", r.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
