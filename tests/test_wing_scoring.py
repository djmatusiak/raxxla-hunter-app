"""wing_scoring.sessions()/summary() — pure aggregation over an
already-structured wing_events log, independent of parsing."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import wing_scoring


class TestCommanderAndWingmates(unittest.TestCase):
    """Operations squads log a WingAdd for you yourself (journals since
    Aug 2026): you must not be your own top wingmate."""

    LOG = [
        {"timestamp": "2026-08-05T01:50:00Z", "kind": "joined", "others": ["Ann"]},
        {"timestamp": "2026-08-05T01:51:22Z", "kind": "member_added", "name": "quillfeather"},
        {"timestamp": "2026-08-05T02:20:00Z", "kind": "left"},
        {"timestamp": "2026-08-06T01:00:00Z", "kind": "joined", "others": ["Ann", "Bob"]},
        {"timestamp": "2026-08-06T01:10:00Z", "kind": "left"},
    ]

    def test_commander_dropped_case_insensitively(self):
        sess = wing_scoring.sessions(self.LOG, commander="QUILLFEATHER")
        self.assertEqual(sess[0]["members"], ["Ann"])

    def test_wingmates_totals(self):
        d = wing_scoring.summary(self.LOG, commander="quillfeather")
        self.assertEqual(d["unique_wingmates"], 2)
        ann = d["wingmates"][0]
        self.assertEqual((ann["name"], ann["sessions"], ann["minutes"]), ("Ann", 2, 40))
        self.assertEqual(ann["last"], "2026-08-06T01:00:00Z")
        self.assertEqual(d["minutes"], 40)


class TestSessions(unittest.TestCase):

    def test_join_then_leave_forms_one_session(self):
        log = [
            {"timestamp": "2026-03-07T23:13:18Z", "kind": "invited", "name": "Wingmate"},
            {"timestamp": "2026-03-07T23:13:28Z", "kind": "joined", "others": ["Wingmate"]},
            {"timestamp": "2026-03-07T23:41:33Z", "kind": "left"},
        ]
        sess = wing_scoring.sessions(log)
        self.assertEqual(len(sess), 1)
        s = sess[0]
        self.assertEqual(s["start"], "2026-03-07T23:13:28Z")
        self.assertEqual(s["end"], "2026-03-07T23:41:33Z")
        self.assertEqual(s["members"], ["Wingmate"])

    def test_member_added_after_join_accumulates(self):
        log = [
            {"timestamp": "t1", "kind": "joined", "others": ["A"]},
            {"timestamp": "t2", "kind": "member_added", "name": "B"},
            {"timestamp": "t3", "kind": "left"},
        ]
        s = wing_scoring.sessions(log)[0]
        self.assertEqual(s["members"], ["A", "B"])

    def test_forming_your_own_wing_with_no_explicit_join(self):
        """You can be the one who invites others, in which case your own
        journal never gets a 'joined' — only 'member_added' as they arrive."""
        log = [
            {"timestamp": "t1", "kind": "member_added", "name": "A"},
            {"timestamp": "t2", "kind": "left"},
        ]
        sess = wing_scoring.sessions(log)
        self.assertEqual(len(sess), 1)
        self.assertEqual(sess[0]["members"], ["A"])
        self.assertEqual(sess[0]["start"], "t1")

    def test_left_with_no_open_session_is_a_noop(self):
        log = [{"timestamp": "t", "kind": "left"}]
        self.assertEqual(wing_scoring.sessions(log), [])

    def test_still_active_session_has_no_end(self):
        log = [{"timestamp": "t1", "kind": "joined", "others": ["A"]}]
        sess = wing_scoring.sessions(log)
        self.assertEqual(len(sess), 1)
        self.assertIsNone(sess[0]["end"])
        self.assertIsNone(sess[0]["end_reason"])

    def test_explicit_leave_reason(self):
        log = [
            {"timestamp": "t1", "kind": "joined", "others": ["A"]},
            {"timestamp": "t2", "kind": "left"},
        ]
        self.assertEqual(wing_scoring.sessions(log)[0]["end_reason"], "left")

    def test_missing_leave_before_next_join_is_superseded_not_left_ongoing(self):
        """A disconnect/crash can skip WingLeave — the real bug this guards:
        an orphaned session must not read as permanently 'ongoing' once a
        later join proves it's long over."""
        log = [
            {"timestamp": "2026-06-20T02:10:46Z", "kind": "joined", "others": ["A"]},
            {"timestamp": "2026-06-20T04:32:05Z", "kind": "joined", "others": ["A"]},
            {"timestamp": "2026-06-20T04:57:43Z", "kind": "left"},
        ]
        sess = wing_scoring.sessions(log)
        self.assertEqual(len(sess), 2)
        orphan = sess[0]
        self.assertEqual(orphan["start"], "2026-06-20T02:10:46Z")
        self.assertEqual(orphan["end"], "2026-06-20T04:32:05Z")
        self.assertEqual(orphan["end_reason"], "superseded")
        closed = sess[1]
        self.assertEqual(closed["end_reason"], "left")

    def test_no_leave_and_no_later_activity_but_a_shutdown_means_logged_off(self):
        """The normal way a wing session actually ends: you quit the game,
        not an explicit 'leave wing' choice."""
        log = [{"timestamp": "2026-03-07T23:13:28Z", "kind": "joined", "others": ["A"]}]
        shutdowns = ["2026-03-07T23:41:33Z"]
        s = wing_scoring.sessions(log, shutdowns)[0]
        self.assertEqual(s["end"], "2026-03-07T23:41:33Z")
        self.assertEqual(s["end_reason"], "logged_off")

    def test_shutdown_before_the_session_started_is_ignored(self):
        log = [{"timestamp": "2026-03-07T23:13:28Z", "kind": "joined", "others": ["A"]}]
        shutdowns = ["2026-01-01T00:00:00Z"]  # long before — irrelevant
        s = wing_scoring.sessions(log, shutdowns)[0]
        self.assertIsNone(s["end"])
        self.assertIsNone(s["end_reason"])

    def test_earliest_shutdown_after_start_used_not_the_last(self):
        log = [{"timestamp": "t1", "kind": "joined", "others": ["A"]}]
        shutdowns = ["t9", "t3", "t2"]
        s = wing_scoring.sessions(log, shutdowns)[0]
        self.assertEqual(s["end"], "t2")

    def test_no_shutdown_at_all_leaves_it_genuinely_open(self):
        log = [{"timestamp": "t1", "kind": "joined", "others": ["A"]}]
        s = wing_scoring.sessions(log, [])[0]
        self.assertIsNone(s["end"])
        self.assertIsNone(s["end_reason"])

    def test_multiple_sessions_kept_separate(self):
        log = [
            {"timestamp": "t1", "kind": "joined", "others": ["A"]},
            {"timestamp": "t2", "kind": "left"},
            {"timestamp": "t3", "kind": "joined", "others": ["B"]},
            {"timestamp": "t4", "kind": "left"},
        ]
        sess = wing_scoring.sessions(log)
        self.assertEqual(len(sess), 2)
        self.assertEqual(sess[0]["members"], ["A"])
        self.assertEqual(sess[1]["members"], ["B"])

    def test_duplicate_names_deduped_and_sorted(self):
        log = [
            {"timestamp": "t1", "kind": "joined", "others": ["B", "A"]},
            {"timestamp": "t2", "kind": "member_added", "name": "A"},
            {"timestamp": "t3", "kind": "left"},
        ]
        s = wing_scoring.sessions(log)[0]
        self.assertEqual(s["members"], ["A", "B"])

    def test_empty_log(self):
        self.assertEqual(wing_scoring.sessions([]), [])


class TestSummary(unittest.TestCase):

    def test_summary_bundles_counts_and_sessions(self):
        log = [
            {"timestamp": "t1", "kind": "joined", "others": ["A"]},
            {"timestamp": "t2", "kind": "left"},
            {"timestamp": "t3", "kind": "joined", "others": ["A", "B"]},
            {"timestamp": "t4", "kind": "left"},
        ]
        out = wing_scoring.summary(log)
        self.assertEqual(out["session_count"], 2)
        self.assertEqual(out["unique_wingmates"], 2)  # A appears in both, counted once
        self.assertEqual(len(out["sessions"]), 2)

    def test_empty_summary(self):
        out = wing_scoring.summary([])
        self.assertEqual(out, {"session_count": 0, "unique_wingmates": 0, "minutes": 0, "wingmates": [], "sessions": []})


if __name__ == "__main__":
    unittest.main()
