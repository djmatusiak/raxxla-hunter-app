"""combat_contacts.py — a persistent per-CMDR encounter log ("rap sheet"),
not a live tracker. The journal never reveals another commander's carrier or
home station, so there's no "find them" here — just every encounter you've
actually logged, grouped by name.

Built only from combat_log records the journal explicitly marks as a real
player: Interdicted/Interdiction's `is_player` flag, and PVPKill (which is
player-only by definition — it never fires for an NPC). Died and CommitCrime
are deliberately excluded: neither reliably distinguishes an NPC from a
player in the raw event, and misattributing an NPC's name to a commander's
rap sheet would be exactly the kind of fabricated-denominator bug this app
avoids everywhere else.
"""
from __future__ import annotations

from collections import defaultdict


def _contact_name(r: dict) -> str | None:
    kind = r.get("kind")
    if kind == "pvp_kill":
        return r.get("victim")
    if kind == "interdicted" and r.get("is_player"):
        return r.get("interdictor")
    if kind == "interdiction" and r.get("is_player"):
        return r.get("interdicted")
    return None


def build_roster(log: list[dict]) -> list[dict]:
    """log = the merged combat_log (combat_events.py's records + death
    entries, as app.py's _merged_combat_log builds it)."""
    by_name: dict[str, list[dict]] = defaultdict(list)
    for r in log:
        name = _contact_name(r)
        if name:
            by_name[name].append(r)

    roster: list[dict] = []
    for name, encounters in by_name.items():
        encounters = sorted(encounters, key=lambda r: r.get("timestamp") or "")
        roster.append({
            "name": name,
            "encounter_count": len(encounters),
            "kills": sum(1 for r in encounters if r["kind"] == "pvp_kill"),
            "times_interdicted_you": sum(1 for r in encounters if r["kind"] == "interdicted"),
            "times_you_interdicted": sum(1 for r in encounters if r["kind"] == "interdiction"),
            "first_seen": encounters[0]["timestamp"],
            "last_seen": encounters[-1]["timestamp"],
            "encounters": encounters,
        })

    roster.sort(key=lambda c: c["last_seen"] or "", reverse=True)
    return roster
