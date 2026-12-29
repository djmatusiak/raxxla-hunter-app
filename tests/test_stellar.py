"""The stellar glossary: the label must be reassembled the way the game prints
it, and the census must not invent, drop, or double-count a star.

The bugs this pins:

* **Subclass 0 is falsy.** `M0 V` is the hottest red dwarf there is, and any
  `if subclass:` guard silently renders it as bare `M`. Half the O and B stars
  in a real save are subclass 0.
* **Composite giant codes have no subclass/luminosity to append.** The journal
  spells a red giant `M_RedGiant`, not `M` + `III`, so the generic assembler
  would produce `M_RedGiant3 III`-shaped nonsense.
* **A star the glossary has never heard of must surface, not vanish.** Frontier
  can add a StarType; swallowing it would make the tab quietly wrong instead of
  visibly incomplete.
* **Ring/belt pseudo-bodies carry neither star_type nor planet_class** (see
  rarity_detectors) and must not land in either the star count or the
  "seen with" companion counts.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import stellar


class FakeResolver:
    """Stand-in for regions.Resolver — a fixed name -> region map."""

    def __init__(self, mapping):
        self.mapping = mapping

    def region_of(self, name, pos=None):
        return {"region": self.mapping.get(name), "source": "map"}


def _star(**kw):
    base = {"name": "A", "star_type": "M", "subclass": 3, "luminosity": "Va",
            "temperature": 3500.0, "mass_em": 0.4, "radius": 3e8,
            "was_discovered": True}
    base.update(kw)
    return base


def _sys(bodies, star_pos=(0, 0, 0)):
    return {"star_pos": list(star_pos),
            "bodies": {i: b for i, b in enumerate(bodies)}}


class TestSpectralLabel(unittest.TestCase):

    def test_the_three_fields_become_one_label(self):
        self.assertEqual(stellar.spectral_label("TTS", 5, "Va"), "TTS5 Va")
        self.assertEqual(stellar.spectral_label("AeBe", 8, "VI"), "AeBe8 VI")
        self.assertEqual(stellar.spectral_label("M", 3, "Va"), "M3 Va")

    def test_subclass_zero_survives(self):
        """`B0 Vz` is a real, common label — 0 must not be treated as absent."""
        self.assertEqual(stellar.spectral_label("B", 0, "Vz"), "B0 Vz")
        self.assertEqual(stellar.spectral_label("N", 0, "VII"), "N0 VII")

    def test_missing_pieces_degrade_instead_of_printing_none(self):
        self.assertEqual(stellar.spectral_label("H", None, None), "H")
        self.assertEqual(stellar.spectral_label("M", None, "V"), "M V")
        self.assertEqual(stellar.spectral_label(None, 3, "V"), "")

    def test_composite_giant_codes_are_left_whole(self):
        """M_RedGiant already IS the label; appending to it produces nonsense."""
        self.assertEqual(stellar.spectral_label("M_RedGiant", None, None),
                         "Red giant (M III)")
        self.assertEqual(stellar.spectral_label("A_BlueWhiteSuperGiant", 2, "Ia"),
                         "Blue-white supergiant (A I)")


class TestReferenceTable(unittest.TestCase):

    def test_every_class_carries_a_valid_tier_and_family(self):
        families = {f["key"] for f in stellar.FAMILIES}
        for c in stellar.CLASSES:
            self.assertIn(c["tier"], stellar.TIER_BY_N, c["code"])
            self.assertIn(c["family"], families, c["code"])
            for field in ("temp", "mass", "radius", "blurb", "company",
                          "frequency", "colour", "label"):
                self.assertTrue(c.get(field), f"{c['code']} missing {field}")

    def test_codes_are_unique(self):
        codes = [c["code"] for c in stellar.CLASSES]
        self.assertEqual(len(codes), len(set(codes)))

    def test_only_kgbfoam_is_scoopable(self):
        """The fuel question is the one piece of practical advice on the card;
        marking a brown dwarf or a remnant scoopable would strand somebody."""
        scoopable = {c["code"] for c in stellar.CLASSES if c["scoopable"]}
        main = {"O", "B", "A", "F", "G", "K", "M"}
        # The composite giant codes are scoopable too — they're still K/G/B/F/A/M
        # stars, just enormous ones.
        self.assertTrue(main <= scoopable)
        for code in scoopable - main:
            self.assertIn("_", code, f"{code} is not a KGBFOAM class")

    def test_luminosity_ladder_is_complete_and_unique(self):
        codes = [l["code"] for l in stellar.LUMINOSITY]
        self.assertEqual(len(codes), len(set(codes)))
        for expected in ("V", "Va", "Vz", "III", "VII", "Ia"):
            self.assertIn(expected, codes)


class TestCensus(unittest.TestCase):

    def test_counts_stars_not_planets_or_rings(self):
        systems = {
            "Alpha": _sys([
                _star(),
                {"name": "Alpha 1", "planet_class": "Icy body"},
                # A SAASignalsFound ring pseudo-body: neither star nor planet.
                {"name": "Alpha A Ring", "star_type": None, "planet_class": None},
            ]),
        }
        cat = stellar.catalog(systems)
        self.assertEqual(cat["summary"]["total_stars"], 1)
        m = next(e for e in cat["entries"] if e["code"] == "M")
        self.assertEqual(m["you"]["count"], 1)
        self.assertEqual([c["name"] for c in m["you"]["companions"]], ["Icy body"])

    def test_a_system_with_two_of_a_class_counts_two_stars_one_system(self):
        systems = {"Beta": _sys([_star(name="A"), _star(name="B")])}
        cat = stellar.catalog(systems)
        m = next(e for e in cat["entries"] if e["code"] == "M")
        self.assertEqual((m["you"]["count"], m["you"]["systems"]), (2, 1))

    def test_labels_are_tallied_per_variant(self):
        systems = {"Gamma": _sys([
            _star(subclass=3, luminosity="Va"),
            _star(subclass=3, luminosity="Va"),
            _star(subclass=9, luminosity="V"),
        ])}
        cat = stellar.catalog(systems)
        m = next(e for e in cat["entries"] if e["code"] == "M")
        self.assertEqual(m["you"]["label_variants"], 2)
        self.assertEqual(m["you"]["labels"][0], {"label": "M3 Va", "count": 2})

    def test_record_holders_pick_the_extreme_not_the_last_seen(self):
        systems = {"Delta": _sys([
            _star(name="cool", temperature=3000.0, mass_em=0.2, radius=1e8),
            _star(name="hot", temperature=3800.0, mass_em=0.45, radius=5e8),
        ])}
        m = next(e for e in stellar.catalog(systems)["entries"] if e["code"] == "M")
        self.assertEqual(m["you"]["hottest"]["name"], "hot")
        self.assertEqual(m["you"]["heaviest"]["name"], "hot")
        self.assertEqual(m["you"]["largest"]["name"], "hot")

    def test_a_missing_temperature_cannot_win_the_record(self):
        systems = {"Eps": _sys([
            _star(name="known", temperature=3400.0),
            _star(name="blank", temperature=None),
        ])}
        m = next(e for e in stellar.catalog(systems)["entries"] if e["code"] == "M")
        self.assertEqual(m["you"]["hottest"]["name"], "known")

    def test_first_discovery_counts_only_confirmed_firsts(self):
        """was_discovered is tri-state: False = you were first, None = unknown.
        See [[wasdiscovered-flips-on-resale]] — None must not count as a claim."""
        systems = {"Zeta": _sys([
            _star(was_discovered=False),
            _star(was_discovered=True),
            _star(was_discovered=None),
        ])}
        m = next(e for e in stellar.catalog(systems)["entries"] if e["code"] == "M")
        self.assertEqual(m["you"]["count"], 3)
        self.assertEqual(m["you"]["first_discovered"], 1)

    def test_class_never_scanned_reads_as_an_empty_slot(self):
        cat = stellar.catalog({"Eta": _sys([_star()])})
        h = next(e for e in cat["entries"] if e["code"] == "H")
        self.assertFalse(h["you"]["found"])
        self.assertEqual(h["you"]["count"], 0)
        self.assertEqual(h["you"]["regions"], [])

    def test_unknown_star_type_is_surfaced_not_swallowed(self):
        cat = stellar.catalog({"Theta": _sys([_star(star_type="ZZ9")])})
        self.assertEqual(cat["summary"]["unlisted"], [{"code": "ZZ9", "count": 1}])
        self.assertEqual(cat["summary"]["total_stars"], 1)
        # …and it must not be credited to any real class.
        self.assertTrue(all(not e["you"]["found"] for e in cat["entries"]))

    def test_share_is_a_percentage_of_your_own_stars(self):
        systems = {"Iota": _sys([_star(), _star(), _star(star_type="H",
                                                        subclass=None,
                                                        luminosity=None)])}
        cat = stellar.catalog(systems)
        by_code = {e["code"]: e for e in cat["entries"]}
        self.assertAlmostEqual(by_code["M"]["you"]["share"], 200 / 3)
        self.assertAlmostEqual(by_code["H"]["you"]["share"], 100 / 3)


class TestTiers(unittest.TestCase):

    def test_tier_progress_counts_classes_not_stars(self):
        systems = {"Kappa": _sys([_star(), _star(), _star()])}
        cat = stellar.catalog(systems)
        t1 = next(t for t in cat["tiers"] if t["tier"] == 1)
        self.assertEqual(t1["found"], 1)          # only M
        self.assertEqual(t1["stars"], 3)          # …but three of them
        self.assertEqual(t1["found_codes"], ["M"])

    def test_every_tier_reports_its_full_roster(self):
        cat = stellar.catalog({})
        self.assertEqual(sum(t["total"] for t in cat["tiers"]), len(stellar.CLASSES))
        for t in cat["tiers"]:
            self.assertEqual(t["found"], 0)
            self.assertEqual(len(t["codes"]), t["total"])

    def test_rarer_classes_sit_at_higher_tiers_than_their_common_kin(self):
        """The ladder is the whole point — if M outranked a black hole it would
        be actively misleading."""
        by = stellar.CLASSES_BY_CODE
        self.assertLess(by["M"]["tier"], by["N"]["tier"])
        self.assertLess(by["TTS"]["tier"], by["AeBe"]["tier"])
        self.assertLess(by["CN"]["tier"], by["CJ"]["tier"])
        self.assertLess(by["N"]["tier"], by["H"]["tier"])
        self.assertLess(by["H"]["tier"], by["SupermassiveBlackHole"]["tier"])
        self.assertLess(by["M_RedGiant"]["tier"], by["M_RedSuperGiant"]["tier"])


class TestRegions(unittest.TestCase):

    def setUp(self):
        self.systems = {
            "Alpha": _sys([_star(), _star(star_type="H", subclass=None,
                                          luminosity=None, temperature=None,
                                          mass_em=8.0, radius=None)]),
            "Beta": _sys([_star()]),
            "Gamma": _sys([_star(star_type="K", subclass=2, luminosity="V")]),
        }
        self.res = FakeResolver({"Alpha": "Inner Orion Spur",
                                 "Beta": "Inner Orion Spur",
                                 "Gamma": "Trojan Belt"})

    def test_stars_are_attributed_to_their_region(self):
        cat = stellar.catalog(self.systems, self.res)
        by_region = {r["region"]: r for r in cat["regions"]}
        self.assertEqual(by_region["Inner Orion Spur"]["stars"], 3)
        self.assertEqual(by_region["Inner Orion Spur"]["systems"], 2)
        self.assertEqual(by_region["Trojan Belt"]["stars"], 1)

    def test_a_class_lists_the_regions_it_was_found_in(self):
        cat = stellar.catalog(self.systems, self.res)
        m = next(e for e in cat["entries"] if e["code"] == "M")
        # Two M stars in that region (Alpha's and Beta's); Alpha's other star is
        # the black hole, Gamma's K is in a different region entirely.
        self.assertEqual(m["you"]["regions"], [{"region": "Inner Orion Spur", "count": 2}])

    def test_rarest_in_region_is_the_headline(self):
        cat = stellar.catalog(self.systems, self.res)
        by_region = {r["region"]: r for r in cat["regions"]}
        self.assertEqual(by_region["Inner Orion Spur"]["rarest"]["code"], "H")
        self.assertEqual(by_region["Inner Orion Spur"]["best_tier"],
                         stellar.CLASSES_BY_CODE["H"]["tier"])
        # A region with nothing but Tier I is honestly reported as such.
        self.assertEqual(by_region["Trojan Belt"]["rarest"]["code"], "K")

    def test_tier_mix_sums_to_the_region_star_count(self):
        cat = stellar.catalog(self.systems, self.res)
        for r in cat["regions"]:
            self.assertEqual(sum(r["by_tier"].values()), r["stars"])

    def test_no_resolver_means_no_region_rows_but_still_a_census(self):
        """Region attribution is optional — losing it must not lose the counts."""
        cat = stellar.catalog(self.systems)
        self.assertEqual(cat["regions"], [])
        self.assertEqual(cat["summary"]["total_stars"], 4)


class TestEmptySave(unittest.TestCase):

    def test_a_commander_who_has_scanned_nothing_gets_the_whole_glossary(self):
        cat = stellar.catalog({})
        self.assertEqual(len(cat["entries"]), len(stellar.CLASSES))
        self.assertEqual(cat["summary"]["classes_found"], 0)
        self.assertEqual(cat["summary"]["total_stars"], 0)
        self.assertEqual(cat["summary"]["unlisted"], [])
        # No division-by-zero on share.
        self.assertTrue(all(e["you"]["share"] == 0.0 for e in cat["entries"]))


if __name__ == "__main__":
    unittest.main()
