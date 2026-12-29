"""/api/wings — thin route wrapper over wing_scoring.summary(wing_log)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.support import fixture_model, isolated_app


class TestWingsRoute(unittest.TestCase):

    def test_returns_the_scoring_summary(self):
        model = fixture_model()
        model["wing_log"] = [
            {"timestamp": "t1", "kind": "joined", "others": ["A"]},
            {"timestamp": "t2", "kind": "left"},
        ]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/wings")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body["session_count"], 1)
            self.assertEqual(body["sessions"][0]["members"], ["A"])

    def test_missing_key_returns_empty_summary_not_error(self):
        model = fixture_model()  # no "wing_log" key at all
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/wings")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json()["session_count"], 0)

    def test_shutdown_times_passed_through_to_close_an_orphaned_session(self):
        model = fixture_model()
        model["wing_log"] = [{"timestamp": "t1", "kind": "joined", "others": ["A"]}]
        model["shutdown_times"] = ["t2"]
        with isolated_app(model) as (client, _tmp):
            body = client.get("/api/wings").get_json()
            self.assertEqual(body["sessions"][0]["end"], "t2")
            self.assertEqual(body["sessions"][0]["end_reason"], "logged_off")


if __name__ == "__main__":
    unittest.main()
