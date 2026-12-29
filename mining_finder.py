"""mining_finder.py — nearest ring-hotspot search.

Merges the commander's own journal-derived hotspots (mining_events.parse_hotspots
— rings they've personally DSS-probed) with Spansh's public per-system dump data,
so "where's the nearest Platinum" isn't limited to the ~100-odd rings this one
commander has flown to. Ranking/merging is pure and tested here; the network
orchestration (a Spansh sphere search + per-candidate-system dump fetch, both
already-proven call shapes used elsewhere in this app — see sweep.py and
app.py's spansh_system()) lives in app.py's route.

Deliberately NOT a live-updating tab: scanning N nearby systems' full dumps
is real network cost, so this only runs on an explicit search, same spirit as
Spiral Sweep.
"""
from __future__ import annotations

import math

# Canonical commodity names, keyed by every variant actually observed in the
# wild — Spansh's internal dump keys, and the journal's own Type_Localised,
# which does NOT always match the "community standard" full name. Confirmed
# against a live journal: MiningRefined and SAASignalsFound both emit "Low
# Temp. Diamonds" (not "Low Temperature Diamonds") and "Void Opal" (singular,
# not "Void Opals") — an exact-match filter silently dropped real hotspots
# over this before it was caught. The canonical form here is whatever the
# journal actually displays, since that's what Log/Hotspots already show;
# every other source normalizes to match it. Lookup is case-insensitive —
# a bare Type without Type_Localised has also been seen lowercased
# ("tritium"), and the journal itself hasn't been perfectly consistent.
COMMODITY_ALIASES = {
    "lowtemperaturediamond": "Low Temp. Diamonds",
    "low temperature diamonds": "Low Temp. Diamonds",
    "low temp. diamonds": "Low Temp. Diamonds",
    "opal": "Void Opal",
    "void opals": "Void Opal",
    "void opal": "Void Opal",
    "tritium": "Tritium",
}


def normalize_commodity(name: str | None) -> str | None:
    if not name:
        return name
    return COMMODITY_ALIASES.get(name.strip().lower(), name)


def rings_from_dump(bodies: list[dict]) -> list[dict]:
    """Ring hotspot rows from one Spansh system dump's body list. A ring with
    no signals block (nobody's DSS-probed it and uploaded via EDDN) yields no
    row — Spansh has no ring-composition data absent a real scan, same as
    this app's own journal-only hotspot log."""
    out: list[dict] = []
    for b in bodies or []:
        for r in (b.get("rings") or []):
            sig_block = r.get("signals") or {}
            signals = sig_block.get("signals") or {}
            if not signals:
                continue
            out.append({
                "body": r.get("name"),
                "ring_type": r.get("type"),
                "hotspots": [{"commodity": normalize_commodity(c), "count": n}
                             for c, n in signals.items()],
                "updated_at": sig_block.get("updateTime"),
            })
    return out


def distance_ly(a, b) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def rank(candidates: list[dict], origin_pos, commodity: str | None = None,
         limit: int = 25) -> list[dict]:
    """candidates: [{"system", "body", "star_pos": [x,y,z] | None, "hotspots":
    [{"commodity","count"}], "source": "journal"|"spansh", "timestamp"
    (journal) or "updated_at" (spansh)}].

    Dedupes by (system, body) — a ring you've personally probed AND Spansh
    also has data for merges into one row carrying both provenances, rather
    than showing the same ring twice. Filters to `commodity` when given —
    both sides run through normalize_commodity() first, so a journal
    candidate's "Low Temp. Diamonds" matches a filter of "Low Temperature
    Diamonds" (or vice versa) rather than silently failing an exact-string
    match. Sorts nearest-first, truncates to `limit`. Candidates with no
    known position are dropped — there's nothing to rank them against."""
    commodity_norm = normalize_commodity(commodity)
    by_key: dict[tuple, dict] = {}
    for c in candidates:
        if not c.get("star_pos"):
            continue
        hotspots = c.get("hotspots") or []
        if commodity_norm:
            hotspots = [h for h in hotspots
                        if (normalize_commodity(h.get("commodity")) or "").lower() == commodity_norm.lower()]
            if not hotspots:
                continue

        key = (c.get("system"), c.get("body"))
        existing = by_key.get(key)
        if existing is None:
            by_key[key] = {
                "system": c.get("system"),
                "body": c.get("body"),
                "star_pos": c.get("star_pos"),
                "hotspots": list(hotspots),
                "sources": [c.get("source")],
                "journal_seen": c.get("timestamp") if c.get("source") == "journal" else None,
                "spansh_updated_at": c.get("updated_at") if c.get("source") == "spansh" else None,
            }
            continue

        if c.get("source") not in existing["sources"]:
            existing["sources"].append(c.get("source"))
        seen = {h["commodity"] for h in existing["hotspots"]}
        for h in hotspots:
            if h["commodity"] not in seen:
                existing["hotspots"].append(h)
                seen.add(h["commodity"])
        if c.get("source") == "journal" and c.get("timestamp"):
            existing["journal_seen"] = c.get("timestamp")
        elif c.get("source") == "spansh" and c.get("updated_at"):
            existing["spansh_updated_at"] = c.get("updated_at")

    rows = list(by_key.values())
    for r in rows:
        r["distance_ly"] = round(distance_ly(origin_pos, r["star_pos"]), 1)
    rows.sort(key=lambda r: r["distance_ly"])
    return rows[:limit]
