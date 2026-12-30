"""powerplay.py: ranks, weeks and where merits arrived, with made-up systems."""
from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import powerplay
from tests.support import fixture_model, isolated_app

NOW = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)       # a Tuesday; the week began 24 December


def login(at, merits, rank=None, power="A Power", pledged=0):
    return {"event": "Powerplay", "timestamp": at, "Power": power, "Rank": rank or powerplay.rank_at(merits), "Merits": merits, "TimePledged": pledged}


def gain(at, merits, total, power="A Power"):
    return {"event": "PowerplayMerits", "timestamp": at, "Power": power, "MeritsGained": merits, "TotalMerits": total}


def read(*events):
    t = powerplay.Tracker()
    for ev in events:
        ev, system = ev if isinstance(ev, tuple) else (ev, "Alpha")
        t.feed(ev, system)
    return t


class TestRanks(unittest.TestCase):
    def test_steps(self):
        self.assertEqual([powerplay.rank_start(r) for r in (1, 2, 5, 6, 8)], [0, 2000, 15000, 23000, 39000])
        self.assertEqual([powerplay.rank_at(m) for m in (0, 1999, 2000, 14999, 15000, 22999, 23000, 39000)], [1, 1, 2, 4, 5, 5, 6, 8])

    def test_week_starts_on_thursday_at_seven(self):
        def start(*at):
            return powerplay.week_start(datetime(2026, 12, *at, tzinfo=timezone.utc)).strftime("%d %H:%M")
        self.assertEqual([start(24, 6, 59), start(24, 7), start(29, 12), start(31, 6)], ["17 07:00", "24 07:00", "24 07:00", "24 07:00"])


class TestTracker(unittest.TestCase):
    def test_standing(self):
        s = powerplay.summary(read(login("2026-12-28T00:00:00Z", 25000, pledged=86400)), NOW)
        self.assertEqual((s["power"], s["rank"], s["merits"], s["pledged_at"]), ("A Power", 6, 25000, "2026-12-27T00:00:00Z"))
        self.assertEqual(s["next"], {"rank": 7, "from": 23000, "to": 31000})
        self.assertEqual((len(s["weeks"]), s["weeks"][0]["start"], s["weeks"][0]["merits"]), (12, "2026-12-24T07:00:00Z", 0), "a login total is not a gain")

    def test_a_gain_moves_the_rank_before_the_next_login(self):
        s = powerplay.summary(read(login("2026-12-28T00:00:00Z", 22900), gain("2026-12-28T01:00:00Z", 200, 23100)), NOW)
        self.assertEqual((s["rank"], s["next"]["from"]), (6, 23000))

    def test_a_gain_logged_twice_counts_once(self):
        t = read(login("2026-12-28T00:00:00Z", 100), gain("2026-12-28T01:00:00Z", 13, 113), gain("2026-12-28T01:00:01Z", 13, 113),
                 gain("2026-12-28T01:00:02Z", 7, 106), gain("2026-12-28T01:00:03Z", 7, 120))
        self.assertEqual((sum(g[1] for g in t.gains), t.merits), (20, 120))

    def test_weeks_and_places(self):
        s = powerplay.summary(read(
            login("2026-12-16T00:00:00Z", 1000), (gain("2026-12-24T06:00:00Z", 50, 1050), "Alpha"),
            (gain("2026-12-24T08:00:00Z", 10, 1060), "Alpha"), (gain("2026-12-25T08:00:00Z", 30, 1090), "Beta"),
            (gain("2026-12-26T08:00:00Z", 5, 1095), "Alpha"), login("2026-12-27T00:00:00Z", 6095)), NOW)
        this, last = s["weeks"][:2]
        self.assertEqual((this["merits"], last["merits"]), (5045, 50))
        self.assertEqual([(p["system"], p["merits"]) for p in this["places"]], [(None, 5000), ("Beta", 30), ("Alpha", 15)])
        self.assertEqual(this["places"][2]["last"], "2026-12-26T08:00:00Z")

    def test_old_gains_stay_out(self):
        s = powerplay.summary(read(gain("2026-01-01T00:00:00Z", 50, 50)), NOW)
        self.assertEqual(sum(w["merits"] for w in s["weeks"]), 0)

    def test_merits_in_one_system_since_a_moment(self):
        t = read(login("2026-12-28T00:00:00Z", 1000), (gain("2026-12-28T01:00:00Z", 10, 1010), "Alpha"), (gain("2026-12-28T02:00:00Z", 20, 1030), "ALPHA"),
                 (gain("2026-12-28T03:00:00Z", 40, 1070), "Beta"), login("2026-12-28T04:00:00Z", 1500, pledged=9 * 86400))
        count = lambda since, system="alpha": powerplay.merits_in(t, system, since)
        self.assertEqual([count("2026-12-28T00:30:00Z"), count("2026-12-28T02:00:00Z"), count("2026-12-28T02:00:01Z"), count("2026-01-01T00:00:00Z", "Beta")], [30, 20, 0, 40])
        self.assertEqual((powerplay.merits_in(None, "Alpha", ""), powerplay.merits_in(powerplay.Tracker(), "Alpha", "")), (0, 0))
        # A new power starts from nothing.
        for ev, system in (({"event": "PowerplayDefect", "timestamp": "2026-12-28T05:00:00Z", "ToPower": "B Power"}, "Alpha"),
                           (gain("2026-12-28T05:01:00Z", 5, 5, "B Power"), "Alpha")):
            t.feed(ev, system)
        self.assertEqual(count("2026-12-28T00:00:00Z"), 5)

    def test_who_held_the_system(self):
        def jump(**more):
            return {"event": "FSDJump", "StarSystem": "Alpha", "timestamp": "2026-12-28T00:00:00Z", **more}
        t = read(jump(PowerplayState="Fortified", ControllingPower="B Power"), gain("2026-12-28T01:00:00Z", 5, 5))
        self.assertEqual(powerplay.summary(t, NOW)["weeks"][0]["places"][0]["held"], {"power": "B Power", "state": "Fortified", "seen_at": "2026-12-28T00:00:00Z"})
        t.feed(jump())
        self.assertIsNone(powerplay.summary(t, NOW)["weeks"][0]["places"][0]["held"])

    def test_what_a_system_keeps(self):
        t = read({"event": "Location", "StarSystem": "Alpha", "timestamp": "2026-12-28T00:00:00Z", "PowerplayState": "Stronghold", "ControllingPower": "B Power",
                  "PowerplayStateReinforcement": 30, "PowerplayStateUndermining": 4, "PowerplayStateControlProgress": 12271.3})
        self.assertEqual(t.systems["Alpha"], {"power": "B Power", "state": "Stronghold", "seen_at": "2026-12-28T00:00:00Z",
                                              "reinforced": 30, "undermined": 4, "race": [], "leading": []})
        t.feed({"event": "FSDJump", "StarSystem": "Beta", "timestamp": "2026-12-28T00:00:00Z", "PowerplayState": "Unoccupied", "PowerplayConflictProgress": [
            {"Power": "C Power", "ConflictProgress": 0.1}, {"Power": "B Power", "ConflictProgress": 0.3}, {"Power": "A Power", "ConflictProgress": 0.75}]})
        self.assertEqual((t.systems["Beta"]["power"], t.systems["Beta"]["race"], t.systems["Beta"]["leading"]),
                         (None, [["A Power", 0.75], ["B Power", 0.3], ["C Power", 0.1]], ["A Power", "B Power"]))

    def test_changing_sides(self):
        t = read(login("2026-12-26T00:00:00Z", 9000), {"event": "PowerplayDefect", "timestamp": "2026-12-27T00:00:00Z", "FromPower": "A Power", "ToPower": "B Power"},
                 gain("2026-12-27T01:00:00Z", 40, 40, "B Power"))
        self.assertEqual((t.power, t.rank, t.merits, t.gains[-1][1], t.pledged_at), ("B Power", 1, 40, 40, "2026-12-27T00:00:00Z"))
        t.feed({"event": "PowerplayLeave", "timestamp": "2026-12-28T00:00:00Z", "Power": "B Power"})
        s = powerplay.summary(t, NOW)
        self.assertEqual((s["power"], s["rank"], s["next"], s["weeks"][0]["merits"]), (None, None, None, 40))

    def test_no_progress_when_the_rank_does_not_fit(self):
        self.assertIsNone(powerplay.summary(read(login("2026-12-28T00:00:00Z", 300, rank=4)), NOW)["next"])

    def test_never_pledged(self):
        self.assertIsNone(powerplay.summary(powerplay.Tracker(), NOW))
        self.assertIsNone(powerplay.summary(None, NOW))


class TestRoute(unittest.TestCase):
    def test_stats_carries_it(self):
        model = fixture_model()
        with isolated_app(model) as (client, _tmp):
            self.assertIsNone(client.get("/api/stats").get_json()["powerplay"])
        model["powerplay"] = read(login("2026-12-28T00:00:00Z", 25000))
        with isolated_app(model) as (client, _tmp):
            self.assertEqual(client.get("/api/stats").get_json()["powerplay"]["rank"], 6)

    def test_the_map_carries_it(self):
        model = fixture_model()
        model["powerplay"] = t = read(login("2026-12-28T00:00:00Z", 25000))
        t.feed({"event": "Location", "StarSystem": "Sol", "timestamp": "2026-12-28T00:00:00Z", "PowerplayState": "Fortified", "ControllingPower": "B Power"})
        with isolated_app(model) as (client, _tmp):
            self.assertEqual(client.get("/api/galaxy").get_json()[0]["powerplay"]["power"], "B Power")
            self.assertEqual(client.get("/api/map-places").get_json()["power"], "A Power")


if __name__ == "__main__":
    unittest.main()
