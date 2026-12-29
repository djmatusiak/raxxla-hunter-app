"""crime_events.py — who you actually committed a crime against.

CommitCrime names its victim and nothing else: no ship, no rank, no faction,
no "this was a player". Your own scan of them does. ShipTargeted fires as the
target lock steps through its scan stages, and by the time you've killed
someone you have almost always locked and scanned them, so the most recent
scan carrying the victim's name is who they were:

    ShipTargeted  Ship "vulture", PilotName_Localised "System ATR",
                  PilotRank "Elite", LegalStatus "Clean"
    CommitCrime   murder, Victim "$ShipName_ATR_Independent;", Bounty 426600

The parser keeps a ScanBook (latest scan per pilot name — not every scan,
there are hundreds per fight) and hands each CommitCrime the matching scan as
`_scan`; combat_events.py folds `victim_fields()` into the crime record.

Player victims are flagged from the game's own markers only: a scanned pilot
named `$cmdr_decorate:#name=…` (NPCs are `$npc_name_decorate:…` or a
`$ShipName_…` key). A crime with no matching scan stays unflagged rather than
guessed — see crime_scoring.py for the PVPKill cross-check.

Verified against real journals (2026-10-05/06, HIP 17468): NPC victims are the
bare name ("Carsten Stiebens") matching the scan's #name=, authority victims
are the raw `$ShipName_…;` key matching the scan's raw PilotName.
"""
from __future__ import annotations

import re
from datetime import datetime

# Upper-case so tests/test_ignored_events.py sees it: ShipTargeted must never
# go back on parser.IGNORED_EVENTS while this module reads it.
SCAN_EVENTS = {"ShipTargeted"}

# A scan older than this is not "the ship you just killed" — names like
# "System Authority Vessel" repeat across every police ship you ever meet.
SCAN_MAX_AGE_S = 15 * 60

_DECORATED_NAME_RE = re.compile(r"#name=([^;]*);")


def _ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def _keys(*names: str | None) -> set[str]:
    """Every spelling a victim name can take: raw ($ShipName_…; / decorated),
    localised, and the bare #name= inside a decorated one — lower-cased."""
    out = set()
    for n in names:
        if not n:
            continue
        out.add(n.strip().lower())
        m = _DECORATED_NAME_RE.search(n)
        if m:
            out.add(m.group(1).strip().lower())
    return out


class ScanBook:
    """Latest scan per pilot name. Scan stages for the same lock arrive as
    separate events (stage 1 adds name + rank, stage 3 faction + legal
    status), so a new scan of the same pilot in the same ship merges onto the
    old one instead of replacing it."""

    def __init__(self, ship_name=None):
        # ship_name: internal key -> display name (parser.ship_display_name),
        # passed in so this module stays free of parser imports.
        self._ship_name = ship_name or (lambda k: k)
        self._by_key: dict[str, dict] = {}

    def note(self, ev: dict) -> None:
        raw = ev.get("PilotName")
        if not raw:
            return  # lock released / not yet scanned — nothing to attribute
        keys = _keys(raw, ev.get("PilotName_Localised"))
        prev = self._by_key.get(next(iter(keys)))
        scan = {k: v for k, v in {
            "timestamp": ev.get("timestamp"),
            "pilot_raw": raw,
            "pilot": ev.get("PilotName_Localised") or raw,
            "ship_raw": ev.get("Ship"),
            "ship": ev.get("Ship_Localised") or (self._ship_name(ev["Ship"]) if ev.get("Ship") else None),
            "rank": ev.get("PilotRank"),
            "faction": ev.get("Faction"),
            "legal_status": ev.get("LegalStatus"),
            "squadron": ev.get("SquadronID"),
            "power": ev.get("Power"),
        }.items() if v is not None}
        if prev and prev.get("ship_raw") == scan.get("ship_raw"):
            scan = {**prev, **scan}
        for k in keys:
            self._by_key[k] = scan

    def lookup(self, ev: dict) -> dict | None:
        """The scan matching a CommitCrime's victim, if recent enough."""
        when = _ts(ev.get("timestamp"))
        for k in _keys(ev.get("Victim"), ev.get("Victim_Localised")):
            scan = self._by_key.get(k)
            if not scan:
                continue
            seen = _ts(scan.get("timestamp"))
            if when and seen and 0 <= (when - seen).total_seconds() <= SCAN_MAX_AGE_S:
                return scan
        return None


def victim_kind(raw_victim: str | None, scan: dict | None) -> str | None:
    """'cmdr', 'authority' (police / ATR), 'npc', or None when the journal
    doesn't say — a bare name with no scan could be either."""
    pilot_raw = (scan or {}).get("pilot_raw") or ""
    if pilot_raw.startswith("$cmdr_decorate"):
        return "cmdr"
    raw_victim = raw_victim or ""
    if any(n.startswith(("$ShipName_Police", "$ShipName_ATR")) for n in (raw_victim, pilot_raw)):
        return "authority"
    if scan or raw_victim.startswith("$"):
        return "npc"
    return None


def victim_fields(ev: dict) -> dict:
    """Extra crime-record fields from a CommitCrime enriched with `_scan`."""
    scan = ev.get("_scan") or {}
    return {
        "victim_kind": victim_kind(ev.get("Victim"), scan or None),
        "victim_ship": scan.get("ship"),
        "victim_rank": scan.get("rank"),
        "victim_faction": scan.get("faction"),
        "victim_legal_status": scan.get("legal_status"),
        "victim_squadron": scan.get("squadron"),
    }


# --- the crime lifecycle around each CommitCrime ------------------------------
#
# Since 4.5 (Law & Disorder) a crime is unconfirmed until something confirms
# it, and the journal tells the story in events around the crime rather than
# in the crime itself (verified against real journals, 2026-12-13):
#
#   CommitCrime       Jurisdictions[{Name, Bounty|Fine, Confirmed, Hostile}]
#   CrimeConfirm      Jurisdictions[{Name, ConfirmedBounty, ConfirmedFine}] —
#                     confirms everything pending against that faction at once
#   CrimeBountyPayoff Jurisdictions[{Name, Bounty, Fine, CrimeTier}]
#   SupercruiseEntry  unconfirmed crimes clear ~7 s later; the clear itself
#                     is HUD-only, never written to the journal
#
# Hostile is NOT "you were seen": crimes that cleared clean were Hostile too.
# Older journals settle crimes with Resurrect "handin", PayBounties and
# PayFines. Where you were comes from ApproachSettlement / Docked, and each
# system's faction influence + your reputation from every FSDJump/Location/
# CarrierJump's Factions list.

CONTEXT_EVENTS = {
    "CrimeConfirm", "CrimeBountyPayoff", "PayBounties", "PayFines",
    "Resurrect", "Died", "SupercruiseEntry", "FSDJump", "CarrierJump",
    "Location", "Fileheader", "LoadGame", "Shutdown", "Docked", "Undocked",
    "ApproachSettlement", "Scanned", "CollectItems", "BackpackChange",
}

_SNAPSHOT_EVENTS = {"FSDJump", "Location", "CarrierJump"}


def _juris(ev: dict, bounty_key: str = "Bounty", fine_key: str = "Fine") -> list[dict]:
    return [{"faction": j.get("Name"), "bounty": j.get(bounty_key) or 0, "fine": j.get(fine_key) or 0}
            for j in ev.get("Jurisdictions") or [] if j.get("Name")]


def context_record(ev: dict, system: str | None) -> dict | None:
    """One compact record per lifecycle event (CONTEXT_EVENTS), or None.
    `system` is the system you were in when it was written."""
    event = ev.get("event")
    ts = ev.get("timestamp")
    base = {"timestamp": ts, "system": ev.get("StarSystem") or system}
    if event == "CrimeConfirm":
        return {**base, "kind": "confirm",
                "factions": _juris(ev, "ConfirmedBounty", "ConfirmedFine")}
    if event == "CrimeBountyPayoff":
        return {**base, "kind": "payoff", "global": bool(ev.get("WasGlobalPayoff")),
                "factions": _juris(ev)}
    if event in ("PayBounties", "PayFines"):
        return {**base, "kind": "pay_bounties" if event == "PayBounties" else "pay_fines",
                "amount": ev.get("Amount") or 0, "faction": ev.get("Faction_Localised") or ev.get("Faction"),
                "all": bool(ev.get("AllFines"))}
    if event == "Resurrect":
        return {**base, "kind": "resurrect", "option": ev.get("Option"), "cost": ev.get("Cost") or 0}
    if event == "Died":
        return {**base, "kind": "died"}
    if event == "SupercruiseEntry":
        return {**base, "kind": "supercruise"}
    if event in ("FSDJump", "CarrierJump"):
        return {**base, "kind": "jump"}
    if event in ("Fileheader", "LoadGame", "Shutdown"):
        return {**base, "kind": "session"}
    if event == "Docked" or (event == "Location" and ev.get("Docked")):
        return {**base, "kind": "docked", "station": ev.get("StationName"),
                "station_type": ev.get("StationType"),
                "faction": (ev.get("StationFaction") or {}).get("Name")}
    if event == "Undocked":
        return {**base, "kind": "undocked", "station": ev.get("StationName")}
    if event == "ApproachSettlement":
        return {**base, "kind": "settlement", "settlement": ev.get("Name_Localised") or ev.get("Name"),
                "body": ev.get("BodyName"),
                "faction": (ev.get("StationFaction") or {}).get("Name")}
    if event == "Scanned":
        return {**base, "kind": "scanned", "scan_type": ev.get("ScanType")}
    # Loot. A kill nobody saw leaves no journal line at all; what you carried
    # out does. Pickups say whether they were stolen; data downloads arrive
    # only as BackpackChange (pickups show there too, so only Data is taken).
    if event == "CollectItems":
        if not ev.get("Stolen"):
            return None
        return {**base, "kind": "loot", "items": [
            {"name": _item_name(ev), "type": ev.get("Type"), "count": ev.get("Count") or 1}]}
    if event == "BackpackChange":
        data = [a for a in ev.get("Added") or [] if a.get("Type") == "Data"]
        if not data:
            return None
        return {**base, "kind": "loot", "items": [
            {"name": _item_name(a), "type": "Data", "count": a.get("Count") or 1} for a in data]}
    return None


_ITEM_NAMES = {"rdx": "RDX"}


def _item_name(item: dict) -> str:
    name = item.get("Name") or "?"
    return item.get("Name_Localised") or _ITEM_NAMES.get(name.lower()) or name.title()


def faction_snapshot(ev: dict) -> dict | None:
    """Influence, your reputation and states for every faction in the system
    you just arrived in or logged in to — from FSDJump/Location/CarrierJump."""
    if ev.get("event") not in _SNAPSHOT_EVENTS or not ev.get("Factions") or not ev.get("StarSystem"):
        return None
    return {"timestamp": ev.get("timestamp"), "system": ev.get("StarSystem"), "factions": [{
        "faction": f.get("Name"),
        "influence": f.get("Influence"),
        "reputation": f.get("MyReputation"),
        "state": f.get("FactionState"),
        "active": [s.get("State") for s in f.get("ActiveStates") or []],
        "pending": [s.get("State") for s in f.get("PendingStates") or []],
        "government": f.get("Government"),
    } for f in ev["Factions"] if f.get("Name")]}


def crime_factions(ev: dict) -> list[str]:
    """Factions a CommitCrime is against, in either journal shape."""
    names = [j.get("Name") for j in ev.get("Jurisdictions") or [] if j.get("Name")]
    if not names and ev.get("Faction"):
        names = [ev["Faction"]]
    return names


def faction_history(snapshots: list[dict], factions: set[str]) -> dict:
    """Per wronged faction: reputation over time (reputation is faction-wide)
    and influence/states per system. Only snapshots where something changed
    are kept, plus the latest — a hundred jumps through a quiet system would
    otherwise be a hundred identical points."""
    out: dict[str, dict] = {}
    for snap in sorted(snapshots, key=lambda s: s.get("timestamp") or ""):
        for f in snap["factions"]:
            name = f["faction"]
            if name not in factions:
                continue
            h = out.setdefault(name, {"reputation": [], "systems": {}, "government": f.get("government")})
            rep = f.get("reputation")
            if rep is not None:
                rep = round(rep, 2)
                if h["reputation"] and h["reputation"][-1]["value"] == rep:
                    h["reputation"][-1]["last_seen"] = snap["timestamp"]
                else:
                    h["reputation"].append({"timestamp": snap["timestamp"], "value": rep,
                                            "last_seen": snap["timestamp"]})
            point = {"timestamp": snap["timestamp"], "last_seen": snap["timestamp"],
                     "influence": round((f.get("influence") or 0) * 100, 1),
                     "state": f.get("state"), "active": f.get("active") or [],
                     "pending": f.get("pending") or []}
            pts = h["systems"].setdefault(snap["system"], [])
            same = pts and all(pts[-1][k] == point[k] for k in ("influence", "state", "active", "pending"))
            if same:
                pts[-1]["last_seen"] = snap["timestamp"]
            else:
                pts.append(point)
    return out
