"""crime_raids.py — raids, outcomes, settlement, smuggling runs, factions.

Event shapes and amounts are from the real 2026-12-13 Openko Industries /
Indongo Resolve sessions (Elysia Transport Corporation)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import crime_events
import crime_raids

ELYSIA = "Elysia Transport Corporation"
SYS = "Synuefai HR-T d4-7"


def crime(ts, crime_type="onFoot_murder", bounty=25000, fine=0, confirmed=False,
          faction=ELYSIA, settlement="Openko Industries", juris=None):
    j = juris if juris is not None else [{"faction": faction, "bounty": bounty, "fine": fine,
                                          "confirmed": confirmed}]
    return {"timestamp": ts, "kind": "crime", "system": SYS, "crime_type": crime_type,
            "faction": j[0]["faction"] if j else faction, "victim": "Cindy Greer",
            "bounty": sum(x["bounty"] for x in j) or None, "fine": sum(x["fine"] for x in j) or None,
            "confirmed": all(x["confirmed"] for x in j) if j else None, "jurisdictions": j,
            "settlement": settlement, "body": f"{SYS} 10 a"}


def legacy(ts, bounty=1000, faction="The Fatherhood"):
    return {"timestamp": ts, "kind": "crime", "system": "HIP 14480", "crime_type": "onFoot_murder",
            "faction": faction, "bounty": bounty, "fine": None, "confirmed": None,
            "jurisdictions": [], "settlement": "Yamada Biochemical Site"}


def ev(ts, kind, **kw):
    return {"timestamp": ts, "kind": kind, "system": SYS, **kw}


def confirm(ts, bounty, fine=0, faction=ELYSIA):
    return ev(ts, "confirm", factions=[{"faction": faction, "bounty": bounty, "fine": fine}])


def payoff(ts, bounty, fine=0, faction=ELYSIA):
    return ev(ts, "payoff", factions=[{"faction": faction, "bounty": bounty, "fine": fine}])


def build(crimes, context):
    raids, ledger = crime_raids.build_raids(crimes, context)
    return raids, ledger


class TestOutcomes(unittest.TestCase):

    def test_unconfirmed_then_supercruise_is_a_clean_getaway(self):
        raids, ledger = build(
            [crime("2026-12-13T05:03:28Z", "onFoot_assault", 3000),
             crime("2026-12-13T05:03:28Z", "onFoot_murder", 25000),
             crime("2026-12-13T05:03:53Z", "onFoot_assault", 3000)],
            [ev("2026-12-13T05:07:20Z", "supercruise")])
        [r] = raids
        self.assertEqual(r["outcome"], "clean")
        self.assertEqual((r["escaped"], r["escaped_count"]), (31000, 3))
        self.assertEqual(r["exit"]["kind"], "supercruise")
        self.assertEqual(ledger["owed"], {})

    def test_high_wake_jump_also_clears(self):
        [r], _ = build([crime("2026-12-13T05:03:28Z")], [ev("2026-12-13T05:05:00Z", "jump")])
        self.assertEqual(r["outcome"], "clean")

    def test_confirm_marks_the_moment_and_payoff_settles_at_the_dock(self):
        crimes = [crime("2026-12-13T05:18:09Z", "onFoot_assault", 3000),
                  crime("2026-12-13T05:18:24Z", "onFoot_murder", 25000),
                  crime("2026-12-13T05:18:38Z", "onFoot_murder", 50000, confirmed=True)]
        context = [confirm("2026-12-13T05:18:33Z", 28000),
                   ev("2026-12-13T05:43:13Z", "supercruise"),
                   ev("2026-12-13T05:46:52Z", "docked", station="Giger Beacon", station_type="Dodec"),
                   payoff("2026-12-13T05:47:24Z", 78000)]
        [r], ledger = build(crimes, context)
        self.assertEqual((r["confirm_after"], r["confirm_s"]), (2, 24.0))
        self.assertFalse(r["already_wanted"])
        self.assertEqual([p["status"] for c in r["crimes"] for p in c["parts"]], ["confirmed"] * 3)
        self.assertEqual(r["outcome"], "paid")
        self.assertEqual((r["settled"]["how"], r["settled"]["station"], r["settled"]["amount"]),
                         ("paid off", "Giger Beacon", 78000))
        self.assertEqual(ledger["owed"], {})

    def test_confirmed_and_unpaid_is_owed(self):
        [r], ledger = build([crime("2026-12-13T04:09:38Z")],
                            [confirm("2026-12-13T04:16:04Z", 25000), ev("2026-12-13T04:17:30Z", "supercruise")])
        self.assertEqual(r["outcome"], "busted")
        self.assertEqual(ledger["owed"], {ELYSIA: {"bounty": 25000, "fine": 0}})

    def test_confirmed_at_once_is_busted_from_the_first_crime(self):
        # No earlier bounty tracked, so it was witnessed, not "already wanted".
        [r], _ = build([crime("2026-12-13T06:00:00Z", confirmed=True)], [ev("2026-12-13T06:01:00Z", "supercruise")])
        self.assertEqual((r["on_the_spot"], r["already_wanted"]), (True, False))
        self.assertEqual((r["outcome"], r["confirm_after"]), ("busted", 0))

    def test_session_end_is_unverified_and_death_is_died(self):
        [a], _ = build([crime("2026-12-13T06:00:00Z")], [ev("2026-12-13T06:02:00Z", "session")])
        self.assertEqual(a["outcome"], "unverified")
        [b], _ = build([crime("2026-12-13T06:00:00Z")], [ev("2026-12-13T06:02:00Z", "died")])
        self.assertEqual(b["outcome"], "died")

    def test_still_on_the_ground_is_open(self):
        [r], _ = build([crime("2026-12-13T06:00:00Z")], [])
        self.assertEqual(r["outcome"], "open")

    def test_confirm_against_one_faction_lets_the_other_clear(self):
        both = [{"faction": ELYSIA, "bounty": 25000, "fine": 0, "confirmed": False},
                {"faction": "Azimuth Biotech", "bounty": 5000, "fine": 0, "confirmed": False}]
        [r], ledger = build([crime("2026-12-13T06:00:00Z", juris=both)],
                            [confirm("2026-12-13T06:00:10Z", 25000), ev("2026-12-13T06:01:00Z", "supercruise")])
        self.assertEqual(r["outcome"], "busted")
        self.assertEqual(r["escaped"], 5000)
        self.assertEqual(list(ledger["owed"]), [ELYSIA])


class TestReviewRegressions(unittest.TestCase):
    """Edge cases from the Gemini review, 2026-12-13."""

    def test_same_second_keeps_journal_order(self):
        # Confirm, then a pre-confirmed crime in the same second: the raid was
        # confirmed by the CrimeConfirm, not "already wanted" on arrival.
        a = {**crime("2026-12-13T05:18:24Z"), "seq": 1}
        b = {**crime("2026-12-13T05:18:33Z", bounty=50000, confirmed=True), "seq": 3}
        c = {**confirm("2026-12-13T05:18:33Z", 25000), "seq": 2}
        [r], _ = build([a, b], [c])
        self.assertFalse(r["already_wanted"])
        self.assertEqual(r["confirm_after"], 1)

    def test_paying_one_faction_of_two_is_not_paid(self):
        both = [{"faction": ELYSIA, "bounty": 25000, "fine": 0, "confirmed": True},
                {"faction": "Azimuth Biotech", "bounty": 5000, "fine": 0, "confirmed": True}]
        [r], ledger = build([crime("2026-12-13T06:00:00Z", juris=both)],
                            [ev("2026-12-13T06:01:00Z", "supercruise"), payoff("2026-12-13T06:10:00Z", 25000)])
        self.assertEqual(r["outcome"], "busted")
        self.assertEqual(list(ledger["owed"]), ["Azimuth Biotech"])
        [r], _ = build([crime("2026-12-13T06:00:00Z", juris=both)],
                       [ev("2026-12-13T06:01:00Z", "supercruise"), payoff("2026-12-13T06:10:00Z", 25000),
                        payoff("2026-12-13T06:20:00Z", 5000, faction="Azimuth Biotech")])
        self.assertEqual((r["outcome"], r["settled"]["amount"]), ("paid", 5000))

    def test_a_later_payoff_does_not_rewrite_a_death(self):
        [r], _ = build([crime("2026-12-13T06:00:00Z", confirmed=True)],
                       [ev("2026-12-13T06:01:00Z", "died"), payoff("2026-12-13T07:00:00Z", 25000)])
        self.assertEqual(r["outcome"], "died")

    def test_docking_at_a_different_settlement_ends_the_raid(self):
        raids, _ = build([crime("2026-12-13T06:00:00Z", settlement="Openko Industries"),
                          crime("2026-12-13T06:10:00Z", settlement="Indongo Resolve")],
                         [ev("2026-12-13T06:05:00Z", "docked", station="Indongo Resolve",
                             station_type="OnFootSettlement")])
        self.assertEqual(len(raids), 2)

    def test_a_raid_and_a_sale_at_one_station_are_separate_places(self):
        r = {**crime("2026-12-13T06:00:00Z", settlement=None), "system": "Kali"}
        raids, ledger = build([r], [ev("2026-12-13T05:59:00Z", "docked", station="Kolmogorov City",
                                       station_type="Coriolis", system="Kali")])
        runs = [{"id": "s", "end": "2026-12-13T06:30:00Z", "net": 10, "sold_at": "Kolmogorov City",
                 "sold_system": "Kali"}]
        rows = crime_raids.places(raids, [], runs)
        self.assertEqual(sorted(p["kind"] for p in rows), ["market", "raid"])


class TestConfirmedAtOnce(unittest.TestCase):
    def test_witnessed_ship_kill_is_on_the_spot_then_already_wanted(self):
        raids, _ = build([crime("2026-12-14T04:03:39Z", confirmed=True),
                          crime("2026-12-14T04:06:22Z", confirmed=True)],
                         [ev("2026-12-14T04:03:50Z", "supercruise")])
        second, first = raids
        self.assertEqual((first["on_the_spot"], first["already_wanted"]), (True, False))
        self.assertEqual((second["on_the_spot"], second["already_wanted"]), (False, True))


def loot(ts, name, count=1, data=False):
    return ev(ts, "loot", items=[{"name": name, "type": "Data" if data else "Component", "count": count}])


class TestLoot(unittest.TestCase):
    """A kill nobody sees isn't journalled; the stolen loot is."""

    def test_loot_before_and_after_the_crimes_belongs_to_the_raid(self):
        [r], _ = build([crime("2026-12-14T08:07:23Z", confirmed=False)],
                       [ev("2026-12-14T08:01:01Z", "settlement", settlement="Alvarado Nutrition Site",
                           faction="The Dark Wheel", body=f"{SYS} 3 a"),
                        loot("2026-12-14T08:05:00Z", "RDX", 2),
                        loot("2026-12-14T08:21:27Z", "Scrambler"),
                        loot("2026-12-14T08:27:03Z", "Chemical Patents", 2, data=True),
                        loot("2026-12-14T08:24:16Z", "RDX"),
                        ev("2026-12-14T08:37:00Z", "supercruise")])
        self.assertEqual(r["start"], "2026-12-14T08:05:00Z")
        self.assertEqual((r["loot"]["items"], r["loot"]["data"]), (4, 2))
        self.assertEqual(r["loot"]["top"][0], {"name": "RDX", "count": 3, "data": False})
        self.assertEqual(r["outcome"], "clean")

    def test_loot_with_no_crime_is_an_unseen_heist(self):
        raids, _ = build([crime("2026-12-13T05:16:00Z")],      # a 4.5 crime seen earlier
                         [ev("2026-12-13T05:20:00Z", "supercruise"),
                          ev("2026-12-14T08:01:01Z", "settlement", settlement="Alvarado Nutrition Site",
                             faction="The Dark Wheel"),
                          loot("2026-12-14T08:21:27Z", "Scrambler"),
                          loot("2026-12-14T08:22:19Z", "Titanium Plating"),
                          ev("2026-12-14T08:37:00Z", "supercruise")])
        heist = raids[0]
        self.assertEqual((heist["crimes"], heist["outcome"], heist["era"]), ([], "clean", "4.5"))
        self.assertEqual((heist["settlement"], heist["owner"]), ("Alvarado Nutrition Site", "The Dark Wheel"))
        self.assertEqual(heist["loot"]["items"], 2)
        card = next(c for c in crime_raids.faction_cards(raids, {"owed": {}}, {}) if c["faction"] == "The Dark Wheel")
        self.assertEqual((card["raids"], card["clean"]), (1, 1))

    def test_no_heists_before_45(self):
        raids, _ = build([], [loot("2025-06-01T10:00:00Z", "Graphene"), ev("2025-06-01T10:10:00Z", "supercruise")])
        self.assertEqual(raids, [])

    def test_loot_record_parse(self):
        rec = crime_events.context_record({"timestamp": "t", "event": "CollectItems", "Name": "rdx",
                                           "Type": "Component", "Count": 1, "Stolen": True}, SYS)
        self.assertEqual(rec["items"], [{"name": "RDX", "type": "Component", "count": 1}])
        self.assertIsNone(crime_events.context_record({"timestamp": "t", "event": "CollectItems",
                                                       "Name": "healthpack", "Stolen": False}, SYS))
        self.assertIsNone(crime_events.context_record({"timestamp": "t", "event": "BackpackChange",
                                                       "Added": [{"Name": "rdx", "Type": "Component"}]}, SYS))


class TestRaidBoundaries(unittest.TestCase):

    def test_same_settlement_nine_minutes_apart_is_two_raids(self):
        raids, _ = build(
            [crime("2026-12-13T05:03:53Z"), crime("2026-12-13T05:18:09Z")],
            [ev("2026-12-13T05:07:20Z", "supercruise"), confirm("2026-12-13T05:18:33Z", 25000)])
        self.assertEqual([r["outcome"] for r in raids], ["busted", "clean"])   # newest first

    def test_relanding_at_the_same_settlement_stays_one_raid(self):
        raids, _ = build(
            [crime("2026-12-13T04:09:38Z"), crime("2026-12-13T04:15:47Z", "onFoot_identityTheft", 0, 4000)],
            [ev("2026-12-13T04:03:32Z", "docked", station="Indongo Resolve", station_type="OnFootSettlement"),
             ev("2026-12-13T04:12:00Z", "docked", station="Indongo Resolve", station_type="OnFootSettlement")])
        self.assertEqual(len(raids), 1)

    def test_docking_somewhere_else_ends_the_raid(self):
        raids, _ = build(
            [crime("2026-12-13T04:09:38Z"), crime("2026-12-13T04:20:00Z")],
            [ev("2026-12-13T04:03:32Z", "docked", station="Indongo Resolve", station_type="OnFootSettlement"),
             ev("2026-12-13T04:15:00Z", "docked", station="Hunt Prospect", station_type="Ocellus")])
        self.assertEqual(len(raids), 2)
        self.assertEqual(raids[1]["exit"]["kind"], "docked")


class TestLegacy(unittest.TestCase):

    def test_pre_45_is_never_clean_and_a_hand_in_settles_it(self):
        [r], ledger = build([legacy("2026-12-05T15:47:49Z"), legacy("2026-12-05T16:15:44Z")],
                            [ev("2026-12-05T16:50:06Z", "supercruise"),
                             ev("2026-12-05T17:04:09Z", "resurrect", option="handin", cost=2000)])
        self.assertEqual((r["era"], r["outcome"]), ("legacy", "handed_in"))
        self.assertIsNone(r["settled"]["station"])
        self.assertEqual(ledger["owed"], {})   # pre-4.5 debt is never "owed"

    def test_old_raids_are_not_credited_to_a_later_hand_in(self):
        raids, _ = build([legacy("2026-10-01T10:00:00Z"), legacy("2026-12-05T15:47:49Z")],
                         [ev("2026-12-05T17:04:09Z", "resurrect", option="handin", cost=1000)])
        self.assertEqual([r["outcome"] for r in raids], ["handed_in", "legacy"])


class TestSmuggling(unittest.TestCase):

    def buy(self, ts, n, price, station):
        return {"timestamp": ts, "kind": "buy", "commodity": "Personal Weapons", "count": n,
                "unit_price": price, "total": n * price, "station": station, "system": SYS}

    def sell(self, ts, n, avg, black=True):
        return {"timestamp": ts, "kind": "sell", "commodity": "Personal Weapons", "count": n,
                "total": n * 36064, "avg_price_paid": avg, "illegal": black, "stolen": False,
                "black_market": black, "station": "Kolmogorov City", "system": "Kali"}

    def test_net_uses_the_price_paid_and_newest_lot_first(self):
        trades = [self.buy("2026-12-12T06:52:53Z", 1330, 3767, "Kapadia Exchange"),
                  self.buy("2026-12-12T07:27:05Z", 1330, 3766, "Naidu Base"),
                  self.sell("2026-12-13T01:39:57Z", 1330, 3766),
                  self.sell("2026-12-13T01:52:14Z", 1330, 3767)]
        runs = crime_raids.smuggling_runs(trades, [])
        self.assertEqual([r["bought_at"] for r in runs], [["Kapadia Exchange"], ["Naidu Base"]])
        self.assertEqual(runs[0]["net"], 1330 * 36064 - 1330 * 3767)
        self.assertEqual(runs[0]["scans"], 0)

    def test_cargo_scans_during_the_run_are_counted(self):
        trades = [self.buy("2026-12-12T06:52:53Z", 10, 3767, "Kapadia Exchange"),
                  self.sell("2026-12-13T01:39:57Z", 10, 3767)]
        scans = [ev("2026-12-12T08:00:00Z", "scanned", scan_type="Cargo"),
                 ev("2026-12-12T08:00:00Z", "scanned", scan_type="Crime"),
                 ev("2026-12-11T08:00:00Z", "scanned", scan_type="Cargo")]
        [run] = crime_raids.smuggling_runs(trades, scans)
        self.assertEqual(run["scans"], 1)

    def test_lots_older_than_a_month_are_not_this_run(self):
        trades = [self.buy("2026-09-19T05:49:43Z", 10, 819, "Tamara Elizabeth"),
                  self.sell("2026-12-13T01:20:55Z", 10, 874)]
        [run] = crime_raids.smuggling_runs(trades, [])
        self.assertEqual((run["bought_at"], run["scans"]), ([], None))

    def test_a_scan_counts_for_the_next_sale_only(self):
        # Seven loads bought in the morning, one scan at 10:07: only the
        # 10:10 sale was carrying cargo when it happened.
        buys = [{"timestamp": f"2026-12-14T0{h}:00:00Z", "kind": "buy", "commodity": "personalweapons",
                 "count": 1330, "station": "Giger Beacon"} for h in range(1, 8)]
        sells = [{"timestamp": ts, "kind": "sell", "commodity": "personalweapons", "count": 1330,
                  "total": 47965120, "avg_price_paid": 3869, "illegal": True, "black_market": True,
                  "station": "Kolmogorov City", "system": "Kali"}
                 for ts in ("2026-12-14T10:10:13Z", "2026-12-14T11:09:51Z", "2026-12-14T11:18:20Z")]
        runs = crime_raids.smuggling_runs(buys + sells, [ev("2026-12-14T10:07:17Z", "scanned", scan_type="Cargo")])
        self.assertEqual([r["scans"] for r in runs], [0, 0, 1])

    def test_legal_sales_are_not_smuggling_but_use_up_their_lots(self):
        trades = [self.buy("2026-12-12T06:00:00Z", 10, 3767, "A"),
                  self.sell("2026-12-12T07:00:00Z", 10, 3767, black=False),
                  self.buy("2026-12-12T08:00:00Z", 10, 3767, "B"),
                  self.sell("2026-12-12T09:00:00Z", 10, 3767)]
        [run] = crime_raids.smuggling_runs(trades, [])
        self.assertEqual(run["bought_at"], ["B"])


class TestFactionsAndDashboard(unittest.TestCase):

    def test_faction_history_keeps_changes_only(self):
        def snap(ts, inf, rep):
            return {"timestamp": ts, "system": SYS, "factions": [
                {"faction": ELYSIA, "influence": inf, "reputation": rep, "state": "None",
                 "active": [], "pending": [], "government": "Corporate"}]}
        h = crime_events.faction_history(
            [snap("2026-12-11T23:36:09Z", 0.16, 64.360001), snap("2026-12-12T06:25:37Z", 0.16, 64.360001),
             snap("2026-12-13T04:29:58Z", 0.161, 63.360001)], {ELYSIA})[ELYSIA]
        self.assertEqual([p["value"] for p in h["reputation"]], [64.36, 63.36])
        self.assertEqual(h["reputation"][0]["last_seen"], "2026-12-12T06:25:37Z")
        self.assertEqual([p["influence"] for p in h["systems"][SYS]], [16.0, 16.1])

    def test_dashboard_kpis(self):
        crimes = [crime("2026-12-13T04:09:38Z"),
                  crime("2026-12-13T05:03:28Z", bounty=3000)]
        context = [confirm("2026-12-13T04:16:04Z", 25000), ev("2026-12-13T04:17:30Z", "supercruise"),
                   ev("2026-12-13T04:33:20Z", "docked", station="Hunt Prospect", station_type="Ocellus"),
                   payoff("2026-12-13T04:33:52Z", 25000),
                   ev("2026-12-13T05:07:20Z", "supercruise")]
        d = crime_raids.dashboard(crimes, context, [], {})
        k = d["kpis"]
        self.assertEqual((k["escaped"], k["paid"], k["owed"]), (3000, 25000, 0))
        self.assertEqual((k["clean_raids"], k["busted_raids"], k["raids_45"]), (1, 1, 2))
        [place] = d["places"]
        self.assertEqual((place["place"], place["raids"], place["clean"], place["busted"]),
                         ("Openko Industries", 2, 1, 1))


class TestContextRecords(unittest.TestCase):

    def test_new_crime_events_parse(self):
        rec = crime_events.context_record({
            "timestamp": "2026-12-13T05:47:24Z", "event": "CrimeBountyPayoff", "WasGlobalPayoff": 1,
            "Jurisdictions": [{"Type": "Faction", "Name": ELYSIA, "CrimeTier": 2, "Bounty": 418000, "Fine": 20000}]}, SYS)
        self.assertEqual(rec["factions"], [{"faction": ELYSIA, "bounty": 418000, "fine": 20000}])
        rec = crime_events.context_record({
            "timestamp": "2026-12-13T04:16:04Z", "event": "CrimeConfirm",
            "Jurisdictions": [{"Name": ELYSIA, "ConfirmedBounty": 25000, "ConfirmedFine": 4000}]}, SYS)
        self.assertEqual(rec["factions"], [{"faction": ELYSIA, "bounty": 25000, "fine": 4000}])


if __name__ == "__main__":
    unittest.main()
