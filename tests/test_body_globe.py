"""body_globe.py, /api/system/<name>/globe and the landings it's fed."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import body_globe
import deposit_shape
import deposit_store
from tests.support import fixture_model, isolated_app, no_network, system_record
from tests.test_system_signals import _events, jump

MINING = "$SAA_Unknown_Signal:#type=$PlanetaryMiningLocation_Name;:#index=20;"
R = 2e6


def landed(lat, lon, at, body=1, raw=None, label=None):
    return {"body_id": body, "lat": lat, "lon": lon, "at": at, "raw": raw, "label": label}


def body(id_, name, **over):
    return {"id": id_, "name": name, "radius": R, "planet_class": "Rocky body", "gravity": 2.0, "temperature": 200.4, "parents": [], "rings": [], **over}


class Journal(unittest.TestCase):
    def test_only_touchdowns_you_flew(self):
        def ev(ts, event="Touchdown", **over):
            return {"timestamp": ts, "event": event, "StarSystem": "Sol", "SystemAddress": 10477373803, "Body": "Sol 1", "BodyID": 1,
                    "PlayerControlled": True, "Latitude": 10.5, "Longitude": -20.25, "NearestDestination": MINING,
                    "NearestDestination_Localised": "Planetary Mining Location Signal (20)", **over}
        away = ev("2026-12-05T13:03:00Z", PlayerControlled=False)
        del away["Latitude"], away["Longitude"]
        d = _events(jump("Sol", 10477373803, "2026-12-01T00:00:00Z"), ev("2026-12-05T13:00:00Z"), ev("2026-12-05T13:01:00Z", "Liftoff"),
                    ev("2026-12-05T13:02:00Z", PlayerControlled=False), away)
        self.assertEqual(d["landings"], {"Sol": [
            {"body_id": 1, "lat": 10.5, "lon": -20.25, "at": "2026-12-05T13:00:00Z", "raw": MINING, "label": "Planetary Mining Location Signal (20)", "bio": []}]})

    def test_samples_belong_to_the_landing_they_were_made_from(self):
        def ev(event, n, body=1, **over):
            return {"timestamp": f"2026-12-05T13:{n:02d}:00Z", "event": event, "StarSystem": "Sol", "SystemAddress": 10477373803, "BodyID": body,
                    "PlayerControlled": True, "Latitude": 10.0 + n, "Longitude": 5.0, **over}

        def sample(n, species, kind="Sample", body=1, address=10477373803):
            return {"timestamp": f"2026-12-05T13:{n:02d}:00Z", "event": "ScanOrganic", "ScanType": kind, "Genus_Localised": species.split()[0],
                    "Species_Localised": species, "SystemAddress": address, "Body": body}
        d = _events(jump("Sol", 10477373803, "2026-12-01T00:00:00Z"),
                    sample(1, "Aleoida Arcus"), ev("Touchdown", 2), sample(3, "Tussock Cultro", "Log"), sample(4, "Tussock Cultro"),
                    ev("Liftoff", 5, PlayerControlled=False), sample(6, "Fungoida Setisis"),     # the ship was sent off; you stayed
                    sample(7, "Osseus Discus", body=2), sample(8, "Osseus Discus", address=5),
                    ev("Liftoff", 9), sample(10, "Bacterium Cerbrus"), ev("Touchdown", 11), sample(12, "Tussock Cultro", "Analyse"))
        self.assertEqual([x["bio"] for x in d["landings"]["Sol"]], [["Tussock Cultro", "Fungoida Setisis"], ["Tussock Cultro"]])


    def test_places_with_coordinates(self):
        def ev(event, name, body=1, address=10477373803, **over):
            return {"timestamp": "2026-12-05T13:00:00Z", "event": event, "System": "Sol", "SystemAddress": address, "BodyID": body,
                    "Name": name, "Latitude": 10.0, "Longitude": 5.0, **over}
        plant = lambda **over: ev("CodexEntry", "$x;", Name_Localised="Tussock Cultro", SubCategory_Localised="Organic structures", **over)
        flying = plant()
        del flying["Latitude"], flying["Longitude"]
        d = _events(jump("Sol", 10477373803, "2026-12-01T00:00:00Z"),
                    ev("ApproachSettlement", "Demo Works"), ev("ApproachSettlement", "Demo Works", Latitude=10.1),
                    ev("ApproachSettlement", "$Ancient:#index=1;", Name_Localised="Ancient Ruins (1)", Latitude=30.0),
                    ev("ApproachSettlement", "$Odd;"), ev("ApproachSettlement", "Other system", address=5),
                    ev("ApproachSettlement", "Planetary Construction Site: Demo"),
                    plant(), plant(Latitude=10.001), plant(Latitude=11.0), flying,
                    ev("CodexEntry", "$y;", Name_Localised="K star", SubCategory_Localised="Stars"))
        self.assertEqual([(p["kind"], p["name"], p["lat"]) for p in d["systems"]["Sol"]["places"]],
                         [("settlement", "Demo Works", 10.0), ("guardian", "Ancient Ruins (1)", 30.0),
                          ("biology", "Tussock Cultro", 10.0), ("biology", "Tussock Cultro", 11.0)])


class Pins(unittest.TestCase):
    def test_names(self):
        self.assertEqual(body_globe.near(MINING, "Planetary Mining Location Signal (20)"), "Mining location 20")
        self.assertEqual(body_globe.near("$x;", "Impact Site [Threat 1]"), "Impact Site [Threat 1]")
        self.assertIsNone(body_globe.near("", None))

    def test_landings_at_one_spot_are_one_pin(self):
        near = lambda m: deposit_shape.to_latlon(0, m, 10, 179.9999, R)
        pins = body_globe.landings([landed(*near(0), "2026-12-01"), landed(*near(400), "2026-12-03"), landed(*near(-300), "2026-12-02", label="Camp"),
                                    landed(*near(9000), "2026-12-04"), landed(10, -179.9999, "2026-11-30")], R)
        self.assertEqual([(p["near"], p["times"], p["first"], p["last"]) for p in pins],
                         [(None, 1, "2026-12-04", "2026-12-04"), (None, 3, "2026-11-30", "2026-12-03"), ("Camp", 1, "2026-12-02", "2026-12-02")])

    def test_one_pin_lists_each_species_once(self):
        a, b = {**landed(10, 5, "2026-12-01"), "bio": ["X", "Y"]}, {**landed(10, 5, "2026-12-02"), "bio": ["Y", "Z"]}
        self.assertEqual(body_globe.landings([a, b], R)[0]["bio"], ["Y", "Z", "X"])
        self.assertEqual(a["bio"], ["X", "Y"])      # the journal's own record is left alone
        self.assertEqual(b["bio"], ["Y", "Z"])


class Route(unittest.TestCase):
    def setUp(self):
        m = fixture_model({"Sol": system_record("Sol", bodies={
            0: body(0, "Sol", star_type="G"), 1: body(1, "Sol 1"), 2: body(2, "Sol 2"), 3: body(3, "Sol 3"), 4: body(4, "Sol 4", radius=None)})})
        m["landings"] = {"Sol": [landed(1, 2, "2026-12-01", 2), landed(1, 2, "2026-12-01", 4)], "Elsewhere": [landed(5, 5, "2026-12-01", 1)]}
        for c in (isolated_app(m), no_network()):
            got = c.__enter__()
            self.addCleanup(c.__exit__, None, None, None)
            if got:
                self.http = got[0] if isinstance(got, tuple) else self.http

    def get(self):
        return self.http.get("/api/system/Sol/globe").json["bodies"]

    def test_only_planets_with_something_to_pin(self):
        self.assertEqual([(b["name"], len(b["deposits"]), len(b["landings"])) for b in self.get()], [("2", 0, 1)])
        self.assertEqual(self.http.get("/api/system/Nowhere/globe").status_code, 404)

    def test_a_deposit_puts_its_planet_first(self):
        uid = deposit_store.add("Sol", "Sol 3", R, 12.5, -98.5, "Ridge")
        deposit_store.add("Elsewhere", "Sol 1", R, 1, 1, "Not here")
        deposit_store.update(uid, {"notes": "PRIVATE"})
        deposit_store.set_rig(uid, 1, 12.5, -98.5, 0.0, "2026-12-05T13:00:00Z", "live", "foot")
        first, second = self.get()
        self.assertEqual((first["name"], second["name"]), ("3", "2"))
        d = first["deposits"][0]
        self.assertEqual((d["name"], d["lat"], d["outline"], d["planned"], d["tons"]), ("Ridge", 12.5, None, False, {}))
        self.assertEqual(d["rigs"], [{"name": "1", "lat": 12.5, "lon": -98.5}])
        self.assertEqual((first["gravity_g"], first["temperature_k"], first["radius_m"]), (0.2, 200, R))


if __name__ == "__main__":
    unittest.main()
