"""bond_ledger.py: bonds held, cash-ins and wars, with made-up factions."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import bond_ledger


class TestLedger(unittest.TestCase):
    def setUp(self):
        self.led = bond_ledger.Ledger()

    def ev(self, event, ts="2026-12-10T10:00:00Z", system="Warzone", station="Dock", **more):
        self.led.feed({"event": event, "timestamp": ts, **more}, system, station)

    def bond(self, side="Blue Side", reward=100, **more):
        self.ev("FactionKillBond", AwardingFaction=side, Reward=reward, **more)

    def cash(self, *paid, **more):
        self.ev("RedeemVoucher", Type="CombatBond", Factions=[{"Faction": f, "Amount": n} for f, n in paid], **more)

    def see(self, ts, *wars, system="Warzone", event="FSDJump"):
        self.ev(event, ts, StarSystem=system, Factions=[], Conflicts=[
            {"WarType": "war", "Status": st, "Faction1": {"Name": a, "WonDays": x}, "Faction2": {"Name": b, "WonDays": y}} for a, x, b, y, st in wars])

    def test_kills_in_a_ship_and_on_foot_until_cashed_in(self):
        self.bond()
        self.ev("Disembark")
        self.bond("blue  side")
        self.bond("Red Side")
        self.assertEqual(self.led.for_faction("BLUE SIDE")["pending"], {"faction": "Blue Side", "bonds": 2, "on_foot": 1, "amount": 200, "ship_amount": 100})
        self.cash(("Blue Side", 350))       # on-foot zones pay more than the kills
        got = self.led.for_faction("Blue Side")
        self.assertIsNone(got["pending"])
        self.assertEqual([(c["amount"], c["bonds"], c["on_foot"], c["system"], c["station"]) for c in got["cash_ins"]], [(350, 2, 1, "Warzone", "Dock")])
        self.assertEqual(self.led.for_faction("Red Side")["pending"]["bonds"], 1)

    def test_how_much_was_earned_in_a_ship(self):
        ship = lambda: self.led.cash_ins[-1]["ship"]
        self.bond(reward=100)
        self.cash(("Blue Side", 350))
        self.assertEqual(ship(), 350, "all of it, though the kills add up to less")
        self.ev("Disembark")
        self.bond(reward=100)
        self.cash(("Blue Side", 220))
        self.assertEqual(ship(), 0)
        self.bond(reward=100)
        self.ev("Embark")
        self.bond(reward=300)
        self.cash(("Blue Side", 1000))
        self.assertEqual(ship(), 750, "both kinds: by what the kills were worth")
        self.cash(("Blue Side", 1000))
        self.assertIsNone(ship(), "no kills logged, so nobody knows")

    def test_only_losing_a_ship_loses_bonds(self):
        self.ev("DropshipDeploy")
        self.bond()
        self.ev("Died")
        self.assertTrue(self.led.held)
        self.ev("LoadGame", Ship="Python")
        self.ev("Died")
        self.assertFalse(self.led.held)

    def test_other_vouchers_and_unnamed_payouts(self):
        self.ev("RedeemVoucher", Type="bounty", Factions=[{"Faction": "Blue Side", "Amount": 5}])
        self.ev("RedeemVoucher", Type="CombatBond", Faction="", Amount=5)
        self.ev("RedeemVoucher", Type="CombatBond", Amount=5)
        self.assertEqual(self.led.cash_ins, [])
        self.ev("RedeemVoucher", Type="CombatBond", Faction="Blue Side", Amount=5)
        self.assertEqual(self.led.cash_ins[0]["amount"], 5)

    def test_a_faction_the_game_names_with_a_code(self):
        self.bond("$faction_Blue;", AwardingFaction_Localised="Blue Side")
        self.cash(("$faction_Blue;", 9))
        self.assertEqual(self.led.for_faction("Blue Side")["cash_ins"][0]["bonds"], 1)

    def test_the_war_as_last_seen_before_the_cash_in(self):
        self.see("2026-12-10T10:00:00Z", ("Red Side", 1, "Blue Side", 2, "active"))
        self.cash(("Blue Side", 5), ts="2026-12-10T11:00:00Z")
        self.see("2026-12-11T10:00:00Z", ("Red Side", 1, "Blue Side", 4, ""))
        self.cash(("Blue Side", 5), system="Elsewhere", ts="2026-12-11T11:00:00Z")
        elsewhere, first = self.led.for_faction("Blue Side")["cash_ins"]
        self.assertEqual((first["war"]["status"], first["war"]["ours"], first["war"]["theirs"], first["war"]["against"]), ("active", 2, 1, "Red Side"))
        self.assertIsNone(elsewhere["war"])
        now = self.led.war("warzone", "blue side")
        self.assertEqual((now["status"], now["ours"], now["final"]), ("over", 4, True))
        self.assertEqual(self.led.war("Warzone", "Red Side")["ours"], 1)

    def test_a_war_that_is_no_longer_listed_is_over_but_not_final(self):
        self.see("2026-12-10T10:00:00Z", ("Red Side", 1, "Blue Side", 3, "active"))
        self.ev("Location", "2026-12-12T09:00:00Z", StarSystem="Warzone")       # says nothing about factions
        self.assertEqual(self.led.war("Warzone", "Blue Side")["status"], "active")
        self.see("2026-12-12T10:00:00Z", system="Other")
        self.assertEqual(self.led.war("Warzone", "Blue Side")["status"], "active")
        self.see("2026-12-12T11:00:00Z", event="CarrierJump")
        w = self.led.war("Warzone", "Blue Side")
        self.assertEqual((w["status"], w["final"], w["ours"], w["seen_at"]), ("over", False, 3, "2026-12-12T11:00:00Z"))
        self.see("2026-12-20T10:00:00Z")
        self.assertEqual(self.led.war("Warzone", "Blue Side")["seen_at"], "2026-12-12T11:00:00Z")
        self.see("2026-12-21T10:00:00Z", ("Blue Side", 0, "Red Side", 0, "pending"))   # the same two again
        self.assertEqual((self.led.war("Warzone", "Blue Side")["status"], self.led.war("Warzone", "Blue Side")["ours"]), ("pending", 0))

    def test_each_war_is_known_by_when_it_was_first_seen(self):
        began = lambda: self.led.war("Warzone", "Blue Side")["began"]
        self.see("2026-12-10T10:00:00Z", ("Red Side", 0, "Blue Side", 0, "pending"))
        self.see("2026-12-12T10:00:00Z", ("Red Side", 1, "Blue Side", 3, "active"))
        self.see("2026-12-14T10:00:00Z", ("Red Side", 1, "Blue Side", 4, ""))
        self.see("2026-12-15T10:00:00Z", ("Red Side", 1, "Blue Side", 4, ""))
        self.assertEqual(began(), "2026-12-10T10:00:00Z")
        self.see("2026-12-20T10:00:00Z", ("Red Side", 0, "Blue Side", 0, "pending"))
        self.assertEqual(began(), "2026-12-20T10:00:00Z")
        self.see("2026-12-24T10:00:00Z", ("Red Side", 2, "Blue Side", 1, "active"))
        self.see("2027-01-08T10:00:00Z", ("Red Side", 0, "Blue Side", 1, "active"))   # its end was never seen
        self.assertEqual(began(), "2027-01-08T10:00:00Z")

    def test_a_running_war_beats_an_old_one(self):
        self.see("2026-12-10T10:00:00Z", ("Red Side", 1, "Blue Side", 4, ""))
        self.see("2026-12-15T10:00:00Z", ("Green Side", 0, "Blue Side", 1, "active"), ("Red Side", 1, "Blue Side", 4, ""))
        self.assertEqual(self.led.war("Warzone", "Blue Side")["against"], "Green Side")


if __name__ == "__main__":
    unittest.main()
