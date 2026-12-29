"""mining_events.parse_events() — pure function over raw journal event dicts,
no journal I/O and no dependency on parser.py's internals (see
plans/combat-trading-mining-tabs.md, Phase 1)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mining_events


class TestProspected(unittest.TestCase):

    def test_materials_and_content_captured(self):
        ev = {
            "timestamp": "2026-07-20T01:00:00Z", "event": "ProspectedAsteroid",
            "Materials": [{"Name": "alexandrite", "Name_Localised": "Alexandrite",
                           "Proportion": 24.699776}],
            "Content": "$AsteroidMaterialContent_High;",
            "Content_Localised": "Material Content: High",
            "Remaining": 74.0,
        }
        log = mining_events.parse_events([ev])
        self.assertEqual(len(log), 1)
        row = log[0]
        self.assertEqual(row["kind"], "prospected")
        self.assertEqual(row["content"], "Material Content: High")
        self.assertEqual(row["materials"], [{"name": "Alexandrite", "proportion": 24.699776}])
        self.assertEqual(row["remaining"], 74.0)
        self.assertIsNone(row["motherlode"])

    def test_motherlode_captured(self):
        ev = {"timestamp": "t", "event": "ProspectedAsteroid",
              "MotherlodeMaterial": "Platinum",
              "MotherlodeMaterial_Localised": "Platinum"}
        row = mining_events.parse_events([ev])[0]
        self.assertEqual(row["motherlode"], "Platinum")

    def test_missing_optional_fields_do_not_crash(self):
        row = mining_events.parse_events([{"timestamp": "t", "event": "ProspectedAsteroid"}])[0]
        self.assertEqual(row["materials"], [])
        self.assertIsNone(row["content"])
        self.assertIsNone(row["remaining"])


class TestRefined(unittest.TestCase):

    def test_commodity_prefers_localised_name(self):
        ev = {"timestamp": "t", "event": "MiningRefined",
              "Type": "$alexandrite_name;", "Type_Localised": "Alexandrite"}
        row = mining_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "refined")
        self.assertEqual(row["commodity"], "Alexandrite")

    def test_commodity_falls_back_to_raw_type(self):
        ev = {"timestamp": "t", "event": "MiningRefined", "Type": "alexandrite"}
        row = mining_events.parse_events([ev])[0]
        self.assertEqual(row["commodity"], "alexandrite")


class TestCracked(unittest.TestCase):

    def test_body_captured(self):
        ev = {"timestamp": "t", "event": "AsteroidCracked", "Body": "Col 285 Sector A A1-2 3 A Ring"}
        row = mining_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "cracked")
        self.assertEqual(row["body"], "Col 285 Sector A A1-2 3 A Ring")


class TestLaunchDrone(unittest.TestCase):

    def test_mining_drone_types_kept(self):
        for t in ("Prospector", "Collection", "Hatchbreaker"):
            ev = {"timestamp": "t", "event": "LaunchDrone", "Type": t}
            row = mining_events.parse_events([ev])[0]
            self.assertEqual(row["kind"], "drone_launched")
            self.assertEqual(row["drone_type"], t)

    def test_non_mining_drone_types_dropped(self):
        for t in ("FuelTransfer", "Repair", "Decontamination"):
            ev = {"timestamp": "t", "event": "LaunchDrone", "Type": t}
            self.assertEqual(mining_events.parse_events([ev]), [])


class TestLocationEnrichment(unittest.TestCase):
    """parser.py injects _system/_ring (no mining event names either), and both
    must ride through onto every record — mining_sessions.py groups on them."""

    def test_ring_and_system_carried_onto_every_record_kind(self):
        events = [
            {"event": "ProspectedAsteroid", "timestamp": "t1",
             "_system": "Athaiwyg ZO-D c26-22", "_ring": "Athaiwyg ZO-D c26-22 A 3 A Ring"},
            {"event": "MiningRefined", "timestamp": "t2", "Type": "Tritium",
             "_system": "Athaiwyg ZO-D c26-22", "_ring": "Athaiwyg ZO-D c26-22 A 3 A Ring"},
            {"event": "LaunchDrone", "timestamp": "t3", "Type": "Prospector",
             "_system": "Athaiwyg ZO-D c26-22", "_ring": "Athaiwyg ZO-D c26-22 A 3 A Ring"},
            {"event": "AsteroidCracked", "timestamp": "t4", "Body": "X",
             "_system": "Athaiwyg ZO-D c26-22", "_ring": "Athaiwyg ZO-D c26-22 A 3 A Ring"},
        ]
        log = mining_events.parse_events(events)
        self.assertEqual(len(log), 4)
        for r in log:
            self.assertEqual(r["system"], "Athaiwyg ZO-D c26-22")
            self.assertEqual(r["ring"], "Athaiwyg ZO-D c26-22 A 3 A Ring")

    def test_absent_enrichment_is_none_not_a_crash(self):
        log = mining_events.parse_events([{"event": "MiningRefined", "timestamp": "t", "Type": "Tritium"}])
        self.assertIsNone(log[0]["system"])
        self.assertIsNone(log[0]["ring"])


class TestHotspots(unittest.TestCase):
    """Ring hotspots are DSS-probed SAASignalsFound events carrying raw
    commodity keys (no '$SAA_SignalType_' prefix) — planetary bio/geo signal
    events use that prefixed pseudo-type and must be excluded here, since
    they're already handled elsewhere in parser.py for a different purpose."""

    def test_ring_hotspot_captured(self):
        ev = {
            "timestamp": "2019-04-17T13:38:18Z", "event": "SAASignalsFound",
            "BodyName": "Hermitage 4 A Ring", "SystemAddress": 5363877956440,
            "BodyID": 11,
            "Signals": [
                {"Type": "LowTemperatureDiamond", "Type_Localised": "Low Temperature Diamonds", "Count": 1},
                {"Type": "Alexandrite", "Count": 1},
            ],
        }
        log = mining_events.parse_hotspots([ev])
        self.assertEqual(len(log), 1)
        row = log[0]
        self.assertEqual(row["body"], "Hermitage 4 A Ring")
        self.assertEqual(row["system_address"], 5363877956440)
        self.assertEqual(row["hotspots"], [
            {"commodity": "Low Temperature Diamonds", "count": 1},
            {"commodity": "Alexandrite", "count": 1},
        ])

    def test_planetary_bio_geo_signals_excluded(self):
        ev = {
            "timestamp": "t", "event": "SAASignalsFound", "BodyName": "Some Planet A 1",
            "Signals": [
                {"Type": "$SAA_SignalType_Geological;", "Type_Localised": "Geological", "Count": 3},
                {"Type": "$SAA_SignalType_Biological;", "Type_Localised": "Biological", "Count": 2},
            ],
        }
        self.assertEqual(mining_events.parse_hotspots([ev]), [])

    def test_mixed_signals_keeps_only_the_raw_commodity_ones(self):
        ev = {
            "timestamp": "t", "event": "SAASignalsFound", "BodyName": "Mixed Ring",
            "Signals": [
                {"Type": "$SAA_SignalType_Geological;", "Type_Localised": "Geological", "Count": 3},
                {"Type": "Platinum", "Count": 2},
            ],
        }
        row = mining_events.parse_hotspots([ev])[0]
        self.assertEqual(row["hotspots"], [{"commodity": "Platinum", "count": 2}])

    def test_no_signals_at_all_yields_no_row(self):
        ev = {"timestamp": "t", "event": "SAASignalsFound", "BodyName": "Empty Ring", "Signals": []}
        self.assertEqual(mining_events.parse_hotspots([ev]), [])

    def test_irrelevant_events_ignored(self):
        self.assertEqual(mining_events.parse_hotspots([{"timestamp": "t", "event": "FSDJump"}]), [])


class TestRhinoSurfaceMining(unittest.TestCase):
    """The Rhino SRV (added ~Sept 2026): drop-deployed onto a landable body,
    mines "Planetary Mining Location" DSS sites. Shares MiningRefined with
    ring mining but adds its own SRV/material events — see
    mining_events.RHINO_SRV_TYPE."""

    def test_raw_material_collected_kept(self):
        ev = {"timestamp": "t", "event": "MaterialCollected", "Category": "Raw",
              "Name": "iron", "Name_Localised": "Iron", "Count": 1}
        row = mining_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "material_collected")
        self.assertEqual(row["name"], "Iron")
        self.assertEqual(row["count"], 1)

    def test_non_raw_material_collected_dropped(self):
        # Backpack loot (healthpack, energycell, data pickups, …) isn't
        # mining even though it's the same event type.
        for category in ("Consumable", "Item", "Data", "Component"):
            ev = {"timestamp": "t", "event": "MaterialCollected",
                  "Category": category, "Name": "healthpack", "Count": 1}
            self.assertEqual(mining_events.parse_events([ev]), [])

    def test_rhino_launch_and_dock_kept(self):
        launch = {"timestamp": "t1", "event": "LaunchSRV", "SRVType": "mev_rhino"}
        dock = {"timestamp": "t2", "event": "DockSRV", "SRVType": "mev_rhino"}
        log = mining_events.parse_events([launch, dock])
        self.assertEqual([r["kind"] for r in log], ["srv_deployed", "srv_recovered"])

    def test_non_rhino_srv_launch_and_dock_dropped(self):
        for srv_type in ("testbuggy", "combat_multicrew_srv_01"):
            launch = {"timestamp": "t", "event": "LaunchSRV", "SRVType": srv_type}
            dock = {"timestamp": "t", "event": "DockSRV", "SRVType": srv_type}
            self.assertEqual(mining_events.parse_events([launch, dock]), [])

    def test_surface_body_rides_through_on_every_kind(self):
        events = [
            {"timestamp": "t", "event": "LaunchSRV", "SRVType": "mev_rhino", "_body": "Deriso 3 a"},
            {"timestamp": "t", "event": "MaterialCollected", "Category": "Raw",
             "Name": "nickel", "Count": 1, "_body": "Deriso 3 a"},
            {"timestamp": "t", "event": "MiningRefined", "Type_Localised": "Silver",
             "_body": "Deriso 3 a"},
        ]
        log = mining_events.parse_events(events)
        self.assertTrue(all(r["surface_body"] == "Deriso 3 a" for r in log))
        # AsteroidCracked's own "body" field (the ring's own name) must never
        # be clobbered by the surface-body enrichment key.
        cracked = mining_events.parse_events(
            [{"timestamp": "t", "event": "AsteroidCracked", "Body": "Some Ring",
              "_body": "Deriso 3 a"}])[0]
        self.assertEqual(cracked["body"], "Some Ring")
        self.assertEqual(cracked["surface_body"], "Deriso 3 a")


class TestPlanetaryMiningSites(unittest.TestCase):

    def test_planetary_mining_location_extracted(self):
        ev = {"timestamp": "t", "event": "SAASignalsFound", "BodyName": "Colonia 3 c a",
              "SystemAddress": 123, "Signals": [
                  {"Type": "$PlanetaryMiningLocation_Name;",
                   "Type_Localised": "Planetary Mining Location", "Count": 16},
                  {"Type": "$SAA_SignalType_Geological;", "Type_Localised": "Geological", "Count": 3},
              ]}
        rows = mining_events.parse_planetary_mining_sites([ev])
        self.assertEqual(rows, [{
            "timestamp": "t", "system_address": 123, "body": "Colonia 3 c a", "count": 16,
        }])

    def test_body_with_no_mining_location_signal_yields_no_row(self):
        ev = {"timestamp": "t", "event": "SAASignalsFound", "BodyName": "Ordinary Moon",
              "Signals": [{"Type": "$SAA_SignalType_Geological;", "Count": 1}]}
        self.assertEqual(mining_events.parse_planetary_mining_sites([ev]), [])

    def test_planetary_mining_location_excluded_from_ring_hotspots(self):
        # Regression: this signal type doesn't start with "$SAA_SignalType_"
        # so it used to slip through parse_hotspots() as a fake commodity.
        ev = {"timestamp": "t", "event": "SAASignalsFound", "BodyName": "Colonia 3 c a",
              "Signals": [{"Type": "$PlanetaryMiningLocation_Name;",
                           "Type_Localised": "Planetary Mining Location", "Count": 16}]}
        self.assertEqual(mining_events.parse_hotspots([ev]), [])


class TestSequenceAndOrdering(unittest.TestCase):

    def test_prospect_then_refine_sequence(self):
        events = [
            {"timestamp": "2026-07-20T01:00:00Z", "event": "ProspectedAsteroid",
             "Content_Localised": "Material Content: High"},
            {"timestamp": "2026-07-20T01:01:00Z", "event": "LaunchDrone", "Type": "Collection"},
            {"timestamp": "2026-07-20T01:02:00Z", "event": "MiningRefined",
             "Type_Localised": "Alexandrite"},
        ]
        log = mining_events.parse_events(events)
        self.assertEqual([r["kind"] for r in log], ["prospected", "drone_launched", "refined"])

    def test_irrelevant_events_ignored(self):
        events = [{"timestamp": "t", "event": "FSDJump", "StarSystem": "Sol"}]
        self.assertEqual(mining_events.parse_events(events), [])

    def test_empty_input(self):
        self.assertEqual(mining_events.parse_events([]), [])


if __name__ == "__main__":
    unittest.main()
