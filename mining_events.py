"""mining_events.py — parses mining-related journal events into a structured log.

Pure function over a list of raw event dicts — no journal-file I/O, no
dependency on parser.py's internals — so it's directly unit-testable with
synthetic event dicts, same spirit as bio_values.py's species lookup table.
parser.py collects the RELEVANT_EVENTS during its single pass over the
journal and hands the raw list to parse_events() once, at the end.
"""
from __future__ import annotations

# Event types this module cares about.
RELEVANT_EVENTS = {
    "ProspectedAsteroid", "MiningRefined", "AsteroidCracked", "LaunchDrone",
    "MaterialCollected", "LaunchSRV", "DockSRV",
}

# The Rhino is Odyssey's surface-mining SRV (added ~Sept 2026): the ship
# drop-deploys it onto a landable body rather than actually landing (no
# Touchdown/Liftoff pair fires around it), and it mines "Planetary Mining
# Location" DSS sites — a different mechanic from ring mining, sharing only
# MiningRefined as a journal event. LaunchSRV/DockSRV fire for every SRV type
# (buggies included); MaterialCollected fires constantly for on-foot looting
# too. parser.py only forwards these to mining_raw while the Rhino is
# deployed, so the checks below are a defensive belt-and-suspenders, same
# spirit as LaunchDrone's MINING_DRONE_TYPES filter.
RHINO_SRV_TYPE = "mev_rhino"

# MarketSell isn't a mining event on its own — it's collected here only so
# mining_scoring.py can cross-reference sales against commodities this
# commander has actually refined (see mining_scoring.mining_sale_profit).
# Trading's own tab (a later phase) will parse MarketSell/MarketBuy in full;
# this is a narrow, mining-scoped read of the same event, not a shared model.
SALE_EVENTS = {"MarketSell"}

# SAASignalsFound also fires for a planet's bio/geo signal breakdown (already
# handled elsewhere in parser.py) — that shape uses prefixed pseudo-types like
# "$SAA_SignalType_Geological;". A ring's DSS-probed mineral hotspots use raw
# commodity keys with no prefix ("LowTemperatureDiamond", "Alexandrite", …),
# which is what parse_hotspots() below filters for. Collected as its own set
# so parser.py's existing planetary-signal handling is untouched.
HOTSPOT_EVENTS = {"SAASignalsFound"}

# LaunchDrone also fires for non-mining drone types (FuelTransfer, Repair,
# Decontamination) — only these three are mining-relevant.
MINING_DRONE_TYPES = {"Prospector", "Collection", "Hatchbreaker"}


def _materials(ev: dict) -> list[dict]:
    out = []
    for m in ev.get("Materials") or []:
        name = m.get("Name_Localised") or m.get("Name")
        if name:
            out.append({"name": name, "proportion": m.get("Proportion")})
    return out


def parse_events(events: list[dict]) -> list[dict]:
    """Turn raw ProspectedAsteroid/MiningRefined/AsteroidCracked/LaunchDrone
    events (already in journal order) into a chronological log of structured
    mining records. Non-mining LaunchDrone types are dropped.

    None of these events names a system or a ring — parser.py injects `_system`
    (its already-tracked last-jumped system) and `_ring` (from the
    SupercruiseExit that dropped you into the ring), same enrichment pattern
    trading_events.py relies on. Both ride through onto every record so
    mining_sessions.py can group by where you were; tests can set them directly
    without touching parser.py. `_body` is the equivalent for Rhino surface
    sessions (from ApproachBody), since those never have a ring at all."""
    log: list[dict] = []
    for ev in events:
        event = ev.get("event")
        ts = ev.get("timestamp")
        where = {"system": ev.get("_system"), "ring": ev.get("_ring"),
                 "surface_body": ev.get("_body")}

        if event == "ProspectedAsteroid":
            log.append({
                "timestamp": ts,
                "kind": "prospected",
                "content": ev.get("Content_Localised") or ev.get("Content"),
                "materials": _materials(ev),
                "motherlode": (ev.get("MotherlodeMaterial_Localised")
                               or ev.get("MotherlodeMaterial")),
                "remaining": ev.get("Remaining"),
                **where,
            })

        elif event == "MiningRefined":
            log.append({
                "timestamp": ts,
                "kind": "refined",
                "commodity": ev.get("Type_Localised") or ev.get("Type"),
                **where,
            })

        elif event == "AsteroidCracked":
            log.append({
                "timestamp": ts,
                "kind": "cracked",
                "body": ev.get("Body"),
                **where,
            })

        elif event == "LaunchDrone":
            drone_type = ev.get("Type")
            if drone_type in MINING_DRONE_TYPES:
                log.append({
                    "timestamp": ts,
                    "kind": "drone_launched",
                    "drone_type": drone_type,
                    **where,
                })

        elif event == "MaterialCollected":
            # Category "Raw" is the engineering-material pickups the Rhino's
            # scanner scoops up alongside its refinery; Data/Consumable/Item
            # pickups (backpack loot, ammo, etc.) aren't mining and parser.py
            # shouldn't be forwarding them here at all.
            if ev.get("Category") == "Raw":
                log.append({
                    "timestamp": ts,
                    "kind": "material_collected",
                    "name": ev.get("Name_Localised") or ev.get("Name"),
                    "count": ev.get("Count"),
                    **where,
                })

        elif event == "LaunchSRV":
            if ev.get("SRVType") == RHINO_SRV_TYPE:
                log.append({"timestamp": ts, "kind": "srv_deployed", **where})

        elif event == "DockSRV":
            if ev.get("SRVType") == RHINO_SRV_TYPE:
                log.append({"timestamp": ts, "kind": "srv_recovered", **where})

    return log



# "$PlanetaryMiningLocation_Name;" is a landable-body DSS signal (a location
# count, like Human/Geological), not a sellable commodity — it doesn't start
# with "$SAA_SignalType_" so it used to slip past the filter below and get
# mislabelled as a ring hotspot ("commodity": "Planetary Mining Location").
# See parse_planetary_mining_sites() for its real home.
_NON_COMMODITY_SIGNAL_TYPES = {"$PlanetaryMiningLocation_Name;"}


def parse_hotspots(events: list[dict]) -> list[dict]:
    """DSS-probed ring mineral hotspots — system/ring/commodity/signal count,
    entirely from the commander's own journal. A SAASignalsFound event whose
    Signals are all prefixed pseudo-types (planetary bio/geo) yields no rows
    here; only raw commodity-keyed signals (ring hotspots) do."""
    out: list[dict] = []
    for ev in events:
        if ev.get("event") != "SAASignalsFound":
            continue
        hotspots = [
            {"commodity": s.get("Type_Localised") or s.get("Type"), "count": s.get("Count")}
            for s in (ev.get("Signals") or [])
            if s.get("Type") and not str(s["Type"]).startswith("$SAA_SignalType_")
            and s["Type"] not in _NON_COMMODITY_SIGNAL_TYPES
        ]
        if not hotspots:
            continue
        out.append({
            "timestamp": ev.get("timestamp"),
            "system_address": ev.get("SystemAddress"),
            "body": ev.get("BodyName"),
            "hotspots": hotspots,
        })
    return out


def parse_planetary_mining_sites(events: list[dict]) -> list[dict]:
    """DSS-probed "Planetary Mining Location" counts on landable bodies — the
    Rhino's hunting grounds. Same SAASignalsFound events parse_hotspots()
    reads (see HOTSPOT_EVENTS), just pulling out the one pseudo-type that
    isn't a ring commodity."""
    out: list[dict] = []
    for ev in events:
        if ev.get("event") != "SAASignalsFound":
            continue
        count = next(
            (s.get("Count") for s in (ev.get("Signals") or [])
             if s.get("Type") == "$PlanetaryMiningLocation_Name;"),
            None,
        )
        if count is None:
            continue
        out.append({
            "timestamp": ev.get("timestamp"),
            "system_address": ev.get("SystemAddress"),
            "body": ev.get("BodyName"),
            "count": count,
        })
    return out


def parse_market_sells(events: list[dict]) -> list[dict]:
    """MarketSell events as structured records, for mining_scoring's sale
    cross-reference. Not a general trading log — see SALE_EVENTS above."""
    out: list[dict] = []
    for ev in events:
        if ev.get("event") != "MarketSell":
            continue
        out.append({
            "timestamp": ev.get("timestamp"),
            "commodity": ev.get("Type_Localised") or ev.get("Type"),
            "count": ev.get("Count"),
            "total_sale": ev.get("TotalSale"),
        })
    return out
