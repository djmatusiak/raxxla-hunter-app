"""faction_work.py — what you did for one faction in one system: for a squad's push.

Fed one journal event at a time by parser.py. Combat bonds come from bond_ledger.py and
conflict zones from conflict_zones.py, so both are counted in one place only.

Checked against the author's journals (2026-12-29):
- MissionCompleted carries FactionEffects: for each faction, one Influence row per system it
  moved in, with a SystemAddress and "+" to "+++++". About 1 in 5 is for another system
  than the one you hand it in, so a mission counts where the row says. A row with no faction
  name, or a trend that isn't up, is left out.
- RedeemVoucher for bounties names each faction it pays for, but no system: it counts where
  you are.
- MarketSell and the exploration sales name no faction. They count for whoever owns the station
  you are docked at (StationFaction in Docked). Only a profit counts, and nothing sold on
  the black market.
- No event says how much influence any of this moved in the end, or that a zone was won.
"""
from __future__ import annotations

COUNTS = ("bonds", "ship", "foot", "zones", "bounties", "missions", "inf", "trade", "data")
DAYS = 31


def key(name: str | None) -> str:
    return " ".join((name or "").split()).lower()


class Tracker:
    def __init__(self) -> None:
        self.rows: list[tuple] = []             # when, kind, amount, faction key, system key or address
        self.systems: dict[int, str] = {}       # address -> system key, for missions that count elsewhere
        self.owner: str | None = None           # who owns the station you are docked at

    def __repr__(self) -> str:      # its contents, so two reads of a journal can be compared
        return f"Tracker({vars(self)})"

    def feed(self, ev: dict, system: str | None = None) -> None:
        event, ts = ev.get("event"), ev.get("timestamp") or ""
        if ev.get("StarSystem") and ev.get("SystemAddress"):
            self.systems[ev["SystemAddress"]] = key(ev["StarSystem"])
        if event in ("Docked", "Location"):
            self.owner = (ev.get("StationFaction") or {}).get("Name") if event == "Docked" or ev.get("Docked") else None
        elif event in ("Undocked", "LoadGame", "FSDJump", "Died"):
            self.owner = None
        elif event == "RedeemVoucher" and (ev.get("Type") or "").lower() == "bounty":
            for f in ev.get("Factions") or [{"Faction": ev.get("Faction"), "Amount": ev.get("Amount")}]:
                self._add(ts, "bounties", f.get("Amount"), f.get("Faction"), key(system))
        elif event == "MissionCompleted":
            for f in ev.get("FactionEffects") or []:
                for i in f.get("Influence") or []:
                    if i.get("Trend") == "UpGood":
                        self._add(ts, "inf", (i.get("Influence") or "").count("+"), f.get("Faction"), i.get("SystemAddress"))
        elif event == "MarketSell" and not ev.get("BlackMarket"):
            self._add(ts, "trade", (ev.get("TotalSale") or 0) - (ev.get("AvgPricePaid") or 0) * (ev.get("Count") or 0), self.owner, key(system))
        elif event in ("SellExplorationData", "MultiSellExplorationData"):
            self._add(ts, "data", ev.get("TotalEarnings"), self.owner, key(system))

    def _add(self, ts: str, kind: str, amount, faction: str | None, place) -> None:
        if faction and place and type(amount) is int and amount > 0:
            self.rows.append((ts, kind, amount, key(faction), place))


def work_in(d: dict, system: str, faction: str, since: str, counts_in: str) -> dict:
    """The counts since then, and the one that matters day by day (UTC)."""
    out, days, mine, there = dict.fromkeys(COUNTS, 0), {}, key(faction), key(system)
    since = since[:19]

    def add(kind: str, amount: int, ts: str) -> None:
        out[kind] += amount
        if kind == counts_in:
            days[ts[:10]] = days.get(ts[:10], 0) + amount

    tracker, ledger = d.get("faction_work"), d.get("bond_ledger")
    for ts, kind, amount, who, place in tracker.rows if tracker else ():
        if who == mine and ts[:19] >= since and tracker.systems.get(place, place) == there:
            add(kind, amount, ts)
            out["missions"] += kind == "inf"
    for c in ledger.for_faction(faction)["cash_ins"] if ledger else ():
        if key(c["system"]) == there and (c["at"] or "")[:19] >= since:
            add("bonds", c["amount"], c["at"])
            if c["ship"] is not None:       # None: no kill was logged for it, so nobody can say
                out["ship"] += c["ship"]
                out["foot"] += c["amount"] - c["ship"]
    for z in (d.get("conflict_zones") or {}).get("zones") or ():
        out["zones"] += key(z["system"]) == there and key(z["side"]) == mine and (z["start"] or "")[:19] >= since
    return {**out, "days": [{"day": day, "amount": n} for day, n in sorted(days.items())[-DAYS:]]}


def held(d: dict, faction: str) -> int:
    """Bonds for it you have not cashed in: they count for nothing until you do."""
    ledger = d.get("bond_ledger")
    return ((ledger.for_faction(faction)["pending"] if ledger else None) or {}).get("amount", 0)
