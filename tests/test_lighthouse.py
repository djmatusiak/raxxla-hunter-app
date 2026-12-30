"""The link to Lighthouse (lighthouse.py): what leaves this computer, when, and to whom."""
from __future__ import annotations

import dataclasses
import io
import json
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import bond_ledger
import faction_watch
import contact_store
import contacts
import lighthouse
import net_gateway
from tests.support import fake_network, fixture_model, isolated_app, no_network, system_record

KEY = "a" * 64
OK = {"X-Raxxla-Control": "1"}
ORDER = {"id": "o-1", "for": "squad", "who": "Test Wing", "system": "SOME place", "needs": ["scan", "gold"], "note": "hi",
         "sent_at": None, "in_contract": False}


def body(name, **over):
    return {"id": 1, "name": name, "planet_class": "Icy body", "star_type": None, "distance_ls": 10.0, "gravity": 9.81,
            "mass_em": 1.0, "biological_count": 2, "genera_present": ["Tussock"], "organic": {}, "rings": [], **over}


def model():
    rec = system_record("Some Place", system_address=2 ** 60 + 1, body_count=3, last_seen="2026-12-01T00:00:00Z", bodies={
        1: body("Some Place 1", mapped=True, atmosphere="thin ammonia atmosphere", volcanism="", reserve_level="PristineResources",
                rings=[{"name": "Some Place 1 A Ring", "class": "Metalic"}, {"name": "Some Place 1 B Ring", "class": "Icy"}],
                organic={"Tussock": {"analyse": 1, "species": ["Tussock Ventusa"]}}),
        2: body("Some Place A", id=2, planet_class=None, star_type="M", distance_ls=0.0, biological_count=0, genera_present=[]),
        3: body("Some Place 1 A Ring", id=3, planet_class=None, mapped=True),
        4: body("Some Place A Belt Cluster 1", id=4, planet_class=None),
    }, surface_pois=[{"body": "Some Place 1", "label": "Impact Site", "lat": 1.0, "lon": 2.0}])
    m = fixture_model({"Some Place": rec, "Secret Spot": system_record("Secret Spot", bodies={1: body("Secret Spot 1")})})
    m["mining_hotspots"] = [{"system_address": 2 ** 60 + 1, "body": "Some Place 1 A Ring", "hotspots": [{"commodity": "Platinum", "count": 2}]},
                            {"system_address": 5, "body": "Secret Spot 1 A Ring", "hotspots": [{"commodity": "Painite", "count": 1}]}]
    m["credits"] = 987654321
    return m


class Site:
    """Stands in for the website: answers in turn and keeps what it was sent."""

    def __init__(self, *answers):
        self.answers, self.asked, self.urls = list(answers), [], []

    def __enter__(self):
        def answer(req, timeout=None):
            self.urls.append(req.full_url)
            self.asked.append(json.loads(req.data))
            said = self.answers.pop(0)
            if isinstance(said, Exception):
                raise said
            return io.BytesIO(said if isinstance(said, bytes) else json.dumps(said).encode())
        self.patch = mock.patch("urllib.request.urlopen", side_effect=answer)
        self.patch.start()
        return self

    def __exit__(self, *a):
        self.patch.stop()


def refusal(text, code=400):
    return urllib.error.HTTPError(lighthouse.SITE, code, "no", {}, io.BytesIO(json.dumps({"error": text}).encode()))


class TestLighthouse(unittest.TestCase):
    def setUp(self):
        net_gateway._cooldown_until.clear()
        net_gateway._audit.clear()
        p = mock.patch.dict(net_gateway._MIN_INTERVAL, {"lighthouse": 0})
        p.start()
        self.addCleanup(p.stop)

    def post(self, client, action, body=None, headers=OK):
        r = client.post(f"/api/lighthouse/{action}", json=body or {}, headers=headers)
        return r.status_code, r.get_json()

    def linked(self, client, *orders):
        with Site({"key": KEY, "commander": "Testcmdr"}, {"orders": list(orders)}):
            self.assertEqual(self.post(client, "connect", {"code": " HNT-2345-6789 "})[0], 200)
            self.assertEqual(self.post(client, "check")[0], 200)

    def test_a_key_lighthouse_dropped_asks_for_a_new_code(self):
        with isolated_app(model()) as (client, _):
            self.linked(client)
            with Site(refusal("Lighthouse is busy."), refusal(lighthouse.GONE + ". Connect it again.")):
                for connected in (True, False):
                    self.assertEqual(self.post(client, "check")[0], 400)
                    self.assertIs(client.get("/api/lighthouse").get_json()["connected"], connected)

    def test_a_test_address_never_touches_the_real_link(self):
        import os, subprocess, sys
        for url, name in (("http://127.0.0.1:9/api/hunter", "lighthouse-test.json"), ("https://example.com/", "lighthouse.json"), ("", "lighthouse.json")):
            out = subprocess.run([sys.executable, "-c", "import lighthouse; print(lighthouse.STORE.name)"], capture_output=True, text=True,
                                 cwd=os.path.dirname(lighthouse.__file__), env={**os.environ, "RAXXLA_LIGHTHOUSE_URL": url})
            self.assertEqual(out.stdout.strip(), name, out.stderr)

    def test_too_old_for_lighthouse(self):
        with isolated_app(model()) as (client, _), mock.patch.object(lighthouse, "too_old", False):
            self.linked(client)
            with Site(refusal("Too old.", 426), refusal("No."), refusal("Too old.", 426), {"orders": []}) as site:
                for old in (True, False, True, False):
                    self.post(client, "check")
                    self.assertIs(client.get("/api/lighthouse").get_json()["too_old"], old)
            self.assertEqual({a["app"] for a in site.asked}, {lighthouse.HUNTER})
            self.assertTrue(client.get("/api/lighthouse").get_json()["connected"])

    def test_connect_check_look_send(self):
        with isolated_app(model()) as (client, tmp):
            with Site({"key": KEY, "commander": "Testcmdr"}) as site:
                self.post(client, "connect", {"code": " HNT-2345-6789 "})
            self.assertEqual(site.urls, ["https://raxxla.app/api/hunter"])
            self.assertEqual({k: site.asked[0][k] for k in ("v", "app", "action", "code", "commander")},
                             {"v": 1, "app": lighthouse.HUNTER, "action": "connect", "code": "HNT-2345-6789", "commander": "TESTCMDR"})
            with Site({"orders": [ORDER]}) as site:
                self.post(client, "check")
            self.assertEqual(site.asked, [{"v": 1, "app": lighthouse.HUNTER, "action": "orders", "key": KEY, "commander": "TESTCMDR"}],
                             "checking says nothing about where you have been")
            with no_network() as sent:
                state = client.get("/api/lighthouse").get_json()
                shown = client.get("/api/lighthouse/survey/o-1").get_json()
            self.assertEqual(sent, [])
            self.assertNotIn(KEY, json.dumps(state))
            [o] = state["orders"]
            self.assertEqual((o["needs"], o["have"]), (["scan"], {"scan": [2, 3], "map": [1, 1], "life": [1, 2], "rings": [1, 2]}))
            with Site({"sent_at": "2026-12-27T10:00:00.5+00:00"}) as site:
                self.assertEqual(self.post(client, "send", {"order": "o-1"}), (200, {"ok": True}))
            sent = site.asked[0]["data"]
            self.assertEqual({**sent, "exported_at": 0}, {**shown, "exported_at": 0}, "what was shown is what goes")
            self.assertFalse(client.get("/api/lighthouse").get_json()["orders"][0]["newer"])
            # Being back there is not news, a new scan is.
            import app as app_mod
            rec = app_mod.data()["systems"]["Some Place"]
            rec["last_seen"] = "2027-01-01T00:00:00Z"
            self.assertFalse(client.get("/api/lighthouse").get_json()["orders"][0]["newer"])
            rec["bodies"][1]["mapped"] = False
            self.assertTrue(client.get("/api/lighthouse").get_json()["orders"][0]["newer"])

    def test_the_document(self):
        with isolated_app(model()):
            m = model()
            doc = lighthouse.survey("Some Place", m["systems"]["Some Place"], m["mining_hotspots"])
        self.assertEqual((doc["format"], doc["version"], doc["system"]["address"]), ("raxxla-hunter/system-survey", 1, str(2 ** 60 + 1)))
        star, planet = doc["bodies"]
        self.assertEqual((star["kind"], planet["kind"], planet["atmosphere"], planet["reserve"]), ("star", "planet", "Thin ammonia", "Pristine"))
        self.assertNotIn("volcanism", planet)
        self.assertEqual(planet["gravity_g"], 1.0)
        self.assertEqual(planet["life"][0]["status"], "sampled")
        self.assertEqual(planet["rings"], [
            {"name": "Some Place 1 A Ring", "type": "Metallic", "probed": True, "hotspots": [{"mineral": "Platinum", "count": 2}]},
            {"name": "Some Place 1 B Ring", "type": "Icy", "probed": False, "hotspots": []}])

    def test_people_stations_and_colony(self):
        """What the game said about the system, the stations you used, and the colony finder's rating."""
        import parser as journal_parser
        rec = {**journal_parser.blank_record("Some Place"), "bodies": model()["systems"]["Some Place"]["bodies"]}
        about = lighthouse.survey("Some Place", rec, [])["system"]
        self.assertEqual((about["population"], about["economy"], about["stations"]), (None, None, []), "nothing known yet")
        self.assertEqual(about["colony"]["warnings"][0], "no landables scanned")
        self.assertTrue(about["colony"]["score"] > 0 and about["colony"]["reasons"])
        journal_parser.note_system_state(rec, {"SystemEconomy": "$economy_None;", "SystemEconomy_Localised": "None", "SystemAllegiance": ""})
        about = lighthouse.survey("Some Place", rec, [])["system"]
        self.assertEqual((about["population"], about["economy"]), (0, None), "nobody lives there")
        journal_parser.note_system_state(rec, {"SystemEconomy": "x", "SystemEconomy_Localised": "Refinery", "SystemSecurity": "y",
                                               "SystemSecurity_Localised": "Low Security"})
        rec["population"] = 1200
        dock = {"MarketID": 7, "StationName": "Old Name", "StationType": "Outpost", "DistFromStarLS": 50.5, "timestamp": "2026-12-01T00:00:00Z",
                "StationEconomy_Localised": "Refinery", "LandingPads": {"Small": 1, "Medium": 1, "Large": 0}}
        for more in ({}, {"StationName": "Test Dock"}, {"MarketID": 8, "StationType": "FleetCarrier", "StationName": "SECRET-1"},
                     {"MarketID": 9, "StationType": "SpaceConstructionDepot"}, {"MarketID": 10, "StationName": "Near", "StationType": "New Kind", "DistFromStarLS": 1.0}):
            journal_parser.note_station(rec, {**dock, **more})
        doc = lighthouse.survey("Some Place", rec, [])
        self.assertEqual((doc["system"]["population"], doc["system"]["economy"], doc["system"]["security"]), (1200, "Refinery", "Low"))
        self.assertEqual([(s["name"], s["type"]) for s in doc["system"]["stations"]], [("Near", "New Kind"), ("Test Dock", "Outpost")])
        self.assertNotIn("2026-12-01", json.dumps(doc), "not when you were there")
        self.assertIsNone(lighthouse.survey("X", {**rec, "bodies": {}}, [])["system"]["colony"])

    def test_nothing_else_leaves(self):
        """Other systems, credits, private notes; and deposits or body notes unless ticked."""
        import body_notes
        import deposit_store
        import notes
        dep = [{"system": s, "body": f"{s} 1", "name": f"dep in {s}", "lat": 11.5, "lon": 22.5, "notes": "mine", "survey": {}}
               for s in ("Some Place", "Secret Spot")]
        with isolated_app(model()) as (client, _), mock.patch.object(deposit_store, "all_deposits", return_value=dep), \
                mock.patch.object(notes, "get", return_value={"text": "PRIVATE"}):
            body_notes.save("Some Place", "Some Place 1", "crystals here")
            self.linked(client, ORDER)
            for ticked in (False, True):
                with Site({"sent_at": "x"}) as site:
                    self.post(client, "send", {"order": "o-1", "notes": ticked, "deposits": ticked})
                text = json.dumps(site.asked[0])
                for never in ("Secret", "987654321", "PRIVATE", "Painite", "mine\""):
                    self.assertNotIn(never, text)
                for only_ticked in ("crystals here", "dep in Some Place", "11.5"):
                    self.assertEqual(only_ticked in text, ticked, only_ticked)

    def test_profile(self):
        """Career, ranks and ship go when you say so. Credits never do, and location only when ticked."""
        m = model()
        m["systems"]["Some Place"]["bodies"][1].update(was_discovered=False, was_mapped=False)
        m.update(current_system="Hidden Home", ranks={"Combat": 5, "Explore": 9, "CQC": 0},
                 ship={"type_name": "Mandalay", "name": "Ship", "ident": "S-1", "rebuy": 5},
                 carrier={"name": "CARRIER", "callsign": "ABC-123", "system": "Carrier Spot", "balance": 987654321},
                 statistics={"Exploration": {"Systems_Visited": 12, "Time_Played": 7300, "Exploration_Profits": 987654321},
                             "Bank_Account": {"Current_Wealth": 987654321}, "Mining": {"Quantity_Mined": 40}, "Combat": {"Bounties_Claimed": 0}})
        with isolated_app(m) as (c, _), Site({"key": KEY}, {"sent_at": "2026-12-28T00:00:00Z"}, {}) as site:
            c.post("/api/lighthouse/connect", json={"code": "x"}, headers=OK)
            shown = c.get("/api/lighthouse/profile").get_json()
            self.assertEqual(len(site.asked), 1, "looking sends nothing")
            self.assertEqual(c.post("/api/lighthouse/profile", json={}, headers=OK).status_code, 200)
            self.assertEqual(c.get("/api/lighthouse").get_json()["profile_at"], "2026-12-28T00:00:00Z")
            c.post("/api/lighthouse/profile", json={"location": True, "carrier_location": "yes"}, headers=OK)
            self.assertEqual(c.post("/api/lighthouse/profile", json={}).status_code, 403)
        first, second = site.asked[1], site.asked[2]
        self.assertEqual((first["action"], first["key"]), ("profile", KEY))
        for doc in (shown, first["data"], second["data"]):
            doc.pop("exported_at")
        self.assertEqual(first["data"], shown)
        self.assertEqual(shown, {
            "format": "raxxla-hunter/commander", "version": 1,
            "about": {"ship": "Mandalay", "ship_name": "Ship", "ship_ident": "S-1", "carrier_name": "CARRIER", "carrier_callsign": "ABC-123"},
            "ranks": {"combat": 5, "explore": 9, "cqc": 0}, "stats": {"systems": 12, "hours": 2, "tons_mined": 40, "first_discoveries": 1}})
        self.assertEqual(second["data"]["about"].get("system"), "Hidden Home")
        for secret in ("987654321", "Carrier Spot", "Secret Spot"):
            self.assertNotIn(secret, json.dumps(site.asked))

    def test_what_changed_since_the_profile_went(self):
        now = {"about": {"ship": "A", "carrier_name": "C", "system": "Here", "carrier_system": "There"}, "ranks": {"combat": 1}, "stats": {"jumps": 5}}
        hidden = {**now, "about": {"ship": "A", "carrier_name": "C"}}
        self.assertIsNone(lighthouse.profile_changes(None, now))
        self.assertEqual(lighthouse.profile_changes(hidden, now), [], "a place you did not show is not out of date")
        shown = {**now, "about": {**now["about"], "system": "Elsewhere", "ship": "B"}, "stats": {"jumps": 4}}
        self.assertEqual(lighthouse.profile_changes(shown, now), ["ship", "career", "location"])

    def test_it_remembers_what_you_ticked(self):
        """So that sending everything again neither adds nor removes your notes or your location."""
        self.assertEqual(lighthouse.profile_shown(None), {"location": False, "carrier_location": False})
        self.assertEqual(lighthouse.profile_shown({"about": {"system": "Here"}}), {"location": True, "carrier_location": False})
        link = {"key": KEY, "orders": [{"id": "a"}, {"id": "b"}], "jobs": [{"id": "j", "used": [], "progress": None}]}
        doc = {"bodies": []}
        with mock.patch.object(lighthouse, "_link", lambda: link), mock.patch.object(lighthouse, "_save", link.update), \
                mock.patch.object(lighthouse, "_ask", lambda *a, **k: {"orders": [{"id": "b", "for": "squad", "who": "S", "system": "B", "needs": ["scan"]}]}):
            lighthouse.send({"id": "a"}, "X", doc, {"notes": True, "deposits": False})
            lighthouse.send({"id": "b"}, "X", doc)
            lighthouse.send_bonds({"id": "j"}, "X", {"cash_ins": [], "war": {"seen_at": "then"}})
            self.assertEqual((link["extras"], link["war_sent"]), ({"a": {"notes": True, "deposits": False}, "b": {}}, {"j": "then"}))
            lighthouse.check("X")
            self.assertEqual((link["extras"], link["war_sent"]), ({"b": {}}, {}), "what is off the list is forgotten")

    def test_profile_of_an_empty_journal(self):
        doc = lighthouse.profile(fixture_model({}))
        self.assertEqual((doc["about"], doc["stats"]), ({}, {}))

    def test_bonds_for_a_job(self):
        """Only the cash-ins you ticked, for that job's faction, and the war there."""
        led = bond_ledger.Ledger()
        def jump(ts, system, *wars):
            led.feed({"event": "FSDJump", "timestamp": ts, "StarSystem": system, "Factions": [], "Conflicts": [
                {"WarType": "war", "Status": st, "Faction1": {"Name": a, "WonDays": x}, "Faction2": {"Name": b, "WonDays": y}} for a, x, b, y, st in wars]}, None, None)
        def cash(ts, system, *paid):
            led.feed({"event": "RedeemVoucher", "Type": "CombatBond", "timestamp": ts, "Factions": [{"Faction": f, "Amount": n} for f, n in paid]}, system, "Dock")
        cash("2026-12-01T00:00:00Z", "Warzone", ("Blue Side", 1111))                      # before the job
        jump("2026-12-10T10:00:00Z", "Warzone", ("Red Side", 1, "Blue Side", 2, "active"))
        led.feed({"event": "FactionKillBond", "AwardingFaction": "Blue Side", "Reward": 5}, None, None)
        cash("2026-12-10T11:00:00Z", "Warzone", ("Blue Side", 2000), ("Hidden Friends", 987654321))
        cash("2026-12-10T12:00:00Z", "Far Away", ("Blue Side", 3000))
        cash("2026-12-10T13:00:00Z", "Warzone", ("Blue Side", 4000))
        led.feed({"event": "FactionKillBond", "AwardingFaction": "Blue Side", "Reward": 70}, None, None)
        jobs = [{"id": "j-1", "ref": "JOB-1", "title": "Win", "system": "WARZONE", "side": "blue side", "target": "Red Side", "posted_at": "2026-12-10T09:00:00.5+00:00",
                 "closed_at": None, "rate": 5, "used": ["2026-12-10T13:00:00Z"], "progress": {"mine": 4000, "approved": 1000, "all": 9000, "goal": 0}}, {"id": "broken"}, "x"]
        with isolated_app({**model(), "bond_ledger": led}) as (client, _):
            with Site({"key": KEY}, {"orders": [], "jobs": jobs}) as site:
                self.post(client, "connect", {"code": "x"})
                self.post(client, "check")
            self.assertEqual(set(site.asked[1]), {"v", "app", "action", "key", "commander"}, "checking says nothing about your bonds")
            with no_network() as sent:
                [job] = client.get("/api/lighthouse").get_json()["jobs"]
                shown = client.get("/api/lighthouse/bonds/j-1?at=2026-12-10T11:00:00Z&at=2026-12-10T13:00:00Z&at=2026-12-01T00:00:00Z").get_json()
            self.assertEqual(sent, [])
            self.assertEqual([(c["amount"], c["here"], c["used"]) for c in job["cash_ins"]], [(4000, True, True), (3000, False, False), (2000, True, False)])
            self.assertEqual(job["pending"], {"faction": "Blue Side", "bonds": 1, "on_foot": 0, "amount": 70, "ship_amount": 70})
            with Site({"sent_at": "2026-12-10T14:00:00Z"}) as site:
                self.assertEqual(self.post(client, "bonds", {"job": "j-1", "cash_ins": ["2026-12-10T11:00:00Z", 5]})[0], 200)
            self.assertEqual((site.asked[0]["action"], site.asked[0]["job"]), ("bonds", "j-1"))
            self.assertEqual({**site.asked[0]["data"], "exported_at": 0}, {**shown, "exported_at": 0}, "what was shown is what goes")
            war = {"type": "war", "status": "active", "against": "Red Side", "ours": 2, "theirs": 1, "seen_at": "2026-12-10T10:00:00Z", "final": False}
            self.assertEqual({**shown, "exported_at": 0}, {
                "format": "raxxla-hunter/bonds", "version": 1, "exported_at": 0, "faction": "blue side", "war": war,
                "cash_ins": [{"at": "2026-12-10T11:00:00Z", "amount": 2000, "system": "Warzone", "station": "Dock", "bonds": 1, "on_foot": 0, "ship": 2000, "war": war}]})
            for never in ("Hidden Friends", "987654321", "Far Away"):
                self.assertNotIn(never, json.dumps(site.asked))
            [job] = client.get("/api/lighthouse").get_json()["jobs"]
            self.assertEqual(job["progress"], {"mine": 6000, "approved": 1000, "all": 11000, "goal": None}, "it counts at once")
            self.assertEqual([c["used"] for c in job["cash_ins"]], [True, False, True], "and is not sent twice")
            with no_network() as sent:
                for asked, code in (({"job": "nope"}, 400), ({}, 400)):
                    self.assertEqual(self.post(client, "bonds", asked)[0], code)
                self.assertEqual(self.post(client, "bonds", {"job": "j-1"}, headers={})[0], 403)
                led.wars.clear()
                self.assertEqual(self.post(client, "bonds", {"job": "j-1", "cash_ins": "2026-12-10T11:00:00Z"})[0], 400)
            self.assertEqual(sent, [])

    def test_bonds_from_before_the_job_count_for_the_same_war(self):
        led = bond_ledger.Ledger()
        def see(ts, *wars, system="Warzone"):
            led.feed({"event": "FSDJump", "timestamp": ts, "StarSystem": system, "Factions": [], "Conflicts": [
                {"WarType": "war", "Status": st, "Faction1": {"Name": a, "WonDays": x}, "Faction2": {"Name": "Blue Side", "WonDays": y}} for a, x, y, st in wars]}, None, None)
        def cash(ts, system="Warzone"):
            led.feed({"event": "RedeemVoucher", "Type": "CombatBond", "timestamp": ts, "Factions": [{"Faction": "Blue Side", "Amount": 100}]}, system, "Dock")
        see("2026-12-05T10:00:00Z", ("Red Side", 1, 3, "active"))
        cash("2026-12-05T11:00:00Z")                                  # the war before this one
        see("2026-12-06T10:00:00Z")
        cash("2026-12-06T11:00:00Z")                                  # between the two
        see("2026-12-08T10:00:00Z", ("Red Side", 0, 0, "active"))
        cash("2026-12-08T11:00:00Z")
        cash("2026-12-08T12:00:00Z", "Elsewhere")
        see("2026-12-09T10:00:00Z", ("Red Side", 0, 1, "active"))
        cash("2026-12-09T11:00:00Z")
        job = {"id": "j", "system": "warzone", "side": "blue side", "target": "RED side", "posted_at": "2026-12-10T09:00:00.5+00:00",
               "war_from": "2026-12-03T09:00:00.5+00:00", "closed_at": None, "used": [], "rates": {"any": 2}, "station": ""}
        times = lambda **more: [c["at"] for c in lighthouse.job_bonds({**job, **more}, led)["cash_ins"]]
        self.assertEqual(times(), ["2026-12-09T11:00:00Z", "2026-12-08T11:00:00Z"])
        self.assertEqual(times(war_from=None), [], "a site that does not say how far back")
        self.assertEqual(times(war_from="2026-12-09T00:00:00+00:00"), ["2026-12-09T11:00:00Z"])
        self.assertEqual(times(target="Green Side"), [])
        self.assertEqual(len(times(target="")), 2)
        self.assertEqual(lighthouse.job_bonds(job, led)["war"]["ours"], 1)
        self.assertNotIn("began", lighthouse.bonds(job, led, times())["cash_ins"][0]["war"], "the site gets the war as before")
        see("2026-12-09T20:00:00Z", ("Red Side", 0, 4, ""))           # over before the job was posted
        self.assertEqual((times(), lighthouse.job_bonds(job, led)["war"]), ([], None))

    def test_what_a_job_pays_for(self):
        raw = {"id": "j", "system": "S", "side": "Blue Side", "posted_at": "2026-12-10T09:00:00Z"}
        rates = lambda **more: lighthouse._job({**raw, **more})["rates"]
        self.assertEqual([rates(), rates(rate=5), rates(rate=None, rates={"ship": 2, "foot": "x", "party": 9})], [{}, {"any": 5}, {"ship": 2}])
        c = {"amount": 100, "station": "Test  dock", "ship": 60}
        counts = lambda rates, at="", **more: lighthouse._counts({"rates": rates, "station": at}, {**c, **more})
        self.assertEqual(counts({"any": 2}), (100, None))
        self.assertEqual(counts({"any": 2}, ship=None), (100, None))
        self.assertEqual([counts({"ship": 2}), counts({"foot": 2}), counts({"ship": 2, "foot": 3})], [(60, None), (40, None), (100, None)])
        self.assertEqual([counts({"ship": 2}, ship=0), counts({"foot": 2}, ship=100)], [(0, "kind")] * 2)
        self.assertEqual(counts({"ship": 2}, ship=None), (0, "unknown"))
        self.assertEqual([counts({"any": 2}, "TEST DOCK"), counts({"any": 2}, "Other"), counts({"any": 2}, "Other", station=None)], [(100, None), (0, "station"), (0, "station")])

    def test_progress_from_the_site(self):
        read = lambda p: lighthouse._progress({"progress": p})
        good = {"mine": 1, "approved": 0, "all": 5}
        self.assertEqual([read({**good, "goal": 9, "x": 1}), read(good)], [{**good, "goal": 9}, {**good, "goal": None}])
        self.assertEqual([read(p) for p in (None, "x", {}, {**good, "all": "5"})], [None] * 4)

    def test_what_does_not_count_is_not_sent(self):
        led = bond_ledger.Ledger()
        for on_foot, at in ((True, "2026-12-10T11:00:00Z"), (False, "2026-12-10T12:00:00Z")):
            led.feed({"event": "Disembark" if on_foot else "Embark"}, None, None)
            led.feed({"event": "FactionKillBond", "AwardingFaction": "Blue Side", "Reward": 5}, None, None)
            led.feed({"event": "RedeemVoucher", "Type": "CombatBond", "timestamp": at, "Factions": [{"Faction": "Blue Side", "Amount": 100}]}, "S", "Dock")
        job = lighthouse._job({"id": "j", "system": "S", "side": "Blue Side", "posted_at": "2026-12-10T09:00:00Z", "rates": {"ship": 2}, "station": "Dock"})
        self.assertEqual([(c["counts"], c["why"]) for c in lighthouse.job_bonds(job, led)["cash_ins"]], [(100, None), (0, "kind")])
        sent = lighthouse.bonds(job, led, ["2026-12-10T11:00:00Z", "2026-12-10T12:00:00Z"])["cash_ins"]
        self.assertEqual([(c["at"], c["ship"]) for c in sent], [("2026-12-10T12:00:00Z", 100)])

    def flown(self):
        m, w = model(), faction_watch.Watch()
        for system, hours, sides in (("Alpha", 1, ["Test Union", "Rivals"]), ("Beta", 5, ["Test Union"]), ("Gone", 2, ["Rivals"]),
                                     ("Private", 1, ["Rivals"]), ("Ancient", 24 * 70, ["Test Union"])):
            at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - hours * 3600))
            w.feed({"event": "FSDJump", "timestamp": at, "StarSystem": system,
                    "Factions": [{"Name": n, "Influence": 0.5, "SquadronFaction": n == "Test Union"} for n in sides]})
        m["faction_watch"] = w
        return m

    def follow(self, client, seen=None, **more):
        with Site({"orders": [], "faction": {"squad": "Wing", "name": "test union", "power": "", "seen": seen or {}, **more}}):
            self.assertEqual(self.post(client, "check")[0], 200)

    def test_the_squads_faction(self):
        with isolated_app(self.flown()) as (client, _):
            self.linked(client)
            state = client.get("/api/lighthouse").get_json()
            self.assertEqual((state["faction"], state["squadron_faction"]), (None, "Test Union"))
            with no_network() as sent:
                self.assertEqual(self.post(client, "faction")[0], 400)
                self.assertEqual(self.post(client, "auto", {"on": True})[0], 400)
                self.assertEqual(client.get("/api/lighthouse/faction").status_code, 400)
            self.assertEqual(sent, [])
            self.follow(client, {"GONE": "2026-01-01T00:00:00Z", "Beta": "2999-01-01T00:00:00Z"})
            shown = client.get("/api/lighthouse/faction").get_json()
            self.assertEqual([s["system"] for s in shown["systems"]], ["Alpha", "Gone"], "not older news, not where the faction never was")
            self.assertEqual(client.get("/api/lighthouse").get_json()["faction"]["auto"], False)
            with Site({"sent_at": "now"}) as site:
                self.assertEqual(self.post(client, "faction")[0], 200)
            self.assertEqual({k: site.asked[0][k] for k in ("action", "key", "commander")}, {"action": "faction", "key": KEY, "commander": "TESTCMDR"})
            self.assertEqual({**site.asked[0]["data"], "exported_at": 0}, {**shown, "exported_at": 0}, "what was shown is what goes")
            self.assertNotIn("Private", json.dumps(site.asked))
            self.assertEqual(client.get("/api/lighthouse").get_json()["faction"]["news"], [])
            self.assertEqual(self.post(client, "faction")[0], 400, "nothing new to send")

    def test_sending_by_itself(self):
        m = self.flown()
        auto = lighthouse.Auto()
        turn = lambda: auto.turn("TESTCMDR", m["faction_watch"])
        with isolated_app(m) as (client, _):
            self.linked(client)
            self.follow(client)
            with no_network() as sent:
                turn()
            self.assertEqual(sent, [], "off until you switch it on")
            self.assertEqual(self.post(client, "auto", {"on": True})[0], 200)
            with Site({"sent_at": "now"}) as site:
                turn()
                turn()
            self.assertEqual(len(site.asked), 1, "once, then quiet until there is news")
            # Refused: it asks what changed. Another squad has to ask again.
            self.follow(client)
            with Site(refusal("no"), {"orders": [], "faction": {"squad": "Other", "name": "Test Union", "seen": {}}}) as site:
                turn()
                turn()
            self.assertEqual([a["action"] for a in site.asked], ["faction", "orders"])
            self.assertFalse(lighthouse.load()["auto"])
            # Offline: it says so and leaves it for a while.
            self.assertEqual(self.post(client, "auto", {"on": True})[0], 200)
            with Site(OSError("x"), OSError("x")) as site:
                turn()
                turn()
            self.assertEqual(len(site.asked), 2)
            self.assertIn("Could not reach", auto.problem)
            self.assertEqual(self.post(client, "auto", {"on": False})[0], 200)
            auto.rest_until = 0
            with no_network() as sent:
                turn()
            self.assertEqual(sent, [])

    LIST = {"squad": "Wing", "list": [{"name": "Some Pirate", "mark": "wanted", "reason": "Pirate", "sent": None}, {"name": "Old Friend", "mark": "ally", "reason": "", "sent": None},
                                      {"name": "Never Met", "mark": "track", "reason": "", "sent": None}, {"name": "Odd", "mark": "purple"}, "x"]}

    def met(self, running=True):
        """A book as the parser keeps it, with three people in it."""
        m, book = model(), contacts.Tracker()
        self.now = lambda hours: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - hours * 3600))
        targeted = lambda who, hours, **more: {"event": "ShipTargeted", "timestamp": self.now(hours), "PilotName": f"$cmdr_decorate:#name={who};", "Ship_Localised": "Python", "LegalStatus": "Wanted", **more}
        for ev, system in [(targeted("Some Pirate", 24 * 40), "Long Ago"), (targeted("Old Friend", 5), "Home"), (targeted("Stranger", 4), "Private"),
                           ({"event": "ReceiveText", "timestamp": self.now(3), "From": "Some Pirate", "Channel": "starsystem", "Message": "secret words"}, "Alpha"),
                           (targeted("Some Pirate", 2.5, Bounty=900, SquadronID="EVIL"), "Alpha"),
                           ({"event": "Interdicted", "timestamp": self.now(1), "IsPlayer": True, "Interdictor": "Some Pirate", "Submitted": False}, "Beta"),
                           ({"event": "Friends", "timestamp": self.now(0.5), "Name": "Some Pirate", "Status": "Online"}, "Beta")]:
            book.feed(ev, system)
        if not running:
            book.feed({"event": "Shutdown", "timestamp": self.now(0.4)}, "Beta")
        m["contacts"] = book.result()
        return m

    def listed(self, client, answer=None):
        with Site({"orders": [], "contacts": answer or self.LIST}):
            self.assertEqual(self.post(client, "check")[0], 200)

    def told(self, *sent):
        return {**self.LIST, "list": [{**self.LIST["list"][0], "sent": sent[0] if sent else None}, *self.LIST["list"][1:3]]}

    NOBODY = {"squad": "Test Wing", "list": []}

    def watched(self, *visits):
        """A model whose journals hold these visits, and what the squad asks for."""
        m = model()
        watch = m["faction_watch"] = faction_watch.Watch()
        for system, days, factions in visits:
            watch.feed({"event": "FSDJump", "StarSystem": system, "timestamp": self.ago(days), "Factions": [{"Name": n, "Influence": 0.5} for n in factions]})
        m["systems"]["Some Place"]["star_pos"] = [1.0, 2.0, 3.0]
        m["current_system"] = "Some Place"
        return m

    @staticmethod
    def ago(days):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - days * 86400))

    def test_visits_to_the_squads_systems(self):
        with isolated_app(self.watched(("Some Place", 2, ["Blue"]), ("Secret Spot", 1, ["Blue"]))) as (client, _):
            state = lambda: client.get("/api/lighthouse").get_json()
            self.linked(client, ORDER)
            self.assertEqual(state()["visits"]["news"], [], "a Lighthouse that watches nothing is told nothing")
            for seen, n in ((self.ago(1), 0), (self.ago(3), 1), (None, 1)):
                with Site({"orders": [{**ORDER, "seen_at": seen}]}):
                    self.post(client, "check")
                self.assertEqual(len(state()["visits"]["news"]), n, seen)
            with Site({"sent_at": "now"}) as site:
                self.assertEqual(self.post(client, "visits")[0], 200)
            sent = site.asked[0]
            self.assertEqual((sent["action"], sent["data"]["format"], [s["system"] for s in sent["data"]["systems"]]), ("visits", "raxxla-hunter/visits", ["Some Place"]))
            self.assertEqual(sent["data"]["systems"][0]["position"], [1.0, 2.0, 3.0])
            self.assertNotIn("Secret", json.dumps(sent))
            self.assertEqual(state()["visits"]["news"], [])
            self.assertEqual(self.post(client, "visits")[0], 400)

    def test_old_visits_stay_here(self):
        with isolated_app(self.watched(("Some Place", 70, ["Blue"]))) as (client, _):
            self.linked(client, {**ORDER, "seen_at": None})
            self.assertEqual(client.get("/api/lighthouse").get_json()["visits"]["news"], [])

    def test_keeping_the_squads_systems_updated(self):
        import app
        keeper = lighthouse.Keeper()
        d = self.watched(("Some Place", 1, []))
        order = {**ORDER, "seen_at": None}
        listed = {"orders": [order], "contacts": self.NOBODY}

        def turn():
            keeper.rest_until = 0
            keeper.turn("TESTCMDR", None, d, lambda link: [o for o in app._lighthouse_orders(d, link) if o["have"] and (o["newer"] or not o["sent_at"])],
                        lambda o: app._lighthouse_send(d, o, "TESTCMDR", o["extras"]))
        with isolated_app(d) as (client, _):
            self.linked(client, order)
            self.assertEqual(self.post(client, "keep", {"on": True})[0], 400, "not in a squad")
            with Site(listed):
                self.post(client, "check")
            with Site() as site:
                turn()
            self.assertEqual(site.asked, [], "off to begin with")
            self.post(client, "keep", {"on": True})
            with Site({"sent_at": "t"}, {"sent_at": "2026-12-30T00:00:00Z"}) as site:
                turn()
                turn()
            self.assertEqual([a["action"] for a in site.asked], ["visits", "send"], "each once")
            self.assertNotIn("Secret", json.dumps(site.asked))
            # You learn more: it waits its 10 minutes, then goes.
            d["systems"]["Some Place"]["bodies"][1]["mapped"] = False
            with Site({"sent_at": "2026-12-30T00:20:00Z"}) as site:
                turn()
                self.assertEqual(site.asked, [])
                keeper.sent_at["o-1"] -= lighthouse.KEEP_SAME
                turn()
            self.assertEqual([a["action"] for a in site.asked], ["send"])
            # Ignored since: refused, so it asks for the list and finds nothing to do.
            d["systems"]["Some Place"]["bodies"][1]["mapped"] = True
            keeper.sent_at.clear()
            with Site(refusal("Nobody is asking for that system now."), {"orders": [], "contacts": self.NOBODY}) as site:
                turn()
            self.assertEqual(([a["action"] for a in site.asked], keeper.problem), (["send", "orders"], None))
            # Another squad has to be told yes again.
            with Site({"orders": [], "contacts": {"squad": "Other Wing", "list": []}}):
                self.post(client, "check")
            self.assertFalse(client.get("/api/lighthouse").get_json()["visits"]["on"])

    def test_a_contract_system_never_goes_by_itself(self):
        keeper, d = lighthouse.Keeper(), self.watched()
        with isolated_app(d) as (client, _):
            with Site({"key": KEY}, {"orders": [{**ORDER, "in_contract": True}], "contacts": self.NOBODY}):
                self.post(client, "connect", {"code": "x"})
                self.post(client, "check")
            self.post(client, "keep", {"on": True})
            keeper.turn("TESTCMDR", None, d, lambda link: link["orders"], lambda o: self.fail("sent"))

    def test_where_you_are(self):
        d, placer = self.watched(), lighthouse.Placer()
        with isolated_app(d) as (client, _):
            self.linked(client)
            here = {"system": "Some Place", "position": [1.0, 2.0, 3.0]}
            with Site() as site:
                placer.turn("TESTCMDR", here)
            self.assertEqual(site.asked, [], "off to begin with")
            with Site({}) as site:
                self.post(client, "place", {"on": True})
                placer.turn("TESTCMDR", here)
            self.assertEqual([(a["action"], a["data"]) for a in site.asked], [("place", here)], "once for each system")
            with Site({}) as site:
                placer.turn("TESTCMDR", {**here, "system": "Next"})
                placer.turn("TESTCMDR", {**here, "system": "Third"})
            self.assertEqual([a["data"]["system"] for a in site.asked], ["Next"], "not more than once a minute")
            with Site({}) as site:
                self.post(client, "place", {"on": False})
            self.assertEqual((site.asked[0]["action"], site.asked[0]["data"]), ("place", None))
            self.assertFalse(client.get("/api/lighthouse").get_json()["place"]["on"])

    def test_landings_go_without_when_and_not_beside_a_deposit_kept_back(self):
        m = self.watched()
        m["systems"]["Some Place"]["bodies"][1]["radius"] = 1_000_000.0
        spot = lambda lat, at: {"body_id": 1, "lat": lat, "lon": 5.0, "at": at, "raw": None, "label": None, "bio": []}
        m["landings"] = {"Some Place": [spot(10.0, "2026-12-05T01:02:03Z"), spot(40.0, "2026-12-06T01:02:03Z")]}
        saved = [{"uid": "u", "system": "Some Place", "body": "Some Place 1", "name": "Ridge", "lat": 10.01, "lon": 5.0, "verdict": "good", "survey": None}]
        with isolated_app(m) as (client, _), mock.patch("deposit_store.all_deposits", return_value=saved):
            self.linked(client, ORDER)
            pins = lambda ticked: client.get(f"/api/lighthouse/survey/o-1?deposits={ticked}").get_json()["pins"]
            self.assertEqual([p["lat"] for p in pins(0)], [40.0])
            self.assertEqual(sorted(p["lat"] for p in pins(1)), [10.0, 40.0])
            self.assertNotIn("2026-12-0", json.dumps(pins(1)))
            # Ticking the deposits is not news, but another one is.
            with Site({"sent_at": "2026-12-30T00:00:00Z"}):
                self.post(client, "send", {"order": "o-1", "deposits": True})
            newer = lambda: client.get("/api/lighthouse").get_json()["orders"][0]["newer"]
            self.assertFalse(newer())
            saved.append({**saved[0], "uid": "v", "name": "Second"})
            self.assertTrue(newer())
            # Someone who never ticked them hears nothing about it.
            with Site({"sent_at": "2026-12-30T00:00:00Z"}):
                self.post(client, "send", {"order": "o-1"})
            saved.append({**saved[0], "uid": "w", "name": "Third"})
            self.assertFalse(newer())

    def test_a_deposit_goes_with_its_outline_but_not_with_your_notes(self):
        import system_export
        shape = {"anchor": [10.0, 5.0], "outline": [[0, 0], [50, 0], [50, 50]], "holes": [], "longest_m": 70.7, "area_m2": 1250.0,
                 "check": {"state": "ok"}, "layout": {"spacing_m": 80.0, "margin_m": 20, "certain": True, "spots": [[1, 1]], "at": [[10.00001, 5.00001]]}}
        dep = {"uid": "u", "system": "Some Place", "body": "Some Place 1", "name": "Ridge", "location_no": 7, "lat": 10.0, "lon": 5.0, "verdict": "good",
               "notes": "PRIVATE", "survey": {"mineral": "Gold", "amount": "high", "surveyed_on": "2026-12-05"}, "shape": shape}
        out = system_export.for_squad(dep)
        self.assertEqual((out["body"], out["mineral"], out["span_m"], out["rigs"], out["location_no"]), ("Some Place 1", "Gold", 70.7, [[10.00001, 5.00001]], 7))
        self.assertEqual(out["outline"]["points"], shape["outline"])
        self.assertEqual(out["fit"], {"spacing_m": 80.0, "margin_m": 20, "certain": True})
        for never in ("PRIVATE", "2026-12-05", "good", "uid", "high", "tons"):
            self.assertNotIn(never, json.dumps(out))

    def test_the_squads_contacts(self):
        with isolated_app(self.met()) as (client, _):
            self.linked(client)
            self.assertIsNone(client.get("/api/lighthouse").get_json()["contacts"], "a Lighthouse without such a list")
            with no_network() as sent:
                for action, body in (("sightings", {}), ("spot", {"on": True})):
                    self.assertEqual(self.post(client, action, body)[0], 400)
            self.assertEqual(sent, [])
            self.listed(client)
            c = client.get("/api/lighthouse").get_json()["contacts"]
            self.assertEqual((c["on"], c["news"], [(x["name"], (x["met"] or {}).get("system")) for x in c["list"]]),
                             (False, 2, [("Some Pirate", "Beta"), ("Old Friend", "Home"), ("Never Met", None)]))
            shown = client.get("/api/lighthouse/sightings").get_json()
            self.assertEqual([(x["name"], x["system"], x["how"], x["ship"], x["squadron"], x["legal"], x["bounty"]) for x in shown["sightings"]],
                             [("Some Pirate", "Alpha", "scan", "Python", "EVIL", "Wanted", 900), ("Some Pirate", "Beta", "fight", None, None, None, None)])
            with Site({"sent_at": "now", "contacts": self.told(shown["sightings"][-1]["seen_at"])}) as site:
                self.assertEqual(self.post(client, "sightings")[0], 200)
            self.assertEqual({**site.asked[0]["data"], "exported_at": 0}, {**shown, "exported_at": 0}, "what was shown is what goes")
            self.assertEqual((site.asked[0]["action"], site.asked[0]["data"]["squad"]), ("contacts", "Wing"))
            for word in ("secret", "Friend", "Stranger", "Private", "Home", "Long Ago", "Online"):
                self.assertNotIn(word, json.dumps(site.asked))
            self.assertEqual(client.get("/api/lighthouse").get_json()["contacts"]["news"], 0)
            self.assertEqual(self.post(client, "sightings")[0], 400, "nothing new to tell")

    def test_a_place_logged_by_hand(self):
        """The friends panel shows a friend's system, the journal only that they came online."""
        place = lambda client: next(r for r in client.get("/api/contacts?scope=all").get_json()["rows"] if r["key"] == "some pirate")
        with isolated_app(self.met()) as (client, _):
            self.assertEqual(place(client)["last_system"], "Beta")
            contact_store.log_location("Some Pirate", "Gamma", self.now(0.8))
            row = place(client)
            self.assertEqual((row["last_system"], row["last_system_at"]), ("Gamma", self.now(0.8)), "they came online after that, but that has no place")
            self.assertGreater(row["last_seen"], row["last_system_at"])
            contact_store.log_location("Stranger", "Nowhere", self.now(0.1))
            self.linked(client)
            self.listed(client)
            c = client.get("/api/lighthouse").get_json()["contacts"]
            self.assertEqual((c["news"], c["list"][0]["met"]["system"]), (3, "Gamma"))
            shown = client.get("/api/lighthouse/sightings").get_json()["sightings"]
            self.assertEqual([(x["system"], x["how"]) for x in shown], [("Alpha", "scan"), ("Beta", "fight"), ("Gamma", "logged")])
            with Site({"sent_at": "now", "contacts": self.told(shown[-1]["seen_at"])}) as site:
                self.assertEqual(self.post(client, "sightings")[0], 200)
            self.assertEqual(site.asked[0]["data"]["sightings"], shown)
            self.assertNotIn("Nowhere", json.dumps(site.asked))

    def test_watching_for_contacts(self):
        m, spotter = self.met(), lighthouse.Spotter()
        turn = lambda: spotter.turn("TESTCMDR", m["contacts"])
        with isolated_app(m) as (client, _):
            self.linked(client)
            self.listed(client)
            with no_network() as sent:
                turn()
            self.assertEqual(sent, [], "off until you switch it on")
            self.assertEqual(self.post(client, "spot", {"on": True})[0], 200)
            with Site({"sent_at": "now", "contacts": self.told(self.now(0.9))}, {"contacts": self.told(self.now(0.9))}) as site:
                turn()
                turn()
                spotter.next_report = 0
                turn()
                self.assertEqual(len(site.asked), 1, "not again until there is news or time has passed")
                spotter.next_look = 0
                turn()
            self.assertEqual([("data" in a) for a in site.asked], [True, False], "a look at the list tells nothing")
            # Not while you are out of the game.
            spotter.again()
            with no_network() as sent:
                spotter.turn("TESTCMDR", self.met(running=False)["contacts"])
            self.assertEqual(sent, [])
            # Another squad has to ask again.
            with Site(refusal("no"), {"orders": [], "contacts": {"squad": "Other", "list": self.LIST["list"]}}) as site:
                turn()
                spotter.again()
                turn()
            self.assertEqual([a["action"] for a in site.asked], ["contacts", "orders"])
            self.assertFalse(lighthouse.load()["spot"])
            # Offline: it says so and leaves it for a while.
            self.assertEqual(self.post(client, "spot", {"on": True})[0], 200)
            spotter.again()
            with Site(OSError("x"), OSError("x")) as site:
                turn()
                turn()
            self.assertEqual(len(site.asked), 2)
            self.assertIn("Could not reach", spotter.problem)

    def test_pushes(self):
        push = {"id": "p-1", "system": "Test System", "title": "Win the war", "note": "Go", "started_by": "CMDR Test", "ends_on": "2026-12-31",
                "pilots": 1, "joined": False, "posts": 2}
        shown = lambda: client.get("/api/lighthouse").get_json()["pushes"]
        with isolated_app(model()) as (client, _):
            self.linked(client, ORDER)
            self.assertEqual(shown(), [], "an older Lighthouse has none")
            with Site({"orders": [], "pushes": [{**push, "new": 1}, {"id": "p-2"}, "?", {**push, "id": "p-3", "pilots": "many", "ends_on": None}]}):
                self.post(client, "check")
            self.assertEqual(shown(), [push, {**push, "id": "p-3", "pilots": 0, "ends_on": None}])
            with Site({"joined": True}, {"joined": True}, {"joined": False}) as site:
                for on in (True, True, False):
                    self.assertEqual(self.post(client, "join", {"push": "p-1", "in": on})[0], 200)
                    self.assertEqual([(p["joined"], p["pilots"]) for p in shown()][0], (on, 1 + on))
            self.assertEqual(site.asked[0], {"v": 1, "app": lighthouse.HUNTER, "action": "join", "key": KEY, "commander": "TESTCMDR", "push": "p-1", "in": True})
            with Site(refusal("That push has ended.")):
                self.assertEqual(self.post(client, "join", {"push": "p-1", "in": True}), (400, {"error": "That push has ended."}))
            self.assertFalse(shown()[0]["joined"])
            with no_network() as sent:
                self.assertEqual(self.post(client, "join", {"push": "gone", "in": True})[0], 400)
                self.assertEqual(self.post(client, "join", {"push": "p-1", "in": True}, {})[0], 403)
            self.assertEqual(sent, [])

    def test_merits_for_a_push(self):
        import powerplay
        ago = lambda hours: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - hours * 3600))
        t = powerplay.Tracker()
        for ev, system in (({"event": "Powerplay", "timestamp": ago(50), "Power": "A Power", "Merits": 777000, "TimePledged": 86400}, "Alpha"),
                           ({"event": "PowerplayMerits", "timestamp": ago(20), "Power": "A Power", "MeritsGained": 5, "TotalMerits": 777005}, "Alpha"),
                           ({"event": "FSDJump", "timestamp": ago(3), "StarSystem": "Alpha", "PowerplayState": "Unoccupied", "PowerplayStateReinforcement": 4,
                             "PowerplayConflictProgress": [{"Power": "A Power", "ConflictProgress": 0.25}, {"Power": "Z Power", "ConflictProgress": 0.5}]}, None),
                           ({"event": "PowerplayMerits", "timestamp": ago(2), "Power": "A Power", "MeritsGained": 60, "TotalMerits": 777065}, "Alpha"),
                           ({"event": "PowerplayMerits", "timestamp": ago(1), "Power": "A Power", "MeritsGained": 900, "TotalMerits": 777965}, "Elsewhere")):
            t.feed(ev, system)
        goal = {"power": "a power", "target": 1000, "total": 40, "mine": None, "seen_at": None, "joined_at": None}
        push = {"id": "p-1", "system": "ALPHA", "title": "Take it for a power", "note": "", "started_by": "CMDR Test", "ends_on": None, "pilots": 1, "joined": False, "posts": 0}
        m = model()
        m["powerplay"] = t
        with isolated_app(m) as (client, _):
            self.linked(client)
            shown = lambda: client.get("/api/lighthouse").get_json()["pushes"][0]
            with Site({"orders": [], "pushes": [{**push, "merits": goal}, {**push, "id": "p-2", "merits": {"power": 3}}]}):
                self.post(client, "check")
            self.assertEqual(client.get("/api/lighthouse").get_json()["pushes"], [{**push, "merits": goal}, {**push, "id": "p-2"}], "not in, so nothing is counted")
            with no_network() as sent:
                self.assertEqual(self.post(client, "merits", {"push": "p-1"}), (400, {"error": "Say you are in first."}))
                self.assertEqual(self.post(client, "merits", {"push": "p-2"}), (400, {"error": "That push is not about merits."}))
                self.assertEqual(self.post(client, "merits", {"push": "gone"})[0], 400)
                self.assertEqual(self.post(client, "merits", {"push": "p-1"}, {})[0], 403)
            self.assertEqual(sent, [])
            inside = {**goal, "joined_at": ago(10)}
            with Site({"joined": True, "merits": inside}):
                self.post(client, "join", {"push": "p-1", "in": True})
            self.assertEqual(shown()["ready"], {"merits": 60, "power": "A Power", "more": True, "look": True})
            doc = client.get("/api/lighthouse/merits/p-1").get_json()
            self.assertEqual({k: v for k, v in doc.items() if k != "exported_at"}, {
                "format": "raxxla-hunter/merits", "version": 1, "system": "ALPHA", "since": inside["joined_at"], "merits": 60, "power": "A Power",
                "seen": {"seen_at": t.systems["Alpha"]["seen_at"], "power": None, "state": "Unoccupied", "progress": 0.25, "reinforced": 4, "undermined": None}})
            for private in ("777", "Elsewhere", "900", "Z Power"):
                self.assertNotIn(private, json.dumps(doc))
            after = {**inside, "total": 100, "mine": 60, "seen_at": t.systems["Alpha"]["seen_at"]}
            with Site({"sent_at": ago(0), "merits": after}) as site:
                self.assertEqual(self.post(client, "merits", {"push": "p-1"})[0], 200)
            asked = site.asked[0]
            self.assertEqual((asked["action"], asked["push"], asked["data"]["merits"], asked["data"]["seen"]), ("merits", "p-1", 60, doc["seen"]))
            self.assertEqual((shown()["merits"], shown()["ready"]), (after, {"merits": 60, "power": "A Power", "more": False, "look": False}))
            with Site(refusal("That push has ended.")):
                self.assertEqual(self.post(client, "merits", {"push": "p-1"}), (400, {"error": "That push has ended."}))
            # Out again: the site takes yours off, and nothing is left to send.
            with Site({"joined": False, "merits": {**goal}}):
                self.post(client, "join", {"push": "p-1", "in": False})
            self.assertEqual(shown(), {**push, "pilots": 1, "merits": goal})

    def test_an_old_look_at_a_system_stays_here(self):
        import powerplay
        t = powerplay.Tracker()
        t.feed({"event": "FSDJump", "timestamp": "2026-01-01T00:00:00Z", "StarSystem": "Alpha", "PowerplayState": "Fortified", "ControllingPower": "A Power"})
        push = {"system": "alpha", "joined": True, "merits": {"power": "A Power", "joined_at": "2026-01-01T00:00:00Z", "seen_at": None, "mine": None}}
        doc = lighthouse.merits(push, t)
        self.assertEqual((doc["seen"], doc["merits"], doc["power"]), (None, 0, None))
        self.assertEqual(lighthouse.push_merits(push, None)["ready"], {"merits": 0, "power": None, "more": False, "look": False})

    def test_work_for_a_push_for_a_faction(self):
        import bond_ledger
        import faction_watch
        ago = lambda hours: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - hours * 3600))
        ledger, watch = bond_ledger.Ledger(), faction_watch.Watch()
        side = lambda name, won: {"Name": name, "WonDays": won, "Stake": ""}
        jump = {"event": "FSDJump", "timestamp": ago(2), "StarSystem": "Alpha", "SystemFaction": {"Name": "Red Side"},
                "Factions": [{"Name": n, "Influence": 0.3, "ActiveStates": [{"State": "War"}]} for n in ("Blue Side", "Red Side")],
                "Conflicts": [{"WarType": "war", "Status": "active", "Faction1": side("Red Side", 1), "Faction2": side("Blue Side", 2)}]}
        watch.feed(jump)
        for hours, system, faction, amount in ((20, "Alpha", "Blue Side", 777), (3, "Alpha", "Blue Side", 500), (3, "Elsewhere", "Blue Side", 888), (3, "Alpha", "Red Side", 999)):
            ledger.feed({"event": "RedeemVoucher", "timestamp": ago(hours), "Type": "CombatBond", "Faction": faction, "Amount": amount}, system, "Dock")
        ledger.feed({"event": "FactionKillBond", "timestamp": ago(1), "AwardingFaction": "Blue Side", "Reward": 60}, "Alpha", None)
        goal = {"faction": "blue side", "counts_in": "bonds", "target": 1000, "total": 0, "mine": None, "seen_at": None, "joined_at": None}
        push = {"id": "p-1", "system": "ALPHA", "title": "Win the war for Blue Side", "note": "", "started_by": "CMDR Test", "ends_on": None, "pilots": 1, "joined": False, "posts": 0}
        with isolated_app({**model(), "bond_ledger": ledger, "faction_watch": watch}) as (client, _):
            self.linked(client)
            shown = lambda: client.get("/api/lighthouse").get_json()["pushes"][0]
            others = [{**push, "id": i, "work": w} for i, w in (("p-2", {"faction": 3, "counts_in": "bonds"}), ("p-3", {**goal, "counts_in": "something new"}))]
            with Site({"orders": [], "pushes": [{**push, "work": goal}, *others]}):
                self.post(client, "check")
            self.assertEqual(client.get("/api/lighthouse").get_json()["pushes"], [{**push, "work": goal}, {**push, "id": "p-2"}, {**push, "id": "p-3"}])
            with no_network() as sent:
                self.assertEqual(self.post(client, "work", {"push": "p-1"}), (400, {"error": "Say you are in first."}))
                self.assertEqual(self.post(client, "work", {"push": "p-2"}), (400, {"error": "That push is not for a faction."}))
                self.assertEqual(self.post(client, "work", {"push": "gone"})[0], 400)
                self.assertEqual(self.post(client, "work", {"push": "p-1"}, {})[0], 403)
            self.assertEqual(sent, [])
            inside = {**goal, "joined_at": ago(10)}
            with Site({"joined": True, "work": inside}):
                self.post(client, "join", {"push": "p-1", "in": True})
            counts = {**dict.fromkeys(("bonds", "ship", "foot", "zones", "bounties", "missions", "inf", "trade", "data"), 0), "bonds": 500}
            self.assertEqual(shown()["ready"], {"work": counts, "held": 60, "more": True, "look": True})
            doc = client.get("/api/lighthouse/work/p-1").get_json()
            self.assertEqual({k: v for k, v in doc.items() if k != "exported_at"}, {
                "format": "raxxla-hunter/work", "version": 1, "system": "ALPHA", "faction": "blue side", "since": inside["joined_at"], **counts,
                "days": [{"day": ago(3)[:10], "amount": 500}], "seen": watch.latest["alpha"]})
            for private in ("777", "888", "999", "Elsewhere"):
                self.assertNotIn(private, json.dumps(doc))
            after = {**inside, "total": 500, "mine": counts, "seen_at": ago(2)}
            with Site({"sent_at": ago(0), "work": after}) as site:
                self.assertEqual(self.post(client, "work", {"push": "p-1"})[0], 200)
            asked = site.asked[0]
            self.assertEqual((asked["action"], asked["push"], asked["data"]["bonds"], asked["data"]["seen"]), ("work", "p-1", 500, doc["seen"]))
            self.assertEqual((shown()["work"], shown()["ready"]), (after, {"work": counts, "held": 60, "more": False, "look": False}))
            with Site(refusal("That push has ended.")):
                self.assertEqual(self.post(client, "work", {"push": "p-1"}), (400, {"error": "That push has ended."}))

    def test_the_job_board(self):
        job = {"id": "b-1", "ref": "J-1", "title": "Haul", "system": "Test System", "side": "", "target": "", "station": "", "ends_on": "2026-12-31",
               "joined": False, "work": [{"kind": "haul", "item": "Steel", "rate": 5000}]}
        kept = lambda: lighthouse.load()["board"]
        with isolated_app(model()) as (client, _):
            self.linked(client, ORDER)
            self.assertEqual(kept(), {"jobs": [], "hidden": 0}, "an older Lighthouse has none")
            odd = {**job, "id": "b-2", "ends_on": 5, "joined": "yes", "work": [{"kind": "haul", "rate": "lots"}, "?"]}
            with Site({"orders": [], "board": {"jobs": [{**job, "new": 1}, odd, {"id": "b-3"}, "?"], "hidden": 2}}):
                self.post(client, "check")
            self.assertEqual(kept(), {"jobs": [job, {**odd, "ends_on": None, "joined": False, "work": []}], "hidden": 2})
            for wrong in ("?", {"jobs": 4, "hidden": "many"}, {"hidden": -1}):
                with Site({"orders": [], "board": wrong}):
                    self.post(client, "check")
                self.assertEqual(kept(), {"jobs": [], "hidden": 0})

    def test_chat_is_only_numbers(self):
        shown = lambda: client.get("/api/lighthouse").get_json()["chat"]
        with isolated_app(model()) as (client, _):
            self.linked(client, ORDER)
            self.assertIsNone(shown(), "an older Lighthouse has none")
            for sent, kept in (({"all": 3, "staff": 1, "talks": 2, "words": "Hi"}, {"all": 3, "staff": 1, "talks": 2}), ({"all": 0}, {"all": 0}),
                               ({"all": "<b>", "staff": True}, None), ("?", None), (None, None)):
                with Site({"orders": [], "chat": sent}):
                    self.post(client, "check")
                self.assertEqual(shown(), kept)

    def test_a_lighthouse_or_a_store_without_jobs(self):
        with isolated_app(model()) as (client, _):
            self.linked(client, ORDER)
            self.assertEqual(client.get("/api/lighthouse").get_json()["jobs"], [])
            link = lighthouse.load()
            del link["jobs"], link["pushes"]    # saved by an older version
            lighthouse._save(link)
            self.assertEqual(client.get("/api/lighthouse").get_json()["jobs"], [])
            self.assertEqual(self.post(client, "bonds", {"job": "j-1"})[0], 400)

    def test_nothing_goes_by_itself_or_from_another_page(self):
        with isolated_app(model()) as (client, _):
            self.linked(client, ORDER)
            with no_network() as sent:
                for headers in ({}, {**OK, "Origin": "https://evil.example"}, {**OK, "Sec-Fetch-Site": "cross-site"}):
                    for action in ("connect", "squad", "ask", "asked", "welcome", "take_back", "check", "send", "faction", "auto", "sightings", "spot", "disconnect"):
                        self.assertEqual(self.post(client, action, {"order": "o-1"}, headers)[0], 403)
                self.assertEqual(self.post(client, "send", {"order": "other"})[0], 400)
                self.assertNotEqual(client.get("/api/lighthouse/check").status_code, 200)
            self.assertEqual(sent, [])

    def test_refuses_when_other_computers_can_open_it(self):
        import app as app_mod
        with isolated_app(model()) as (client, _):
            self.linked(client, ORDER)
            with mock.patch.object(app_mod, "CFG", dataclasses.replace(app_mod.CFG, host="0.0.0.0")), no_network() as sent:
                self.assertEqual(self.post(client, "send", {"order": "o-1"})[0], 403)
                self.assertIn("other computers", client.get("/api/lighthouse").get_json()["blocked"])
            self.assertEqual(sent, [])

    def test_no_scans_there(self):
        with isolated_app(model()) as (client, _):
            self.linked(client, {**ORDER, "system": "Never Been"})
            self.assertIsNone(client.get("/api/lighthouse").get_json()["orders"][0]["have"])
            with no_network() as sent:
                self.assertEqual(self.post(client, "send", {"order": "o-1"}), (400, {"error": "You have no scans there yet."}))
            self.assertEqual(sent, [])

    def test_the_key_stays_out_of_addresses_and_the_log(self):
        with isolated_app(model()) as (client, _):
            self.linked(client, ORDER)
            with Site(refusal(f"no {KEY}")):
                self.post(client, "check")
            self.assertNotIn(KEY, json.dumps(client.get("/api/net-audit").get_json()))
            self.assertNotIn(KEY, client.get("/api/lighthouse").get_data(as_text=True))

    def test_a_redirect_never_carries_the_key(self):
        """Python follows a 302 from a POST with an empty GET, and refuses a 307 or 308."""
        req = urllib.request.Request(lighthouse.SITE, data=KEY.encode(), method="POST")
        follow = urllib.request.HTTPRedirectHandler().redirect_request
        self.assertIsNone(follow(req, None, 302, "", {}, "https://evil.example").data)
        for code in (307, 308):
            with self.assertRaises(urllib.error.HTTPError):
                follow(req, io.BytesIO(), code, "", {}, "https://evil.example")

    def test_only_an_address_on_this_computer_can_stand_in_for_the_site(self):
        for url, used in (("http://127.0.0.1:9/x", True), ("http://localhost:9/x", True), ("https://evil.example/x", False),
                          ("http://127.0.0.1.evil.example/x", False), ("http://127.0.0.1@evil.example/x", False),
                          ("file://localhost/x", False), ("http://[::1", False)):
            with mock.patch.dict("os.environ", {"RAXXLA_LIGHTHOUSE_URL": url}):
                self.assertEqual(lighthouse._url() == url, used, url)
        with fake_network(b"{}") as sent:
            for provider, url in (("canonn", "http://127.0.0.1/x"), ("lighthouse", "http://raxxla.app/x")):
                with self.assertRaises(net_gateway.NetworkRefused):
                    net_gateway.fetch(provider, url)
        self.assertEqual(sent, [])

    def test_answers_that_are_wrong(self):
        with isolated_app(model()) as (client, _):
            for bad, words in ((refusal("Plain words."), "Plain words."), (refusal(5, 502), "could not answer (502)"), (b"<html>", "not understand"),
                               ([1], "not understand"), ({"key": 5}, "not understand"), (urllib.error.URLError("x"), "Could not reach")):
                with Site(bad):
                    code, said = self.post(client, "connect", {"code": "x"})
                self.assertEqual(code, 400)
                self.assertIn(words, said["error"])
            self.assertFalse(client.get("/api/lighthouse").get_json()["connected"])
            odd = [None, 5, {}, {**ORDER, "for": "contract"}, {**ORDER, "system": None}, {**ORDER, "id": "o-2", "needs": "x", "note": {}, "sent_at": 4}]
            self.linked(client, *odd)
            [o] = client.get("/api/lighthouse").get_json()["orders"]
            self.assertEqual((o["id"], o["needs"], o["note"], o["sent_at"]), ("o-2", [], "", None))

    def joining(self, **login):
        return {**model(), "login": {"commander": "Testcmdr", "squadron": "Demo Wing", **login}}

    def ask(self, client):
        with Site({"key": KEY, "name": "Demo Squad"}) as site:
            self.assertEqual(self.post(client, "ask", {"code": "DEMO"}), (200, {"ok": True}))
        return site

    def test_joining_a_squad(self):
        state = lambda: client.get("/api/lighthouse").get_json()
        with isolated_app(self.joining()) as (client, _):
            with Site({"name": "Demo Squad", "handle": "DEMO", "game_squadron": "Demo Wing"}) as site:
                code, said = self.post(client, "squad", {"code": " https://raxxla.app/join/demo/ "})
            self.assertEqual((code, said), (200, {"name": "Demo Squad", "handle": "DEMO", "commander": "Testcmdr", "squadron": "Demo Wing"}))
            self.assertEqual(site.asked, [{"v": 1, "app": lighthouse.HUNTER, "action": "squad", "squad": "demo"}], "looking says nothing about you")
            self.assertIsNone(state()["ask"])
            site = self.ask(client)
            self.assertEqual({k: v for k, v in site.asked[0].items() if k != "label"},
                             {"v": 1, "app": lighthouse.HUNTER, "action": "ask", "squad": "DEMO", "commander": "Testcmdr", "squadron": "Demo Wing"})
            d = state()
            self.assertFalse(d["connected"])
            self.assertEqual((d["ask"]["squad"], d["ask"]["status"]), ("Demo Squad", "asked"))
            self.assertNotIn(KEY, json.dumps(d))
            with Site({"status": "asked"}, {"status": "in"}, {"token": "b" * 64}) as site:
                self.post(client, "asked")
                self.assertEqual(state()["ask"]["status"], "asked")
                self.post(client, "asked")
                self.assertEqual(state()["ask"]["status"], "in")
                self.assertEqual(self.post(client, "welcome"), (200, {"url": "https://raxxla.app/welcome#" + "b" * 64}))
            self.assertEqual({a["key"] for a in site.asked}, {KEY})
            with Site({"status": "connected"}, {"orders": [ORDER]}) as site:
                self.post(client, "asked")
            self.assertEqual([(a["action"], a["key"]) for a in site.asked], [("asked", KEY), ("orders", KEY)])
            self.assertEqual(site.asked[1]["squadron"], "Demo Wing")
            self.assertEqual((state()["connected"], state()["ask"], len(state()["orders"])), (True, None, 1))
            with no_network():
                self.assertEqual(self.post(client, "ask", {"code": "DEMO"})[0], 400)
                self.assertTrue(state()["connected"], "asking never costs you the link you have")

    def test_hunter_looks_for_the_answer_itself(self):
        look = lighthouse.Asking()
        with isolated_app(self.joining()) as (client, _):
            with no_network() as sent:
                look.turn(now=0)
            self.assertEqual(sent, [])
            self.ask(client)
            t = time.time()
            with Site({"status": "asked"}, urllib.error.URLError("x"), {"status": "in"}) as site:
                for at, asked in ((0, 1), (299, 1), (300, 2), (900, 2), (1200, 3)):
                    look.turn(now=t + at)
                    self.assertEqual(len(site.asked) , asked, at)
            with Site({"token": "b" * 64}):
                self.post(client, "welcome")
            look.again()
            with Site({"status": "in"}, {"status": "connected"}, {"orders": []}) as site:
                look.turn("Demo Wing", now=t + 1)
                look.turn("Demo Wing", now=t + 5)
                self.assertEqual(len(site.asked), 1)
                look.turn("Demo Wing", now=t + 12)
                self.assertTrue(client.get("/api/lighthouse").get_json()["connected"])
                look.turn("Demo Wing", now=t + 9999)

    def test_turned_down_and_taken_back(self):
        status = lambda: (client.get("/api/lighthouse").get_json()["ask"] or {}).get("status")
        with isolated_app(self.joining()) as (client, _):
            self.ask(client)
            with Site({"status": "declined"}):
                self.post(client, "asked")
            self.assertEqual(status(), "declined")
            with no_network() as sent:
                lighthouse.Asking().turn()
                self.post(client, "take_back")
            self.assertEqual((sent, status()), ([], None))
            self.ask(client)
            with Site(urllib.error.URLError("x"), {}) as site:
                self.assertEqual(self.post(client, "take_back")[0], 400)
                self.assertEqual(status(), "asked", "not forgotten here while the squad still has it")
                self.assertEqual(self.post(client, "take_back")[0], 200)
            self.assertEqual(site.asked[1], {"v": 1, "app": lighthouse.HUNTER, "action": "take_back", "key": KEY})
            self.assertFalse(lighthouse.STORE.exists())
            for odd in ({"status": "maybe"}, {}, [1]):
                self.ask(client)
                with Site(odd):
                    self.assertEqual(self.post(client, "asked")[0], 400)
                self.assertEqual(status(), "asked")
            with Site({"token": "x y<script>"}):
                self.assertEqual(self.post(client, "welcome")[0], 400)

    def test_only_the_journals_say_who_is_joining(self):
        import app as app_mod
        for login, configured in (({"commander": None}, "TESTCMDR"), ({"commander": "Someone Else"}, "TESTCMDR")):
            with isolated_app(self.joining(**login)) as (client, _), \
                    mock.patch.object(app_mod, "CFG", dataclasses.replace(app_mod.CFG, commander=configured)), no_network() as sent:
                for action in ("squad", "ask"):
                    self.assertEqual(self.post(client, action, {"code": "DEMO"})[0], 400)
                self.assertEqual(sent, [])

    def test_the_squadron_after_each_login(self):
        import tempfile
        import parser
        def login(*more):
            events = [{"event": "Commander", "Name": "Testcmdr", "FID": "F1"}, {"event": "LoadGame", "Commander": "Testcmdr", "FID": "F1"}, *more]
            return [{"timestamp": "2026-12-30T00:00:00Z", **e} for e in events]
        name = lambda event: {"event": event, "SquadronID": 1, "SquadronName": "Demo Wing", "CurrentRank": 1}
        for events, squadron in ((login(name("SquadronStartup")), "Demo Wing"), (login(name("SquadronStartup")) + login(), None), (login(), None),
                                 (login(name("JoinedSquadron")), "Demo Wing"), (login(name("SquadronStartup"), name("LeftSquadron")), None)):
            with tempfile.TemporaryDirectory() as tmp:
                f = Path(tmp) / "Journal.2026-12-30T000000.01.log"
                f.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
                with mock.patch.object(parser, "JOURNAL_DIR", Path(tmp)):
                    self.assertEqual(parser.parse_all()["login"], {"commander": "Testcmdr", "squadron": squadron})

    def test_disconnect_forgets_the_key_even_offline(self):
        with isolated_app(model()) as (client, tmp):
            self.linked(client, ORDER)
            with Site({}) as site:
                self.assertEqual(self.post(client, "disconnect"), (200, {"told": True}))
            self.assertEqual(site.asked, [{"v": 1, "app": lighthouse.HUNTER, "action": "disconnect", "key": KEY}])
            self.linked(client, ORDER)
            with Site(urllib.error.URLError("x")):
                self.assertEqual(self.post(client, "disconnect"), (200, {"told": False}))
            self.assertFalse(lighthouse.STORE.exists())
            self.assertFalse(client.get("/api/lighthouse").get_json()["connected"])


if __name__ == "__main__":
    unittest.main()
