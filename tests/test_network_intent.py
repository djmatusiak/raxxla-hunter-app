"""Network frugality, enforced rather than reviewed.

The project rule is: never contact EDSM/Spansh except in direct response to a
deliberate user action. This used to be expressed three incompatible ways
(`cached_only=1` opt-out, `edsm=1` opt-in, and nothing at all on three routes),
which is exactly how two routes ended up fetching unconditionally.

These tests assert the rule instead of documenting it. The important one is
`test_no_route_fetches_without_intent`, which walks the route table — so a route
added later is covered without anyone remembering to add a test.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.support import (fake_network, fixture_model, isolated_app,
                           no_network, system_record)

# Routes that are allowed to reach the network *when asked*. Each entry is a
# concrete URL exercising that route with no intent parameter.
NETWORK_ROUTES = [
    "/api/edsm/system/Sol",
    "/api/spansh/system/Sol",
    "/api/coverage?limit=3",
    "/api/sweep?center=Sol&radius=50",
    "/api/sweep/tiers?center=Sol",
    "/api/sweep/saved",
    "/api/sweep/slice?center=Sol&lo=0&hi=10",
    "/api/boxel-survey?system=current",
    "/api/biology/where?species=Stratum%20Tectonicas",
    "/api/colonisation/check?system=Sol",
    "/api/map-places",
]


class TestCacheOnlyByDefault(unittest.TestCase):

    def test_no_route_fetches_without_intent(self):
        """No URL without ?fetch=1 / ?refresh=1 may open a socket."""
        with isolated_app() as (client, _tmp):
            for url in NETWORK_ROUTES:
                with self.subTest(url=url):
                    with no_network() as attempts:
                        client.get(url)
                    self.assertEqual(
                        attempts, [],
                        f"{url} reached the network with no explicit intent")

    def test_biology_where_says_it_has_not_looked_rather_than_looking(self):
        """The Canonn species lookup is the newest outbound call, and the one
        most tempting to fire automatically — it answers a question the Biology
        tab raises on every region row. With no intent it must report
        `cached_only` and an empty result, never quietly fetch a dump."""
        with isolated_app() as (client, _tmp):
            with no_network() as attempts:
                r = client.get("/api/biology/where?species=Aleoida%20Arcus")
            self.assertEqual(attempts, [])
            body = json.loads(r.data)
            self.assertTrue(body["cached_only"])
            self.assertEqual(body["nearest"], [])

    def test_biology_where_requires_a_species(self):
        with isolated_app() as (client, _tmp):
            with no_network():
                self.assertEqual(client.get("/api/biology/where").status_code, 400)

    def test_every_registered_route_is_offline_by_default(self):
        """Walk the whole route table — catches routes added later.

        Any GET route taking no parameters must be safe to call blind. This is
        the regression guard for 'someone adds an endpoint and forgets'.
        """
        import app as app_mod
        skip = {"/api/events", "/static/<path:filename>", "/"}
        with isolated_app() as (client, _tmp):
            for rule in app_mod.app.url_map.iter_rules():
                url = str(rule)
                if url in skip or rule.arguments or "GET" not in rule.methods:
                    continue
                with self.subTest(route=url):
                    with no_network() as attempts:
                        try:
                            client.get(url)
                        except Exception:
                            pass          # a handler erroring is not our concern here
                    self.assertEqual(attempts, [], f"{url} fetched unprompted")

    def test_live_sweep_refresh_is_offline(self):
        """The SSE path fires on every jump; it must never cost an API call."""
        with isolated_app() as (client, _tmp):
            with no_network() as attempts:
                client.get("/api/sweep?center=Sol&radius=50&cached_only=1")
            self.assertEqual(attempts, [])

    def test_cached_only_vetoes_refresh(self):
        """Even an explicit refresh must not fire on the live path."""
        with isolated_app() as (client, _tmp):
            with no_network() as attempts:
                client.get("/api/sweep?center=Sol&radius=50"
                           "&cached_only=1&refresh=1")
            self.assertEqual(attempts, [])


class TestExplicitIntentWorks(unittest.TestCase):
    """The inverse: frugality must not have broken the buttons."""

    def test_fetch_reaches_the_network(self):
        with isolated_app() as (client, _tmp):
            with fake_network(b'{"results":[]}') as attempts:
                client.get("/api/edsm/system/Somewhere%20Uncached?fetch=1")
            self.assertGreater(len(attempts), 0,
                               "fetch=1 must be able to reach EDSM")

    def test_boxel_survey_legacy_edsm_flag_still_opts_in(self):
        with isolated_app() as (client, _tmp):
            with fake_network(b"[]") as attempts:
                client.get("/api/boxel-survey?system=current&edsm=1")
            self.assertGreater(len(attempts), 0)


class TestUncheckedIsNotNotFound(unittest.TestCase):
    """'We never asked' and 'the provider has no such system' are opposite
    claims. For a tool that hunts unrecorded systems, conflating them is the
    one error that actually matters."""

    def test_edsm_reports_unchecked(self):
        with isolated_app() as (client, _tmp):
            with no_network():
                r = client.get("/api/edsm/system/Nothing%20Cached%20Here")
            body = json.loads(r.data)
            self.assertTrue(body["unchecked"])
            self.assertIsNone(body["info"])

    def test_spansh_reports_unchecked(self):
        with isolated_app() as (client, _tmp):
            with no_network():
                r = client.get("/api/spansh/system/Nothing%20Cached%20Here")
            body = json.loads(r.data)
            self.assertTrue(body["unchecked"])
            self.assertFalse(body["found"])

    def test_coverage_marks_rows_unchecked_rather_than_missing(self):
        """A 'missing' verdict means Spansh lacks it — never say that when we
        simply didn't look, or the upload audit lies."""
        systems = {"Deep One": system_record(
            "Deep One", first_discovery=True,
            scanned_bodies=[{"body_name": "Deep One A", "body_id": 0}])}
        with isolated_app(fixture_model(systems)) as (client, _tmp):
            with no_network():
                r = client.get("/api/coverage?limit=5")
            rows = json.loads(r.data)["systems"]
            self.assertTrue(rows, "fixture should produce a candidate row")
            self.assertEqual(rows[0]["status"], "unchecked")


if __name__ == "__main__":
    unittest.main()
