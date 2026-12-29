"""The proven-unrecorded tier behind the Spiral Sweep's "◇ unrecorded" dialog.

What must hold:
* A gap in a boxel's numbering is listed, named by procgen, with a distance
  RANGE (the star could be anywhere in the cube), never a single number.
* A gap in a boxel that sticks out of the sphere is only listed once EDSM and
  Spansh, asked by id64 (never by name: Synuefai GR-T d4-0 is HIP 13666),
  both say they lack it: members outside the sphere were never
  fetched and would look unrecorded. That false positive (Stuemeae UY-S b3-0)
  got the July version removed.
* A boxel holding a catalogue or hand-named star is not judged: hand-placed
  systems break the contiguous numbering (about 60 false entries around Sol).
* Anything any source has (EDSM, Spansh, id64 map, journals, visited cache) is
  never listed.
* A plotted NavRoute hop nobody has gets an exact distance and its real class.
* The journal settles each listed system: first discovery or already
  discovered, and the hit rate counts it.
"""
from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import id64
import unrecorded
from tests.support import no_network

KNOWN = 9600996962193                 # Byua Auwsy OM-Q b46-4 (EDSM has it)
BASE = id64.boxel_base(KNOWN)         # mass code b: a 20 ly cube
CX, CY, CZ = id64.decode_coords(BASE)
CENTRE = {"x": CX, "y": CY, "z": CZ}


def _edsm(*n2s):
    return [{"id64": id64.sibling_id64(BASE, k), "name": f"Byua Auwsy OM-Q b46-{k}"} for k in n2s]


def _find(edsm=(), spansh=(), local=None, dump=(), plotted=(), radius=50, centre=CENTRE,
          has=None):
    """find + the id64 check. ``has`` maps provider -> set of id64s it knows;
    None means a live refresh with no network (nothing gets asked)."""
    cache = Path(tempfile.mkdtemp()) / "checks.json"
    asked = []

    def fetcher(prov):
        def fn(ids):
            asked.extend((prov, i) for i in ids)
            return {i for i in ids if i in has[prov]}
        return fn
    with no_network() as attempts:
        out = unrecorded.find(centre, radius, list(edsm), set(spansh), "complete",
                              local or {}, set(dump), list(plotted))
        out = unrecorded.check_by_id64(out, cache, ["edsm", "spansh"],
                                       {p: fetcher(p) for p in has} if has is not None else None)
    assert not attempts, attempts
    out["asked"] = asked
    return out


def _sib(n2):
    return id64.sibling_id64(BASE, n2)


class GapTier(unittest.TestCase):
    def test_numbering_gap_is_listed_with_a_range(self):
        out = _find(edsm=_edsm(0, 1, 4))
        gaps = {r["id64"] for r in out["systems"] if r["tier"] == "gap"}
        self.assertEqual(gaps, {id64.sibling_id64(BASE, 2), id64.sibling_id64(BASE, 3)})
        row = out["systems"][0]
        self.assertEqual(row["name"], "Byua Auwsy OM-Q b46-2")
        self.assertFalse(row["exact"])
        self.assertEqual(row["dist_min"], 0.0)          # centre is inside the cube
        self.assertAlmostEqual(row["dist_max"], math.sqrt(3) * 10, places=0)
        self.assertEqual(row["mass_code"], "b")

    def test_cube_sticking_out_needs_both_databases_to_lack_the_id64(self):
        # Same known members, but a sphere too small to hold the whole cube.
        offline = _find(edsm=_edsm(0, 1, 4), radius=12)
        self.assertEqual((offline["total"], offline["unchecked"]), (0, 2))
        self.assertEqual(offline["asked"], [])

        # Slot 3 is a catalogue star Spansh holds under its HIP name: same id64.
        checked = _find(edsm=_edsm(0, 1, 4), radius=12,
                        has={"edsm": set(), "spansh": {_sib(3)}})
        self.assertEqual([r["name"] for r in checked["systems"]], ["Byua Auwsy OM-Q b46-2"])
        self.assertEqual(checked["systems"][0]["checked"], "edsm+spansh")
        self.assertEqual(checked["unchecked"], 0)

    def test_answers_are_kept_for_live_refresh(self):
        cache = Path(tempfile.mkdtemp()) / "checks.json"
        run = lambda fetchers: unrecorded.check_by_id64(
            unrecorded.find(CENTRE, 12, _edsm(0, 1, 4), set(), "complete", {}, set(), []),
            cache, ["edsm", "spansh"], fetchers)
        run({"edsm": lambda ids: set(), "spansh": lambda ids: set()})
        later = run(None)                       # no network now
        self.assertEqual((later["total"], later["unchecked"]), (2, 0))

    def test_one_database_answering_is_not_enough(self):
        def boom(ids):
            raise OSError("timed out")
        out = unrecorded.check_by_id64(
            unrecorded.find(CENTRE, 12, _edsm(0, 1, 4), set(), "complete", {}, set(), []),
            Path(tempfile.mkdtemp()) / "c.json", ["edsm", "spansh"],
            {"edsm": lambda ids: set(), "spansh": boom})
        self.assertTrue(out["check_failed"])
        self.assertEqual((out["total"], out["unchecked"]), (0, 2))

    def test_cube_wholly_outside_the_sweep_is_ignored(self):
        far = {"x": CX + 200, "y": CY, "z": CZ}
        out = _find(edsm=_edsm(0, 1, 4), centre=far, has={"edsm": set(), "spansh": set()})
        self.assertEqual((out["total"], out["asked"]), (0, []))

    def test_boxel_with_a_catalogue_star_is_not_judged(self):
        rows = _edsm(0, 4)
        rows[0]["name"] = "HIP 12345"
        out = _find(edsm=rows)
        self.assertEqual(out["total"], 0)
        self.assertEqual(out["boxels_hand"], 1)

    def test_every_source_rules_a_gap_out(self):
        two, three = id64.sibling_id64(BASE, 2), id64.sibling_id64(BASE, 3)
        local = {"Mine": {"system_address": three}}
        out = _find(edsm=_edsm(0, 4), spansh={str(two)}, local=local,
                    dump={id64.sibling_id64(BASE, 1)})
        self.assertEqual(out["total"], 0)

    def test_a_lone_member_proves_no_roster(self):
        self.assertEqual(_find(edsm=_edsm(0))["total"], 0)


class CubeGrid(unittest.TestCase):
    def test_grid_holds_every_cube_any_point_of_the_sphere_lies_in(self):
        import random
        rnd = random.Random(7)
        grid = unrecorded.cubes_in_range((CX, CY, CZ), 30)
        for _ in range(3000):
            while True:
                p = [rnd.uniform(-30, 30) for _ in range(3)]
                if sum(v * v for v in p) <= 900:
                    break
            pt = (CX + p[0], CY + p[1], CZ + p[2])
            for m in range(8):
                self.assertIn(id64.boxel_at_coords(pt, m), grid)
        self.assertTrue(all(near <= 30 for near, _ in grid.values()))

    def test_every_cube_is_counted_once_by_what_is_known(self):
        out = _find(edsm=_edsm(0, 1, 4))
        for mc, c in out["cubes"].items():
            self.assertEqual(c["in_range"], c["empty"] + c["single"] + c["hand"] + c["judged"], mc)
        self.assertEqual(out["cubes"]["b"]["judged"], 1)
        self.assertGreater(out["cubes"]["a"]["empty"], 400)


class PlottedTier(unittest.TestCase):
    def hop(self, cls="N", n2=7):
        return {"name": "Byua Auwsy OM-Q b46-7", "id64": id64.sibling_id64(BASE, n2),
                "pos": [CX + 3, CY, CZ + 4], "star_class": cls}

    def test_plotted_hop_gets_exact_distance_and_ranks_by_its_class(self):
        out = _find(edsm=_edsm(0, 1, 2, 3, 4, 5, 6), plotted=[self.hop()])
        top = out["systems"][0]
        self.assertEqual(top["tier"], "plotted")
        self.assertTrue(top["exact"])
        self.assertEqual(top["dist_min"], 5.0)
        self.assertEqual(top["star_class"], "N")

    def test_plotted_hop_proves_the_roster_below_it(self):
        out = _find(edsm=_edsm(0, 1), plotted=[self.hop(cls="M")])
        gaps = sorted(id64.boxel_n2(r["id64"]) for r in out["systems"] if r["tier"] == "gap")
        self.assertEqual(gaps, [2, 3, 4, 5, 6])

    def test_plotted_hop_someone_has_is_not_listed(self):
        hop = self.hop()
        out = _find(edsm=_edsm(0) + [{"id64": hop["id64"], "name": hop["name"]}], plotted=[hop])
        self.assertFalse([r for r in out["systems"] if r["tier"] == "plotted"])


class NavRouteFile(unittest.TestCase):
    def test_reads_route_and_tolerates_cleared_or_missing(self):
        d = Path(tempfile.mkdtemp())
        self.assertEqual(unrecorded.read_navroute(d), [])
        (d / "NavRoute.json").write_text(json.dumps({"event": "NavRouteClear", "Route": []}))
        self.assertEqual(unrecorded.read_navroute(d), [])
        (d / "NavRoute.json").write_text(json.dumps({"event": "NavRoute", "Route": [
            {"StarSystem": "A", "SystemAddress": 5, "StarPos": [1, 2, 3], "StarClass": "K"},
            {"StarSystem": "broken"}]}))
        self.assertEqual(unrecorded.read_navroute(d),
                         [{"name": "A", "id64": 5, "pos": [1.0, 2.0, 3.0], "star_class": "K"}])


class Ledger(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "userdata" / "ledger.json"

    def test_route_is_kept_until_you_have_a_record(self):
        hop = {"name": "A", "id64": 5, "pos": [0, 0, 0], "star_class": "K"}
        unrecorded.remember_plotted(self.path, [hop])
        self.assertEqual(unrecorded.remember_plotted(self.path, []), [hop])   # route cleared
        unrecorded.settle(self.path, {"systems": []}, {"A": {"system_address": 5}})
        self.assertEqual(unrecorded.remember_plotted(self.path, []), [])

    def test_arrival_settles_and_counts_hit_rate(self):
        listing = _find(edsm=_edsm(0, 1, 5))
        a2, a3, a4 = (id64.sibling_id64(BASE, k) for k in (2, 3, 4))
        led = unrecorded.settle(self.path, listing, {})
        self.assertEqual((led["first"], led["known"], led["open"]), (0, 0, 3))

        local = {"two": {"system_address": a2, "first_discovery": True},
                 "three": {"system_address": a3, "first_discovery": False},
                 "four": {"system_address": a4, "first_discovery": None}}  # cache-only visit
        led = unrecorded.settle(self.path, {"systems": []}, local)
        self.assertEqual((led["first"], led["known"], led["open"]), (1, 1, 1))
        self.assertEqual(led["hit_rate"][0]["region"], "The Veils")
        outcomes = {e["id64"]: e["outcome"] for e in led["recent"]}
        self.assertEqual(outcomes, {a2: "first", a3: "known"})


# --- Estimated tier -------------------------------------------------------------

import unrecorded_estimate as est


def _inside_b_cubes(radius=50):
    return sorted(b for b, (near, far) in unrecorded.cubes_in_range((CX, CY, CZ), radius).items()
                  if b & 7 == 1 and far <= radius)


def _area(roster, holes=0):
    """EDSM rows for every b cube wholly inside: slots 0..roster-1 of each,
    with the first ``holes`` slots of each cube missing (unrecorded)."""
    rows = []
    for b in _inside_b_cubes():
        for k in range(holes, roster):
            a = id64.sibling_id64(b, k)
            rows.append({"id64": a, "name": f"Byua Auwsy OM-Q b46-{k}"})
    return rows


class EstimateMaths(unittest.TestCase):
    def test_too_few_cubes_reaching_a_slot_gives_no_chance(self):
        m = {"rosters": [1, 1, 5, 5], "occupancy": 1.0, "n": 4, "basis": "inside"}
        self.assertEqual(est.chance(m, 5, 5), 0.0)            # none reaches 5
        self.assertEqual(est.chance(m, 3, 3), 0.0)            # only two reach 3

    def test_chance_is_smoothed_and_never_certain(self):
        m = {"rosters": [10] * 20, "occupancy": 1.0, "n": 20, "basis": "inside"}
        q = est.chance(m, 5, 5)
        self.assertGreater(q, 0.9)
        self.assertLess(q, 1.0)

    def test_full_coverage_means_a_missing_slot_is_empty_space(self):
        self.assertEqual(est.posterior(0.9, 0.0), 0.0)
        self.assertAlmostEqual(est.posterior(0.9, 1.0), 0.9)
        self.assertLess(est.posterior(0.9, 0.05), 0.35)

    def test_coverage_needs_enough_slots(self):
        self.assertIsNone(est.coverage(9, 3))
        self.assertAlmostEqual(est.coverage(99, 49), 0.495)


class EstimatedTier(unittest.TestCase):
    def test_well_recorded_area_estimates_nothing(self):
        # Every b cube holds slots 0..2, all recorded: no gaps, coverage ~100%.
        out = _find(edsm=_area(3), has={"edsm": set(), "spansh": set()})
        self.assertEqual(out["estimated"], [])

    def test_poorly_recorded_area_estimates_the_next_slot_separately(self):
        # Cubes hold 0..5 but slots 0..2 are unrecorded everywhere: a 50% gap rate.
        rows = _area(6, holes=3)
        # One cube stops early at slot 3, the others go to 5.
        short = _inside_b_cubes()[0]
        rows = [r for r in rows if not (id64.boxel_base(r["id64"]) == short and id64.boxel_n2(r["id64"]) > 3)]
        out = _find(edsm=rows, has={"edsm": set(), "spansh": set()})
        self.assertTrue(all(r["tier"] != "estimated" for r in out["systems"]))
        est_rows = [r for r in out["estimated"] if id64.boxel_base(r["id64"]) == short]
        self.assertEqual(len(est_rows), 1)
        row = est_rows[0]
        self.assertEqual(id64.boxel_n2(row["id64"]), 4)
        self.assertGreater(row["chance"], 0.3)
        self.assertLess(row["chance"], 1.0)
        self.assertIn("missing from the databases", row["basis"])

    def test_check_finding_a_higher_slot_turns_estimates_into_proof(self):
        cb = {"base": BASE, "near": 0.0, "far": 30.0, "inside": False, "top": 1,
              "hand": False, "slots": [2, 3, 4, 5]}
        model = {"rosters": [8] * 10, "occupancy": 1.0, "n": 10, "basis": "inside"}
        known = {_sib(4)}
        state = lambda a: "known" if a in known else "absent"
        gaps, known_slots, nxt, open_ = est.resolve(cb, model, state)
        self.assertEqual((gaps, known_slots, open_), ([2, 3], [4], False))
        self.assertEqual(nxt["slot"], 5)


class EstimatedLedger(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "ledger.json"
        self.row = {"id64": _sib(9), "name": "Byua Auwsy OM-Q b46-9", "tier": "estimated",
                    "mass_code": "b", "chance": 0.6, "region": "The Veils"}

    def test_estimates_score_apart_from_the_proven_tier(self):
        unrecorded.settle(self.path, {"systems": [], "estimated": [self.row]}, {})
        self.assertTrue(unrecorded.mark_absent(self.path, _sib(9)))
        led = unrecorded.settle(self.path, {"systems": []}, {})
        self.assertEqual((led["first"], led["known"], led["open"]), (0, 0, 0))
        e = led["estimated"]
        self.assertEqual((e["absent"], e["settled"], e["expected"]), (1, 1, 0.6))

    def test_a_visit_overrides_a_mistaken_not_there(self):
        unrecorded.settle(self.path, {"systems": [], "estimated": [self.row]}, {})
        unrecorded.mark_absent(self.path, _sib(9))
        led = unrecorded.settle(self.path, {"systems": []},
                                {"x": {"system_address": _sib(9), "first_discovery": True}})
        self.assertEqual((led["estimated"]["first"], led["estimated"]["absent"]), (1, 0))
        self.assertFalse(unrecorded.mark_absent(self.path, _sib(9)))   # a visit is final


if __name__ == "__main__":
    unittest.main()
