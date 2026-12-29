"""operations_events.py — parses "Operations" journal events into a
structured log.

Pure function over a list of raw event dicts, same shape as
combat_events.py/mining_events.py — no journal I/O, directly unit-testable.

WHAT "OPERATIONS" IS
---------------------
Launched from a ship-panel button rather than picked up from a mission board:
you (optionally with up to 3 other commanders in a wing) fly to a randomly-
chosen real system and fight at a named site — a megaship, a cargo depot, a
"Frontline Runner" staging carrier. No MissionAccepted/MissionCompleted ever
fires. operations_runs.py reads each run's start, end, name and reward from the
logins around it; this module says WHERE it was: a site's internal name is
always prefixed "$Operations_" (e.g. "$Operations_CounterAttack_Megaship_name:
#index=1;", localised as "Hijacked Megaship") wherever a station name normally
shows, SupercruiseDestinationDrop's Type and Docked's StationName.

So this module produces a **site-visit log**: real timestamps and systems for
"an Operations site was visited here", not a mission history. Alongside it go
CLUES to which operation it was, for runs that never drop at a named site: the
site showing up on the scanner, a settlement approached, a dock at the
"Rescue Ship", getting out on a planet. Those mean nothing on their own (most
happen in ordinary play) and never make a run by themselves.
operations_scoring.py is what turns that into sessions, using wing_events.py
for the squad case where a much tighter boundary exists.
"""
from __future__ import annotations

RELEVANT_EVENTS = {"SupercruiseDestinationDrop", "Docked", "FSSSignalDiscovered",
                   "ApproachSettlement", "Disembark"}

VISITS = {"site_drop", "site_docked"}

_PREFIX = "$Operations_"


def _site_name(raw: str | None) -> str | None:
    if raw and raw.startswith(_PREFIX):
        return raw
    return None


def is_relevant(ev: dict) -> bool:
    """RELEVANT_EVENTS, minus the thousands of ordinary scanner signals."""
    event = ev.get("event")
    if event == "FSSSignalDiscovered":
        return bool(_site_name(ev.get("SignalName")))
    return event in RELEVANT_EVENTS


def parse_events(events: list[dict]) -> list[dict]:
    """Turn raw SupercruiseDestinationDrop/Docked events (already in journal
    order) into a chronological log of Operations site visits. Any drop or
    dock whose name isn't "$Operations_"-prefixed (or the Rescue Ship) is dropped — this is the
    overwhelming majority of both event types, which fire constantly for
    perfectly ordinary supercruise drops and station dockings."""
    log: list[dict] = []
    for ev in events:
        event = ev.get("event")
        ts = ev.get("timestamp")
        system = ev.get("_system")

        if event == "SupercruiseDestinationDrop":
            raw = ev.get("Type")
            if _site_name(raw):
                log.append({
                    "timestamp": ts,
                    "kind": "site_drop",
                    "system": system,
                    "site": ev.get("Type_Localised") or raw,
                })

        elif event == "Docked":
            raw = ev.get("StationName")
            if _site_name(raw):
                log.append({
                    "timestamp": ts,
                    "kind": "site_docked",
                    "system": system,
                    "site": ev.get("StationName_Localised") or raw,
                })
            elif raw == "Rescue Ship":  # exactly: the permanent ones are "Rescue Ship <name>"
                log.append({"timestamp": ts, "kind": "rescue_dock", "system": system, "site": raw})

        elif event == "FSSSignalDiscovered":
            raw = ev.get("SignalName")
            if _site_name(raw):
                log.append({"timestamp": ts, "kind": "signal", "system": system,
                            "site": ev.get("SignalName_Localised") or raw})

        elif event == "ApproachSettlement":
            log.append({"timestamp": ts, "kind": "settlement", "system": system,
                        "site": ev.get("Name_Localised") or ev.get("Name")})

        elif event == "Disembark" and ev.get("OnPlanet"):
            log.append({"timestamp": ts, "kind": "on_foot", "system": system, "site": None})

    return log
