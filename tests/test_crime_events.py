"""crime_events.py — attributing a CommitCrime's victim from your own scans.

Event shapes are copied from a real journal (HIP 17468, 2026-10-05/06): NPC
victims are the bare name, authority victims the raw `$ShipName_…;` key.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import crime_events
import parser as journal_parser


def scan(ts, pilot_raw, pilot_loc, ship="vulture", **extra):
    return {"timestamp": ts, "event": "ShipTargeted", "TargetLocked": True, "Ship": ship,
            "ScanStage": 3, "PilotName": pilot_raw, "PilotName_Localised": pilot_loc, **extra}


def crime(ts, victim, victim_loc=None, crime_type="murder", bounty=426600):
    ev = {"timestamp": ts, "event": "CommitCrime", "CrimeType": crime_type,
          "Faction": "The Dark Wheel", "Victim": victim, "Bounty": bounty}
    if victim_loc:
        ev["Victim_Localised"] = victim_loc
    return ev


class TestScanBook(unittest.TestCase):

    def test_npc_victim_matches_decorated_scan_name(self):
        book = crime_events.ScanBook()
        book.note(scan("2026-10-06T10:21:50Z", "$npc_name_decorate:#name=Carsten Stiebens;",
                       "Carsten Stiebens", ship="type9", Ship_Localised="Type-9 Heavy",
                       PilotRank="Deadly", Faction="The Dark Wheel", LegalStatus="Clean"))
        found = book.lookup(crime("2026-10-06T10:22:07Z", "Carsten Stiebens"))
        self.assertEqual(found["ship"], "Type-9 Heavy")
        self.assertEqual(found["rank"], "Deadly")
        self.assertEqual(found["faction"], "The Dark Wheel")

    def test_authority_victim_matches_raw_shipname_key(self):
        book = crime_events.ScanBook()
        book.note(scan("2026-10-06T10:25:06Z", "$ShipName_ATR_Independent;", "System ATR",
                       PilotRank="Elite", LegalStatus="Clean"))
        found = book.lookup(crime("2026-10-06T10:25:32Z", "$ShipName_ATR_Independent;", "System ATR"))
        self.assertEqual(found["rank"], "Elite")

    def test_ship_display_name_used_when_scan_has_no_localised_ship(self):
        book = crime_events.ScanBook(ship_name=lambda k: k.upper())
        book.note(scan("2026-10-06T10:25:06Z", "$ShipName_ATR_Independent;", "System ATR"))
        found = book.lookup(crime("2026-10-06T10:25:32Z", "$ShipName_ATR_Independent;"))
        self.assertEqual(found["ship"], "VULTURE")

    def test_stale_scan_is_not_attributed(self):
        book = crime_events.ScanBook()
        book.note(scan("2026-10-06T09:00:00Z", "$ShipName_Police_Independent;", "System Authority Vessel"))
        self.assertIsNone(book.lookup(crime("2026-10-06T10:00:00Z", "$ShipName_Police_Independent;")))

    def test_later_scan_stages_merge_onto_earlier_ones(self):
        """Stage 3 adds faction; a later partial scan of the same ship keeps it."""
        book = crime_events.ScanBook()
        book.note(scan("2026-10-06T10:00:00Z", "$npc_name_decorate:#name=Evert;", "Evert",
                       ship="eagle", Faction="The Dark Wheel"))
        book.note({"timestamp": "2026-10-06T10:00:05Z", "event": "ShipTargeted", "Ship": "eagle",
                   "PilotName": "$npc_name_decorate:#name=Evert;", "PilotName_Localised": "Evert",
                   "PilotRank": "Mostly Harmless"})
        found = book.lookup(crime("2026-10-06T10:00:10Z", "Evert"))
        self.assertEqual(found["faction"], "The Dark Wheel")
        self.assertEqual(found["rank"], "Mostly Harmless")

    def test_unlocked_target_event_is_ignored(self):
        book = crime_events.ScanBook()
        book.note({"timestamp": "t", "event": "ShipTargeted", "TargetLocked": False})
        self.assertIsNone(book.lookup(crime("2026-10-06T10:00:10Z", "Evert")))


class TestVictimKind(unittest.TestCase):

    def test_cmdr_from_decorated_scan(self):
        self.assertEqual(crime_events.victim_kind(
            "Wingmate", {"pilot_raw": "$cmdr_decorate:#name=Wingmate;"}), "cmdr")

    def test_police_and_atr_are_authority(self):
        self.assertEqual(crime_events.victim_kind("$ShipName_Police_Independent;", None), "authority")
        self.assertEqual(crime_events.victim_kind("$ShipName_ATR_Independent;", None), "authority")

    def test_scanned_npc(self):
        self.assertEqual(crime_events.victim_kind(
            "Evert", {"pilot_raw": "$npc_name_decorate:#name=Evert;"}), "npc")

    def test_bare_name_without_scan_is_unknown_not_guessed(self):
        self.assertIsNone(crime_events.victim_kind("Evert", None))


class TestParserAttachesScan(unittest.TestCase):
    """End to end: ShipTargeted must actually reach the ScanBook (it used to
    be on parser.IGNORED_EVENTS) and land on the crime record."""

    def test_crime_record_carries_victim_ship(self):
        lines = [
            {"timestamp": "2026-10-06T10:00:00Z", "event": "Fileheader", "gameversion": "4.0"},
            {"timestamp": "2026-10-06T10:00:01Z", "event": "FSDJump", "StarSystem": "HIP 17468",
             "SystemAddress": 1, "StarPos": [0.0, 0.0, 0.0], "JumpDist": 8.5},
            scan("2026-10-06T10:21:50Z", "$npc_name_decorate:#name=Carsten Stiebens;",
                 "Carsten Stiebens", ship="type9", PilotRank="Deadly", LegalStatus="Clean"),
            crime("2026-10-06T10:22:07Z", "Carsten Stiebens"),
        ]
        saved = journal_parser.JOURNAL_DIR
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Journal.2026-10-06T100000.01.log").write_text(
                "\n".join(json.dumps(e) for e in lines) + "\n")
            journal_parser.JOURNAL_DIR = Path(tmp)
            try:
                model = journal_parser.parse_all()
            finally:
                journal_parser.JOURNAL_DIR = saved
        [rec] = [r for r in model["combat_log"] if r["kind"] == "crime"]
        self.assertEqual(rec["system"], "HIP 17468")
        self.assertEqual(rec["victim_ship"], journal_parser.ship_display_name("type9"))
        self.assertEqual(rec["victim_rank"], "Deadly")
        self.assertEqual(rec["victim_kind"], "npc")


class TestParserCrimePlace(unittest.TestCase):
    """The settlement a crime is placed at must not outlive the session:
    logging off (Shutdown) clears it, like leaving the body does."""

    def _crime_settlement(self, shutdown: bool):
        lines = [
            {"timestamp": "2026-10-06T10:00:00Z", "event": "Fileheader", "gameversion": "4.0"},
            {"timestamp": "2026-10-06T10:00:01Z", "event": "FSDJump", "StarSystem": "HIP 17468",
             "SystemAddress": 1, "StarPos": [0.0, 0.0, 0.0], "JumpDist": 8.5},
            {"timestamp": "2026-10-06T10:01:00Z", "event": "ApproachSettlement", "Name": "Arias Industrial Installation",
             "BodyName": "HIP 17468 A 1"},
        ]
        if shutdown:
            lines.append({"timestamp": "2026-10-06T10:30:00Z", "event": "Shutdown"})
        lines.append(crime("2026-10-06T11:00:00Z", "Evert"))
        saved = journal_parser.JOURNAL_DIR
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Journal.2026-10-06T100000.01.log").write_text(
                "\n".join(json.dumps(e) for e in lines) + "\n")
            journal_parser.JOURNAL_DIR = Path(tmp)
            try:
                model = journal_parser.parse_all()
            finally:
                journal_parser.JOURNAL_DIR = saved
        [rec] = [r for r in model["combat_log"] if r["kind"] == "crime"]
        return rec["settlement"]

    def test_settlement_kept_while_there(self):
        self.assertEqual(self._crime_settlement(shutdown=False), "Arias Industrial Installation")

    def test_shutdown_clears_settlement(self):
        self.assertIsNone(self._crime_settlement(shutdown=True))


if __name__ == "__main__":
    unittest.main()
