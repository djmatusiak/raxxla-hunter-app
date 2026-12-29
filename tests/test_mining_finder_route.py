"""/api/mining/finder — origin resolution, and the project-wide network
intent rule applied to it: nothing here may reach Spansh without an explicit
?fetch=1/?refresh=1 (see app.py's _network_intent and
tests/test_network_intent.py, which already asserts this generically for
every registered route). The Spansh happy path (sphere search + per-system
dump) is a live-verified call shape (see mining_finder.py's module
docstring) but isn't re-mocked here — the ranking/merging logic it feeds is
covered directly in test_mining_finder.py.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.support import fake_network, fixture_model, isolated_app, no_network, system_record


class TestOriginResolution(unittest.TestCase):

    def test_no_system_param_uses_current_system(self):
        model = fixture_model({"Sol": system_record("Sol", star_pos=[0.0, 0.0, 0.0])})
        model["mining_hotspots"] = []
        with isolated_app(model) as (client, _tmp), no_network():
            resp = client.get("/api/mining/finder")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json()["origin"], "Sol")

    def test_no_current_system_and_no_system_param_errors(self):
        model = fixture_model({})
        model["current_system"] = None
        model["mining_hotspots"] = []
        with isolated_app(model) as (client, _tmp), no_network():
            resp = client.get("/api/mining/finder")
            self.assertEqual(resp.status_code, 404)

    def test_named_system_already_in_journal_used_without_any_network(self):
        model = fixture_model({
            "Sol": system_record("Sol", star_pos=[0.0, 0.0, 0.0]),
            "Alpha Centauri": system_record("Alpha Centauri", star_pos=[3.0, 0.0, 0.0]),
        })
        model["mining_hotspots"] = []
        with isolated_app(model) as (client, _tmp), no_network() as attempts:
            resp = client.get("/api/mining/finder?system=Alpha+Centauri")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json()["origin"], "Alpha Centauri")
            self.assertEqual(attempts, [], "a system already known locally needs no network at all")

    def test_unknown_system_name_without_fetch_reports_not_found_offline(self):
        """No ?fetch=1 means no attempt to resolve the name at all — 'not
        found' here means 'not in your journals/cache', not 'Spansh says no
        such system' (the same unchecked-vs-missing distinction the rest of
        the app draws around EDSM/Spansh)."""
        model = fixture_model({"Sol": system_record("Sol", star_pos=[0.0, 0.0, 0.0])})
        model["mining_hotspots"] = []
        with isolated_app(model) as (client, _tmp), no_network() as attempts:
            resp = client.get("/api/mining/finder?system=Somewhere+Unknown")
            self.assertEqual(resp.status_code, 404)
            self.assertEqual(attempts, [])

    def test_unknown_system_name_with_fetch_attempts_resolution(self):
        model = fixture_model({"Sol": system_record("Sol", star_pos=[0.0, 0.0, 0.0])})
        model["mining_hotspots"] = []
        with isolated_app(model) as (client, _tmp), no_network() as attempts:
            resp = client.get("/api/mining/finder?system=Somewhere+Unknown&fetch=1")
            # Still 404 (no_network makes the lookup fail), but it must have tried.
            self.assertEqual(resp.status_code, 404)
            self.assertGreaterEqual(len(attempts), 1)


class TestJournalOnlyResults(unittest.TestCase):

    def test_own_hotspots_ranked_by_distance(self):
        model = fixture_model({
            "Sol": system_record("Sol", star_pos=[0.0, 0.0, 0.0], system_address=1),
            "Near": system_record("Near", star_pos=[5.0, 0.0, 0.0], system_address=2),
            "Far": system_record("Far", star_pos=[50.0, 0.0, 0.0], system_address=3),
        })
        model["mining_hotspots"] = [
            {"timestamp": "t1", "system_address": 3, "body": "Far Ring",
             "hotspots": [{"commodity": "Platinum", "count": 1}]},
            {"timestamp": "t2", "system_address": 2, "body": "Near Ring",
             "hotspots": [{"commodity": "Platinum", "count": 1}]},
        ]
        with isolated_app(model) as (client, _tmp), no_network():
            resp = client.get("/api/mining/finder")
            body = resp.get_json()
            self.assertEqual([r["system"] for r in body["results"]], ["Near", "Far"])
            self.assertFalse(body["spansh_checked"])


class TestNetworkIntent(unittest.TestCase):
    """The project rule, applied specifically here: see
    tests/test_network_intent.py for the generic every-route sweep."""

    def test_bare_get_never_touches_the_network(self):
        model = fixture_model({"Sol": system_record("Sol", star_pos=[0.0, 0.0, 0.0], system_address=1)})
        model["mining_hotspots"] = []
        with isolated_app(model) as (client, _tmp), no_network() as attempts:
            client.get("/api/mining/finder")
            self.assertEqual(attempts, [])

    def test_fetch_flag_reaches_spansh(self):
        model = fixture_model({"Sol": system_record("Sol", star_pos=[0.0, 0.0, 0.0], system_address=1)})
        model["mining_hotspots"] = []
        with isolated_app(model) as (client, _tmp), fake_network(b'{"results":[]}') as attempts:
            resp = client.get("/api/mining/finder?fetch=1")
            self.assertEqual(resp.status_code, 200)
            self.assertGreater(len(attempts), 0, "fetch=1 must be able to reach Spansh")
            self.assertTrue(resp.get_json()["spansh_checked"])

    def test_spansh_disabled_or_unreachable_still_degrades_to_journal_only(self):
        model = fixture_model({"Sol": system_record("Sol", star_pos=[0.0, 0.0, 0.0], system_address=1)})
        model["mining_hotspots"] = [
            {"timestamp": "t1", "system_address": 1, "body": "Sol Ring",
             "hotspots": [{"commodity": "Tritium", "count": 1}]},
        ]
        with isolated_app(model) as (client, _tmp), no_network():
            resp = client.get("/api/mining/finder?fetch=1")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(len(body["results"]), 1)
            self.assertEqual(body["results"][0]["sources"], ["journal"])


if __name__ == "__main__":
    unittest.main()
