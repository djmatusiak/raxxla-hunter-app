"""conflict_zones.py — reconstructs the conflict zones you fought in,
in space and on foot, as a receipt: where, which intensity, which side, how many kills, how long.

Pure function over a list of raw event dicts, same shape as
combat_events.py/operations_events.py — no journal I/O, directly
unit-testable with synthetic events. parser.py enriches each raw event with
`_system` (its last_jumped_system) before handing it here.

WHAT THE JOURNAL GIVES
-----------------------
There is no "conflict zone won" event — confirmed against a real High CZ in
Tsetiaci (2026-09-24): drop, 21 FactionKillBonds, SupercruiseEntry out, and
nothing in between announcing an outcome. What there is:

  1. SupercruiseDestinationDrop with Type "$Warzone_PointRace_<High|Med|Low>"
     — the zone and its intensity. This opens a zone.
  2. FactionKillBond — AwardingFaction is the side you fought for,
     VictimFaction the side you fought against. Every bond between the drop
     and leaving belongs to the zone.
  3. Leaving: SupercruiseEntry, a jump, dying, logging off, or the next drop.
     This closes it.
  4. RedeemVoucher Type "CombatBond" — the cash-in, with the paying faction.

WHY THE STATISTICS WIN COUNTER ISN'T USED
-------------------------------------------
Statistics.Combat carries ConflictZone_<High|Medium|Low>_Wins, which looks
like exactly the proof a squad receipt wants. Checked against the author's full
journal history (2026-09-24) it isn't: six real space CZs in Tsetiaci (13-22
kills each, five of them High) never moved it at all. It counts GROUND
zones: every step from 0 to 18 (2026-09-12 and 2026-11-19) follows on-foot
zones, +2 per zone. It is only written at login and can cover several zones at
once, so outcome is left unclaimed — the receipt states only what the journal
records about each zone.

GROUND (ON-FOOT) ZONES
-----------------------
No drop event names them, but the dropship does the job. Checked against all
11 in the author's journals (2026-09-12 to 2026-12-25), every one runs:

  ApproachSettlement (the place) -> DropshipDeploy OnPlanet (opens the zone)
  -> FactionKillBonds -> BookDropship Retreat / BookTaxi / relog (closes it)

Being downed logs no Died, just another DropshipDeploy, so a repeat deploy is
the same zone. Walking into a ground zone from your own ship has no
DropshipDeploy and isn't picked up: there is no example of it to work from.

Intensity comes from the bonds: each one pays a fixed amount per kind of
soldier, and the three intensities share no amounts. Seen so far: Low
1,896-4,172 (2 zones), Medium 11,858-33,762 (8), High 39,642-87,362 (1,
confirmed High by the author's screenshot of the Frontline Solutions board).

The Statistics counter above is the cross-check. When one intensity rose by
enough to cover every ground zone since the last login, a zone whose bonds say
otherwise gets counter_intensity, and a zone with no bonds takes its answer.

A ground zone pays far more than its FactionKillBonds add up to (roughly 2x in
Medium, 4x in Low and High): the victory reward and more go straight onto the
voucher unlogged. Only the cash-in shows it, so a zone gets turned_in when it is
the only thing that cash-in could be paying for (see _credit). Otherwise None.

Thargoid "$Warzone_TG_" zones are not tracked: not a faction war.

SPEC OPS / CAPTAIN KILLS
-------------------------
Only ShipTargeted names them (hundreds per CZ). The parser now reads it, but
only into crime_events.ScanBook for crime-victim attribution. Deliberately not
counted here.
"""
from __future__ import annotations

from collections import Counter

RELEVANT_EVENTS = {
    "SupercruiseDestinationDrop", "SupercruiseEntry", "FSDJump", "CarrierJump",
    "Died", "Shutdown", "LoadGame", "FactionKillBond", "RedeemVoucher",
    "ApproachSettlement", "DropshipDeploy", "BookDropship", "BookTaxi",
    "Statistics",
}

_PREFIX = "$Warzone_PointRace_"

# The drop Type's intensity suffix -> display name.
INTENSITY = {"High": "High", "Med": "Medium", "Low": "Low"}

# Operations sites pay bonds they never log per kill.
_OPS_PREFIX = "$Operations_"

_CLOSERS = {"SupercruiseEntry", "FSDJump", "CarrierJump", "Died", "Shutdown", "LoadGame"}


def _intensity(raw_type: str | None) -> str | None:
    """"$Warzone_PointRace_High:#index=1;" -> "High". None if it isn't a
    space CZ at all (most drops aren't), "Unknown" for a CZ with a suffix
    Frontier hasn't used before."""
    if not raw_type or not raw_type.startswith(_PREFIX):
        return None
    suffix = raw_type[len(_PREFIX):].split(":")[0].split(";")[0]
    return INTENSITY.get(suffix, "Unknown")


# How far Statistics.Combat's ConflictZone_<intensity> rises per ground zone.
_COUNTER_STEP = 2


def _counter(ev: dict) -> dict | None:
    """The ground-zone counts in a Statistics event; None if it has none
    (some logins write a Combat block without them)."""
    combat = ev.get("Combat") or {}
    counts = {k: combat.get(f"ConflictZone_{k}") for k in ("High", "Medium", "Low")}
    return None if None in counts.values() else counts


# Bond sizes below these are Low / Medium; anything bigger is High. Cut in the
# gaps between the amounts seen (4,172 | 11,858 and 33,762 | 39,642).
_LOW_BELOW = 8_000
_MEDIUM_BELOW = 36_000


def _bond_intensity(bonds: list[dict]) -> str | None:
    """A ground zone's intensity, by what most of its bonds paid."""
    votes = Counter(
        "Low" if b["reward"] < _LOW_BELOW else "Medium" if b["reward"] < _MEDIUM_BELOW else "High"
        for b in bonds if b["reward"] > 0)
    return votes.most_common(1)[0][0] if votes else None


def _cross_check(zones: list[dict], before: dict | None, after: dict) -> None:
    """Compare the ground zones fought between two counter readings with the
    intensity that rose, when only one did and it covers them all."""
    if not before or any(after[k] < before[k] for k in after):
        return
    rose = [k for k in after if after[k] > before[k]]
    if len(rose) != 1 or (after[rose[0]] - before[rose[0]]) // _COUNTER_STEP < len(zones):
        return
    for z in zones:
        if z["intensity"] is None:
            z["intensity"] = rose[0]
        elif z["intensity"] != rose[0]:
            z["counter_intensity"] = rose[0]


def _credit(owed: list[tuple], factions: list[dict], clouded: bool) -> list[tuple]:
    """Give a cash-in to the ground zone it paid for, faction by faction: only
    when every bond logged for that faction since its last cash-in came from
    that one zone. owed is (raw faction, zone or None) per bond; returns what
    is still owed. clouded = something unlogged may be in the pile too."""
    for f in factions:
        sources = [z for name, z in owed if name == f["faction"]]
        zone = sources[0] if sources else None
        if zone and zone["ground"] and not clouded and all(z is zone for z in sources):
            zone["turned_in"] = f["amount"]
    paid = {f["faction"] for f in factions}
    return [(name, z) for name, z in owed if name not in paid]


def _name(ev: dict, key: str) -> str | None:
    """Prefer the localised name: Frontline Solutions arrives as
    "$faction_FrontlineSolutions;"."""
    return ev.get(f"{key}_Localised") or ev.get(key)


def parse_events(events: list[dict]) -> dict:
    """Walk the raw events (journal order) once. Returns the zones (oldest
    first) and combat-bond cash-ins."""
    zones: list[dict] = []
    redemptions: list[dict] = []
    current: dict | None = None
    counter: dict | None = None
    uncounted: list[dict] = []      # ground zones since the last counter reading
    owed: list[tuple] = []          # bonds not cashed in yet, for _credit
    clouded = False
    settlement: str | None = None   # last one approached, until you leave

    def close(ts, reason):
        nonlocal current, clouded
        if current is not None:
            current["end"] = ts
            current["end_reason"] = reason
            zones.append(current)
            if current["ground"]:
                current["intensity"] = _bond_intensity(current["bonds"])
                uncounted.append(current)
                if not current["bonds"]:
                    clouded = True  # could still have paid, for a side we can't name
            current = None

    for ev in events:
        event = ev.get("event")
        ts = ev.get("timestamp")

        if event == "SupercruiseDestinationDrop":
            close(ts, "next_drop")
            if (ev.get("Type") or "").startswith(_OPS_PREFIX):
                clouded = True
            intensity = _intensity(ev.get("Type"))
            if intensity:
                current = {
                    "start": ts, "end": None, "end_reason": None,
                    "system": ev.get("_system"), "intensity": intensity,
                    "counter_intensity": None, "ground": False, "settlement": None,
                    "label": ev.get("Type_Localised") or f"Conflict Zone [{intensity}]",
                    "bonds": [], "died": False, "turned_in": None,
                }

        elif event == "Statistics":
            reading = _counter(ev)
            if reading:
                _cross_check(uncounted, counter, reading)
                counter = reading
                uncounted.clear()

        elif event == "ApproachSettlement":
            settlement = _name(ev, "Name")

        elif event == "DropshipDeploy":
            # A second deploy while in the zone is a redeploy after being downed.
            if ev.get("OnPlanet") and not (current is not None and current["ground"]):
                close(ts, event)
                current = {
                    "start": ts, "end": None, "end_reason": None,
                    "system": ev.get("StarSystem") or ev.get("_system"), "intensity": None,
                    "counter_intensity": None,
                    "ground": True, "settlement": settlement,
                    "label": "Ground conflict zone",
                    "bonds": [], "died": False, "turned_in": None,
                }

        elif event == "BookTaxi" or (event == "BookDropship" and ev.get("Retreat")):
            if current is not None and current["ground"]:
                close(ts, event)

        elif event == "FactionKillBond":
            owed.append((ev.get("AwardingFaction"), current))
            if current is not None:
                current["bonds"].append({
                    "timestamp": ts, "reward": ev.get("Reward") or 0,
                    "awarding_faction": _name(ev, "AwardingFaction"),
                    "victim_faction": _name(ev, "VictimFaction"),
                })

        elif event in _CLOSERS:
            if event == "Died":
                clouded = True      # a ship loss takes the vouchers with it
                if current is not None:
                    current["died"] = True
            close(ts, event)
            settlement = None

        elif event == "RedeemVoucher" and (ev.get("Type") or "").lower() == "combatbond":
            # Older builds write a single Faction; newer a Factions list.
            factions = [{"faction": f.get("Faction"), "amount": f.get("Amount")}
                        for f in ev.get("Factions") or []]
            if not factions and ev.get("Faction") is not None:
                factions = [{"faction": ev.get("Faction"), "amount": ev.get("Amount")}]
            redemptions.append({"timestamp": ts, "amount": ev.get("Amount") or 0,
                                "factions": factions, "system": ev.get("_system")})
            owed = _credit(owed, factions, clouded)
            clouded = False

    if current is not None:
        if current["ground"]:
            current["intensity"] = _bond_intensity(current["bonds"])
        zones.append(current)  # still in it — end stays None

    return {"zones": [_finish(z) for z in zones], "redemptions": redemptions}


def _finish(z: dict) -> dict:
    bonds = z["bonds"]
    sides = Counter(b["awarding_faction"] for b in bonds if b["awarding_faction"])
    enemies = Counter(b["victim_faction"] for b in bonds if b["victim_faction"])
    z.update({
        "kills": len(bonds),
        "bond_total": sum(b["reward"] for b in bonds),
        "side": sides.most_common(1)[0][0] if sides else None,
        "enemy": enemies.most_common(1)[0][0] if enemies else None,
        "first_kill": bonds[0]["timestamp"] if bonds else None,
        "last_kill": bonds[-1]["timestamp"] if bonds else None,
    })
    return z


def summary(parsed: dict | None) -> dict:
    parsed = parsed or {}
    return {
        "zones": sorted(parsed.get("zones") or [], key=lambda z: z.get("start") or "", reverse=True),
        "redemptions": sorted(parsed.get("redemptions") or [],
                              key=lambda r: r.get("timestamp") or "", reverse=True),
    }
