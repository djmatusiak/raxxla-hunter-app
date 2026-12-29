"""operations_runs.py: run boundaries, names and rewards from the logins
around each Operation. Event shapes are from the author's journals."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import operations_runs
import parser as journal_parser

HUB = "$Operations_Runner_Name:#index=1;"


def t(m, s=0):
    return f"2026-12-18T11:{m:02d}:{s:02d}Z"


def login(m, credits=1000, zinc=10, wire=5, mode=None, op=None, mission=1, station="S8S-T9T", cmdr="me"):
    out = [{"event": "Materials", "timestamp": t(m), "Raw": [{"Name": "zinc", "Count": zinc}],
            "Manufactured": [{"Name": "phasealloys", "Name_Localised": "Phase Alloys", "Count": 3}]},
           {"event": "LoadGame", "timestamp": t(m, 1), "Commander": cmdr, "Credits": credits}]
    if mode:
        out.append({"event": "GameModeChange", "timestamp": t(m, 1), "GameMode": mode})
    return out + [
        {"event": "Location", "timestamp": t(m, 8), "StationName": station},
        {"event": "ShipLocker", "timestamp": t(m, 8), "Items": [],
         "Components": [{"Name": "electricalwiring", "Name_Localised": "Electrical Wiring", "Count": wire}]},
        {"event": "Missions", "timestamp": t(m, 9),
         "Active": [] if op is None else [{"MissionID": mission, "Name": op}]}]


def operation(m, op="Rapid Response", mode="Operation", **kw):
    return login(m, op=op, mode=mode, station=HUB, **kw)


def runs(*groups):
    tracker = operations_runs.Tracker()
    for ev in (e for g in groups for e in g):
        tracker.feed(ev)
    return tracker.result()


class TestReward(unittest.TestCase):

    def test_what_changed_between_the_two_logins(self):
        merits = [{"event": "PowerplayMerits", "timestamp": t(20), "MeritsGained": 6003}]
        [r] = runs(login(0), operation(5), merits, login(21, credits=6113000, zinc=12, wire=9, mode="MainGame"))
        self.assertEqual((r["start"], r["end"], r["name"]), (t(5, 1), t(21, 1), "Rapid Response"))
        self.assertEqual((r["credits"], r["merits"]), (6112000, 6003))
        self.assertEqual(r["materials"], [{"name": "Zinc", "count": 2}])
        self.assertEqual(r["locker"], [{"name": "Electrical Wiring", "count": 4}])

    def test_unpaid_run_reads_zero_not_unknown(self):
        [r] = runs(operation(5), login(21))
        self.assertEqual((r["credits"], r["materials"], r["locker"], r["merits"]), (0, [], [], 0))

    def test_unknown_until_the_next_login(self):
        [r] = runs(operation(5))
        self.assertEqual((r["end"], r["credits"], r["materials"], r["locker"]), (None,) * 4)

    def test_other_commander_or_spent_credits_are_not_a_payout(self):
        self.assertIsNone(runs(operation(5), login(21, credits=9999, cmdr="alt"))[0]["credits"])
        self.assertIsNone(runs(operation(5), login(21, credits=1))[0]["credits"])


class TestWhichLoads(unittest.TestCase):

    def test_before_the_mode_marker_existed(self):
        [r] = runs(login(0), operation(5, mode=None), login(21, credits=5001000))
        self.assertEqual((r["name"], r["credits"]), ("Rapid Response", 5000000))

    def test_mode_marker_wins(self):
        self.assertEqual(runs(operation(5, mode="MainGame"), login(21)), [])

    def test_relog_into_the_same_mission_is_one_run(self):
        back = login(12, op="", mission=1)  # blank name, back at a settlement
        [r] = runs(operation(5), back, login(21, credits=3001000))
        self.assertEqual((r["name"], r["start"], r["end"], r["credits"]),
                         ("Rapid Response", t(5, 1), t(21, 1), 3000000))

    def test_back_to_back_runs_are_paid_separately(self):
        a, b = runs(operation(5), operation(15, op="Under Siege", mission=2, credits=5001000),
                    login(30, credits=7001000))
        self.assertEqual([(r["name"], r["credits"]) for r in (a, b)],
                         [("Rapid Response", 5000000), ("Under Siege", 2000000)])
        self.assertEqual(a["end"], b["start"])

    def test_quitting_ends_the_run_then_not_at_the_next_login(self):
        quit_ = [{"event": "Shutdown", "timestamp": t(10)}]
        start = [{"event": "Fileheader", "timestamp": t(40), "part": 1}]
        self.assertEqual(runs(operation(5), quit_, start, login(41, credits=2001000))[0]["end"], t(10))
        crash = [{"event": "Docked", "timestamp": t(9)}]
        self.assertEqual(runs(operation(5), crash, start, login(41))[0]["end"], t(9))
        self.assertEqual(runs(operation(5), quit_)[0]["end"], t(10))


class TestThroughTheParser(unittest.TestCase):

    def test_only_the_first_locker_after_a_login_is_read(self):
        def busy(m):
            return [{"event": "ShipLocker", "timestamp": t(m), "Items": [],
                     "Components": [{"Name": "electricalwiring", "Count": 99}]}]
        lines = login(0) + operation(5) + busy(6) + login(21, wire=7) + busy(22)
        saved = journal_parser.JOURNAL_DIR
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Journal.2026-12-18T110000.01.log").write_text(
                "\n".join('{ "timestamp":"%s", "event":"%s", %s' % (
                    e["timestamp"], e["event"],
                    json.dumps({k: v for k, v in e.items() if k not in ("timestamp", "event")})[1:])
                    for e in lines) + "\n")
            journal_parser.JOURNAL_DIR = Path(tmp)
            try:
                model = journal_parser.parse_all()
            finally:
                journal_parser.JOURNAL_DIR = saved
        self.assertEqual(model["operations_runs"][0]["locker"], [{"name": "Electrical Wiring", "count": 2}])
        self.assertEqual(model["event_counts"]["ShipLocker"], 5)


if __name__ == "__main__":
    unittest.main()
