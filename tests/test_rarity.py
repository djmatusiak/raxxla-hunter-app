"""Notable finds: a count of real things, not a rating, and no false positives.

Two bugs this pins, both the same shape — a detector firing on something common
and dressing it up as rare:

* "shared barycentre" flagged any 3+ bodies on a common barycentre, which is
  just multi-star architecture. In a real save, 44 of 51 such groups were stars
  orbiting more than 500 Ls apart — "a system with three suns", not a sight.
  Replaced with multiple-compact-remnants (2+ black holes or neutron stars),
  which is genuinely rare (2 systems in the same save).

* Every star with an asteroid belt was counted as "ringed". The belt filter
  tested `class or name`, and a belt's class is an ordinary composition
  ("Rocky") so the check short-circuited before ever seeing the "... A Belt"
  name. That inflated ringed-star finds from 18 real rings to 296.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import rarity_detectors as rd


def cats(findings):
    return {f.category for f in findings}


class TestBeltsAreNotRings(unittest.TestCase):

    def test_asteroid_belt_on_a_star_is_not_a_ring(self):
        """The exact real-world shape: belt class is a composition, name ends
        'A Belt'. Testing class-or-name missed the name entirely."""
        star = {"star_type": "M",
                "rings": [{"name": "Sys A Belt", "class": "Rocky"}]}
        self.assertNotIn("ringed_star", cats(rd.detect_body(star)))

    def test_metal_rich_belt_is_still_a_belt(self):
        star = {"star_type": "G",
                "rings": [{"name": "Sys A Belt", "class": "Metal Rich"}]}
        self.assertNotIn("ringed_star", cats(rd.detect_body(star)))

    def test_a_true_ring_still_counts(self):
        star = {"star_type": "Y",
                "rings": [{"name": "Sys 2 A Ring", "class": "Rocky"}]}
        self.assertIn("ringed_star", cats(rd.detect_body(star)))


class TestMultiCompact(unittest.TestCase):

    def test_two_black_holes(self):
        sysrec = {"bodies": {"1": {"star_type": "H"}, "2": {"star_type": "H"}}}
        self.assertIn("multi_compact", cats(rd.detect_system(sysrec)))

    def test_two_neutron_stars(self):
        sysrec = {"bodies": {"1": {"star_type": "N"}, "2": {"star_type": "N"}}}
        self.assertIn("multi_compact", cats(rd.detect_system(sysrec)))

    def test_one_of_each_is_not_flagged(self):
        """One black hole and one neutron star is not 'multiple' of either."""
        sysrec = {"bodies": {"1": {"star_type": "H"}, "2": {"star_type": "N"}}}
        self.assertNotIn("multi_compact", cats(rd.detect_system(sysrec)))


class TestStellarNursery(unittest.TestCase):
    """A crowd of protostars is the configuration; one or two is just a star."""

    @staticmethod
    def _sys(tts, aebe=0):
        bodies = {str(i): {"star_type": "TTS"} for i in range(tts)}
        for i in range(aebe):
            bodies[f"a{i}"] = {"star_type": "AeBe"}
        return {"bodies": bodies}

    def test_nine_t_tauri_under_a_herbig(self):
        """Thailooe YP-X e1-4, the find this detector was written for."""
        f = [x for x in rd.detect_system(self._sys(9, aebe=1))
             if x.category == "stellar_nursery"]
        self.assertEqual(len(f), 1)
        self.assertIn("9 T Tauri", f[0].detail)
        self.assertIn("Herbig Ae/Be", f[0].detail)

    def test_three_t_tauri_need_the_herbig(self):
        self.assertIn("stellar_nursery", cats(rd.detect_system(self._sys(3, aebe=1))))
        self.assertNotIn("stellar_nursery", cats(rd.detect_system(self._sys(3))))

    def test_four_t_tauri_stand_alone(self):
        """Bleae Thua DA-A e4 — B primary, four T Tauri, a class III gas giant.
        The threshold was 5 and missed it by one star. In a 3,546-system save the
        T-Tauri counts run 1:10, 2:4, 3:2, 4:3, then nothing until 9 and 10, so
        four is where the crowd starts."""
        self.assertIn("stellar_nursery", cats(rd.detect_system(self._sys(4))))

    def test_three_t_tauri_alone_are_still_not_a_crowd(self):
        self.assertNotIn("stellar_nursery", cats(rd.detect_system(self._sys(3))))

    def test_a_lone_t_tauri_pair_is_not_a_nursery(self):
        """11 of 16 T-Tauri systems in a real save are singles or pairs."""
        self.assertNotIn("stellar_nursery", cats(rd.detect_system(self._sys(2))))

    def test_a_lone_herbig_is_not_a_nursery(self):
        """The body is still rare — that's herbig_aebe's job, not this one."""
        self.assertNotIn("stellar_nursery", cats(rd.detect_system(self._sys(0, aebe=1))))

    def test_the_herbig_body_find_still_fires_alongside(self):
        """Configuration and body are separate facts; neither suppresses the other."""
        found = cats(rd.scan_record(self._sys(9, aebe=1)))
        self.assertIn("stellar_nursery", found)
        self.assertIn("herbig_aebe", found)


class TestProtostarPair(unittest.TestCase):
    """Thailooe YE-A g2: an O-type primary with T Tauri paired to class V, class V
    and class IV giants on shared barycentres. 5 pairs across 2 systems in a
    3,546-system save, four of them in that one system."""

    @staticmethod
    def _sys(*groups):
        bodies, i = {}, 0
        for gid, members in enumerate(groups):
            for m in members:
                bodies[str(i)] = dict(m, parents=[{"Null": gid}])
                i += 1
        return {"bodies": bodies}

    def test_a_protostar_sharing_a_barycentre_with_a_giant(self):
        f = [x for x in rd.detect_system(self._sys(
            [{"star_type": "TTS"}, {"planet_class": "Sudarsky class V gas giant"}]))
            if x.category == "protostar_pair"]
        self.assertEqual(len(f), 1)
        self.assertIn("class V gas giant", f[0].detail)

    def test_several_pairs_are_named_by_count(self):
        f = [x for x in rd.detect_system(self._sys(
            [{"star_type": "TTS"}, {"planet_class": "Sudarsky class V gas giant"}],
            [{"star_type": "TTS"}, {"planet_class": "Sudarsky class IV gas giant"}]))
            if x.category == "protostar_pair"]
        self.assertIn("2 protostars", f[0].detail)

    def test_a_protostar_with_a_rocky_partner_is_not_it(self):
        self.assertNotIn("protostar_pair", cats(rd.detect_system(self._sys(
            [{"star_type": "TTS"}, {"planet_class": "High metal content body"}]))))

    def test_a_giant_merely_orbiting_the_protostar_is_not_it(self):
        """Different barycentres — the giant orbits, it is not a partner."""
        self.assertNotIn("protostar_pair", cats(rd.detect_system(self._sys(
            [{"star_type": "TTS"}], [{"planet_class": "Sudarsky class V gas giant"}]))))

    def test_an_ordinary_star_with_a_giant_partner_is_not_it(self):
        self.assertNotIn("protostar_pair", cats(rd.detect_system(self._sys(
            [{"star_type": "M"}, {"planet_class": "Sudarsky class V gas giant"}]))))


class TestHeliumGiants(unittest.TestCase):
    """Neither class appears once in 5,579 scanned bodies, where the rarest class
    held is a water giant at 1 in 1,115."""

    def test_the_two_classes_are_scored_apart(self):
        plain = rd.detect_body({"planet_class": "Helium gas giant"})
        rich = rd.detect_body({"planet_class": "Helium rich gas giant"})
        self.assertEqual(plain[0].category, "helium_gas_giant")
        self.assertEqual(rich[0].category, "helium_rich_giant")
        self.assertGreater(plain[0].weight, rich[0].weight)

    def test_a_water_giant_with_life_outranks_a_plain_one(self):
        life = rd.detect_body({"planet_class": "Water giant with life"})
        plain = rd.detect_body({"planet_class": "Water giant"})
        self.assertEqual(life[0].category, "water_giant_life")
        self.assertEqual(plain[0].category, "water_giant")
        self.assertGreater(life[0].weight, plain[0].weight)


class TestHeliumHint(unittest.TestCase):
    """Across 464 distinct gas giants the helium fraction runs a median of 26.4%
    and tops out at 31.46%, with nothing above 32% — that ceiling is the class
    boundary, and a giant just under it is a pointer, not a prize."""

    @staticmethod
    def _giant(he, cls="Sudarsky class III gas giant"):
        return {"planet_class": cls,
                "atmosphere_composition": [{"Name": "Hydrogen", "Percent": 100 - he},
                                           {"Name": "Helium", "Percent": he}]}

    def test_a_giant_just_under_the_cutoff_is_flagged(self):
        f = [x for x in rd.detect_body(self._giant(31.46)) if x.category == "helium_hint"]
        self.assertEqual(len(f), 1)
        self.assertIn("31.5% helium", f[0].detail)

    def test_an_ordinary_giant_is_not(self):
        self.assertNotIn("helium_hint", cats(rd.detect_body(self._giant(26.4))))

    def test_an_ICY_body_full_of_helium_is_not(self):
        """Without the gas-giant gate this fired 431 times on icy and rocky
        bodies, which routinely carry 85-98% helium atmospheres — a completely
        different fact, and it buried the five giants that mattered."""
        icy = self._giant(97.6, cls="Icy body")
        self.assertNotIn("helium_hint", cats(rd.detect_body(icy)))

    def test_a_real_helium_giant_does_not_also_get_the_hint(self):
        found = cats(rd.detect_body(self._giant(80, cls="Helium rich gas giant")))
        self.assertIn("helium_rich_giant", found)
        self.assertNotIn("helium_hint", found)


class TestArchitectureIsNotNotable(unittest.TestCase):

    def test_three_stars_on_a_barycentre_are_not_notable(self):
        """The false positive that started this: three suns is a system, not a
        sight. Nothing about a shared barycentre alone is flagged."""
        tri = {"bodies": {str(i): {"star_type": "M", "parents": [{"Null": 0}]}
                          for i in range(3)}}
        self.assertEqual(rd.detect_system(tri), [])

    def test_shared_barycentre_category_is_gone(self):
        """Guard against it creeping back under the old name."""
        big = {"bodies": {str(i): {"planet_class": "Icy body",
                                   "parents": [{"Null": 9}]} for i in range(5)}}
        self.assertNotIn("shared_barycentre", cats(rd.detect_system(big)))


class TestEDAstroCriteria(unittest.TestCase):
    """Detectors aligned to EDAstro/GEC's own per-body notable tags (from the
    'Collection of Wonders' POI page). Close Orbit and Wide Ring now have their
    own classes below. **Uncommon Secondary Star** is the one still absent: it
    needs a trustworthy "which star is the primary" test, and the obvious
    `body_id == 0` assumption returned zero, so it stays out rather than being
    approximated."""

    def test_fast_orbit_flags_a_short_period(self):
        body = {"planet_class": "Icy body", "orbital_period": 5.6 * 3600}
        self.assertIn("fast_orbit", cats(rd.detect_body(body)))

    def test_a_normal_orbit_is_not_fast(self):
        body = {"planet_class": "Icy body", "orbital_period": 40 * 24 * 3600}
        self.assertNotIn("fast_orbit", cats(rd.detect_body(body)))

    def test_missing_period_is_not_fast(self):
        self.assertNotIn("fast_orbit", cats(rd.detect_body({"planet_class": "Icy body"})))

    def test_ringed_neutron_star_is_its_own_notable(self):
        ns = {"star_type": "N", "rings": [{"name": "Sys A Ring", "class": "Rocky"}]}
        c = cats(rd.detect_body(ns))
        self.assertIn("ringed_compact", c)
        self.assertNotIn("ringed_star", c)   # not double-counted

    def test_ringed_black_hole_and_white_dwarf(self):
        for st in ("H", "DA"):
            body = {"star_type": st, "rings": [{"name": "Sys A Ring", "class": "Icy"}]}
            self.assertIn("ringed_compact", cats(rd.detect_body(body)), st)

    def test_ordinary_ringed_star_stays_ringed_star(self):
        m = {"star_type": "M", "rings": [{"name": "Sys A Ring", "class": "Rocky"}]}
        self.assertIn("ringed_star", cats(rd.detect_body(m)))
        self.assertNotIn("ringed_compact", cats(rd.detect_body(m)))


class TestCompactFastOrbit(unittest.TestCase):
    """A body racing a collapsed star.

    This detector is the reason `_bodies_by_id` exists. An earlier attempt joined
    each body to its parent via ``body["body_id"]`` — a field the parser leaves
    ``None`` on every body, while the id lives in the ``bodies`` dict *key*. The
    join matched nothing, the detector reported zero, and zero was mistaken for
    "the data can't support this". These tests pin the join, not just the
    threshold.
    """

    def _sys(self, parent_type, period, **body):
        b = {"orbital_period": period, "parents": [{"Null": 1}, {"Star": 0}]}
        b.update(body)
        return {"bodies": {"0": {"star_type": parent_type}, "5": b}}

    def test_fires_for_a_world_racing_a_neutron_star(self):
        c = cats(rd.detect_system(self._sys("N", 6 * 3600)))
        self.assertIn("compact_fast_orbit", c)

    def test_black_hole_and_white_dwarf_parents_also_count(self):
        for st in ("H", "DA", "DAZ"):
            c = cats(rd.detect_system(self._sys(st, 6 * 3600)))
            self.assertIn("compact_fast_orbit", c, st)

    def test_ordinary_star_at_the_same_period_is_not_flagged(self):
        """The parent is what makes it a sight — an ordinary star is not one."""
        c = cats(rd.detect_system(self._sys("G", 6 * 3600)))
        self.assertNotIn("compact_fast_orbit", c)

    def test_slow_orbit_around_a_remnant_is_not_flagged(self):
        """Real data's fastest is 389 h; that must stay below the bar."""
        c = cats(rd.detect_system(self._sys("N", 389 * 3600)))
        self.assertNotIn("compact_fast_orbit", c)

    def test_a_fast_moon_of_a_planet_is_not_a_compact_fast_orbit(self):
        """The parent walk stops at a Planet: the moon orbits the planet, not
        the dead star, however fast it goes."""
        rec = {"bodies": {
            "0": {"star_type": "N"},
            "3": {"planet_class": "Icy body", "parents": [{"Star": 0}]},
            "4": {"orbital_period": 2 * 3600, "parents": [{"Planet": 3}, {"Star": 0}]},
        }}
        self.assertNotIn("compact_fast_orbit", cats(rd.detect_system(rec)))

    def test_join_uses_the_dict_key_not_the_body_id_field(self):
        """The exact regression: body_id is None, so a body_id join finds
        nothing. Bodies here carry no `body_id` at all and must still match."""
        rec = self._sys("N", 6 * 3600)
        self.assertTrue(all("body_id" not in b for b in rec["bodies"].values()))
        self.assertIn("compact_fast_orbit", cats(rd.detect_system(rec)))

    def test_integer_and_string_body_keys_both_join(self):
        """The parser keys by int; fixtures key by str. Both must work."""
        rec = {"bodies": {0: {"star_type": "N"},
                          5: {"orbital_period": 6 * 3600, "parents": [{"Star": 0}]}}}
        self.assertIn("compact_fast_orbit", cats(rd.detect_system(rec)))

    def test_ring_parents_are_skipped_rather_than_ending_the_walk(self):
        """`parents` often opens with a Ring or Null; neither is the parent."""
        rec = {"bodies": {"0": {"star_type": "N"},
                          "5": {"orbital_period": 6 * 3600,
                                "parents": [{"Ring": 9}, {"Null": 1}, {"Star": 0}]}}}
        self.assertIn("compact_fast_orbit", cats(rd.detect_system(rec)))

    def test_landable_is_called_out_because_it_is_the_prize(self):
        f = [x for x in rd.detect_system(self._sys("N", 6 * 3600, landable=True))
             if x.category == "compact_fast_orbit"]
        self.assertIn("landable", f[0].detail)


class TestWideRing(unittest.TestCase):
    """EDAstro's "Wide Ring". The parser dropped InnerRad/OuterRad for a long
    time, which is what made this uncomputable — the journal supplies them on
    every ringed Scan (648 entries in a real save, none missing).

    Calibrated on 494 true rings: median width 0.14 Ls, p90 0.85, p99 3.05.
    1.5 Ls brackets EDAstro's smallest published example (1.73 Ls) and flags
    14 systems (0.4%).
    """

    def _ring(self, width_ls, **over):
        r = {"name": "X A Ring", "class": "Icy", "width": width_ls * rd.LS}
        r.update(over)
        return r

    def test_a_ring_spanning_light_seconds_is_flagged(self):
        body = {"planet_class": "Icy body", "rings": [self._ring(5.0)]}
        f = [x for x in rd.detect_body(body) if x.category == "wide_ring"]
        self.assertTrue(f)
        self.assertIn("5.00 Ls", f[0].detail)

    def test_an_ordinary_ring_is_not_flagged(self):
        """The median ring is 0.14 Ls — flagging those would flag everything."""
        body = {"planet_class": "Icy body", "rings": [self._ring(0.2)]}
        self.assertNotIn("wide_ring", cats(rd.detect_body(body)))

    def test_a_wide_ring_on_a_STAR_still_counts(self):
        """detect_body returns early for stars, so a check placed after that
        silently skipped every ringed star — 4 systems instead of 14."""
        star = {"star_type": "M", "rings": [self._ring(5.0)]}
        self.assertIn("wide_ring", cats(rd.detect_body(star)))

    def test_a_wide_BELT_is_not_a_ring(self):
        belt = {"star_type": "M",
                "rings": [self._ring(9.0, name="X A Belt", class_="Rocky")]}
        belt["rings"][0]["class"] = "Rocky"
        belt["rings"][0]["name"] = "X A Belt"
        self.assertNotIn("wide_ring", cats(rd.detect_body(belt)))

    def test_a_ring_with_no_dimensions_is_not_guessed(self):
        body = {"planet_class": "Icy body", "rings": [{"name": "X A Ring", "class": "Icy"}]}
        self.assertNotIn("wide_ring", cats(rd.detect_body(body)))


class TestCloseOrbit(unittest.TestCase):
    """A body hugging its parent. EDAstro's example (Skaude AA-A h294 AB 2 a a)
    is 2.6 parent radii, so the bar is 3 — 20 bodies in 19 systems (0.55%).

    The trap this pins: **SemiMajorAxis is measured about the IMMEDIATE parent.**
    Pluto's parents are [{Null: 31}, {Star: 0}] and its semi-major axis is
    2,034 km — its orbit about the Pluto-Charon barycentre, not about Sol.
    Walking past the Null to divide by Sol's radius gives 0.003 parent radii and
    declares Pluto to be hugging the Sun. A barycentre has no radius, so those
    bodies are simply not answerable.
    """

    def _sys(self, sma, parent_radius, parents=None, name="A 1 a"):
        return {"bodies": {
            5: {"name": "A 1", "radius": parent_radius, "planet_class": "Icy body"},
            9: {"name": name, "semi_major": sma, "planet_class": "Rocky body",
                "parents": parents if parents is not None else [{"Planet": 5}]},
        }}

    def test_a_body_inside_three_parent_radii_is_flagged(self):
        f = [x for x in rd.detect_system(self._sys(2.0e6, 1.0e6))
             if x.category == "close_orbit"]
        self.assertTrue(f)
        self.assertIn("2.0 parent radii", f[0].detail)

    def test_a_normal_orbit_is_not_flagged(self):
        self.assertNotIn("close_orbit", cats(rd.detect_system(self._sys(50.0e6, 1.0e6))))

    def test_pluto_is_not_hugging_the_sun(self):
        """The real numbers, frozen. Semi-major about a barycentre must never be
        divided by a star's radius further up the chain."""
        rec = {"bodies": {
            0: {"name": "Sol", "star_type": "G", "radius": 695_499_968.0},
            31: {"name": "Pluto", "semi_major": 2_034_020.7, "radius": 1_153_000.0,
                 "planet_class": "Rocky body",
                 "parents": [{"Null": 31}, {"Star": 0}]},
        }}
        self.assertNotIn("close_orbit", cats(rd.detect_system(rec)))

    def test_a_ring_pseudo_body_is_not_a_close_orbit(self):
        """A ring sitting 1.8x its planet's radius is ordinary."""
        rec = self._sys(1.8e6, 1.0e6, name="A 1 A Ring")
        self.assertNotIn("close_orbit", cats(rd.detect_system(rec)))

    def test_a_parent_with_no_radius_is_not_guessed(self):
        self.assertNotIn("close_orbit", cats(rd.detect_system(self._sys(2.0e6, None))))

    def test_a_bulky_moon_closes_the_gap_the_parent_radius_alone_missed(self):
        """3.5 parent radii alone clears the bar, but the moon is nearly as
        big as its parent — surface to surface, they're close enough that
        the combined-radii ratio drops under 3."""
        rec = {"bodies": {
            5: {"name": "A 1", "radius": 1.0e6, "planet_class": "High metal content body"},
            9: {"name": "A 1 a", "semi_major": 3.5e6, "radius": 0.9e6,
                "planet_class": "Rocky body", "parents": [{"Planet": 5}]},
        }}
        f = [x for x in rd.detect_system(rec) if x.category == "close_orbit"]
        self.assertTrue(f)
        self.assertIn("combined radii", f[0].detail)

    def test_a_bulky_moon_far_enough_out_is_still_not_flagged(self):
        rec = {"bodies": {
            5: {"name": "A 1", "radius": 1.0e6, "planet_class": "High metal content body"},
            9: {"name": "A 1 a", "semi_major": 50.0e6, "radius": 0.9e6,
                "planet_class": "Rocky body", "parents": [{"Planet": 5}]},
        }}
        self.assertNotIn("close_orbit", cats(rd.detect_system(rec)))


class TestScoreVsCount(unittest.TestCase):

    def test_score_is_a_sum_of_weights_but_findings_are_countable(self):
        """The chip shows len(findings); the score stays available for ranking.
        They are different numbers and must not be conflated."""
        rec = {"bodies": {"1": {"star_type": "H"}, "2": {"star_type": "H"},
                          "3": {"star_type": "CJ"}}}
        findings = rd.scan_record(rec)
        self.assertEqual(len(findings), 2)                 # multi_compact + CJ
        self.assertGreater(rd.notable_score(findings), 2)  # weighted sum is bigger


if __name__ == "__main__":
    unittest.main()


class TestGreenGasGiant(unittest.TestCase):
    """The rarest find this app tracks, and the only one that comes from the
    codex rather than from body data.

    A green giant is a RENDERING artefact, not a body class, so nothing in a
    Scan distinguishes one — but the game fires a CodexEntry when you FSS the
    system, and the EntryID says which of the eight variants it is. Confirmed
    live on 2026-07-21 at Blu Thua IS-B c13-6: EntryID 1200602,
    "$Codex_Ent_Green_Sudarsky_Class_II_Name;". Before this, a system holding
    one scored ZERO on the notable channel.

    **Absence is not evidence**, and no test here may imply otherwise. The
    water-based-life variant is documented as never firing, and a location the
    community hasn't reported may not fire either. This detector confirms; it
    never rules out.
    """

    def _rec(self, entry_id):
        return {"codex": [{"name": "Green gas giant", "entry_id": entry_id}]}

    def test_the_real_entry_id_is_detected(self):
        f = [x for x in rd.detect_system(self._rec(1200602))
             if x.category == "green_gas_giant"]
        self.assertTrue(f)
        self.assertIn("Class II", f[0].detail)

    def test_every_green_variant_is_covered(self):
        """Eight variants exist; missing one would silently under-report a
        top-tier rarity in the app."""
        for eid, label in rd._GREEN_GIANT_ENTRY_IDS.items():
            c = cats(rd.detect_system(self._rec(eid)))
            self.assertIn("green_gas_giant", c, f"{eid} {label}")

    def test_it_outranks_every_notable_except_the_landable_atmospheres(self):
        """65 reported in the game's history — near the top of the list, but
        a galaxy-wide journal census puts landable Ammonia-rich (~10 known),
        landable Ammonia+Oxygen (0 confirmed, ever), and landable Metallic
        Vapour (0 confirmed, ever) rarer still."""
        rarer = {"landable_ammonia_rich", "landable_ammonia_oxygen", "landable_metallic_vapour"}
        others = {k: v for k, v in rd.W.items() if k not in rarer}
        self.assertEqual(rd.W["green_gas_giant"], max(others.values()))
        for k in rarer:
            self.assertGreater(rd.W[k], rd.W["green_gas_giant"], k)

    def test_an_ordinary_codex_entry_is_not_a_green_giant(self):
        rec = {"codex": [{"name": "Standard gas giant", "entry_id": 1200601}]}
        self.assertNotIn("green_gas_giant", cats(rd.detect_system(rec)))

    def test_a_green_ORGANISM_is_not_a_green_giant(self):
        """'Tussock Caputus - Green' is a green plant, entry id 2451103."""
        self.assertNotIn("green_gas_giant", cats(rd.detect_system(self._rec(2451103))))

    def test_no_codex_means_no_claim_either_way(self):
        """Absence must produce silence, not a negative finding."""
        self.assertEqual(cats(rd.detect_system({"codex": []})), set())


class TestK10PhenomenaHint(unittest.TestCase):
    """The only way to notice a green gas giant without scanning every giant in
    the system — and it works in exactly two regions.

    Per CMDR Marx's guide: in the **Galactic Centre** and **Ryker's Hope**, a
    Notable Stellar Phenomenon containing a K10-Type Anomaly spawns in systems
    that hold a green gas giant. It shows on the left panel at any distance, no
    FSS required. It does NOT make green giants more common there — only easier
    to spot.

    The region gate is the whole detector. NSPs are common everywhere; without it
    this would fire on 27 systems in a real save and mean nothing.
    """

    def _rec(self, region, phenomena=True):
        sig = [{"signal_name": "Notable stellar phenomena", "signal_type": "Codex"}]
        return {"region": region, "signals": sig if phenomena else [],
                "bodies": {}}

    def test_it_fires_in_rykers_hope(self):
        c = cats(rd.detect_system(self._rec("Ryker's Hope")))
        self.assertIn("ggg_phenomena_hint", c)

    def test_it_fires_in_the_galactic_centre(self):
        c = cats(rd.detect_system(self._rec("Galactic Centre")))
        self.assertIn("ggg_phenomena_hint", c)

    def test_the_same_signal_elsewhere_means_nothing(self):
        """NSPs are common galaxy-wide; only these two regions carry the tell."""
        for region in ("Inner Orion Spur", "Norma Expanse", "The Veils"):
            self.assertNotIn("ggg_phenomena_hint",
                             cats(rd.detect_system(self._rec(region))), region)

    def test_the_right_region_without_phenomena_is_silent(self):
        c = cats(rd.detect_system(self._rec("Ryker's Hope", phenomena=False)))
        self.assertNotIn("ggg_phenomena_hint", c)

    def test_an_unplaced_system_does_not_fire(self):
        self.assertNotIn("ggg_phenomena_hint", cats(rd.detect_system(self._rec(None))))

    def test_region_matching_is_case_insensitive(self):
        self.assertIn("ggg_phenomena_hint",
                      cats(rd.detect_system(self._rec("RYKER'S HOPE"))))


class TestTheLifeBearingCodexMislabel(unittest.TestCase):
    """The game has filed these wrong since the Codex shipped in Dec 2018.

    An **ammonia**-based-life green giant registers under the **water**-based-life
    codex entry, and an actual water-based-life one registers nothing at all.
    Frontier are aware; unfixed as of Jan 2025.

    So reporting entry 1200402 as "water-based life" would repeat the game's own
    error and tell the commander the wrong thing about what they just found.
    """

    def test_the_water_life_entry_is_reported_as_ammonia(self):
        f = [x for x in rd.detect_system(
                {"codex": [{"entry_id": 1200402}]})
             if x.category == "green_gas_giant"]
        self.assertTrue(f)
        self.assertIn("ammonia", f[0].detail.lower())

    def test_it_says_the_mislabel_is_the_games_bug(self):
        f = rd.detect_system({"codex": [{"entry_id": 1200402}]})[0]
        self.assertIn("bug", f.detail.lower())

    def test_a_true_water_life_find_cannot_be_detected_at_all(self):
        """It fires no codex entry, so there is nothing to detect. The app must
        not imply it can find one."""
        self.assertEqual(cats(rd.detect_system({"codex": []})), set())


class TestGiantMoon(unittest.TestCase):
    """A moon whose own radius exceeds the planet it orbits."""

    def _sys(self, planet_radius, moon_radius):
        return {"bodies": {
            "0": {"star_type": "G"},
            "1": {"planet_class": "Rocky body", "radius": planet_radius,
                  "parents": [{"Star": 0}]},
            "2": {"planet_class": "Icy body", "radius": moon_radius,
                  "parents": [{"Planet": 1}, {"Star": 0}]},
        }}

    def test_fires_when_the_moon_is_bigger_than_its_planet(self):
        c = cats(rd.detect_system(self._sys(3000, 5000)))
        self.assertIn("giant_moon", c)

    def test_does_not_fire_for_an_ordinary_smaller_moon(self):
        c = cats(rd.detect_system(self._sys(5000, 3000)))
        self.assertNotIn("giant_moon", c)

    def test_does_not_fire_for_a_planet_that_is_not_a_moon(self):
        """A body directly orbiting the star, however large, is not a moon."""
        rec = {"bodies": {
            "0": {"star_type": "G"},
            "1": {"planet_class": "Gas giant", "radius": 70000, "parents": [{"Star": 0}]},
        }}
        self.assertNotIn("giant_moon", cats(rd.detect_system(rec)))

    def test_missing_radius_does_not_crash_or_fire(self):
        rec = {"bodies": {
            "0": {"star_type": "G"},
            "1": {"planet_class": "Rocky body", "parents": [{"Star": 0}]},
            "2": {"planet_class": "Icy body", "radius": 5000, "parents": [{"Planet": 1}, {"Star": 0}]},
        }}
        self.assertNotIn("giant_moon", cats(rd.detect_system(rec)))


class TestCompactRemnantWorld(unittest.TestCase):
    """Any planet orbiting a dead star, regardless of period — the general
    case compact_fast_orbit's period guard carves a rarer subset out of."""

    def test_fires_for_a_slow_orbit_around_a_white_dwarf(self):
        rec = {"bodies": {
            "0": {"star_type": "DA"},
            "1": {"planet_class": "Rocky body", "orbital_period": 400 * 3600,
                  "parents": [{"Star": 0}]},
        }}
        self.assertIn("compact_remnant_world", cats(rd.detect_system(rec)))

    def test_does_not_fire_around_an_ordinary_star(self):
        rec = {"bodies": {
            "0": {"star_type": "G"},
            "1": {"planet_class": "Rocky body", "orbital_period": 400 * 3600,
                  "parents": [{"Star": 0}]},
        }}
        self.assertNotIn("compact_remnant_world", cats(rd.detect_system(rec)))

    def test_stacks_with_compact_fast_orbit_rather_than_suppressing_it(self):
        """A body that's both fast AND around a dead star earns both findings —
        same 'not double-counting' philosophy as ringed_compact/multi_compact."""
        rec = {"bodies": {
            "0": {"star_type": "N"},
            "1": {"planet_class": "Rocky body", "orbital_period": 6 * 3600,
                  "parents": [{"Star": 0}]},
        }}
        c = cats(rd.detect_system(rec))
        self.assertIn("compact_remnant_world", c)
        self.assertIn("compact_fast_orbit", c)

    def test_rings_are_called_out_in_the_detail(self):
        rec = {"bodies": {
            "0": {"star_type": "N"},
            "1": {"planet_class": "Gas giant", "orbital_period": 400 * 3600,
                  "rings": [{"name": "1 A Ring", "class": "eRingClass_Rocky"}],
                  "parents": [{"Star": 0}]},
        }}
        f = [x for x in rd.detect_system(rec) if x.category == "compact_remnant_world"]
        self.assertIn("rings", f[0].detail.lower())


class TestExoticStarNotableWorld(unittest.TestCase):
    """An ELW/WW/AW/terraformable-candidate planet around a Wolf-Rayet,
    carbon, S-type, or Herbig Ae/Be star — the combination is the find."""

    def _sys(self, star_type, planet_class, terraform=None):
        p = {"planet_class": planet_class, "parents": [{"Star": 0}]}
        if terraform:
            p["terraform"] = terraform
        return {"bodies": {"0": {"star_type": star_type}, "1": p}}

    def test_fires_for_an_earth_like_world_around_a_wolf_rayet_star(self):
        c = cats(rd.detect_system(self._sys("W", "Earth-like world")))
        self.assertIn("exotic_star_notable_world", c)

    def test_fires_for_a_water_world_around_a_carbon_star(self):
        c = cats(rd.detect_system(self._sys("C", "Water world")))
        self.assertIn("exotic_star_notable_world", c)

    def test_fires_for_a_cj_carbon_star_too(self):
        c = cats(rd.detect_system(self._sys("CJ", "Ammonia world")))
        self.assertIn("exotic_star_notable_world", c)

    def test_fires_for_a_terraformable_candidate_around_an_s_type_star(self):
        c = cats(rd.detect_system(self._sys("S", "High metal content body", terraform="Terraformable")))
        self.assertIn("exotic_star_notable_world", c)

    def test_does_not_fire_for_an_ordinary_world_around_an_exotic_star(self):
        """The star alone isn't enough — needs a notable world too."""
        c = cats(rd.detect_system(self._sys("W", "Rocky body")))
        self.assertNotIn("exotic_star_notable_world", c)

    def test_does_not_fire_for_a_notable_world_around_an_ordinary_star(self):
        c = cats(rd.detect_system(self._sys("G", "Earth-like world")))
        self.assertNotIn("exotic_star_notable_world", c)

    def test_does_not_fire_for_a_non_terraformable_hmc(self):
        """An ordinary, non-terraformable HMC is routine — same exclusion
        world_pair already applies."""
        c = cats(rd.detect_system(self._sys("W", "High metal content body")))
        self.assertNotIn("exotic_star_notable_world", c)


class TestMultiRingSystem(unittest.TestCase):
    """Four or more genuinely-ringed (non-belt) bodies in one system — raised
    from 2 after a real save showed 2+ hitting ~3% of visited systems (common
    in metal-rich/HMC-heavy systems), too common to read as rare."""

    def _ringed_body(self, name, ring_class="eRingClass_Rocky"):
        return {"planet_class": "Gas giant",
                "rings": [{"name": f"{name} A Ring", "class": ring_class}]}

    def _bodies(self, n):
        return {str(i): self._ringed_body(f"A {i}") for i in range(1, n + 1)}

    def test_fires_for_four_ringed_planets(self):
        rec = {"bodies": self._bodies(4)}
        self.assertIn("multi_ring_system", cats(rd.detect_system(rec)))

    def test_does_not_fire_for_three_ringed_planets(self):
        rec = {"bodies": self._bodies(3)}
        self.assertNotIn("multi_ring_system", cats(rd.detect_system(rec)))

    def test_does_not_fire_for_a_single_ringed_planet(self):
        rec = {"bodies": self._bodies(1)}
        self.assertNotIn("multi_ring_system", cats(rd.detect_system(rec)))

    def test_asteroid_belts_do_not_count_toward_the_total(self):
        """A belt's class is an ordinary composition — the same belt-vs-ring
        bug TestBeltsAreNotRings pins for the per-body detector must not leak
        into the system-wide count either."""
        rec = {"bodies": {
            **self._bodies(3),
            "belt": {"planet_class": "Metal Rich body",
                     "rings": [{"name": "A 2 A Belt", "class": "eRingClass_Rocky"}]},
        }}
        self.assertNotIn("multi_ring_system", cats(rd.detect_system(rec)))

    def test_the_count_is_in_the_detail(self):
        rec = {"bodies": self._bodies(5)}
        f = [x for x in rd.detect_system(rec) if x.category == "multi_ring_system"]
        self.assertIn("5", f[0].detail)
