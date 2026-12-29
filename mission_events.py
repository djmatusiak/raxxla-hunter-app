"""mission_events.py — parses mission journal events into a structured log.

Pure function over a list of raw event dicts, same shape as
mining_events.py/combat_events.py/trading_events.py — no journal I/O,
directly unit-testable. Fields verified against the official journal manual
(MissionAccepted/MissionCompleted/MissionAbandoned/MissionFailed) and cross-
checked against a live journal's real Name values.

Missions are not a combat-specific concept — Frontier issues them for every
playstyle (courier, passenger, mining, altruism/donation, and combat
alike), confirmed against a live journal where combat missions
(Massacre/MassacreWing) were a small minority of total mission history. So
this is its own top-level log, not folded into Combat.

None of the four events reliably carry where you *are* when they fire (only
an optional DestinationSystem/DestinationStation for the delivery target, not
the accept/turn-in location) — parser.py enriches each raw event with a
`_system` key (its already-tracked last_jumped_system), same convention
trading_events.py/combat_events.py use.

Frontier publishes no mission "type" enum in the journal — `category()`
below is a best-effort heuristic over the internal `Name` template string
(e.g. "Mission_Massacre", "Mission_Courier"), not an authoritative field.
"""
from __future__ import annotations

RELEVANT_EVENTS = {"MissionAccepted", "MissionCompleted", "MissionFailed", "MissionAbandoned",
                   "MissionRedirected", "Missions",
                   # Kills, for massacre progress (see _KillCounter).
                   "Bounty", "FactionKillBond", "CommitCrime",
                   # Cargo handed in / picked up, for collect and delivery progress.
                   "CargoDepot"}

# Substring -> category, checked in order (first match wins) against the raw
# Name field. Best-effort: Frontier doesn't publish a real enum for this.
_CATEGORY_PATTERNS = [
    # Odyssey on-foot jobs first: "Mission_OnFoot_Salvage_MB" is a crash-site
    # grab, not mining, and their Hack/Assassinate halves aren't ship work.
    ("OnFoot", "on_foot"),
    ("Massacre", "combat"),
    ("Assassinate", "combat"),
    ("Rescue", "combat"),
    ("Scan", "exploration"),
    ("Mining", "mining"),
    ("Salvage", "salvage"),
    ("Courier", "courier"),
    ("Delivery", "trade"),
    ("Collect", "trade"),
    ("Passenger", "passenger"),
    ("Altruism", "donation"),
    ("Charity", "donation"),
    ("Disable", "combat"),
    ("Hack", "smuggling"),
    ("Smuggle", "smuggling"),
]


def category(name: str | None) -> str:
    if not name:
        return "other"
    for needle, cat in _CATEGORY_PATTERNS:
        if needle.lower() in name.lower():
            return cat
    return "other"


def _named_counts(rows) -> list[dict]:
    """MaterialsReward / CommodityReward -> [{"name", "count"}]."""
    out = []
    for r in rows or []:
        if isinstance(r, dict):
            out.append({"name": r.get("Name_Localised") or r.get("Name"), "count": r.get("Count") or 1})
    return out


def _effects(rows) -> list[dict]:
    """FactionEffects -> per faction: influence and reputation as the game's
    + strings ("++" = two notches), and whether each went up or down."""
    out = []
    for f in rows or []:
        if not isinstance(f, dict) or not f.get("Faction"):
            continue
        inf = [i for i in f.get("Influence") or [] if isinstance(i, dict)]
        out.append({
            "faction": f["Faction"],
            "influence": inf[0].get("Influence") if inf else None,
            "influence_trend": inf[0].get("Trend") if inf else None,
            "reputation": f.get("Reputation"),
            "reputation_trend": f.get("ReputationTrend"),
        })
    return out


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


class _KillCounter:
    """Massacre progress. The game journals no per-mission kill count, only
    the MissionRedirected when one is done, so this re-plays your kills:

    - each kill of the target faction counts for the **oldest** unfinished
      massacre from **each** issuing faction (the stacking rule);
    - civil-war massacres (`Mission_Massacre_Conflict_*`) count conflict-zone
      kills (`FactionKillBond`), the rest count `Bounty` kills.

    Checked against the author's 65 massacres: the count hit KillCount exactly at the
    redirect for 8 of 9 solo pirate and 8 of 9 civil-war missions. Wing ones
    finished 0-10 kills later than counted, and deserter (Legal_Military)
    ones up to 20: the game only counts the target *type*, which Bounty
    doesn't record. Spec Ops (Illegal_BLOPS: kill traders) kills are
    murders, which don't name the victim's faction, so those aren't counted.

    On-foot massacres (`Mission_OnFoot_Massacre*`) are murders too, but on
    foot `CommitCrime` (onFoot_murder) names the jurisdiction, which at the
    target's settlement is the target faction. It doesn't say whether the
    victim was a guard, technician or citizen, and those missions differ only
    by that, so each gets the **pool** of such murders since you took it, not
    a per-mission count (mode "pool").
    """

    def __init__(self):
        self.missions: dict = {}     # mission_id -> state, in accept order

    def accept(self, ev: dict) -> None:
        name = ev.get("Name") or ""
        if "Massacre" not in name or not ev.get("KillCount") or not ev.get("TargetFaction"):
            return
        mode = "pool" if "OnFoot" in name else None if ("BLOPS" in name or "Illegal" in name) else "kills"
        self.missions[ev.get("MissionID")] = {
            "issuer": ev.get("Faction"), "target": ev.get("TargetFaction"), "need": ev["KillCount"],
            "conflict": "Conflict" in name, "mode": mode,
            "kills": 0, "last_kill": None, "open": True,
        }

    def done(self, mission_id) -> None:
        m = self.missions.get(mission_id)
        if m:
            m["open"] = False

    def kill(self, ev: dict, conflict: bool) -> None:
        victim = ev.get("VictimFaction")
        credited = set()
        for m in self.missions.values():
            if (m["open"] and m["mode"] == "kills" and m["target"] == victim and m["conflict"] == conflict
                    and m["issuer"] not in credited):
                credited.add(m["issuer"])
                m["kills"] += 1
                m["last_kill"] = ev.get("timestamp")

    def murder_on_foot(self, ev: dict) -> None:
        where = {j.get("Name") for j in ev.get("Jurisdictions") or [] if isinstance(j, dict)}
        if ev.get("Faction"):
            where.add(ev["Faction"])
        for m in self.missions.values():
            if m["open"] and m["mode"] == "pool" and m["target"] in where:
                m["kills"] += 1
                m["last_kill"] = ev.get("timestamp")

    def records(self) -> list[dict]:
        return [{"kind": "kills", "mission_id": mid, "kills": m["kills"], "need": m["need"],
                 "last_kill": m["last_kill"], "mode": m["mode"]}
                for mid, m in self.missions.items()]


def _commodity_key(name) -> str | None:
    """'$LowTemperatureDiamond_Name;' / 'lowtemperaturediamond' -> one key."""
    k = str(name or "").strip().lower()
    if k.startswith("$") and k.endswith("_name;"):
        k = k[1:-len("_name;")]
    k = "".join(ch for ch in k if ch.isalnum())
    return k or None


def parse_events(events: list[dict]) -> list[dict]:
    """Turn raw MissionAccepted/MissionCompleted/MissionFailed/
    MissionAbandoned events (already in journal order, each carrying an
    injected `_system`) into a chronological mission log."""
    log: list[dict] = []
    last_snapshot = None
    kills = _KillCounter()
    for ev in events:
        event = ev.get("event")
        ts = ev.get("timestamp")
        system = ev.get("_system")
        name = ev.get("Name")
        mission_id = ev.get("MissionID")

        if event == "Bounty":
            kills.kill(ev, conflict=False)
            continue
        if event == "FactionKillBond":
            kills.kill(ev, conflict=True)
            continue
        if event == "CommitCrime":
            if ev.get("CrimeType") == "onFoot_murder":
                kills.murder_on_foot(ev)
            continue
        if event == "CargoDepot":
            # Wing collect/mining/delivery jobs report each hand-in here with
            # running totals (ItemsDelivered of TotalItemsToDeliver), so the
            # newest one per mission is its progress. Solo collect jobs never
            # write one: the whole load goes in with MissionCompleted.
            if mission_id is not None:
                log.append({"timestamp": ts, "kind": "depot", "mission_id": mission_id,
                            "update": ev.get("UpdateType"),
                            "collected": _int(ev.get("ItemsCollected")),
                            "delivered": _int(ev.get("ItemsDelivered")),
                            "total": _int(ev.get("TotalItemsToDeliver"))})
            continue
        if event in ("MissionRedirected", "MissionCompleted", "MissionFailed", "MissionAbandoned"):
            kills.done(mission_id)

        if event == "MissionAccepted":
            kills.accept(ev)
            log.append({
                "timestamp": ts,
                "kind": "accepted",
                "mission_id": mission_id,
                "name": ev.get("LocalisedName") or name,
                "raw_name": name,
                "category": category(name),
                "system": system,
                # Where you took the mission (parser.py's docked tracker) — a
                # mission-type CG credits missions *accepted* at its market.
                "station": ev.get("_station"),
                "faction": ev.get("Faction"),
                "destination_system": ev.get("DestinationSystem"),
                "destination_station": ev.get("DestinationStation"),
                "reward": ev.get("Reward"),
                "passenger_count": ev.get("PassengerCount"),
                "wing": bool(ev.get("Wing")),
                "target": ev.get("Target"),
                "target_type": ev.get("TargetType"),
                "target_faction": ev.get("TargetFaction"),
                "kill_count": ev.get("KillCount"),
                "commodity": ev.get("Commodity_Localised") or ev.get("Commodity"),
                # The internal name ("$LowTemperatureDiamond_Name;"), which is
                # what the cargo hold lists; the localised one often differs.
                "commodity_key": _commodity_key(ev.get("Commodity")),
                "count": ev.get("Count"),
                "expiry": ev.get("Expiry"),
                "destination_settlement": ev.get("DestinationSettlement"),
                "target_type": ev.get("TargetType_Localised") or ev.get("TargetType"),
                "target": ev.get("Target_Localised") or ev.get("Target"),
                "donation": _int(ev.get("Donation")),
                "influence": ev.get("Influence"),
                "reputation": ev.get("Reputation"),
                "passenger_type": ev.get("PassengerType"),
                "passenger_vips": ev.get("PassengerVIPs"),
                "passenger_wanted": ev.get("PassengerWanted"),
            })

        elif event == "MissionCompleted":
            log.append({
                "timestamp": ts,
                "kind": "completed",
                "mission_id": mission_id,
                "name": name,
                "category": category(name),
                "system": system,
                "faction": ev.get("Faction"),
                "destination_system": ev.get("DestinationSystem"),
                "destination_station": ev.get("DestinationStation"),
                "reward": ev.get("Reward"),
                "permits_awarded": list(ev.get("PermitsAwarded") or []),
                "station": ev.get("_station"),       # where you handed it in
                "localised_name": ev.get("LocalisedName"),
                "donated": _int(ev.get("Donated")),
                "materials": _named_counts(ev.get("MaterialsReward")),
                "commodities": _named_counts(ev.get("CommodityReward")),
                "effects": _effects(ev.get("FactionEffects")),
            })

        elif event == "MissionFailed":
            log.append({
                "timestamp": ts,
                "kind": "failed",
                "mission_id": mission_id,
                "name": name,
                "category": category(name),
                "system": system,
                "fine": ev.get("Fine"),
                "station": ev.get("_station"),
                "localised_name": ev.get("LocalisedName"),
            })

        elif event == "MissionAbandoned":
            log.append({
                "timestamp": ts,
                "kind": "abandoned",
                "mission_id": mission_id,
                "name": name,
                "category": category(name),
                "system": system,
                "fine": ev.get("Fine"),
                "station": ev.get("_station"),
                "localised_name": ev.get("LocalisedName"),
            })

        elif event == "MissionRedirected":
            # The objective's done; the game now wants you somewhere (usually
            # back at the issuer) to hand it in.
            log.append({
                "timestamp": ts,
                "kind": "redirected",
                "mission_id": mission_id,
                "system": system,
                "new_destination_system": ev.get("NewDestinationSystem"),
                "new_destination_station": ev.get("NewDestinationStation"),
                "new_destination_settlement": ev.get("NewDestinationSettlement"),
            })

        elif event == "Missions":
            # Written at every login: the missions panel as the game sees it.
            # Only the newest matters (what's open *now*), so earlier ones are
            # dropped instead of piling up ~1,400 copies in the log.
            ids = lambda key: [m.get("MissionID") for m in ev.get(key) or [] if isinstance(m, dict)]
            last_snapshot = {"timestamp": ts, "kind": "snapshot", "active": ids("Active"),
                             "failed": ids("Failed"), "complete": ids("Complete")}

    log.extend(kills.records())
    if last_snapshot is not None:
        log.append(last_snapshot)
    return log
