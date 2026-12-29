"""operations_scoring.py — session grouping over already-parsed records
(operations_events.py's site-visit log, wing_scoring.py's wing sessions,
combat_events.py's combat log). No journal I/O."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import operations_scoring


def site(ts, site_name="Hijacked Megaship", system="G 188-9"):
    return {"timestamp": ts, "kind": "site_drop", "system": system, "site": site_name}


def bounty(ts, total_reward=100000, system="G 188-9"):
    return {"timestamp": ts, "kind": "bounty", "system": system, "total_reward": total_reward}


def crime(ts, system="G 188-9"):
    return {"timestamp": ts, "kind": "crime", "system": system}


def wing_session(start, end, members=None, end_reason="left"):
    return {"start": start, "end": end, "members": members or ["Wingmate A"],
            "end_reason": end_reason}


class TestMercCoinsSummary(unittest.TestCase):

    def test_extracts_nested_block(self):
        statistics = {"Bank_Account": {
            "MercCoins_Current": 179, "MercCoins_Total_Earned": 0,
            "MercCoins_Total_Spent": 1190, "MercCoins_Spent_On_MercGear": 450,
            "MercCoins_Spent_On_Engineering": 740,
        }}
        s = operations_scoring.merccoins_summary(statistics)
        self.assertEqual(s["current"], 179)
        self.assertEqual(s["spent_on_gear"], 450)
        self.assertEqual(s["spent_on_engineering"], 740)

    def test_missing_statistics_returns_all_none(self):
        s = operations_scoring.merccoins_summary(None)
        self.assertIsNone(s["current"])
        self.assertIsNone(s["total_spent"])


class TestSquadSessions(unittest.TestCase):

    def test_wing_session_overlapping_a_site_visit_becomes_squad_session(self):
        wings = [wing_session("2026-08-30T20:00:00Z", "2026-08-30T20:45:00Z")]
        ops_log = [site("2026-08-30T20:05:00Z")]
        combat = [bounty("2026-08-30T20:10:00Z", 500000),
                  bounty("2026-08-30T20:20:00Z", 300000)]
        sess = operations_scoring.sessions(ops_log, wings, combat)
        self.assertEqual(len(sess), 1)
        s = sess[0]
        self.assertEqual(s["mode"], "squad")
        self.assertEqual(s["members"], ["Wingmate A"])
        self.assertEqual(s["bounty_total"], 800000)
        self.assertEqual(s["kills"], 2)
        self.assertEqual(s["duration_minutes"], 45.0)

    def test_wing_session_with_no_site_visit_produces_no_session(self):
        # An ordinary wing (e.g. a mining wing, or just flying together) with
        # no Operations site ever visited must not be mistaken for one.
        wings = [wing_session("2026-08-30T20:00:00Z", "2026-08-30T20:45:00Z")]
        sess = operations_scoring.sessions([], wings, [])
        self.assertEqual(sess, [])

    def test_short_wing_blip_dropped_by_min_duration(self):
        """The author: a join immediately followed by a leave — a bad connection or
        rejoin, not a real run."""
        wings = [wing_session("2026-08-30T20:00:00Z", "2026-08-30T20:00:20Z")]
        ops_log = [site("2026-08-30T20:00:05Z")]
        sess = operations_scoring.sessions(ops_log, wings, [])
        self.assertEqual(sess, [])

    def test_session_kept_even_with_zero_bounty_payout(self):
        """A failed or bugged run (the author: an unresettable breaker panel forcing
        a quit) is still a real session, just one that paid nothing."""
        wings = [wing_session("2026-08-30T20:00:00Z", "2026-08-30T20:05:00Z")]
        ops_log = [site("2026-08-30T20:01:00Z")]
        sess = operations_scoring.sessions(ops_log, wings, [])
        self.assertEqual(len(sess), 1)
        self.assertEqual(sess[0]["bounty_total"], 0)
        self.assertEqual(sess[0]["kills"], 0)

    def test_kills_outside_the_wing_window_not_attributed(self):
        wings = [wing_session("2026-08-30T20:00:00Z", "2026-08-30T20:30:00Z")]
        ops_log = [site("2026-08-30T20:05:00Z")]
        combat = [bounty("2026-08-30T20:10:00Z", 500000),
                  bounty("2026-08-30T21:00:00Z", 999999)]  # after the wing left
        sess = operations_scoring.sessions(ops_log, wings, combat)
        self.assertEqual(sess[0]["bounty_total"], 500000)
        self.assertEqual(sess[0]["kills"], 1)


class TestSoloSessions(unittest.TestCase):

    def test_solo_site_visit_with_trailing_kills_attributed(self):
        ops_log = [site("2026-09-02T04:30:00Z")]
        combat = [bounty("2026-09-02T04:33:44Z", 99717)]
        sess = operations_scoring.sessions(ops_log, [], combat)
        self.assertEqual(len(sess), 1)
        s = sess[0]
        self.assertEqual(s["mode"], "solo")
        self.assertEqual(s["bounty_total"], 99717)
        self.assertEqual(s["kills"], 1)

    def test_ship_build_testing_kill_far_from_any_site_not_attributed(self):
        """The author's own scenario: solo bounty-hunting to test a ship build, with
        no Operations site ever visited nearby. Must contribute nothing."""
        ops_log = [site("2026-09-02T04:30:00Z")]
        combat = [bounty("2026-09-02T04:33:00Z", 99717),   # inside the run
                  bounty("2026-09-03T10:00:00Z", 5000000)]  # unrelated, next day
        sess = operations_scoring.sessions(ops_log, [], combat)
        self.assertEqual(len(sess), 1)
        self.assertEqual(sess[0]["bounty_total"], 99717)

    def test_two_close_site_visits_merge_into_one_solo_session(self):
        ops_log = [site("2026-08-30T19:00:00Z", "Frontline Runner"),
                   site("2026-08-30T19:10:00Z", "Hijacked Megaship")]
        sess = operations_scoring.sessions(ops_log, [], [])
        self.assertEqual(len(sess), 1)
        self.assertEqual(sess[0]["sites"], ["Frontline Runner", "Hijacked Megaship"])

    def test_distant_site_visits_split_into_separate_solo_sessions(self):
        ops_log = [site("2026-08-30T19:00:00Z"), site("2026-08-30T23:00:00Z")]
        sess = operations_scoring.sessions(ops_log, [], [], gap_minutes=30)
        self.assertEqual(len(sess), 2)

    def test_kills_already_claimed_by_a_squad_session_not_double_counted(self):
        wings = [wing_session("2026-08-30T20:00:00Z", "2026-08-30T20:30:00Z")]
        ops_log = [site("2026-08-30T20:05:00Z")]
        combat = [bounty("2026-08-30T20:10:00Z", 500000)]
        sess = operations_scoring.sessions(ops_log, wings, combat)
        self.assertEqual(len(sess), 1)
        self.assertEqual(sess[0]["mode"], "squad")


class TestOperationTypes(unittest.TestCase):
    """Confirmed 2026-09-03 by the author actually playing them: Research Vessel is
    Biohazard Takedown, Compromised Cargo Depot is Terminal Prosecution.
    Unmapped sites (Hijacked Megaship, Frontline Runner, …) must not guess."""

    def test_research_vessel_maps_to_biohazard_takedown(self):
        ops_log = [site("2026-09-02T04:30:00Z", "Research Vessel")]
        sess = operations_scoring.sessions(ops_log, [], [])
        self.assertEqual(sess[0]["operation_types"], ["Biohazard Takedown"])

    def test_compromised_cargo_depot_maps_to_terminal_prosecution(self):
        ops_log = [site("2026-09-02T04:30:00Z", "Compromised Cargo Depot")]
        sess = operations_scoring.sessions(ops_log, [], [])
        self.assertEqual(sess[0]["operation_types"], ["Terminal Prosecution"])

    def test_hijacked_megaship_maps_to_tactical_takedown(self):
        # Confirmed by Frontier's own internal event key: "Operations_
        # CounterAttack_Megaship_name" localizes as "Hijacked Megaship".
        ops_log = [site("2026-09-02T04:30:00Z", "Hijacked Megaship")]
        sess = operations_scoring.sessions(ops_log, [], [])
        self.assertEqual(sess[0]["operation_types"], ["Tactical Takedown"])

    def test_cargo_vessel_maps_to_reclamation_point(self):
        # Confirmed by Frontier's own internal event key: "Operations_
        # Megaship_Massacre_Megaship_Reclaim_name" localizes as "Cargo
        # Vessel" — a distinct site from "Compromised Cargo Depot".
        ops_log = [site("2026-09-02T04:30:00Z", "Cargo Vessel")]
        sess = operations_scoring.sessions(ops_log, [], [])
        self.assertEqual(sess[0]["operation_types"], ["Reclamation Point"])

    def test_truly_unmapped_site_yields_no_guessed_type(self):
        ops_log = [site("2026-09-02T04:30:00Z", "Some Unmapped Future Site")]
        sess = operations_scoring.sessions(ops_log, [], [])
        self.assertEqual(sess[0]["operation_types"], [])

    def test_hub_only_visit_yields_no_type(self):
        ops_log = [site("2026-09-02T04:30:00Z", "Frontline Runner")]
        sess = operations_scoring.sessions(ops_log, [], [])
        self.assertEqual(sess[0]["operation_types"], [])

    def test_squad_session_also_gets_operation_types(self):
        wings = [wing_session("2026-08-30T20:00:00Z", "2026-08-30T20:30:00Z")]
        ops_log = [site("2026-08-30T20:05:00Z", "Research Vessel")]
        sess = operations_scoring.sessions(ops_log, wings, [])
        self.assertEqual(sess[0]["operation_types"], ["Biohazard Takedown"])


class TestTypeFromClues(unittest.TestCase):
    """Runs that only ever logged the Frontline Runner (shapes from the author's 23)."""
    HUB = site("2026-09-10T05:01:00Z", "Frontline Runner")

    def run_of(self, clues, kills=0, squad=True, hub=HUB):
        log = [hub] + [{"timestamp": f"2026-09-10T05:{10 + i}:00Z", "kind": k, "system": "Ovid", "site": s}
                       for i, (k, s) in enumerate(clues)]
        wings = [wing_session("2026-09-10T05:00:00Z", "2026-09-10T05:40:00Z")] if squad else []
        combat = [bounty("2026-09-10T05:15:00Z")] * kills
        [s] = operations_scoring.sessions(log, wings, combat)
        return s["operation_types"], (s["clue"] or {}).get("site")

    def test_site_on_the_scanner(self):
        self.assertEqual(self.run_of([("signal", "Frontline Runner"), ("signal", "Cargo Vessel")]),
                         (["Reclamation Point"], "Cargo Vessel"))
        self.assertEqual(self.run_of([("signal", "Derelict Megaship")])[0], ["Found Adrift"])

    def test_visited_site_beats_the_scanner(self):
        self.assertEqual(self.run_of([("signal", "Cargo Vessel"), ("site_drop", "Hijacked Megaship")]),
                         (["Tactical Takedown"], None))

    def test_rapid_response(self):
        self.assertEqual(self.run_of([("settlement", "Schmidt Mine"), ("rescue_dock", "Rescue Ship")]),
                         (["Rapid Response"], "Schmidt Mine"))
        self.assertEqual(self.run_of([("rescue_dock", "Rescue Ship")]), ([], None))

    def test_under_siege(self):
        clues = [("settlement", "Peralta's"), ("on_foot", None)]
        self.assertEqual(self.run_of(clues, kills=2), (["Under Siege"], "Peralta's"))
        self.assertEqual(self.run_of(clues), ([], None))                # never fought
        self.assertEqual(self.run_of(clues[:1], kills=2), ([], None))   # never got out
        self.assertEqual(self.run_of(clues, 2, squad=False), ([], None))

    def test_clues_alone_make_no_run(self):
        log = [{"timestamp": "2026-09-10T05:10:00Z", "kind": k, "system": "Ovid", "site": "X"}
               for k in ("signal", "settlement", "rescue_dock", "on_foot")]
        wings = [wing_session("2026-09-10T05:00:00Z", "2026-09-10T05:40:00Z")]
        self.assertEqual(operations_scoring.sessions(log, wings, []), [])
        self.assertEqual(operations_scoring.sessions(log, [], []), [])


def logged(start, end, name="Under Siege", **kw):
    return {"start": start, "end": end, "name": name, "credits": 0, "materials": [], "locker": [], "merits": 0, **kw}


class TestLoggedRuns(unittest.TestCase):
    A, B = "2026-09-10T05:00:00Z", "2026-09-10T05:30:00Z"

    def one(self, run, log=(), wings=(), combat=()):
        [s] = operations_scoring.sessions(list(log), list(wings), list(combat), runs=[run])
        return s

    def test_journal_name_beats_the_site(self):
        s = self.one(logged(self.A, self.B), [site("2026-09-10T05:05:00Z", "Cargo Vessel")])
        self.assertEqual((s["operation_types"], s["start"], s["end"]), (["Under Siege"], self.A, self.B))

    def test_unnamed_falls_back_to_the_site(self):
        s = self.one(logged(self.A, self.B, None), [site("2026-09-10T05:05:00Z", "Cargo Vessel")])
        self.assertEqual(s["operation_types"], ["Reclamation Point"])

    def test_settlement_shown_as_the_place(self):
        log = [{"timestamp": "2026-09-10T05:05:00Z", "kind": "settlement", "system": "Ovid", "site": "Peralta's"}]
        s = self.one(logged(self.A, self.B), log)
        self.assertEqual((s["clue"], s["systems"]), ({"site": "Peralta's", "why": None}, ["Ovid"]))

    def test_squad_from_inside_or_else_the_lobby(self):
        lobby = wing_session("2026-09-10T04:59:00Z", "2026-09-10T04:59:55Z", ["Lobby"])
        inside = wing_session("2026-09-10T05:00:05Z", self.B, ["Inside"])
        old = wing_session("2026-09-10T04:00:00Z", "2026-09-10T04:40:00Z", ["Old"])
        self.assertEqual(self.one(logged(self.A, self.B), wings=[old, lobby, inside])["members"], ["Inside"])
        self.assertEqual(self.one(logged(self.A, self.B), wings=[old, lobby])["members"], ["Lobby"])
        self.assertEqual(self.one(logged(self.A, self.B), wings=[old])["mode"], "solo")

    def test_paid_unpaid_unknown(self):
        paid = lambda **kw: self.one(logged(self.A, self.B, **kw))["reward"]["paid"]
        self.assertIs(paid(credits=1000), True)
        self.assertIs(paid(merits=5), True)
        self.assertIs(paid(materials=[{"name": "Zinc", "count": 1}]), True)
        self.assertIs(paid(), False)
        self.assertIsNone(paid(credits=None, materials=None, locker=None))

    def test_no_second_session_for_the_same_visits(self):
        wings = [wing_session("2026-09-10T04:59:00Z", self.B)]
        log = [site("2026-09-10T05:05:00Z"), site("2026-09-12T05:05:00Z")]
        out = operations_scoring.sessions(log, wings, [], runs=[logged(self.A, self.B)])
        self.assertEqual([s["start"] for s in out], ["2026-09-12T05:05:00Z", self.A])

    def test_blip_dropped_unless_it_paid(self):
        short = "2026-09-10T05:00:20Z"
        self.assertEqual(operations_scoring.sessions([], [], [], runs=[logged(self.A, short)]), [])
        self.assertEqual(len(operations_scoring.sessions([], [], [], runs=[logged(self.A, short, credits=5)])), 1)

    def test_summary_totals(self):
        out = operations_scoring.summary([], [], [], None, runs=[
            logged(self.A, self.B, credits=2000, merits=7), logged("2026-09-11T05:00:00Z", "2026-09-11T05:30:00Z")])
        self.assertEqual([out[k] for k in ("payout_total", "merits_total", "paid_sessions", "unpaid_sessions")],
                         [2000, 7, 1, 1])


class TestSummary(unittest.TestCase):

    def test_bundles_sessions_and_merccoins(self):
        ops_log = [site("2026-09-02T04:30:00Z")]
        combat = [bounty("2026-09-02T04:33:00Z", 99717)]
        statistics = {"MercCoins_Current": 179}
        out = operations_scoring.summary(ops_log, [], combat, statistics)
        self.assertEqual(out["session_count"], 1)
        self.assertEqual(out["solo_sessions"], 1)
        self.assertEqual(out["squad_sessions"], 0)
        self.assertEqual(out["bounty_total"], 99717)
        self.assertEqual(out["merccoins"]["current"], 179)

    def test_empty_everything(self):
        out = operations_scoring.summary([], [], [], None)
        self.assertEqual(out["sessions"], [])
        self.assertEqual(out["session_count"], 0)
        self.assertIsNone(out["merccoins"]["current"])


if __name__ == "__main__":
    unittest.main()
