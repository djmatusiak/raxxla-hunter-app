"""Leftovers: what somebody else found and never came back to probe.

The bug behind this module. Thailooe YP-X e1-17 is 41 bodies, every one of them
carrying another commander's discovery flag, and not one ever probed. The app
had all three facts — `was_discovered`, `was_mapped`, and the parser's exact
`value_if_mapped` — and reported none of them: the System Info panel printed the
0.42M the system is worth as it stands under a caption reading "full scan + map",
while the 4.15M it pays once probed, and the 3.73M of unclaimed first-mapped
bonus inside it, went unmentioned everywhere in the app.

What is guarded here:

* the two totals stay distinct (as it stands vs. once probed), because collapsing
  them is exactly what hid the money;
* "unprobed" means *by anyone* — a body you mapped yourself is claimed, and so is
  one somebody else mapped;
* your own discoveries stay out of the list, so a handful of genuine leftovers
  can't be buried under your unfinished business;
* biology only counts as unseen where no probe has been fired, since a DSS scan
  is the only thing that reveals a genus.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import claims


def body(**kw):
    """A body as the parser records it: somebody else's find, never probed."""
    b = {"was_discovered": True, "was_mapped": False, "mapped": False,
         "planet_class": "High metal content body",
         "value_est": 24_869, "value_if_mapped": 251_671}
    b.update(kw)
    return b


def system(*bodies, **kw):
    rec = {"first_discovery": False, "star_pos": [0, 0, 0], "dist_from_sol": 5272.8,
           "bodies": {str(i): b for i, b in enumerate(bodies)}}
    rec.update(kw)
    return rec


class TestSystemClaims(unittest.TestCase):

    def test_the_two_totals_are_different_numbers(self):
        """The whole find: 0.42M as it stands, 4.15M once probed."""
        c = claims.system_claims(system(
            body(value_est=1_287, value_if_mapped=1_287),   # the arrival star
            *[body() for _ in range(40)]))
        self.assertEqual(c["value_now"], 1_287 + 24_869 * 40)
        self.assertEqual(c["value_mapped"], 1_287 + 251_671 * 40)
        self.assertEqual(c["unmapped"], 41)

    def test_the_gap_is_the_unclaimed_first_mapped_bonus(self):
        c = claims.system_claims(system(body(), body()))
        self.assertEqual(c["unmapped_value"], (251_671 - 24_869) * 2)
        self.assertEqual(c["unmapped_value"],
                         c["value_mapped"] - c["value_now"])

    def test_a_body_someone_already_probed_is_not_going_spare(self):
        c = claims.system_claims(system(body(was_mapped=True)))
        self.assertEqual(c["unmapped"], 0)
        self.assertEqual(c["unmapped_value"], 0)
        # …but it still counts towards what the system is worth.
        self.assertEqual(c["value_mapped"], 251_671)

    def test_a_body_you_probed_yourself_is_claimed(self):
        """was_mapped stays False forever — `mapped` is what says you did it."""
        self.assertEqual(claims.system_claims(system(body(mapped=True)))["unmapped"], 0)

    def test_a_star_is_worth_the_same_either_way(self):
        c = claims.system_claims(system(body(value_est=1_287, value_if_mapped=1_287)))
        self.assertEqual(c["unmapped_value"], 0)
        self.assertEqual(c["value_now"], c["value_mapped"])

    def test_a_body_with_no_if_mapped_value_does_not_invent_one(self):
        c = claims.system_claims(system(body(value_if_mapped=None)))
        self.assertEqual(c["value_mapped"], 24_869)
        self.assertEqual(c["unmapped_value"], 0)


class TestUnseenBiology(unittest.TestCase):
    """Genera come from a DSS probe, so unprobed = nobody has seen it."""

    def test_counts_signals_on_bodies_nobody_has_probed(self):
        c = claims.system_claims(system(
            body(biological_count=1), body(biological_count=3), body()))
        self.assertEqual(c["bio_unprobed"], 2)
        self.assertEqual(c["bio_signals"], 4)

    def test_a_probed_body_biology_is_public_and_not_counted(self):
        c = claims.system_claims(system(body(biological_count=2, was_mapped=True)))
        self.assertEqual(c["bio_unprobed"], 0)
        self.assertEqual(c["bio_signals"], 0)

    def test_genera_present_counts_when_the_signal_total_is_missing(self):
        c = claims.system_claims(system(body(genera_present=["Bacterium", "Tussock"])))
        self.assertEqual(c["bio_signals"], 2)


class TestLeftoversList(unittest.TestCase):

    def test_your_own_unfinished_systems_still_qualify(self):
        # first_discovery no longer gates inclusion — a system you found
        # yourself with unmapped bodies is exactly as much of a to-do as one
        # someone else found. `first_discovery` rides along as an FYI only.
        systems = {"Yours": system(body(), first_discovery=True),
                   "Theirs": system(body())}
        names = {r["name"] for r in claims.leftovers(systems)}
        self.assertEqual(names, {"Yours", "Theirs"})
        by_name = {r["name"]: r for r in claims.leftovers(systems)}
        self.assertTrue(by_name["Yours"]["first_discovery"])
        self.assertFalse(by_name["Theirs"]["first_discovery"])

    def test_a_system_with_nothing_left_is_omitted(self):
        systems = {"Picked over": system(body(was_mapped=True))}
        self.assertEqual(claims.leftovers(systems), [])

    def test_an_unknown_discoverer_still_qualifies(self):
        """first_discovery is None when the arrival star was never scanned. The
        probes are still unfired, which is the claim being made."""
        systems = {"Unknown": system(body(), first_discovery=None)}
        self.assertEqual(len(claims.leftovers(systems)), 1)

    def test_richest_first(self):
        systems = {"Poor": system(body()),
                   "Rich": system(body(), body(), body())}
        self.assertEqual([r["name"] for r in claims.leftovers(systems)],
                         ["Rich", "Poor"])

    def test_distance_from_where_you_are_now(self):
        systems = {"Far": system(body(), star_pos=[0, 0, 100]),
                   "Near": system(body(), star_pos=[0, 0, 10])}
        rows = {r["name"]: r for r in claims.leftovers(systems, origin=[0, 0, 0])}
        self.assertEqual(rows["Near"]["dist_from_here"], 10.0)
        self.assertEqual(rows["Far"]["dist_from_here"], 100.0)

    def test_no_origin_leaves_the_distance_blank_rather_than_zero(self):
        rows = claims.leftovers({"A": system(body())})
        self.assertIsNone(rows[0]["dist_from_here"])

    def test_a_system_with_no_recorded_position_does_not_crash(self):
        rows = claims.leftovers({"A": system(body(), star_pos=None)}, origin=[0, 0, 0])
        self.assertIsNone(rows[0]["dist_from_here"])

    def test_min_value_filters_the_small_change(self):
        systems = {"Small": system(body(value_est=1_000, value_if_mapped=1_100)),
                   "Big": system(body())}
        rows = claims.leftovers(systems, min_value=100_000)
        self.assertEqual([r["name"] for r in rows], ["Big"])


class TestSummary(unittest.TestCase):

    def test_totals_the_whole_pile(self):
        systems = {"A": system(body(biological_count=2)), "B": system(body(), body())}
        s = claims.summary(claims.leftovers(systems, origin=[0, 0, 0]))
        self.assertEqual(s["systems"], 2)
        self.assertEqual(s["bodies"], 3)
        self.assertEqual(s["value"], (251_671 - 24_869) * 3)
        self.assertEqual(s["bio_bodies"], 1)
        self.assertEqual(s["bio_signals"], 2)
        self.assertEqual(s["nearest"], 0.0)

    def test_an_empty_pile_reports_no_nearest_rather_than_crashing(self):
        self.assertIsNone(claims.summary([])["nearest"])


class TestOnlyProbeableBodiesCount(unittest.TestCase):
    """Stars and belt clusters report `was_mapped: False` forever, because nobody
    can ever map them. Counting those as "nobody has probed this" padded a real
    save's Leftovers count with 1,282 stars and 1,779 belt clusters out of 5,138
    — one system reporting "5 bodies nobody has probed" when all five were its
    stars and there was nothing there to probe."""

    def test_a_star_is_not_an_unprobed_body(self):
        star = body(star_type="B", planet_class=None)
        self.assertFalse(claims.is_probeable(star))
        self.assertFalse(claims.probe_open(star))
        self.assertEqual(claims.system_claims(system(star))["unmapped"], 0)

    def test_a_belt_cluster_is_not_either(self):
        self.assertFalse(claims.probe_open(body(name="A Belt Cluster 1", planet_class=None)))

    def test_a_ring_is_not_either(self):
        """Ring maps reveal hotspots, not cartographic value — there is no
        first-mapped bonus to leave lying there."""
        self.assertFalse(claims.probe_open(body(name="1 A Ring", planet_class=None)))

    def test_a_planet_still_counts(self):
        self.assertTrue(claims.probe_open(body()))


class TestFirstDiscoveryIsNotJustWasDiscovered(unittest.TestCase):
    """`was_discovered is False` credited a real save with 359 first-discoveries
    it did not have, **including Founders World**. In charted space Elite reports
    it for bodies no commander ever discovered."""

    def test_the_impossible_pair_is_charted_space_not_your_find(self):
        """Unmapped-by-nobody and mapped at the same time: 248 such bodies in the
        bubble, 0 in 1,672 deep-space ones. Perfect separation."""
        self.assertFalse(claims.first_discovered_by_you(
            body(was_discovered=False, was_mapped=True)))

    def test_a_genuine_deep_space_find_still_counts(self):
        self.assertTrue(claims.first_discovered_by_you(
            body(was_discovered=False, was_mapped=False)))

    def test_someone_elses_find_is_not_yours(self):
        self.assertFalse(claims.first_discovered_by_you(body(was_discovered=True)))

    def test_an_unscanned_body_claims_nothing(self):
        self.assertFalse(claims.first_discovered_by_you(body(was_discovered=None)))

    def test_a_find_you_died_before_selling_is_not_a_claim(self):
        """Exploration data lives in the ship until Universal Cartographics has
        it. Blow the ship up and the body reverts to unclaimed for everyone."""
        self.assertFalse(claims.first_discovered_by_you(
            body(was_discovered=False, was_mapped=False, scan_lost=True)))


class TestDeathReturnsBodiesToThePile(unittest.TestCase):

    def test_a_map_you_died_before_selling_is_open_again(self):
        """You probed it, then lost the ship. Nobody holds first-mapped now."""
        lost = body(mapped=True, map_lost=True)
        self.assertTrue(claims.probe_open(lost))
        self.assertEqual(claims.system_claims(system(lost))["unmapped"], 1)

    def test_a_map_you_banked_is_still_yours(self):
        self.assertFalse(claims.probe_open(body(mapped=True, map_lost=False)))


class TestChartedSpaceClaimsNothing(unittest.TestCase):
    """*"It's showing me as first discoverer of Earth and Alpha Centauri."*

    Every body in charted space reports `WasDiscovered: false`, because no
    *commander* discovered them. The impossible-pair tell alone is not enough:
    it cannot fire on a star (no star is ever mapped) and it does not fire in Sol
    at all, where all 40 bodies read unmapped-by-nobody.
    """

    def test_population_marks_a_system_as_charted(self):
        sol = system(body(was_discovered=False, was_mapped=False), population=18_320_926_115)
        self.assertTrue(claims.is_charted_space(sol))

    def test_sol_is_caught_even_though_no_body_shows_the_impossible_pair(self):
        sol = system(*[body(was_discovered=False, was_mapped=False) for _ in range(40)],
                     population=18_320_926_115)
        self.assertTrue(claims.is_charted_space(sol))
        for b in sol["bodies"].values():
            b["charted_space"] = True
        self.assertEqual(sum(1 for b in sol["bodies"].values()
                             if claims.first_discovered_by_you(b)), 0)

    def test_the_stars_of_a_populated_system_are_caught_too(self):
        """Alpha Centauri leaked exactly here: 3 stars, and a star can never
        form the impossible pair."""
        star = body(was_discovered=False, was_mapped=False, planet_class=None,
                    star_type="G", charted_space=True)
        self.assertFalse(claims.first_discovered_by_you(star))

    def test_the_impossible_pair_still_catches_an_unpopulated_charted_system(self):
        rec = system(body(was_discovered=False, was_mapped=True), population=0)
        self.assertTrue(claims.is_charted_space(rec))

    def test_deep_space_is_not_charted(self):
        rec = system(body(was_discovered=False, was_mapped=False), population=0)
        self.assertFalse(claims.is_charted_space(rec))
        self.assertTrue(claims.first_discovered_by_you(next(iter(rec["bodies"].values()))))


class TestBodyIsFourDifferentThings(unittest.TestCase):
    """Nyeakaa IU-M b8-0 read **"4 bodies · 4 mapped · 4 unsold"** for a system
    whose four bodies are one M star and three belt clusters. Nothing there was
    scanned, nothing could be probed, nothing could be sold."""

    @staticmethod
    def star(**kw):
        return body(star_type="M", planet_class=None, **kw)

    @staticmethod
    def belt(**kw):
        return body(name="A Belt Cluster 1", star_type=None, planet_class=None, **kw)

    def test_a_star_is_not_a_planet(self):
        self.assertTrue(claims.is_star(self.star()))
        self.assertFalse(claims.is_planet(self.star()))
        self.assertFalse(claims.is_belt(self.star()))

    def test_a_belt_cluster_is_neither(self):
        self.assertTrue(claims.is_belt(self.belt()))
        self.assertFalse(claims.is_star(self.belt()))
        self.assertFalse(claims.is_planet(self.belt()))

    def test_gas_giants_split_from_terrestrials(self):
        gg = body(planet_class="Sudarsky class I gas giant")
        rock = body(planet_class="High metal content body")
        self.assertTrue(claims.is_gas_giant(gg))
        self.assertFalse(claims.is_terrestrial(gg))
        self.assertTrue(claims.is_terrestrial(rock))
        self.assertFalse(claims.is_gas_giant(rock))

    def test_a_water_giant_is_a_giant(self):
        self.assertTrue(claims.is_gas_giant(body(planet_class="Water giant")))

    def test_the_nyeakaa_census(self):
        rec = system(self.star(), self.belt(), self.belt(), self.belt())
        self.assertEqual(claims.census(rec),
                         {"stars": 1, "terrestrial": 0, "gas_giants": 0,
                          "belts": 3, "planets": 0})

    def test_nothing_in_nyeakaa_is_claimable(self):
        rec = system(self.star(), self.belt(), self.belt(), self.belt())
        self.assertEqual(claims.system_claims(rec)["unmapped"], 0)


if __name__ == "__main__":
    unittest.main()
