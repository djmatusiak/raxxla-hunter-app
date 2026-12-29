"""combat_events.py — parses combat-related journal events into a structured log.

Pure function over a list of raw event dicts, same shape as mining_events.py —
no journal I/O, no dependency on parser.py's internals, directly unit-testable
with synthetic event dicts. Deaths (`Died`/`Killers`) are already parsed by
parser.py into `death_records` and are NOT duplicated here — the Combat tab's
route layer merges the two logs by timestamp instead (see app.py).

None of these events carry a system name — Bounty/PVPKill/Interdicted/etc.
fire mid-flight with no location field of their own, so parser.py enriches
each raw event with a `_system` key (its already-tracked last_jumped_system)
before handing it here, the same pattern trading_events.py/CodexEntry/Died
use for their own system attribution. Tests can set `_system` directly
without touching parser.py at all.
"""
from __future__ import annotations

import crime_events

RELEVANT_EVENTS = {
    "Bounty", "FactionKillBond", "PVPKill",
    "Interdicted", "Interdiction", "CommitCrime",
}


# The journal never names the Thargoid you killed: targeting one logs a
# ShipTargeted with no Ship field, and the bond carries only the faction. The
# bond's value is fixed per variant, so it is the identification. Values from
# Frontier's AX combat bond table (forum + Inara agree); the 80k, 8M, 24M, 40M
# and 60M bonds all occur in real journals, Orthrus's 15M does not yet.
THARGOID_BOND_TYPES = {
    80_000: "Scout",
    8_000_000: "Cyclops",
    15_000_000: "Orthrus",
    24_000_000: "Basilisk",
    40_000_000: "Medusa",
    60_000_000: "Hydra",
}


def faction_label(f: str | None) -> str | None:
    """Un-localised "$faction_X;" names, as bonds and some bounties carry them,
    in plain words. Thargoid bonds arrive as "$faction_Thargoid;"."""
    if not f or not f.startswith("$faction_"):
        return f
    key = f[9:].rstrip(";")
    return {"PilotsFederation": "Pilots' Federation", "Thargoid": "Thargoids"}.get(key, key)


def thargoid_type(victim_faction: str | None, reward) -> str | None:
    """Which Thargoid a bond was for, read off its fixed value, or None when
    the bond isn't against Thargoids. An unrecognised value still says it was a
    Thargoid rather than guessing a variant."""
    if "thargoid" not in (victim_faction or "").lower():
        return None
    return THARGOID_BOND_TYPES.get(reward, "Thargoid")


def _rewards(ev: dict) -> list[dict]:
    out = []
    for r in ev.get("Rewards") or []:
        out.append({"faction": r.get("Faction"), "reward": r.get("Reward")})
    return out


def _is_on_foot_target(raw_target: str | None) -> bool:
    """Bounty's raw `Target` is a ship-type internal name (`python_nx`,
    `viper_mkiv`, …) for a ship kill, or one of the 5 Odyssey suit archetypes
    (`assaultsuitai_class2`, `closesuitai_class1`, `heavysuitai_class3`,
    `lightassaultsuitai_class4`, `rangedsuitai_class5`) for an on-foot kill.
    Verified against a real journal: every suit target contains "suitai" and
    no ship internal name ever does — a clean, non-overlapping split."""
    return "suitai" in (raw_target or "").lower()


def _context(ev: dict) -> dict:
    """Where and in what: parser.py attaches the last supercruise drop in
    this system (`_site`), the settlement you're at (`_place`) and the ship
    you're flying (`_ship`). None of the combat events carry any of it."""
    site = ev.get("_site") or {}
    place = ev.get("_place") or {}
    ship = ev.get("_ship") or {}
    return {
        "site": site.get("name"),
        "site_type": site.get("type"),
        "site_since": site.get("since"),
        "settlement": place.get("settlement"),
        "ship": ship.get("type"),
        "ship_name": ship.get("name"),
        "on_foot_state": bool(ev.get("_on_foot")),
    }


def parse_events(events: list[dict]) -> list[dict]:
    """Turn raw Bounty/FactionKillBond/PVPKill/Interdicted/Interdiction/
    CommitCrime events (already in journal order) into a chronological log of
    structured combat records."""
    log: list[dict] = []
    for ev in events:
        event = ev.get("event")
        ts = ev.get("timestamp")
        system = ev.get("_system")

        if event == "Bounty":
            log.append({
                "timestamp": ts,
                "kind": "bounty",
                "system": system,
                "target": ev.get("Target_Localised") or ev.get("Target"),
                "on_foot": _is_on_foot_target(ev.get("Target")),
                "total_reward": ev.get("TotalReward"),
                "victim_faction": faction_label(ev.get("VictimFaction")),
                "rewards": _rewards(ev),
                **_context(ev),
            })

        elif event == "FactionKillBond":
            log.append({
                "timestamp": ts,
                "kind": "combat_bond",
                "system": system,
                "reward": ev.get("Reward"),
                "awarding_faction": ev.get("AwardingFaction"),
                "victim_faction": faction_label(ev.get("VictimFaction")),
                "thargoid": thargoid_type(ev.get("VictimFaction"), ev.get("Reward")),
                **_context(ev),
            })

        elif event == "PVPKill":
            log.append({
                "timestamp": ts,
                "kind": "pvp_kill",
                "system": system,
                "victim": ev.get("Victim"),
                "combat_rank": ev.get("CombatRank"),
                **_context(ev),
            })

        elif event == "Interdicted":
            log.append({
                "timestamp": ts,
                "kind": "interdicted",
                "system": system,
                "submitted": ev.get("Submitted"),
                "interdictor": ev.get("Interdictor"),
                "is_player": ev.get("IsPlayer"),
                "is_thargoid": ev.get("IsThargoid"),
                "faction": ev.get("Faction"),
                "power": ev.get("Power"),
                **_context(ev),
            })

        elif event == "Interdiction":
            log.append({
                "timestamp": ts,
                "kind": "interdiction",
                "system": system,
                "success": ev.get("Success"),
                "interdicted": ev.get("Interdicted"),
                "is_player": ev.get("IsPlayer"),
                "faction": ev.get("Faction"),
                "power": ev.get("Power"),
                **_context(ev),
            })

        elif event == "CommitCrime" and ev.get("Jurisdictions") == []:
            # 4.5 sometimes logs a crime twice in the same second, the copy
            # with no jurisdictions: it's owed to nobody, so it isn't a crime.
            continue
        elif event == "CommitCrime":
            # 4.5 moved faction/bounty/fine into Jurisdictions[], each with
            # its own Confirmed flag; older journals have them top-level and
            # no confirmation at all (confirmed stays None = "not tracked").
            juris = ev.get("Jurisdictions") or []
            if juris:
                faction = juris[0].get("Name")
                bounty = sum(j.get("Bounty") or 0 for j in juris) or None
                fine = sum(j.get("Fine") or 0 for j in juris) or None
                confirmed = all(bool(j.get("Confirmed")) for j in juris)
            else:
                faction, bounty, fine, confirmed = ev.get("Faction"), ev.get("Bounty"), ev.get("Fine"), None
            place = ev.get("_place") or {}
            log.append({
                "timestamp": ts,
                "kind": "crime",
                "system": system,
                "crime_type": ev.get("CrimeType"),
                "faction": faction,
                "victim": ev.get("Victim_Localised") or ev.get("Victim"),
                "fine": fine,
                "bounty": bounty,
                "confirmed": confirmed,
                "jurisdictions": [{"faction": j.get("Name"), "bounty": j.get("Bounty") or 0,
                                   "fine": j.get("Fine") or 0, "confirmed": bool(j.get("Confirmed"))}
                                  for j in juris if j.get("Name")],
                "settlement": place.get("settlement"),
                "body": place.get("body"),
                "seq": ev.get("_seq"),
                # Ship/rank/faction/player-or-not from your own scan of the
                # victim, which parser.py attaches as `_scan` — see crime_events.py.
                **crime_events.victim_fields(ev),
            })

    return log
