"""boxel_survey.py — offline survey adapter for the 3D boxel viewer.

Emits the JSON contract that ``static/boxel3d.js`` (ported from the
boxel-viewer.jsx artifact) expects, but sources everything **offline** from
what this app already has:

  * per-serial status  — ``boxel.explore`` (contiguous n2 numbering proves the
    roster; visited/known come from the commander's journals + the community
    id64 dump). No EDSM lookup.
  * GEC POIs           — ``canonn.sites_for`` over ``data/catalog.db`` scenic
    sites (already imported by scripts/import_gec_sites.py). No GEC fetch.
  * biology            — the parsed record's per-body ``organic`` / genera.
  * notable finds      — attached by system_channels when available (see
    ``finds`` below); empty until that channel is wired.

Why not the network version? Raxxla Hunter's live-refresh contract is
cache-only — a journal write must never trigger an outbound EDSM/GEC call.
The artifact's EDSMClient/GECClient re-derive over the wire data this repo
already holds locally, so this adapter drops them and keeps only the JSON
shape and the mass-code/name conventions.

Honesty note carried from boxel.py: our id64 dump is the commander's *own*
visited ids, so a serial that is "unvisited" here means **provably exists and
you have never been** — NOT "no commander has logged it". The viewer's status
labels are worded to match that (see STATUS in boxel3d.js), never overclaiming
"virgin / nobody has it" the way the network artifact did.

Contract (one boxel):
  {name, massCode, edge, origin:[x,y,z], totalSysMin, probed,
   visited, fullScan, edsmKnown, unvisited, notables,
   bioDistribution:{label:n}, gecTotal, gecByCategory:{cat:n},
   systems:[{name, serial, status, pos, coordsLY, finds, bio, gec}]}
Top level: {generated, gecCategories:[...], boxels:[<boxel>, ...]}.
"""
from __future__ import annotations

import time
from collections import defaultdict
from typing import Any, Dict, List, Optional

import boxel
import canonn
import id64
import procgen

try:
    import system_channels                 # native notable/anomaly channels
except Exception:                          # keep the survey usable if it can't load
    system_channels = None

# boxel.explore statuses map onto the viewer's status vocabulary. Kept in one
# place so the Python side and the JS STATUS table can be checked against each
# other.  "unvisited_candidate" here reads as PROVEN·UNVISITED(you) in the UI,
# not the artifact's network-only "virgin".
EDGE_LY = {c: 10 * (2 ** i) for i, c in enumerate("abcdefgh")}


def _bio_for(rec: Optional[dict]) -> List[Dict[str, Any]]:
    """Per-system biology as [{genus, species, count}], aggregated over bodies.

    ``count`` is the number of *analysed* samples for that species (the fully
    logged ones); genera the game flagged as present but not yet sampled are
    emitted once as species '(unsampled)' so the distribution shows potential,
    not just completed work."""
    if not rec:
        return []
    out: List[Dict[str, Any]] = []
    seen_species: set = set()
    seen_genus: set = set()
    for b in (rec.get("bodies") or {}).values():
        for genus, data in (b.get("organic") or {}).items():
            seen_genus.add(genus)
            species_list = data.get("species") or []
            if species_list:
                for sp in species_list:
                    key = (genus, sp)
                    if key in seen_species:
                        continue
                    seen_species.add(key)
                    out.append({"genus": genus, "species": sp,
                                "count": int(data.get("analyse", 0))})
            else:
                # genus known present on this body, no species resolved yet
                if (genus, None) not in seen_species:
                    seen_species.add((genus, None))
                    out.append({"genus": genus, "species": "(unsampled)", "count": 0})
        # genera the DSS reported present but with no organic scan at all
        for genus in (b.get("genera_present") or []):
            if genus and genus not in seen_genus:
                seen_genus.add(genus)
                out.append({"genus": genus, "species": "(unsampled)", "count": 0})
    return out


def _finds_for(rec: Optional[dict], name: str = "") -> List[Dict[str, str]]:
    """Notable + anomaly finds for a system (never the exploration payday — the
    three channels stay separate). Computed by system_channels over the parsed
    record; only visited systems have bodies to scan, so this is cheap."""
    if not rec:
        return []
    if system_channels is not None:
        try:
            return system_channels.finds_for(rec, name)
        except Exception:
            pass
    finds = rec.get("finds")
    return list(finds) if isinstance(finds, list) else []


def _gec_for(name: str, addr: Optional[int]) -> List[Dict[str, Any]]:
    """GEC POIs for a system, shaped for the viewer, from the local catalogue."""
    out = []
    for poi in canonn.sites_for(name, addr):
        if poi.get("kind") != "scenic":
            continue
        out.append({
            "id": poi.get("gec_id"),
            "name": poi.get("label") or "Scenic Site",
            "category": poi.get("category") or "Undefined",
            "stars": None,                     # GEC import carries no rating
            "url": poi.get("url"),
        })
    return out


def _fully_fss(rec: Optional[dict]) -> bool:
    return bool(rec and (rec.get("fully_fss") or
                ((rec.get("resolution") or {}).get("fully_fss")
                 if rec.get("manually_resolved") else False)))


def _classify(visited: bool, full: bool, beyond: bool, in_dump: bool,
              erec, has_gec: bool) -> Optional[str]:
    """Serial -> viewer status, or None to omit (past the proven roster).

    ``erec`` is the EDSM answer for this system: a record dict (community HAS
    it), ``False`` (checked, EDSM does NOT), or ``None`` (not checked — a
    cache-only miss). The whole point of the community distinction:

      scanned / partial     -> you have been (full or partial FSS)
      edsm_known            -> community has it, you have NOT (EDSM/dump/POI)
      unvisited_candidate   -> VIRGIN: proven to exist, you AND EDSM both lack it
                               (requires EDSM actually checked & absent)
      unknown_community     -> proven to exist, you lack it, EDSM not checked yet
    """
    if visited:
        return "scanned" if full else "partial"
    if beyond:
        return None
    if erec or in_dump or has_gec:      # someone recorded it; not you
        return "edsm_known"
    if erec is False:                   # EDSM was asked and doesn't have it
        return "unvisited_candidate"
    return "unknown_community"          # community coverage unverified


def _pos_from_coords(coords, origin, edge):
    """EDSM x/y/z -> in-cube [0,1] position, or None if unavailable."""
    if not coords:
        return None
    if isinstance(coords, dict):
        c = [coords.get("x"), coords.get("y"), coords.get("z")]
    else:
        c = list(coords)
    if any(v is None for v in c):
        return None
    return [max(0.0, min(1.0, (c[i] - origin[i]) / edge)) for i in range(3)]


def survey(id64v: int, systems: Dict[str, dict], dump_addrs: set,
           limit: int = 128, edsm_lookup=None) -> Dict[str, Any]:
    """Survey the boxel containing ``id64v`` into one viewer-contract dict.

    ``edsm_lookup(names) -> {name: rec|False}`` classifies serials against EDSM
    (community coverage). Names absent from its result were not checked. When
    None, the survey is fully offline and every unvisited serial is
    ``unknown_community`` (we can't honestly call anything virgin unchecked)."""
    base = id64.boxel_base(id64v)
    mc = "abcdefgh"[id64v & 7]
    edge = EDGE_LY[mc]
    bx, by, bz = id64.decode_coords(base)
    origin = [round(bx, 1), round(by, 1), round(bz, 1)]

    ex = boxel.explore(id64v, systems, dump_addrs, limit=limit)
    by_addr = {int(r["system_address"]): (n, r)
               for n, r in systems.items() if r.get("system_address")}

    # One EDSM pass for EVERY sibling name 0..limit (cached/throttled upstream;
    # a no-op offline). For a never-visited boxel the local roster is empty, so
    # EDSM is what establishes which serials exist at all. Names EDSM knows also
    # carry real coordinates, so community-known systems are placed accurately.
    edsm_map: Dict[str, Any] = {}
    if edsm_lookup:
        try:
            edsm_map = edsm_lookup([r["name"] for r in ex["siblings"]]) or {}
        except Exception:
            edsm_map = {}

    # Per-serial GEC (computed once), then the EDSM-aware roster ceiling: the
    # highest serial with ANY evidence of existence — locally proven, EDSM-known,
    # or a catalogued POI. Contiguous numbering guarantees every serial below it
    # exists too, even ones nobody has recorded (those are the virgin gaps).
    gec_by_row = {row["n2"]: _gec_for(row["name"], int(row["id64"])) for row in ex["siblings"]}
    ceiling = ex["proven_roster"] - 1
    for row in ex["siblings"]:
        if edsm_map.get(row["name"]) or gec_by_row.get(row["n2"]):
            ceiling = max(ceiling, row["n2"])

    sys_out: List[Dict[str, Any]] = []
    bio_dist: Dict[str, int] = defaultdict(int)
    gec_cat_counts: Dict[str, int] = defaultdict(int)
    gec_total = 0

    for row in ex["siblings"]:
        if row["n2"] > ceiling:
            continue  # not proven to exist by anyone — don't plot
        hit = by_addr.get(int(row["id64"]))
        rec = hit[1] if hit else None
        erec = edsm_map.get(row["name"]) if row["name"] in edsm_map else None
        gec = gec_by_row.get(row["n2"], [])
        # within the ceiling every serial exists (contiguous numbering), so
        # classification is purely about who has recorded it.
        status = _classify(row["visited"], _fully_fss(rec), False,
                           row["in_dump"], erec, bool(gec))
        if status is None:
            continue

        bio_list = _bio_for(rec)
        for b in bio_list:
            label = b["species"] if b["species"] != "(unsampled)" \
                else f"{b['genus']} (unsampled)"
            bio_dist[label] += max(b["count"], 1)
        for poi in gec:
            gec_cat_counts[poi["category"]] += 1
            gec_total += 1

        pos = None
        if isinstance(erec, dict):
            pos = _pos_from_coords(erec.get("coords"), origin, edge)

        sys_out.append({
            "name": row["name"],
            "serial": row["n2"],
            "status": status,
            "pos": pos,                  # real EDSM coords if known, else scatter in UI
            "coordsLY": origin,
            "finds": _finds_for(rec, row["name"]),
            "bio": bio_list,
            "gec": gec,
        })

    # Overflow: catalogued GEC POIs whose system sits in this boxel but beyond
    # the roster contiguous numbering proved (common for a never-visited cube
    # whose only known content is a single scenic entry). A published POI is
    # itself proof the system exists, so plot it even past the proven roster.
    plotted_serials = {s["serial"] for s in sys_out}
    total_min = ceiling + 1
    for addr, pois in canonn.scenic_addr_index().items():
        if id64.boxel_base(addr) != base:
            continue
        n2 = id64.boxel_n2(addr)
        if n2 in plotted_serials:
            continue
        hit = by_addr.get(int(addr))
        rec = hit[1] if hit else None
        name = hit[0] if hit else (procgen.generate_name(addr)
                                    or procgen.likely_ha_name(addr) or f"[id64 {addr}]")
        gec = _gec_for(name, int(addr))
        for poi in gec:
            gec_cat_counts[poi["category"]] += 1
            gec_total += 1
        visited = bool(rec and (rec.get("visits", 0) > 0 or rec.get("in_visited_cache")))
        status = ("scanned" if (visited and _fully_fss(rec))
                  else "partial" if visited else "edsm_known")
        bio_list = _bio_for(rec)
        for b in bio_list:
            label = b["species"] if b["species"] != "(unsampled)" \
                else f"{b['genus']} (unsampled)"
            bio_dist[label] += max(b["count"], 1)
        sys_out.append({
            "name": name, "serial": n2, "status": status,
            "pos": None, "coordsLY": origin,
            "finds": _finds_for(rec, name), "bio": bio_list, "gec": gec,
        })
        total_min = max(total_min, n2 + 1)

    return {
        "name": _boxel_label(base, id64v, systems),
        "massCode": mc,
        "edge": edge,
        "origin": origin,
        "totalSysMin": total_min,
        "probed": id64v not in by_addr,          # centred on a cube you've not logged
        "visited": sum(1 for s in sys_out if s["status"] in ("scanned", "partial")),
        "fullScan": sum(1 for s in sys_out if s["status"] == "scanned"),
        "edsmKnown": sum(1 for s in sys_out if s["status"] == "edsm_known"),
        "unvisited": sum(1 for s in sys_out if s["status"] == "unvisited_candidate"),
        "unknownCommunity": sum(1 for s in sys_out if s["status"] == "unknown_community"),
        "notables": sum(1 for s in sys_out if s["finds"]),
        "bioDistribution": dict(sorted(bio_dist.items(), key=lambda kv: -kv[1])),
        "gecTotal": gec_total,
        "gecByCategory": dict(sorted(gec_cat_counts.items(), key=lambda kv: -kv[1])),
        "systems": sys_out,
    }


def mass_reference(center: Tuple[float, float, float], systems: Dict[str, dict],
                   dump_addrs: set, radius: float = 1000.0) -> List[Dict[str, Any]]:
    """The 8 boxel mass codes a-h with cube size, primary-star note, and how many
    such cubes near ``center`` you have a record of (and how many of their
    systems you've never visited). Answers "what sizes of cube are around me?"."""
    by_mass: Dict[str, dict] = {}
    try:
        by_mass = boxel.radius_scan(tuple(center), systems, dump_addrs,
                                    radius=radius, mass=None, limit=1).get("by_mass", {})
    except Exception:
        by_mass = {}
    out = []
    for c in "abcdefgh":
        cell = by_mass.get(c, {})
        out.append({
            "code": c, "size": EDGE_LY[c],
            "note": boxel.MASS_NOTES.get(c, ""),
            "cubes": cell.get("cubes", 0),
            "unvisited": cell.get("unvisited", 0),
        })
    return out


def _boxel_label(base: int, id64v: int, systems: Dict[str, dict]) -> str:
    """Human name for the boxel — its n2=0 system, reusing boxel.label_for."""
    dump: set = set()
    idx, real = boxel.index_by_boxel(systems, dump)
    label, _ha = boxel.label_for(base, real)
    # label_for returns the n2=0 system name (e.g. "Hyuquae PD-S d4-0"); the
    # viewer shows "<label minus trailing 0>xx", so strip a trailing 0 serial.
    return label


def build(id64v: int, systems: Dict[str, dict], dump_addrs: set,
          limit: int = 128, edsm_lookup=None, nearby_radius: float = 1000.0) -> Dict[str, Any]:
    """Full top-level payload for the viewer: one boxel (the current/selected)
    plus the a-h mass-code cube-size reference for what's nearby."""
    bx = survey(id64v, systems, dump_addrs, limit=limit, edsm_lookup=edsm_lookup)
    center = id64.decode_coords(id64.boxel_base(id64v))
    return {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "gecCategories": canonn.scenic_categories(),
        "massReference": mass_reference(center, systems, dump_addrs, radius=nearby_radius),
        "nearbyRadius": nearby_radius,
        "boxels": [bx],
    }


# --------------------------------------------------------------------------
# self-test — runs offline with a synthetic system map, no journals/network
# --------------------------------------------------------------------------
if __name__ == "__main__":
    import id64 as _id64

    # Build a tiny fake boxel: pick a real-ish id64 and a couple of siblings.
    anchor = 0x1F00001  # arbitrary; only the low 3 bits (mass code) matter here
    mc = "abcdefgh"[anchor & 7]
    n0 = _id64.sibling_id64(anchor, 0)
    n1 = _id64.sibling_id64(anchor, 1)
    n2 = _id64.sibling_id64(anchor, 2)

    n4 = _id64.sibling_id64(anchor, 4)
    systems = {
        "Test Sector AA-A a0": {
            "system_address": n0, "visits": 1, "fully_fss": True,
            "bodies": {"1": {"organic": {"Bacterium": {"analyse": 2,
                        "species": ["Bacterium Aurasus"]}}, "genera_present": []}},
        },
        "Test Sector AA-A a1": {
            "system_address": n1, "visits": 1, "fully_fss": False, "bodies": {},
        },
        "Test Sector AA-A a2": {
            "system_address": n2, "visits": 1, "fully_fss": True, "bodies": {},
        },
        # a4 visited proves serials 0..4 exist; serial 3 is proven-but-unvisited
        # (the interesting case for the community classification).
        "Test Sector AA-A a4": {
            "system_address": n4, "visits": 1, "fully_fss": True, "bodies": {},
        },
    }
    dump: set = set()

    # --- offline: serial 3 is proven-but-unvisited, community UNCHECKED ---
    bx = build(n0, systems, dump, limit=8)["boxels"][0]
    assert bx["massCode"] == mc, bx["massCode"]
    assert bx["visited"] == 4 and bx["fullScan"] == 3, bx
    st = {s["serial"]: s["status"] for s in bx["systems"]}
    assert st[0] == "scanned" and st[1] == "partial", st
    assert st[3] == "unknown_community", st          # never called virgin unchecked
    assert bx["unknownCommunity"] >= 1, bx

    # --- EDSM asked, serial 3 ABSENT -> VIRGIN (unvisited by you & community) ---
    bx2 = build(n0, systems, dump, limit=8,
                edsm_lookup=lambda names: {nm: False for nm in names})["boxels"][0]
    st2 = {s["serial"]: s["status"] for s in bx2["systems"]}
    assert st2[3] == "unvisited_candidate", st2
    assert bx2["unvisited"] >= 1, bx2

    # --- EDSM asked, serial 3 KNOWN -> community-known, placed at real coords ---
    org = list(_id64.decode_coords(_id64.boxel_base(n0)))
    known = {"coords": {"x": org[0] + 1.0, "y": org[1] + 1.0, "z": org[2] + 1.0}}
    bx3 = build(n0, systems, dump, limit=8,
                edsm_lookup=lambda names: {nm: known for nm in names})["boxels"][0]
    s3 = next(s for s in bx3["systems"] if s["serial"] == 3)
    assert s3["status"] == "edsm_known", s3
    assert s3["pos"] is not None and len(s3["pos"]) == 3, s3   # real coords used

    # contract keys + bio aggregation intact
    for s in bx["systems"]:
        assert set(s) == {"name", "serial", "status", "pos", "coordsLY",
                          "finds", "bio", "gec"}, set(s)
    assert any("Bacterium Aurasus" in k for k in bx["bioDistribution"]), bx["bioDistribution"]
    payload = build(n0, systems, dump, limit=8)
    assert isinstance(payload["gecCategories"], list)
    assert len(payload["massReference"]) == 8 and payload["massReference"][0]["code"] == "a", payload["massReference"]
    print("[boxel_survey] self-test OK — offline serial3=unknown, "
          "edsm-absent=virgin, edsm-known=community+placed; "
          "massRef", [m["size"] for m in payload["massReference"]])
