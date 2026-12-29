"""colonisation_events.py — System Colonisation journal events, normalised.

Five events, all fired while docked or right after a claim:

    ColonisationSystemClaim         StarSystem, SystemAddress
    ColonisationSystemClaimRelease  StarSystem, SystemAddress
    ColonisationBeaconDeployed      timestamp only — placed by the parser's
                                    current system
    ColonisationConstructionDepot   MarketID, ConstructionProgress (0..1),
                                    ConstructionComplete, ConstructionFailed,
                                    ResourcesRequired[{Name, Name_Localised,
                                    RequiredAmount, ProvidedAmount, Payment}]
    ColonisationContribution        MarketID, Contributions[{Name,
                                    Name_Localised, Amount}]

Neither depot event names its station or system, so the parser tags each one
with where you're docked (`_dock`: the last Docked/Location-while-docked).
The depot snapshot fires every time the construction screen is opened, and
most repeat the last one exactly — those are dropped here.

Station names carry the site kind (verified against real journals, HIP 17468,
2026-09): the Colonisation Ship docks as
"$EXT_PANEL_ColonisationShip; Boscovich Territory" with StationType
"SurfaceStation" (so the type alone can't tell it apart), and later builds as
"Orbital Construction Site: Rippert Sanctuary" /
"Planetary Construction Site: Nightingale Prospect".
"""
from __future__ import annotations

import re

RELEVANT_EVENTS = {
    "ColonisationSystemClaim",
    "ColonisationSystemClaimRelease",
    "ColonisationBeaconDeployed",
    "ColonisationConstructionDepot",
    "ColonisationContribution",
}

# Docks are passed in too (DOCK_EVENTS), but only kept for systems with
# colonisation activity: they're how a finished build is recognised. A
# Colonisation Ship never reports completion if someone else makes the last
# delivery — real journals, HIP 17468: Boscovich Territory's last depot read
# 99.6%, and nine minutes later a new market (first "Neilson Point", then
# "Tamara Elizabeth", StationType Ocellus) was docked at in the same system.
DOCK_EVENTS = {"Docked"}

# Docks that are never the result of a build here.
NOT_BUILT_TYPES = {"FleetCarrier", "MegaShip", "SpaceConstructionDepot",
                   "PlanetaryConstructionDepot", ""}

# EDMC's pattern for the colonisation ship's panel name (with or without an
# index and a trailing proper name).
_COLONY_SHIP_RE = re.compile(r"^\$EXT_PANEL_ColonisationShip(?::#index=\d+)?;\s*(.*)$")
_SITE_PREFIXES = (
    ("Orbital Construction Site:", "orbital"),
    ("Planetary Construction Site:", "surface"),
)


def _pads(lp: dict | None) -> dict | None:
    """Docked's LandingPads {"Small": 4, "Medium": 4, "Large": 2} → {"S", "M", "L"}."""
    if not isinstance(lp, dict):
        return None
    return {k[0]: int(lp.get(k) or 0) for k in ("Large", "Medium", "Small")}


def commodity_key(name: str | None) -> str:
    """`$Steel_name;` / `$cmmcomposite_name;` → `steel` / `cmmcomposite`."""
    k = (name or "").strip().lower()
    if k.startswith("$"):
        k = k[1:]
    if k.endswith("_name;"):
        k = k[: -len("_name;")]
    return k.rstrip(";")


def site_identity(station_name: str | None) -> tuple[str | None, str]:
    """(display name, site kind) from a docked station name.

    Kind is `primary` (the Colonisation Ship), `orbital` / `surface` (a later
    construction site), or `station` (anything else — a finished port).
    """
    if not station_name:
        return None, "unknown"
    m = _COLONY_SHIP_RE.match(station_name)
    if m:
        return (m.group(1).strip() or "Colonisation Ship"), "primary"
    for prefix, kind in _SITE_PREFIXES:
        if station_name.startswith(prefix):
            return station_name[len(prefix):].strip(), kind
    return station_name, "station"


def _place(ev: dict) -> dict:
    """System / station fields for a MarketID event, from the parser's tag —
    only trusted when the dock it remembers is the same market."""
    dock = ev.get("_dock") or {}
    if dock.get("market_id") != ev.get("MarketID"):
        dock = {}
    name, kind = site_identity(dock.get("station"))
    return {
        "system": dock.get("system") or ev.get("_system"),
        "system_address": dock.get("system_address"),
        "station": name,
        "station_raw": dock.get("station"),
        "site_kind": kind,
    }


def _resources(ev: dict) -> list[dict]:
    out = []
    for r in ev.get("ResourcesRequired") or []:
        out.append({
            "key": commodity_key(r.get("Name")),
            "name": r.get("Name_Localised") or commodity_key(r.get("Name")),
            "required": int(r.get("RequiredAmount") or 0),
            "provided": int(r.get("ProvidedAmount") or 0),
            "payment": int(r.get("Payment") or 0),
        })
    return out


def _depot_fingerprint(rec: dict) -> tuple:
    return (round(rec["progress"], 6), rec["complete"], rec["failed"],
            tuple((r["key"], r["provided"]) for r in rec["resources"]))


def parse_events(raw: list[dict]) -> list[dict]:
    """Normalised records in journal order, one `kind` each:
    claim / release / beacon / depot / contribution."""
    out: list[dict] = []
    last_depot: dict[int, tuple] = {}
    for ev in raw:
        event = ev.get("event")
        ts = ev.get("timestamp")
        if event in ("ColonisationSystemClaim", "ColonisationSystemClaimRelease"):
            out.append({
                "kind": "claim" if event == "ColonisationSystemClaim" else "release",
                "timestamp": ts,
                "system": ev.get("StarSystem") or ev.get("_system"),
                "system_address": ev.get("SystemAddress"),
            })
        elif event == "ColonisationBeaconDeployed":
            out.append({"kind": "beacon", "timestamp": ts, "system": ev.get("_system")})
        elif event == "ColonisationConstructionDepot":
            mid = ev.get("MarketID")
            if mid is None:
                continue
            rec = {
                "kind": "depot", "timestamp": ts, "market_id": mid, **_place(ev),
                "progress": float(ev.get("ConstructionProgress") or 0.0),
                "complete": bool(ev.get("ConstructionComplete")),
                "failed": bool(ev.get("ConstructionFailed")),
                "resources": _resources(ev),
            }
            fp = _depot_fingerprint(rec)
            if last_depot.get(mid) == fp:
                continue
            last_depot[mid] = fp
            out.append(rec)
        elif event == "Docked":
            out.append({"kind": "dock", "timestamp": ts, "market_id": ev.get("MarketID"),
                        "station": ev.get("StationName"), "station_type": ev.get("StationType") or "",
                        "system": ev.get("StarSystem") or ev.get("_system"),
                        "economies": {e.get("Name_Localised") or e.get("Name"): e.get("Proportion") or 0
                                      for e in ev.get("StationEconomies") or []},
                        # The station's faction and its state (no FactionState = none):
                        # Boom / Expansion push mined-goods prices up.
                        "faction": (ev.get("StationFaction") or {}).get("Name"),
                        "faction_state": (ev.get("StationFaction") or {}).get("FactionState") or "None",
                        "pads": _pads(ev.get("LandingPads"))})
        elif event == "ColonisationContribution":
            mid = ev.get("MarketID")
            if mid is None:
                continue
            items = [{
                "key": commodity_key(c.get("Name")),
                "name": c.get("Name_Localised") or commodity_key(c.get("Name")),
                "amount": int(c.get("Amount") or 0),
            } for c in ev.get("Contributions") or []]
            out.append({"kind": "contribution", "timestamp": ts, "market_id": mid,
                        **_place(ev), "items": items})
    active = {r["system"] for r in out if r["kind"] != "dock" and r.get("system")}
    return [r for r in out if r["kind"] != "dock"
            or (r["system"] in active and r["station_type"] not in NOT_BUILT_TYPES
                and not (r["station"] or "").startswith("$EXT_PANEL_ColonisationShip"))]
