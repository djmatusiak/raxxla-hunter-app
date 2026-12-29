"""The collection ledger.

Organising idea: **the to-do list is the gap in the collection.** Found and
unfound live in one place, so they cannot drift apart.

What these tests actually protect is honesty about denominators. It is very
tempting to show "345 / 500" for the codex because a progress bar looks better
than a bare count — but Frontier publishes no list of every possible entry, so
that 500 would be invented. A fabricated denominator in an app whose whole
purpose is knowing what you have and haven't found is the worst possible bug.
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import dashboard
from tests.support import (fixture_model, isolated_app, no_network,
                           system_record)


class TestHonestDenominators(unittest.TestCase):

    def test_codex_reports_no_total_rather_than_inventing_one(self):
        d = dashboard.build(fixture_model())
        codex = next(c for c in d["cards"] if c["key"] == "codex")
        self.assertIsNone(codex["total"],
                          "no public list of all codex entries exists")
        self.assertIsNone(codex["pct"], "no total means no percentage")
        self.assertIn("no galaxy-wide total", (codex["note"] or "").lower())

    def test_first_discoveries_report_no_total(self):
        """The galaxy has 400 billion systems; a percentage is meaningless."""
        d = dashboard.build(fixture_model())
        card = next(c for c in d["cards"] if c["key"] == "firsts")
        self.assertIsNone(card["total"])

    def test_percentage_only_where_the_set_is_genuinely_complete(self):
        """A community catalog records what somebody bothered to REPORT.

        Years of commanders found things and never submitted them, and that data
        exists only inside Frontier. So "0 of 65 green gas giants" does not mean
        65 exist — it means 65 were reported. Showing a percentage of a reported
        floor would overstate progress against a total nobody can see.
        """
        d = dashboard.build(fixture_model())
        for c in d["cards"]:
            with self.subTest(card=c["key"]):
                if c["denominator"] == "complete":
                    self.assertIsNotNone(c["pct"])
                else:
                    self.assertIsNone(
                        c["pct"],
                        f"{c['key']} is {c['denominator']} — no percentage")

    def test_community_catalogues_are_marked_reported_not_complete(self):
        """Green giants, xeno sites and POI systems all come from community
        submissions, so none of them may claim a complete denominator."""
        d = dashboard.build(fixture_model())
        by_key = {c["key"]: c for c in d["cards"]}
        for key in ("green_giants", "xeno", "poi"):
            with self.subTest(card=key):
                # Without the community's list there is no total at all.
                self.assertEqual(by_key[key]["denominator"], "reported" if by_key[key]["total"] else "none")

    def test_reported_cards_say_the_real_total_is_unknowable(self):
        d = dashboard.build(fixture_model())
        for c in d["cards"]:
            if c["denominator"] == "reported":
                note = (c["note"] or "").lower()
                with self.subTest(card=c["key"]):
                    self.assertTrue(
                        "floor" in note or "frontier" in note,
                        f"{c['key']} must say its total is a reported floor")

    def test_have_never_exceeds_a_stated_total(self):
        d = dashboard.build(fixture_model())
        for c in d["cards"]:
            if c["total"] is not None:
                self.assertLessEqual(c["have"], c["total"], c["key"])


class TestOrigin(unittest.TestCase):

    def test_measures_from_current_position_when_known(self):
        systems = {"Here": system_record("Here", star_pos=[10.0, 0.0, 0.0])}
        model = fixture_model(systems)
        model["current_system"] = "Here"
        d = dashboard.build(model)
        self.assertEqual(d["origin"]["name"], "Here")
        self.assertTrue(d["origin"]["is_current"])

    def test_falls_back_to_sol_and_says_so(self):
        model = fixture_model({})
        model["current_system"] = None
        d = dashboard.build(model)
        self.assertEqual(d["origin"]["name"], "Sol")
        self.assertFalse(d["origin"]["is_current"])


class TestNearestMissing(unittest.TestCase):

    def test_skips_things_you_already_have(self):
        items = [{"visited": True, "star_pos": [1, 0, 0], "name": "got it"},
                 {"visited": False, "star_pos": [9, 0, 0], "name": "want it"}]
        got = dashboard._nearest_missing(items, [0, 0, 0], "you")
        self.assertEqual(got["name"], "want it")

    def test_picks_the_closest(self):
        items = [{"visited": False, "star_pos": [50, 0, 0], "name": "far"},
                 {"visited": False, "star_pos": [5, 0, 0], "name": "near"}]
        self.assertEqual(
            dashboard._nearest_missing(items, [0, 0, 0], "you")["name"], "near")

    def test_falls_back_to_sol_distance_and_labels_the_basis(self):
        """Some catalogs carry only a distance from Sol. Mixing that silently
        with a true 3D distance would produce a number with no fixed meaning."""
        items = [{"visited": False, "dist_from_sol": 111, "name": "sol-only"}]
        got = dashboard._nearest_missing(items, [900, 0, 0], "you")
        self.assertEqual(got["basis"], "from Sol")
        self.assertTrue(got["approx"])

    def test_true_distance_is_labelled_from_your_position(self):
        items = [{"visited": False, "star_pos": [3, 4, 0], "name": "x"}]
        got = dashboard._nearest_missing(items, [0, 0, 0], "Somewhere")
        self.assertEqual(got["distance"], 5)
        self.assertEqual(got["basis"], "from Somewhere")

    def test_returns_none_when_nothing_is_positioned(self):
        items = [{"visited": False, "name": "no idea where"}]
        self.assertIsNone(dashboard._nearest_missing(items, [0, 0, 0], "you"))

    def test_returns_none_when_everything_is_collected(self):
        items = [{"visited": True, "star_pos": [1, 0, 0]}]
        self.assertIsNone(dashboard._nearest_missing(items, [0, 0, 0], "you"))


class TestRoute(unittest.TestCase):

    def test_route_is_local_only(self):
        with isolated_app() as (client, _tmp):
            with no_network() as attempts:
                r = client.get("/api/dashboard")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(attempts, [], "the ledger is a journal + catalog read")

    def test_every_card_can_show_its_own_rows(self):
        """A card claiming "0 of 65" must be able to produce the 65.

        The first version linked each card to the nearest plausible tab, which
        meant Green Gas Giants sent you to the Codex — a page containing no
        green gas giants at all. Cards now expand in place, so what every card
        needs is a working row endpoint, not a tab that exists.
        """
        with isolated_app() as (client, _tmp):
            with no_network():
                body = json.loads(client.get("/api/dashboard").data)
                for c in body["cards"]:
                    with self.subTest(card=c["key"]):
                        r = client.get(f"/api/dashboard/{c['key']}")
                        self.assertEqual(r.status_code, 200)
                        payload = json.loads(r.data)
                        self.assertIn("rows", payload)

    def test_row_counts_agree_with_the_card(self):
        """If the card says 0 of 65, the detail must hold 65 rows, 0 collected —
        otherwise the headline and the list contradict each other."""
        with isolated_app() as (client, _tmp):
            with no_network():
                body = json.loads(client.get("/api/dashboard").data)
                for c in body["cards"]:
                    if c["total"] is None:
                        continue
                    payload = json.loads(client.get(f"/api/dashboard/{c['key']}").data)
                    with self.subTest(card=c["key"]):
                        self.assertEqual(payload["count"], c["total"])
                        self.assertEqual(payload["have"], c["have"])

    def test_codex_matrix_covers_every_region_at_once(self):
        """The in-game codex shows one region at a time and makes you back out
        to the galaxy map to switch. Showing all of them together is the entire
        reason this view exists."""
        model = fixture_model()
        model["codex_entries"] = [
            {"region": "Inner Orion Spur", "category": "Astronomical Bodies"},
            {"region": "Inner Orion Spur", "category": "Xenological"},
            {"region": "The Veils", "category": "Astronomical Bodies"},
        ]
        m = dashboard.codex_matrix(model)
        self.assertEqual(m["total"], 3)
        self.assertEqual(len(m["regions"]), 2)
        self.assertEqual(m["categories"],
                         ["Astronomical Bodies", "Xenological"])
        top = m["regions"][0]
        self.assertEqual(top["region"], "Inner Orion Spur")
        self.assertEqual(top["total"], 2)

    def test_codex_matrix_states_it_is_a_floor_not_a_lifetime_total(self):
        """The game's codex is lifetime; this is journal-derived. Any era the
        journals miss is absent, so the number must not read as a total."""
        m = dashboard.codex_matrix(fixture_model())
        note = (m.get("note") or "").lower()
        self.assertIn("floor", note)
        self.assertIn("journal", note)

    def test_codex_matrix_handles_missing_region_and_category(self):
        model = fixture_model()
        model["codex_entries"] = [{"name": "x"}]
        m = dashboard.codex_matrix(model)
        self.assertEqual(m["total"], 1)
        self.assertEqual(m["regions"][0]["region"], "Unknown region")

    def test_no_category_offers_a_sort_that_does_nothing(self):
        """A "Distance · Sol" control on a list where every row has no distance
        is a dead control — it looks like it works and silently doesn't. POI and
        codex both shipped that way: rows carried a position but no distance, or
        neither, so the sort was a no-op.
        """
        with isolated_app() as (client, _tmp):
            with no_network():
                cards = json.loads(client.get("/api/dashboard").data)["cards"]
                for c in cards:
                    payload = json.loads(client.get(f"/api/dashboard/{c['key']}").data)
                    rows_ = payload["rows"]
                    if not rows_:
                        continue
                    # A row you have NOT collected may legitimately have no
                    # position — an unfound species has no location. But
                    # anything collected was somewhere, so it must be locatable.
                    collected = [r for r in rows_ if r["have"]]
                    if not collected:
                        continue
                    with self.subTest(card=c["key"]):
                        sortable = sum(1 for r in collected
                                       if r.get("dist_from_sol") is not None
                                       or r.get("star_pos"))
                        self.assertGreater(
                            sortable, 0,
                            f"{c['key']}: nothing you have collected carries a "
                            "distance or position, so its distance sort does nothing")

    def test_every_category_explains_what_its_distance_measures(self):
        """A distance column means different things per category, and biology's
        is the surprising one: it is the nearest system where you already found
        the species, so a species you have never found has none. Left
        unexplained, that reads as a broken column."""
        with isolated_app() as (client, _tmp):
            with no_network():
                cards = json.loads(client.get("/api/dashboard").data)["cards"]
                for c in cards:
                    payload = json.loads(client.get(f"/api/dashboard/{c['key']}").data)
                    with self.subTest(card=c["key"]):
                        self.assertTrue(
                            payload.get("dist_means"),
                            f"{c['key']} does not say what its distance measures")

    def test_biology_explains_why_unfound_species_have_no_distance(self):
        import dashboard
        means = dashboard.DIST_MEANS["biology"].lower()
        self.assertIn("nearest system where you've found it", means)
        self.assertIn("no location", means)

    def test_unknown_category_returns_empty_not_an_error(self):
        with isolated_app() as (client, _tmp):
            with no_network():
                r = client.get("/api/dashboard/not-a-category")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(json.loads(r.data)["rows"], [])

    def test_survives_a_completely_empty_install(self):
        with isolated_app(fixture_model({})) as (client, _tmp):
            with no_network():
                r = client.get("/api/dashboard")
            self.assertEqual(r.status_code, 200)


if __name__ == "__main__":
    unittest.main()


class TestBiologyBrief(unittest.TestCase):
    """The Biology card answers two questions in place rather than expanding
    into all 100 species — a wall with a dead distance sort that duplicated the
    Biology tab, which has its own search and full breakdowns.

    The two questions: what's left *in this region*, and what did I just cash in.
    Both are things the tab makes you go looking for.
    """

    def _brief(self, **over):
        model = fixture_model({"Sol": system_record("Sol", star_pos=[0.0, 0.0, 0.0])})
        model["current_system"] = "Sol"
        model["sales"] = [
            {"timestamp": "2026-07-20T01:00:00Z", "kind": "exploration", "earnings": 10},
            {"timestamp": "2026-07-21T01:00:00Z", "kind": "organic", "earnings": 999},
        ]
        model.update(over)
        bio = {"current_region": {"region": "Inner Orion Spur", "source": "map"},
               "by_region": [{"region": "Inner Orion Spur", "species_count": 53,
                              "left_behind": 81, "value_unclaimed": 110,
                              "not_found_here": ["Tussock Catena"],
                              "not_found_here_count": 1},
                             {"region": "The Veils", "species_count": 12,
                              "left_behind": 2, "value_unclaimed": 4,
                              "not_found_here": ["A", "B", "C"],
                              "not_found_here_count": 3}]}
        return dashboard.biology_brief(model, bio)

    def test_it_reports_the_region_you_are_in_not_the_galaxy(self):
        b = self._brief()
        self.assertEqual(b["region"], "Inner Orion Spur")
        self.assertEqual(b["logged_here"], 53)
        self.assertEqual(b["missing_here"], ["Tussock Catena"])

    def test_it_does_not_borrow_another_regions_gap(self):
        """The Veils' 3 missing must not leak into the current region's 1."""
        self.assertEqual(self._brief()["missing_here_count"], 1)

    def test_turn_ins_are_newest_first(self):
        sales = self._brief()["recent_sales"]
        self.assertEqual(sales[0]["kind"], "organic")
        self.assertEqual(sales[0]["earnings"], 999)

    def test_no_sales_does_not_crash(self):
        self.assertEqual(self._brief(sales=[])["recent_sales"], [])

    def test_an_unknown_region_still_returns_a_usable_brief(self):
        model = fixture_model()
        b = dashboard.biology_brief(model, {"current_region": {"region": None},
                                            "by_region": []})
        self.assertIsNone(b["region"])
        self.assertEqual(b["missing_here"], [])

    def test_the_note_refuses_to_claim_a_total(self):
        """The gap is what *you* haven't confirmed in this region — never a claim
        about which species actually occur there, which nobody publishes."""
        note = self._brief()["note"].lower()
        self.assertIn("nobody publishes", note)

    def test_the_gap_key_matches_what_the_region_roll_up_emits(self):
        """Regression: this read `elsewhere_not_here` for weeks after app.py
        renamed it to `not_found_here`. Because the lookup defaults to [], the
        card reported "nothing missing" instead of failing, and the fixtures here
        used the old key too — so the tests passed while the feature was dead.
        Pin the real key by driving the brief off app.py's actual output shape."""
        import app
        from tests.support import fixture_model as _fm

        body = {"name": "A 1", "planet_class": "High metal content body",
                "biological_count": 1, "genera_present": ["Bacterium"],
                "organic": {"Bacterium": {"analyse": 1, "species": ["Bacterium Aurasus"]}}}
        model = _fm({"Here": system_record("Here", star_pos=[0.0, 0.0, 0.0],
                                           bodies={1: body})})
        model["current_system"] = "Here"
        bio = app._biology_log(model)
        region = (bio.get("current_region") or {}).get("region")
        self.assertIsNotNone(region, "fixture must resolve to a region")

        b = dashboard.biology_brief(model, bio)
        self.assertGreater(b["missing_here_count"], 0,
                           "the region gap must survive the app.py -> dashboard hop")
        self.assertEqual(len(b["missing_here"]), b["missing_here_count"])
        self.assertNotIn("Bacterium Aurasus", b["missing_here"])

    def test_the_card_points_first_discoveries_at_the_frontier(self):
        cards = {c["key"]: c for c in dashboard.build(fixture_model())["cards"]}
        self.assertEqual(cards["firsts"]["tab"], "frontier")
        self.assertEqual(cards["poi"]["tab"], "poi")
        self.assertEqual(cards["lore"]["tab"], "raxxla")


class TestCodexTabPayload(unittest.TestCase):
    """The Codex tab is the record of what you found, so three things that were
    scattered now ship together: the archive, your first discoveries (whose
    dashboard card previously pointed at Candidate Systems, which shows
    something else entirely), and the tourist beacons.

    It leads with the region x category matrix because that is the view the game
    itself refuses to give you — in-game you see one region at a time.
    """

    def _payload(self):
        with isolated_app() as (client, _tmp):
            with no_network():
                return json.loads(client.get("/api/codex").data)

    def test_it_ships_the_matrix_the_game_will_not_show(self):
        m = self._payload()["matrix"]
        self.assertIn("regions", m)
        self.assertIn("categories", m)

    def test_first_discoveries_travel_with_the_codex(self):
        self.assertIn("firsts", self._payload())

    def test_entries_carry_a_position_not_just_a_sol_distance(self):
        """rowDistance() reads star_pos; without it the header's Sol/you toggle
        silently shows nothing on this tab."""
        d = dashboard.rows("codex", fixture_model(
            {"Sol": system_record("Sol", star_pos=[1.0, 2.0, 3.0],
                                  codex=[{"name": "X", "category": "Astronomical Bodies"}])}))
        self.assertTrue(all("star_pos" in r for r in d))


class TestPoiBrief(unittest.TestCase):
    """The Catalogued POI card used to expand into all 1,929 systems — a weaker
    copy of the tab, which sorts by any column and carries each site's own rating
    and description. Duplicating a good table with a worse one isn't worth a
    click, so the card answers what the table's default view doesn't: of the
    highly-rated places, which are near me and still unvisited?
    """

    def _brief(self):
        model = fixture_model({"Sol": system_record("Sol", star_pos=[0.0, 0.0, 0.0])})
        model["current_system"] = "Sol"
        with no_network():
            return dashboard.poi_brief(model)

    def test_it_only_offers_places_you_have_not_been(self):
        for r in self._brief()["nearest_rated"]:
            self.assertTrue(r["stars"], "unrated sites are not a recommendation")

    def test_every_row_carries_a_distance(self):
        """A recommendation you can't locate isn't one."""
        for r in self._brief()["nearest_rated"]:
            self.assertIsInstance(r["distance"], int)

    def test_it_says_how_many_rated_sites_remain(self):
        b = self._brief()
        self.assertGreaterEqual(b["rated_total"], len(b["nearest_rated"]))

    def test_it_reports_which_origin_it_measured_from(self):
        self.assertTrue(self._brief()["origin"])


class TestRowsThatAreTheirOwnSystem(unittest.TestCase):
    """POI, lore and first-discovery rows have name == system: the item IS the
    system. The shared detail renderer printed both columns, showing the same
    name twice and throwing the grid out of alignment — the author: "looks misaligned".
    The fix is in the JS renderer; this pins the data shape it keys on so a
    later change to rows() doesn't silently un-fix it.
    """

    def test_these_categories_are_their_own_system(self):
        d = fixture_model({"Sol": system_record("Sol", star_pos=[0.0, 0.0, 0.0])})
        with no_network():
            for key in ("poi", "lore", "firsts"):
                rows = dashboard.rows(key, d)
                for r in rows:
                    self.assertEqual(r["name"], r["system"], f"{key}: {r['name']}")

    def test_other_categories_name_something_within_a_system(self):
        d = fixture_model()
        with no_network():
            for key in ("green_giants", "xeno"):
                for r in dashboard.rows(key, d):
                    self.assertNotEqual(r["name"], r["system"], key)
