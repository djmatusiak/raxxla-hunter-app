"""colonisation_model.py / colonisation_plans.py — forecasting a colony plan."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import colonisation_data
import colonisation_model as cm
import colonisation_plans
from tests.support import fixture_model, isolated_app, system_record

CAT = colonisation_data.load()


def body(bid, name, cls, landable=False, parent=None, **over):
    b = {"id": bid, "name": f"Sys {name}", "planet_class": cls, "landable": landable,
         "atmosphere": "None", "parents": [{"Planet": parent}] if parent is not None else [{"Star": 0}],
         "biological_count": 0, "geological_count": 0, "distance_ls": 100 * bid}
    b.update(over)
    return b


REC = system_record("Sys", bodies={
    0: {"id": 0, "name": "Sys A", "star_type": "K", "distance_ls": 0},
    1: body(1, "1", "Earthlike body"),
    2: body(2, "1 a", "Rocky body", landable=True, parent=1, biological_count=2),
    3: body(3, "2", "Sudarsky class I gas giant", rings=[{"name": "r"}], reserve_level="PristineResources"),
})


def plan(*sites):
    return {"system": "Sys", "sites": [
        {"uid": f"s{i}", "facility": f, "body": f"Sys {b}" if b else None, "status": "plan", "name": ""}
        for i, (f, b) in enumerate(sites)]}


class TestPoints(unittest.TestCase):

    def test_t1_gives_t2_and_t2_builds_give_t3(self):
        fc = cm.forecast(plan(("outpost_civilian", "1"), ("inst_satellite", "1"),
                              ("inst_medical", "1")), REC, CAT)
        self.assertEqual([r["balance"] for r in fc["sites"]],
                         [{"t2": 1, "t3": 0}, {"t2": 2, "t3": 0}, {"t2": 1, "t3": 1}])

    def test_primary_is_free_and_t3_needs_six(self):
        fc = cm.forecast(plan(("orbis", "1"), ("ocellus", "2")), REC, CAT)
        self.assertEqual(fc["sites"][0]["cost"], {"t2": 0, "t3": 0})
        self.assertEqual(fc["sites"][1]["cost"]["t3"], 6)
        self.assertTrue(any("short of points" in w for w in fc["sites"][1]["warnings"]))

    def test_escalation_from_third_port(self):
        esc = CAT["escalation"]
        orbis = colonisation_data.by_id()["orbis"]
        cor = colonisation_data.by_id()["coriolis"]
        self.assertEqual(cm.escalated_cost(orbis, 0, esc)[0]["t3"], 6)
        self.assertEqual(cm.escalated_cost(orbis, 1, esc)[0]["t3"], 6)
        self.assertEqual(cm.escalated_cost(orbis, 2, esc), ({"t2": 0, "t3": 12}, True))
        self.assertEqual(cm.escalated_cost(orbis, 3, esc)[0]["t3"], 18)
        self.assertEqual(cm.escalated_cost(cor, 2, esc)[0]["t2"], 5)
        self.assertEqual(cm.escalated_cost(cor, 3, esc)[0]["t2"], 7)
        sat = colonisation_data.by_id()["inst_satellite"]
        self.assertEqual(cm.escalated_cost(sat, 9, esc), ({"t2": 0, "t3": 0}, False))


class TestWarnings(unittest.TestCase):

    def test_primary_must_be_orbital_port(self):
        fc = cm.forecast(plan(("lpp", "1 a")), REC, CAT)
        self.assertTrue(any("primary" in w for w in fc["sites"][0]["warnings"]))

    def test_surface_on_non_landable_and_missing_prereq(self):
        fc = cm.forecast(plan(("coriolis", "1"), ("set_tourism", "1")), REC, CAT)
        w = " ".join(fc["sites"][1]["warnings"])
        self.assertIn("isn't landable", w)
        self.assertIn("Satellite", w)

    def test_prereq_any_size(self):
        fc = cm.forecast(plan(("coriolis", "1"), ("set_military_large", "1 a"),
                              ("inst_military", "1")), REC, CAT)
        self.assertFalse(any("needs" in w for w in fc["sites"][2]["warnings"]))


class TestScoresAndEconomies(unittest.TestCase):

    def test_primary_multiplier(self):
        fc = cm.forecast(plan(("coriolis", "1")), REC, CAT)
        self.assertAlmostEqual(fc["scores"]["wealth"], 3 * 1.4)
        self.assertAlmostEqual(fc["scores"]["tech"], 2 * 1.2)

    def test_colony_port_on_elw_takes_elw_economies(self):
        fc = cm.forecast(plan(("coriolis", "1")), REC, CAT)
        econ = {m["economy"] for m in fc["economies"]["ports"][0]["mix"]}
        self.assertEqual(econ, {"Agriculture", "High Tech", "Military", "Tourism"})

    def test_strong_link_boost_beats_weak_link(self):
        # Space farm orbiting the ELW (strong, boosted) vs on the gas giant (weak).
        strong = cm.forecast(plan(("outpost_military", "1"), ("inst_spacefarm", "1")), REC, CAT)
        weak = cm.forecast(plan(("outpost_military", "1"), ("inst_spacefarm", "2")), REC, CAT)
        pct = lambda fc: next(m["pct"] for m in fc["economies"]["ports"][0]["mix"]
                              if m["economy"] == "Agriculture")
        self.assertGreater(pct(strong), pct(weak))


class TestHaulAndSuggest(unittest.TestCase):

    def test_haul_uses_catalogue_bills_scaled_for_primary(self):
        fc = cm.forecast(plan(("coriolis", "1"), ("inst_satellite", "1")), REC, CAT, cargo_capacity=500)
        self.assertEqual(fc["haul"]["total"], 70533 + 6721)
        sat = next(r for r in fc["sites"] if r["facility"] == "inst_satellite")
        self.assertEqual(sum(n["amount"] for n in sat["need"]), 6721)
        prim = fc["sites"][0]
        self.assertAlmostEqual(sum(n["amount"] for n in prim["need"]), 70533, delta=40)
        self.assertEqual(fc["haul"]["trips"], -(-fc["haul"]["remaining"] // 500))
        # "next" is the first unbuilt site's share of each commodity.
        steel = next(b for b in fc["haul"]["buy_list"] if b["key"] == "steel")
        self.assertEqual(steel["next"], next(n["amount"] for n in prim["need"] if n["key"] == "steel"))

    def test_observed_primary_bill_beats_scaled_one(self):
        bills = {"t2orb_primary": {"steel": ("Steel", 123)}}
        fc = cm.forecast(plan(("coriolis", "1")), REC, CAT, bills)
        self.assertEqual(fc["sites"][0]["need"], [{"key": "steel", "name": "Steel", "amount": 123}])

    def test_observed_bills_from_depots(self):
        log = [{"kind": "depot", "site_kind": "orbital", "resources": [
            {"key": "steel", "name": "Steel", "required": 6721, "provided": 0, "payment": 1}]}]
        self.assertEqual(cm.observed_bills(log), {"inst1": {"steel": ("Steel", 6721)}})

    def test_suggest_reaches_t3_port_affordably(self):
        p = plan(("coriolis", "1"), ("orbis", "2"),
                 ("inst_satellite", "1"), ("inst_comms", "1"), ("inst_relay", "2"),
                 ("inst_spacefarm", "2"), ("inst_mining", "2"), ("inst_pirate", "2"),
                 ("inst_medical", "1"), ("inst_government", "1"), ("inst_spacebar", "1"),
                 ("inst_security", "2"), ("set_bio", "1 a"))
        p["slots"] = {"Sys 1": {"orbital": 10}, "Sys 2": {"orbital": 10}}
        out = cm.suggest_order(p, CAT)
        self.assertEqual(out["sites"][0]["facility"], "coriolis")
        fc = cm.forecast(out, REC, CAT)
        self.assertEqual(fc["warnings"], [])
        self.assertEqual(sorted(s["uid"] for s in out["sites"]), sorted(s["uid"] for s in p["sites"]))


class TestMilestonesAndBuffs(unittest.TestCase):

    def project(self, facilities, status, kind="orbital", **over):
        return {"name": "Site", "status": status, "site_kind": kind, "progress": 0.5,
                "first_seen": "2026-10-01T00:00:00Z", "became": None,
                "guess": {"facilities": facilities},
                "resources": [{"key": "steel", "remaining": 40}], **over}

    def test_journal_builds_tick_off_matching_sites(self):
        projs = [self.project(["coriolis"], "complete", kind="primary"),
                 self.project(["inst_satellite", "inst_comms"], "active")]
        fc = cm.forecast(plan(("coriolis", "1"), ("inst_comms", "1"), ("inst_satellite", "1")),
                         REC, CAT, projects=projs)
        self.assertEqual([r["state"] for r in fc["sites"]], ["built", "building", "planned"])
        self.assertEqual(fc["sites"][1]["need"], [{"key": "steel", "name": "Steel", "amount": 40}])
        self.assertEqual(fc["milestones"]["built"], 1)
        self.assertEqual(fc["milestones"]["next"]["facility_name"], "Communication Station")

    def test_build_matches_the_site_named_after_it(self):
        # HIP 17465: Rintaro Prospect is the relay on 5 a, not the first relay.
        projs = [self.project(["inst_relay"], "complete", name="Rippert Sanctuary", first_seen="2026-09-19"),
                 self.project(["inst_relay"], "complete", name="Rintaro Prospect", first_seen="2026-10-17")]
        p = plan(("coriolis", "1"), ("inst_relay", "1"), ("inst_relay", "2"))
        p["sites"][1]["name"] = "Rintaro Prospect"
        p["slots"] = {"Sys 1": {"orbital": 3}, "Sys 2": {"orbital": 3}}
        fc = cm.forecast(p, REC, CAT, projects=projs)
        self.assertEqual(fc["sites"][1]["journal"]["name"], "Rintaro Prospect")
        self.assertEqual(fc["sites"][2]["journal"]["name"], "Rippert Sanctuary")

    def test_manual_built_checkbox(self):
        p = plan(("coriolis", "1"), ("inst_satellite", "1"))
        p["sites"][1]["status"] = "built"
        fc = cm.forecast(p, REC, CAT)
        self.assertEqual(fc["sites"][1]["state"], "built")
        self.assertEqual(fc["sites"][1]["need"], [])

    def test_site_effects_and_unlocks(self):
        fc = cm.forecast(plan(("coriolis", "1"), ("inst_medical", "1")), REC, CAT)
        med = fc["sites"][1]
        self.assertAlmostEqual(med["effects"]["tech"], 3 * 0.75)
        self.assertAlmostEqual(med["effects"]["sol"], 5 * 0.8)
        self.assertIn("Vista Genomics at T1 Surface or T2 orbital ports", fc["unlocks"])

    def test_strong_link_unlock_needs_a_port_on_the_same_body(self):
        # DaftMav v3: a Satellite brings UC & VG only to a port on its body.
        p = plan(("coriolis", "1"), ("inst_satellite", "2"))
        p["slots"] = {"Sys 2": {"orbital": 3}}
        away = cm.forecast(p, REC, CAT)
        self.assertFalse(away["sites"][1]["strong_linked"])
        self.assertFalse(any("Cartographics" in u for u in away["unlocks"]))
        p["sites"][1]["body"] = "Sys 1"
        p["slots"] = {"Sys 1": {"orbital": 3}}
        here = cm.forecast(p, REC, CAT)
        self.assertTrue(here["sites"][1]["strong_linked"])
        self.assertTrue(any("Cartographics" in u for u in here["unlocks"]))
        self.assertEqual(here["sites"][1]["enables"], ["Tourist Settlements"])

    def test_primary_bill_is_exact_and_settlements_add_population(self):
        fc = cm.forecast(plan(("ocellus", "1"), ("set_agriculture", "1 a")), REC, CAT)
        need = {n["key"]: n["amount"] for n in fc["sites"][0]["need"]}
        # Real depots (Boscovich Territory, McTiernan's Pride): exact numbers.
        self.assertEqual((need["steel"], need["cmmcomposite"], need["liquidoxygen"]), (67024, 51004, 17514))
        self.assertEqual(sum(need.values()), 242742)
        self.assertEqual(fc["scores"]["pop"], 5 + 1)

    def test_slot_overflow_warns_and_override_clears_it(self):
        p = plan(("coriolis", "1"), ("inst_satellite", "1"), ("inst_comms", "1"))
        self.assertTrue(any("slot" in w for w in cm.forecast(p, REC, CAT)["warnings"]))
        p["slots"] = {"Sys 1": {"orbital": 3}}
        self.assertFalse(any("slot" in w for w in cm.forecast(p, REC, CAT)["warnings"]))


class TestSlotTotals(unittest.TestCase):

    def test_totals_are_shared_out_and_set_bodies_kept(self):
        views = cm.body_views(REC, {"Sys 1": {"orbital": 4}}, {"orbital": 10, "surface": 5})
        by = {v["name"]: v for v in views}
        self.assertEqual(sum(v["slots"]["orbital"] for v in views), 10)
        self.assertEqual(by["Sys 1"]["slots"]["orbital"], 4)          # set by hand: kept
        self.assertEqual(sum(v["slots"]["surface"] for v in views), 5)
        self.assertEqual(by["Sys 1 a"]["slots"]["surface"], 5)        # the only landable
        self.assertEqual(by["Sys 2"]["slots"]["surface"], 0)

    def test_hot_landables_get_no_surface_slots(self):
        # Synuefai HR-T d4-7: 576 K has surface slots, 779 K and 1023 K none.
        rec = system_record("Sys", bodies={
            1: body(1, "1", "High metal content body", landable=True, radius=2700000, temperature=779),
            2: body(2, "2", "High metal content body", landable=True, radius=4400000, temperature=576),
        })
        by = {v["name"]: v for v in cm.body_views(rec, None, {"surface": 4})}
        self.assertTrue(by["Sys 1"]["too_hot"])
        self.assertEqual(by["Sys 1"]["slots"]["surface"], 0)
        self.assertEqual(by["Sys 2"]["slots"]["surface"], 4)

    def test_body_with_only_orbital_set_still_shares_surface_total(self):
        # HIP 17465: bodies with just their orbital count entered kept their
        # guessed surface slots on top of the share-out — 22 surface vs 19.
        rec = system_record("Sys", bodies={
            1: body(1, "1", "Rocky body", landable=True, radius=3000000),
            2: body(2, "2", "Rocky body", landable=True, radius=3000000),
        })
        views = cm.body_views(rec, {"Sys 1": {"orbital": 3}}, {"orbital": 4, "surface": 5})
        self.assertEqual(sum(v["slots"]["surface"] for v in views), 5)
        self.assertEqual(sum(v["slots"]["orbital"] for v in views), 4)
        self.assertEqual({v["name"]: v["slots"]["orbital"] for v in views}["Sys 1"], 3)

    def test_share_largest_remainder(self):
        self.assertEqual(cm._share(5, {"a": 1, "b": 1, "c": 1}), {"a": 2, "b": 2, "c": 1})
        self.assertEqual(cm._share(0, {"a": 1}), {"a": 0})


class TestBodyOrder(unittest.TestCase):

    def test_moons_follow_their_planet_even_when_closer(self):
        rec = system_record("Sys", bodies={
            0: {"id": 0, "name": "Sys", "star_type": "B", "distance_ls": 0},
            5: body(5, "5", "High metal content body", distance_ls=576),
            6: body(6, "5 a", "Rocky body", landable=True, parent=5, distance_ls=575),
            7: body(7, "5 c", "Rocky body", landable=True, parent=5, distance_ls=575),
            8: body(8, "5 b", "Rocky body", landable=True, parent=5, distance_ls=575),
            9: body(9, "4", "Metal rich body", distance_ls=79),
            10: body(10, "6", "Sudarsky class III gas giant", distance_ls=1022),
            11: body(11, "6 a", "Rocky body", landable=True, parent=10, distance_ls=1021),
        })
        order = [v["short"] for v in cm.body_views(rec)]
        self.assertEqual(order, ["Sys", "4", "5", "5 a", "5 b", "5 c", "6", "6 a"])


class TestExisting(unittest.TestCase):

    def test_other_commanders_builds_are_found_and_guessed(self):
        # HIP 17468: settlements known from docks, installations from FSS.
        rec = system_record("Sys", bodies={}, signals=[
            {"signal_name": "White Relay", "signal_type": "Installation"},
            {"signal_name": "Planetary Construction Site: Longo Depot", "signal_type": "Installation"},
            {"signal_name": "Planetary Construction Site: Matsuda Excavation Facility", "signal_type": "Installation"},
            {"signal_name": "Some Carrier", "signal_type": "FleetCarrier"}])
        log = [{"kind": "dock", "system": "Sys", "market_id": 1, "station": "Matsuda Excavation Facility",
                "station_type": "OnFootSettlement", "economies": {"Extraction": 1.8}},
               {"kind": "dock", "system": "Sys", "market_id": 2, "station": "Stride Chemical Silo",
                "station_type": "OnFootSettlement", "economies": {"Industrial": 1.4}},
               {"kind": "dock", "system": "Sys", "market_id": 3, "station": "Nightingale Prospect",
                "station_type": "CraterPort", "economies": {"Extraction": 3.0}}]
        projects = [{"name": "Nightingale Prospect", "aliases": [], "became": None}]
        ex = {e["name"]: e for e in cm.existing_facilities(rec, log, projects, [])}
        self.assertEqual(ex["Matsuda Excavation Facility"]["guess"], "set_extraction_large")
        self.assertEqual(ex["Stride Chemical Silo"]["guess"], "set_industrial_medium")
        self.assertIsNone(ex["White Relay"]["guess"])
        self.assertIn("inst_relay", ex["White Relay"]["candidates"])
        self.assertEqual(ex["Longo Depot"]["kind"], "construction")
        self.assertNotIn("Nightingale Prospect", ex)          # your own tracked build
        self.assertNotIn("Some Carrier", ex)

    def test_sites_already_in_the_plan_are_not_listed(self):
        rec = system_record("Sys", bodies={}, signals=[{"signal_name": "White Relay", "signal_type": "Installation"}])
        rows = [{"name": "White Relay", "journal": None}]
        self.assertEqual(cm.existing_facilities(rec, [], [], rows), [])


class TestMiningMissions(unittest.TestCase):

    def test_any_extraction_or_refinery_link_blocks_mining_missions(self):
        # Red's HIP 17468 idea: an Industrial port on icy 5 a, no Extraction /
        # Refinery facilities anywhere (they'd weak-link ~0.05 to it).
        rec = system_record("Sys", bodies={
            1: body(1, "1", "Icy body", landable=True, radius=3000000),
            2: body(2, "2", "Rocky body", landable=True, radius=3000000)})
        slots = {"Sys 1": {"surface": 4}, "Sys 2": {"surface": 4}}
        clean = {"system": "Sys", "slots": slots, "sites": [
            {"uid": "a", "facility": "pout_industrial", "body": "Sys 1", "status": "plan"},
            {"uid": "b", "facility": "hub_hightech", "body": "Sys 1", "status": "plan"}]}
        port = cm.forecast(clean, rec, CAT)["economies"]["ports"][0]
        self.assertTrue(port["mining_missions"])
        dirty = {**clean, "sites": clean["sites"] + [
            {"uid": "c", "facility": "set_extraction", "body": "Sys 2", "status": "plan"}]}
        port = cm.forecast(dirty, rec, CAT)["economies"]["ports"][0]
        self.assertFalse(port["mining_missions"])
        self.assertIn("Extraction Settlement (Small) on 2", port["mining_blockers"])


class TestPhases(unittest.TestCase):

    def test_phases_end_at_ports_and_rows_explain_themselves(self):
        p = plan(("coriolis", "1"), ("inst_satellite", "1"), ("inst_medical", "1"),
                 ("inst_comms", "1"), ("set_bio_large", "1 a"), ("inst_relay", "2"),
                 ("set_tourism_large", "1 a"), ("orbis", "2"), ("inst_spacebar", "1"))
        p["slots"] = {"Sys 1": {"orbital": 9}, "Sys 2": {"orbital": 9}, "Sys 1 a": {"surface": 9}}
        fc = cm.forecast(p, REC, CAT)
        self.assertEqual([(ph["start"], ph["end"]) for ph in fc["phases"]], [(0, 0), (1, 7), (8, 8)])
        self.assertIn("Orbis", fc["phases"][1]["title"])
        self.assertEqual(fc["phases"][2]["title"], "Fill out the system")
        why = [r["why"] for r in fc["sites"]]
        self.assertIn("4 weeks", why[0])
        self.assertIn("+1 T2", why[1])
        self.assertIn("toward the Orbis Starport", why[2])
        self.assertIn("Needed before: Tourism Settlement (Large)", why[1])
        self.assertIn("Affordable now: costs 6 T3", why[7])
        self.assertIn("Unlocks", why[8])


class TestLayout(unittest.TestCase):

    def test_generated_layout_is_affordable_and_reaches_t3(self):
        import colonisation_layout as cl
        rec = system_record("Sys", bodies={
            0: {"id": 0, "name": "Sys A", "star_type": "K", "distance_ls": 0},
            1: body(1, "1", "Sudarsky class I gas giant", radius=30000000),
            **{i: body(i, f"1 {c}", "Rocky body", landable=True, parent=1, radius=2000000,
                       biological_count=1) for i, c in zip(range(2, 8), "abcdef")},
            8: body(8, "2", "Earthlike body", radius=6000000),
            9: body(9, "2 a", "Rocky body", landable=True, parent=8, radius=3000000),
        })
        g = cl.generate(rec, CAT, {"primary": "t2", "extra_t3": 2})
        fc = cm.forecast({"system": "Sys", "sites": g["sites"]}, rec, CAT)
        self.assertEqual(fc["warnings"], [])
        self.assertEqual(fc["sites"][0]["facility"], "coriolis")
        self.assertEqual(sum(1 for r in fc["sites"] if r["tier"] == 3), 2)

    def test_big_ports_spread_across_bodies(self):
        # Synuefai HR-T d4-7 put an Ocellus and an Orbis around the same water
        # world; facilities only link to the top port on a body, so the second
        # belongs elsewhere when another body has a free orbital slot.
        import colonisation_layout as cl
        rec = system_record("Sys", bodies={
            0: {"id": 0, "name": "Sys A", "star_type": "F", "distance_ls": 0},
            1: body(1, "1", "Water world", radius=6000000),
            2: body(2, "1 a", "Rocky body", landable=True, parent=1, radius=2000000),
            3: body(3, "2", "High metal content body", radius=3000000, terraform="Terraformable"),
            4: body(4, "3", "High metal content body", landable=True, radius=3000000),
        })
        slots = {"Sys 1": {"orbital": 2}, "Sys 1 a": {"surface": 6}, "Sys 2": {"orbital": 4},
                 "Sys 3": {"orbital": 2, "surface": 6}}
        g = cl.generate(rec, CAT, {"primary": "t3", "extra_t3": 2}, slots)
        ports = [s["body"] for s in g["sites"] if s["facility"] in ("ocellus", "orbis", "lpp")]
        self.assertEqual(len(ports), 3)
        self.assertEqual(len(set(ports)), 3, ports)

    def test_dodec_option_takes_an_orbital_t3_and_brings_tech_broker(self):
        import colonisation_layout as cl
        rec = system_record("Sys", bodies={
            0: {"id": 0, "name": "Sys A", "star_type": "F", "distance_ls": 0},
            1: body(1, "1", "Water world", radius=6000000),
            2: body(2, "1 a", "Rocky body", landable=True, parent=1, radius=2000000),
            3: body(3, "2", "High metal content body", radius=3000000),
            4: body(4, "3", "High metal content body", landable=True, radius=3000000),
        })
        slots = {"Sys 1": {"orbital": 2}, "Sys 1 a": {"surface": 6}, "Sys 2": {"orbital": 4},
                 "Sys 3": {"orbital": 2, "surface": 6}}
        g = cl.generate(rec, CAT, {"primary": "t3", "extra_t3": 2, "dodec": True}, slots)
        facs = [s["facility"] for s in g["sites"]]
        self.assertIn("dodec", facs)
        self.assertNotIn("orbis", facs)
        fc = cm.forecast({"system": "Sys", "sites": g["sites"], "slots": slots}, rec, CAT)
        self.assertIn("Human Tech Broker", fc["unlocks"])

    def test_arx_dodec_needs_no_hauling_but_keeps_points(self):
        p = plan(("ocellus", "1"), ("dodec", "2"))
        hauled = cm.forecast(p, REC, CAT)
        p["sites"][1]["arx"] = True
        arx = cm.forecast(p, REC, CAT)
        self.assertEqual(arx["sites"][1]["need"], [])
        self.assertEqual(hauled["haul"]["remaining"] - arx["haul"]["remaining"], 236304)
        self.assertEqual(arx["sites"][1]["cost"], hauled["sites"][1]["cost"])

    def test_generator_puts_strong_link_installations_by_a_port(self):
        import colonisation_layout as cl
        rec = system_record("Sys", bodies={
            0: {"id": 0, "name": "Sys A", "star_type": "F", "distance_ls": 0},
            1: body(1, "1", "Water world", radius=6000000),
            2: body(2, "1 a", "Rocky body", landable=True, parent=1, radius=2000000),
            3: body(3, "2", "Icy body", radius=3000000),
            4: body(4, "3", "Icy body", radius=3000000),
        })
        slots = {"Sys 1": {"orbital": 6}, "Sys 1 a": {"surface": 4}, "Sys 2": {"orbital": 6}, "Sys 3": {"orbital": 6}}
        g = cl.generate(rec, CAT, {"primary": "t2", "extra_t3": 0, "max_sites": 12}, slots)
        sats = [s["body"] for s in g["sites"] if s["facility"] in ("inst_satellite", "inst_comms", "inst_relay")]
        self.assertTrue(sats)
        self.assertIn("Sys 1", sats)        # by the hub's port, where their services land

    def test_markets_goal_covers_more_commodities(self):
        import colonisation_layout as cl
        rec = system_record("Sys", bodies={
            0: {"id": 0, "name": "Sys A", "star_type": "F", "distance_ls": 0},
            1: body(1, "1", "Water world", radius=6000000),
            2: body(2, "1 a", "Rocky body", landable=True, parent=1, radius=2000000),
            3: body(3, "2", "Rocky body", landable=True, radius=3000000),
            4: body(4, "3", "Icy body", landable=True, radius=3000000),
            5: body(5, "4", "Sudarsky class I gas giant", radius=30000000),
        })
        slots = {"Sys 1": {"orbital": 3}, "Sys 1 a": {"surface": 4}, "Sys 2": {"orbital": 2, "surface": 4},
                 "Sys 3": {"orbital": 2, "surface": 4}, "Sys 4": {"orbital": 3}}
        got = {}
        for goal in ("balanced", "markets"):
            g = cl.generate(rec, CAT, {"primary": "t2", "extra_t3": 2, "goal": goal, "max_sites": 30}, slots)
            fc = cm.forecast({"system": "Sys", "sites": g["sites"], "slots": slots}, rec, CAT)
            self.assertEqual(fc["warnings"], [])
            got[goal] = fc["markets"]["count"]
        self.assertGreaterEqual(got["markets"], got["balanced"])
        self.assertEqual(got["markets"], 55)     # incl. Insulating Membrane: orbital Refinery only

    def test_markets_goal_anchors_portless_bodies_with_outposts(self):
        # Synuefai HR-T d4-7: settlements on bodies with no port only reach
        # the markets as weak links; a free T1 outpost makes them strong.
        import colonisation_layout as cl
        rec = system_record("Sys", bodies={
            0: {"id": 0, "name": "Sys A", "star_type": "F", "distance_ls": 0},
            1: body(1, "1", "Water world", radius=6000000),
            2: body(2, "1 a", "Rocky body", landable=True, parent=1, radius=2000000),
            3: body(3, "2", "High metal content body", landable=True, radius=3000000),
        })
        slots = {"Sys 1": {"orbital": 3}, "Sys 1 a": {"surface": 3}, "Sys 2": {"orbital": 1, "surface": 4}}
        got = {}
        for goal in ("balanced", "markets"):
            g = cl.generate(rec, CAT, {"primary": "t2", "extra_t3": 0, "goal": goal, "max_sites": 12}, slots)
            fc = cm.forecast({"system": "Sys", "sites": g["sites"], "slots": slots}, rec, CAT)
            self.assertEqual(fc["warnings"], [])
            got[goal] = (g, fc)
        g, fc = got["markets"]
        outposts = [s for s in g["sites"] if s["facility"].startswith(("outpost_", "pout_")) and s["body"] == "Sys 2"]
        self.assertEqual(len(outposts), 1)
        self.assertTrue(any(r["strong_linked"] for r in fc["sites"] if r["body_short"] == "2"))
        self.assertGreater(cl.strong_links(fc), cl.strong_links(got["balanced"][1]))
        self.assertFalse(any(s["facility"].startswith(("outpost_", "pout_")) for s in got["balanced"][0]["sites"][1:]))

    def test_large_pads_asteroid_and_kept_ports(self):
        # Synuefai HR-T d4-7: the author wants large pads everywhere, the Dodec where
        # he put it, and an Asteroid Base in an icy ring.
        import colonisation_layout as cl
        rec = system_record("Sys", bodies={
            0: {"id": 0, "name": "Sys A", "star_type": "F", "distance_ls": 0},
            1: body(1, "1", "Water world", radius=6000000),
            2: body(2, "1 a", "Rocky body", landable=True, parent=1, radius=2000000),
            3: body(3, "2", "High metal content body", landable=True, radius=3000000),
            4: body(4, "3", "High metal content body", radius=3000000),
            5: {**body(5, "4", "Icy body", radius=3000000), "rings": [{"name": "Sys 4 A Ring", "class": "Icy"}]},
            6: {**body(6, "5", "Icy body", radius=3000000), "rings": [{"name": "Sys 5 A Ring", "class": "Rocky"}]},
        })
        # Both rings have an orbital slot, but only 4's is an asteroid site.
        slots = {"Sys 1": {"orbital": 3}, "Sys 1 a": {"surface": 3}, "Sys 2": {"orbital": 1, "surface": 4},
                 "Sys 3": {"orbital": 1}, "Sys 4": {"orbital": 1, "asteroid": True}, "Sys 5": {"orbital": 1}}
        opts = {"primary": "t3", "goal": "markets", "max_sites": 30, "large_pads": True,
                "asteroid": True, "keep_ports": True}
        g = cl.generate(rec, CAT, opts, slots, None, None, [{"facility": "dodec", "body": "Sys 3"}])
        facs = {f["id"]: f for f in CAT["facilities"]}
        ports = [(s["facility"], s["body"]) for s in g["sites"] if facs[s["facility"]]["port"]]
        self.assertIn(("dodec", "Sys 3"), ports)
        self.assertIn(("asteroid", "Sys 4"), ports)                 # the ticked asteroid site
        self.assertTrue(all(facs[f]["pad"] == "L" for f, _ in ports), ports)
        self.assertFalse(any(f == "lpp" for f, _ in ports))         # kept ports replace the picked ones
        fc = cm.forecast({"system": "Sys", "sites": g["sites"], "slots": slots}, rec, CAT)
        self.assertEqual(fc["warnings"], [])
        self.assertEqual(cl.options({"asteroid": 1})["asteroid"], True)
        # No ticked site: no Asteroid Base, and a note saying where to look.
        del slots["Sys 4"]["asteroid"]
        g = cl.generate(rec, CAT, opts, slots, None, None, [{"facility": "dodec", "body": "Sys 3"}])
        self.assertNotIn("asteroid", [s["facility"] for s in g["sites"]])
        self.assertTrue(any("asteroid site" in n for n in g["notes"]))
        self.assertEqual(colonisation_plans.clean("Sys", {"sites": [], "slots": {"Sys 4": {"orbital": 1, "asteroid": 1}}},
                                                  set())["slots"], {"Sys 4": {"orbital": 1, "asteroid": True}})

    def test_stock_bulk_and_trickle(self):
        # Learned from real colony ports: 1.0+ of a good's producers is bulk,
        # less is a trickle; deeper with weight and with population.
        from collections import Counter
        mix = Counter({"Refinery": 1.4, "High Tech": 0.15})
        s = cm.stock(mix, "orbital", 180_000_000, CAT)
        self.assertEqual(s["steel"]["kind"], "bulk")
        self.assertEqual(s["advancedcatalysers"]["kind"], "trickle")
        self.assertGreater(s["steel"]["est"], 10 * s["advancedcatalysers"]["est"])
        self.assertNotIn("cmmcomposite", s)                           # surface-only good
        more = cm.stock(Counter({"Refinery": 2.8}), "orbital", 180_000_000, CAT)["steel"]["est"]
        bigger = cm.stock(mix, "orbital", 1_800_000_000, CAT)["steel"]["est"]
        self.assertGreater(more, s["steel"]["est"])
        self.assertGreater(bigger, s["steel"]["est"])

    def test_goal_score_rewards_orbital_bulk_and_holds_a_security_floor(self):
        rec = system_record("Sys", bodies={
            1: body(1, "1", "High metal content body", radius=3000000),
            2: body(2, "2", "High metal content body", landable=True, radius=3000000)})
        slots = {"Sys 1": {"orbital": 3}, "Sys 2": {"orbital": 1, "surface": 3}}
        orb = cm.forecast({"system": "Sys", "slots": slots, "sites": [
            {"uid": "a", "facility": "coriolis", "body": "Sys 1", "status": "plan"}]}, rec, CAT)
        surf = cm.forecast({"system": "Sys", "slots": slots, "sites": [
            {"uid": "a", "facility": "outpost_civilian", "body": "Sys 1", "status": "plan"},
            {"uid": "b", "facility": "pout_civilian", "body": "Sys 2", "status": "plan"}]}, rec, CAT)
        self.assertIn("steel", orb["markets"]["bulk_orbital"])
        self.assertIn("steel", surf["markets"]["bulk_surface"])        # the orbital one is a medium-pad outpost
        g = orb["goal_score"]
        self.assertLess(g["security"], g["security_floor"])
        self.assertLess(g["parts"]["security"], 0)

    def test_max_goal_scores_at_least_the_markets_goal(self):
        import colonisation_layout as cl
        rec = system_record("Sys", bodies={
            0: {"id": 0, "name": "Sys A", "star_type": "F", "distance_ls": 0},
            1: body(1, "1", "Water world", radius=6000000),
            2: body(2, "1 a", "Rocky body", landable=True, parent=1, radius=2000000),
            3: body(3, "2", "High metal content body", landable=True, radius=3000000),
            4: body(4, "3", "High metal content body", radius=3000000),
        })
        slots = {"Sys 1": {"orbital": 3}, "Sys 1 a": {"surface": 4}, "Sys 2": {"orbital": 2, "surface": 4},
                 "Sys 3": {"orbital": 2}}
        got = {}
        for goal in ("markets", "max"):
            g = cl.generate(rec, CAT, {"primary": "t3", "extra_t3": 1, "goal": goal, "max_sites": 24}, slots)
            fc = cm.forecast({"system": "Sys", "sites": g["sites"], "slots": slots}, rec, CAT)
            self.assertEqual(fc["warnings"], [])
            got[goal] = fc["goal_score"]["total"]
        self.assertGreaterEqual(got["max"], got["markets"])

    def test_market_forecast_reads_economies(self):
        # A Refinery hub strongly linked to a rocky-body port (Refinery colony).
        rec = system_record("Sys", bodies={2: body(2, "2", "Rocky body", landable=True, radius=3000000)})
        p = {"system": "Sys", "sites": [
            {"uid": "a", "facility": "pout_civilian", "body": "Sys 2", "status": "plan"},
            {"uid": "b", "facility": "hub_refinery", "body": "Sys 2", "status": "plan"}],
            "slots": {"Sys 2": {"surface": 4}}}
        fc = cm.forecast(p, rec, CAT)
        port = fc["economies"]["ports"][0]
        self.assertEqual(port["market_economies"], ["Refinery"])
        self.assertIn("steel", port["produces"])
        self.assertNotIn("insulatingmembrane", port["produces"])   # ⊙ orbital-only Refinery good
        self.assertIn("steel", fc["markets"]["produced"])

    def test_generate_around_existing_sites(self):
        # HIP 17465: an outpost and two relays went in before any plan.
        import colonisation_layout as cl
        rec = system_record("Sys", bodies={
            0: {"id": 0, "name": "Sys A", "star_type": "B", "distance_ls": 0},
            1: body(1, "1", "Metal rich body", radius=400000),
            2: body(2, "5", "High metal content body", radius=4000000),
            3: body(3, "5 a", "Rocky body", landable=True, parent=2, radius=2000000),
            4: body(4, "6", "Sudarsky class III gas giant", radius=30000000),
            5: body(5, "6 a", "Rocky body", landable=True, parent=4, radius=2000000),
        })
        slots = {"Sys 1": {"orbital": 1}, "Sys 5": {"orbital": 3}, "Sys 5 a": {"surface": 4},
                 "Sys 6": {"orbital": 3}, "Sys 6 a": {"surface": 4}}
        keep = [{"uid": "k0", "facility": "outpost_commercial", "body": "Sys 1", "status": "built"},
                {"uid": "k1", "facility": "inst_relay", "body": "Sys 5", "status": "built"},
                {"uid": "k2", "facility": "inst_relay", "body": "Sys 6", "status": "built"}]
        g = cl.generate(rec, CAT, {"goal": "markets", "extra_t3": 2, "max_sites": 20}, slots, None, keep)
        self.assertEqual([s["uid"] for s in g["sites"][:3]], ["k0", "k1", "k2"])
        fc = cm.forecast({"system": "Sys", "sites": g["sites"], "slots": slots}, rec, CAT)
        self.assertEqual(fc["warnings"], [])
        self.assertGreaterEqual(sum(1 for r in fc["sites"] if r["tier"] == 3), 1)

    def test_options_clamped(self):
        import colonisation_layout as cl
        o = cl.options({"goal": "nope", "extra_t3": 99, "max_sites": 1, "primary": "x", "dodec": 1})
        self.assertIs(o["dodec"], True)
        self.assertEqual((o["goal"], o["extra_t3"], o["max_sites"], o["primary"]),
                         ("balanced", 4, 3, "t3"))


class TestPlanRoutes(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = colonisation_plans.STORE
        colonisation_plans.STORE = Path(self.tmp.name) / "colonisation_plans.json"

    def tearDown(self):
        colonisation_plans.STORE = self.saved
        self.tmp.cleanup()

    def test_put_get_delete(self):
        with isolated_app(fixture_model({"Sys": REC})) as (client, _tmp):
            r = client.put("/api/colonisation/plan/Sys", json=plan(("coriolis", "1")))
            self.assertEqual(r.status_code, 200)
            got = client.get("/api/colonisation/plan/Sys").get_json()
            self.assertTrue(got["saved"])
            self.assertEqual(got["forecast"]["sites"][0]["facility"], "coriolis")
            self.assertEqual(client.get("/api/colonisation/plans").get_json()[0]["system"], "Sys")
            self.assertTrue(client.delete("/api/colonisation/plan/Sys").get_json()["deleted"])
            self.assertFalse(client.get("/api/colonisation/plan/Sys").get_json()["saved"])

    def test_bad_facility_rejected(self):
        with isolated_app(fixture_model({"Sys": REC})) as (client, _tmp):
            r = client.put("/api/colonisation/plan/Sys", json={"sites": [{"facility": "deathstar"}]})
            self.assertEqual(r.status_code, 400)
        self.assertFalse(colonisation_plans.STORE.exists())


if __name__ == "__main__":
    unittest.main()
