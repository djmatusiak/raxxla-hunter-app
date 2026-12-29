"""system_export.py, /api/system/<name>/resources and /api/mining/systems."""

from __future__ import annotations

import csv
import io
import json
import os
import sys
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import body_notes
import deposit_store
import marked_pictures
import surface_position
import system_export
import app as app_mod
from tests.support import fixture_model, isolated_app, no_network, system_record

SECRET = "Secretia AB-C d1-2"
RING, UNPROBED = f"{SECRET} B 1 A Ring", f"{SECRET} B 1 B Ring"
MINED, LEAD, PLAIN = f"{SECRET} A 1", f"{SECRET} A 1 a", f"{SECRET} A 2"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def body(id_, name, parents, **over):
    return {"id": id_, "name": name, "parents": parents, "distance_ls": 100.0 * id_, "radius": 2e6, "rings": [], **over}


def model():
    systems = {
        "Home": system_record("Home", system_address=1, star_pos=[0.0, 0.0, 0.0]),
        SECRET: system_record(SECRET, system_address=2, star_pos=[30.0, 0.0, 0.0], dist_from_sol=736.3, fully_fss=True, bodies={
            1: body(1, f"{SECRET} A", [{"Null": 0}], star_type="K"),
            2: body(2, f"{SECRET} B", [{"Null": 0}], star_type="M", rings=[{"name": f"{SECRET} B A Belt", "class": "Rocky"}]),
            3: body(3, MINED, [{"Star": 1}, {"Null": 0}], planet_class="Rocky body", gravity=2.2, mining_location_count=15),
            4: body(4, LEAD, [{"Planet": 3}, {"Star": 1}], planet_class="Rocky body", gravity=5.0, mining_location_count=7,
                    volcanism="major metallic magma volcanism"),
            5: body(5, PLAIN, [{"Star": 1}], planet_class="Icy body", gravity=12.0, mining_location_count=27),
            6: body(6, f"{SECRET} B 1", [{"Star": 2}], planet_class="Sudarsky class I gas giant", reserve_level="Pristine",
                    rings=[{"name": RING, "class": "Metallic"}, {"name": UNPROBED, "class": "Icy"}]),
            7: body(7, f"{SECRET} AB 1", [{"Null": 9}, {"Null": 0}], planet_class="Icy body"),
            10: body(10, RING, [{"Star": 2}]),
            8: body(8, f"{SECRET} B A Belt Cluster 1", [{"Ring": 10}, {"Star": 2}])}),
        "Ringed": system_record("Ringed", system_address=3, bodies={
            1: body(1, "Ringed 1", [], planet_class="Icy body", rings=[{"name": "Ringed 1 A Ring", "class": "Icy"}])}),
    }
    m = fixture_model(systems)
    m["mining_log"] = [{"kind": "refined", "timestamp": f"2026-12-01T10:{i:02d}:00Z", "commodity": "monazite",
                        "system": SECRET, "surface_body": MINED} for i in range(3)]
    probe = lambda at, *found: {"timestamp": at, "system_address": 2, "body": RING,
                                "hotspots": [{"commodity": c, "count": n} for c, n in found]}
    m["mining_hotspots"] = [probe("2026-11-01T00:00:00Z", ("Platinum", 9)),
                            probe("2026-11-02T00:00:00Z", ("Platinum", 2), ("tritium", 1), ("Alexandrite", 3), ("Painite", 1))]
    return m


class Export(unittest.TestCase):
    def setUp(self):
        ctx = isolated_app(model())
        self.http, self.tmp = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        net = no_network()
        net.__enter__()
        self.addCleanup(net.__exit__, None, None, None)
        items = [{"Name": f"${n}_name;", "Name_Localised": loc, "MeanPrice": p} for n, loc, p in
                 (("monazite", "Monazite", 195083), ("platinum", "Platinum", 40000), ("alexandrite", "Alexandrite", 160000))]
        (self.tmp / "Market.json").write_text(json.dumps(
            {"event": "Market", "timestamp": "2026-12-25T00:00:00Z", "Items": items}), encoding="utf-8")
        self.uid = deposit_store.add(SECRET, MINED, 2e6, 12.345678, -98.765432, "Secret ridge")
        deposit_store.update(self.uid, {"notes": "PRIVATE NOTE", "survey": {"density": "High", "evidence": "PRIVATE SHOT"}})

    def get(self, query="", name=SECRET):
        return self.http.get(f"/api/system/{name}/resources{query}")

    def test_ranked_by_how_sure_then_by_price(self):
        places = self.get().json["places"]
        self.assertEqual([(p["rank"], p["name"], p["label"]) for p in places], [
            (1, "A 1", "proven"), (2, "B 1 A Ring", "detected"), (3, "A 1 a", "possible"),
            (4, "A 2", "possible"), (5, "B 1 B Ring", "possible")])
        self.assertEqual(places[0]["why"], "3 t of Monazite mined here")
        self.assertIn("metallic magma", places[2]["why"])

    def test_the_last_probe_of_a_ring_counts_once(self):
        ring = self.get().json["places"][1]
        self.assertEqual([(m["name"], m["hotspots"]) for m in ring["minerals"]],
                         [("Alexandrite", 3), ("Platinum", 2), ("Painite", 1), ("Tritium", 1)])
        self.assertEqual((ring["reserve"], ring["type"]), ("Pristine", "Metallic ring"))

    def test_a_scanned_mineral_is_detected_and_a_dry_drive_is_tried(self):
        uid = deposit_store.add(SECRET, PLAIN, 2e6, 1.0, 2.0, "B")
        by = lambda: {p["name"]: p for p in self.get().json["places"]}
        self.assertEqual(by()["A 2"]["label"], "tried")
        deposit_store.update(uid, {"survey": {"mineral": "Monazite"}})
        self.assertEqual((by()["A 2"]["label"], by()["A 2"]["why"]), ("detected", "Monazite found by a deposit scan"))
        deposit_store.update(uid, {"verdict": "dud"})
        self.assertEqual(by()["A 2"]["label"], "tried")

    def test_the_map_knows_what_circles_what(self):
        m = {b["name"]: b for b in self.get().json["map"]}
        self.assertNotIn("B A Belt Cluster 1", m)
        self.assertEqual((m["A 1 a"]["orbits"], m["A 1 a"]["around"]), (3, 1))
        self.assertEqual((m["A 1"]["orbits"], m["A 1"]["around"]), (None, 1))
        self.assertEqual((m["AB 1"]["orbits"], m["AB 1"]["around"]), (None, None))
        self.assertEqual(m["B 1"]["ranks"], [2, 5])
        self.assertNotIn("B 1 A Ring", m)       # it's drawn on its planet, once

    def test_coordinates_only_when_asked_for(self):
        plain, asked = self.get(), self.get(f"?deposits={self.uid}")
        self.assertEqual([(c["uid"], c["place"], c["name"]) for c in plain.json["choices"]], [(self.uid, "A 1", "Secret ridge")])
        self.assertNotIn("12.345678", plain.text)
        self.assertEqual((plain.json["places"][0]["mapped_deposits"], plain.json["places"][0]["deposits"]), (0, []))
        self.assertEqual(asked.json["places"][0]["deposits"][0]["id"], self.uid)      # so a second import finds the first
        self.assertEqual(asked.json["places"][0]["deposits"][0]["lat"], 12.345678)
        for r in (plain, asked):
            self.assertNotIn("PRIVATE", r.text)

    def test_only_the_picked_deposit_goes_in(self):
        other = deposit_store.add(SECRET, MINED, 2e6, 55.5, 66.6, "Keep quiet")
        files = self.package(f"?deposits={self.uid}")
        everything = b"".join(files.values())
        self.assertIn(b"Secret ridge", everything)
        for secret in (b"Keep quiet", b"55.5", other.encode(), b"choices"):
            self.assertNotIn(secret, everything)
        self.assertEqual(json.loads(files["data.json"])["places"][0]["mapped_deposits"], 1)
        self.assertEqual(self.get("?detail=preview").json["places"][0]["mapped_deposits"], 0)
        self.assertEqual(self.get(f"?detail=preview&deposits={self.uid}").json["places"][0]["mapped_deposits"], 1)

    def test_a_preview_never_says_where(self):
        r = self.get(f"?detail=preview&deposits={self.uid}")
        for secret in ("Secretia", "AB-C", "A 1", "Ring\"", "12.345678", "ridge", "PRIVATE", "position", "address", "736",
                       "hotspots", "distance_ls", "\"map\"", "Tritium"):
            self.assertNotIn(secret, r.text)
        self.assertEqual(set(r.json["places"][0]), {"rank", "kind", "label", "type", "why", "minerals", "locations",
                                                    "gravity", "distance", "mapped_deposits"})
        self.assertEqual((r.json["places"][0]["locations"], r.json["from_sol"]), ("11–20", "501–1,000 ly"))

    def package(self, query, **pictures):
        files = {"map": PNG, "preview": PNG, **pictures}
        r = self.http.post(f"/api/system/{SECRET}/resources{query}",
                           data={k: (io.BytesIO(v), "x.png") for k, v in files.items()})
        self.assertEqual(r.status_code, 200)
        z = zipfile.ZipFile(io.BytesIO(r.data))
        return {n: z.read(n) for n in z.namelist()}

    def test_the_package(self):
        full = self.package(f"?deposits={self.uid}")
        self.assertEqual(sorted(full), ["data.json", "deposits.csv", "map.png", "places.csv",
                                        "preview/data.json", "preview/places.csv", "preview/preview.png"])
        self.assertEqual(full["map.png"], PNG)
        rows = list(csv.DictReader(io.StringIO(full["places.csv"].decode("utf-8-sig"))))
        self.assertEqual((rows[0]["Place"], rows[0]["Minerals"]), (MINED, "Monazite 3 t"))
        self.assertEqual(json.loads(full["data.json"])["format"], system_export.FORMAT)
        self.assertEqual(sorted(self.package("")), ["data.json", "map.png", "places.csv", "preview/data.json", "preview/places.csv", "preview/preview.png"])
        preview = self.package(f"?detail=preview&deposits={self.uid}")
        self.assertEqual(sorted(preview), ["data.json", "places.csv", "preview.png"])
        self.assertNotIn(b"Secretia", b"".join(preview.values()))

    def test_the_full_package_carries_the_preview(self):
        self.survey()
        q = f"deposits={self.uid}&sections=deposits&sections=biology&sections=materials"
        full = self.package(f"?{q}", preview=PNG + b"safe")
        alone = self.package(f"?detail=preview&{q}", map=PNG + b"safe")
        self.assertEqual({n[8:]: f for n, f in full.items() if n.startswith("preview/")}, alone)
        inside = b"".join(alone.values())
        for secret in (b"Secretia", b"Secret ridge", b"12.345678", self.uid.encode(), b"Cerbrus", b"Vanadium"):
            self.assertIn(secret, b"".join(full.values()))
            self.assertNotIn(secret, inside)
        r = self.http.post(f"/api/system/{SECRET}/resources", data={"map": (io.BytesIO(PNG), "x")})
        self.assertEqual((r.status_code, r.json["error"]), (400, "the picture of the preview didn't arrive"))

    def test_the_format_guide_names_every_field(self):
        self.survey()
        self.note(LEAD, "Needles")
        id_ = self.mark().json["id"]
        doc = json.loads(self.package(f"?deposits={self.uid}&pictures={id_}&sections=biology&sections=materials&sections=notes",
                                      **{id_: self.JPG})["data.json"])
        guide = (Path(app_mod.__file__).parent / "docs" / "export-format.md").read_text(encoding="utf-8")
        self.assertIn(f"version {doc['version']}", guide.splitlines()[0])
        named_by_the_game = {"tons", "rigs", "rocks", "survey"}

        def check(v):
            for k, x in v.items() if isinstance(v, dict) else ():
                self.assertIn(f"`{k}", guide)
                if k not in named_by_the_game:
                    check(x)
            for x in v if isinstance(v, list) else ():
                check(x)
        check(doc)

    def test_bad_requests(self):
        self.assertEqual(self.get(name="Nowhere").status_code, 404)
        self.assertEqual(self.get("?detail=x").status_code, 400)
        self.assertEqual(self.http.post(f"/api/system/{SECRET}/resources", data=b"<svg>").status_code, 400)
        self.assertEqual(self.get("?sections=x").status_code, 400)

    def survey(self):
        """Growth, ground and loot on two bodies, and an outline for the deposit."""
        bodies = app_mod._cache["data"]["systems"][SECRET]["bodies"]
        bodies[3].update(organic={"Bacterium": {"analyse": 1, "species": ["Bacterium Cerbrus"]}, "Tussock": {"log": 1, "species": []}},
                         genera_present=["Bacterium", "Tussock", "Osseus"], biological_count=4, geological_count=2,
                         materials=[{"name": "iron", "percent": 22.77, "grade": 1}, {"name": "yttrium", "percent": 1.36, "grade": 4}])
        app_mod._cache["data"]["mining_log"] += [
            {"kind": "material_collected", "timestamp": "2026-12-01T10:04:00Z", "name": name, "count": n, "system": SECRET,
             "surface_body": MINED} for name, n in (("nickel", 1), ("nickel", 1), ("vanadium", 1), ("nickel", 3), ("yttrium", 3))]

    def test_sections_are_off_until_switched_on(self):
        self.survey()
        d = self.get().json
        self.assertEqual({k: d["has"][k] for k in ("biology", "materials", "notes")}, {"biology": 1, "materials": 1, "notes": 0})
        for k in ("biology", "materials", "notes"):
            self.assertNotIn(k, d)
        self.assertEqual(sorted(self.package("")), ["data.json", "map.png", "places.csv", "preview/data.json", "preview/places.csv", "preview/preview.png"])

    def test_biology(self):
        self.survey()
        b = self.get("?sections=biology").json["biology"]
        self.assertEqual([(f["name"], f["status"]) for f in b[0]["found"]],
                         [("Bacterium Cerbrus", "sampled"), ("Osseus", "probe only"), ("Tussock", "seen")])
        self.assertEqual((b[0]["name"], b[0]["unidentified"]), ("A 1", 1))
        self.assertGreater(b[0]["found"][0]["value"], 0)
        self.assertIsNone(b[0]["found"][1]["value"])        # a genus alone has no single price

    def test_raw_materials(self):
        self.survey()
        m = self.get("?sections=materials").json["materials"]
        self.assertEqual((m[0]["name"], m[0]["rigs"], m[0]["rocks"], m[0]["geological_sites"]),
                         ("A 1", {"Nickel": 2, "Vanadium": 1}, {"Nickel": 3, "Yttrium": 3}, 2))
        self.assertEqual([(g["name"], g["percent"]) for g in m[0]["suspected"]], [("Iron", 22.8)])     # yttrium is no longer a guess
        self.assertGreater(m[0]["rigs_per_100_t"], 0)
        rows = list(csv.reader(io.StringIO(self.package("?sections=materials")["materials.csv"].decode("utf-8-sig"))))
        for row in (["Nickel", "1", "Found", "Mining rigs", "2", "", "2"], ["Nickel", "1", "Found", "Rocks and crystals", "3", "", "2"],
                    ["Iron", "1", "Suspected", "Planet scan", "", "22.8", "2"]):
            self.assertIn([MINED, *row], rows)

    def grounded(self):
        """A settlement, a plant with coordinates and two landings: one of them at the saved deposit."""
        d = app_mod._cache["data"]
        d["systems"][SECRET]["places"] = [
            {"kind": "settlement", "name": "Demo Works", "body_id": 3, "lat": -20.5, "lon": 40.25},
            {"kind": "biology", "name": "Tussock Cultro", "body_id": 4, "lat": 5.0, "lon": 6.0},
            {"kind": "biology", "name": "On a star", "body_id": 1, "lat": 5.0, "lon": 6.0}]
        spot = lambda lat, lon, bio: {"body_id": 3, "lat": lat, "lon": lon, "at": "2026-12-01T10:00:00Z", "raw": None, "label": None, "bio": bio}
        d["landings"] = {SECRET: [spot(12.3457, -98.7655, []), spot(60.0, 10.0, ["Bacterium Cerbrus"])]}

    def test_the_whole_survey(self):
        self.survey()
        self.grounded()
        self.assertNotIn("survey", self.get().json)
        s = self.get("?sections=survey").json["survey"]
        self.assertEqual((s["format"], s["system"]["name"], len(s["bodies"])), ("raxxla-hunter/system-survey", SECRET, 7))
        ring = next(b for b in s["bodies"] if b["name"].endswith("B 1"))["rings"][0]
        self.assertEqual(sum(h["count"] for h in ring["hotspots"]), 7)
        self.assertEqual([(p["body"], p["kind"], p["name"]) for p in s["pins"]], [
            (MINED, "settlement", "Demo Works"), (MINED, "biology", "Bacterium Cerbrus"), (LEAD, "biology", "Tussock Cultro")])
        self.assertEqual([p.get("ship") for p in s["pins"]], [None, True, None])
        self.assertNotIn("2026-12-01T10:00", json.dumps(s))        # never when you were there
        self.assertNotIn("exported_at", s)

    def test_a_landing_at_a_deposit_goes_in_only_with_it(self):
        self.grounded()
        lats = lambda q: [p["lat"] for p in self.get(q).json["survey"]["pins"] if p["kind"] == "landing"]
        self.assertEqual(lats("?sections=survey"), [])
        self.assertEqual(lats(f"?sections=survey&deposits={self.uid}"), [12.3457])

    def test_notes_are_in_the_survey_only_when_switched_on(self):
        self.note(LEAD, "Needle clusters")
        self.assertNotIn("Needle", json.dumps(self.get("?sections=survey").json["survey"]))
        self.assertIn("Needle", json.dumps(self.get("?sections=survey&sections=notes").json["survey"]))

    def test_a_preview_only_says_the_survey_is_there(self):
        self.grounded()
        p = self.get("?detail=preview&sections=survey").json
        self.assertIn("survey", p["full_adds"])
        self.assertNotIn("survey", p)
        for secret in (SECRET, "Demo Works", "Tussock"):
            self.assertNotIn(secret, json.dumps(p))

    def note(self, body, text):
        return self.http.post(f"/api/system/{SECRET}/body-notes", json={"body": body, "text": text})

    def test_body_notes(self):
        self.assertEqual(self.note(LEAD, " Needle  clusters ").json["body_notes"], {LEAD: "Needle clusters"})
        self.assertNotIn("notes", self.get().json)
        self.assertEqual(self.get("?sections=notes").json["notes"], [{"body": LEAD, "name": "A 1 a", "text": "Needle clusters"}])
        self.assertIn(b"Needle clusters", self.package("?sections=notes")["notes.csv"])
        self.assertNotIn(b"Needle", b"".join(self.package("").values()))
        self.assertEqual(self.note(LEAD, "").json["body_notes"], {})
        self.assertEqual(self.note("Elsewhere 1", "x").status_code, 400)
        self.assertEqual(self.note(LEAD, "x" * 301).status_code, 400)

    def test_a_damaged_note_file_is_never_replaced(self):
        body_notes.STORE.parent.mkdir(parents=True, exist_ok=True)
        body_notes.STORE.write_text("{broken", encoding="utf-8")
        self.assertEqual(self.note(LEAD, "x").status_code, 500)
        self.assertEqual(self.get().status_code, 500)
        self.assertEqual(body_notes.STORE.read_text(encoding="utf-8"), "{broken")

    def test_deposit_pictures_only_for_what_was_picked(self):
        real = app_mod._deposit_payload

        def outlined():
            d = real()
            for x in d["deposits"]:
                x["shape"] = {"longest_m": 90, "area_m2": 4000, "layout": {"at": [[1, 2]], "spots": [[3, 4]]}, "shot": "PRIVATE SHOT",
                              "anchor": [12.3, -98.7], "outline": [[0, 0], [9, 0], [9, 9]], "holes": [], "clipped": True,
                              "check": {"state": "ok", "lean_deg": None}}
            return d
        other = deposit_store.add(SECRET, MINED, 2e6, 55.5, 66.6, "Keep quiet")
        with mock.patch.object(app_mod, "_deposit_payload", outlined):
            both = {self.uid: PNG, other: PNG}
            files = self.package(f"?deposits={self.uid}&sections=deposits", **both)
            self.assertEqual([n for n in files if n.startswith("deposits/")], ["deposits/Secretia_AB-C_d1-2_A_1_Secret_ridge.png"])
            d = json.loads(files["data.json"])["places"][0]["deposits"][0]
            self.assertEqual((d["id"], d["picture"]), (self.uid, "deposits/Secretia_AB-C_d1-2_A_1_Secret_ridge.png"))
            self.assertEqual(d["outline"], {"origin": [12.3, -98.7], "points": [[0, 0], [9, 0], [9, 9]], "holes": [], "rigs": [[3, 4]],
                                            "doubts": ["the real deposit is bigger"]})
            self.assertNotIn(b"PRIVATE", b"".join(files.values()))
            r = self.http.post(f"/api/system/{SECRET}/resources?deposits={self.uid}&sections=deposits",
                               data={"map": (io.BytesIO(PNG), "x"), "preview": (io.BytesIO(PNG), "x")})
            self.assertEqual((r.status_code, r.json["error"]), (400, "the picture of Secret ridge didn't arrive"))
            for query in (f"?deposits={self.uid}", f"?detail=preview&deposits={self.uid}&sections=deposits"):
                self.assertFalse([n for n in self.package(query, **both) if n.startswith("deposits/")])

    def test_a_preview_only_names_the_sections(self):
        self.survey()
        self.note(LEAD, "Needle clusters")
        q = "?detail=preview&sections=biology&sections=notes&sections=materials"
        d = self.get(q)
        self.assertEqual(d.json["full_adds"], ["biology", "materials", "notes"])
        everything = b"".join(self.package(q).values()) + d.data
        for secret in (b"Cerbrus", b"Needle", b"Yttrium", b"Secretia"):
            self.assertNotIn(secret, everything)

    PATH = f"/api/system/{SECRET}/pictures"
    JPG = b"\xff\xd8\xff" + b"1" * 20

    def details(self, **over):
        return {"body": RING, "title": "Overview", "width": 1600, "height": 900,
                "marks": [{"x": 0.25, "y": 0.5, "kind": "hotspot", "label": " Alexandrite  1 "}], **over}

    def mark(self, jpeg=JPG, **over):
        return self.http.post(self.PATH, data={"picture": (io.BytesIO(jpeg), "p.jpg"), "details": json.dumps(self.details(**over))})

    def test_a_marked_picture_is_kept_and_editable(self):
        id_ = self.mark().json["id"]
        saved = self.get().json["saved_pictures"]
        self.assertEqual([(p["id"], p["body"], p["marks"][0]["label"]) for p in saved], [(id_, RING, "Alexandrite 1")])
        self.assertEqual(self.http.get(f"{self.PATH}/{id_}").data, self.JPG)
        r = self.http.put(f"{self.PATH}/{id_}", json=self.details(title="New", marks=[]))
        self.assertEqual(r.status_code, 200)
        p = self.get().json["saved_pictures"][0]
        self.assertEqual((p["title"], p["marks"], p["width"]), ("New", [], 1600))
        self.assertEqual(self.http.delete(f"{self.PATH}/{id_}").status_code, 200)
        self.assertEqual(self.get().json["saved_pictures"], [])
        self.assertEqual([f.name for f in marked_pictures.DIR.iterdir()], ["index.json"])

    def test_pictures_belong_to_one_system(self):
        id_ = self.mark().json["id"]
        for call in (self.http.get, self.http.delete, lambda u: self.http.put(u, json=self.details(body="Ringed 1"))):
            self.assertEqual(call(f"/api/system/Ringed/pictures/{id_}").status_code, 404)
        self.assertEqual(self.http.get(f"{self.PATH}/..%5Cindex").status_code, 404)
        self.assertEqual(len(self.get().json["saved_pictures"]), 1)

    def test_what_a_picture_can_be_of(self):
        subjects = self.get().json["subjects"]
        self.assertEqual(subjects[:2], [f"{SECRET} B A Belt", MINED])
        i = subjects.index(f"{SECRET} B 1")
        self.assertEqual(subjects[i:i + 3], [f"{SECRET} B 1", RING, UNPROBED])
        self.assertNotIn(f"{SECRET} A", subjects)

    def test_bad_pictures_are_refused(self):
        mark = lambda **over: [{"x": 0.5, "y": 0.5, "kind": "hotspot", "label": "", **over}]
        for bad in ({"body": "Elsewhere 1"}, {"title": "x" * 81}, {"marks": None}, {"width": "9"}, {"marks": mark(x=1.2)},
                    {"marks": mark(y=float("nan"))}, {"marks": mark(kind="x")}, {"marks": mark(label="x" * 41)}, {"marks": mark() * 101}):
            self.assertEqual(self.mark(**bad).status_code, 400, bad)
        self.assertEqual(self.mark(jpeg=b"<svg>").status_code, 400)
        self.assertEqual(self.get().json["saved_pictures"], [])

    def test_a_damaged_list_is_never_replaced(self):
        self.mark()
        index = marked_pictures.DIR / "index.json"
        index.write_text("{broken", encoding="utf-8")
        self.assertEqual([self.mark().status_code, self.get().status_code], [500, 500])
        self.assertEqual(index.read_text(encoding="utf-8"), "{broken")

    def test_only_ticked_pictures_go_in(self):
        one, two = self.mark().json["id"], self.mark().json["id"]
        quiet = self.mark(title="Keep quiet").json["id"]
        both = f"?pictures={one}&pictures={two}"
        drawn = self.JPG + b"drawn"
        files = self.package(both, **{one: drawn + b"1", two: drawn + b"2", quiet: drawn})
        names = sorted(n for n in files if n.startswith("pictures/"))
        self.assertEqual(names, ["pictures/Secretia_AB-C_d1-2_B_1_A_Ring_Overview.jpg", "pictures/Secretia_AB-C_d1-2_B_1_A_Ring_Overview_2.jpg"])
        self.assertEqual(sorted(p["file"] for p in json.loads(files["data.json"])["pictures"]), names)
        self.assertEqual({p["id"]: files[p["file"]] for p in json.loads(files["data.json"])["pictures"]},
                         {one: drawn + b"1", two: drawn + b"2"})
        everything = b"".join(files.values())
        for secret in (b"Keep quiet", quiet.encode(), b"saved_pictures"):
            self.assertNotIn(secret, everything)
        self.assertNotIn("pictures", self.get().json)
        r = self.http.post(f"/api/system/{SECRET}/resources{both}", data={"map": (io.BytesIO(PNG), "x"), "preview": (io.BytesIO(PNG), "x"), one: (io.BytesIO(drawn), "x")})
        self.assertEqual(r.status_code, 400)        # one is missing: say so, don't pack without it

    def test_a_preview_never_holds_a_picture(self):
        id_ = self.mark().json["id"]
        q = f"?detail=preview&pictures={id_}"
        files = self.package(q, **{id_: self.JPG})
        self.assertEqual(sorted(files), ["data.json", "places.csv", "preview.png"])
        self.assertEqual(json.loads(files["data.json"])["full_adds"], ["pictures"])
        self.assertNotIn(b"Overview", b"".join(files.values()))

    def test_shots_taken_in_space_can_be_marked(self):
        shot = {"event": "Screenshot", "timestamp": "2026-12-26T10:00:00Z", "Filename": "\\ED_Pictures\\a.bmp", "System": SECRET, "Body": RING}
        lines = [shot, {**shot, "timestamp": "2026-12-26T10:01:00Z", "System": "Home"}, {**shot, "timestamp": "2026-12-26T10:02:00Z", "Filename": "gone.bmp"}]
        (self.tmp / "Journal.2026-12-26T100000.01.log").write_text("\n".join(json.dumps(x, separators=(",", ":")) for x in lines), encoding="utf-8")
        folder = self.tmp / "shots"
        folder.mkdir(exist_ok=True)
        (folder / "a.bmp").write_bytes(b"BM")
        os.utime(folder / "a.bmp", (surface_position._epoch(shot["timestamp"]),) * 2)
        self.assertEqual(self.http.get(self.PATH).json["shots"], [{"at": "2026-12-26T10:00:00Z", "body": RING}])
        self.assertEqual(self.http.get("/api/mining/shot?at=2026-12-26T10:00:00Z").data, b"BM")
        self.assertEqual(self.http.get("/api/mining/shots").json["shots"], [])     # the deposit tools still need a position

    def test_a_cell_cannot_become_a_formula(self):
        self.assertEqual(system_export._cell("=1+1"), "'=1+1")
        self.assertEqual(system_export._cell(-3.5), -3.5)

    def test_an_unmined_hotspot_does_not_lift_a_mined_place(self):
        m = lambda name, tons, hotspots, price: {"name": name, "tons": tons, "hotspots": hotspots, "price": price}
        p = lambda *minerals: {"label": "proven", "minerals": list(minerals), "lead": 0, "locations": 0,
                               "distance_ls": 1, "body": "x"}
        cheap, rich = p(m("Alexandrite", 0, 1, 205143), m("Tritium", 40, 0, 51294)), p(m("Monazite", 1175, 0, 195083))
        self.assertLess(system_export.order(rich), system_export.order(cheap))

    def test_the_ore_that_came_out_leads(self):
        rows = [{"name": "Low Temp. Diamonds", "price": 96438, "tons": 5, "hotspots": 0},
                {"name": "Tritium", "price": 51294, "tons": 827, "hotspots": 2},
                {"name": "Alexandrite", "price": 205143, "tons": 0, "hotspots": 1}]
        self.assertEqual([m["name"] for m in sorted(rows, key=system_export._worth)],
                         ["Tritium", "Low Temp. Diamonds", "Alexandrite"])

    def test_system_list(self):
        d = self.http.get("/api/mining/systems").json
        self.assertEqual([s["system"] for s in d["systems"]], [SECRET])     # an unprobed ring alone isn't enough
        s = d["systems"][0]
        self.assertEqual((s["distance_ly"], s["best"], s["locations"], s["deposits"], s["unprobed_rings"]),
                         (30.0, "proven", 49, 1, 1))
        self.assertEqual(s["counts"], {"proven": 1, "detected": 1, "possible": 2, "tried": 0})
        self.assertEqual(s["minerals"][0]["name"], "Monazite")


if __name__ == "__main__":
    unittest.main()
