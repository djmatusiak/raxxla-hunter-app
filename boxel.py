"""Boxel explorer — enumerate every system in a boxel and score your coverage.

A "boxel" is Elite's procedural cube (10–1280 ly by mass code). Its systems share
one name stem and differ only by the trailing sequence number — `Col 359 Sector
CH-L d8-0`, `d8-1`, `d8-2` … — which is exactly the high bits of the id64. So a
boxel's whole roster can be enumerated arithmetically (see `id64.sibling_id64`)
and named offline (`procgen`), with **no network and no in-game guesswork**.

That turns "doing boxels" — systematically sweeping every system in a cube —
from manual name-incrementing into a checklist. Each sibling is classified:

  * **visited**  — it's in your star cache / journals (with claim status)
  * **known**    — a system of yours that Spansh also has (only ever true for
                   somewhere you have been — see the caveat below)
  * **unvisited** — it *provably exists* and you have never been there. **These
                   are the targets.** Whether the community has it is UNKNOWN —
                   see the caveat below.
  * **beyond**   — past the proven roster; may or may not exist, verify in-game.

IMPORTANT — what "unvisited" does NOT mean: our community dump
(`data/id64_names.json`) is the commander's *own visited ids* cross-referenced
against Spansh, so it contains nothing he hasn't visited. For a system he has
never been to, "absent from the dump" is true by construction and says nothing
about whether anyone else has recorded it. Only an EDSM/Spansh lookup can
answer that. So: "exists, and you've never been" — never "nobody has it".

The key inference: Elite numbers a boxel's systems **contiguously from 0**, so
the highest sequence number known to exist proves every lower one exists too.
Seeing `Col 359 Sector CH-L d8-38` means `d8-0 … d8-37` are all real — 38
systems you can fly to right now.
"""
from __future__ import annotations

import id64
import naming
import procgen


def index_by_boxel(systems: dict, dump_addrs: set) -> tuple[dict, dict]:
    """Index every system on record by its boxel.

    Returns ``(idx, real)`` — ``idx`` is base -> {n2: {visited, known}}, and
    ``real`` is base -> {n2: confirmed name} for names we actually know (not
    ones we synthesised). Used to label a cube by its real n2=0 system when
    we have it.
    """
    idx: dict[int, dict] = {}
    real: dict[int, dict] = {}

    def add(addr: int, key: str) -> None:
        cell = idx.setdefault(id64.boxel_base(addr), {})
        cell.setdefault(id64.boxel_n2(addr), {"visited": False, "known": False})[key] = True

    for nm, rec in systems.items():
        a = rec.get("system_address")
        if not a:
            continue
        if rec.get("visits", 0) > 0 or rec.get("in_visited_cache"):
            add(int(a), "visited")
        if not (rec.get("generated_name") or rec.get("ha_likely")) and not nm.startswith("[unmapped"):
            real.setdefault(id64.boxel_base(int(a)), {})[id64.boxel_n2(int(a))] = nm
    for a in dump_addrs:
        add(int(a), "known")
    return idx, real


def label_for(base: int, real: dict) -> tuple[str, bool]:
    """Name a boxel by its n2=0 system. Returns ``(label, is_ha_guess)``.

    We label by the *first system* rather than by slicing a name into a "stem",
    because procedural names come in two shapes — ``Col 359 Sector CH-L d8-38``
    (with n1) and ``Antliae Sector EG-Y d93`` (n1 omitted) — and catalogue names
    like ``PSR J1752-2806`` contain dashes of their own. Splitting on the last
    dash mangles all but the first shape. The n2=0 name needs no surgery, is
    always right, and is something you can paste into the galaxy map.
    """
    known = real.get(base, {})
    if 0 in known:
        return known[0], False
    # No n2=0 on record, but any confirmed *procedural* sibling reveals the
    # boxel's exact name format — swap its trailing sequence number for 0.
    # Gated on classify()=="procedural" AND the name really ending in its own
    # n2, so a catalogue name can't be mangled: "HIP 10331" at n2=1 ends in "1"
    # but is not procedural, and "PSR J1752-2806" at n2=42 doesn't end in "42".
    # This is what keeps cubes you've actually flown out of the "name?" bucket,
    # since procgen refuses to name hand-authored regions like Col 359 at all.
    for n2, nm in sorted(known.items()):
        tail = str(n2)
        if nm.endswith(tail) and naming.classify(nm) == "procedural":
            return nm[: -len(tail)] + "0", False
    nm = procgen.generate_name(base)
    if nm:
        return nm, False
    nm = procgen.likely_ha_name(base)
    return (nm, True) if nm else (f"[id64 {base}]", False)


def _cell_stats(entries: dict) -> dict:
    """Coverage of one boxel from its recorded sequence numbers.

    proven = highest recorded n2 + 1 (contiguous numbering); every proven slot
    we have no record of counts as unvisited.
    """
    if not entries:
        return {"proven": 0, "visited": 0, "known": 0, "unvisited": 0, "recorded": 0}
    proven = max(entries) + 1
    # unvisited = proven slots with no record of ours. NOT "nobody has it".
    return {
        "proven": proven,
        "visited": sum(1 for e in entries.values() if e["visited"]),
        "known": sum(1 for e in entries.values() if e["known"]),
        "recorded": len(entries),
        "unvisited": proven - len(entries),
    }


MASS_CODES = "abcdefgh"

# What each mass code means, confirmed against the commander's own journals: the
# boxel is sized to the rarity of its primary, so the code is a star-class
# filter as much as a size. Ladder runs brown dwarf -> black hole.
MASS_NOTES = {
    "a": "brown dwarfs (Y/T/L)",
    "b": "red dwarfs (M)",
    "c": "K/G dwarfs — Sol-like",
    "d": "F/A + neutron stars",
    "e": "B + neutron stars",
    "f": "B giants",
    "g": "O stars",
    "h": "black holes / the most massive",
}


def mass_profile(systems: dict) -> dict:
    """Per-mass-code primary-star mix, measured from the commander's own scans.

    Reported instead of quoting lore, so the UI can say "your 221 d-systems are
    45% neutron" rather than making a claim about the galaxy. It is a *sample*,
    and a biased one — someone who plots neutron routes will over-count N.
    """
    out: dict[str, dict] = {}
    for nm, rec in systems.items():
        a = rec.get("system_address")
        if not a or not rec.get("bodies"):
            continue
        star = None
        for b in rec["bodies"].values():
            if b.get("star_type") and (b.get("distance_ls") == 0 or b.get("id") == 0):
                star = b["star_type"]
                break
        if not star:
            continue
        cell = out.setdefault(MASS_CODES[int(a) & 7], {"n": 0, "types": {}})
        cell["n"] += 1
        cell["types"][star] = cell["types"].get(star, 0) + 1
    for mc, cell in out.items():
        top = sorted(cell["types"].items(), key=lambda kv: -kv[1])[:4]
        cell["top"] = [{"type": t, "pct": round(c * 100 / cell["n"])} for t, c in top]
        del cell["types"]
    return out


def radius_scan(center: tuple, systems: dict, dump_addrs: set, radius: float = 500.0,
                mass: str | None = None, sort: str = "unvisited", limit: int = 200) -> dict:
    """Rank every *scoreable* boxel within ``radius`` by how many unvisited systems it holds.

    Only cubes with at least one record can be scored — a record proves a roster
    (contiguous numbering), and no record proves nothing. So rather than walking
    the grid (a 500 ly sphere holds ~15k `d` cubes and ~8M `a` cubes, almost all
    empty), we index what's on record and filter that. Cheap, and it returns only
    cubes that actually mean something.

    ``mass`` filters to one code a-h — which is really a star-class filter, since
    boxel size tracks primary mass (see MASS_NOTES).
    """
    idx, real = index_by_boxel(systems, dump_addrs)
    cx, cy, cz = center
    want = MASS_CODES.index(mass) if mass and mass in MASS_CODES else None

    rows, by_mass = [], {}
    for base, entries in idx.items():
        m = base & 7
        if want is not None and m != want:
            continue
        x, y, z = id64.decode_coords(base)
        dist = ((x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2) ** 0.5
        if dist > radius:
            continue
        st = _cell_stats(entries)
        mc = MASS_CODES[m]
        agg = by_mass.setdefault(mc, {"cubes": 0, "unvisited": 0, "proven": 0})
        agg["cubes"] += 1
        agg["unvisited"] += st["unvisited"]
        agg["proven"] += st["proven"]
        rows.append({"id64": base, "mass_code": mc, "boxel_size": 10.0 * (1 << m),
                     "x": round(x, 1), "y": round(y, 1), "z": round(z, 1),
                     "dist": round(dist, 1), **st})

    total_unvisited = sum(r["unvisited"] for r in rows)
    total_cubes = len(rows)
    rows.sort(key=lambda r: (r["dist"],) if sort == "distance" else (-r["unvisited"], r["dist"]))
    rows = rows[:limit]

    # Name only what we're returning — procgen on every cube in range would be
    # thousands of wasted calls.
    for r in rows:
        r["label"], r["ha_likely"] = label_for(r["id64"], real)
    return {
        "radius": radius, "mass": mass or "all", "sort": sort,
        "cubes": rows, "total_cubes": total_cubes, "total_unvisited": total_unvisited,
        "shown": len(rows), "by_mass": by_mass,
    }


def neighborhood(id64v: int, systems: dict, dump_addrs: set, span: int = 1) -> dict:
    """Score the grid of boxels around ``id64v`` — the "which cube next" scanner.

    Unlike the siblings inside a boxel (which all share one centre), neighbouring
    boxels have real, distinct, computable positions, so this grid is honest
    geometry. Same mass code only: a `d` boxel's neighbours are the next `d`
    cubes over. Overlapping cubes of other mass codes are a different roster
    with a different name stem, so they're deliberately not mixed in.
    """
    span = max(1, min(2, span))
    idx, real = index_by_boxel(systems, dump_addrs)
    here_base = id64.boxel_base(id64v)
    cells = []
    for dx in range(-span, span + 1):
        for dy in range(-span, span + 1):
            for dz in range(-span, span + 1):
                nb = id64.neighbor_boxel(id64v, dx, dy, dz)
                if nb is None:
                    continue  # outside the galaxy's sector grid
                base = id64.boxel_base(nb)
                stats = _cell_stats(idx.get(base, {}))
                x, y, z = id64.decode_coords(nb)
                label, ha_likely = label_for(base, real)
                cells.append({
                    "d": [dx, dy, dz],
                    "id64": nb,
                    "label": label,
                    "ha_likely": ha_likely,
                    "x": round(x, 1), "y": round(y, 1), "z": round(z, 1),
                    "is_here": base == here_base,
                    **stats,
                })
    return {
        "span": span,
        "cells": cells,
        "boxel_size": id64.boxel_size(id64v),
        # Cubes nobody has any record of — unscored, not empty.
        "unrecorded": sum(1 for c in cells if not c["recorded"]),
    }


def explore(id64v: int, systems: dict, dump_addrs: set, limit: int = 32) -> dict:
    """Enumerate the boxel containing ``id64v`` for sequence numbers 0..limit.

    ``systems`` is the parsed name->record map; ``dump_addrs`` the set of id64s
    the community dump knows. Returns the roster plus coverage counts.
    """
    by_addr = {}
    for nm, rec in systems.items():
        a = rec.get("system_address")
        if a:
            by_addr[int(a)] = (nm, rec)

    here_n2 = id64.boxel_n2(id64v)
    # Highest sequence number proven to exist (yours or the community's). Because
    # boxel numbering is contiguous from 0, everything at or below this is real.
    proven = -1
    for n2 in range(limit + 1):
        sid = id64.sibling_id64(id64v, n2)
        hit = by_addr.get(sid)
        known = (sid in dump_addrs) or bool(hit and (hit[1].get("visits", 0) > 0 or hit[1].get("in_visited_cache") or hit[1].get("in_dump")))
        if known:
            proven = n2

    rows = []
    for n2 in range(limit + 1):
        sid = id64.sibling_id64(id64v, n2)
        hit = by_addr.get(sid)
        rec = hit[1] if hit else None
        # Prefer the real known name; otherwise generate it offline.
        name = hit[0] if hit else (procgen.generate_name(sid) or procgen.likely_ha_name(sid))
        if name and name.startswith("[unmapped"):
            name = procgen.likely_ha_name(sid) or name
        x, y, z = id64.decode_coords(sid)
        visited = bool(rec and (rec.get("visits", 0) > 0 or rec.get("in_visited_cache")))
        in_dump = (sid in dump_addrs or bool(rec and rec.get("in_dump"))) if dump_addrs else None
        rows.append({
            "n2": n2,
            "id64": sid,
            "name": name or f"[id64 {sid}]",
            "visited": visited,
            "in_dump": in_dump,
            "cache_only": bool(rec and rec.get("cache_only")),
            "honked": bool(rec and rec.get("honked")),
            "generated_name": bool(rec and rec.get("generated_name")),
            "ha_likely": bool(rec and rec.get("ha_likely")),
            "first_discovery": rec.get("first_discovery") if rec else None,
            "poi_kinds": [],
            "dist_from_sol": round((x * x + y * y + z * z) ** 0.5, 1),
            "is_here": n2 == here_n2,
            # Contiguous numbering => at/below the proven high-water mark it's real.
            "exists": n2 <= proven,
            "beyond": n2 > proven,
            # Provably real, and you've never been. Community status unknown:
            # `in_dump` is always False for somewhere you haven't visited.
            "unvisited": n2 <= proven and not visited,
        })

    return {
        "siblings": rows,
        "limit": limit,
        "total": len(rows),
        "proven_roster": proven + 1,          # systems proven to exist in this boxel
        "visited": sum(1 for r in rows if r["visited"]),
        "known": sum(1 for r in rows if r["in_dump"]),
        "unvisited": sum(1 for r in rows if r["unvisited"]),
        "beyond": sum(1 for r in rows if r["beyond"]),
        # Yours but the community lacks it -> still to claim.
        "to_claim": sum(1 for r in rows if r["visited"] and r["in_dump"] is False),
        "boxel_dist_from_sol": rows[0]["dist_from_sol"] if rows else None,
    }
