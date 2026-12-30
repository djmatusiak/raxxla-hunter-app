"""faction_work.py: what you did for one faction in one system, with made-up factions."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import bond_ledger
import faction_work

SINCE = "2026-12-10T10:00:00Z"
NONE = dict.fromkeys(faction_work.COUNTS, 0)


class TestWork(unittest.TestCase):
    def setUp(self):
        self.d = {"faction_work": faction_work.Tracker(), "bond_ledger": bond_ledger.Ledger(), "conflict_zones": {"zones": []}}
        self.ev("FSDJump", StarSystem="Warzone", SystemAddress=1)
        self.ev("FSDJump", StarSystem="Elsewhere", SystemAddress=2)

    def ev(self, event, ts="2026-12-10T12:00:00Z", system="Warzone", **more):
        ev = {"event": event, "timestamp": ts, **more}
        self.d["faction_work"].feed(ev, system)
        self.d["bond_ledger"].feed(ev, system, "Dock")

    def dock(self, owner, **more):
        self.ev("Docked", StarSystem="Warzone", SystemAddress=1, StationFaction={"Name": owner}, **more)

    def got(self, counts_in="bonds", faction="blue  side", system="WARZONE"):
        out = faction_work.work_in(self.d, system, faction, SINCE, counts_in)
        return {k: v for k, v in out.items() if v}

    def test_bonds_cashed_in_there_since(self):
        kill = lambda: self.ev("FactionKillBond", AwardingFaction="Blue Side", Reward=100)
        cash = lambda amount, **more: self.ev("RedeemVoucher", Type="CombatBond", Faction="Blue Side", Amount=amount, **more)
        kill()
        self.assertEqual((self.got(), faction_work.held(self.d, "Blue Side")), ({}, 100), "held ones count for nothing yet")
        cash(100, ts="2026-12-10T09:59:59Z")
        kill()
        cash(300, system="Elsewhere")
        self.assertEqual(self.got(), {})
        kill()
        cash(150)
        self.ev("Disembark")
        kill()
        cash(400, ts="2026-12-12T01:00:00Z")
        cash(50, ts="2026-12-12T02:00:00Z")     # no kill logged: nobody can say how it was earned
        self.assertEqual(self.got(), {"bonds": 600, "ship": 150, "foot": 400, "days": [{"day": "2026-12-10", "amount": 150}, {"day": "2026-12-12", "amount": 450}]})
        self.assertEqual((self.got(faction="Red Side"), faction_work.held(self.d, "Blue Side")), ({}, 0))

    def test_a_mission_counts_where_its_influence_lands(self):
        row = lambda address, inf, trend="UpGood": {"SystemAddress": address, "Trend": trend, "Influence": inf}
        self.ev("MissionCompleted", system="Elsewhere", FactionEffects=[
            {"Faction": "Blue Side", "Influence": [row(1, "+++"), row(2, "+++++")]}, {"Faction": "Red Side", "Influence": [row(1, "+")]},
            {"Faction": "", "Influence": [row(1, "++")]}, {"Faction": "Blue Side", "Influence": []}])
        self.ev("MissionCompleted", FactionEffects=[{"Faction": "Blue Side", "Influence": [row(1, "++", "DownBad"), row(99, "++")]}])
        self.ev("MissionCompleted", FactionEffects=None)
        self.assertEqual(self.got("inf"), {"missions": 1, "inf": 3, "days": [{"day": "2026-12-10", "amount": 3}]})
        self.assertEqual(self.got("inf", system="Elsewhere")["inf"], 5)

    def test_bounties_trade_and_data(self):
        self.ev("RedeemVoucher", Type="bounty", Factions=[{"Faction": "Blue Side", "Amount": 70}, {"Faction": "Red Side", "Amount": 5}, {"Faction": "", "Amount": 9}])
        sell = lambda **more: self.ev("MarketSell", **{"TotalSale": 1000, "AvgPricePaid": 60, "Count": 10, **more})
        self.dock("Blue Side")
        sell()
        sell(AvgPricePaid=500)                  # a loss
        sell(BlackMarket=True)
        self.ev("MultiSellExplorationData", TotalEarnings=8000)
        self.ev("SellExplorationData", TotalEarnings=20)
        self.ev("Undocked")
        sell()
        self.dock("Red Side")
        sell()
        self.assertEqual(self.got(), {"bounties": 70, "trade": 400, "data": 8020})

    def test_zones_and_nothing_known(self):
        zone = lambda **more: {"system": "Warzone", "side": "Blue Side", "start": "2026-12-10T11:00:00Z", **more}
        self.d["conflict_zones"]["zones"] = [zone(), zone(side=None), zone(system="Elsewhere"), zone(start="2026-12-01T00:00:00Z"), zone(system=None)]
        self.assertEqual(self.got(), {"zones": 1})
        self.assertEqual(faction_work.work_in({}, "Warzone", "Blue Side", SINCE, "bonds"), {**NONE, "days": []})
        self.assertEqual(faction_work.held({}, "Blue Side"), 0)

    def test_no_more_days_than_lighthouse_takes(self):
        for n in range(40):
            self.ev("RedeemVoucher", ts=f"2027-0{1 + n // 28}-{1 + n % 28:02}T00:00:00Z", Type="CombatBond", Faction="Blue Side", Amount=1)
        got = self.got()
        self.assertEqual((got["bonds"], len(got["days"]), got["days"][-1]["day"]), (40, 31, "2027-02-12"))


if __name__ == "__main__":
    unittest.main()
