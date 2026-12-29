"""canonn's lazy catalog load under concurrent requests.

A page load fires ~8 requests at once on a threaded server. The loader used to
publish empty dicts and fill them in place, so a request arriving mid-load got
an empty or partial catalog (silently missing POI badges) or crashed with
"dictionary changed size during iteration" (/api/dashboard 500).
"""
import threading
import time
import unittest
from unittest import mock

import canonn


def slow_index(n=500):
    """A finished index that takes a while to build, like the real _load()."""
    idx = canonn._Index({}, {}, {})
    for i in range(n):
        canonn._add(idx, f"Sys {i}", 1000 + i, {"kind": "scenic", "label": "x"})
        if i % 50 == 0:
            time.sleep(0.005)
    return idx


class ConcurrentLoad(unittest.TestCase):
    def setUp(self):
        canonn.invalidate()
        self.addCleanup(canonn.invalidate)

    def test_concurrent_first_callers_all_see_the_full_catalog_and_load_once(self):
        calls = []

        def counted():
            calls.append(1)
            return slow_index()

        sizes, errors = [], []

        def reader():
            try:
                sizes.append(len(canonn.catalog_systems({})))
            except Exception as e:  # pragma: no cover - the failure being guarded
                errors.append(e)

        with mock.patch.object(canonn, "_load", counted):
            threads = [threading.Thread(target=reader) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        self.assertEqual(errors, [])
        self.assertEqual(sizes, [500] * 8)
        self.assertEqual(len(calls), 1, "concurrent first requests should share one load")

    def test_invalidate_mid_request_does_not_break_a_reader(self):
        with mock.patch.object(canonn, "_load", lambda: slow_index(200)):
            idx = canonn._ensure()
            canonn.invalidate()                     # Settings → rebuild, mid-request
            self.assertEqual(len(idx.systems), 200)  # the reader's snapshot is intact
            self.assertEqual(len(canonn.catalog_systems({})), 200)  # next call reloads


if __name__ == "__main__":
    unittest.main()
