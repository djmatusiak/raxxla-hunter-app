"""faction_watch.py: what the game showed about factions, with made-up names."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import faction_watch


def jump(system, at, *factions, **more):
    return {"event": "FSDJump", "StarSystem": system, "timestamp": at, "Factions": [{"Name": n, "Influence": i} for n, i in factions], **more}


class TestWatch(unittest.TestCase):
    def setUp(self):
        self.w = faction_watch.Watch()

    def test_what_is_kept(self):
        ev = jump("Alpha", "2026-12-10T10:00:00Z", ("Blue", 0.41237), ("Red", 0.3),
                  SystemFaction={"Name": "Red"}, Powers=["A Power"], PowerplayState="Unoccupied", StarPos=[1, 2, 3], Population=5,
                  Conflicts=[{"WarType": "war", "Status": "", "Faction1": {"Name": "Blue", "Stake": "", "WonDays": 4}, "Faction2": {"Name": "Red", "Stake": "Dock", "WonDays": 1}},
                             {"WarType": "", "Status": "active", "Faction1": {}, "Faction2": {}}])
        ev["Factions"][0].update(SquadronFaction=True, MyReputation=99, ActiveStates=[{"State": "War"}], PendingStates=[{"State": "Expansion", "Trend": 0}, {"State": "<b>"}])
        self.w.feed(ev)
        s = self.w.latest["alpha"]
        self.assertEqual(self.w.squadron_faction, "Blue")
        self.assertEqual((s["control"], s["power"], s["power_state"], s["powers"]), ("Red", None, "Unoccupied", ["A Power"]))
        self.assertEqual(s["factions"][0], {"name": "Blue", "influence": 0.4124, "government": None, "allegiance": None,
                                            "active": ["War"], "pending": ["Expansion"], "recovering": []})
        self.assertEqual(s["conflicts"], [{"type": "war", "status": "over", "sides": [
            {"name": "Blue", "won": 4, "stake": None}, {"name": "Red", "won": 1, "stake": "Dock"}]}])
        self.assertNotIn("MyReputation", repr(self.w), "your own standing is not squad business")

    def test_how_hard_the_powers_fight(self):
        def got(**more):
            self.w = faction_watch.Watch()
            self.w.feed(jump("Alpha", "2026-12-10T10:00:00Z", ("Blue", 0.4), **more))
            return self.w.latest["alpha"].get("power_play")
        self.assertIsNone(got())
        self.assertEqual(got(PowerplayState="Fortified", PowerplayStateReinforcement=50, PowerplayStateUndermining=7), {"progress": [], "reinforced": 50, "undermined": 7})
        self.assertEqual(got(PowerplayState="Unoccupied", PowerplayStateReinforcement=-1, PowerplayConflictProgress=[
            {"Power": "A Power", "ConflictProgress": 0.412345}, {"Power": "B Power", "ConflictProgress": -0.1}, {"Power": "C Power"}]),
            {"progress": [{"power": "A Power", "progress": 0.4123}], "reinforced": None, "undermined": None})

    def test_the_latest_visit_and_empty_systems(self):
        self.w.feed(jump("Alpha", "2026-12-10T10:00:00Z", ("Blue", 0.4)))
        self.w.feed(jump("Alpha", "2026-12-09T10:00:00Z", ("Blue", 0.1)))
        self.w.feed({"event": "FSDJump", "StarSystem": "Empty", "timestamp": "2026-12-10T10:00:00Z"})
        self.assertEqual([s["factions"][0]["influence"] for s in self.w.latest.values()], [0.4])

    def test_a_visit_counts_where_nobody_lives(self):
        self.assertIsNone(self.w.visit("Alpha"))
        self.w.feed(jump("Alpha", "2026-12-10T10:00:00Z", Powers=["A Power"], PowerplayState="Exploited", ControllingPower="A Power"))
        s = self.w.visit(" ALPHA ")
        self.assertEqual((s["factions"], s["conflicts"], s["power"], s["seen_at"]), ([], [], "A Power", "2026-12-10T10:00:00Z"))
        self.assertEqual(self.w.news("Blue", {"Alpha": "2026-12-01T00:00:00Z"}, ""), [], "not news of a faction")
        self.w.feed(jump("Alpha", "2026-12-12T10:00:00Z", ("Blue", 0.5)))        # settled since
        self.assertEqual(self.w.visit("Alpha")["factions"][0]["name"], "Blue")

    def test_news(self):
        for n, day in (("Old", 1), ("Alpha", 10), ("Beta", 11)):
            self.w.feed(jump(n, f"2026-12-{day:02}T10:00:00Z", ("Blue  Side", 0.4)))
        self.w.feed(jump("Left", "2026-12-12T10:00:00Z", ("Red", 0.4)))
        self.w.feed(jump("Elsewhere", "2026-12-12T10:00:00Z", ("Red", 0.4)))
        names = lambda seen: [s["system"] for s in self.w.news("blue side", seen, "2026-12-05T00:00:00Z")]
        self.assertEqual(names({}), ["Beta", "Alpha"])
        self.assertEqual(names({"ALPHA": "2026-12-10T10:00:00Z", "Left": "2026-12-01T00:00:00Z"}), ["Left", "Beta"])


if __name__ == "__main__":
    unittest.main()
