"""System Info's signal rows: first/last sighting, construction sites, known
carriers, and the readable surface-site label."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import parser as parser_mod
import signals
from support import fixture_model, isolated_app, no_network, system_record
from test_signal_attribution import _events, jump


def sig(name, ts, stype="Installation"):
    return {"signal_name": name, "signal_type": stype, "uss_type": None, "timestamp": ts}


class TestCollapse(unittest.TestCase):

    def test_keeps_first_and_last_sighting_whatever_the_order(self):
        rows = signals.collapse([sig("Park Town", "2026-12-05T04:00:00Z"),
                                 sig("Park Town", "2026-12-25T11:00:00Z"),
                                 sig("Park Town", "2026-12-01T04:00:00Z")])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["timestamp"], "2026-12-01T04:00:00Z")
        self.assertEqual(rows[0]["last_seen"], "2026-12-25T11:00:00Z")
        self.assertEqual(rows[0]["times_seen"], 3)

    def test_copies_in_one_arrival_count_once(self):
        ts = "2026-12-25T11:40:19Z"
        rows = signals.collapse([sig("Conflict Zone", ts, "Combat")] * 3)
        self.assertEqual(rows[0]["times_seen"], 1)

    def test_input_is_not_mutated(self):
        raw = [sig("Park Town", "2026-12-05T04:00:00Z")]
        signals.collapse(raw)
        self.assertNotIn("category", raw[0])

    def test_construction_sites_are_their_own_category(self):
        for name, stype in (("Planetary Construction Site: Avery's Forge", "Installation"),
                            ("Orbital Construction Site: Rippert Sanctuary", "StationCoriolis")):
            self.assertEqual(signals.classify_signal(stype, None, name)["category"], "construction")
        self.assertEqual(signals.classify_signal(
            "FleetCarrier", None, "CONSTRUCTION SITE: TEA J9J-K1K")["category"], "carrier")


class TestSurfaceSites(unittest.TestCase):

    def _touch(self, ts, event="Touchdown"):
        return {"timestamp": ts, "event": event, "StarSystem": "Sol", "SystemAddress": 10477373803,
                "Body": "Sol 1", "BodyID": 1, "Latitude": 10.0, "Longitude": 20.0,
                "NearestDestination": "$POIScenario_Watson_Wreckage_Probe_01_Salvage_Easy;",
                "NearestDestination_Localised": "Impact Site [Threat&NBSP;1]"}

    def test_label_is_readable_and_a_return_updates_last_seen(self):
        d = _events(jump("Sol", 10477373803, "2026-12-01T00:00:00Z"),
                    self._touch("2026-12-05T13:00:00Z"),
                    self._touch("2026-12-20T13:00:00Z", "Liftoff"))
        pois = d["systems"]["Sol"]["surface_pois"]
        self.assertEqual(len(pois), 1)
        self.assertEqual(pois[0]["label"], "Impact Site [Threat 1]")
        self.assertEqual(pois[0]["timestamp"], "2026-12-05T13:00:00Z")
        self.assertEqual(pois[0]["last_seen"], "2026-12-20T13:00:00Z")

    def test_clean_place_label(self):
        self.assertEqual(parser_mod.clean_place_label("A&nbsp;B\u00a0C"), "A B C")
        self.assertIsNone(parser_mod.clean_place_label(None))


class TestKnownCarriers(unittest.TestCase):

    def test_whose_carrier_it_is(self):
        ts = "2026-12-05T04:00:00Z"
        rec = system_record("Home", signals=[
            sig("MOONMOTH L2L-M3M", ts, "FleetCarrier"),
            sig("[T3ST] NORTH STAR C3C-D4D", ts, "FleetCarrier"),
            sig("The Kettle | T3ST", ts, "SquadronCarrier"),
            sig("slow express J9J-K1K", ts, "FleetCarrier"),
            sig("[T3ST] Saucepan E5E-F6F", ts, "FleetCarrier")])
        model = {**fixture_model({"Home": rec}), "carrier": {"callsign": "C3C-D4D"}}
        import app as app_mod
        with no_network(), isolated_app(model) as (client, _), \
                mock.patch.object(app_mod.contact_store, "all_info",
                                  lambda: {"who": {"name": "Who", "carrier": "L2L-M3M", "tracked": True},
                                           "red": {"name": "Red", "carrier": "E5E-F6F", "tracked": False}}), \
                mock.patch.object(app_mod.contacts, "my_squadron_tag", lambda people: "T3ST"):
            rows = client.get("/api/system/Home").get_json()["signals"]
        got = [(r["my_carrier"], r["carrier_of"], r["carrier_tracked"], r["my_squadron"]) for r in rows]
        self.assertEqual(got, [(False, "Who", True, False), (True, None, False, True), (False, None, False, True),
                               (False, None, False, False), (False, "Red", False, True)])


if __name__ == "__main__":
    unittest.main()
