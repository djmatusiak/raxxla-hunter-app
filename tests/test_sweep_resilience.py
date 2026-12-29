"""The sweep degrades; it does not crash.

`_fetch_spansh_range` promises "best-effort: on any network/parse failure we
return whatever we gathered so the sweep still renders". It did not keep that
promise — the response was parsed inside a try, but `payload.get("results")`
sat outside it, so any non-dict body (an API change, an error payload) raised
AttributeError and 500'd the whole sweep.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sweep
from tests.support import fake_network, no_network


ORIGIN = {"x": 0, "y": 0, "z": 0}


class TestSpanshIndexResilience(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rh-sweep-"))
        self._saved = sweep.CACHE_DIR
        sweep.CACHE_DIR = self.tmp

    def tearDown(self):
        sweep.CACHE_DIR = self._saved

    def _index(self, payload: bytes):
        with fake_network(payload):
            return sweep._fetch_spansh_range(ORIGIN, 0, 10)

    def test_list_payload_does_not_crash(self):
        """The exact shape that used to raise AttributeError."""
        out = self._index(b"[]")
        self.assertEqual(out["systems"], {})
        self.assertEqual(out["state"], "partial")

    def test_string_payload_does_not_crash(self):
        out = self._index(b'"nope"')
        self.assertEqual(out["systems"], {})
        self.assertEqual(out["state"], "partial")

    def test_null_payload_does_not_crash(self):
        out = self._index(b"null")
        self.assertEqual(out["systems"], {})
        self.assertEqual(out["state"], "partial")

    def test_wellformed_payload_still_parses(self):
        payload = (b'{"count":1,"results":[{"id64":42,"updated_at":"2025-01-01 00:00:00+00",'
                   b'"body_count":3,"bodies":[]}]}')
        out = self._index(payload)
        self.assertEqual(out["state"], "complete")
        self.assertIn("42", out["systems"])
        self.assertEqual(out["systems"]["42"]["honk"], 3)

    def test_cached_only_makes_no_call(self):
        """cache-only with nothing cached must read as 'nobody asked', never
        as 'Spansh confirmed empty' — those are opposite claims."""
        with no_network() as attempts:
            out = sweep.read_spansh_index("T", [(0, 10)])
        self.assertEqual(out["systems"], {})
        self.assertEqual(out["state"], "unchecked")
        self.assertEqual(attempts, [])

    def test_disabled_provider_is_distinct_from_unchecked(self):
        """CFG is a frozen dataclass, so swap the module-level reference
        rather than mutating it."""
        class _AllDisabled:
            def provider_enabled(self, name):
                return False

        saved_cfg = sweep.CFG
        sweep.CFG = _AllDisabled()
        try:
            with no_network() as attempts:
                out = sweep.read_spansh_index("T", [(0, 10)])
            self.assertEqual(out["state"], "unavailable")
            self.assertEqual(attempts, [])
        finally:
            sweep.CFG = saved_cfg


class TestSphereCacheIsAgeBlind(unittest.TestCase):
    """A sphere cached long ago must still build a sweep."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rh-sweep-"))
        self._saved = sweep.CACHE_DIR
        sweep.CACHE_DIR = self.tmp

    def tearDown(self):
        sweep.CACHE_DIR = self._saved

    def test_ancient_sphere_is_served_cache_only(self):
        import time
        import diskcache
        path = sweep._cache_path("Somewhere", 50)
        diskcache.write(path, [{"name": "Somewhere", "coords": {"x": 0, "y": 0, "z": 0}}],
                        fetched_at=time.time() - 365 * 86400)
        with no_network() as attempts:
            got = sweep.build_sweep("Somewhere", 50, {}, cached_only=True)
        self.assertIsNotNone(got, "a year-old sphere must still be served")
        self.assertEqual(attempts, [])

    def test_missing_sphere_reports_nothing_rather_than_fetching(self):
        with no_network() as attempts:
            with self.assertRaises(LookupError):
                sweep.build_sweep("Never Cached", 50, {}, cached_only=True)
        self.assertEqual(attempts, [])


class TestSphereContainsIdentityCheck(unittest.TestCase):
    """An empty sphere result is itself an assertion — "nothing known within
    this radius of this exact center" — not a neutral non-claim. A legacy
    file that collided under the old pre-digest key must not get to promote
    a different center from unchecked to confirmed-empty."""

    def test_empty_rows_do_not_verify(self):
        self.assertFalse(sweep._sphere_contains([], name="Sol"))
        self.assertFalse(sweep._sphere_contains([], coords=(0, 0, 0)))

    def test_a_matching_name_verifies(self):
        rows = [{"name": "Sol", "coords": {"x": 0, "y": 0, "z": 0}}]
        self.assertTrue(sweep._sphere_contains(rows, name="Sol"))

    def test_a_non_matching_name_does_not_verify(self):
        rows = [{"name": "Sol", "coords": {"x": 0, "y": 0, "z": 0}}]
        self.assertFalse(sweep._sphere_contains(rows, name="Wolf 359"))

    def test_matching_coords_verify(self):
        rows = [{"name": "Sol", "coords": {"x": 0, "y": 0, "z": 0}}]
        self.assertTrue(sweep._sphere_contains(rows, coords=(0.1, -0.1, 0)))

    def test_non_matching_coords_do_not_verify(self):
        rows = [{"name": "Sol", "coords": {"x": 0, "y": 0, "z": 0}}]
        self.assertFalse(sweep._sphere_contains(rows, coords=(500, 500, 500)))


class TestFeatureSchemaMigration(unittest.TestCase):
    """The Spansh index caches only the derived feature *list*, not the bodies,
    so a schema fix can't be replayed offline. v1 tagged "bio" for any landmark
    at all (fumaroles, surface stations); that flag has to be dropped rather
    than shown, and the tags v1 got right have to survive."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rh-sweep-"))
        self._saved = sweep.CACHE_DIR
        sweep.CACHE_DIR = self.tmp

    def tearDown(self):
        sweep.CACHE_DIR = self._saved

    def _cached_v1(self, features):
        import diskcache
        path = sweep._spansh_slice_path("T", 0, 10)
        diskcache.write(path, {"systems": {"42": {"honk": 3, "recorded": 3,
                                                  "features": features}},
                               "state": "complete"})
        with no_network() as attempts:
            out = sweep.read_spansh_index("T", [(0, 10)])
        self.assertEqual(attempts, [], "migration must never trigger a fetch")
        return out

    def test_v1_bio_is_dropped(self):
        out = self._cached_v1(["bio", "elw", "terraform"])
        self.assertEqual(out["systems"]["42"]["features"], ["elw", "terraform"])
        self.assertTrue(out["features_stale"])

    def test_v1_other_facts_survive(self):
        out = self._cached_v1(["bio"])
        self.assertEqual(out["systems"]["42"]["honk"], 3)
        self.assertEqual(out["state"], "complete")

    def test_current_schema_is_left_alone(self):
        import diskcache
        path = sweep._spansh_slice_path("T", 0, 10)
        diskcache.write(path, {"systems": {"42": {"features": ["bio"]}},
                               "state": "complete",
                               "feat_v": sweep.FEATURE_SCHEMA_VERSION})
        with no_network():
            out = sweep.read_spansh_index("T", [(0, 10)])
        self.assertEqual(out["systems"]["42"]["features"], ["bio"])
        self.assertFalse(out.get("features_stale"))

    def test_fresh_fetch_stamps_the_version(self):
        payload = (b'{"count":1,"results":[{"id64":42,"updated_at":"2025-01-01 00:00:00+00",'
                   b'"body_count":3,"bodies":[]}]}')
        with fake_network(payload):
            out = sweep._fetch_spansh_range(ORIGIN, 0, 10)
        self.assertEqual(out["feat_v"], sweep.FEATURE_SCHEMA_VERSION)


if __name__ == "__main__":
    unittest.main()
