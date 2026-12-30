"""faction_watch.py — what the game last showed you about the factions in each system.

Fed one journal event at a time by parser.py. Used by lighthouse.py to keep a squad's
faction page and the systems it watches up to date.

FSDJump, Location and CarrierJump carry every faction in the system you are in: its
influence, and its active, coming ("pending") and recovering states. They also carry
who is in control, any conflicts, and the powers there. Checked against the author's 3014 such
events (2026-12-28):
- SquadronFaction marks the faction your squadron follows in the game.
- Expansion belongs to the whole faction: it is listed in every system the faction is in.
- A conflict's Status "" means it is over (see bond_ledger.py).
- Powers can be several with nobody in control (PowerplayState "Unoccupied").
"""
from __future__ import annotations

import re

_SEES = {"FSDJump", "Location", "CarrierJump"}


def key(name: str | None) -> str:
    return " ".join((name or "").split()).lower()


def _states(rows) -> list[str]:
    return [s["State"] for s in rows or [] if re.fullmatch("[A-Za-z]{1,40}", s.get("State") or "")][:12]


def _power_play(ev: dict) -> dict:
    """How strongly the powers fight for it, where the game says so (see powerplay.py)."""
    if not ev.get("PowerplayState"):
        return {}
    amount = lambda k: ev[k] if type(ev.get(k)) is int and 0 <= ev[k] < 10 ** 9 else None
    race = [{"power": p["Power"], "progress": round(p["ConflictProgress"], 4)} for p in ev.get("PowerplayConflictProgress") or []
            if p.get("Power") and isinstance(p.get("ConflictProgress"), (int, float)) and 0 <= p["ConflictProgress"] <= 100]
    return {"power_play": {"progress": race[:12], "reinforced": amount("PowerplayStateReinforcement"), "undermined": amount("PowerplayStateUndermining")}}


class Watch:
    def __init__(self) -> None:
        self.latest: dict[str, dict] = {}       # system key -> the event, as trimmed below
        self.empty: dict[str, dict] = {}        # the same where no faction is: nobody lives there
        self.squadron_faction: str | None = None

    def __repr__(self) -> str:      # its contents, so two reads of a journal can be compared
        return f"Watch({vars(self)})"

    def feed(self, ev: dict) -> None:
        if ev.get("event") not in _SEES or not ev.get("StarSystem"):
            return
        kept = self.latest if ev.get("Factions") else self.empty
        old = kept.get(key(ev["StarSystem"]))
        if old and (ev.get("timestamp") or "") < old["seen_at"]:
            return
        factions = [f for f in ev.get("Factions") or [] if f.get("Name")][:20]
        self.squadron_faction = next((f["Name"] for f in factions if f.get("SquadronFaction")), self.squadron_faction)
        conflicts = []
        for c in ev.get("Conflicts") or []:
            sides = [c.get("Faction1") or {}, c.get("Faction2") or {}]
            if c.get("WarType") in ("war", "civilwar", "election") and all(s.get("Name") for s in sides):
                conflicts.append({
                    "type": c["WarType"], "status": c["Status"] if c.get("Status") in ("pending", "active") else "over",
                    "sides": [{"name": s["Name"], "won": min(s.get("WonDays") or 0, 9), "stake": s.get("Stake") or None} for s in sides]})
        kept[key(ev["StarSystem"])] = {
            "system": ev["StarSystem"], "seen_at": ev.get("timestamp") or "",
            "control": (ev.get("SystemFaction") or {}).get("Name"),
            **_power_play(ev),
            "power": ev.get("ControllingPower"), "power_state": ev.get("PowerplayState"), "powers": (ev.get("Powers") or [])[:12],
            "factions": [{
                "name": f["Name"], "influence": round(min(max(f.get("Influence") or 0, 0), 1), 4),
                "government": f.get("Government"), "allegiance": f.get("Allegiance"),
                "active": _states(f.get("ActiveStates")), "pending": _states(f.get("PendingStates")),
                "recovering": _states(f.get("RecoveringStates")),
            } for f in factions],
            "conflicts": conflicts[:10],
        }

    def visit(self, system: str) -> dict | None:
        """Your last visit there, whether or not anyone lives in it."""
        return max((s for s in (self.latest.get(key(system)), self.empty.get(key(system))) if s), key=lambda s: s["seen_at"], default=None)

    def news(self, faction: str, seen: dict[str, str], since: str) -> list[dict]:
        """Systems where you saw the faction after anyone in the squad did (`seen`: system ->
        when), newest first. One it has left counts only where the squad knew it to be."""
        known = {key(system): at for system, at in seen.items()}
        return sorted((s for k, s in self.latest.items()
                       if s["seen_at"][:19] > max(known.get(k, "")[:19], since[:19])
                       and (k in known or any(key(f["name"]) == key(faction) for f in s["factions"]))),
                      key=lambda s: s["seen_at"], reverse=True)
