"""First-discovery credit must survive re-flying.

`WasDiscovered` reports whether a body's data has been **sold to Universal
Cartographics** — and it flips to true once *anyone* sells, including you. So
re-scanning a system you personally discovered and sold reports "already
discovered". Any code that recomputes the verdict from a later scan therefore
erases your own credit, precisely when you fly back to recover lost journals.

Both the system-level verdict and the per-body flags must lock to the earliest
value ever seen.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import parser as parser_mod


def _events(*evs):
    """Feed synthetic journal events through parse_all with no disk access."""
    saved = (parser_mod.journal_files, parser_mod.iter_events,
             parser_mod.merge_visited_cache)
    parser_mod.journal_files = lambda: []
    parser_mod.iter_events = lambda paths: [("Journal.test.log", e) for e in evs]
    parser_mod.merge_visited_cache = lambda systems: 0
    try:
        return parser_mod.parse_all()
    finally:
        (parser_mod.journal_files, parser_mod.iter_events,
         parser_mod.merge_visited_cache) = saved


def jump(system="Test Sys", ts="2026-01-01T00:00:00Z"):
    return {"timestamp": ts, "event": "FSDJump", "StarSystem": system,
            "SystemAddress": 1234567890, "StarPos": [1.0, 2.0, 3.0]}


def star_scan(system="Test Sys", was_discovered=False, ts="2026-01-01T00:01:00Z"):
    """A main-star Scan — DistanceFromArrivalLS 0 is what marks the arrival star."""
    return {"timestamp": ts, "event": "Scan", "StarSystem": system,
            "SystemAddress": 1234567890, "BodyName": f"{system} A", "BodyID": 0,
            "StarType": "G", "DistanceFromArrivalLS": 0,
            "WasDiscovered": was_discovered, "WasMapped": False,
            "ScanType": "Detailed"}


class TestSystemLevelVerdict(unittest.TestCase):

    def test_virgin_system_credits_you(self):
        d = _events(jump(), star_scan(was_discovered=False))
        self.assertIs(d["systems"]["Test Sys"]["first_discovery"], True)

    def test_already_discovered_system_does_not(self):
        d = _events(jump(), star_scan(was_discovered=True))
        self.assertIs(d["systems"]["Test Sys"]["first_discovery"], False)

    def test_no_scan_leaves_verdict_unknown(self):
        """None is a real answer — 'we have no evidence', not 'not yours'."""
        d = _events(jump())
        self.assertIsNone(d["systems"]["Test Sys"]["first_discovery"])

    def test_refly_after_selling_does_not_erase_credit(self):
        """THE regression this file exists for.

        Scan a virgin system, sell the data, fly back years later: the new scan
        reports WasDiscovered=true because *you* sold it. The verdict must not
        flip to False.
        """
        d = _events(
            jump(),
            star_scan(was_discovered=False, ts="2023-05-01T00:01:00Z"),
            # …sold to UC…  then a recovery re-fly:
            jump(ts="2026-07-19T00:00:00Z"),
            star_scan(was_discovered=True, ts="2026-07-19T00:01:00Z"),
        )
        self.assertIs(d["systems"]["Test Sys"]["first_discovery"], True,
                      "re-flying a system you discovered must not erase credit")

    def test_repeat_scans_are_idempotent(self):
        d = _events(jump(), *[star_scan(was_discovered=True) for _ in range(5)])
        self.assertIs(d["systems"]["Test Sys"]["first_discovery"], False)


class TestPerBodyFlags(unittest.TestCase):

    def _body(self, rec):
        return next(iter(rec["bodies"].values()))

    def test_body_discovery_flag_locks_to_first_scan(self):
        d = _events(
            jump(),
            star_scan(was_discovered=False, ts="2023-05-01T00:01:00Z"),
            star_scan(was_discovered=True, ts="2026-07-19T00:01:00Z"),
        )
        body = self._body(d["systems"]["Test Sys"])
        self.assertIs(body["was_discovered"], False,
                      "per-body flag must keep the earliest value")

    def test_a_star_counts_as_a_star_not_as_a_body(self):
        """This asserted `first_disc_bodies == 1` for a **G star**, which is the
        conflation that had Nyeakaa IU-M b8-0 reporting "4 bodies" for one M star
        and three belt clusters. The honk reveals every star for free, so being
        first to scan one is just being first to arrive — which is exactly what
        the system-level flag already says. Counting it again per body
        double-counts it."""
        rec = _events(jump(), star_scan(was_discovered=False))["systems"]["Test Sys"]
        self.assertEqual(rec["first_disc_bodies"], 0)
        self.assertEqual(rec["first_disc_stars"], 1)
        self.assertIs(rec["first_discovery"], True)
        self.assertEqual(rec["stars"], 1)
        self.assertEqual(rec["planets"], 0)


if __name__ == "__main__":
    unittest.main()


class TestPreLogSurveyIsNotOutstandingWork(unittest.TestCase):
    """`FSSDiscoveryScan.Progress` is the game's PER-COMMANDER survey record and
    it persists across sessions. Progress==1.0 *at honk time* means the system
    was fully surveyed before the journals existed — and the game re-emits
    nothing for work already done, so there is nothing to go back for.

    Reporting that as `partial_fss` turned a closed system into a to-do item.
    In a real save it accounted for 94 of 163 such anomalies, so the work-list
    was mostly false. sweep.py already drew this distinction as `pre_log_survey`;
    the anomaly pass did not — the drift that duplicated status logic invites.
    """

    def _rec(self, **over):
        rec = {"honked": True, "fully_fss": False, "body_count": 3,
               "scanned_bodies": [], "fss_progress": 1.0, "honk_progress": 1.0,
               "last_seen": "2026-07-20T02:15:13Z"}
        rec.update(over)
        return rec

    def test_honk_progress_one_is_pre_log_not_partial(self):
        got = parser_mod.survey_anomaly("IC 4756 Sector YE-G b11-1", self._rec())
        self.assertEqual(got["type"], "pre_log_survey")
        self.assertIn("revisiting recovers no data", got["detail"])

    def test_genuine_partial_fss_is_still_reported(self):
        """Half-surveyed with a partial honk is real outstanding work."""
        got = parser_mod.survey_anomaly("S", self._rec(honk_progress=0.31,
                                                   fss_progress=0.31,
                                                   scanned_bodies=[1]))
        self.assertEqual(got["type"], "partial_fss")
        self.assertIn("1/3", got["detail"])

    def test_a_finished_system_reports_nothing(self):
        self.assertIsNone(parser_mod.survey_anomaly("S", self._rec(fully_fss=True)))

    def test_an_unhonked_system_reports_nothing(self):
        self.assertIsNone(parser_mod.survey_anomaly("S", self._rec(honked=False)))

    def test_a_manual_override_suppresses_both(self):
        self.assertIsNone(parser_mod.survey_anomaly("S", self._rec(), resolved_fss=True))

    def test_no_body_count_means_no_honest_claim(self):
        self.assertIsNone(parser_mod.survey_anomaly("S", self._rec(body_count=0)))

    def test_missing_honk_progress_is_treated_as_partial_not_pre_log(self):
        """Absent data must not be read as 'already surveyed' — that would hide
        real work behind an optimistic default."""
        rec = self._rec(fss_progress=0.5, scanned_bodies=[1])
        rec.pop("honk_progress")
        self.assertEqual(parser_mod.survey_anomaly("S", rec)["type"], "partial_fss")


class TestUnhonkedIsWorthTelling(unittest.TestCase):
    """"Jumped in and out without a discovery scan" is only news if surveying
    would have gained you something.

    Two sources of noise, both from real complaints:

    **Inhabited systems.** A populated system is charted — stations, markets, the
    lot. Honking gains no data anyone lacks and no first-discovery credit is
    possible. They are also exactly the systems crossed repeatedly on trade and
    engineering runs (Lave, Zaonce, Shinrarta, Deciat), so they produced the most
    rows and the least value. `Population` is on every `FSDJump`, so this is the
    game's own answer rather than a heuristic.

    **Repeats.** The old code emitted on every departure, so a commuter route
    reported one system eight times.

    Together these cut 225 rows to 110 in a real save.
    """

    def test_an_inhabited_system_is_never_flagged(self):
        systems = {"Lave": {"honked": False, "population": 25_000_000_000}}
        got = parser_mod.unhonked_anomalies(systems, {"Lave": (3, "t")})
        self.assertEqual(got, [])

    def test_an_uninhabited_system_is_flagged(self):
        systems = {"Deep": {"honked": False, "population": 0}}
        got = parser_mod.unhonked_anomalies(systems, {"Deep": (1, "t")})
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["type"], "unhonked")

    def test_one_row_per_system_however_many_transits(self):
        systems = {"Deep": {"honked": False, "population": 0}}
        got = parser_mod.unhonked_anomalies(systems, {"Deep": (8, "t")})
        self.assertEqual(len(got), 1)
        self.assertIn("8 times", got[0]["detail"])

    def test_a_single_transit_does_not_claim_a_count(self):
        systems = {"Deep": {"honked": False, "population": 0}}
        got = parser_mod.unhonked_anomalies(systems, {"Deep": (1, "t")})
        self.assertNotIn("times", got[0]["detail"])

    def test_a_honked_system_is_not_flagged(self):
        systems = {"Deep": {"honked": True, "population": 0}}
        self.assertEqual(parser_mod.unhonked_anomalies(systems, {"Deep": (2, "t")}), [])

    def test_missing_population_is_treated_as_uninhabited(self):
        """Absent data must not silently suppress a real finding — the deep-space
        systems this exists for are precisely the ones with no population field."""
        systems = {"Deep": {"honked": False}}
        self.assertEqual(len(parser_mod.unhonked_anomalies(systems, {"Deep": (1, "t")})), 1)

    def test_a_system_never_departed_is_not_flagged(self):
        systems = {"Deep": {"honked": False, "population": 0}}
        self.assertEqual(parser_mod.unhonked_anomalies(systems, {}), [])
