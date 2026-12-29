"""crime_scoring.py — the Crime tab's numbers over combat_log's crime records.

combat_events.py's `kind == "crime"` records, already enriched with the
victim's scan (crime_events.py), go to crime_raids.py, which groups them into
raids and works out how each ended. This module adds the lifetime totals and
the game's own Crime block from Statistics. That block only arrives at login,
so it's stamped with when it was written and never presented as live.

Each CommitCrime's Bounty is that crime's own increment: lifetime
Statistics.Crime.Total_Bounties grew by exactly the sum of the session's
CommitCrime bounties (5,765,950 + 853,400 = 6,619,350, 2026-10-06). So summing
them is "bounties incurred", not a double count.

PvP: a murder is a player kill when the victim scan says `$cmdr_decorate`
(crime_events.victim_kind), or, for an unscanned victim, when a PVPKill naming
the same commander lands within PVP_MATCH_S of it. PVPKill is player-only by
definition, so that cross-check can't promote an NPC.
"""
from __future__ import annotations

from datetime import datetime

import crime_raids

PVP_MATCH_S = 60

_KILL_TYPES = {"murder", "onFoot_murder"}
_ASSAULT_TYPES = {"assault", "onFoot_assault"}


def _ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def _bare(name: str | None) -> str:
    n = (name or "").strip().lower()
    return n[5:] if n.startswith("cmdr ") else n


def _mark_pvp(crimes: list[dict], pvp_kills: list[dict]) -> list[dict]:
    """Copy of `crimes` with victim_kind 'cmdr' added where a PVPKill confirms it."""
    out = []
    for c in crimes:
        if c.get("crime_type") in _KILL_TYPES and c.get("victim_kind") != "cmdr":
            when = _ts(c.get("timestamp"))
            for p in pvp_kills:
                pw = _ts(p.get("timestamp"))
                if (when and pw and abs((pw - when).total_seconds()) <= PVP_MATCH_S
                        and _bare(p.get("victim")) == _bare(c.get("victim"))):
                    c = {**c, "victim_kind": "cmdr"}
                    break
        out.append(c)
    return out


def _tally(crimes: list[dict]) -> dict:
    kills = [c for c in crimes if c.get("crime_type") in _KILL_TYPES]
    return {
        "count": len(crimes),
        "murders": len(kills),
        "pvp_murders": sum(1 for c in kills if c.get("victim_kind") == "cmdr"),
        "authority_murders": sum(1 for c in kills if c.get("victim_kind") == "authority"),
        "assaults": sum(1 for c in crimes if c.get("crime_type") in _ASSAULT_TYPES),
        "bounty_total": sum(c.get("bounty") or 0 for c in crimes),
        "fine_total": sum(c.get("fine") or 0 for c in crimes),
        "peak_bounty": max((c.get("bounty") or 0 for c in crimes), default=0),
    }


def lifetime(statistics: dict | None) -> dict | None:
    crime = (statistics or {}).get("Crime")
    if not crime:
        return None
    return {
        "as_of": (statistics or {}).get("timestamp"),
        # 4.5 (Law & Disorder) dropped Crime.Notoriety: notoriety is per ship
        # now and not in the journal. Unconfirmed crimes you left the scene
        # with are counted instead, as are Pilots' Federation (PvP) bounties.
        "escaped_crimes": crime.get("Total_Cleared_Unclaimed_Crimes"),
        "escaped_bounties": crime.get("Total_Cleared_Unclaimed_Bounties"),
        "pfb_total": crime.get("pfb_total"),
        "highest_bounty": crime.get("Highest_Bounty"),
        "total_bounties": crime.get("Total_Bounties"),
        "bounties_received": crime.get("Bounties_Received"),
        "total_fines": crime.get("Total_Fines"),
    }


def summary(log: list[dict], statistics: dict | None = None, context: list[dict] | None = None,
            trading_log: list[dict] | None = None, faction_history: dict | None = None) -> dict:
    """log = the merged combat log (app.py's _merged_combat_log); context,
    trading_log and faction_history feed the raid dashboard (crime_raids.py)."""
    crimes = [r for r in log if r.get("kind") == "crime"]
    pvp_kills = [r for r in log if r.get("kind") == "pvp_kill"]
    crimes = _mark_pvp(crimes, pvp_kills)
    return {
        "totals": _tally(crimes),
        "lifetime": lifetime(statistics),
        **crime_raids.dashboard(crimes, context or [], trading_log, faction_history),
    }
