"""Candidate scoring for visited systems.

Score a system by how well it matches Dark Wheel / Raxxla breadcrumbs.
Higher score = more worth a second look.
"""
from lore import is_old_worlds, nearest_anchor


def score_system(rec: dict) -> dict:
    """Return {score, hits: [breadcrumb_id, ...], anchor} for a system record."""
    score = 0
    hits = []

    name = rec.get("name", "")
    dist = rec.get("dist_from_sol")

    # Old Worlds Cluster membership — biggest single boost.
    if is_old_worlds(name):
        score += 40
        hits.append("old_worlds")

    # Proximity to a galaxy-wide Raxxla anchor (Pleiades, Witch Head, the core
    # Siren Song, …) — makes candidate ranking work far from Sol, not just near it.
    anchor = nearest_anchor(rec.get("star_pos"))
    if anchor:
        score += anchor["points"]
        hits.append("anchor:" + anchor["key"])

    # Distance tiers (mutually informative — closer = stronger).
    if dist is not None:
        if dist <= 100:
            score += 20
            hits.append("within_100ly")
        elif dist <= 500:
            score += 10
            hits.append("within_500ly")
        elif dist <= 1000:
            score += 3

    # Binary neutron pair — the strongest in-fiction breadcrumb.
    if rec.get("neutron_count", 0) >= 2:
        score += 50
        hits.append("binary_neutron")
    elif rec.get("neutron_count", 0) == 1:
        score += 8
        hits.append("neutron")

    # Black hole — "doorway between dimensions" angle.
    if rec.get("black_hole_count", 0) > 0:
        score += 12
        hits.append("black_hole")

    # Habitable / exotic worlds.
    if rec.get("earthlike_count", 0) > 0:
        score += 10
        hits.append("earthlike")
    if rec.get("ammonia_count", 0) > 0:
        score += 8
        hits.append("ammonia")

    # Dark Wheel configuration combos — geometries the lore points at, worth more
    # together than apart.
    bh = rec.get("black_hole_count", 0)
    els = rec.get("earthlike_count", 0)
    neu = rec.get("neutron_count", 0)
    if bh and els:  # "doorway between dimensions" + a habitable world in one system
        score += 15
        hits.append("bh_elw")
    if bh and neu:
        score += 10
        hits.append("bh_neutron")
    # A "stellar wheel": 4+ stars in one system (gravitationally complex, on-theme).
    star_count = sum(1 for b in (rec.get("bodies") or {}).values() if b.get("star_type"))
    if not star_count:
        star_count = len(set(rec.get("star_types") or []))
    if star_count >= 4:
        score += 6
        hits.append("star_wheel")

    # Codex entries — Frontier auto-flags anomalies.
    codex_hits = len(rec.get("codex", []))
    if codex_hits > 0:
        score += min(15, 3 * codex_hits)
        hits.append("codex")

    # Unresolved USS — could mask hand-placed assets.
    if rec.get("unresolved_uss", 0) > 0:
        score += 5
        hits.append("unresolved_uss")

    # Multiple barycentres — gravitationally interesting.
    if len(rec.get("barycentres", [])) >= 2:
        score += 4
        hits.append("multi_barycentre")

    # Incomplete coverage penalty — needs return visit.
    # Skipped if the user manually marked the system fully FSS.
    resolved_fss = rec.get("manually_resolved") and (rec.get("resolution") or {}).get("fully_fss", True)
    if rec.get("honked") and not rec.get("fully_fss") and not resolved_fss:
        score += 2
        hits.append("needs_revisit")

    return {"score": score, "hits": hits, "anchor": anchor}


def rank_systems(systems: dict, limit: int = 50) -> list[dict]:
    """Score every system and return top N as a list of summaries."""
    out = []
    for name, rec in systems.items():
        s = score_system(rec)
        if s["score"] == 0 and rec.get("dist_from_sol") and rec["dist_from_sol"] > 1000:
            continue  # skip far-away null-score systems to reduce noise
        out.append({
            "name": name,
            "score": s["score"],
            "hits": s["hits"],
            "anchor": s.get("anchor"),
            "dist_from_sol": rec.get("dist_from_sol"),
            "star_pos": rec.get("star_pos"),
            "visits": rec.get("visits", 0),
            "body_count": rec.get("body_count", 0),
            "scanned_bodies": len(rec.get("scanned_bodies", [])),
            "honked": rec.get("honked", False),
            "fully_fss": rec.get("fully_fss", False),
            "manually_resolved": rec.get("manually_resolved", False),
            "neutron_count": rec.get("neutron_count", 0),
            "black_hole_count": rec.get("black_hole_count", 0),
            "earthlike_count": rec.get("earthlike_count", 0),
            "ammonia_count": rec.get("ammonia_count", 0),
            "codex_count": len(rec.get("codex", [])),
            "unresolved_uss": rec.get("unresolved_uss", 0),
        })
    out.sort(key=lambda r: (-r["score"], r.get("dist_from_sol") or 9e9))
    return out[:limit]
