"""colonisation_events.py — Colonisation* journal events, placed at their depot.

Event shapes copied from real journals (HIP 17468 / HIP 17465, 2026-09/10):
the Colonisation Ship docks as "$EXT_PANEL_ColonisationShip; <name>" with
StationType "SurfaceStation"; depot and contribution events carry only a
MarketID.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import colonisation_events as ce
import parser as journal_parser

MID = 3955432706


def depot(ts, provided=0, progress=0.0, complete=False, mid=MID):
    return {"timestamp": ts, "event": "ColonisationConstructionDepot", "MarketID": mid,
            "ConstructionProgress": progress, "ConstructionComplete": complete,
            "ConstructionFailed": False, "ResourcesRequired": [
                {"Name": "$steel_name;", "Name_Localised": "Steel", "RequiredAmount": 1000,
                 "ProvidedAmount": provided, "Payment": 1234},
                {"Name": "$aluminium_name;", "Name_Localised": "Aluminium", "RequiredAmount": 500,
                 "ProvidedAmount": 500, "Payment": 3239}]}


def contribution(ts, amount, mid=MID):
    return {"timestamp": ts, "event": "ColonisationContribution", "MarketID": mid,
            "Contributions": [{"Name": "$Steel_name;", "Name_Localised": "Steel", "Amount": amount}]}


def docked(ts, station, mid=MID, system="HIP 17468"):
    return {"timestamp": ts, "event": "Docked", "StationName": station, "StationType": "SurfaceStation",
            "StarSystem": system, "SystemAddress": 79146469675, "MarketID": mid}


class TestNames(unittest.TestCase):

    def test_commodity_key_strips_decoration_and_case(self):
        self.assertEqual(ce.commodity_key("$Steel_name;"), "steel")
        self.assertEqual(ce.commodity_key("$cmmcomposite_name;"), "cmmcomposite")

    def test_site_identity(self):
        self.assertEqual(ce.site_identity("$EXT_PANEL_ColonisationShip; Boscovich Territory"),
                         ("Boscovich Territory", "primary"))
        self.assertEqual(ce.site_identity("$EXT_PANEL_ColonisationShip:#index=2;"),
                         ("Colonisation Ship", "primary"))
        self.assertEqual(ce.site_identity("Orbital Construction Site: Rippert Sanctuary"),
                         ("Rippert Sanctuary", "orbital"))
        self.assertEqual(ce.site_identity("Planetary Construction Site: Nightingale Prospect"),
                         ("Nightingale Prospect", "surface"))
        self.assertEqual(ce.site_identity("Tamara Elizabeth"), ("Tamara Elizabeth", "station"))


class TestParseEvents(unittest.TestCase):

    def test_repeat_depot_snapshots_are_dropped(self):
        dock = {"market_id": MID, "station": "$EXT_PANEL_ColonisationShip; X", "system": "S"}
        raw = [{**depot("2026-09-15T00:40:00Z", 100, 0.1), "_dock": dock},
               {**depot("2026-09-15T00:41:00Z", 100, 0.1), "_dock": dock},
               {**depot("2026-09-15T00:42:00Z", 200, 0.2), "_dock": dock}]
        out = ce.parse_events(raw)
        self.assertEqual([r["progress"] for r in out], [0.1, 0.2])
        self.assertEqual(out[0]["station"], "X")
        self.assertEqual(out[0]["site_kind"], "primary")

    def test_dock_for_another_market_is_not_trusted(self):
        raw = [{**contribution("2026-09-15T00:41:00Z", 10), "_system": "Elsewhere",
                "_dock": {"market_id": 1, "station": "Some Port", "system": "Wrong"}}]
        [rec] = ce.parse_events(raw)
        self.assertIsNone(rec["station"])
        self.assertEqual(rec["system"], "Elsewhere")

    def test_dock_keeps_pads_and_faction_state(self):
        raw = [{"timestamp": "2026-10-01T00:00:00Z", "event": "ColonisationSystemClaim",
                "StarSystem": "HIP 17468", "SystemAddress": 79146469675},
               {**docked("2026-10-02T00:00:00Z", "Giger Beacon"), "StationType": "Coriolis",
                "LandingPads": {"Small": 4, "Medium": 4, "Large": 2},
                "StationFaction": {"Name": "Brittany Nicole Co", "FactionState": "Boom"}}]
        dock = next(r for r in ce.parse_events(raw) if r["kind"] == "dock")
        self.assertEqual((dock["pads"], dock["faction_state"]), ({"L": 2, "M": 4, "S": 4}, "Boom"))

    def test_claim_release_beacon(self):
        raw = [{"timestamp": "2026-10-01T00:00:00Z", "event": "ColonisationSystemClaim",
                "StarSystem": "Col 285 Sector AB-C d1", "SystemAddress": 42},
               {"timestamp": "2026-10-01T00:10:00Z", "event": "ColonisationBeaconDeployed",
                "_system": "Col 285 Sector AB-C d1"},
               {"timestamp": "2026-10-02T00:00:00Z", "event": "ColonisationSystemClaimRelease",
                "StarSystem": "Col 285 Sector AB-C d1", "SystemAddress": 42}]
        self.assertEqual([r["kind"] for r in ce.parse_events(raw)], ["claim", "beacon", "release"])


class TestParserIntegration(unittest.TestCase):

    def test_depot_and_contribution_are_placed_at_the_dock(self):
        lines = [
            {"timestamp": "2026-09-15T00:00:00Z", "event": "Fileheader", "gameversion": "4.0"},
            {"timestamp": "2026-09-15T00:00:01Z", "event": "FSDJump", "StarSystem": "HIP 17468",
             "SystemAddress": 79146469675, "StarPos": [0.0, 0.0, 0.0], "JumpDist": 8.5,
             "SystemEconomy": "$economy_Colony;", "SystemEconomy_Localised": "Colony",
             "SystemAllegiance": "Independent", "SystemGovernment": "$government_Corporate;",
             "SystemGovernment_Localised": "Corporate"},
            docked("2026-09-15T00:40:22Z", "$EXT_PANEL_ColonisationShip; Boscovich Territory"),
            depot("2026-09-15T00:40:23Z", 100, 0.1),
            contribution("2026-09-15T00:41:08Z", 50),
            {"timestamp": "2026-09-15T00:42:00Z", "event": "Undocked", "StationName": "x", "MarketID": MID},
        ]
        saved = journal_parser.JOURNAL_DIR
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Journal.2026-09-15T000000.01.log").write_text(
                "\n".join(json.dumps(e) for e in lines) + "\n")
            journal_parser.JOURNAL_DIR = Path(tmp)
            try:
                model = journal_parser.parse_all()
            finally:
                journal_parser.JOURNAL_DIR = saved
        log = model["colonisation_log"]
        self.assertEqual([r["kind"] for r in log], ["depot", "contribution"])
        for r in log:
            self.assertEqual(r["system"], "HIP 17468")
            self.assertEqual(r["station"], "Boscovich Territory")
            self.assertEqual(r["site_kind"], "primary")
        rec = model["systems"]["HIP 17468"]
        self.assertEqual(rec["economy"], "Colony")
        self.assertEqual(rec["allegiance"], "Independent")
        self.assertEqual(rec["government"], "Corporate")


if __name__ == "__main__":
    unittest.main()
