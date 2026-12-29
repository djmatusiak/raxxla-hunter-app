"""Geological signals vs. reactive organisms — two different journal channels.

SAASignalsFound / FSSBodySignals carry a Genuses[] breakdown for biological
signals but only a bare Count for geological ones — confirmed against real
journals (2026). A true geological type (Ice Fumarole, Gas Vent, Lagrange
Cloud, ...) is only known once a CodexEntry fires from surface proximity, and
— unlike the green-gas-giant codex fire, whose BodyID is always the arrival
star — a geology CodexEntry's BodyID is the actual body (confirmed live:
BodyID:1 on a Lagrange Cloud entry), so it's attributed per-body.

Brain Tree, Crystalline Shards, Bark Mound, and Amphora Plant are a DIFFERENT
thing entirely: BIOLOGICAL genera (Fungal Life) that show up in Genuses[] like
any exobiology, and are additionally shoot-harvestable from the SRV for raw
materials. (An earlier version of this feature wrongly filed Brain Tree /
Crystalline Shards as geological codex fires gated on SubCategory "Geology and
anomalies" — Brain Tree's own in-game HUD category is Biology, and that gate
would never have fired for it.) Brain Tree and Crystalline Shards additionally
guarantee a Grade 4 raw material; Bark Mound and Amphora Plant don't — their
yield follows the body's composition like any other raw harvest.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import body_features
import parser as parser_mod
import rarity_detectors as rd

SYSTEM = "Corona Austr. Dark Region KS-T b3-3"
ADDR = 7266949867105


def _events(*evs):
    saved = (parser_mod.journal_files, parser_mod.iter_events,
              parser_mod.merge_visited_cache)
    parser_mod.journal_files = lambda: []
    parser_mod.iter_events = lambda paths: [("Journal.test.log", e) for e in evs]
    parser_mod.merge_visited_cache = lambda systems: 0
    try:
        return parser_mod.parse_all()
    finally:
        (parser_mod.journal_files, parser_mod.iter_events,
         parser_mod.merge_visited_cache) = saved


def jump(name, addr, ts):
    return {"timestamp": ts, "event": "FSDJump", "StarSystem": name,
            "SystemAddress": addr, "StarPos": [1.0, 2.0, 3.0]}


def saa_signals(addr, body_id, body_name, ts, geo_count=0, genera=()):
    signals = []
    if geo_count:
        signals.append({"Type": "$SAA_SignalType_Geological;",
                        "Type_Localised": "Geological", "Count": geo_count})
    if genera:
        signals.append({"Type": "$SAA_SignalType_Biological;",
                        "Type_Localised": "Biological", "Count": len(genera)})
    ev = {"timestamp": ts, "event": "SAASignalsFound", "BodyName": body_name,
          "SystemAddress": addr, "BodyID": body_id, "Signals": signals}
    if genera:
        ev["Genuses"] = [{"Genus": f"$Codex_Ent_{g.replace(' ', '_')}_Genus_Name;",
                          "Genus_Localised": g} for g in genera]
    return ev


def codex_geology(addr, body_id, name, ts, entry_id=1701000):
    return {"timestamp": ts, "event": "CodexEntry", "EntryID": entry_id,
            "Name": f"$Codex_Ent_{name.replace(' ', '_')}_Name;",
            "Name_Localised": name,
            "SubCategory": "$Codex_SubCategory_Geology_and_Anomalies;",
            "SubCategory_Localised": "Geology and anomalies",
            "Category": "$Codex_Category_Biology;",
            "Category_Localised": "Biological and Geological",
            "System": SYSTEM, "SystemAddress": addr, "BodyID": body_id,
            "IsNewEntry": True}


class TestGeologicalCountFromFSS(unittest.TestCase):
    def test_fss_gives_a_count_but_no_type(self):
        d = _events(
            jump(SYSTEM, ADDR, "2026-05-12T20:00:00Z"),
            saa_signals(ADDR, 1, f"{SYSTEM} 1", "2026-05-12T20:05:00Z", geo_count=2),
        )
        body = d["systems"][SYSTEM]["bodies"][1]
        self.assertEqual(body["geological_count"], 2)
        self.assertEqual(body["geological_signals"], {})


class TestCodexRevealsGeologicalType(unittest.TestCase):
    def test_ordinary_geological_type_is_attributed_to_its_body(self):
        d = _events(
            jump(SYSTEM, ADDR, "2026-05-12T20:00:00Z"),
            saa_signals(ADDR, 1, f"{SYSTEM} 1", "2026-05-12T20:05:00Z", geo_count=1),
            codex_geology(ADDR, 1, "Rubicundum Lagrange Cloud", "2026-05-12T20:28:44Z"),
        )
        body = d["systems"][SYSTEM]["bodies"][1]
        self.assertIn("Rubicundum Lagrange Cloud", body["geological_signals"])

    def test_non_geology_codex_entries_are_not_attributed_as_geological(self):
        """A Guardian codex fire must not leak into geological_signals."""
        guardian_entry = codex_geology(ADDR, 2, "Some Guardian Thing", "2026-05-12T20:28:44Z")
        guardian_entry["SubCategory_Localised"] = "Guardian objects"
        d = _events(
            jump(SYSTEM, ADDR, "2026-05-12T20:00:00Z"),
            guardian_entry,
        )
        body = d["systems"][SYSTEM]["bodies"].get(2)
        self.assertTrue(body is None or body["geological_signals"] == {})


class TestReactiveOrganismsAreBiologicalNotGeological(unittest.TestCase):
    """Brain Tree / Crystalline Shards / Bark Mound / Amphora Plant come through
    Genuses[], never geological_signals — even when a CodexEntry for one fires
    under 'Geology and anomalies' (it shouldn't, but the parser must not care
    which subcategory it lands under for these four names)."""

    def test_brain_tree_genus_does_not_populate_geological_signals(self):
        d = _events(
            jump(SYSTEM, ADDR, "2026-05-12T20:00:00Z"),
            saa_signals(ADDR, 3, f"{SYSTEM} 3", "2026-05-12T20:05:00Z", genera=["Brain Tree"]),
        )
        body = d["systems"][SYSTEM]["bodies"][3]
        self.assertIn("Brain Tree", body["genera_present"])
        self.assertEqual(body["geological_signals"], {})


class TestHarvestableGenusHelpers(unittest.TestCase):
    def test_g4_names_match_case_insensitively(self):
        self.assertTrue(parser_mod.is_g4_genus("Brain Tree"))
        self.assertTrue(parser_mod.is_g4_genus("brain trees"))
        self.assertTrue(parser_mod.is_g4_genus("Crystalline Shards"))

    def test_bark_mound_and_amphora_are_harvestable_but_not_g4(self):
        for name in ("Bark Mound", "Bark Mounds", "Amphora Plant"):
            self.assertTrue(parser_mod.harvestable_genus(name), name)
            self.assertFalse(parser_mod.is_g4_genus(name), name)

    def test_ordinary_exobiology_genera_do_not_match(self):
        for name in ("Bacterium", "Tussock", "Fonticulua", "Osseus"):
            self.assertFalse(parser_mod.harvestable_genus(name), name)

    def test_none_does_not_match(self):
        self.assertFalse(parser_mod.harvestable_genus(None))
        self.assertFalse(parser_mod.is_g4_genus(None))


class TestRarityDetector(unittest.TestCase):
    def test_brain_tree_is_flagged_g4_organism(self):
        body = {"genera_present": ["Brain Tree"]}
        cats = {f.category for f in rd.detect_body(body)}
        self.assertIn("g4_organism", cats)

    def test_bark_mound_is_flagged_harvestable_not_g4(self):
        body = {"genera_present": ["Bark Mound"]}
        cats = {f.category for f in rd.detect_body(body)}
        self.assertIn("harvestable_organism", cats)
        self.assertNotIn("g4_organism", cats)

    def test_ordinary_genus_is_not_flagged(self):
        body = {"genera_present": ["Bacterium"]}
        cats = {f.category for f in rd.detect_body(body)}
        self.assertNotIn("g4_organism", cats)
        self.assertNotIn("harvestable_organism", cats)

    def test_no_genera_is_not_flagged(self):
        cats = {f.category for f in rd.detect_body({})}
        self.assertNotIn("g4_organism", cats)
        self.assertNotIn("harvestable_organism", cats)


class TestBodyFeatureTags(unittest.TestCase):
    def test_geo_tag_from_any_geological_count(self):
        rec = {"bodies": {1: {"geological_count": 1, "genera_present": []}}}
        feats = body_features.features_from_journal(rec)
        self.assertIn("geo", feats)
        self.assertNotIn("g4", feats)
        self.assertNotIn("harvest", feats)

    def test_g4_tag_from_brain_tree_or_crystalline_shards(self):
        rec = {"bodies": {1: {"geological_count": 0, "genera_present": ["Brain Tree"]}}}
        feats = body_features.features_from_journal(rec)
        self.assertIn("g4", feats)
        self.assertNotIn("harvest", feats)

    def test_harvest_tag_from_bark_mound_or_amphora_plant(self):
        rec = {"bodies": {1: {"geological_count": 0, "genera_present": ["Amphora Plant"]}}}
        feats = body_features.features_from_journal(rec)
        self.assertIn("harvest", feats)
        self.assertNotIn("g4", feats)

    def test_no_geological_or_harvestable_bodies_means_no_tags(self):
        rec = {"bodies": {1: {"geological_count": 0, "genera_present": ["Bacterium"]}}}
        feats = body_features.features_from_journal(rec)
        self.assertNotIn("geo", feats)
        self.assertNotIn("g4", feats)
        self.assertNotIn("harvest", feats)


class TestSpanshLandmarkTags(unittest.TestCase):
    """Spansh's ``landmarks`` array is Canonn's whole surface-POI catalogue —
    vents, stations, beacons and Guardian sites sit in it alongside exobiology.
    Reading "has landmarks" as "has biology" put BIO chips on systems whose only
    landmark was a fumarole or a surface station (seen live in a Deriso sweep:
    18 of 34 systems flagged BIO, most of them wrongly)."""

    def _feats(self, *types):
        body = {"type": "Planet", "subtype": "Rocky body",
                "landmarks": [{"type": t} for t in types]}
        return body_features.features_from_spansh_bodies([body])

    def test_geological_vent_is_geo_not_bio(self):
        for vent in ("Fumarole", "Gas Vent", "Geyser", "Lava Spout"):
            with self.subTest(vent=vent):
                feats = self._feats(vent)
                self.assertIn("geo", feats)
                self.assertNotIn("bio", feats)

    def test_human_sites_tag_nothing(self):
        self.assertEqual(
            self._feats("Surface Station", "Tourist Beacon", "Wrecked Ship", "Crashed Ship"),
            set(),
        )

    def test_exobiology_genus_is_bio(self):
        # Including the genera whose names end in 's' — naive singularisation
        # would mangle these, and "Fumerola" (bio) is one letter from
        # "Fumarole" (geo).
        for genus in ("Bacterium", "Stratum", "Clypeus", "Osseus", "Tubus", "Fumerola"):
            with self.subTest(genus=genus):
                feats = self._feats(genus)
                self.assertIn("bio", feats)
                self.assertNotIn("geo", feats)

    def test_organic_structures_are_bio(self):
        for name in ("Anemone", "Mollusc", "Sinuous Tubers", "Amphora Plant"):
            with self.subTest(name=name):
                self.assertIn("bio", self._feats(name))

    def test_g4_and_harvest_split_matches_journal_path(self):
        # Same rule as features_from_journal: G4 genera aren't also tagged harvest.
        shards = self._feats("Crystalline Shards")
        self.assertEqual({"bio", "g4"}, shards)
        bark = self._feats("Bark Mound")
        self.assertEqual({"bio", "harvest"}, bark)

    def test_non_human_and_phenomena_landmarks(self):
        self.assertIn("guardian", self._feats("Guardian Structure"))
        self.assertIn("thargoid", self._feats("Thargoid Barnacle"))
        self.assertIn("phenomena", self._feats("Lagrange Cloud"))
        self.assertNotIn("bio", self._feats("Guardian Structure", "Lagrange Cloud"))

    def test_unknown_landmark_type_tags_nothing(self):
        # A missing chip is a small loss; a wrong one sends you flying.
        self.assertEqual(self._feats("Some Future Canonn Category"), set())


if __name__ == "__main__":
    unittest.main()
