"""diskcache: age informs, it never gates.

The behaviour these lock down is the one that cost 82 of 91 cached spheres their
visibility under the old 24h TTL: an expired-but-present entry was treated as
absent, so cache-only paths gave up on data sitting readable on disk.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import diskcache


class TestRoundTrip(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="rh-dc-"))

    def test_write_then_read(self):
        p = self.dir / "x.json"
        diskcache.write(p, {"hello": "world"})
        doc = diskcache.read(p)
        self.assertEqual(doc.value, {"hello": "world"})
        self.assertFalse(doc.legacy)
        self.assertLess(doc.age_seconds, 5)

    def test_payload_containing_envelope_key_is_not_confused(self):
        """A provider could legitimately return our sentinel as a key."""
        tricky = {"value": "real", diskcache._ENVELOPE_KEY: "not an envelope"}
        p = self.dir / "tricky.json"
        diskcache.write(p, tricky)
        self.assertEqual(diskcache.read(p).value, tricky)

    def test_absent_and_corrupt_read_as_nothing(self):
        self.assertIsNone(diskcache.read(self.dir / "missing.json"))
        bad = self.dir / "bad.json"
        bad.write_text("{not json")
        self.assertIsNone(diskcache.read(bad))

    def test_malformed_envelope_does_not_raise(self):
        p = self.dir / "weird.json"
        p.write_text(json.dumps({diskcache._ENVELOPE_KEY: {"fetched_at": "banana"},
                                 "value": 1}))
        self.assertEqual(diskcache.read(p).value, 1)


class TestAgeNeverGates(unittest.TestCase):
    """The core inversion."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="rh-dc-"))

    def _aged(self, name, value, days):
        p = self.dir / name
        diskcache.write(p, value, fetched_at=time.time() - days * 86400)
        return p

    def test_ancient_document_is_still_served(self):
        p = self._aged("old.json", [1, 2, 3], days=400)
        doc = diskcache.read(p)
        self.assertIsNotNone(doc, "an old document must never read as absent")
        self.assertEqual(doc.value, [1, 2, 3])
        self.assertGreater(doc.age_days, 399)

    def test_staleness_is_advisory_only(self):
        p = self._aged("old.json", "v", days=30)
        doc = diskcache.read(p)
        self.assertTrue(doc.is_older_than(86400))   # reportable…
        self.assertEqual(doc.value, "v")            # …and still returned

    def test_meta_block_shape(self):
        p = self._aged("old.json", "v", days=13.6)
        meta = diskcache.read(p).as_meta()
        self.assertEqual(round(meta["age_days"]), 14)
        self.assertIn("fetched_at", meta)
        self.assertFalse(meta["approximate"])


class TestLegacyFiles(unittest.TestCase):
    """The ~960 pre-existing cache files carry no envelope."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="rh-dc-"))

    def test_raw_json_falls_back_to_mtime_and_is_flagged(self):
        p = self.dir / "legacy.json"
        p.write_text(json.dumps([1, 2, 3]))
        old = time.time() - 13.6 * 86400
        os.utime(p, (old, old))
        doc = diskcache.read(p)
        self.assertEqual(doc.value, [1, 2, 3])
        self.assertTrue(doc.legacy, "mtime-derived age must be flagged approximate")
        self.assertAlmostEqual(doc.age_days, 13.6, delta=0.1)
        self.assertTrue(doc.as_meta()["approximate"])

    def test_timestamp_survives_an_mtime_rewrite(self):
        """A backup restore or rsync must not make old data look fresh."""
        p = self.dir / "enveloped.json"
        diskcache.write(p, "v", fetched_at=time.time() - 100 * 86400)
        now = time.time()
        os.utime(p, (now, now))          # simulate the restore
        self.assertGreater(diskcache.read(p).age_days, 99)


class TestSafeKey(unittest.TestCase):
    def test_path_separators_and_length(self):
        self.assertNotIn("/", diskcache.safe_key("a/b"))
        self.assertLessEqual(len(diskcache.safe_key("x" * 500)), 100)

    def test_distinct_names_stay_distinct(self):
        self.assertNotEqual(diskcache.safe_key("Col 285 Sector"),
                            diskcache.safe_key("Col 286 Sector"))

    def test_names_differing_only_in_collapsed_punctuation_stay_distinct(self):
        """Every non-alphanumeric char collapses to the same '_' — two names
        that differ only in *which* punctuation they used would produce an
        identical slug and silently collide onto one cache file."""
        self.assertNotEqual(diskcache.safe_key("System: Alpha"),
                            diskcache.safe_key("System? Alpha"))

    def test_names_differing_only_past_the_truncation_point_stay_distinct(self):
        self.assertNotEqual(diskcache.safe_key("x" * 90 + "A"),
                            diskcache.safe_key("x" * 90 + "B"))


class TestReadMigrating(unittest.TestCase):
    """Changing safe_key()'s output format must not orphan every cache file
    written before the change — that would silently turn a cache-only read
    into 'nothing here', either failing closed or forcing a network call the
    frugality rule forbids. read_migrating() is the fallback: check the new
    key, then the legacy (pre-digest) key, and migrate forward on a hit."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="rh-dc-migrate-"))

    def test_a_legacy_keyed_file_is_found_without_a_network_call(self):
        name = "Col 285 Sector YO-A c14-1"
        new_path = self.dir / f"sphere__{diskcache.safe_key(name)}__50.json"
        legacy_path = self.dir / f"sphere__{diskcache.legacy_safe_key(name)}__50.json"
        diskcache.write(legacy_path, {"pre-existing": "real cached data"})

        doc = diskcache.read_migrating(new_path, legacy_path)

        self.assertIsNotNone(doc, "a document written under the old key must still be found")
        self.assertEqual(doc.value, {"pre-existing": "real cached data"})

    def test_the_legacy_hit_is_migrated_forward(self):
        new_path = self.dir / "new.json"
        legacy_path = self.dir / "legacy.json"
        diskcache.write(legacy_path, "legacy value")

        diskcache.read_migrating(new_path, legacy_path)

        self.assertTrue(new_path.exists(), "a legacy hit must be copied to the new-key path")
        self.assertEqual(diskcache.read(new_path).value, "legacy value")

    def test_new_key_takes_priority_over_legacy(self):
        new_path = self.dir / "new.json"
        legacy_path = self.dir / "legacy.json"
        diskcache.write(legacy_path, "stale legacy value")
        diskcache.write(new_path, "current value")

        doc = diskcache.read_migrating(new_path, legacy_path)

        self.assertEqual(doc.value, "current value")

    def test_legacy_hit_still_served_when_the_migration_write_fails(self):
        """write() is best-effort and can silently no-op (read-only fs, full
        disk). A failed migration must not turn a genuine cache hit — the
        legacy document really is sitting there, readable — into a reported
        miss; that would force the exact network call cache-only mode
        exists to forbid."""
        new_path = self.dir / "sub" / "new.json"  # parent dir deliberately absent
        legacy_path = self.dir / "legacy.json"
        diskcache.write(legacy_path, "legacy value")

        # Make the migration's write() a guaranteed no-op without touching
        # the filesystem's real permissions.
        real_write = diskcache.write
        diskcache.write = lambda *a, **kw: None
        try:
            doc = diskcache.read_migrating(new_path, legacy_path)
        finally:
            diskcache.write = real_write

        self.assertIsNotNone(doc, "a failed migration must still serve the legacy document")
        self.assertEqual(doc.value, "legacy value")

    def test_verify_rejecting_the_legacy_value_reports_a_miss(self):
        """Two distinct names could have collided under the old slug-only
        key — a legacy file is not proof it belongs to *this* request. If
        the caller can't confirm identity, this must read as a miss (the
        caller's own 'unchecked, needs an explicit fetch' path), not as a
        confirmed hit for the wrong system."""
        new_path = self.dir / "new.json"
        legacy_path = self.dir / "legacy.json"
        diskcache.write(legacy_path, {"name": "System A"})

        doc = diskcache.read_migrating(new_path, legacy_path,
                                       verify=lambda v: v.get("name") == "System B")

        self.assertIsNone(doc)
        self.assertFalse(new_path.exists(), "a rejected legacy hit must not be migrated")

    def test_a_cached_none_is_an_assertion_not_a_neutral_value(self):
        """A negative-cache `None` ("provider had nothing for this exact
        name") is itself a claim about the request that produced it — not a
        harmless blank. If System A's legacy-keyed "not found" is served for
        colliding System B, that silently promotes B from unchecked to
        confirmed-absent, which this app must never do. A real verifier (see
        app.py's edsm_get/spansh_search_by_name) must reject None exactly
        like any other unconfirmed value."""
        new_path = self.dir / "new.json"
        legacy_path = self.dir / "legacy.json"
        diskcache.write(legacy_path, None)  # "System A: checked, not found"

        verify = lambda v: isinstance(v, dict) and v.get("name") == "System B"
        doc = diskcache.read_migrating(new_path, legacy_path, verify=verify)

        self.assertIsNone(doc, "a cached None must not be trusted for a different, colliding name")
        self.assertFalse(new_path.exists())

    def test_verify_accepting_the_legacy_value_migrates_normally(self):
        new_path = self.dir / "new.json"
        legacy_path = self.dir / "legacy.json"
        diskcache.write(legacy_path, {"name": "System A"})

        doc = diskcache.read_migrating(new_path, legacy_path,
                                       verify=lambda v: v.get("name") == "System A")

        self.assertEqual(doc.value, {"name": "System A"})
        self.assertTrue(new_path.exists())

    def test_neither_key_present_reports_nothing(self):
        new_path = self.dir / "new.json"
        legacy_path = self.dir / "legacy.json"
        self.assertIsNone(diskcache.read_migrating(new_path, legacy_path))


if __name__ == "__main__":
    unittest.main()
