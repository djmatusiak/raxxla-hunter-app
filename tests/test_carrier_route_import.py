"""Fleet-carrier plotter exports are saved routes too.

The carrier plotter is the one Spansh export whose ``result`` is an object with
a ``jumps`` list instead of a waypoint list. Before this, importing one was
rejected outright ("missing a 'result' list"); the risk now is the opposite —
that the normalisation quietly swallows a *genuinely* malformed file, or that a
carrier route loses the journal cross-reference every other route gets.

Every test here writes to a temp ROUTES_DIR: a route-import test must never be
able to drop files into the commander's real ``spanshRoutes/``.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import routes
from tests.support import system_record


def carrier_export(**over) -> dict:
    """A two-stop carrier plot in Spansh's real export shape."""
    doc = {
        "job": "JOB-1",
        "state": "completed",
        "status": "ok",
        "parameters": {"capacity": 25000, "capacity_used": 8732,
                       "source_system": "361279756482",
                       "destination_systems": ["3238296097059"],
                       "tritium_amount": 0},
        "result": {
            "capacity": 25000, "capacity_used": 8732, "tritium_stored": 0,
            "jumps": [
                {"name": "Nyeakio LA-L c22-1", "id64": 361279756482,
                 "x": 1525.65, "y": -995.43, "z": 7605.84,
                 "distance": 0, "distance_to_destination": 599.0,
                 "fuel_used": 0, "fuel_in_tank": 1000, "must_restock": 1,
                 "restock_amount": 3090, "tritium_in_market": 2090,
                 "has_icy_ring": False, "is_system_pristine": False,
                 "is_desired_destination": 1},
                # The tank stays full and the *market* reserve pays for the leg
                # (2090 − 97), exactly as a real export behaves.
                {"name": "Colonia", "id64": 3238296097059,
                 "x": -9530.5, "y": -910.28, "z": 19808.12,
                 "distance": 499.5, "distance_to_destination": 0,
                 "fuel_used": 97, "fuel_in_tank": 1000, "must_restock": 0,
                 "restock_amount": 0, "tritium_in_market": 1993,
                 "has_icy_ring": True, "is_system_pristine": True,
                 "is_desired_destination": 1},
            ],
        },
    }
    doc.update(over)
    return doc


class CarrierRouteTest(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rh-routes-"))
        self._saved = routes.ROUTES_DIR
        routes.ROUTES_DIR = self.tmp

    def tearDown(self):
        routes.ROUTES_DIR = self._saved


class TestImport(CarrierRouteTest):

    def test_carrier_export_imports_and_is_labelled_as_one(self):
        s = routes.import_route(carrier_export())
        self.assertEqual(s["kind"], "Fleet Carrier")
        self.assertTrue(s["carrier"])
        self.assertEqual(s["waypoints"], 2)

    def test_endpoints_come_from_the_stops_not_the_id64_parameters(self):
        # parameters only carries id64 strings for a carrier plot, so a naive
        # read would title the route "361279756482 → 3238296097059".
        s = routes.import_route(carrier_export())
        self.assertEqual(s["source"], "Nyeakio LA-L c22-1")
        self.assertEqual(s["destination"], "Colonia")

    def test_a_stop_is_a_jump_so_legs_are_stops_minus_one(self):
        # Ship exports sum each waypoint's FSD `jumps`; carrier stops have no
        # such field, and counting them as 0 would report a 35-stop plot as
        # zero jumps.
        s = routes.import_route(carrier_export())
        self.assertEqual(s["total_jumps"], 1)

    def test_fuel_and_restock_totals_come_from_the_plotter(self):
        s = routes.import_route(carrier_export())
        self.assertEqual(s["tritium_used"], 97)
        self.assertEqual(s["restock_stops"], 1)
        self.assertEqual(s["restock_total"], 3090)
        self.assertEqual(round(s["total_ly"]), 500)
        self.assertEqual(s["icy_ring_stops"], 1)
        self.assertEqual(s["pristine_stops"], 1)
        self.assertEqual(s["capacity_used"], 8732)

    def test_pristine_without_an_icy_ring_is_not_a_tritium_stop(self):
        # Pristine reserves are a better yield on the *same* rings. A pristine
        # system with nothing icy to mine is no tritium to you, and counting it
        # would inflate the one number you'd fly out of your way for.
        doc = carrier_export()
        doc["result"]["jumps"][0]["is_system_pristine"] = True
        s = routes.import_route(doc)
        self.assertEqual(s["pristine_stops"], 1)
        self.assertEqual(s["icy_ring_stops"], 1)

    def test_ship_exports_still_import_and_stay_uncarriered(self):
        s = routes.import_route({
            "job": "J", "parameters": {"source": "Sol", "destination": "Colonia", "range": 50},
            "result": [{"name": "Sol", "id64": 10477373803, "x": 0, "y": 0, "z": 0,
                        "jumps": 2, "bodies": []}],
        })
        self.assertFalse(s["carrier"])
        self.assertEqual(s["kind"], "Route")
        self.assertEqual(s["total_jumps"], 2)

    def test_junk_is_still_rejected(self):
        for bad in ({"result": {"nope": []}}, {"result": "Colonia"}, {}, {"result": {}}):
            with self.assertRaises(ValueError):
                routes.import_route(bad)


class TestGetRoute(CarrierRouteTest):

    def test_stops_carry_their_leg_detail(self):
        s = routes.import_route(carrier_export())
        wps = routes.get_route(s["file"], {})["waypoints_list"]
        self.assertEqual([w["name"] for w in wps], ["Nyeakio LA-L c22-1", "Colonia"])
        self.assertTrue(wps[0]["carrier"]["restock"])
        self.assertEqual(wps[0]["carrier"]["restock_amount"], 3090)
        # tritium_in_market is the tritium aboard YOUR carrier's market — its
        # own reserve, not stock some station is selling. It drains by exactly
        # fuel_used each jump while the tank is topped up from it.
        self.assertEqual(wps[0]["carrier"]["tritium_onboard"], 2090)
        self.assertEqual(wps[1]["carrier"]["tritium_onboard"], 1993)
        self.assertEqual(
            wps[0]["carrier"]["tritium_onboard"] - wps[1]["carrier"]["tritium_onboard"],
            wps[1]["carrier"]["fuel_used"])
        self.assertEqual(wps[1]["carrier"]["distance"], 499.5)
        self.assertEqual(wps[1]["carrier"]["fuel_used"], 97)
        self.assertTrue(wps[1]["carrier"]["icy_ring"])
        self.assertTrue(wps[1]["carrier"]["pristine"])

    def test_stops_are_still_cross_referenced_against_journals(self):
        # The whole point of tracking carrier stops here rather than on Spansh:
        # a stop you've already flown must show as flown.
        s = routes.import_route(carrier_export())
        local = {"Colonia": system_record("Colonia", honked=True, fully_fss=True)}
        wps = routes.get_route(s["file"], local)["waypoints_list"]
        self.assertEqual(wps[0]["status"], "unvisited")
        self.assertNotEqual(wps[1]["status"], "unvisited")

    def test_ship_routes_get_no_carrier_block(self):
        s = routes.import_route({
            "parameters": {"source": "Sol", "destination": "Sol"},
            "result": [{"name": "Sol", "x": 0, "y": 0, "z": 0, "jumps": 1, "bodies": []}],
        })
        wps = routes.get_route(s["file"], {})["waypoints_list"]
        self.assertNotIn("carrier", wps[0])


class TestProjection(CarrierRouteTest):
    """Re-projecting the plot against what the carrier is really holding.

    Spansh's fuel columns are computed from whatever its form was told — for a
    plot made with "calculate starting fuel" that's an *empty* carrier, so it
    demands you load the whole trip's tritium even when it's already aboard.
    The distances and per-leg burn are real; the fuel state is an assumption.
    """

    def stops(self, *fuel_used):
        return [{"name": f"S{i}", "fuel_used": u, "distance": 100 if i else 0}
                for i, u in enumerate(fuel_used)]

    def test_the_tank_reads_full_while_the_reserve_drains(self):
        # Burn-then-top-up, matching how the plotter reports it — otherwise the
        # same fuel state renders differently here than on Spansh's own page.
        p = routes.project_carrier(self.stops(0, 100, 100), tank=1000, reserve=500)
        self.assertEqual(p["per_stop"][1], {"tank": 1000, "reserve": 400, "short": False})
        self.assertEqual(p["per_stop"][2], {"tank": 1000, "reserve": 300, "short": False})

    def test_the_tank_only_falls_once_the_reserve_is_gone(self):
        p = routes.project_carrier(self.stops(0, 100, 100, 100), tank=1000, reserve=150)
        # Stop 2 spends the last 50 t topping the tank back to 950, so the tank
        # holds there and only stop 3 eats into it.
        self.assertEqual(p["per_stop"][2], {"tank": 950, "reserve": 0, "short": False})
        self.assertEqual(p["dry_index"], 2)
        self.assertEqual(p["per_stop"][3]["tank"], 850)

    def test_fuel_you_already_have_is_not_demanded_again(self):
        p = routes.project_carrier(self.stops(0, 100, 100), tank=1000, reserve=2905)
        self.assertTrue(p["reachable"])
        self.assertEqual(p["needed"], 200)
        self.assertEqual(p["aboard"], 3905)
        self.assertEqual(p["spare"], 3705)

    def test_running_out_is_reported_with_where_and_how_short(self):
        p = routes.project_carrier(self.stops(0, 100, 100, 100), tank=150, reserve=0)
        self.assertFalse(p["reachable"])
        self.assertEqual(p["strands_at"], 2)
        self.assertEqual(p["strands_system"], "S2")
        self.assertEqual(p["spare"], 150 - 300)

    def test_projecting_from_where_you_are_ignores_legs_behind_you(self):
        # Nine stops into a 35-stop plot, the fuel question is about what's left
        # — the tritium already burnt is not a claim on what you carry now.
        p = routes.project_carrier(self.stops(0, 100, 100, 100), tank=1000, reserve=0,
                                   from_index=2)
        self.assertEqual(p["stops_ahead"], 1)
        self.assertEqual(p["needed"], 100)
        self.assertNotIn(1, p["per_stop"])

    def test_the_anchor_is_the_latest_pass_through_a_repeated_system(self):
        stops = [{"name": "A"}, {"name": "B"}, {"name": "A"}]
        self.assertEqual(routes._current_stop_index(stops, "a"), 2)

    def test_a_system_off_the_route_anchors_at_the_start(self):
        self.assertEqual(routes._current_stop_index([{"name": "A"}], "Sol"), 0)


class TestProjectionThroughGetRoute(CarrierRouteTest):

    def ledger(self, **over):
        led = {"tank": 1000, "reserve": 2905, "reserve_known": True}
        led.update(over)
        return led

    def test_stops_carry_both_spanshs_numbers_and_yours(self):
        # Spansh's own answer stays inspectable beside the recomputed one.
        s = routes.import_route(carrier_export())
        wps = routes.get_route(s["file"], {}, fuel=self.ledger())["waypoints_list"]
        self.assertEqual(wps[1]["carrier"]["tritium_onboard"], 1993)   # Spansh
        self.assertEqual(wps[1]["carrier"]["projected_reserve"], 2808)  # yours

    def test_no_baseline_means_no_projection_not_a_guessed_one(self):
        s = routes.import_route(carrier_export())
        r = routes.get_route(s["file"], {}, fuel=self.ledger(reserve=None, reserve_known=False))
        self.assertIsNone(r["projection"])
        self.assertNotIn("projected_tank", r["waypoints_list"][0]["carrier"])

    def test_ship_routes_are_never_projected(self):
        s = routes.import_route({
            "parameters": {"source": "Sol", "destination": "Sol"},
            "result": [{"name": "Sol", "x": 0, "y": 0, "z": 0, "jumps": 1, "bodies": []}],
        })
        r = routes.get_route(s["file"], {}, fuel=self.ledger(), current_system="Sol")
        self.assertIsNone(r["projection"])


if __name__ == "__main__":
    unittest.main()
