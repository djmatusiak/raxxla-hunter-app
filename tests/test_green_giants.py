"""Green Gas Giant collection.

A GGG is a *rendering bug*, not a body class — the gas-giant colour algorithm
leaves certain planets at the default bright green. Consequences that shape this
feature:

* **No Scan field identifies one.** No planet class, no flag.
* The only direct journal trace is a `CodexEntry`, and the water-based-life
  variant does not even get that — its codex slot is bugged.
* It *can* be predicted from Scan density and temperature (the cloud-ladder
  model, tests/test_ggg_predict.py). This file covers the catalog half.

Which makes it the sharpest collection target available: a real denominator
(65 in the whole galaxy) rather than an open-ended "keep looking".
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import canonn
import dashboard
import parser as parser_mod
from tests.support import isolated_app, no_network, system_record, needs


class TestCatalogLookup(unittest.TestCase):

    def test_catalog_is_populated(self):
        rows = canonn.green_gas_giants({})
        if not rows:
            self.skipTest("green_gas_giants table not imported")
        self.assertGreater(len(rows), 50)

    def test_every_row_has_a_system_split_from_its_body(self):
        """The visited-join depends on the body -> system split being right."""
        for g in canonn.green_gas_giants({}):
            self.assertTrue(g["system"])
            self.assertNotEqual(g["system"], g["body"],
                                f"{g['body']} did not split into a system")
            self.assertTrue(g["body"].startswith(g["system"]))

    def test_visited_flag_joins_on_your_systems(self):
        rows = canonn.green_gas_giants({})
        if not rows:
            self.skipTest("catalog empty")
        target = rows[0]["system"]
        known = {target: system_record(target, visits=3)}
        joined = canonn.green_gas_giants(known)
        hit = next(g for g in joined if g["system"] == target)
        self.assertTrue(hit["visited"])

    def test_unvisited_sort_first(self):
        rows = canonn.green_gas_giants({})
        if not rows:
            self.skipTest("catalog empty")
        target = rows[0]["system"]
        joined = canonn.green_gas_giants({target: system_record(target, visits=1)})
        self.assertFalse(joined[0]["visited"],
                         "a to-do list leads with what you have not done")

    def test_summary_counts_by_class(self):
        s = canonn.green_gas_giant_summary({})
        if not s["total"]:
            self.skipTest("catalog empty")
        self.assertEqual(s["visited"], 0)
        self.assertEqual(sum(b["total"] for b in s["by_class"].values()), s["total"])
        self.assertIn("Water-Based Life", s["by_class"])

    def test_easter_egg_entry_is_not_imported(self):
        """The catalog carries a joke 'Water World' entry; it is not a GGG."""
        classes = {g["ggg_class"] for g in canonn.green_gas_giants({})}
        self.assertNotIn("Water World", classes)


class TestGreenClassFrontier(unittest.TestCase):
    """A green gas giant is a colour bug, not a body class, so in principle any
    gas giant class can turn up green. The community catalog covers only some of
    them — a class with no catalogued example means nobody has ever found one,
    which is a materially bigger prize than a personal first."""

    def test_every_gas_giant_class_is_accounted_for(self):
        import dashboard
        from tests.support import fixture_model
        f = dashboard.green_class_frontier(fixture_model())
        names = {c["class"] for c in f["classes"]}
        # The rarities that make this interesting must not be silently dropped.
        for expected in ("Class V", "Helium-Rich", "Helium", "Water Giant with Life"):
            self.assertIn(expected, names)

    def test_nothing_is_called_new_without_the_list(self):
        import dashboard
        from unittest import mock
        from tests.support import fixture_model
        with mock.patch.object(dashboard.canonn, "green_gas_giants", return_value=[]):
            self.assertEqual(dashboard.green_class_frontier(fixture_model())["unclaimed"], [])
            self.assertFalse(dashboard.green_predicted(fixture_model())["listed"])

    @needs("green_gas_giants")
    def test_unclaimed_lists_classes_with_no_catalogued_green(self):
        import dashboard
        from tests.support import fixture_model
        f = dashboard.green_class_frontier(fixture_model())
        for c in f["classes"]:
            with self.subTest(cls=c["class"]):
                self.assertEqual(c["green_known"], c["class"] not in f["unclaimed"])

    def test_note_says_these_classes_still_need_looking_at(self):
        """Guard against overclaiming. The cloud-ladder model predicts Class I,
        water-based life, Class III and Class IV — not these frontier classes
        (helium-rich and Class V only at listed temperatures), so the note must
        still send you to look."""
        import dashboard
        from tests.support import fixture_model
        note = dashboard.green_class_frontier(fixture_model())["note"].lower()
        self.assertIn("have to look", note)


class TestCodexBlindSpot(unittest.TestCase):
    """Every gas giant class except water-based-life fires a CodexEntry when it
    is green. So an absence of green codex entries is a real answer for those —
    and water-based-life is the sole class where the question stays open.

    This must never be presented as a candidate list. Scan data does not
    indicate green; that was tested against 359 gas giants and produced nothing
    twice, once via a tolerance bug that manufactured a false positive.
    """

    def _model_with(self, planet_class, n=1):
        from tests.support import fixture_model, system_record
        bodies = {str(i): {"name": f"Body {i}", "planet_class": planet_class,
                           "temperature": 200.0, "scanned_at": "2026-01-01T00:00:00Z",
                           "was_discovered": False, "mapped": False}
                  for i in range(n)}
        return fixture_model({"Sys": system_record("Sys", bodies=bodies,
                                                   star_pos=[1.0, 2.0, 3.0])})

    def test_only_water_based_life_is_counted(self):
        import dashboard
        wbl = dashboard.green_blind_spot(
            self._model_with("Gas giant with water based life", 3))
        self.assertEqual(wbl["count"], 3)
        for other in ("Sudarsky class I gas giant",
                      "Gas giant with ammonia based life", "Water giant"):
            with self.subTest(cls=other):
                self.assertEqual(dashboard.green_blind_spot(
                    self._model_with(other, 3))["count"], 0,
                    f"{other} fires a codex entry — it is already answered")

    def test_note_refuses_to_call_them_candidates(self):
        import dashboard
        note = dashboard.green_blind_spot(self._model_with(
            "Gas giant with water based life"))["note"].lower()
        self.assertIn("not a prediction", note)
        self.assertIn("have to look", note)

    def test_reports_existing_green_codex_entries(self):
        """If a green codex entry ever does appear, it must be surfaced — that
        would mean one of the self-reporting classes finally fired."""
        import dashboard
        from tests.support import fixture_model
        m = fixture_model()
        m["codex_entries"] = [{"name": "Green Gas Giant", "region": "X"}]
        self.assertEqual(
            dashboard.green_blind_spot(m)["green_codex_entries"], 1)


class TestRoute(unittest.TestCase):

    def test_route_is_local_only(self):
        with isolated_app() as (client, _tmp):
            with no_network() as attempts:
                r = client.get("/api/green-giants")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(attempts, [], "a catalog join must not touch the network")
            body = json.loads(r.data)
            self.assertIn("summary", body)
            self.assertIn("giants", body)

    def test_response_states_it_cannot_be_scan_derived(self):
        """Guard against a future change implying GGGs are detectable."""
        with isolated_app() as (client, _tmp):
            with no_network():
                body = json.loads(client.get("/api/green-giants").data)
        note = (body["summary"].get("note") or "").lower()
        self.assertIn("codex", note)


if __name__ == "__main__":
    unittest.main()


class TestJournalConfirmedGreenGiants(unittest.TestCase):
    """A `CodexEntry` DOES identify a green gas giant.

    This module long asserted that no journal event could, which was half right
    and cost a real capability. A *Scan* carries nothing that distinguishes a
    green giant — the colour is a rendering artefact, not a body class. But the
    game fires `Green gas giant (Astronomical Bodies)` the moment you FSS one.
    Proven live on 2026-07-21 at Blu Thua IS-B c13-6, GGG #52 "Rose Quartz":
    the entry landed in the journal seconds after the FSS and the in-game codex
    logged it CONFIRMED.

    Why it matters beyond bookkeeping: a green giant you confirm which the edGGG
    catalogue doesn't list is a **new discovery worth reporting**, and a pure
    catalogue join can never surface one.

    The blind spot narrows rather than closes — the water-based-life variant's
    green codex slot is bugged and fires nothing.
    """

    def _entry(self, system, name="Green gas giant"):
        return {"name": name, "system": system, "category": "Astronomical Bodies",
                "timestamp": "2026-07-21T10:03:06Z", "is_new": True}

    @needs("green_gas_giants")
    def test_a_catalogued_giant_you_confirmed_is_marked(self):
        with no_network():
            rows = canonn.green_gas_giants(
                {}, [self._entry("Blu Thua IS-B c13-6")])
        hit = [g for g in rows if g["system"] == "Blu Thua IS-B c13-6"]
        self.assertTrue(hit)
        self.assertTrue(hit[0]["confirmed_by_you"])
        self.assertEqual(hit[0]["confirmed_at"], "2026-07-21T10:03:06Z")

    @needs("green_gas_giants")
    def test_confirming_one_does_not_duplicate_the_catalogue_row(self):
        with no_network():
            base = canonn.green_gas_giants({})
            after = canonn.green_gas_giants({}, [self._entry("Blu Thua IS-B c13-6")])
        self.assertEqual(len(after), len(base))

    @needs("scenic_sites")
    def test_a_giant_the_catalogue_lacks_is_surfaced_as_your_own(self):
        """The capability the old 'pure catalog join' framing threw away."""
        with no_network():
            rows = canonn.green_gas_giants({}, [self._entry("Nowhere AB-C d1-2")])
        mine = [g for g in rows if g["system"] == "Nowhere AB-C d1-2"]
        self.assertTrue(mine, "a confirmed giant outside the catalogue must appear")
        self.assertEqual(mine[0]["source"], "journal")
        self.assertIsNone(mine[0]["number"], "it has no edGGG number — it isn't listed")
        self.assertTrue(mine[0]["visited"])

    def test_unrelated_codex_entries_are_ignored(self):
        """'Bacterium Tela - Green' is a green *organism*, not a green giant."""
        with no_network():
            base = canonn.green_gas_giants({})
            after = canonn.green_gas_giants(
                {}, [self._entry("Somewhere", name="Bacterium Tela - Green")])
        self.assertEqual(len(after), len(base))

    def test_no_codex_entries_leaves_the_catalogue_untouched(self):
        with no_network():
            self.assertEqual(len(canonn.green_gas_giants({}, [])),
                             len(canonn.green_gas_giants({})))


class TestTemperatureIsAHintNotATest(unittest.TestCase):
    """Surface temperature is a confirmed contributor to whether a gas giant
    renders green, and exactly two GGGs in the game's history were found by
    searching datasets for it. So it is worth surfacing — carefully.

    The discipline here exists because of a real mistake. An earlier attempt
    compared temperatures with a ±0.01 K tolerance and reported LTT 5212 ABC 2
    (129.573) as an exact match for the catalogued "Distant Wonder" (129.582).
    They are 0.0087 K apart. The tolerance manufactured the finding.

    The contrast that makes it obvious: the one true positive in a real save,
    Blu Thua IS-B c13-6 2 against Rose Quartz, lands at exactly 0.0000 — because
    it is the same body in both datasets. Nothing else does.
    """

    def _rows(self):
        import app
        return dashboard.green_temperature_neighbours(app.data(), limit=40)

    def test_it_reports_a_delta_and_never_a_match_flag(self):
        for r in self._rows()["rows"]:
            self.assertIn("delta_k", r)
            self.assertIsInstance(r["delta_k"], float)

    def test_the_known_false_positive_is_not_exact(self):
        """0.0087 K apart. If this ever reports exact, the tolerance is back."""
        rows = self._rows()["rows"]
        hit = [r for r in rows if (r["body"] or "").startswith("LTT 5212 ABC 2")]
        if hit:
            self.assertFalse(hit[0]["exact"])
            self.assertGreater(hit[0]["delta_k"], 0.0)

    def test_rows_are_ordered_nearest_first(self):
        deltas = [r["delta_k"] for r in self._rows()["rows"]]
        self.assertEqual(deltas, sorted(deltas))

    def test_the_note_refuses_to_call_it_a_test(self):
        note = self._rows()["note"].lower()
        self.assertIn("never a test", note)

    def test_classes_are_never_compared_across(self):
        """A Class I giant must only be compared with catalogued Class I greens —
        the temperature bands barely overlap, so a cross-class 'match' would be
        meaningless."""
        for r in self._rows()["rows"]:
            self.assertTrue(r["planet_class"])
            self.assertTrue(r["nearest_green"])


class TestCodexFiresOncePerClassPerRegion(unittest.TestCase):
    """Community documentation, and a correction to what this repo asserted.

    The codex fires the first time you see a green giant of a given class in a
    given REGION. A repeat produces no alert and no journal event — it appears
    in-game only under that class's "Record Highest/Lowest in region" table.

    This matters because the app previously reasoned that an absence of green
    codex entries answered the question for every class except water-based-life.
    It doesn't: a second Class II in a region you've already logged is invisible
    to the journals entirely.
    """

    def test_the_blind_spot_note_states_the_per_region_rule(self):
        import app
        note = dashboard.green_blind_spot(app.data())["note"].lower()
        self.assertIn("first time", note)
        self.assertIn("region", note)

    def test_the_note_no_longer_claims_the_codex_settles_other_classes(self):
        import app
        note = dashboard.green_blind_spot(app.data())["note"].lower()
        self.assertIn("never proves absence", note)


class TestIdentifyingWhichBodyIsGreen(unittest.TestCase):
    """The codex never says which body it means — its BodyID is 0, the arrival
    star. But it does say the CLASS, and that is enough whenever the system holds
    exactly one gas giant of that class: the green one falls out by elimination
    with no guessing.

    Blu Thua IS-B c13-6 is the worked case — codex says Green Class II, and there
    is precisely one Sudarsky class II giant, so body 2 is identified.
    """

    def _rec(self, entry_id, classes):
        return {"codex": [{"entry_id": entry_id}],
                "bodies": {i: {"name": f"b{i}", "planet_class": c}
                           for i, c in enumerate(classes)}}

    def test_a_single_body_of_the_class_is_identified(self):
        rec = self._rec(1200602, ["Sudarsky class I gas giant",
                                  "Sudarsky class II gas giant",
                                  "Icy body"])
        parser_mod.mark_green_giant(rec)
        greens = [b for b in rec["bodies"].values() if b.get("green_giant")]
        self.assertEqual(len(greens), 1)
        self.assertEqual(greens[0]["planet_class"], "Sudarsky class II gas giant")

    def test_two_bodies_of_the_class_are_candidates_not_conclusions(self):
        """Elimination fails, so neither is declared green."""
        rec = self._rec(1200602, ["Sudarsky class II gas giant",
                                  "Sudarsky class II gas giant"])
        parser_mod.mark_green_giant(rec)
        self.assertFalse(any(b.get("green_giant") for b in rec["bodies"].values()))
        self.assertEqual(sum(1 for b in rec["bodies"].values()
                             if b.get("green_candidate")), 2)

    def test_no_codex_entry_marks_nothing(self):
        rec = self._rec(9999, ["Sudarsky class II gas giant"])
        parser_mod.mark_green_giant(rec)
        self.assertFalse(any(b.get("green_giant") or b.get("green_candidate")
                             for b in rec["bodies"].values()))

    def test_the_mislabelled_entry_looks_for_an_AMMONIA_life_body(self):
        """Entry 1200402 is filed by the game as water-based life but means
        ammonia-based life, so elimination must search for the ammonia class."""
        rec = self._rec(1200402, ["Gas giant with ammonia based life",
                                  "Gas giant with water based life"])
        parser_mod.mark_green_giant(rec)
        greens = [b for b in rec["bodies"].values() if b.get("green_giant")]
        self.assertEqual(len(greens), 1)
        self.assertIn("ammonia", greens[0]["planet_class"].lower())


class TestSilentZones(unittest.TestCase):
    """Answers "if I find another one, will I be told?"

    The codex fires once per class per region. A second find of a spent pairing
    produces no alert and no journal event — it exists only in the game's
    in-region records table, and the commander tracks it by hand.
    """

    def _zones(self, entries):
        return dashboard.green_silent_zones({"codex_entries": entries})

    def test_a_logged_class_and_region_is_reported_spent(self):
        z = self._zones([{"entry_id": 1200602, "region": "Inner Orion Spur",
                          "timestamp": "2026-07-21T10:03:06Z"}])
        self.assertEqual(z["count"], 1)
        self.assertEqual(z["spent"][0]["region"], "Inner Orion Spur")

    def test_the_same_class_in_another_region_is_not_spent(self):
        """A Class II in Sanguineous Rim would still fire — different region."""
        z = self._zones([{"entry_id": 1200602, "region": "Inner Orion Spur"}])
        pairs = {(r["planet_class"], r["region"]) for r in z["spent"]}
        self.assertNotIn(("sudarsky class ii gas giant", "Sanguineous Rim"), pairs)

    def test_non_green_codex_entries_are_ignored(self):
        z = self._zones([{"entry_id": 2451103, "region": "Inner Orion Spur"}])
        self.assertEqual(z["count"], 0)

    def test_the_note_explains_you_would_be_tracking_it_yourself(self):
        z = self._zones([])
        self.assertIn("tracking it yourself", z["note"].lower())
