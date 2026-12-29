"""local_superlatives.py — record-holder categories (largest star, most bodies,
most distinct types, most high-value worlds, most stars) scoped to only the
systems in *your own* journals.

A galaxy-wide version (querying Spansh's search API live) was built and then
scrapped: getting an accurate "most bodies"/"most diverse" answer meant a query
costing ~79s and ~15MB *per page*, and the other categories needed their own
separate paginated sweeps — too much load on Spansh/EDSM for data that EDAstro
already publishes as a galaxy-wide leaderboard. This module answers a different,
narrower question instead: "what's the best you've actually found," computed
with zero network calls as a pure pass over the already-parsed corpus
`parse_all()` returns.
"""
from __future__ import annotations

import orbits

SOLAR_RADIUS_M = 6.957e8
LS = orbits.LS

# most_compact_system needs a real "full system" to be meaningful — a lone
# planet has nothing far out, so it would trivially "win" on emptiness rather
# than compactness.
MIN_BODIES_FOR_COMPACT = 5

HIGH_VALUE_PLANET_CLASSES = {"Earth-like world", "Water world", "Ammonia world"}

# Journal StarType for a stellar-mass black hole is "H"; Sagittarius A* reports
# as "SuperMassiveBlackHole" (matched case-insensitively, same as rarity_detectors.py).
BLACK_HOLE_TYPES = {"H", "SUPERMASSIVEBLACKHOLE"}

LEADERBOARD_SIZE = 10


def largest_stars(systems: dict) -> dict:
    """Top stars by solar radius among bodies you've personally scanned."""
    entries = []
    for name, rec in systems.items():
        for b in (rec.get("bodies") or {}).values():
            if not b.get("star_type") or not b.get("radius"):
                continue
            entries.append({
                "name": b.get("name") or name,
                "subtype": b.get("star_type"),
                "solar_radius": b["radius"] / SOLAR_RADIUS_M,
                "system_name": name,
            })
    entries.sort(key=lambda e: -e["solar_radius"])
    return {"entries": entries[:LEADERBOARD_SIZE]}


def largest_black_hole(systems: dict) -> dict:
    """Highest-mass black hole (solar masses) among bodies you've personally
    scanned — stellar-mass ("H") and Sagittarius A* ("SuperMassiveBlackHole")
    both count."""
    entries = []
    for name, rec in systems.items():
        for b in (rec.get("bodies") or {}).values():
            st = (b.get("star_type") or "").upper()
            if st not in BLACK_HOLE_TYPES or b.get("mass_em") is None:
                continue
            entries.append({
                "name": b.get("name") or name,
                "subtype": b.get("star_type"),
                "solar_masses": b["mass_em"],
                "system_name": name,
            })
    entries.sort(key=lambda e: -e["solar_masses"])
    return {"entries": entries[:LEADERBOARD_SIZE]}


def most_bodies(systems: dict) -> dict:
    """Top systems by total body count (honk total, matching the galaxy-wide
    metric's semantics — falls back to scanned-body count if never honked)."""
    entries = []
    for name, rec in systems.items():
        count = rec.get("body_count") or len(rec.get("bodies") or {})
        if not count:
            continue
        entries.append({"system_name": name, "body_count": count})
    entries.sort(key=lambda e: -e["body_count"])
    return {"entries": entries[:LEADERBOARD_SIZE]}


def most_diverse(systems: dict) -> dict:
    """Most distinct star/planet subtypes scanned in one system."""
    entries = []
    for name, rec in systems.items():
        subtypes = {
            (b.get("star_type") or b.get("planet_class"))
            for b in (rec.get("bodies") or {}).values()
            if b.get("star_type") or b.get("planet_class")
        }
        if not subtypes:
            continue
        entries.append({
            "system_name": name,
            "distinct_types": len(subtypes),
            "body_count": rec.get("body_count") or len(rec.get("bodies") or {}),
        })
    entries.sort(key=lambda e: -e["distinct_types"])
    return {"entries": entries[:LEADERBOARD_SIZE]}


def most_stars(systems: dict) -> dict:
    """Most actual stars (not planetary bodies) scanned in one system."""
    entries = []
    for name, rec in systems.items():
        count = sum(1 for b in (rec.get("bodies") or {}).values() if b.get("star_type"))
        if not count:
            continue
        entries.append({"system_name": name, "star_count": count})
    entries.sort(key=lambda e: -e["star_count"])
    return {"entries": entries[:LEADERBOARD_SIZE]}


def most_valuable(systems: dict) -> dict:
    """Most high-value worlds (ELW / Water world / Ammonia world / Terraformable)
    scanned in one system — an exact count, unlike the galaxy-wide version's
    sampled approximation, since this only ever walks your own logs."""
    entries = []
    for name, rec in systems.items():
        kinds = []
        for b in (rec.get("bodies") or {}).values():
            pc = b.get("planet_class")
            tags = []
            if pc in HIGH_VALUE_PLANET_CLASSES:
                tags.append(pc)
            if b.get("terraform") == "Terraformable":
                tags.append("Terraformable")
            if tags:
                kinds.append(" + ".join(tags))  # one entry per body, however many tags it earned
        if not kinds:
            continue
        entries.append({"system_name": name, "high_value_count": len(kinds), "kinds": kinds})
    entries.sort(key=lambda e: -e["high_value_count"])
    return {"entries": entries[:LEADERBOARD_SIZE]}


def widest_orbit_span(systems: dict) -> dict:
    """Systems with the biggest spread between the outermost body's apoapsis
    and the innermost non-star body's periapsis — how far you'd have to fly to
    see everything in your own logs. Stars are excluded from both ends (a wide
    stellar companion is normal architecture, same exclusion orbits.odd_orbits
    already makes) — this is about the *planetary* system's own scale."""
    entries = []
    for name, rec in systems.items():
        bodies = [b for b in (rec.get("bodies") or {}).values() if not b.get("star_type")]
        geos = [g for b in bodies if (g := orbits._geometry(b))]
        if len(geos) < 2:
            continue
        span_m = max(apo for apo, _ in geos) - min(peri for _, peri in geos)
        if span_m <= 0:
            continue
        entries.append({"system_name": name, "span_ls": span_m / LS, "body_count": len(bodies)})
    entries.sort(key=lambda e: -e["span_ls"])
    return {"entries": entries[:LEADERBOARD_SIZE]}


def most_compact_system(systems: dict) -> dict:
    """Smallest full system — outermost non-star body's semi-major axis —
    among systems with at least MIN_BODIES_FOR_COMPACT bodies, so a lone
    planet doesn't trivially 'win' by having nothing far out to compare
    against."""
    entries = []
    for name, rec in systems.items():
        bodies = list((rec.get("bodies") or {}).values())
        if len(bodies) < MIN_BODIES_FOR_COMPACT:
            continue
        smas = [b.get("semi_major") for b in bodies
                if not b.get("star_type") and b.get("semi_major")]
        if not smas:
            continue
        entries.append({"system_name": name, "outermost_ls": max(smas) / LS,
                        "body_count": len(bodies)})
    entries.sort(key=lambda e: e["outermost_ls"])
    return {"entries": entries[:LEADERBOARD_SIZE]}


def greatest_temperature_range(systems: dict) -> dict:
    """Biggest spread between the hottest and coldest scanned body in one
    system — a real record, not a per-body extreme (see rarity_detectors.py's
    extreme_temperature for the single-body version of "notable")."""
    entries = []
    for name, rec in systems.items():
        temps = [b.get("temperature") for b in (rec.get("bodies") or {}).values()
                 if b.get("temperature")]
        if len(temps) < 2:
            continue
        rng = max(temps) - min(temps)
        if rng <= 0:
            continue
        entries.append({"system_name": name, "range_k": rng,
                        "hottest_k": max(temps), "coldest_k": min(temps)})
    entries.sort(key=lambda e: -e["range_k"])
    return {"entries": entries[:LEADERBOARD_SIZE]}
