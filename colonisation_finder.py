"""colonisation_finder.py — which systems you've scanned are worth claiming.

Pure functions over parser system records (no Flask, no I/O). What makes a
system good comes from how colonisation works (4.1.2.0 / 4.2.2.0 notes):

  * Strong links only form between a port and facilities on/orbiting the SAME
    body, so a world that can host an orbital port *and* landable moons for
    settlements is worth more than the same bodies scattered.
  * ELW / water / ammonia worlds turn a "colony" port into Agriculture, High
    Tech and Tourism, and boost those economies on anything linked to them.
  * Landables carry settlements, hubs and the Large Planetary Port (the
    biggest population of any facility). Bio and geo signals boost them.
  * Rings / belts (Major or Pristine) and volcanism feed Extraction and
    Industrial; black holes, neutron stars and white dwarfs feed Tourism.

Body *slot* counts aren't in any journal (you only see them after a claim),
so this ranks potential, not a guaranteed build list. Range is checked
offline against populated systems you've visited, and confirmed online by
`classify_check` on demand.
"""
from __future__ import annotations

import math

CLAIM_RANGE_LY = 15.0

EXOTIC_STAR_LABEL = {"N": "Neutron star", "H": "Black hole", "SupermassiveBlackHole": "Black hole"}
RICH_RESERVES = {"PristineResources", "MajorResources"}
POOR_RESERVES = {"LowResources", "DepletedResources"}

# planet_class -> facility-catalogue body kind (colonisation_facilities.json
# body_economies keys).
_CLASS_KIND = {
    "Earthlike body": "elw",
    "Water world": "water",
    "Ammonia world": "ammonia",
    "High metal content body": "hmc",
    "Metal rich body": "metal_rich",
    "Rocky body": "rocky",
    "Rocky ice body": "rocky_ice",
    "Icy body": "icy",
}


def is_exotic_star(star_type: str | None) -> bool:
    if not star_type:
        return False
    return star_type in EXOTIC_STAR_LABEL or (star_type.startswith("D") and len(star_type) <= 3)


def has_atmosphere(b: dict) -> bool:
    """The journal writes the string "None" for an airless body."""
    a = (b.get("atmosphere") or "").strip()
    return bool(a) and a.lower() not in ("none", "no atmosphere")


def body_kind(b: dict) -> str | None:
    """Catalogue body kind for a body record, or None (belt clusters etc.)."""
    if b.get("star_type"):
        return "exotic_star" if is_exotic_star(b["star_type"]) else "star"
    pc = b.get("planet_class") or ""
    if pc in _CLASS_KIND:
        return _CLASS_KIND[pc]
    if "gas giant" in pc.lower() or pc == "Water giant":
        return "gas_giant"
    return None


def parent_id(b: dict):
    """Immediate parent's body id (planet or star), None for a barycentre /
    no parent data. Bodies are keyed on `id` — see docs/architecture.md."""
    for p in b.get("parents") or []:
        for kind, pid in p.items():
            return pid if kind in ("Planet", "Star") else None
    return None


def _short(rec_name: str, body_name: str | None) -> str:
    n = body_name or "?"
    if rec_name and n.startswith(rec_name + " "):
        return n[len(rec_name) + 1:]
    return n


def score_system(rec: dict, body_economies: dict | None = None) -> dict:
    """{score, breakdown[{label, points}], tags[], economies[], highlights[], flags[]}."""
    bodies = list((rec.get("bodies") or {}).values())
    by_id = {b.get("id"): b for b in bodies}
    name = rec.get("name") or ""
    parts: list[tuple[str, float]] = []
    tags: list[str] = []
    flags: list[str] = []
    economies: set[str] = set()
    highlights: list[dict] = []

    def add(label, pts):
        if pts:
            parts.append((label, round(pts, 1)))

    kinds = [body_kind(b) for b in bodies]
    planets = [b for b, k in zip(bodies, kinds) if k and k not in ("star", "exotic_star")]
    # Too hot to build on the surface (observed cutoff, colonisation_model.too_hot).
    import colonisation_data
    hot_k = colonisation_data.load().get("hot_surface_k") or 10 ** 9
    landables = [b for b in planets if b.get("landable") and (b.get("temperature") or 0) <= hot_k]
    hot = sum(1 for b in planets if b.get("landable") and (b.get("temperature") or 0) > hot_k)
    if hot:
        flags.append(f"{hot} landable too hot to build on")

    # Headline worlds.
    for k, label, pts in (("elw", "Earth-like world", 30), ("water", "Water world", 18),
                          ("ammonia", "Ammonia world", 15)):
        n = sum(1 for kk in kinds if kk == k)
        if n:
            add(f"{n} × {label}", pts * n if n <= 2 else pts * 2 + (n - 2) * pts / 3)
            tags.append(f"{n} {label.split()[0] if k != 'elw' else 'ELW'}")

    # Landables — settlements, hubs, planetary ports.
    if landables:
        add(f"{len(landables)} landable", min(30, 3 * len(landables)))
        tags.append(f"{len(landables)} landable")
        atmo = sum(1 for b in landables if has_atmosphere(b))
        if atmo:
            add(f"{atmo} landable with atmosphere", min(10, 2 * atmo))
    else:
        flags.append("no landables scanned")

    # Strong-link combos: landable moons of a headline world or gas giant.
    combo_pts = 0.0
    for b in landables:
        par = by_id.get(parent_id(b))
        pk = body_kind(par) if par else None
        if pk in ("elw", "water", "ammonia"):
            combo_pts += 8
            highlights.append({"body": _short(name, b.get("name")),
                               "note": f"landable moon of a {par.get('planet_class')}"})
        elif pk == "gas_giant":
            combo_pts += 2
    add("landable moons of key worlds / gas giants", min(24, combo_pts))

    # Rings and reserves.
    ringed = [b for b in bodies if b.get("rings")]
    if ringed:
        rich = [b for b in ringed if b.get("reserve_level") in RICH_RESERVES]
        add(f"{len(ringed)} ringed bod{'y' if len(ringed) == 1 else 'ies'}", min(12, 4 * len(ringed)))
        if rich:
            add("Major/Pristine reserves", min(10, 5 * len(rich)))
            tags.append("rich rings")
        else:
            tags.append("rings")
        if any(b.get("reserve_level") in POOR_RESERVES for b in ringed):
            flags.append("depleted/low reserves")

    # Signals on landables.
    bio = [b for b in landables if (b.get("biological_count") or 0) > 0]
    geo = [b for b in landables if (b.get("geological_count") or 0) > 0]
    if bio:
        add(f"bio signals on {len(bio)} landable", min(12, 3 * len(bio)))
        tags.append(f"bio ×{len(bio)}")
    if geo:
        add(f"geo signals on {len(geo)} landable", min(8, 2 * len(geo)))
        tags.append(f"geo ×{len(geo)}")
    volc = [b for b in landables if b.get("volcanism")]
    if volc:
        add(f"volcanism on {len(volc)} landable", min(4, len(volc)))

    terra = [b for b in planets if (b.get("terraform") or "").lower().startswith("terraform")]
    if terra:
        add(f"{len(terra)} terraformable", min(15, 5 * len(terra)))
        tags.append(f"{len(terra)} terraformable")

    exotic = sorted({EXOTIC_STAR_LABEL.get(b["star_type"], "White dwarf")
                     for b in bodies if is_exotic_star(b.get("star_type"))})
    if exotic:
        add(", ".join(exotic), 8 * len(exotic))
        tags.extend(exotic)

    n_bodies = max(rec.get("body_count") or 0, len(bodies))
    add(f"{n_bodies} bodies", min(20, 0.5 * n_bodies))

    # Far-flung headline worlds are a long supercruise per delivery.
    far = [b for b, k in zip(bodies, kinds)
           if k in ("elw", "water", "ammonia") and (b.get("distance_ls") or 0) > 50000]
    if far:
        add("key worlds over 50,000 ls out", -5 * len(far))
        flags.append("far key worlds")

    # Economies a "colony" port could take on here.
    for b, k in zip(bodies, kinds):
        if k and body_economies:
            economies.update(body_economies.get(k, []))
    if ringed:
        economies.add("Extraction")

    score = sum(p for _, p in parts)
    if not rec.get("fully_fss"):
        score *= 0.85
        flags.append("partial scan")
    return {
        "score": round(score, 1),
        "breakdown": [{"label": l, "points": p} for l, p in parts],
        "tags": tags,
        "economies": sorted(economies),
        "highlights": highlights[:6],
        "flags": flags,
    }


def is_candidate(rec: dict) -> bool:
    """Unpopulated, actually visited (not a VisitedStarsCache-only row), and
    with at least one scanned planet to judge."""
    if (rec.get("population") or 0) > 0 or rec.get("cache_only"):
        return False
    if rec.get("economy_raw") == "$economy_Colony;":
        return False
    return any(body_kind(b) not in (None, "star", "exotic_star")
               for b in (rec.get("bodies") or {}).values())


def distance_ly(a, b) -> float:
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


class PopulatedIndex:
    """Populated systems you've visited, bucketed on a CLAIM_RANGE_LY grid so
    "nearest within range" checks 27 cells instead of every system."""

    def __init__(self, systems: dict):
        self.cell = CLAIM_RANGE_LY
        self.grid: dict[tuple, list] = {}
        for r in systems.values():
            pos = r.get("star_pos")
            if (r.get("population") or 0) > 0 and pos:
                self.grid.setdefault(self._key(pos), []).append((r["name"], pos))

    def _key(self, pos):
        return tuple(int(math.floor(c / self.cell)) for c in pos)

    def nearest(self, pos) -> dict | None:
        if not pos:
            return None
        kx, ky, kz = self._key(pos)
        best = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for nm, p in self.grid.get((kx + dx, ky + dy, kz + dz), ()):
                        d = distance_ly(pos, p)
                        if d <= self.cell and (best is None or d < best[1]):
                            best = (nm, d)
        return {"system": best[0], "dist": round(best[1], 2)} if best else None


def rank(systems: dict, origin=None, body_economies: dict | None = None) -> list[dict]:
    """Every candidate system, best first."""
    pops = PopulatedIndex(systems)
    out = []
    for rec in systems.values():
        if not is_candidate(rec):
            continue
        s = score_system(rec, body_economies)
        pos = rec.get("star_pos")
        out.append({
            "system": rec["name"],
            "system_address": rec.get("system_address"),
            "star_pos": pos,
            "dist": round(distance_ly(origin, pos), 1) if origin and pos else None,
            "body_count": rec.get("body_count") or len(rec.get("bodies") or {}),
            "fully_fss": bool(rec.get("fully_fss")),
            "region": rec.get("region"),
            "last_seen": rec.get("last_seen"),
            "near_populated": pops.nearest(pos),
            **s,
        })
    out.sort(key=lambda r: (-r["score"], r["system"]))
    return out


# ---------------------------------------------------------------------------
# Live check (inputs fetched by app.py: one EDSM sphere, one Spansh dump)
# ---------------------------------------------------------------------------

_CARRIER_TYPES = {"drake-class carrier", "fleet carrier", "javelin-class carrier"}


def _stations(dump_system: dict | None) -> list[dict]:
    if not dump_system:
        return []
    out = list(dump_system.get("stations") or [])
    for b in dump_system.get("bodies") or []:
        out.extend(b.get("stations") or [])
    return [s for s in out if (s.get("type") or "").lower() not in _CARRIER_TYPES]


def classify_check(name: str, star_pos, sphere: list[dict] | None,
                   dump_system: dict | None) -> dict:
    """Combine an EDSM 15 ly sphere and a Spansh system dump into one verdict:

      populated    — someone lives there already
      claimed      — no population yet but stations / construction exist
      claimable    — empty, and a populated system is within 15 ly
      out-of-range — empty, nothing populated within 15 ly
      unknown      — not enough data came back to say
    """
    stations = _stations(dump_system)
    pop = (dump_system or {}).get("population") or 0
    neighbours = []
    target_info = None
    for row in sphere or []:
        info = row.get("information") or {}
        if (row.get("name") or "").lower() == name.lower():
            target_info = info
            continue
        if (info.get("population") or 0) > 0:
            neighbours.append({"system": row.get("name"), "dist": row.get("distance"),
                               "population": info.get("population")})
    neighbours.sort(key=lambda n: n["dist"] if n["dist"] is not None else 99)
    pop = max(pop, (target_info or {}).get("population") or 0)

    if pop > 0:
        status = "populated"
    elif stations:
        status = "claimed"
    elif sphere is None:
        status = "unknown"
    elif neighbours and (neighbours[0]["dist"] or 99) <= CLAIM_RANGE_LY:
        status = "claimable"
    else:
        status = "out-of-range"
    return {
        "system": name,
        "status": status,
        "population": pop,
        "stations": [{"name": s.get("name"), "type": s.get("type")} for s in stations][:12],
        "nearest_populated": neighbours[0] if neighbours else None,
        "populated_in_range": len(neighbours),
        "sources": {"edsm": sphere is not None, "spansh": dump_system is not None},
    }
