"""A sweep is made of saved slices that add up.

One sphere-systems call for a 100 ly radius near the bubble is tens of
thousands of systems; EDSM regularly timed out producing it, and one timeout
threw the whole fetch away. Each radius was also its own file, so going from 20
to 50 ly downloaded the first 20 again. Now 10/20/50/70/100 ly share one set of
slices: only what is missing is fetched, and a failure keeps the rest.
"""
from __future__ import annotations

import math
import random
import sys
import tempfile
import time
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import diskcache
import sweep

# A synthetic star field: one system every 0.5 ly out to 100 ly, plus the
# centre. Exactly-on-boundary distances are included on purpose.
FIELD = [{"name": "Centre", "id": 0, "id64": 0, "distance": 0.0,
          "coords": {"x": 0, "y": 0, "z": 0}}] + [
    {"name": f"Sys {i}", "id": i, "id64": 1000 + i, "distance": i / 2,
     "coords": {"x": i / 2, "y": 0, "z": 0}} for i in range(1, 201)]


class FakeEdsm:
    """Answers sphere-systems like EDSM: rows with minRadius <= d <= radius."""

    def __init__(self, fail_on_call: set[int] | None = None, known=True):
        self.calls: list[dict] = []
        self.fail_on_call = fail_on_call or set()
        self.known = known

    def __call__(self, url, timeout=None):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        self.calls.append(q)
        if len(self.calls) in self.fail_on_call:
            raise TimeoutError("The read operation timed out")
        if not self.known:
            return []
        lo, hi = float(q.get("minRadius", 0)), float(q["radius"])
        return [dict(r) for r in FIELD if lo <= r["distance"] <= hi]


COMPLETE = {"systems": {}, "state": "complete", "failed": False,
            "feat_v": sweep.FEATURE_SCHEMA_VERSION}


class SliceCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rh-sweep-slice-"))
        self.spansh_calls = []

        def spansh(coords, lo, hi):
            self.spansh_calls.append((lo, hi))
            return dict(COMPLETE)
        for target, name, value in (
                (sweep, "CACHE_DIR", self.tmp),
                (sweep.time, "sleep", lambda s: None),
                (sweep, "CFG", mock.Mock(provider_enabled=lambda name: True)),
                (sweep, "_fetch_spansh_range", spansh)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def build(self, fake, radius, center="Centre", **kw):
        with mock.patch.object(sweep, "_edsm_get", fake):
            return sweep.build_sweep(center, radius, kw.pop("local", {}), **kw)

    def names(self, out):
        return sorted(r["name"] for sh in out["shells"] for r in sh["systems"])

    def expected(self, radius):
        return sorted(r["name"] for r in FIELD if r["distance"] <= radius)


class TestSlicesAddUp(SliceCase):

    def test_slices_cover_every_tier_without_holes(self):
        self.assertEqual(sweep.SLICES[0][0], 0)
        for (_, a), (b, _) in zip(sweep.SLICES, sweep.SLICES[1:]):
            self.assertEqual(a, b)
        for tier in sweep.SWEEP_TIERS:
            self.assertEqual(sweep.slices_within(tier)[-1][1], tier)

    def test_a_bigger_radius_only_fetches_what_is_new(self):
        self.build(FakeEdsm(), 20)
        more = FakeEdsm()
        out = self.build(more, 50)
        self.assertEqual([(c.get("minRadius"), c["radius"]) for c in more.calls], [("19", "50")])
        self.assertEqual(self.names(out), self.expected(50),
                         "every system exactly once, none lost or doubled on a boundary")

    def test_a_smaller_radius_costs_nothing(self):
        self.build(FakeEdsm(), 50)
        fake = FakeEdsm()
        out = self.build(fake, 10)
        self.assertEqual(fake.calls, [])
        self.assertEqual(self.names(out), self.expected(10))

    def test_full_100_is_complete_in_ten_shells(self):
        out = self.build(FakeEdsm(), 100)
        self.assertEqual(self.names(out), self.expected(100))
        self.assertEqual([s["outer"] for s in out["shells"]], list(range(10, 101, 10)))

    def test_only_the_steps_are_accepted(self):
        for r in (0, 25, 101):
            with self.assertRaises(ValueError):
                self.build(FakeEdsm(), r)

    def test_refresh_refetches_only_the_tiers_in_view(self):
        self.build(FakeEdsm(), 50)
        fake = FakeEdsm()
        self.build(fake, 20, force=True)
        self.assertEqual([c["radius"] for c in fake.calls], ["10", "20"])

    def test_typed_case_does_not_matter(self):
        self.build(FakeEdsm(), 10)
        fake = FakeEdsm()
        self.build(fake, 10, center="cEnTrE")
        self.assertEqual(fake.calls, [])


class TestFailurePartWay(SliceCase):

    def test_what_landed_is_kept_shown_and_resumed(self):
        # Call 7 is 75-80 ly, call 8 its retry.
        with self.assertRaises(sweep.SphereFetchError) as cm:
            self.build(FakeEdsm(fail_on_call={7, 8}), 100)
        self.assertIn("timed out", str(cm.exception))
        self.assertIn("Build again", str(cm.exception))

        out = self.build(FakeEdsm(), 100, cached_only=True)
        self.assertEqual((out["radius"], out["requested_radius"]), (70, 100),
                         "whole shells only: 70-75 ly landed but would show as a half-empty shell")
        self.assertEqual(self.names(out), self.expected(70))

        resume = FakeEdsm()
        out = self.build(resume, 100)
        self.assertEqual(len(resume.calls), len(sweep.SLICES) - 6)
        self.assertEqual(self.names(out), self.expected(100))

    def test_one_slow_answer_is_retried(self):
        fake = FakeEdsm(fail_on_call={2})
        self.build(fake, 20)
        self.assertEqual(len(fake.calls), 3)

    def test_failed_spansh_is_asked_again_but_a_capped_one_is_not(self):
        for failed, retried in ((True, [(0, 10)]), (False, [])):
            with mock.patch.object(sweep, "_fetch_spansh_range",
                                   lambda *a, f=failed: {**COMPLETE, "state": "partial", "failed": f}):
                self.build(FakeEdsm(), 10, force=True)
            self.spansh_calls.clear()
            self.build(FakeEdsm(), 10)
            self.assertEqual(self.spansh_calls, retried)

    def test_failed_refresh_keeps_the_good_spansh_answer(self):
        self.build(FakeEdsm(), 10)
        with mock.patch.object(sweep, "_fetch_spansh_range",
                               lambda *a: {**COMPLETE, "state": "partial", "failed": True}):
            out = self.build(FakeEdsm(), 10, force=True)
        self.assertEqual(out["spansh_state"], "complete")


class TestCentre(SliceCase):

    def test_unknown_centre_stops_after_one_call(self):
        fake = FakeEdsm(known=False)
        with self.assertRaises(LookupError):
            self.build(fake, 100)
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(list(self.tmp.glob("*slice*")), [])

    def test_centre_only_your_journal_knows_is_asked_by_position(self):
        fake = FakeEdsm(known=False)
        out = self.build(fake, 20, center="Mine", local={
            "Mine": {"name": "Mine", "star_pos": [1, 2, 3]}})
        self.assertEqual(out["center"], {"name": "Mine", "coords": {"x": 1, "y": 2, "z": 3}})
        self.assertIn("systemName", fake.calls[0])
        self.assertEqual([c.get("x") for c in fake.calls[1:]], ["1", "1"])

    def test_nothing_saved_cache_only_is_a_miss_not_a_fetch(self):
        fake = FakeEdsm()
        with self.assertRaises(LookupError):
            self.build(fake, 50, cached_only=True)
        self.assertEqual((fake.calls, self.spansh_calls), ([], []))


class TestCarryOver(SliceCase):
    """Spheres saved one-file-per-radius keep working, without a download."""

    def old_sphere(self, radius, age_days, spansh=None):
        at = time.time() - age_days * 86400
        diskcache.write(sweep._cache_path("Centre", radius),
                        [r for r in FIELD if r["distance"] <= radius], fetched_at=at)
        if spansh is not None:
            diskcache.write(sweep._spansh_cache_path("Centre", radius), spansh, fetched_at=at)

    def test_an_old_50_becomes_10_20_and_50(self):
        self.old_sphere(50, 400, {"systems": {}, "state": "complete", "feat_v": 2})
        fake = FakeEdsm()
        for tier in (10, 20, 50):
            out = self.build(fake, tier)
            self.assertEqual(self.names(out), self.expected(tier))
            self.assertAlmostEqual(out["cache"]["age_days"], 400, delta=0.1)
        self.assertEqual((fake.calls, self.spansh_calls), ([], []))

    def test_an_old_25_covers_20_but_not_50(self):
        self.old_sphere(25, 3, {"systems": {}, "state": "complete", "feat_v": 2})
        tiers = {t["radius"]: t for t in sweep.saved_tiers("Centre", {})["tiers"]}
        self.assertTrue(tiers[20]["saved"])
        self.assertFalse(tiers[50]["saved"])
        self.assertEqual(tiers[20]["systems"], 41)
        self.assertGreater(tiers[50]["estimate"], 41)

    def test_the_newest_old_file_wins(self):
        self.old_sphere(50, 100)
        self.old_sphere(25, 5)
        out = self.build(FakeEdsm(), 50, cached_only=True)
        self.assertEqual([round(t["age_days"]) for t in out["cache"]["tiers"]], [5, 5, 100])

    def test_systems_only_spansh_knows_stay_known_at_every_radius(self):
        """The old index has no distances. An id EDSM can't place must not
        vanish, or it would be listed as a system nobody has recorded."""
        self.old_sphere(50, 1, {"systems": {"1090": {"honk": 1}, "777": {"honk": 2}},
                                "state": "complete", "feat_v": 2})
        self.build(FakeEdsm(), 10, cached_only=True)
        got = sweep.read_spansh_index("Centre", sweep.slices_within(10))["systems"]
        self.assertEqual(set(got), {"777"}, "1090 sits at 45 ly, so it belongs further out")
        got = sweep.read_spansh_index("Centre", sweep.slices_within(50))["systems"]
        self.assertEqual(set(got), {"777", "1090"})


_rnd = random.Random(7)
STARS = [("Alpha", (0, 0, 0)), ("Beta", (10, 0, 0)), ("Gamma", (0, 50, 0))] + [
    (f"S{i}", tuple(_rnd.uniform(-160, 160) for _ in range(3))) for i in range(3000)]


class PlacedEdsm(FakeEdsm):
    """A 3D field asked by position or name, like the real thing."""

    def __call__(self, url, timeout=None):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        self.calls.append(q)
        at = dict(STARS)[q["systemName"]] if "systemName" in q else tuple(float(q[k]) for k in "xyz")
        lo, hi = float(q.get("minRadius", 0)), float(q["radius"])
        return [{"name": n, "id": i, "id64": 5000 + i, "distance": round(math.dist(p, at), 2),
                 "coords": dict(zip("xyz", p))}
                for i, (n, p) in enumerate(STARS) if lo <= math.dist(p, at) <= hi]


class TestNearbyReuse(SliceCase):

    def test_a_sweep_next_door_only_fetches_the_far_edge(self):
        self.build(PlacedEdsm(), 100, center="Alpha")
        self.spansh_calls.clear()
        fake = PlacedEdsm()
        out = self.build(fake, 100, center="Beta")
        self.assertEqual([c["radius"] for c in fake.calls], ["95", "100"])
        self.assertEqual(self.spansh_calls, [(90, 95), (95, 100)])

        # Same answer as downloading the lot: nothing missing, nothing extra.
        sweep.CACHE_DIR = Path(tempfile.mkdtemp(prefix="rh-sweep-direct-"))
        direct = self.build(PlacedEdsm(), 100, center="Beta")
        self.assertEqual(self.names(out), self.names(direct))
        self.assertGreater(len(self.names(out)), 100)
        dist = lambda o: {r["name"]: r["dist_from_center"] for sh in o["shells"] for r in sh["systems"]}
        self.assertEqual(dist(out), dist(direct))

    def test_further_apart_reuses_less(self):
        self.build(PlacedEdsm(), 100, center="Alpha")
        fake = PlacedEdsm()
        self.build(fake, 100, center="Gamma")
        self.assertEqual(fake.calls[0]["radius"], "60", "50 LY apart: 0-50 is covered, 50-60 is not")

    def test_a_hole_in_the_other_sweep_is_not_reused(self):
        self.build(PlacedEdsm(), 50, center="Alpha")
        sweep._slice_path("Alpha", 10, 20).unlink()
        index = sweep._saved_sweeps({})
        self.assertIsNone(sweep._nearby_source({"coords": {"x": 10, "y": 0, "z": 0}}, 0, 10, index))

    def test_copies_keep_their_age(self):
        self.build(PlacedEdsm(), 50, center="Alpha")
        for s in sweep.slices_within(50):
            path = sweep._slice_path("Alpha", *s)
            diskcache.write(path, diskcache.read(path).value, fetched_at=time.time() - 90 * 86400)
        out = self.build(PlacedEdsm(), 20, center="Beta")
        self.assertAlmostEqual(out["cache"]["age_days"], 90, delta=0.1)

    def test_refresh_downloads_instead_of_copying(self):
        self.build(PlacedEdsm(), 50, center="Alpha")
        fake = PlacedEdsm()
        self.build(fake, 20, center="Beta", force=True)
        self.assertEqual(len(fake.calls), 2)

    def test_incomplete_spansh_is_asked_afresh(self):
        with mock.patch.object(sweep, "_fetch_spansh_range",
                               lambda *a: {**COMPLETE, "state": "partial", "failed": False}):
            self.build(PlacedEdsm(), 50, center="Alpha")
        fake = PlacedEdsm()
        self.build(fake, 20, center="Beta")
        self.assertEqual((fake.calls, self.spansh_calls), ([], [(0, 10), (10, 20)]))

    def test_looking_at_a_centre_saves_nothing(self):
        self.build(PlacedEdsm(), 50, center="Alpha")
        before = sorted(self.tmp.iterdir())
        info = sweep.saved_tiers("Beta", {})
        self.assertEqual(sorted(self.tmp.iterdir()), before)
        self.assertEqual([s["nearby"] for s in info["slices"][:3]], ["Alpha", "Alpha", None])
        self.assertEqual([t["on_disk"] for t in info["tiers"]], [True, True, False, False, False])
        self.assertFalse(any(t["saved"] for t in info["tiers"]))


class TestSavedList(SliceCase):

    def test_lists_each_sweep_once_with_old_ones_included(self):
        self.build(PlacedEdsm(), 20, center="Alpha")
        diskcache.write(sweep._cache_path("Centre", 25),
                        [r for r in FIELD if r["distance"] <= 25],
                        fetched_at=time.time() - 30 * 86400)
        diskcache.write(sweep._cache_path("colcheck Gamma", 15), FIELD[:5])
        got = sweep.list_saved({}, {"x": 0, "y": 30, "z": 40})
        self.assertEqual({(s["name"], s["radius"]) for s in got}, {("Alpha", 20), ("Centre", 20)})
        old = next(s for s in got if s["name"] == "Centre")
        self.assertEqual((old["systems"], old["distance"]), (41, 50.0))
        self.assertAlmostEqual(old["age_days"], 30, delta=0.1)


class SweepRouteErrors(unittest.TestCase):
    """What the Sweep tab shows when EDSM misbehaves: a sentence, not HTTP 500."""

    def get(self, exc):
        from tests.support import isolated_app
        with isolated_app() as (client, _tmp),                 mock.patch.object(sweep, "build_sweep", side_effect=exc):
            return client.get("/api/sweep?center=Sol&radius=100&shell=10&fetch=1")

    def test_bare_read_timeout_is_a_502_with_a_message(self):
        r = self.get(TimeoutError("The read operation timed out"))
        self.assertEqual(r.status_code, 502)
        self.assertIn("timed out", r.get_json()["error"])

    def test_failure_part_way_reports_progress(self):
        r = self.get(sweep.SphereFetchError("EDSM didn't answer …", done=3, total=8))
        self.assertEqual(r.status_code, 502)
        body = r.get_json()
        self.assertEqual((body["slices_done"], body["slices_total"]), (3, 8))


if __name__ == "__main__":
    unittest.main()
