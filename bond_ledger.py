"""bond_ledger.py — combat bonds you hold, each cash-in, and the war it was for.

Fed one journal event at a time by parser.py. Used by lighthouse.py to fill in a
claim on a job, and by nothing else yet.

WHAT THE JOURNAL GIVES
----------------------
- FactionKillBond: one per kill, with the side that pays. Lost if your ship is
  destroyed before you cash in; being downed on foot loses nothing (combat_sessions
  makes the same call for bounties).
- RedeemVoucher, Type CombatBond: the cash-in, an amount per faction. It names no
  system or station, so those are where you last arrived and docked. It usually pays more
  than its kills add up to, in a ship and on foot (see conflict_zones.py), so the amount
  here is the only true one. A cash-in of both kinds is therefore split by the value of
  its kills: an estimate, never exact.
- FSDJump, Location and CarrierJump carry Conflicts for the system you are in: both
  sides, days won, and a Status of "pending", "active" or "". Checked against the author's 253
  conflicts (2026-12-28): "" means it is over and the days won are the final score
  (4-1, but also 3-3 and 0-2). It is listed like that for a few days and then drops
  off. If you were away, it just stops being listed: over too, but the score is only
  the last one you saw. The same two factions can start again later, so a war is never
  known by its two names alone: `began`, when you first saw it, tells them apart.

The state at a cash-in is what you last saw in that system before it, because no event
says it at the moment itself.
"""
from __future__ import annotations

_SEES = {"FSDJump", "Location", "CarrierJump"}


def _key(name: str | None) -> str:
    return " ".join((name or "").split()).lower()


def _ship_part(amount: int, held: dict) -> int | None:
    """How much of a cash-in was earned in a ship. None when no kill was logged for it."""
    kills, on_foot = held.get("bonds", 0), held.get("on_foot", 0)
    if not kills:
        return None
    if on_foot in (0, kills):
        return 0 if on_foot else amount
    return round(amount * held["ship_amount"] / held["amount"]) if held["amount"] else None


class Ledger:
    def __init__(self) -> None:
        self.held: dict[str, dict] = {}         # faction key -> what is not cashed in
        self.cash_ins: list[dict] = []
        self.wars: dict[str, dict] = {}         # system key -> {pair of faction keys: war}
        self._names: dict[str, str] = {}        # "$faction_X;" -> the name it is shown as
        self._on_foot = False

    def __repr__(self) -> str:      # its contents, so two reads of a journal can be compared
        return f"Ledger({vars(self)})"

    def feed(self, ev: dict, system: str | None, station: str | None) -> None:
        event = ev.get("event")
        if event in ("Disembark", "DropshipDeploy"):
            self._on_foot = True
        elif event == "Embark":
            self._on_foot = False
        elif event == "LoadGame":
            self._on_foot = "suit" in (ev.get("Ship") or "").lower()
        elif event in _SEES:
            self._see(ev)
        elif event == "FactionKillBond":
            raw = ev.get("AwardingFaction")
            name = ev.get("AwardingFaction_Localised") or raw
            if raw:
                self._names[raw] = name
                h = self.held.setdefault(_key(name), {"faction": name, "bonds": 0, "on_foot": 0, "amount": 0, "ship_amount": 0})
                h["bonds"] += 1
                h["on_foot"] += self._on_foot
                h["amount"] += ev.get("Reward") or 0
                h["ship_amount"] += 0 if self._on_foot else ev.get("Reward") or 0
        elif event == "Died" and not self._on_foot:
            self.held.clear()
        elif event == "RedeemVoucher" and (ev.get("Type") or "").lower() == "combatbond":
            # Older builds write a single Faction; newer a Factions list.
            for f in ev.get("Factions") or [{"Faction": ev.get("Faction"), "Amount": ev.get("Amount")}]:
                name, amount = self._names.get(f.get("Faction"), f.get("Faction")), f.get("Amount") or 0
                if not name or amount <= 0:
                    continue
                h = self.held.pop(_key(name), {})
                self.cash_ins.append({
                    "at": ev.get("timestamp"), "faction": name, "amount": amount, "system": system, "station": station,
                    "bonds": h.get("bonds", 0), "on_foot": h.get("on_foot", 0), "ship": _ship_part(amount, h), "war": self.war(system, name)})

    def _see(self, ev: dict) -> None:
        if not ev.get("StarSystem") or "Factions" not in ev:
            return      # nobody lives there, or it says nothing about them
        known = self.wars.setdefault(_key(ev["StarSystem"]), {})
        now, listed = ev.get("timestamp"), set()
        for c in ev.get("Conflicts") or []:
            sides = [c.get("Faction1") or {}, c.get("Faction2") or {}]
            pair = tuple(sorted(_key(s.get("Name")) for s in sides))
            if pair[0] == pair[1] or "" in pair:
                continue
            listed.add(pair)
            old, won = known.get(pair), {_key(s["Name"]): s.get("WonDays") or 0 for s in sides}
            # Over and running again, or fewer days won than before: the next war.
            same = old and not (old["status"] == "over" and c.get("Status")) and all(won[_key(s["name"])] >= s["won"] for s in old["sides"])
            known[pair] = {"began": old["began"] if same else now, "type": c.get("WarType"), "status": c.get("Status") or "over", "seen_at": now, "final": not c.get("Status"),
                           "sides": [{"name": s["Name"], "won": s.get("WonDays") or 0} for s in sides]}
        for pair, w in known.items():
            if pair not in listed and w["status"] != "over":
                w.update(status="over", seen_at=now)

    def war(self, system: str | None, faction: str | None) -> dict | None:
        """The faction's latest war or election in that system, told from its side."""
        mine = _key(faction)
        known = [w for pair, w in self.wars.get(_key(system), {}).items() if mine in pair]
        if not known:
            return None
        w = max(known, key=lambda w: (w["status"] != "over", w["seen_at"] or ""))
        us, them = sorted(w["sides"], key=lambda s: _key(s["name"]) != mine)
        return {"type": w["type"], "status": w["status"], "began": w["began"], "against": them["name"], "ours": us["won"], "theirs": them["won"],
                "seen_at": w["seen_at"], "final": w["final"]}

    def for_faction(self, faction: str) -> dict:
        """What you hold for it, and every cash-in, newest first."""
        k = _key(faction)
        return {"pending": self.held.get(k), "cash_ins": [c for c in reversed(self.cash_ins) if _key(c["faction"]) == k]}
