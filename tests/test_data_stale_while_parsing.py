"""app.data() — serve the last finished parse while a fresh one runs.

While you fly the game writes a journal line every couple of seconds and a
full parse took ~30 s (2026-10-17, a laptop): waiting for a fresh parse on every
request left every data route hanging past a minute.
"""

from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as app_mod


class TestStaleWhileParsing(unittest.TestCase):

    def setUp(self):
        self.saved = (app_mod.parse_all, app_mod._cache["data"], app_mod._stale,
                      app_mod._parsing, app_mod._data_gen)
        self.release = threading.Event()
        self.calls = 0

        def slow_parse():
            self.calls += 1
            self.release.wait(5)
            return {"n": self.calls}
        app_mod.parse_all = slow_parse
        app_mod._parsing = False

    def tearDown(self):
        self.release.set()
        deadline = time.time() + 5
        while app_mod._parsing and time.time() < deadline:
            time.sleep(0.01)
        (app_mod.parse_all, app_mod._cache["data"], app_mod._stale,
         app_mod._parsing, app_mod._data_gen) = self.saved

    def test_invalidated_cache_serves_last_parse_and_refreshes_in_background(self):
        app_mod._cache["data"] = None
        app_mod._stale = {"n": 0}
        t0 = time.time()
        self.assertEqual(app_mod.data(), {"n": 0})          # no wait for the slow parse
        self.assertLess(time.time() - t0, 1)
        self.assertEqual(app_mod.data(), {"n": 0})          # still one background parse
        gen = app_mod._data_gen
        self.release.set()
        deadline = time.time() + 5
        while app_mod._data_gen == gen and time.time() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.calls, 1)
        self.assertEqual(app_mod.data(), {"n": 1})          # landed and cached
        self.assertEqual(app_mod._change_seq(), app_mod._state_version + app_mod._data_gen)

    def test_cold_start_still_waits_for_the_first_parse(self):
        app_mod._cache["data"] = None
        app_mod._stale = None
        self.release.set()
        self.assertEqual(app_mod.data(), {"n": 1})
        self.assertEqual(app_mod._stale, {"n": 1})


if __name__ == "__main__":
    unittest.main()
