"""powerplay.py — your power, your rank, and where each week's merits came from.

Fed one journal event at a time by parser.py. Checked against the author's 486 logins and
368 merit events (2026-12-29):
- Ranks 2 to 5 start at 2,000, 5,000, 9,000 and 15,000 merits, and every rank after that
  takes 8,000. That fits every login.
- Totals never fall while you stay with a power, not even at the weekly reset.
- The game sometimes writes the same gain twice, with the same total. So a gain is what the
  running total went up by, not MeritsGained.
- Some merits arrive while the game is closed: the total at login is then higher than before.
- PowerplayState is only ever Unoccupied, Exploited, Fortified or Stronghold. An unoccupied
  system lists each power's progress. Past 30% a power is moving in, and two of them past it
  make the system contested: players' guides give that rule, the journal has no word for it.
- PowerplayStateControlProgress can be nonsense (12,271 where 1 is full), so it isn't kept.
- No event says where merits were earned. The place is the system you were in when they
  arrived, so a reward for work elsewhere counts where you were by then.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

_STARTS = (0, 2000, 5000, 9000, 15000)      # merits at which ranks 1 to 5 begin
_STEP = 8000
WEEKS = 12
MOVING_IN = 0.3


def rank_start(rank: int) -> int:
    return _STARTS[max(rank, 1) - 1] if rank <= 5 else _STARTS[-1] + _STEP * (rank - 5)


def rank_at(merits: int) -> int:
    if merits >= _STARTS[-1]:
        return 5 + (merits - _STARTS[-1]) // _STEP
    return sum(merits >= s for s in _STARTS)


def _time(ts: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat((ts or "")[:19]).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def week_start(at: datetime) -> datetime:
    """The Thursday 07:00 UTC the Powerplay week began on."""
    at -= timedelta(hours=7)
    day = at.replace(hour=0, minute=0, second=0, microsecond=0)
    return day - timedelta(days=(day.weekday() - 3) % 7) + timedelta(hours=7)


def _held(ev: dict) -> dict:
    """Who holds a system, or who is after it."""
    race = [[p["Power"], round(p.get("ConflictProgress") or 0, 4)] for p in ev.get("PowerplayConflictProgress") or [] if p.get("Power")]
    race.sort(key=lambda p: (-p[1], p[0]))
    return {"power": ev.get("ControllingPower"), "state": ev["PowerplayState"], "seen_at": ev.get("timestamp") or "",
            "reinforced": ev.get("PowerplayStateReinforcement"), "undermined": ev.get("PowerplayStateUndermining"),
            "race": race, "leading": [name for name, progress in race if progress >= MOVING_IN]}


def _iso(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


class Tracker:
    def __init__(self) -> None:
        self.power: str | None = None
        self.rank: int | None = None
        self.merits: int | None = None      # None: not known yet, so a login total is only a start
        self.pledged_at: str | None = None
        self.gains: list[tuple[str, int, str | None]] = []      # when, how many, system (None: game closed)
        self.systems: dict[str, dict] = {}  # system -> who held it when you last saw it

    def __repr__(self) -> str:      # its contents, so two reads of a journal can be compared
        return f"Tracker({vars(self)})"

    def _pledge(self, power: str | None, at: str | None) -> None:
        self.power, self.rank, self.merits, self.pledged_at = power, None, None, at

    def feed(self, ev: dict, system: str | None = None) -> None:
        event, ts = ev.get("event"), ev.get("timestamp") or ""
        if event in ("FSDJump", "Location", "CarrierJump"):
            if ev.get("StarSystem") and ev.get("PowerplayState"):
                self.systems[ev["StarSystem"]] = _held(ev)
            elif ev.get("StarSystem"):
                self.systems.pop(ev["StarSystem"], None)
        elif event == "PowerplayLeave":
            self._pledge(None, None)
        elif event == "PowerplayJoin":
            self._pledge(ev.get("Power"), ts)
        elif event == "PowerplayDefect":
            self._pledge(ev.get("ToPower"), ts)
        elif event == "PowerplayRank":
            self.rank = ev.get("Rank") or self.rank
        elif event == "Powerplay":
            if ev.get("Power") != self.power:
                self._pledge(ev.get("Power"), None)
            total = ev.get("Merits")
            if total is not None:
                if self.merits is not None and total > self.merits:
                    self.gains.append((ts, total - self.merits, None))
                self.merits = total
            self.rank = ev.get("Rank") or self.rank
            at = _time(ts)
            if at and ev.get("TimePledged") is not None:
                self.pledged_at = _iso(at - timedelta(seconds=ev["TimePledged"]))
        elif event == "PowerplayMerits":
            if ev.get("Power") != self.power:
                self._pledge(ev.get("Power"), None)
            gained, total = ev.get("MeritsGained") or 0, ev.get("TotalMerits")
            if total is not None:
                if self.merits is not None:
                    gained = total - self.merits
                self.merits = max(self.merits or 0, total)
                self.rank = max(self.rank or 0, rank_at(self.merits))
            if gained > 0:
                self.gains.append((ts, gained, system))


def merits_in(tracker: Tracker | None, system: str, since: str) -> int:
    """Merits for the power you have now that arrived in a system from `since` on."""
    if tracker is None or not tracker.power:
        return 0
    start, name = max(since[:19], (tracker.pledged_at or "")[:19]), system.casefold()
    return sum(gained for ts, gained, place in tracker.gains if place and place.casefold() == name and ts[:19] >= start)


def seen_in(tracker: Tracker | None, system: str) -> dict | None:
    """Who held a system when you last saw it, or None if you never did."""
    return next((held for name, held in tracker.systems.items() if name.casefold() == system.casefold()), None) if tracker else None


def summary(tracker: Tracker | None, now: datetime | None = None) -> dict | None:
    """What the Commander page shows, or None for someone who never pledged."""
    if tracker is None or not (tracker.power or tracker.gains):
        return None
    now = now or datetime.now(timezone.utc)
    this_week = week_start(now)
    weeks = [{"start": _iso(this_week - timedelta(weeks=i)), "merits": 0, "places": {}} for i in range(WEEKS)]
    for ts, gained, system in tracker.gains:
        at = _time(ts)
        ago = (this_week - week_start(at)).days // 7 if at else -1
        if 0 <= ago < WEEKS:
            weeks[ago]["merits"] += gained
            place = weeks[ago]["places"].setdefault(system, {"system": system, "merits": 0, "last": ts})
            place["merits"] += gained
            place["last"] = max(place["last"], ts)
    for week in weeks:
        week["places"] = sorted(week["places"].values(), key=lambda p: (-p["merits"], p["system"] or "~"))
        for place in week["places"]:
            held = tracker.systems.get(place["system"])
            place["held"] = held and {k: held[k] for k in ("power", "state", "seen_at")}
    out = {"power": tracker.power, "rank": tracker.rank, "merits": tracker.merits, "pledged_at": tracker.pledged_at,
           "next": None, "weeks": weeks}
    rank, merits = tracker.rank, tracker.merits
    # Powerplay before late 2024 counted ranks another way; say nothing rather than a wrong number.
    if rank and merits is not None and rank_start(rank) <= merits < rank_start(rank + 1):
        out["next"] = {"rank": rank + 1, "from": rank_start(rank), "to": rank_start(rank + 1)}
    return out
