"""surface_position.py, deposit_store.py and the /api/mining/deposits routes."""

from __future__ import annotations

import json
import math
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import deposit_layout
import deposit_ore
import deposit_shape
import deposit_store
import surface_position as sp
from tests.support import fixture_model, isolated_app, no_network, system_record

R = 3044419.5
# Two F10 shots the author took on 2026-12-26, either end of one deposit.
A = {"lat": -9.638126, "lon": -83.345093, "heading": 100}
B = {"lat": -9.638325, "lon": -83.343697, "heading": 99}
BODY = "HIP 14480 B 4"
# The same two rigs, marked by the Rhino that dropped them and then by standing on them.
DROPPED = {1: {"lat": -9.638005, "lon": -83.345825, "heading": 104}, 2: {"lat": -9.638467, "lon": -83.344116, "heading": 105}}
STOOD = {1: {"lat": -9.637965, "lon": -83.345963, "heading": 332, "vehicle": "foot"},
         2: {"lat": -9.638427, "lon": -83.344269, "heading": 285, "vehicle": "foot"}}


def status(directory, vehicle=sp.IN_SRV, body=BODY, **over):
    s = {"timestamp": "2026-12-26T12:11:38Z", "event": "Status",
         "Flags": sp.HAS_LAT_LONG | vehicle, "Latitude": A["lat"], "Longitude": A["lon"],
         "Heading": 100, "Altitude": 0, "BodyName": body, "PlanetRadius": R, **over}
    (Path(directory) / "Status.json").write_text(json.dumps(s), encoding="utf-8")


def shots(directory, *events, name="Journal.2026-12-26T052124.01.log"):
    lines = [json.dumps({"timestamp": at, "event": "Screenshot", "Filename": "\\ED_Pictures\\Screenshot_0003.bmp",
                         "System": "HIP 14480", "Body": BODY, "Latitude": p["lat"], "Longitude": p["lon"],
                         "Heading": p["heading"], "Altitude": 0.2}, separators=(",", ":"))
             for at, p in events]
    (Path(directory) / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestGeometry(unittest.TestCase):

    def test_distance_and_bearing_between_real_positions(self):
        a, b = (A["lat"], A["lon"]), (B["lat"], B["lon"])
        self.assertAlmostEqual(sp.distance_m(a, b, R), 73.9, delta=0.1)
        self.assertAlmostEqual(sp.bearing(a, b), 98.2, delta=0.1)

    def test_distance_across_the_date_line(self):
        self.assertAlmostEqual(sp.distance_m((0, 179.999), (0, -179.999), R), 106.3, delta=0.1)

    def test_turn_goes_the_short_way(self):
        self.assertEqual(sp.turn(350, 10), 20)
        self.assertEqual(sp.turn(10, 350), -20)

    def test_calibration_needs_both_rigs(self):
        self.assertIsNone(sp.calibration({1: A}, R))
        self.assertIsNone(sp.calibration({1: A, 3: B}, R))

    def test_calibration_heading_is_the_middle_even_across_north(self):
        c = sp.calibration({1: {**A, "heading": 358}, 2: {**B, "heading": 4}}, R)
        self.assertEqual((c["heading"], c["warnings"]), (1, []))

    def test_a_rhino_mark_and_standing_on_the_rig_agree(self):
        for slot in (1, 2):
            self.assertLess(sp.distance_m(sp.rig_spot(DROPPED[slot], R), sp.rig_spot(STOOD[slot], R), R), 0.6)
        mixed = sp.calibration({1: DROPPED[1], 2: STOOD[2]}, R)
        self.assertAlmostEqual(mixed["distance_m"], sp.calibration(STOOD, R)["distance_m"], delta=0.6)

    def test_the_way_you_face_on_foot_is_not_a_drop_heading(self):
        c = sp.calibration(STOOD, R)
        self.assertEqual((c["heading"], c["warnings"], c["distance_m"]), (None, [], 92.1))

    def test_drops_facing_opposite_ways_still_measure_right(self):
        # 100 m apart, one dropped facing east and the other facing west.
        c = sp.calibration({1: dropped(0, 0, 90), 2: dropped(100, 0, 270)}, R)
        self.assertAlmostEqual(c["distance_m"], 100, delta=0.1)
        self.assertEqual((c["heading"], c["warnings"]), (None, []))

    def test_missing_heading_is_unknown_not_zero(self):
        c = sp.calibration({1: {**A, "heading": None}, 2: B}, R)
        self.assertIsNone(c["heading"])
        self.assertEqual(c["warnings"], [])

    def test_check_rig_must_be_off_the_line(self):
        middle = {"lat": (A["lat"] + B["lat"]) / 2, "lon": (A["lon"] + B["lon"]) / 2, "heading": 99}
        self.assertIn("check_in_line", sp.calibration({1: A, 2: B, 3: middle}, R)["warnings"])
        side = {**middle, "lat": middle["lat"] + 0.0006}
        c = sp.calibration({1: A, 2: B, 3: side}, R)
        self.assertEqual(c["warnings"], [])
        self.assertAlmostEqual(c["check_offset_m"], 31.6, delta=0.5)

    def test_two_marks_on_one_spot(self):
        self.assertIn("close", sp.calibration({1: A, 2: A}, R)["warnings"])


class TestPosition(unittest.TestCase):

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="rh-pos-"))

    def test_reads_the_srv(self):
        # The Flags value the game wrote on 2026-12-26 with the Rhino out.
        status(self.dir, Flags=203423752)
        p = sp.live(self.dir, now=1798287108)
        self.assertEqual((p["vehicle"], p["body"], p["radius"]), ("srv", BODY, R))
        self.assertEqual(p["age"], 10)

    def test_reads_you_on_foot(self):
        # The Flags and Heading the game wrote with the author standing on a rig.
        status(self.dir, Flags=2097152, Heading=-28)
        p = sp.live(self.dir)
        self.assertEqual((p["vehicle"], p["heading"]), ("foot", 332))

    def test_a_shot_knows_if_you_were_on_foot(self):
        def journal(*events):
            lines = [{"timestamp": f"2026-12-26T12:00:0{i}Z", **e} for i, e in enumerate(events)]
            (self.dir / "Journal.x.log").write_text(
                "\n".join(json.dumps(e, separators=(",", ":")) for e in lines), encoding="utf-8")
            return [s["vehicle"] for s in reversed(sp.recent_shots(self.dir))]
        shot = {"event": "Screenshot", "Filename": "a.bmp", "Body": BODY, "Latitude": 1, "Longitude": 2, "Heading": -28}
        self.assertEqual(journal(shot, {"event": "Disembark", "SRV": True}, shot, {"event": "Embark", "SRV": True}, shot),
                         ["srv", "foot", "srv"])
        self.assertEqual(journal({"event": "LoadGame"}, {"event": "Location", "OnFoot": True}, shot, shot), ["foot"] * 2)
        self.assertEqual(sp.recent_shots(self.dir)[0]["heading"], 332)

    def test_no_position_away_from_a_surface(self):
        status(self.dir, Flags=sp.IN_SHIP)
        self.assertIsNone(sp.live(self.dir))

    def test_missing_or_half_written_file(self):
        self.assertIsNone(sp.live(self.dir))
        (self.dir / "Status.json").write_text('{"timestamp":"2026', encoding="utf-8")
        self.assertIsNone(sp.live(self.dir))

    def test_shots_are_newest_first_and_one_per_second(self):
        shots(self.dir, ("2026-12-26T12:09:04Z", A), ("2026-12-26T12:11:03Z", B), ("2026-12-26T12:11:03Z", B))
        got = sp.recent_shots(self.dir)
        self.assertEqual([s["at"] for s in got], ["2026-12-26T12:11:03Z", "2026-12-26T12:09:04Z"])
        self.assertEqual(got[0]["file"], "Screenshot_0003.bmp")

    def test_a_new_shot_in_a_growing_journal_is_seen(self):
        shots(self.dir, ("2026-12-26T12:09:04Z", A))
        self.assertEqual(len(sp.recent_shots(self.dir)), 1)
        shots(self.dir, ("2026-12-26T12:09:04Z", A), ("2026-12-26T12:11:03Z", B))
        self.assertEqual(len(sp.recent_shots(self.dir)), 2)

    def test_shots_in_space_are_left_out(self):
        (self.dir / "Journal.x.log").write_text(
            '{"timestamp":"2026-12-26T12:00:00Z","event":"Screenshot","Filename":"a.bmp","System":"S","Body":"S 1"}\n')
        self.assertEqual(sp.recent_shots(self.dir), [])


class TestStore(unittest.TestCase):

    def setUp(self):
        self.old, deposit_store.DIR = deposit_store.DIR, Path(tempfile.mkdtemp(prefix="rh-dep-")) / "library"

    def tearDown(self):
        deposit_store.DIR = self.old

    def add(self, name=""):
        return deposit_store.add("HIP 14480", BODY, R, A["lat"], A["lon"], name)

    def test_reading_creates_nothing(self):
        self.assertEqual(deposit_store.all_deposits(), [])
        self.assertFalse(deposit_store.DIR.exists())

    def test_a_locked_rig_is_kept_until_unlocked(self):
        uid = self.add()
        self.assertTrue(deposit_store.set_rig(uid, 1, 1, 2, 90, None, "live"))
        deposit_store.lock_rig(uid, 1, True)
        with self.assertRaises(deposit_store.Locked):
            deposit_store.set_rig(uid, 1, 3, 4, 90, None, "live")
        with self.assertRaises(deposit_store.Locked):
            deposit_store.clear_rig(uid, 1)
        self.assertEqual(deposit_store.get(uid)["rigs"][1]["lat"], 1)
        deposit_store.lock_rig(uid, 1, False)
        deposit_store.set_rig(uid, 1, 3, 4, 90, None, "live")
        self.assertEqual(deposit_store.get(uid)["rigs"][1]["lat"], 3)

    def test_a_name_is_not_reused_after_a_delete(self):
        first = self.add()
        self.add()
        deposit_store.delete(first)
        self.add()
        self.assertEqual({d["name"] for d in deposit_store.all_deposits()}, {"Deposit 2", "Deposit 3"})

    def test_deleting_the_middle_one_leaves_a_gap(self):
        # the author's own sequence: 1, 2, 3, delete 2, save twice. It used to give 1, 3, 3, 4.
        uids = [self.add() for _ in range(3)]
        deposit_store.delete(uids[1])
        self.add()
        self.add()
        self.assertEqual(sorted(d["name"] for d in deposit_store.all_deposits()),
                         ["Deposit 1", "Deposit 3", "Deposit 4", "Deposit 5"])

    def test_deleting_takes_its_rigs(self):
        uid = self.add()
        deposit_store.set_rig(uid, 1, 1, 2, 90, None, "live")
        self.assertTrue(deposit_store.delete(uid))
        con = sqlite3.connect(deposit_store.db_path())
        self.assertEqual(con.execute("SELECT COUNT(*) FROM rigs").fetchone()[0], 0)
        con.close()

    def test_one_backup_a_day_from_before_the_change(self):
        self.add("first")
        self.add("second")
        self.add("third")
        copies = list((deposit_store.DIR / "backups").glob("*.db"))
        self.assertEqual(len(copies), 1)
        con = sqlite3.connect(copies[0])
        self.assertEqual([r[0] for r in con.execute("SELECT name FROM deposits")], ["first"])
        con.close()

    def test_export_then_import_on_another_machine(self):
        uid = self.add("mine")
        deposit_store.set_rig(uid, 2, 1, 2, 90, "2026-12-26T12:00:00Z", "f10")
        dump = json.loads(json.dumps(deposit_store.export()))
        deposit_store.DIR = deposit_store.DIR.parent / "other"
        self.assertEqual(deposit_store.import_(dump), {"added": 1, "updated": 0, "skipped": 0})
        self.assertEqual(deposit_store.get(uid)["rigs"][2]["source"], "f10")
        self.assertEqual(deposit_store.import_(dump)["skipped"], 1)
        dump["deposits"][0].update(name="renamed", updated_at="2099-01-01T00:00:00Z")
        self.assertEqual(deposit_store.import_(dump)["updated"], 1)
        self.assertEqual(deposit_store.get(uid)["name"], "renamed")

    def test_a_bad_import_changes_nothing(self):
        uid = self.add("mine")
        good = json.loads(json.dumps(deposit_store.export()))["deposits"][0]
        for bad in ({"lat": 200}, {"lat": True}, {"name": ""}, {"verdict": "x"}, {"rigs": {"9": {}}}, {"radius": 0}):
            payload = {"raxxla_deposits": 1, "deposits": [
                {**good, "uid": "new", "name": "ok"}, {**good, "uid": "other", **bad}]}
            with self.assertRaises(ValueError, msg=str(bad)):
                deposit_store.import_(payload)
        for junk in (None, [], {}, {"raxxla_deposits": 1, "deposits": "x"}, {"raxxla_deposits": 99, "deposits": []}):
            with self.assertRaises(ValueError):
                deposit_store.import_(junk)
        self.assertEqual([d["uid"] for d in deposit_store.all_deposits()], [uid])

    def test_a_version_2_file_keeps_its_marks_and_gains_foot_ones(self):
        uid = self.add()
        deposit_store.set_rig(uid, 1, 1, 2, 90, None, "live")
        deposit_store.lock_rig(uid, 1, True)
        con = sqlite3.connect(deposit_store.db_path())
        con.executescript("ALTER TABLE rigs DROP COLUMN vehicle; PRAGMA user_version = 2;")
        con.close()
        self.assertEqual(deposit_store.get(uid)["rigs"][1]["vehicle"], "srv")
        deposit_store.set_rig(uid, 2, 3, 4, 90, None, "live", "foot")
        rigs = deposit_store.get(uid)["rigs"]
        self.assertEqual((rigs[1]["vehicle"], rigs[1]["locked"], rigs[2]["vehicle"]), ("srv", True, "foot"))
        dump = json.loads(json.dumps(deposit_store.export()))
        deposit_store.DIR = deposit_store.DIR.parent / "other"
        deposit_store.import_(dump)
        self.assertEqual(deposit_store.get(uid)["rigs"], rigs)

    def test_a_version_3_file_gains_a_survey(self):
        uid = self.add()
        con = sqlite3.connect(deposit_store.db_path())
        con.executescript("ALTER TABLE deposits DROP COLUMN survey; PRAGMA user_version = 3;")
        con.close()
        self.assertEqual(deposit_store.get(uid)["survey"], {})
        survey = deposit_store.check_survey({"density": "High", "landing": " Flat "})
        self.assertEqual(survey, {"density": "High", "landing": "Flat", "surveyed_on": deposit_store._now()[:10]})
        deposit_store.update(uid, {"survey": survey})
        dump = json.loads(json.dumps(deposit_store.export()))
        deposit_store.DIR = deposit_store.DIR.parent / "other"
        deposit_store.import_(dump)
        self.assertEqual(deposit_store.get(uid)["survey"], survey)
        for bad in ({"density": "Huge"}, {"landing": "x" * 201}, {"surveyed_on": "soon"}, [1]):
            with self.assertRaises(ValueError):
                deposit_store.check_survey(bad)

    def test_a_newer_file_is_left_alone(self):
        self.add()
        con = sqlite3.connect(deposit_store.db_path())
        con.execute("PRAGMA user_version = 99")
        con.close()
        with self.assertRaises(deposit_store.TooNew):
            self.add()


def at(east, north, heading=99):
    """A mark this many metres from A."""
    return {"lat": A["lat"] + math.degrees(north / R),
            "lon": A["lon"] + math.degrees(east / R / math.cos(math.radians(A["lat"]))), "heading": heading}


def dropped(east, north, heading):
    """The Rhino's logged position when it drops a rig this many metres from A."""
    h = math.radians(heading)
    return at(east + sp.RIG_BEHIND_M * math.sin(h), north + sp.RIG_BEHIND_M * math.cos(h), heading)


def pixels(east, north, scale=0.25, turned=30, squash=1.0):
    """Where a camera straight above puts it: `scale` m per pixel, image up
    turned this many degrees east of north. `squash` < 1 is a tilted camera."""
    t = math.radians(turned)
    right, up = east * math.cos(t) - north * math.sin(t), east * math.sin(t) + north * math.cos(t)
    return [640 + right / scale, 360 - up * squash / scale]


SQUARE = [(0, 0), (100, 0), (100, 50), (0, 50)]


def traced(squash=1.0, third=True, **over):
    pts = {"1": pixels(0, 0, squash=squash), "2": pixels(100, 0, squash=squash)}
    if third:
        pts["3"] = pixels(40, 60, squash=squash)
    return {"points": pts, "outline": [pixels(*p, squash=squash) for p in SQUARE], "holes": [],
            "clipped": False, "shot": "2026-12-26T12:11:03Z", **over}


class TestShape(unittest.TestCase):

    MARKS = {1: at(0, 0), 2: at(100, 0), 3: at(40, 60)}

    def test_scale_rotation_and_place(self):
        s = deposit_shape.build(self.MARKS, R, traced())
        for got, want in zip(s["outline"], SQUARE):
            self.assertAlmostEqual(math.dist(got, want), 0, delta=0.05)
        self.assertAlmostEqual(s["m_per_px"], 0.25, places=3)
        self.assertEqual((s["area_m2"], s["up_bearing"], s["check"]["state"]), (5000, 30, "ok"))
        self.assertAlmostEqual(s["longest_m"], 111.8, delta=0.1)

    def test_holes_come_off_the_area(self):
        hole = [pixels(*p) for p in [(10, 10), (20, 10), (20, 20), (10, 20)]]
        self.assertEqual(deposit_shape.build(self.MARKS, R, traced(holes=[hole]))["area_m2"], 4900)

    def test_a_tilted_camera_is_caught_only_by_the_check_rig(self):
        # 40 degrees off straight down.
        tilted = deposit_shape.build(self.MARKS, R, traced(squash=math.cos(math.radians(40))))
        self.assertEqual(tilted["check"]["state"], "tilted")
        self.assertGreater(tilted["check"]["error_m"], tilted["check"]["tolerance_m"])
        unseen = deposit_shape.build(self.MARKS, R, traced(squash=0.77, third=False))
        self.assertEqual(unseen["check"], {"state": "unchecked", "by": None, "error_m": None, "tolerance_m": None,
                                           "lean_deg": None, "tried": False})

    def test_the_rhino_can_be_the_check(self):
        marks = {1: dropped(0, 0, 99), 2: {**at(100, 0), "vehicle": "foot"}}
        nose = at(40, 60, heading=28)
        for squash, state in ((1.0, "ok"), (math.cos(math.radians(40)), "tilted")):
            t = traced(squash, third=False, rhino=pixels(40, 60, squash=squash))
            check = deposit_shape.build(marks, R, t, nose)["check"]
            self.assertEqual((check["state"], check["by"]), (state, "rhino"))
        weak = deposit_shape.build(marks, R, traced(third=False, rhino=pixels(40, 2)), at(40, 2))["check"]
        self.assertEqual(weak["state"], "weak")
        # A check rig that matches doesn't hide a Rhino that misses.
        both = deposit_shape.build({**marks, 3: at(40, 60 + 0) | {"vehicle": "foot"}}, R, traced(rhino=pixels(40, 80)), nose)
        self.assertEqual((both["check"]["state"], both["check"]["by"]), ("tilted", "rhino"))
        with self.assertRaises(deposit_shape.BadShape):
            deposit_shape.build(marks, R, traced(rhino=[1, 1]))

    def test_a_real_shot_checks_out(self):
        # Screenshot_0010, 2026-12-26 14:02: both rigs and the Rhino's nose clicked by hand.
        t = {"points": {"1": [406, 273], "2": [1003, 258]}, "rhino": [672, 588],
             "outline": [[406, 273], [1003, 258], [634, 656]]}
        rhino = {"lat": -9.639068, "lon": -83.345451, "heading": 28}
        for marks in (DROPPED, STOOD):
            check = deposit_shape.build(marks, R, t, rhino)["check"]
            self.assertEqual(check["state"], "ok", check)
            self.assertLess(check["error_m"], 2.5)

    def test_a_check_rig_that_proves_little_is_not_called_ok(self):
        inline = {**self.MARKS, 3: at(40, 2)}
        t = traced()
        t["points"]["3"] = pixels(40, 2)
        self.assertEqual(deposit_shape.build(inline, R, t)["check"]["state"], "weak")

    def test_a_check_rig_dropped_facing_another_way_still_counts(self):
        marks = {1: dropped(0, 0, 99), 2: dropped(100, 0, 99), 3: dropped(40, 60, 200)}
        check = deposit_shape.build(marks, R, traced())["check"]
        self.assertEqual((check["state"], check["error_m"]), ("ok", 0))

    def test_bad_requests(self):
        good = traced()
        for bad in (None, {}, {**good, "points": {"1": [1, 1]}}, {**good, "points": {"1": [5, 5], "2": [6, 6]}},
                    {**good, "outline": [[0, 0], [1, 1]]}, {**good, "outline": [[0, 0], [1, 1], [float("nan"), 0]]},
                    {**good, "outline": [[0, 0], [1, 1], ["x", 0]]}, {**good, "holes": 5},
                    {**good, "outline": [[0, 0]] * 5001}):
            with self.assertRaises(deposit_shape.BadShape):
                deposit_shape.build(self.MARKS, R, bad)
        with self.assertRaises(deposit_shape.BadShape):
            deposit_shape.build({1: at(0, 0)}, R, good)

    def test_moving_a_used_rig_makes_it_stale(self):
        s = deposit_shape.build(self.MARKS, R, traced(third=False))
        self.assertFalse(deposit_shape.stale(s, self.MARKS))
        self.assertFalse(deposit_shape.stale(s, {**self.MARKS, 3: at(9, 9)}))
        self.assertTrue(deposit_shape.stale(s, {**self.MARKS, 2: at(90, 0)}))
        self.assertTrue(deposit_shape.stale(s, {1: self.MARKS[1]}))

    def test_import_checks_the_outline(self):
        s = json.loads(json.dumps(deposit_shape.build(self.MARKS, R, traced())))
        s["layout"] = deposit_layout.plan(s["outline"])
        self.assertEqual(deposit_shape.check_import(s), s)
        for bad in ({}, [], "x", {**s, "outline": "x"}, {**s, "check": {"state": "<b>"}}, {**s, "area_m2": "9"},
                    {**s, "rigs_used": {"9": [0, 0]}}, {**s, "rigs_m": {"1": ["<b>", 0]}}, {**s, "anchor": [200, 0]},
                    {**s, "layout": {**s["layout"], "spots": [["<b>", 0]]}}, {**s, "layout": {"spots": [[0, 0]]}}):
            with self.assertRaises(ValueError, msg=str(bad)[:60]):
                deposit_shape.check_import(bad)


# Shot 11, 2026-12-26: three rigs marked on foot, and the Rhino.
THREE = {1: {"lat": -9.624301, "lon": -83.319023, "heading": 306, "vehicle": "foot"},
         2: {"lat": -9.62259, "lon": -83.320244, "heading": 79, "vehicle": "foot"},
         3: {"lat": -9.622061, "lon": -83.318405, "heading": 41, "vehicle": "foot"}}
THREE_AT = {"1": [271, 193], "2": [826, 123], "3": [723, 655]}
RHINO_11 = {"lat": -9.622911, "lon": -83.319244, "heading": 237}


class TestSwappedClicks(unittest.TestCase):

    def test_the_clicks_dj_swapped_are_put_right(self):
        clicked = {"1": THREE_AT["2"], "2": THREE_AT["3"], "3": THREE_AT["1"]}
        self.assertEqual(deposit_shape.sort_clicks(THREE, R, clicked), THREE_AT)
        self.assertEqual(deposit_shape.sort_clicks(THREE, R, clicked, [617, 303], RHINO_11), THREE_AT)

    def test_the_right_order_is_left_alone_even_when_the_fit_is_rough(self):
        self.assertIsNone(deposit_shape.sort_clicks(THREE, R, THREE_AT))
        self.assertIsNone(deposit_shape.sort_clicks(THREE, R, THREE_AT, [617, 303], RHINO_11))

    def test_two_rigs_are_sorted_by_the_rhino_or_not_at_all(self):
        two = {1: at(0, 0), 2: at(100, 0)}
        swapped = {"1": pixels(100, 0), "2": pixels(0, 0)}
        self.assertIsNone(deposit_shape.sort_clicks(two, R, swapped))
        got = deposit_shape.sort_clicks(two, R, swapped, pixels(40, 60), rhino_at(40, 60))
        self.assertEqual(got, {"1": pixels(0, 0), "2": pixels(100, 0)})

    def test_rigs_too_alike_to_tell_apart_are_not_guessed(self):
        # An even triangle fits every rotation equally well.
        even = {1: at(0, 0), 2: at(100, 0), 3: at(50, 86.6)}
        clicks = {"1": pixels(100, 0), "2": pixels(50, 86.6), "3": pixels(0, 0)}
        self.assertIsNone(deposit_shape.sort_clicks(even, R, clicks))
        missed = {"1": pixels(0, 0), "2": pixels(100, 0), "3": pixels(300, 300)}
        self.assertIsNone(deposit_shape.sort_clicks(self.MARKS, R, missed))

    MARKS = {1: at(0, 0), 2: at(100, 0), 3: at(40, 60)}


def leaning(points, lean_deg, toward=90, height=130, focal=640):
    """Pixels of ground points (east, north) from a camera leaning this much."""
    t, d = math.radians(lean_deg), math.radians(toward)
    out = []
    for e, n in points:
        x, y, z = e, -n, height
        x, y = x * math.cos(d) + y * math.sin(d), -x * math.sin(d) + y * math.cos(d)
        x, z = x * math.cos(t) + z * math.sin(t), -x * math.sin(t) + z * math.cos(t)
        x, y = x * math.cos(d) - y * math.sin(d), x * math.sin(d) + y * math.cos(d)
        out.append([640 + focal * x / z, 360 + focal * y / z])
    return out


class TestStraighten(unittest.TestCase):

    GROUND = [(-50, 40), (60, 45), (10, -55), (5, 12)]
    BOX = [(-60, -50), (70, -50), (70, 50), (-60, 50)]

    def build(self, lean=15, ground=GROUND, marks=None, **over):
        px = leaning(ground, lean)
        marks = {i + 1: {**at(*g), "vehicle": "foot"} for i, g in enumerate(marks or ground[:3])}
        body = {"points": {str(i + 1): p for i, p in enumerate(px[:3])}, "rhino": px[3], "size": [1280, 720],
                "outline": leaning(self.BOX, lean), "holes": [], "clipped": False, **over}
        return deposit_shape.build(marks, R, body, rhino_at(*ground[3]))

    def test_a_leaning_camera_is_undone(self):
        for lean in (12, 20, 28):
            s = self.build(lean)
            self.assertEqual((s["check"]["state"], s["check"]["by"], s["check"]["lean_deg"]), ("ok", "all", lean))
            self.assertLess(s["check"]["error_m"], 0.2)
            self.assertAlmostEqual(s["area_m2"], 13000, delta=40)
            # Rig 1 is still the origin, so the rig spots land in the right place.
            self.assertLess(math.dist(s["outline"][0], (-10, -90)), 0.5)

    def test_a_straight_shot_is_left_alone(self):
        check = self.build(0)["check"]
        self.assertEqual((check["state"], check["lean_deg"], check["tried"]), ("ok", None, False))

    def test_it_needs_all_three_rigs_the_rhino_and_the_picture_size(self):
        for over in ({"size": None}, {"points": {str(i + 1): p for i, p in enumerate(leaning(self.GROUND, 20)[:2])}}):
            check = self.build(20, **over)["check"]
            self.assertEqual((check["lean_deg"], check["tried"]), (None, False))
        for size in ("big", [1280], [1e9, 1], [float("nan"), 720]):
            with self.assertRaises(deposit_shape.BadShape):
                self.build(20, size=size)

    def test_a_wrong_mark_or_a_rhino_beside_a_rig_is_not_called_a_lean(self):
        check = self.build(0, marks=[(-50, 40), (60, 45), (10, -85)])["check"]
        self.assertEqual((check["state"], check["lean_deg"], check["tried"]), ("tilted", None, True))
        beside = self.build(20, ground=[*self.GROUND[:3], (12, -52)])["check"]
        self.assertEqual((beside["state"], beside["lean_deg"]), ("tilted", None))

    def test_dj_shots_11_and_12(self):
        for points, nose, lean in ((THREE_AT, [617, 303], 15),
                                   ({"1": [324, 223], "2": [813, 165], "3": [717, 635]}, [627, 322], 18)):
            s = deposit_shape.build(THREE, R, {"points": points, "rhino": nose, "size": [1280, 720], "holes": [],
                                               "outline": list(points.values())}, RHINO_11)
            self.assertAlmostEqual(s["check"]["lean_deg"], lean, delta=2)
            self.assertLess(s["check"]["error_m"], 1.1)

    def test_a_straightened_outline_survives_export(self):
        s = json.loads(json.dumps(self.build(20)))
        self.assertEqual(deposit_shape.check_import(s)["check"], s["check"])
        del s["check"]["lean_deg"], s["check"]["tried"]     # saved before straightening existed
        self.assertIsNone(deposit_shape.check_import(s)["check"]["lean_deg"])


class TestLayout(unittest.TestCase):

    def circle(self, r):
        return [(r * math.cos(math.radians(a)), r * math.sin(math.radians(a))) for a in range(0, 360, 5)]

    def check(self, plan, outline):
        spots = plan["spots"]
        gaps = [math.dist(a, b) for i, a in enumerate(spots) for b in spots[:i]]
        self.assertGreaterEqual(min(gaps, default=999), plan["spacing_m"] + (plan["margin_m"] or 0) - 0.2)
        reach = max(math.hypot(*p) for p in outline)
        self.assertTrue(all(math.hypot(*p) <= reach + 0.1 for p in spots))
        self.assertTrue(plan["certain"])

    def test_known_counts(self):
        # Two fit once a circle is 80 m wide, three from 92.4 m, four from 113.1 m.
        for r, n in ((10, 1), (35, 1), (43, 2), (49, 3), (60, 4), (75, 5), (200, 6)):
            plan = deposit_layout.plan(self.circle(r))
            self.assertEqual(len(plan["spots"]), n, r)
            self.check(plan, self.circle(r))

    def test_margin_says_how_tight_it_is(self):
        self.assertLess(deposit_layout.plan(self.circle(58))["margin_m"], 5)
        self.assertGreaterEqual(deposit_layout.plan(self.circle(200))["margin_m"], 40)
        self.assertIsNone(deposit_layout.plan(self.circle(20))["margin_m"])

    def test_holes_are_kept_clear(self):
        hole = [(-30, -30), (30, -30), (30, 30), (-30, 30)]
        for e, n in deposit_layout.plan(self.circle(39), [hole])["spots"]:
            self.assertFalse(abs(e) < 29.9 and abs(n) < 29.9)

    def test_out_of_time_says_so(self):
        plan = deposit_layout.plan(self.circle(90), limit_s=0)
        self.assertFalse(plan["certain"])
        self.assertGreaterEqual(len(plan["spots"]), 1)

    def test_metres_and_back(self):
        lat, lon = deposit_shape.to_latlon(120, -75, A["lat"], A["lon"], R)
        e, n = deposit_shape.to_local(lat, lon, A["lat"], A["lon"], R)
        self.assertAlmostEqual(math.dist((e, n), (120, -75)), 0, delta=0.01)

    def test_guidance_is_for_the_rig_not_the_rhino(self):
        spot = (at(0, 0)["lat"], at(0, 0)["lon"])
        parked = {**dropped(0, 0, 90), "vehicle": "srv"}
        self.assertLess(sp.guide(parked, spot, R)["distance_m"], 0.1)
        # Nose on the spot, facing east: the rig would land behind it, so go ahead.
        g = sp.guide({**at(0, 0, 90), "vehicle": "srv"}, spot, R)
        self.assertEqual((g["ahead_m"], abs(g["right_m"])), (sp.RIG_BEHIND_M, 0))
        g = sp.guide({**at(10, 5, 0), "vehicle": "foot"}, spot, R)
        self.assertEqual((g["ahead_m"], g["right_m"]), (-5, -10))
        self.assertIsNone(sp.guide({**at(10, 5, None), "vehicle": "foot"}, spot, R)["turn"])


def rhino_at(east, north):
    return at(east, north, heading=28)


class TestRoutes(unittest.TestCase):

    def test_rig_spots_are_saved_and_guided_to(self):
        with isolated_app(self.model()) as (client, tmp):
            uid = self.with_rigs(client, tmp)
            url = f"/api/mining/deposits/{uid}/shape"
            out = client.post(url, json=traced(third=False)).get_json()
            self.assertEqual((len(out["shape"]["layout"]["spots"]), out["moved"]), (2, None))
            saved = client.post(url, json=traced(third=False, save=True)).get_json()["deposits"][0]["shape"]["layout"]
            lat, lon = saved["at"][0]
            status(tmp, vehicle=0, Latitude=lat, Longitude=lon, Heading=0)
            spots = client.get("/api/mining/position").get_json()["near"][0]["spots"]
            self.assertEqual(len(spots), 2)
            self.assertLess(spots[0]["distance_m"], 0.2)
            self.assertGreaterEqual(spots[1]["distance_m"], 79.8)
            # An outline saved before layouts existed gets the same spots.
            shape = deposit_store.get(uid)["shape"]
            del shape["layout"]
            deposit_store.set_shape(uid, shape)
            again = client.get("/api/mining/deposits").get_json()["deposits"][0]["shape"]["layout"]
            self.assertEqual(again["spots"], saved["spots"])
            self.assertEqual(client.get("/api/mining/position").status_code, 200)

    def test_swapped_clicks_are_fixed_and_reported(self):
        with isolated_app(self.model()) as (client, tmp):
            status(tmp)
            uid = client.post("/api/mining/deposits", json={}).get_json()["added"]
            for slot, m in THREE.items():
                status(tmp, vehicle=0, Latitude=m["lat"], Longitude=m["lon"], Heading=0)
                client.post(f"/api/mining/deposits/{uid}/rig/{slot}", json={})
            body = {"points": {"1": THREE_AT["2"], "2": THREE_AT["3"], "3": THREE_AT["1"]}, "holes": [],
                    "outline": [[271, 193], [826, 123], [723, 655]], "clipped": False}
            out = client.post(f"/api/mining/deposits/{uid}/shape", json=body).get_json()
            self.assertEqual(out["moved"], THREE_AT)
            self.assertLess(out["shape"]["check"]["error_m"], 10)

    def with_rigs(self, client, tmp):
        status(tmp)
        uid = client.post("/api/mining/deposits", json={}).get_json()["added"]
        for slot, m in ((1, at(0, 0)), (2, at(100, 0))):
            status(tmp, Latitude=m["lat"], Longitude=m["lon"], Heading=99)
            client.post(f"/api/mining/deposits/{uid}/rig/{slot}", json={})
        return uid

    def test_outline_is_previewed_then_saved(self):
        with isolated_app(self.model()) as (client, tmp):
            uid = self.with_rigs(client, tmp)
            url = f"/api/mining/deposits/{uid}/shape"
            out = client.post(url, json=traced(third=False)).get_json()
            self.assertAlmostEqual(out["shape"]["area_m2"], 5000, delta=5)
            self.assertIsNone(out["deposits"][0]["shape"])
            out = client.post(url, json=traced(third=False, save=True)).get_json()
            self.assertFalse(out["deposits"][0]["shape"]["stale"])
            dump = client.get("/api/mining/deposits/export").get_json()
            deposit_store.DIR = tmp / "other"
            client.post("/api/mining/deposits/import", json=dump)
            self.assertEqual(deposit_store.get(uid)["shape"]["area_m2"], out["shape"]["area_m2"])
            status(tmp)
            out = client.post(f"/api/mining/deposits/{uid}/rig/2", json={}).get_json()
            self.assertTrue(out["deposits"][0]["shape"]["stale"])
            self.assertEqual(client.post(url, json=traced()).status_code, 400)
            self.assertIsNone(client.delete(url).get_json()["deposits"][0]["shape"])
            self.assertEqual(client.post("/api/mining/deposits/nope/shape", json={}).status_code, 404)

    def test_a_library_from_before_outlines_still_opens(self):
        with isolated_app(self.model()) as (client, tmp):
            uid = self.with_rigs(client, tmp)
            con = sqlite3.connect(deposit_store.db_path())
            con.executescript("DROP TABLE shapes; PRAGMA user_version = 1;")
            con.close()
            self.assertIsNone(client.get("/api/mining/deposits").get_json()["deposits"][0]["shape"])
            r = client.post(f"/api/mining/deposits/{uid}/shape", json=traced(third=False, save=True))
            self.assertEqual(r.status_code, 200)

    def test_only_the_shots_own_picture_is_served(self):
        with isolated_app(self.model()) as (client, tmp):
            when = "2026-12-26T12:11:03Z"
            shots(tmp, (when, B))
            url = f"/api/mining/shot?at={when}"
            self.assertEqual(client.get(url).status_code, 404)
            folder = tmp / "shots"
            folder.mkdir()
            pic = folder / "Screenshot_0003.bmp"
            pic.write_bytes(b"BMpicture")
            taken = sp._epoch(when)
            os.utime(pic, (taken + 2, taken + 2))
            r = client.get(url)
            self.assertEqual((r.data, r.mimetype), (b"BMpicture", "image/bmp"))
            self.assertTrue(client.get("/api/mining/deposits").get_json()["shots"][0]["picture"])
            os.utime(pic, (taken + 900, taken + 900))    # the name now belongs to a later shot
            self.assertEqual(client.get(url).status_code, 404)
            for at_ in ("", "../../x", "2020-01-01T00:00:00Z"):
                self.assertEqual(client.get(f"/api/mining/shot?at={at_}").status_code, 404)

    def test_a_new_shot_is_listed_without_a_restart_and_a_deleted_one_loses_its_picture(self):
        with isolated_app(self.model()) as (client, tmp), no_network() as net:
            first, second = "2026-12-26T12:11:03Z", "2026-12-26T14:02:08Z"
            get = lambda: [(s["at"], s["picture"]) for s in client.get("/api/mining/shots").get_json()["shots"]]
            shots(tmp, (first, B))
            self.assertEqual(get(), [(first, False)])
            shots(tmp, (first, B), (second, A))
            (tmp / "shots").mkdir()
            pic = tmp / "shots" / "Screenshot_0003.bmp"
            pic.write_bytes(b"BM")
            os.utime(pic, (sp._epoch(second) + 1,) * 2)
            self.assertEqual(get(), [(second, True), (first, False)])
            pic.unlink()
            self.assertEqual(get(), [(second, False), (first, False)])
            self.assertEqual(net, [])

    def model(self):
        return fixture_model({"Sol": system_record("Sol"), "HIP 14480": system_record("HIP 14480", bodies={
            19: {"name": BODY, "mining_location_count": 21, "radius": R, "planet_class": "Rocky body"}})})

    def test_save_mark_and_range_from_the_live_position(self):
        with isolated_app(self.model()) as (client, tmp), no_network() as net:
            status(tmp)
            r = client.post("/api/mining/deposits", json={})
            self.assertEqual(r.status_code, 201)
            uid = r.get_json()["added"]
            dep = r.get_json()["deposits"][0]
            # Status.json names no system: found from the body, not the current one.
            self.assertEqual((dep["system"], dep["name"]), ("HIP 14480", "Deposit 1"))
            client.post(f"/api/mining/deposits/{uid}/rig/1", json={})
            status(tmp, Latitude=B["lat"], Longitude=B["lon"], Heading=99)
            out = client.post(f"/api/mining/deposits/{uid}/rig/2", json={}).get_json()
            self.assertAlmostEqual(out["deposits"][0]["calibration"]["distance_m"], 73.9, delta=0.1)
            pos = client.get("/api/mining/position").get_json()
            self.assertAlmostEqual(pos["near"][0]["distance_m"], 73.9, delta=0.1)
            self.assertEqual((pos["near"][0]["bearing"], pos["near"][0]["turn"]), (278, 179))
            self.assertEqual(net, [])

    def test_saved_from_f10_shots_with_the_game_closed(self):
        with isolated_app(self.model()) as (client, tmp):
            shots(tmp, ("2026-12-26T12:09:04Z", A), ("2026-12-26T12:11:03Z", B))
            uid = client.post("/api/mining/deposits", json={"shot": "2026-12-26T12:09:04Z"}).get_json()["added"]
            out = client.post(f"/api/mining/deposits/{uid}/rig/2", json={"shot": "2026-12-26T12:11:03Z"}).get_json()
            rig = out["deposits"][0]["rigs"]["2"]
            self.assertEqual((rig["lat"], rig["source"], out["deposits"][0]["radius"]), (B["lat"], "f10", R))
            r = client.post(f"/api/mining/deposits/{uid}/rig/1", json={"shot": "2020-01-01T00:00:00Z"})
            self.assertEqual(r.status_code, 409)

    def test_marks_on_foot_and_the_rhino_in_the_shot(self):
        with isolated_app(self.model()) as (client, tmp):
            when = "2026-12-26T14:02:08Z"
            shots(tmp, (when, at(40, 60, heading=28)))
            status(tmp)
            uid = client.post("/api/mining/deposits", json={}).get_json()["added"]
            for slot, m in ((1, at(0, 0)), (2, at(100, 0))):
                status(tmp, vehicle=0, Latitude=m["lat"], Longitude=m["lon"], Heading=-75)
                out = client.post(f"/api/mining/deposits/{uid}/rig/{slot}", json={}).get_json()
            self.assertEqual([r["vehicle"] for r in out["deposits"][0]["rigs"].values()], ["foot", "foot"])
            self.assertEqual(out["shots"][0]["vehicle"], "srv")
            url = f"/api/mining/deposits/{uid}/shape"
            body = traced(third=False, rhino=pixels(40, 60), shot=when)
            self.assertEqual(client.post(url, json=body).get_json()["shape"]["check"]["state"], "ok")
            r = client.post(url, json={**body, "shot": "holiday.png"})
            self.assertEqual(r.status_code, 400)
            self.assertIn("F10", r.get_json()["error"])

    def test_saving_the_same_spot_twice_opens_the_first(self):
        with isolated_app(self.model()) as (client, tmp):
            status(tmp)
            uid = client.post("/api/mining/deposits", json={}).get_json()["added"]
            r = client.post("/api/mining/deposits", json={})
            self.assertEqual((r.status_code, r.get_json()["existing"]), (200, uid))
            self.assertEqual(len(r.get_json()["deposits"]), 1)
            status(tmp, Latitude=B["lat"], Longitude=B["lon"])
            self.assertEqual(client.post("/api/mining/deposits", json={}).status_code, 201)

    def test_refusals(self):
        with isolated_app(self.model()) as (client, tmp):
            self.assertEqual(client.post("/api/mining/deposits", json={}).status_code, 409)
            status(tmp)
            uid = client.post("/api/mining/deposits", json={}).get_json()["added"]
            rig = f"/api/mining/deposits/{uid}/rig/1"
            status(tmp, vehicle=sp.IN_SHIP)
            self.assertIn("standing on it", client.post(rig, json={}).get_json()["error"])
            status(tmp, body="HIP 14480 B 5")
            self.assertIn("B 5", client.post(rig, json={}).get_json()["error"])
            status(tmp)
            self.assertEqual(client.post(rig, json={}).status_code, 200)
            self.assertEqual(client.put(rig, json={"locked": True}).status_code, 200)
            self.assertEqual(client.post(rig, json={}).status_code, 409)
            self.assertEqual(client.delete(rig).status_code, 409)
            self.assertEqual(client.post(f"/api/mining/deposits/{uid}/rig/4", json={}).status_code, 404)
            self.assertEqual(client.post("/api/mining/deposits/nope/rig/1", json={}).status_code, 404)

    def test_edit_validates_then_saves(self):
        with isolated_app(self.model()) as (client, tmp):
            status(tmp)
            url = "/api/mining/deposits/" + client.post("/api/mining/deposits", json={}).get_json()["added"]
            for bad in ({"name": " "}, {"verdict": "x"}, {"location_no": 0}, {"location_no": "3"}, {"notes": 5}, []):
                self.assertEqual(client.put(url, json=bad).status_code, 400, bad)
            dep = client.put(url, json={"name": "Big one", "location_no": 7, "verdict": "dud", "notes": "n"}
                             ).get_json()["deposits"][0]
            self.assertEqual((dep["name"], dep["location_no"], dep["verdict"]), ("Big one", 7, "dud"))
            for typed, saved in (("monazite", "Monazite"), ("Void  Opal", "Void Opals"), ("odd stuff", "Odd Stuff")):
                r = client.put(url, json={"survey": {"mineral": typed, "density": "High"}})
                dep = next(d for d in r.json["deposits"] if d["name"] == "Big one")
                self.assertEqual((dep["survey"]["mineral"], dep["survey"]["density"]), (saved, "High"))
            self.assertEqual(client.put(url, json={"survey": {"density": "Huge"}}).status_code, 400)
            self.assertEqual(client.delete(url).status_code, 200)
            self.assertEqual(client.delete(url).status_code, 404)

    def test_a_saved_deposit_makes_its_body_surveyed(self):
        with isolated_app(self.model()) as (client, tmp):
            self.assertEqual(client.get("/api/mining/bodies").get_json()["bodies"][0]["status"], "candidate")
            status(tmp)
            client.post("/api/mining/deposits", json={})
            b = client.get("/api/mining/bodies").get_json()["bodies"][0]
            self.assertEqual((b["status"], b["deposits"]), ("surveyed", 1))

    def test_a_damaged_library_says_so_and_spares_other_pages(self):
        with isolated_app(self.model()) as (client, _tmp):
            deposit_store.DIR.mkdir(parents=True)
            deposit_store.db_path().write_bytes(b"not a database, " * 100)
            r = client.get("/api/mining/deposits")
            self.assertEqual(r.status_code, 500)
            self.assertIn("deposits.db", r.get_json()["error"])
            self.assertEqual(client.get("/api/mining/bodies").status_code, 200)
            self.assertEqual(client.post("/api/mining/deposits/import", json={}).status_code, 400)


def tons(*times, commodity="Gold", body=BODY):
    return [{"timestamp": f"2026-12-26T{t}Z", "kind": "refined", "commodity": commodity, "ring": None,
             "surface_body": body, "system": "HIP 14480"} for t in times]


def went(*points, body=BODY):
    """Track rows from (time, east, north)."""
    return [{"at": f"2026-12-26T{t}Z", "body": body, **{k: at(e, n)[k] for k in ("lat", "lon")}}
            for t, e, n in points]


def saved(uid="d", east=0, north=0, outline=None, rigs=None, body=BODY):
    p = at(east, north)
    return {"uid": uid, "body": body, "radius": R, "lat": p["lat"], "lon": p["lon"], "rigs": rigs or {},
            "shape": {"anchor": [p["lat"], p["lon"]], "outline": outline} if outline else None}


class TestOre(unittest.TestCase):

    BOX = [[0, 0], [100, 0], [100, 50], [0, 50]]

    def credited(self, track, *deposits, log=None):
        return deposit_ore.assign(log or tons("14:45:22"), track, list(deposits))

    def test_inside_the_outline_or_just_outside_it(self):
        dep = saved(outline=self.BOX)
        for north, want in ((25, {0: "d"}), (70, {0: "d"}), (80, {})):
            self.assertEqual(self.credited(went(("14:45:20", 50, north)), dep), want, north)

    def test_a_deposit_with_no_outline_counts_from_its_spot(self):
        for east, want in ((70, {0: "d"}), (80, {})):
            self.assertEqual(self.credited(went(("14:45:20", east, 0)), saved()), want, east)

    def test_a_rig_mark_outside_the_outline_counts(self):
        dep = saved(outline=self.BOX, rigs={1: {**at(200, 0), "vehicle": "foot"}})
        self.assertEqual(self.credited(went(("14:45:20", 210, 0)), dep), {0: "d"})

    def test_the_nearer_of_two_deposits_gets_it(self):
        both = saved("a", outline=self.BOX), saved("b", 130, 0, outline=self.BOX)
        self.assertEqual(self.credited(went(("14:45:20", 105, 25)), *both), {0: "a"})
        self.assertEqual(self.credited(went(("14:45:20", 125, 25)), *both), {0: "b"})

    def test_the_position_just_before_the_ton_is_used(self):
        track = went(("14:45:20", 0, 0), ("14:45:50", 900, 0))
        self.assertEqual(self.credited(track, saved(), log=tons("14:45:41", "14:45:55")), {0: "d"})

    def test_nothing_is_guessed_when_the_app_was_closed(self):
        self.assertEqual(self.credited(went(("14:40:00", 0, 0)), saved()), {})
        self.assertEqual(self.credited(went(("14:46:00", 0, 0)), saved()), {})
        self.assertEqual(self.credited([], saved()), {})

    def test_other_bodies_and_ring_mining_are_left_alone(self):
        track = went(("14:45:20", 0, 0))
        self.assertEqual(self.credited(track, saved(), log=tons("14:45:22", body="HIP 14480 B 2")), {})
        self.assertEqual(self.credited(track, saved(), log=tons("14:45:22", body=None)), {})

    def test_visits_split_after_45_quiet_minutes(self):
        log = tons("10:00:00", "10:40:00", "12:00:00")
        self.assertEqual(deposit_ore.visits(log, {0: "d", 1: "d", 2: "d"}),
                         {"d": {"visits": 2, "last": "2026-12-26T12:00:00Z"}})

    def test_route_says_what_came_out_and_what_it_sold_for(self):
        model = fixture_model({"HIP 14480": system_record("HIP 14480")})
        model["mining_log"] = tons("14:45:22", "14:45:23", "14:45:24") + tons("15:30:00")
        model["trading_log"] = [{"timestamp": "2026-12-26T16:00:00Z", "kind": "sell", "commodity": "gold",
                                 "count": 2, "unit_price": 50000, "total": 100000, "system": "Sol", "station": "X"}]
        with isolated_app(model) as (client, tmp), no_network() as net:
            self.assertEqual(client.get("/api/mining/deposits/ore").get_json(), {"ore": {}})
            uid = deposit_store.add("HIP 14480", BODY, R, A["lat"], A["lon"])
            deposit_store.log_position("2026-12-26T14:45:20Z", BODY, A["lat"], A["lon"], 99)
            ore = client.get("/api/mining/deposits/ore").get_json()["ore"][uid]
            self.assertEqual((ore["tons"], ore["tons_by_commodity"], ore["visits"]), (3, {"Gold": 3}, 1))
            self.assertEqual((ore["sold_tons"], ore["sold_value"], ore["unsold_tons"]), (2, 100000, 1))
        self.assertEqual(net, [])


class TestTracker(unittest.TestCase):

    def pos(self, **over):
        return {"vehicle": "srv", "body": BODY, "radius": R, "lat": A["lat"], "lon": A["lon"],
                "heading": 0, "age": 1, **over}

    def test_logs_movement_and_a_slow_parked_heartbeat(self):
        import app
        first = app._track_point(None, self.pos(), 1000)
        self.assertIsNotNone(first)
        self.assertIsNone(app._track_point(first, self.pos(), 1002))
        self.assertIsNotNone(app._track_point(first, self.pos(lat=B["lat"], lon=B["lon"]), 1002))
        self.assertIsNotNone(app._track_point(first, self.pos(), 1060))
        self.assertIsNotNone(app._track_point(first, self.pos(body="Other"), 1002))

    def test_ignores_the_ship_and_a_closed_game(self):
        import app
        for over in ({"vehicle": "ship"}, {"age": 301}, {"age": None}, {"radius": None}):
            self.assertIsNone(app._track_point(None, self.pos(**over), 1000), over)
        self.assertIsNone(app._track_point(None, None, 1000))


if __name__ == "__main__":
    unittest.main()
