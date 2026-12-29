"""Canonn / GEC known-location catalog — the galaxy's map of points of interest.

Where [signals.py] only classifies signals from the commander's *own* journal
(a Guardian ruin exists to the app only after he's flown there), this module is
the *community's* known-locations map: every Guardian ruin, Thargoid structure,
tourist beacon, Canonn listening post, and GEC scenic site the community has
catalogued. Sourced from Canonn and the Galactic Exploration Catalog, ingested
once into ``data/catalog.db`` (see scripts/import_*.py to refresh).

Lookups are pure-local — no per-jump network calls. Systems are matched by
normalized name (universal across all tables) with a SystemAddress cross-check
where the catalog carries one, so a system record with either a name or an id64
resolves its POIs.
"""
from __future__ import annotations

import re
import sqlite3
import threading
from pathlib import Path
from typing import NamedTuple

from config import CFG

CATALOG_DB = CFG.catalog_db

# Human labels for the POI kinds we surface as badges.
KIND_LABELS = {
    "guardian": "Guardian",
    "thargoid": "Thargoid",
    "tourist_beacon": "Tourist Beacon",
    "listening_post": "Listening Post",
    "scenic": "GEC Scenic",
}


def _norm(name: str | None) -> str:
    """Normalize a system name for matching: upper-case, single-spaced, trimmed.

    The Guardian-ruins import stored names upper-cased ('SYNUEFE XR-H D11-102'),
    so a case-insensitive key is required to join it against journal/cache names."""
    return re.sub(r"\s+", " ", (name or "").strip()).upper()


class _Index(NamedTuple):
    """One loaded catalog, published whole.

    by_name: normalized-name -> list[POI dict]; by_addr: id64 -> same lists;
    systems: normalized-name -> {name, system_address}, one representative row
    per system, so callers can resolve a routable coordinate (id64 decode).
    """
    by_name: dict[str, list[dict]]
    by_addr: dict[int, list[dict]]
    systems: dict[str, dict]


# The live snapshot, or None until first use / after invalidate(). Built in
# private and swapped in with one assignment, and every reader works from the
# snapshot `_ensure()` hands back rather than re-reading the global. The server
# is threaded and a page load fires ~8 requests at once: the old loader
# published empty dicts *first* and filled them in place, so a request landing
# mid-load either crashed iterating a dict that was still growing ("dictionary
# changed size during iteration" -> /api/dashboard 500) or silently got a
# partial catalog — POI badges missing, no error anywhere.
_index: _Index | None = None
_load_lock = threading.Lock()


def _add(idx: _Index, name, addr, poi) -> None:
    key = _norm(name)
    if not key:
        return
    idx.by_name.setdefault(key, []).append(poi)
    if addr:
        idx.by_addr.setdefault(int(addr), []).append(poi)
    entry = idx.systems.setdefault(key, {"name": name, "system_address": None})
    if addr and not entry["system_address"]:
        entry["system_address"] = int(addr)


def _load() -> _Index:
    idx = _Index({}, {}, {})
    if not CATALOG_DB.exists():
        return idx
    conn = sqlite3.connect(f"file:{CATALOG_DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        # Guardian ruins + Thargoid structures
        for r in conn.execute("SELECT * FROM xeno_sites"):
            kind = "guardian" if (r["category"] or "").lower() == "guardian" else "thargoid"
            label = r["entry_name"] or KIND_LABELS[kind]
            if r["site_type"]:
                label = f"{label} ({r['site_type']})"
            _add(idx, r["system_name"], r["system_address"],
                 {"kind": kind, "label": label, "body": r["body"], "detail": None, "url": None})

        # Tourist beacons
        for r in conn.execute("SELECT * FROM tourist_beacons"):
            _add(idx, r["system_name"], r["system_address"],
                 {"kind": "tourist_beacon", "label": r["signal_name"] or "Tourist Beacon",
                  "body": None, "detail": None, "url": None})

        # GEC scenic sites. Carry the GEC category + id so the boxel-survey layer
        # can colour POIs per category (Green Gas Giants, Nebulae, …) rather than
        # flattening every catalogue entry to a single "scenic" badge.
        for r in conn.execute("SELECT * FROM scenic_sites"):
            _add(idx, r["system_name"], r["system_address"],
                 {"kind": "scenic", "label": r["name"] or "Scenic Site",
                  "body": None, "detail": r["summary"], "url": r["poi_url"],
                  "region": r["region"], "category": r["category"], "gec_id": r["gec_id"],
                  # The community's own rating — the whole point of a curated
                  # catalogue. `rare` is the GEC staff "genuinely rare" flag.
                  "stars": r["avg_stars"] if "avg_stars" in r.keys() else None,
                  "votes": r["votes"] if "votes" in r.keys() else None,
                  "rare": bool(r["rare"]) if "rare" in r.keys() else False})

        # Canonn listening posts / background sites (name-only join)
        for r in conn.execute("SELECT * FROM background_sites"):
            _add(idx, r["system_name"], None,
                 {"kind": "listening_post", "label": r["notes"] or r["category"] or "Listening Post",
                  "body": r["body"], "detail": None, "url": None})
    finally:
        conn.close()
    return idx


def _ensure() -> _Index:
    """The current catalog snapshot, loading it once if needed.

    Callers must use the returned snapshot, not the module global: an
    `invalidate()` from the Settings tab can land mid-request."""
    global _index
    idx = _index
    if idx is not None:
        return idx
    with _load_lock:
        if _index is None:          # another request may have loaded it while we waited
            _index = _load()
        return _index


def invalidate() -> None:
    """Drop the in-memory catalog so the next lookup re-reads catalog.db.

    Without this, a Settings-tab update/rebuild rewrites the file on disk but
    a long-running server keeps serving whatever snapshot _load() first took —
    silently, with no error and no stale-data indicator anywhere in the UI.
    Requests already holding the old snapshot finish on it; that's fine."""
    global _index
    _index = None


def sites_for(name: str | None, system_address: int | None = None) -> list[dict]:
    """All catalogued POIs for a system, matched by name (with id64 cross-check).

    De-duplicated: a POI found via both keys is returned once."""
    idx = _ensure()
    found = list(idx.by_name.get(_norm(name), []))
    if system_address:
        for poi in idx.by_addr.get(int(system_address), []):
            if poi not in found:
                found.append(poi)
    return found


def kinds_for(name: str | None, system_address: int | None = None) -> list[str]:
    """The distinct POI kinds present in a system — for at-a-glance badges."""
    seen: list[str] = []
    for poi in sites_for(name, system_address):
        if poi["kind"] not in seen:
            seen.append(poi["kind"])
    return seen


def scenic_addr_index() -> dict[int, list[dict]]:
    """id64 -> scenic POIs at that system, for boxel-containment overflow.

    Lets the boxel survey surface a catalogued POI that sits *beyond* the
    roster contiguous numbering has proven — a published POI is itself proof
    its system exists, even in a cube you've never flown to."""
    idx = _ensure()
    return {addr: [p for p in pois if p["kind"] == "scenic"]
            for addr, pois in idx.by_addr.items()
            if any(p["kind"] == "scenic" for p in pois)}


def scenic_categories() -> list[str]:
    """Every distinct GEC category present in the catalogue, most-common first.

    Feeds the boxel-survey viewer's category-facet chips so they reflect what
    the local catalogue actually holds (stable across boxels), rather than a
    hard-coded taxonomy that could drift from a re-import."""
    idx = _ensure()
    counts: dict[str, int] = {}
    for pois in idx.by_name.values():
        for poi in pois:
            if poi["kind"] == "scenic" and poi.get("category"):
                counts[poi["category"]] = counts.get(poi["category"], 0) + 1
    return [c for c, _ in sorted(counts.items(), key=lambda kv: -kv[1])]


def catalog_systems(known_systems: dict | None = None) -> list[dict]:
    """Every catalogued POI system with a resolved position, for routing/gap work.

    Coordinates come from our own known-systems map (real EDSM/journal coords)
    when the name matches, else from decoding the catalogue's SystemAddress
    offline. Systems with neither (e.g. name-only Guardian rows we've never
    visited) are returned with ``star_pos=None`` and can't be routed to.

    Each entry: ``{name, system_address, star_pos, kinds, poi_count, visited}``.
    """
    import id64  # local import to avoid a hard dependency at module load

    idx = _ensure()
    known_by_norm = {}
    if known_systems:
        for nm, rec in known_systems.items():
            known_by_norm[_norm(nm)] = rec

    out = []
    for key, meta in idx.systems.items():
        pois = idx.by_name.get(key, [])
        rec = known_by_norm.get(key)
        pos = rec.get("star_pos") if rec else None
        addr = meta["system_address"] or (rec.get("system_address") if rec else None)
        if pos is None and addr:
            pos = list(id64.decode_coords(int(addr)))
        visited = bool(rec and (rec.get("visits", 0) > 0 or rec.get("in_visited_cache")))
        # Best community rating among this system's POIs, so a list can lead
        # with what the community rated highest rather than by mere presence.
        stars = [p["stars"] for p in pois if p.get("stars")]
        out.append({
            "name": meta["name"],
            "system_address": addr,
            "star_pos": pos,
            "kinds": [k for k in KIND_LABELS if any(p["kind"] == k for p in pois)],
            "poi_count": len(pois),
            "visited": visited,
            "best_stars": max(stars) if stars else None,
            "rare": any(p.get("rare") for p in pois),
        })
    return out


def catalog_pois(known_systems: dict | None = None) -> list[dict]:
    """Every catalogued POI as its own row — 4,146 of them across 1,929 systems.

    `catalog_systems` returns one row per *system*, which is right for a
    denominator and wrong for a table: type, community rating and description all
    belong to the POI, not the system, so a system holding a tourist beacon and a
    5-star scenic site can't honestly report one "type" or one "rating". Here a
    system with three POIs appears three times — correctly; they are three
    different places to go.

    Position uses the same ladder as `xeno_catalog`: your own systems first (real
    coordinates), then an offline id64 decode, then the procedural name. Anything
    approximate is flagged, and anything unplaceable keeps `dist_from_sol=None`
    rather than being guessed to the top of a nearest-first sort.
    """
    import id64
    import procgen

    idx = _ensure()
    known_by_norm = {}
    if known_systems:
        for nm, rec in known_systems.items():
            known_by_norm[_norm(nm)] = rec

    out = []
    for key, meta in idx.systems.items():
        rec = known_by_norm.get(key)
        addr = meta["system_address"] or (rec.get("system_address") if rec else None)
        pos = rec.get("star_pos") if rec else None
        approx = False
        if pos is None and addr:
            try:
                pos = list(id64.decode_coords(int(addr)))
                approx = True
            except Exception:
                pos = None
        if pos is None:
            guess = procgen.position_for_name(meta["name"])
            if guess:
                pos, approx = list(guess), True
        dist = (pos[0] ** 2 + pos[1] ** 2 + pos[2] ** 2) ** 0.5 if pos else None
        visited = bool(rec and (rec.get("visits", 0) > 0 or rec.get("in_visited_cache")))

        for poi in idx.by_name.get(key, []):
            out.append({
                "system": meta["name"],
                "system_address": addr,
                "star_pos": pos,
                "pos_approx": approx,
                "dist_from_sol": round(dist, 1) if dist is not None else None,
                "visited": visited,
                "kind": poi["kind"],
                "kind_label": KIND_LABELS.get(poi["kind"], poi["kind"]),
                "label": poi.get("label"),
                "body": poi.get("body"),
                "detail": poi.get("detail"),
                "url": poi.get("url"),
                "stars": poi.get("stars"),
                "votes": poi.get("votes"),
                "rare": bool(poi.get("rare")),
            })
    return out


def xeno_catalog(known_systems: dict | None = None) -> list[dict]:
    """Community-catalogued Guardian ruins + Thargoid structures, cross-referenced
    against your visits. Distance/visited resolve where a system matches your
    known systems or the catalogue carries an id64 to decode.

    Each entry: ``{system, body, category, entry_name, site_type, visited,
    dist_from_sol}`` — the counterpart to the journal-only Non-human view.
    """
    import id64
    import procgen

    if not CATALOG_DB.exists():
        return []
    known_by_norm = {}
    if known_systems:
        for nm, rec in known_systems.items():
            known_by_norm[_norm(nm)] = rec

    conn = sqlite3.connect(f"file:{CATALOG_DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    out = []
    for r in conn.execute("SELECT * FROM xeno_sites ORDER BY category, system_name"):
        rec = known_by_norm.get(_norm(r["system_name"]))
        addr = r["system_address"] or (rec.get("system_address") if rec else None)
        pos = rec.get("star_pos") if rec else None
        approx = False
        if pos is None and addr:
            pos = list(id64.decode_coords(int(addr)))
            approx = True
        if pos is None:
            # The Guardian export carries no id64 and no coordinates, so 332 of
            # its sites read "loc unknown" until you had already been there —
            # backwards for a list of places to go. A procedural name encodes
            # its own cube, so 328 of those 332 place offline. Boxel-centre, so
            # flagged approximate.
            guess = procgen.position_for_name(r["system_name"])
            if guess:
                pos = list(guess)
                approx = True
        dist = (pos[0] ** 2 + pos[1] ** 2 + pos[2] ** 2) ** 0.5 if pos else None
        out.append({
            "system": rec["name"] if rec else r["system_name"],
            "body": r["body"],
            "category": r["category"],
            "entry_name": r["entry_name"],
            "site_type": r["site_type"],
            "visited": bool(rec and (rec.get("visits", 0) > 0 or rec.get("in_visited_cache"))),
            "star_pos": pos,
            "pos_approx": approx,
            "dist_from_sol": round(dist, 1) if dist is not None else None,
        })
    conn.close()
    return out


def xeno_systems(known_systems: dict | None = None) -> list[dict]:
    """The xeno catalogue grouped by **system** — the unit you actually fly to.

    `xeno_catalog` returns one row per structure, which is right for counting and
    wrong for reading: 2,454 rows collapse to 554 systems, and a Guardian system
    appeared three times because it genuinely holds three ruins. Flat, that reads
    as duplication; grouped, "Guardian Ruins x3 (Alpha, Gamma x2)" is the useful
    sentence — one line per place, saying what you'd find there.

    Multiplicity is preserved, not discarded: a site appearing twice in a system
    really is two structures, and the count says so.
    """
    grouped: dict[str, dict] = {}
    for s in xeno_catalog(known_systems):
        row = grouped.get(s["system"])
        if row is None:
            row = grouped[s["system"]] = {
                "system": s["system"],
                "star_pos": s.get("star_pos"),
                "pos_approx": s.get("pos_approx", False),
                "dist_from_sol": s.get("dist_from_sol"),
                "visited": s.get("visited", False),
                "categories": [],
                "bodies": [],
                "sites": {},
                "site_count": 0,
            }
        row["site_count"] += 1
        if s["category"] and s["category"] not in row["categories"]:
            row["categories"].append(s["category"])
        if s.get("body") and s["body"] not in row["bodies"]:
            row["bodies"].append(s["body"])
        # Ruin layouts (Alpha/Beta/Gamma) are the distinction worth keeping;
        # everything else is named by entry_name alone.
        label = s.get("entry_name") or s.get("site_type") or "site"
        if s.get("site_type") and s["site_type"] not in (label, None):
            label = f"{label} ({s['site_type']})"
        row["sites"][label] = row["sites"].get(label, 0) + 1

    out = []
    for row in grouped.values():
        row["sites"] = [{"label": k, "count": v}
                        for k, v in sorted(row["sites"].items(), key=lambda kv: (-kv[1], kv[0]))]
        row["summary"] = " · ".join(
            f"{s['label']}{f' ×{s["count"]}' if s['count'] > 1 else ''}" for s in row["sites"])
        out.append(row)
    out.sort(key=lambda r: (r["dist_from_sol"] is None, r["dist_from_sol"] or 0))
    return out


def summary_counts() -> dict:
    """Catalog totals per kind — for the stats panel."""
    idx = _ensure()
    counts: dict[str, int] = {}
    systems: set[str] = set()
    for key, pois in idx.by_name.items():
        systems.add(key)
        for poi in pois:
            counts[poi["kind"]] = counts.get(poi["kind"], 0) + 1
    counts["systems_with_poi"] = len(systems)
    return counts


# --------------------------------------------------------------------------
# Green Gas Giants (edGGG catalog)
# --------------------------------------------------------------------------
# GGGs are a *rendering bug*, not a body class: the gas-giant colour algorithm
# leaves certain planets at the default bright green. No Scan field marks one,
# and the water-based-life variant does not even get a codex entry (that slot
# is bugged). Most can now be *predicted* from Scan density and temperature —
# that lives in ggg_predict / dashboard.green_predicted. This is the catalog
# half: what commanders have actually reported.
#
# 65 exist in the whole galaxy. That makes it the sharpest collection target
# the app has: a real denominator, individually named and photographed.

# What the game calls a green gas giant when it fires a codex entry for one.
_GGG_CODEX_NAME = "green gas giant"


def green_gas_giants(known_systems: dict | None = None,
                     codex_entries=None) -> list[dict]:
    """Every catalogued Green Gas Giant, flagged with whether you've been —
    unioned with any the commander has **confirmed themselves**.

    Sorted unvisited-first so the list reads as a to-do rather than a trophy
    shelf; within that, by discovery order (GGG #1 first).

    **A `CodexEntry` does identify one.** This module long asserted that no
    journal event could, which was half right and cost us a real capability: a
    *Scan* carries nothing that distinguishes a green giant, but the codex fires
    ``Green gas giant (Astronomical Bodies)`` the moment you FSS it. Proven in a
    live save on 2026-07-21 at Blu Thua IS-B c13-6 — the entry landed in the
    journal seconds after the FSS, and the in-game codex logged it as CONFIRMED.

    That matters beyond bookkeeping: a green giant you confirm which the edGGG
    catalogue doesn't list is a **new discovery worth reporting**, and a pure
    catalogue join can never surface one. Those come back with
    ``source="journal"`` and no ``number``.

    The blind spot narrows rather than closes: the **water-based-life** variant's
    green codex slot is bugged and fires nothing, so for that one class your own
    journals still cannot rule it out.
    """
    import math          # local imports: keep module load free of hard deps
    import id64

    if not CATALOG_DB.exists():
        return []
    known = {}
    for nm, rec in (known_systems or {}).items():
        known[_norm(nm)] = rec

    conn = sqlite3.connect(f"file:{CATALOG_DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM green_gas_giants ORDER BY ggg_number").fetchall()
    except sqlite3.OperationalError:
        conn.close()
        return []                      # table not imported yet

    # The edGGG catalog carries no id64, so an unvisited GGG has no position of
    # its own. Several are also GEC scenic sites, which do carry a SystemAddress
    # — join on system name and decode it offline so at least those can be
    # measured against. Without this, "nearest one you haven't seen" is
    # unanswerable for every single entry.
    addr_by_system: dict[str, int] = {}
    for tbl in ("scenic_sites", "tourist_beacons", "xeno_sites"):
        try:
            for a in conn.execute(
                    f"SELECT system_name, system_address FROM {tbl} "
                    "WHERE system_address IS NOT NULL"):
                addr_by_system.setdefault(_norm(a["system_name"]), a["system_address"])
        except sqlite3.OperationalError:
            continue

    out = []
    for r in rows:
        rec = known.get(_norm(r["system_name"]))
        addr = (rec or {}).get("system_address") or addr_by_system.get(_norm(r["system_name"]))
        pos = (rec or {}).get("star_pos")
        if pos is None and addr:
            try:
                pos = list(id64.decode_coords(int(addr)))
            except Exception:
                pos = None
        out.append({
            "number": r["ggg_number"],
            "body": r["body_name"],
            "system": r["system_name"],
            "ggg_class": r["ggg_class"],
            "temperature_k": r["temperature_k"],
            "gravity": r["gravity"],
            "radius": r["radius"],
            "discovered_by": r["discovered_by"],
            "discovered_date": r["discovered_date"],
            "community_name": r["community_name"],
            "visited": bool(rec and (rec.get("visits", 0) > 0
                                     or rec.get("in_visited_cache"))),
            "star_pos": pos,
            "system_address": addr,
            # True => boxel centre from an id64 decode, not a real StarPos.
            "pos_approx": bool(pos is not None and not (rec or {}).get("star_pos")),
            "dist_from_sol": ((rec or {}).get("dist_from_sol")
                              if (rec or {}).get("star_pos") else
                              (round(math.dist(pos, (0, 0, 0)), 1) if pos else None)),
        })
    conn.close()

    # Fold in green giants the commander confirmed themselves. Matching by system
    # is deliberate: the codex entry names the system, not the body, and a system
    # holding two green giants is not a thing anyone has seen.
    seen = {_norm(g["system"]) for g in out}
    for e in (codex_entries or []):
        if _GGG_CODEX_NAME not in (e.get("name") or "").lower():
            continue
        sysname = e.get("system")
        key = _norm(sysname)
        if not key:
            continue
        if key in seen:
            for g in out:
                if _norm(g["system"]) == key:
                    g["confirmed_by_you"] = True
                    g["confirmed_at"] = e.get("timestamp")
            continue
        # Not in the catalogue — a find worth reporting to edGGG.
        rec = known.get(key)
        pos = rec.get("star_pos") if rec else None
        out.append({
            "number": None, "body": None, "system": sysname,
            "ggg_class": None, "temperature_k": None, "gravity": None,
            "radius": None, "discovered_by": None, "discovered_date": None,
            "community_name": None,
            "visited": True, "confirmed_by_you": True,
            "confirmed_at": e.get("timestamp"),
            "source": "journal",
            "star_pos": pos,
            "system_address": (rec or {}).get("system_address"),
            "pos_approx": False,
            "dist_from_sol": (rec or {}).get("dist_from_sol"),
        })
        seen.add(key)

    for g in out:
        g.setdefault("source", "catalogue")
        g.setdefault("confirmed_by_you", False)
        g.setdefault("confirmed_at", None)
    out.sort(key=lambda g: (g["visited"], g["number"] or 9999))
    return out


def green_gas_giant_summary(known_systems: dict | None = None) -> dict:
    """Collection progress: found / total, broken down by class."""
    rows = green_gas_giants(known_systems)
    by_class: dict[str, dict] = {}
    for g in rows:
        b = by_class.setdefault(g["ggg_class"] or "?", {"total": 0, "visited": 0})
        b["total"] += 1
        b["visited"] += 1 if g["visited"] else 0
    return {
        "total": len(rows),
        "visited": sum(1 for g in rows if g["visited"]),
        "by_class": by_class,
        # The water-based-life class has no codex entry at all, so it is the
        # only one you could have found and have no record of.
        "note": "GGGs are a rendering bug, not a body class — no Scan field marks "
                "one and water-based-life GGGs get no codex entry, but most can be "
                "predicted from density and temperature.",
    }
