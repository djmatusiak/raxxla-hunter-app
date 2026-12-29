"""combat_sessions.py — engagements built from the merged combat log, the
bounty-voucher ledger, the rail aggregates, the parser enrichment that
places each kill, and /api/combat/sessions."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import combat_sessions as cs
import parser as journal_parser
from tests.support import fixture_model, isolated_app

HAZ = {"site": "Resource Extraction Site [Hazardous]", "site_type": "$MULTIPLAYER_SCENARIO79_TITLE;"}
NAV = {"site": "Nav Beacon", "site_type": "$MULTIPLAYER_SCENARIO42_TITLE;"}
MT = {"site": "Target", "site_type": "$USS_Type_MissionTarget;"}


def bounty(ts, cr=1000, system="HIP 17468", faction="Azimuth Biotech", **kw):
    return {"kind": "bounty", "timestamp": ts, "system": system, "total_reward": cr, "target": "vulture",
            "on_foot": False, "rewards": [{"faction": faction, "reward": cr}], "ship": "Python Mk II", **kw}


def bond(ts, cr=50000, system="Tsetiaci", **kw):
    return {"kind": "combat_bond", "timestamp": ts, "system": system, "reward": cr,
            "awarding_faction": "Elysia", "victim_faction": "The Dark Wheel", "ship": "Corsair", **kw}


def died(ts, system="HIP 17468", on_foot=False):
    return {"kind": "died", "timestamp": ts, "system": system, "ship": "Python Mk II", "killer": None, "on_foot": on_foot}


def t(m):  # minutes after 10:00
    return f"2026-12-01T{10 + m // 60:02d}:{m % 60:02d}:00Z"


class TestSessions(unittest.TestCase):

    def test_same_place_within_gap_is_one_session_from_the_drop(self):
        since = {"site_since": t(0), **HAZ}
        out = cs.build_sessions([bounty(t(5), **since), bounty(t(20), **since), bounty(t(45), **since)])
        [s] = out["sessions"]
        self.assertEqual(s["kills"], 3)
        self.assertEqual(s["start"], t(0))          # the drop, not the first kill
        self.assertEqual(s["duration_s"], 45 * 60)
        self.assertEqual(s["cr_per_h"], 4000)
        self.assertEqual(s["kind"], "hunt")
        self.assertEqual(s["place_type"], "Resource Extraction Site [Hazardous]")

    def test_gap_and_place_change_split(self):
        out = cs.build_sessions([bounty(t(0), **HAZ), bounty(t(40), **HAZ), bounty(t(45), **NAV)])
        self.assertEqual([s["place"] for s in out["sessions"]],
                         ["Nav Beacon", "Resource Extraction Site [Hazardous]", "Resource Extraction Site [Hazardous]"])

    def test_one_drop_opens_only_one_session(self):
        since = {"site_since": t(0), **HAZ}
        # a 31-minute lull splits, and the second half must not start at the drop
        out = cs.build_sessions([bounty(t(1), **since), bounty(t(25), **since), bounty(t(56), **since)])
        later, first = out["sessions"]
        self.assertEqual(first["start"], t(0))
        self.assertEqual(later["start"], t(56))
        self.assertIsNone(later["cr_per_h"])

    def test_roaming_mission_targets_merge_in_one_system(self):
        out = cs.build_sessions([bounty(t(0), **MT), bounty(t(5)), bounty(t(9), **MT)])
        [s] = out["sessions"]
        self.assertEqual(s["place"], "Mission target")
        self.assertEqual(len(s["places"]), 2)

    def test_other_system_is_another_session(self):
        out = cs.build_sessions([bounty(t(0)), bounty(t(5), system="HIP 17465")])
        self.assertEqual(len(out["sessions"]), 2)

    def test_no_rate_under_ten_minutes(self):
        [s] = cs.build_sessions([bounty(t(0)), bounty(t(5))])["sessions"]
        self.assertIsNone(s["cr_per_h"])

    def test_death_attaches_or_stands_alone(self):
        out = cs.build_sessions([bounty(t(0)), died(t(20)), died(t(200)), died(t(21), system="Sol")])
        [s] = [x for x in out["sessions"] if x["kind"] != "death"]
        self.assertEqual(s["deaths"], 1)
        self.assertEqual(sum(1 for x in out["sessions"] if x["kind"] == "death"), 2)

    def test_interdiction_attaches_before_the_fight_else_rail(self):
        pulled = {"kind": "interdicted", "timestamp": t(0), "system": "HIP 17468", "submitted": True}
        road = {"kind": "interdicted", "timestamp": t(300), "system": "HIP 17468", "submitted": True}
        out = cs.build_sessions([pulled, road, bounty(t(10))])
        self.assertEqual(out["sessions"][0]["interdicted"], 1)
        self.assertEqual(out["lone_interdictions"], [road])

    def test_kinds(self):
        self.assertEqual(cs.kill_kind(bond(t(0), site_type="$Warzone_PointRace_High")), "cz")
        self.assertEqual(cs.kill_kind(bond(t(0), settlement="Fry Territories")), "ground")
        self.assertEqual(cs.kill_kind(bond(t(0), on_foot_state=True)), "ground")
        self.assertEqual(cs.kill_kind(bond(t(0), victim_faction="$faction_Thargoid;")), "ax")
        self.assertEqual(cs.kill_kind(bounty(t(0), site_type="$Operations_Depot:#index=1;")), "ops")
        self.assertEqual(cs.kill_kind(bounty(t(0), on_foot=True)), "ground")
        self.assertEqual(cs.kill_kind(bounty(t(0))), "hunt")

    def test_on_foot_kills_dont_credit_a_ship(self):
        [s] = cs.build_sessions([bounty(t(0), on_foot=True, settlement="Arias"),
                                 bounty(t(1), on_foot=True, settlement="Arias")])["sessions"]
        self.assertIsNone(s["ship"])
        self.assertEqual(s["foot_kills"], 2)

    def test_crimes_are_ignored(self):
        out = cs.summary([{"kind": "crime", "timestamp": t(0), "system": "X"}], [])
        self.assertEqual(out["sessions"], [])


def zone(a, b, kills=2, logged=100000, turned_in=None, **kw):
    return {"ground": True, "start": t(a), "end": t(b), "settlement": "Ledesma", "intensity": "High",
            "kills": kills, "bond_total": logged, "turned_in": turned_in, "side": "Elysia", **kw}


class TestFootZones(unittest.TestCase):
    LOG = [bond(t(5), settlement="Ledesma"), bond(t(15), settlement="Ledesma")]

    def build(self, log, zones):
        return cs.build_sessions(log, zones=zones)["sessions"]

    def test_worth_what_was_turned_in(self):
        [s] = self.build(self.LOG, [zone(3, 16, turned_in=600000)])
        self.assertEqual((s["kind"], s["foot_cz"], s["intensity"]), ("ground", True, "High"))
        self.assertEqual(s["place_type"], "On-foot Conflict Zone [High Intensity]")
        self.assertEqual((s["total_cr"], s["bond_logged_cr"], s["turned_in_cr"]), (600000, 100000, 600000))
        self.assertEqual(s["factions_paid"], [{"faction": "Elysia", "cr": 600000}])
        self.assertEqual((s["start"], s["cr_per_h"], s["enemy"]), (t(3), 3000000, "The Dark Wheel"))

    def test_not_turned_in_yet(self):
        [s] = self.build(self.LOG, [zone(3, 16)])
        self.assertEqual((s["total_cr"], s["turned_in_cr"]), (100000, None))

    def test_still_in_the_zone(self):
        [s] = self.build(self.LOG, [{**zone(3, 16), "end": None}])
        self.assertEqual(s["intensity"], "High")

    def test_two_zones_at_one_settlement(self):
        log = self.LOG + [bond(t(25), settlement="Ledesma")]
        out = self.build(log, [zone(3, 16, turned_in=600000), zone(20, 30, 1, 50000, 200000)])
        self.assertEqual([s["total_cr"] for s in out], [200000, 600000])

    def test_payout_needs_every_kill_of_the_zone(self):
        [s] = self.build(self.LOG, [zone(3, 16, kills=3, turned_in=600000)])
        self.assertEqual(s["total_cr"], 100000)

    def test_settlement_named_by_the_zone(self):
        [s] = self.build([bond(t(5), on_foot_state=True)], [zone(3, 16, 1, 50000)])
        self.assertEqual(s["place"], "Ledesma")

    def test_ground_bonds_without_a_zone(self):
        [s] = self.build(self.LOG, [])
        self.assertEqual((s["foot_cz"], s["place_type"], s["intensity"]), (True, "On-foot Conflict Zone", None))

    def test_space_zone_untouched(self):
        [s] = self.build([bond(t(5), site_type="$Warzone_PointRace_High", site="Conflict Zone [High Intensity]")],
                         [{**zone(3, 16), "ground": False}])
        self.assertEqual((s["kind"], s["foot_cz"]), ("cz", False))

    def test_kpis_count_the_payout(self):
        self.assertEqual(cs.summary(self.LOG, [], [zone(3, 16, turned_in=600000)])["kpis"]["bond_cr"], 600000)


def op_run(a, b, *types, sites=("Frontline Runner", "Hijacked Megaship"), clue=None):
    return {"start": t(a), "end": t(b), "operation_types": list(types), "sites": list(sites), "clue": clue}


class TestOperationFights(unittest.TestCase):

    def build(self, log, runs, zones=None):
        return cs.build_sessions(log, zones=zones, runs=runs)["sessions"]

    def test_hunt_inside_a_run(self):
        run = op_run(0, 30, "Under Siege", clue={"site": "Peralta's", "why": ""})
        [s] = self.build([bounty(t(5)), bounty(t(6))], [run])
        self.assertEqual((s["kind"], s["place"], s["place_type"]), ("ops", "Peralta's", "Under Siege"))
        self.assertEqual(s["operation"], {"types": ["Under Siege"], "start": t(0)})

    def test_on_foot_stays_on_foot(self):
        [s] = self.build([bounty(t(5), on_foot=True)], [op_run(0, 30, "Tactical Takedown")])
        self.assertEqual((s["kind"], s["place"], s["place_type"]), ("ground", "Hijacked Megaship", "Tactical Takedown"))

    def test_run_edges_split_the_hunt(self):
        out = self.build([bounty(t(1)), bounty(t(5)), bounty(t(9))], [op_run(3, 7, "Tactical Takedown")])
        self.assertEqual([s["kind"] for s in out], ["hunt", "ops", "hunt"])
        self.assertIsNone(out[0]["operation"])

    def test_unconfirmed_run_keeps_the_kills_own_place(self):
        [s] = self.build([bounty(t(5), **HAZ)], [op_run(0, 30, sites=("Frontline Runner",))])
        self.assertEqual((s["kind"], s["place_type"]), ("ops", HAZ["site"]))

    def test_zones_and_thargoids_are_never_operations(self):
        runs = [op_run(0, 30, "Tactical Takedown")]
        for kill in (bond(t(5), site_type="$Warzone_PointRace_High"), bond(t(5), victim_faction="$faction_Thargoid;"),
                     bond(t(5), settlement="Ledesma")):
            self.assertIsNone(self.build([kill], runs)[0]["operation"])
        [s] = self.build(TestFootZones.LOG, runs, [zone(3, 16)])
        self.assertTrue(s["foot_cz"])
        self.assertIsNone(s["operation"])


class TestLedger(unittest.TestCase):

    def test_cash_in_by_faction_and_broker_gross_up(self):
        log = [bounty(t(0), 1000, faction="A"), bounty(t(1), 400, faction="B")]
        v = [{"timestamp": t(5), "type": "bounty", "amount": 750, "broker_pct": 25,
              "factions": [{"faction": "A", "amount": 750}]}]
        self.assertEqual(cs.bounty_ledger(log, v), {"cashed": 1000, "unclaimed": 400, "lost_at_death": 0})

    def test_overpay_on_one_faction_does_not_hide_another(self):
        log = [bounty(t(0), 1000, faction="A"), bounty(t(1), 400, faction="B")]
        v = [{"timestamp": t(5), "type": "bounty", "amount": 1500, "factions": [{"faction": "A", "amount": 1500}]}]
        self.assertEqual(cs.bounty_ledger(log, v)["unclaimed"], 400)

    def test_ship_death_loses_vouchers_on_foot_death_does_not(self):
        log = [bounty(t(0), 1000), died(t(5), on_foot=True), bounty(t(6), 500), died(t(7))]
        self.assertEqual(cs.bounty_ledger(log, []), {"cashed": 0, "unclaimed": 0, "lost_at_death": 1500})

    def test_unnamed_cash_in_takes_pilots_federation_pile_first(self):
        log = [bounty(t(0), 1000, faction="$faction_PilotsFederation;"), bounty(t(1), 300, faction="A")]
        v = [{"timestamp": t(5), "type": "bounty", "amount": 1000, "factions": [{"faction": "", "amount": 1000}]}]
        self.assertEqual(cs.bounty_ledger(log, v)["unclaimed"], 300)

    def test_bonds_not_in_the_ledger(self):
        v = [{"timestamp": t(5), "type": "combatbond", "amount": 9999, "factions": []}]
        self.assertEqual(cs.bounty_ledger([bond(t(0))], v), {"cashed": 0, "unclaimed": 0, "lost_at_death": 0})


class TestAggregates(unittest.TestCase):

    def test_places_ranked_by_rate_vague_places_unranked(self):
        log = ([bounty(t(m), 1000, **HAZ) for m in range(0, 30, 5)] +
               [bounty(t(100 + m), 5000, system="Sol") for m in range(0, 30, 5)] +
               [bounty(t(200 + m), 100, system="Lave", **NAV) for m in range(0, 30, 5)])
        out = cs.summary(log, [])
        types = [p["place_type"] for p in out["places"]]
        self.assertEqual(types[:2], ["Resource Extraction Site [Hazardous]", "Nav Beacon"])
        self.assertEqual(types[-1], "In space")
        self.assertIsNone(out["places"][-1]["cr_per_h"])

    def test_pilots_federation_label_and_kpis(self):
        out = cs.summary([bounty(t(0), 1000, faction="$faction_PilotsFederation;"), died(t(3))], [])
        self.assertEqual(out["factions"][0]["faction"], "Pilots' Federation")
        k = out["kpis"]
        self.assertEqual((k["kills"], k["deaths"], k["kd"], k["bounty_cr"]), (1, 1, 1.0, 1000))
        self.assertEqual(out["ships"][0]["deaths"], 1)


class TestParserPlacesKills(unittest.TestCase):

    def test_bounty_carries_site_ship_and_on_foot_state(self):
        lines = [
            {"timestamp": "2026-12-01T10:00:00Z", "event": "Fileheader", "gameversion": "4.0"},
            {"timestamp": "2026-12-01T10:00:01Z", "event": "FSDJump", "StarSystem": "HIP 17468",
             "SystemAddress": 1, "StarPos": [0.0, 0.0, 0.0], "JumpDist": 8.5},
            {"timestamp": "2026-12-01T10:00:02Z", "event": "Loadout", "Ship": "python_nx", "ShipID": 7,
             "ShipName": "Kite", "Modules": []},
            {"timestamp": "2026-12-01T10:01:00Z", "event": "SupercruiseDestinationDrop",
             "Type": "$MULTIPLAYER_SCENARIO79_TITLE;", "Type_Localised": "Resource Extraction Site [Hazardous]", "Threat": 3},
            {"timestamp": "2026-12-01T10:05:00Z", "event": "Bounty", "Target": "vulture", "TotalReward": 9000,
             "Rewards": [{"Faction": "Azimuth Biotech", "Reward": 9000}], "VictimFaction": "Pirates"},
            {"timestamp": "2026-12-01T10:30:00Z", "event": "SupercruiseEntry", "StarSystem": "HIP 17468"},
            {"timestamp": "2026-12-01T10:40:00Z", "event": "Disembark", "OnPlanet": False, "SRV": False},
            {"timestamp": "2026-12-01T10:41:00Z", "event": "FactionKillBond", "Reward": 5000,
             "AwardingFaction": "Elysia", "VictimFaction": "Dark Wheel"},
            {"timestamp": "2026-12-01T10:50:00Z", "event": "RedeemVoucher", "Type": "bounty", "Amount": 6750,
             "BrokerPercentage": 25.0, "Factions": [{"Faction": "", "Amount": 6750}]},
        ]
        saved = journal_parser.JOURNAL_DIR
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Journal.2026-12-01T100000.01.log").write_text(
                "\n".join(json.dumps(e) for e in lines) + "\n")
            journal_parser.JOURNAL_DIR = Path(tmp)
            try:
                model = journal_parser.parse_all()
            finally:
                journal_parser.JOURNAL_DIR = saved
        [b] = [r for r in model["combat_log"] if r["kind"] == "bounty"]
        self.assertEqual(b["site"], "Resource Extraction Site [Hazardous]")
        self.assertEqual(b["site_since"], "2026-12-01T10:01:00Z")
        self.assertEqual(b["ship"], journal_parser.ship_display_name("python_nx"))
        self.assertEqual(b["ship_name"], "Kite")
        self.assertFalse(b["on_foot_state"])
        [k] = [r for r in model["combat_log"] if r["kind"] == "combat_bond"]
        self.assertIsNone(k["site"])                 # left the site
        self.assertTrue(k["on_foot_state"])
        self.assertIsNone(k["ship"])                 # parked, not flown
        [v] = [r for r in model["voucher_log"] if r["type"] == "bounty"]
        self.assertEqual(v["broker_pct"], 25.0)
        self.assertEqual(v["factions"], [{"faction": "", "amount": 6750}])


class TestShipNames(unittest.TestCase):

    def test_anaconda_mk_ii_either_case(self):
        self.assertEqual(journal_parser.ship_display_name("anacondamkii"), "Anaconda Mk II")
        self.assertEqual(journal_parser.ship_display_name("AnacondaMkII"), "Anaconda Mk II")


class TestRoute(unittest.TestCase):

    def test_sessions_route(self):
        model = fixture_model()
        model["combat_log"] = [bounty(t(0), 5000, **HAZ), bounty(t(15), 5000, **HAZ)]
        model["death_records"] = [{"timestamp": t(20), "system": "HIP 17468", "ship": "Python Mk II",
                                   "killer": None, "on_foot": False}]
        model["voucher_log"] = []
        with isolated_app(model) as (client, _tmp):
            body = client.get("/api/combat/sessions").get_json()
        self.assertEqual(len(body["sessions"]), 1)
        self.assertEqual(body["sessions"][0]["deaths"], 1)
        self.assertEqual(body["kpis"]["bounty_lost_at_death"], 10000)
        self.assertIn("cqc", body)
        self.assertIn("places", body)


if __name__ == "__main__":
    unittest.main()
