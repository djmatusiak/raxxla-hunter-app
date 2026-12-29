"""mission_scoring.board() and the parser additions it relies on."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mission_events
import mission_scoring

NOW = "2026-12-17T03:00:00Z"


def acc(mid, ts, **kw):
    ev = {"event": "MissionAccepted", "timestamp": ts, "MissionID": mid, "Name": kw.pop("Name", "Mission_Courier"),
          "LocalisedName": f"Mission {mid}", "Faction": "Azimuth Biotech", "_system": "HIP 14480",
          "_station": "Donaldson's Pride", "Expiry": kw.pop("Expiry", "2026-12-17T08:00:00Z")}
    ev.update(kw)
    return ev


class TestParser(unittest.TestCase):

    def test_on_foot_salvage_is_not_mining(self):
        self.assertEqual(mission_events.category("Mission_OnFoot_Salvage_MB_name"), "on_foot")
        self.assertEqual(mission_events.category("Mission_Salvage"), "salvage")
        self.assertEqual(mission_events.category("Mission_Mining"), "mining")

    def test_only_the_newest_snapshot_is_kept(self):
        log = mission_events.parse_events([
            {"event": "Missions", "timestamp": "t1", "Active": [{"MissionID": 1}]},
            {"event": "Missions", "timestamp": "t2", "Active": [{"MissionID": 2}]},
        ])
        snaps = [r for r in log if r["kind"] == "snapshot"]
        self.assertEqual(len(snaps), 1)
        self.assertEqual(snaps[0]["active"], [2])

    def test_completion_rewards_are_kept(self):
        log = mission_events.parse_events([{
            "event": "MissionCompleted", "timestamp": "t", "MissionID": 5, "Name": "Mission_Courier_name",
            "Reward": 1000, "Donated": "0", "_station": "Hunt Prospect",
            "MaterialsReward": [{"Name": "x", "Name_Localised": "Weapon Schematic", "Count": 5}],
            "FactionEffects": [{"Faction": "A", "Influence": [{"Trend": "UpGood", "Influence": "++"}], "Reputation": "+"}],
        }])
        c = log[0]
        self.assertEqual(c["materials"], [{"name": "Weapon Schematic", "count": 5}])
        self.assertEqual(c["effects"][0]["influence"], "++")
        self.assertEqual(c["station"], "Hunt Prospect")


class TestBoard(unittest.TestCase):

    def board(self, events):
        return mission_scoring.board(mission_events.parse_events(events), NOW)

    def test_open_mission_points_at_its_destination(self):
        b = self.board([acc(1, "2026-12-17T01:00:00Z", DestinationSystem="Sol", DestinationStation="Abraham Lincoln", Reward=5000)])
        self.assertEqual(len(b["active"]), 1)
        a = b["active"][0]
        self.assertEqual(a["go"]["system"], "Sol")
        self.assertFalse(a["ready"])
        self.assertEqual(b["kpis"]["on_board"], 5000)

    def test_redirect_means_ready_to_hand_in_elsewhere(self):
        b = self.board([acc(1, "2026-12-17T01:00:00Z", DestinationSettlement="Rocha"),
                        {"event": "MissionRedirected", "timestamp": "2026-12-17T02:00:00Z", "MissionID": 1,
                         "NewDestinationSystem": "HIP 14480", "NewDestinationStation": "Donaldson's Pride"}])
        a = b["active"][0]
        self.assertTrue(a["ready"])
        self.assertEqual(a["go"]["station"], "Donaldson's Pride")
        self.assertEqual(b["kpis"]["ready"], 1)

    def test_no_destination_means_work_in_the_issuing_system(self):
        a = self.board([acc(1, "2026-12-17T01:00:00Z", Name="Mission_OnFoot_Salvage_MB")])["active"][0]
        self.assertTrue(a["local"])
        self.assertEqual(a["go"]["system"], "HIP 14480")

    def test_missing_from_newer_snapshot_is_lapsed(self):
        b = self.board([acc(1, "2026-12-16T01:00:00Z", Expiry="2026-12-16T05:00:00Z"),
                        {"event": "Missions", "timestamp": "2026-12-17T00:00:00Z", "Active": [], "Failed": [], "Complete": []}])
        self.assertEqual(b["active"], [])
        self.assertEqual(b["history"][0]["outcome"], "lapsed")
        self.assertEqual(b["kpis"]["lapsed"], 1)

    def test_taken_after_the_snapshot_stays_open(self):
        b = self.board([{"event": "Missions", "timestamp": "2026-12-17T00:00:00Z", "Active": []},
                        acc(1, "2026-12-17T01:00:00Z")])
        self.assertEqual(len(b["active"]), 1)

    def test_past_expiry_is_flagged_and_not_counted_on_the_board(self):
        b = self.board([acc(1, "2026-12-17T01:00:00Z", Expiry="2026-12-17T02:00:00Z", Reward=900)])
        self.assertTrue(b["active"][0]["expired"])
        self.assertEqual(b["kpis"]["on_board"], 0)

    def test_history_records_payout_and_hand_in_place(self):
        b = self.board([acc(1, "2026-12-17T01:00:00Z", Reward=900),
                        {"event": "MissionCompleted", "timestamp": "2026-12-17T02:00:00Z", "MissionID": 1,
                         "Name": "Mission_Courier_name", "Reward": 800, "_system": "Sol", "_station": "Abraham Lincoln"}])
        h = b["history"][0]
        self.assertEqual((h["outcome"], h["paid"], h["reward"]), ("completed", 800, 900))
        self.assertEqual(h["turned_in"]["station"], "Abraham Lincoln")
        self.assertEqual(b["kpis"]["earned"], 800)

    def test_failure_has_no_hand_in_place(self):
        b = self.board([acc(1, "2026-12-17T01:00:00Z"),
                        {"event": "MissionFailed", "timestamp": "2026-12-17T02:00:00Z", "MissionID": 1,
                         "Name": "Mission_Courier_name", "_station": "Some Carrier"}])
        self.assertIsNone(b["history"][0]["turned_in"])


def massacre(mid, ts, issuer, need, name="Mission_Massacre", target="Jet Clan", **kw):
    return acc(mid, ts, Name=name, Faction=issuer, TargetFaction=target, KillCount=need, Reward=1000, **kw)


def bounty(ts, victim="Jet Clan"):
    return {"event": "Bounty", "timestamp": ts, "VictimFaction": victim}


class TestMassacreProgress(unittest.TestCase):

    def kills(self, events):
        b = mission_scoring.board(mission_events.parse_events(events), NOW)
        return {c["mission_id"]: c.get("kills") for c in b["active"]}, b

    def test_each_kill_counts_for_the_oldest_mission_per_issuer(self):
        ev = [massacre(1, "2026-12-17T01:00:00Z", "A", 2), massacre(2, "2026-12-17T01:00:01Z", "A", 3),
              massacre(3, "2026-12-17T01:00:02Z", "B", 4)]
        ev += [bounty(f"2026-12-17T01:1{i}:00Z") for i in range(3)]
        ev.append({"event": "MissionRedirected", "timestamp": "2026-12-17T01:11:00Z", "MissionID": 1})
        k, b = self.kills(sorted(ev, key=lambda e: (e["timestamp"], e["event"] != "Bounty")))
        self.assertEqual(k[1]["counted"], 2)          # done at its 2nd kill
        self.assertEqual(k[2]["counted"], 1)          # A's 3rd kill moved on to mission 2
        self.assertEqual(k[3]["counted"], 3)          # B is credited in parallel
        stack = b["massacre_stacks"][0]
        self.assertEqual(stack["kills_left"], 2)      # max(A: 3-1, B: 4-3), not the sum

    def test_other_factions_kills_dont_count(self):
        k, _ = self.kills([massacre(1, "2026-12-17T01:00:00Z", "A", 5), bounty("2026-12-17T01:10:00Z", "Someone Else")])
        self.assertEqual(k[1]["counted"], 0)

    def test_civil_war_massacres_count_kill_bonds_not_bounties(self):
        k, _ = self.kills([massacre(1, "2026-12-17T01:00:00Z", "A", 5, name="Mission_Massacre_Conflict_CivilWar"),
                           bounty("2026-12-17T01:10:00Z"),
                           {"event": "FactionKillBond", "timestamp": "2026-12-17T01:11:00Z", "VictimFaction": "Jet Clan"}])
        self.assertEqual(k[1]["counted"], 1)

    def test_on_foot_massacre_is_a_pool_of_murders(self):
        murder = {"event": "CommitCrime", "timestamp": "2026-12-17T01:10:00Z", "CrimeType": "onFoot_murder",
                  "Jurisdictions": [{"Name": "Jet Clan"}]}
        k, b = self.kills([massacre(1, "2026-12-17T01:00:00Z", "A", 6, name="Mission_OnFoot_MassacreIllegal_MB"),
                           massacre(2, "2026-12-17T01:00:01Z", "A", 9, name="Mission_OnFoot_MassacreIllegal_MB"),
                           murder])
        self.assertEqual((k[1]["mode"], k[1]["counted"]), ("pool", 1))
        self.assertEqual(k[2]["counted"], 1)          # every mission sees the whole pool
        self.assertEqual(b["massacre_stacks"][0]["untracked"], 2)

    def test_spec_ops_isnt_counted(self):
        k, _ = self.kills([massacre(1, "2026-12-17T01:00:00Z", "A", 30, name="Mission_Massacre_Illegal_BLOPS"),
                           bounty("2026-12-17T01:10:00Z")])
        self.assertIsNone(k[1]["mode"])


def collect(mid, ts, n, commodity="Silver", wing=False, name="Mission_Collect_Industrial", **kw):
    return acc(mid, ts, Name=name, Commodity=f"${commodity}_Name;", Commodity_Localised=commodity,
               Count=n, Wing=wing, DestinationSystem="Synuefai HR-T d4-7", DestinationStation="Hunt Prospect", **kw)


def depot(mid, ts, delivered, total, collected=0):
    return {"event": "CargoDepot", "timestamp": ts, "MissionID": mid, "UpdateType": "Deliver",
            "ItemsCollected": collected, "ItemsDelivered": delivered, "TotalItemsToDeliver": total}


class TestCargoProgress(unittest.TestCase):

    def board(self, events, hold=None):
        return {c["mission_id"]: c for c in
                mission_scoring.board(mission_events.parse_events(events), NOW, hold)["active"]}

    def test_wing_hand_ins_count_as_delivered(self):
        b = self.board([collect(1, "2026-12-17T01:00:00Z", 3152, "Lepidolite", wing=True, name="Mission_Mining_Expansion"),
                        depot(1, "2026-12-17T01:10:00Z", 490, 3152),
                        depot(1, "2026-12-17T01:20:00Z", 1820, 3152)],
                       {"ship": {"lepidolite": 1000}})
        g = b[1]["cargo"]
        self.assertEqual((g["mode"], g["delivered"], g["aboard"], g["need"]), ("collect", 1820, 1000, 3152))
        self.assertFalse(g["enough"])

    def test_hold_is_shared_out_soonest_expiry_first(self):
        b = self.board([collect(1, "2026-12-17T01:00:00Z", 45, "Superconductors", Expiry="2026-12-18T00:00:00Z"),
                        collect(2, "2026-12-17T01:01:00Z", 45, "Superconductors", Expiry="2026-12-17T09:00:00Z")],
                       {"ship": {"superconductors": 60}})
        self.assertEqual(b[2]["cargo"]["aboard"], 45)
        self.assertTrue(b[2]["cargo"]["enough"])
        self.assertEqual(b[1]["cargo"]["aboard"], 15)
        self.assertFalse(b[1]["cargo"]["enough"])

    def test_matches_internal_name_not_display_name(self):
        b = self.board([acc(1, "2026-12-17T01:00:00Z", Name="Mission_Collect", Commodity="$LowTemperatureDiamond_Name;",
                            Commodity_Localised="Low Temperature Diamonds", Count=10)],
                       {"ship": {"lowtemperaturediamond": 4}})
        self.assertEqual(b[1]["cargo"]["aboard"], 4)

    def test_delivery_counts_its_own_tagged_cargo(self):
        b = self.board([acc(1, "2026-12-17T01:00:00Z", Name="Mission_Delivery", Commodity="$Gold_Name;", Count=20)],
                       {"ship": {"gold": 20}, "mission_cargo": {1: 20}})
        self.assertEqual(b[1]["cargo"]["mode"], "delivery")
        self.assertEqual(b[1]["cargo"]["aboard"], 20)

    def test_without_a_hold_record_it_says_unknown(self):
        b = self.board([collect(1, "2026-12-17T01:00:00Z", 45)])
        self.assertFalse(b[1]["cargo"]["known"])
        self.assertEqual(b[1]["cargo"]["aboard"], 0)

    def test_on_foot_fetches_and_couriers_get_no_cargo_bar(self):
        b = self.board([acc(1, "2026-12-17T01:00:00Z", Name="Mission_OnFoot_Collect_MB", Commodity="$ShipSchematic_Name;", Count=1),
                        acc(2, "2026-12-17T01:00:00Z", Name="Mission_Courier")], {"ship": {}})
        self.assertNotIn("cargo", b[1])
        self.assertNotIn("cargo", b[2])
        self.assertNotIn("_raw", b[1])


def evac(mid, ts, n=99, dest="HIP 74092", **kw):
    return acc(mid, ts, Name="Mission_PassengerBulk_Evacuation", PassengerCount=n, PassengerType="Tourist",
               PassengerVIPs=False, PassengerWanted=False, DestinationSystem=dest, DestinationStation="Ratfill Mines", **kw)


POS = {"HIP 14480": (0, 0, 0), "Midway": (30, 40, 0), "HIP 74092": (60, 80, 0)}


class TestTripProgress(unittest.TestCase):

    def card(self, events, here):
        b = mission_scoring.board(mission_events.parse_events(events), NOW, None,
                                  {"system": here, "locate": POS.get})
        return b["active"][0]

    def test_distance_covered_toward_the_destination(self):
        t = self.card([evac(1, "2026-12-17T01:00:00Z")], "Midway")["trip"]
        self.assertEqual((t["passengers"], t["total_ly"], t["covered_ly"], t["left_ly"]), (99, 100.0, 50.0, 50.0))
        self.assertFalse(t["arrived"])

    def test_in_the_destination_system_is_arrived(self):
        t = self.card([evac(1, "2026-12-17T01:00:00Z")], "hip 74092")["trip"]
        self.assertTrue(t["arrived"])
        self.assertEqual(t["left_ly"], 0.0)

    def test_unvisited_destination_gives_only_distance_from_start(self):
        t = self.card([evac(1, "2026-12-17T01:00:00Z", dest="Nowhere")], "Midway")["trip"]
        self.assertIsNone(t["total_ly"])
        self.assertEqual(t["from_start_ly"], 50.0)

    def test_only_passenger_missions_get_a_trip(self):
        c = self.card([acc(1, "2026-12-17T01:00:00Z")], "Midway")
        self.assertNotIn("trip", c)


if __name__ == "__main__":
    unittest.main()
