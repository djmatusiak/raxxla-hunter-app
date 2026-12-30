"""system_export.py — one system's mining resources, packed up for someone else.

System Info's Resource export: where to mine in a system, best first, and how
sure that is. Pure functions over the parsed model (no journal I/O, no network).

LABELS
    proven    ore was refined there.
    detected  a ring probe or a deposit scan named the mineral.
    possible  mining locations nobody has tried, or a ring nobody has probed.
              A body scan gives the number of locations and never what they hold.
    tried     the Rhino was out there and nothing was refined.

TWO VERSIONS
    full      everything. Coordinates of saved deposits only when asked for,
              since a mapped deposit can be worth more than the rest together.
    preview   for before payment. Built from an allow-list, never by removing
              fields, so a field added later can't leak. Exact figures become
              bands and the map is left out: a system's layout, or a ring's exact
              hotspot counts, can be looked up in a public database.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile

import bio_values
import trading_reference
from parser import material_grade

# Lighthouse reads these files. Any change to a field another program could rely
# on needs a new VERSION and a line in docs/export-format.md.
FORMAT, VERSION = "raxxla-hunter/system-resources", 2
LABELS = ("proven", "detected", "possible", "tried")
PREVIEW_MINERALS = 3
SECTIONS = ("deposits", "biology", "materials", "notes", "pictures", "survey")      # switched on one by one, per client
SURVEY_FIELDS = ("mineral", "density", "amount", "surveyed_on", "landing", "hazards")


def mineral(name: str | None) -> str:
    """One spelling per mineral, whichever way the journal or a person wrote it."""
    name = " ".join((name or "").split())
    return trading_reference.canonical_commodity(name) or (name.title() if name.islower() else name)


def _short(system: str, body: str) -> str:
    return body[len(system):].strip() or body if body.startswith(system) else body


def _minerals(tons: dict | None, hotspots: list | None, scanned: list, prices: dict) -> list[dict]:
    got: dict[str, dict] = {}

    def entry(name):
        name = mineral(name)
        return got.setdefault(name, {"name": name, "tons": 0, "hotspots": 0, "price": prices.get(name)})
    for h in hotspots or []:
        if h.get("commodity"):
            entry(h["commodity"])["hotspots"] += h.get("count") or 1
    for name in scanned:
        entry(name)
    for name, t in (tons or {}).items():
        if t:
            entry(name)["tons"] += t
    return sorted(got.values(), key=_worth)


def _label(minerals: list[dict], tried: bool) -> str:
    if any(m["tons"] for m in minerals):
        return "proven"
    return "detected" if minerals else "tried" if tried else "possible"


def _why(p: dict) -> str:
    """The one line that says why a place is on the list."""
    if p["label"] == "proven":
        m = max(p["minerals"], key=lambda m: ((m["price"] or 0) * m["tons"], m["tons"]))
        return f"{m['tons']:,} t of {m['name']} mined here"
    if p["label"] == "detected":
        return f"{p['minerals'][0]['name']} found by {'a ring probe' if p['kind'] == 'ring' else 'a deposit scan'}"
    if p["label"] == "tried":
        return "Driven on, nothing mined"
    if p["kind"] == "ring":
        return "Not probed, minerals unknown"
    if p["lead"] == 2:
        return "Untried. Rocky with metallic magma, where Monazite turns up more often"
    if p["lead"] == 1:
        return "Untried. Has metallic magma"
    return "Untried, minerals unknown"


def _outline(shape: dict) -> dict | None:
    """The traced shape, ready to draw: metres east and north of `origin`."""
    if not shape.get("outline"):
        return None
    check = shape.get("check") or {}
    return {"origin": shape["anchor"], "points": shape["outline"], "holes": shape.get("holes") or [],
            "rigs": (shape.get("layout") or {}).get("spots") or [],
            "doubts": [text for yes, text in (
                (shape.get("clipped"), "the real deposit is bigger"), (shape.get("stale"), "a rig was marked again since"),
                (check.get("lean_deg") is None and check.get("state") != "ok", "size not confirmed")) if yes]}


def _deposit(d: dict, ore: dict) -> dict:
    """A saved deposit as the buyer gets it. Your notes and verdict stay yours."""
    shape = d.get("shape") or {}
    return {"uid": d["uid"], "name": d["name"], "location_no": d.get("location_no"), "lat": d["lat"], "lon": d["lon"],
            "span_m": shape.get("longest_m"), "area_m2": shape.get("area_m2"),
            "rigs": (shape.get("layout") or {}).get("at") or [], "outline": _outline(shape), "picture": None,
            "survey": {k: d["survey"][k] for k in SURVEY_FIELDS if d["survey"].get(k)},
            "tons": {mineral(k): v for k, v in (ore.get("tons_by_commodity") or {}).items()}}


def for_squad(d: dict) -> dict:
    """A deposit as your squad gets it on Lighthouse: the map of it. What you mined, your
    survey notes, your own notes and your verdict stay here."""
    shape = d.get("shape") or {}
    return {"body": d.get("body"), "name": d["name"], "lat": d["lat"], "lon": d["lon"], "mineral": (d.get("survey") or {}).get("mineral"),
            "location_no": d.get("location_no"), "span_m": shape.get("longest_m"), "area_m2": shape.get("area_m2"),
            "rigs": (shape.get("layout") or {}).get("at") or [], "outline": _outline(shape),
            "fit": {k: shape["layout"].get(k) for k in ("spacing_m", "margin_m", "certain")} if shape.get("layout") else None}


def _worth(m: dict) -> tuple:
    """What was mined first, by the credits of it; then what sells for most."""
    return (-(m["price"] or 0) * m["tons"], -(m["price"] or 0), -m["tons"], -m["hotspots"], m["name"])


def order(p: dict) -> tuple:
    """Surest first. Mined places then go by what came out of them, at average
    prices; the rest by the mineral that sells for most, then the most of it."""
    mined = sum((m["price"] or 0) * m["tons"] for m in p["minerals"])
    top = p["minerals"][0] if p["minerals"] else {"price": 0, "tons": 0, "hotspots": 0}
    far = p["distance_ls"]
    return (LABELS.index(p["label"]), -mined, -(top["price"] or 0), -top["tons"], -top["hotspots"],
            -p["lead"], -p["locations"], far is None, far or 0, p["body"])


def places(name: str, rec: dict, bodies: list[dict], sessions: list[dict], hotspots: list[dict],
           deposits: list[dict], ore: dict, prices: dict) -> list[dict]:
    """Every body and ring worth a look, ranked. `bodies` is
    mining_bodies.build()["bodies"]; `prices` is credits per ton by mineral."""
    records = [b for b in (rec.get("bodies") or {}).values() if b.get("name")]
    out = []
    for b in bodies:
        if b["system"] != name or not b["body"]:
            continue
        saved = [d for d in deposits if d["body"] == b["body"] and d["verdict"] != "dud"]
        found = _minerals((b.get("result") or {}).get("tons_by_commodity"), None,
                          [d["survey"]["mineral"] for d in saved if d["survey"].get("mineral")], prices)
        out.append({
            "kind": "planet", "body": b["body"], "name": _short(name, b["body"]), "type": b["planet_class"],
            "minerals": found, "label": _label(found, b["status"] == "surveyed"), "lead": b["lead"],
            "locations": b["locations"], "gravity_g": b["gravity_g"], "distance_ls": b["distance_ls"],
            "volcanism": b["volcanism"], "reserve": None, "last_visit": b["last_visit"],
            "deposits": [_deposit(d, ore.get(d["uid"]) or {}) for d in saved]})

    rings = {}
    for b in records:
        for r in b.get("rings") or []:
            if r.get("name") and not r["name"].endswith("Belt"):
                rings[r["name"]] = {"type": r.get("class"), "parent": b, "hotspots": [], "tons": {}, "last": None}
    blank = {"type": None, "parent": {}, "hotspots": [], "tons": {}, "last": None}
    for h in sorted(hotspots, key=lambda h: h.get("timestamp") or ""):      # the last probe wins
        if h.get("system_address") == rec.get("system_address") and h.get("body"):
            r = rings.setdefault(h["body"], {**blank, "tons": {}})
            r["hotspots"], r["last"] = h.get("hotspots") or [], h.get("timestamp")
    for s in sessions:
        if s.get("system") == name and s.get("ring") and not s.get("surface"):
            r = rings.setdefault(s["ring"], {**blank, "tons": {}})
            for k, t in (s.get("tons_by_commodity") or {}).items():
                r["tons"][k] = r["tons"].get(k, 0) + t
            r["last"] = max(r["last"] or "", s.get("started_at") or "") or None
    for ring, r in rings.items():
        parent = r["parent"] or max((b for b in records if ring.startswith(b["name"] + " ")),
                                    key=lambda b: len(b["name"]), default={})
        found = _minerals(r["tons"], r["hotspots"], [], prices)
        out.append({
            "kind": "ring", "body": ring, "name": _short(name, ring), "type": f"{r['type']} ring" if r["type"] else "Ring",
            "minerals": found, "label": _label(found, False), "lead": 0, "locations": 0, "gravity_g": None,
            "distance_ls": parent.get("distance_ls"), "volcanism": None, "reserve": parent.get("reserve_level"),
            "last_visit": r["last"], "deposits": []})

    out.sort(key=order)
    for i, p in enumerate(out, 1):
        p["rank"], p["why"] = i, _why(p)
    return out


def _map(name: str, rec: dict, ranked: list[dict]) -> list[dict]:
    """Every scanned star, planet and moon, and what it circles."""
    records = [b for b in (rec.get("bodies") or {}).values()
               if b.get("name") and b.get("id") is not None and "Belt Cluster" not in b["name"]
               and not b["name"].endswith(" Ring")]      # a probed ring is on its planet
    known, out = {b["id"] for b in records}, []
    for b in records:
        up = [next(iter(p.items())) for p in b.get("parents") or [] if p]
        planet = next((i for kind, i in up if kind != "Null"), None) if next(
            (kind for kind, _ in up if kind != "Null"), None) == "Planet" else None
        out.append({
            "id": b["id"], "name": _short(name, b["name"]), "star": bool(b.get("star_type")),
            "type": b.get("star_type") or b.get("planet_class"), "distance_ls": b.get("distance_ls"),
            "radius_m": b.get("radius"), "orbits": planet if planet in known else None,
            "around": next((i for kind, i in up if kind == "Star" and i in known), None),
            "ranks": [p["rank"] for p in ranked if p["body"] == b["name"] or (
                p["kind"] == "ring" and p["body"].rsplit(" ", 2)[0] == b["name"])]})
    return sorted(out, key=lambda b: (b["distance_ls"] or 0, b["id"]))


def _band(value: float | None, steps: tuple, unit: str = "") -> str | None:
    if value is None:
        return None
    low = 0
    for high in steps:
        if value <= high:
            return f"{low + 1:,}–{high:,}{unit}" if low else f"Up to {high:,}{unit}"
        low = high
    return f"Over {low:,}{unit}"


def _preview_place(p: dict) -> dict:
    shown = [{"name": m["name"], "tons": m["tons"], "price": m["price"]} for m in p["minerals"][:PREVIEW_MINERALS]]
    g = p["gravity_g"]
    return {"rank": p["rank"], "kind": p["kind"], "label": p["label"], "type": p["type"], "why": p["why"],
            "minerals": shown,
            "locations": _band(p["locations"] or None, (5, 10, 20)),
            "gravity": None if g is None else "Low" if g < 0.3 else "Medium" if g < 1 else "High",
            "distance": _band(p["distance_ls"], (1000, 5000, 20000, 100000), " ls"),
            "mapped_deposits": len(p["deposits"])}


def _full_place(p: dict) -> dict:
    return {**{k: v for k, v in p.items() if k != "lead"}, "mapped_deposits": len(p["deposits"]),
            "deposits": [{"id": d["uid"], **{k: v for k, v in d.items() if k != "uid"}} for d in p["deposits"]]}


def choices(ranked: list[dict]) -> list[dict]:
    """The saved deposits there are to pick from. For your own page, never the file."""
    return [{"uid": d["uid"], "name": d["name"], "place": p["name"], "tons": d["tons"], "outlined": bool(d["span_m"])}
            for p in ranked for d in p["deposits"]]


def build(name: str, rec: dict, ranked: list[dict], *, preview: bool, picked: set[str], extras: dict[str, list],
          seller: str | None, today: str, priced_on: str | None) -> dict:
    """The document a client gets. A saved deposit that isn't in `picked` leaves
    no trace in it, not even in a count. `extras` holds the sections switched
    on; a preview only names them."""
    ranked = [{**p, "deposits": [d for d in p["deposits"] if d["uid"] in picked]} for p in ranked]
    rows = [_preview_place(p) if preview else _full_place(p) for p in ranked]
    summary: dict[str, dict] = {}
    for p in rows:
        for m in p["minerals"]:
            s = summary.setdefault(m["name"], {"name": m["name"], "price": m["price"], "places": 0, "tons": 0})
            s["places"] += 1
            s["tons"] += m["tons"]
    doc = {"format": FORMAT, "version": VERSION, "detail": "preview" if preview else "full",
           "exported_on": today, "surveyor": seller, "priced_on": priced_on,
           "counts": {k: sum(p["label"] == k for p in rows) for k in LABELS},
           "minerals": sorted(summary.values(), key=lambda m: (-(m["price"] or 0), m["name"])), "places": rows}
    if preview:
        return {**doc, "from_sol": _band(rec.get("dist_from_sol"), (100, 500, 1000, 5000, 20000), " ly"),
                "full_adds": [k for k in SECTIONS if extras.get(k)]}
    return {**doc,
            "system": {"name": name, "address": rec.get("system_address"), "position": rec.get("star_pos"),
                       "from_sol_ly": rec.get("dist_from_sol"), "body_count": rec.get("body_count"),
                       "all_bodies_found": bool(rec.get("fully_fss"))},
            "map": _map(name, rec, ranked), **{k: extras[k] for k in SECTIONS[1:] if k in extras}}


def system_row(name: str, rec: dict, ranked: list[dict], distance_ly: float | None) -> dict | None:
    """One line of the system list, or None when all it has is unprobed rings:
    most systems have those."""
    worth = [p for p in ranked if p["kind"] == "planet" or p["minerals"]]
    if not worth:
        return None
    found: dict[str, dict] = {}
    for p in worth:
        for m in p["minerals"]:
            f = found.setdefault(m["name"], {"name": m["name"], "price": m["price"], "tons": 0, "hotspots": 0, "places": 0})
            f["tons"] += m["tons"]
            f["hotspots"] += m["hotspots"]
            f["places"] += 1
    return {"system": name, "distance_ly": distance_ly, "best": worth[0]["label"],
            "counts": {k: sum(p["label"] == k for p in worth) for k in LABELS},
            "unprobed_rings": len(ranked) - len(worth),
            "minerals": sorted(found.values(), key=_worth),
            "locations": sum(p["locations"] for p in worth), "lead": max(p["lead"] for p in worth),
            "deposits": sum(len(p["deposits"]) for p in worth), "all_bodies_found": bool(rec.get("fully_fss"))}


# --- the extra sections ---

def biology(name: str, rec: dict) -> list[dict]:
    """Per body, what grows there and how well you know it. Values are the base
    price of a sample; the first-logged bonus may already be yours."""
    out = []
    for b in _by_distance(rec):
        organic, found = b.get("organic") or {}, []
        for genus in sorted({*organic, *(b.get("genera_present") or [])}):
            o = organic.get(genus) or {}
            status = "sampled" if o.get("analyse") else "seen" if o else "probe only"
            found += [{"name": s, "status": status, "value": bio_values.SPECIES_VALUE.get(s)}
                      for s in o.get("species") or [genus]]
        unknown = max(0, (b.get("biological_count") or 0) - len({*organic, *(b.get("genera_present") or [])}))
        if found or unknown:
            out.append({"body": b["name"], "name": _short(name, b["name"]), "found": found, "unidentified": unknown})
    return out


def materials(name: str, rec: dict, sessions: list[dict]) -> list[dict]:
    """Per body, the raw materials you found, from the rigs and from rocks and
    crystals, then the ones its scan says rocks can hold that you haven't picked
    up from one. The scan doesn't predict what rigs bring up: the author's found
    materials that weren't in it at all."""
    got: dict[str, dict] = {}
    for s in sessions:
        if s.get("system") == name and s.get("body"):
            g = got.setdefault(s["body"], {"rigs": {}, "rocks": {}, "tons": 0})
            g["tons"] += s.get("tons") or 0
            rocks = s.get("rock_materials") or {}
            for k, n in (s.get("raw_materials") or {}).items():
                for source, amount in (("rocks", rocks.get(k, 0)), ("rigs", n - rocks.get(k, 0))):
                    if amount:
                        g[source][k.title()] = g[source].get(k.title(), 0) + amount

    def most(tally):
        return dict(sorted(tally.items(), key=lambda kv: (-kv[1], kv[0])))
    out = []
    for b in _by_distance(rec):
        g = got.get(b["name"]) or {"rigs": {}, "rocks": {}, "tons": 0}
        suspected = [{"name": m["name"].title(), "percent": round(m["percent"], 1), "grade": m.get("grade")}
                     for m in b.get("materials") or [] if m.get("name") and m.get("percent") is not None
                     and m["name"].title() not in g["rocks"]]
        sites = b.get("geological_count") or 0
        if suspected or g["rigs"] or g["rocks"] or sites:
            out.append({"body": b["name"], "name": _short(name, b["name"]), "geological_sites": sites,
                        "rigs": most(g["rigs"]), "rocks": most(g["rocks"]),
                        "rigs_per_100_t": round(100 * sum(g["rigs"].values()) / g["tons"], 1) if g["tons"] and g["rigs"] else None,
                        "suspected": sorted(suspected, key=lambda m: (-(m["grade"] or 0), -m["percent"]))})
    return out


def noted(name: str, rec: dict, notes: dict[str, str]) -> list[dict]:
    order = [b["name"] for b in _by_distance(rec)]
    return [{"body": b, "name": _short(name, b), "text": notes[b]}
            for b in sorted(notes, key=lambda b: (order.index(b) if b in order else len(order), b))]


def subjects(rec: dict, ranked: list[dict]) -> list[str]:
    """What a picture can be of: every planet and moon, each with its rings."""
    rings = [r["name"] for b in _by_distance(rec) for r in b.get("rings") or [] if r.get("name")]
    rings += [p["body"] for p in ranked if p["kind"] == "ring" and p["body"] not in rings]
    out = []
    for b in _by_distance(rec):
        if "Belt Cluster" not in b["name"] and b["name"] not in rings and not b["name"].endswith(" Ring"):
            out += [] if b.get("star_type") else [b["name"]]
            out += sorted(r for r in rings if r.rsplit(" ", 2)[0] == b["name"])
    return out + [r for r in rings if r not in out]


def pictured(name: str, pictures: list[dict]) -> list[dict]:
    """Marked pictures as the client gets them, each with its path in the zip."""
    out, used = [], set()
    for p in pictures:
        base = path = "pictures/" + _file_name(" ".join(filter(None, (p["body"], p["title"]))))
        n = 1
        while path in used:
            n += 1
            path = f"{base}_{n}"
        used.add(path)
        out.append({"id": p["id"], "body": p["body"], "name": _short(name, p["body"]), "title": p["title"], "file": f"{path}.jpg", "marks": p["marks"]})
    return out


def _by_distance(rec: dict) -> list[dict]:
    return sorted((b for b in (rec.get("bodies") or {}).values() if b.get("name")),
                  key=lambda b: (b.get("distance_ls") or 0, b["name"]))


# --- the file ---------------------------------------------------------------

def _cell(v):
    """Text a spreadsheet can't mistake for a formula."""
    return f"'{v}" if isinstance(v, str) and v[:1] in "=+-@\t\r" else v


def _csv(header: list[str], rows: list[list]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(header)
    w.writerows([["" if v is None else _cell(v) for v in r] for r in rows])
    return buf.getvalue().encode("utf-8-sig")       # Excel needs the mark to read accents


def places_csv(doc: dict) -> bytes:
    def found(p):
        return "; ".join(m["name"] + (f" {m['tons']:,} t" if m["tons"] else "")
                         + (f" {m['hotspots']} hotspot{'s' if m['hotspots'] != 1 else ''}" if m.get("hotspots") else "")
                         for m in p["minerals"])
    if doc["detail"] == "preview":
        return _csv(["Rank", "How sure", "Kind", "Type", "Minerals", "Why", "Mining locations", "Gravity",
                     "Distance from arrival", "Mapped deposits"],
                    [[p["rank"], p["label"].title(), p["kind"].title(), p["type"], found(p), p["why"], p["locations"],
                      p["gravity"], p["distance"], p["mapped_deposits"]] for p in doc["places"]])
    return _csv(["Rank", "System", "Place", "How sure", "Kind", "Type", "Minerals", "Why", "Mining locations", "Gravity (g)",
                 "Distance from arrival (ls)", "Volcanism", "Reserve", "Mapped deposits", "Last visit (UTC)"],
                [[p["rank"], doc["system"]["name"], p["body"], p["label"].title(), p["kind"].title(), p["type"], found(p),
                  p["why"], p["locations"] or None, p["gravity_g"], None if p["distance_ls"] is None else round(p["distance_ls"]),
                  p["volcanism"], p["reserve"], p["mapped_deposits"], (p["last_visit"] or "")[:10]] for p in doc["places"]])


def deposits_csv(doc: dict) -> bytes | None:
    rows = [[p["body"], d["name"], d["location_no"], d["lat"], d["lon"], d["span_m"], d["area_m2"],
             *([round(v, 6) for r in d["rigs"] for v in r[:2]] + [None] * 12)[:12],
             *(d["survey"].get(k) for k in SURVEY_FIELDS), "; ".join(f"{k} {v:,} t" for k, v in d["tons"].items())]
            for p in doc["places"] for d in p.get("deposits") or []]
    return _csv(["Body", "Deposit", "Mining location", "Latitude", "Longitude", "Across (m)", "Area (m2)",
                 *(f"Rig {c} {v}" for c in "ABCDEF" for v in ("latitude", "longitude")), "Scanned mineral", "Density", "Mineral Amount", "Read on (UTC)",
                 "Landing", "Hazards", "Mined"], rows) if rows else None


def extra_csvs(doc: dict) -> dict[str, bytes]:
    out = {}
    if rows := [[b["body"], f["name"], f["status"].title(), f["value"]] for b in doc.get("biology") or [] for f in b["found"]] \
            + [[b["body"], f"{b['unidentified']} not identified", None, None] for b in doc.get("biology") or [] if b["unidentified"]]:
        out["biology.csv"] = _csv(["Body", "Species", "How known", "Base value (Cr)"], rows)
    rows = []
    for b in doc.get("materials") or []:
        sites = b["geological_sites"]
        for source, tally in (("Mining rigs", b["rigs"]), ("Rocks and crystals", b["rocks"])):
            rows += [[b["body"], k, material_grade(k), "Found", source, n, None, sites] for k, n in tally.items()]
        rows += [[b["body"], m["name"], m["grade"], "Suspected", "Planet scan", None, m["percent"], sites] for m in b["suspected"]]
        if not (b["rigs"] or b["rocks"] or b["suspected"]):
            rows.append([b["body"], *[None] * 6, sites])
    if rows:
        out["materials.csv"] = _csv(["Body", "Material", "Grade", "How known", "Source", "Collected", "Share in the scan (%)", "Geological sites"], rows)
    if rows := [[n["body"], n["text"]] for n in doc.get("notes") or []]:
        out["notes.csv"] = _csv(["Body", "Note"], rows)
    return out


def _file_name(text: str) -> str:
    return re.sub(r"[^\w-]+", "_", text).strip("_")


def add_deposit_pictures(doc: dict, pictures: dict[str, bytes]) -> dict[str, bytes]:
    """{path in the zip: picture}, named after the deposit rather than its id.
    Writes each path into the document, so a reader can tell whose it is."""
    out: dict[str, bytes] = {}
    for p in doc["places"]:
        for d in p["deposits"]:
            if d["id"] in pictures:
                base = path = "deposits/" + _file_name(f"{p['body']} {d['name']}")
                n = 1
                while f"{path}.png" in out:
                    n += 1
                    path = f"{base}_{n}"
                d["picture"] = f"{path}.png"
                out[d["picture"]] = pictures[d["id"]]
    return out


def contents(doc: dict, png: bytes) -> dict[str, bytes]:
    """{path: file} for one version: its picture, its lists and its data."""
    files = {"map.png" if doc["detail"] == "full" else "preview.png": png, "places.csv": places_csv(doc)}
    if rows := deposits_csv(doc):
        files["deposits.csv"] = rows
    return {**files, **extra_csvs(doc), "data.json": json.dumps(doc, indent=1, ensure_ascii=False).encode("utf-8")}


def package(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, content in files.items():
            z.writestr(path, content)
    return buf.getvalue()
