"""contacts.py — everything your own journals say about other commanders:
friends-list online/offline, scans, chat, wings, PvP, and where you've seen
their fleet carriers. Pure-local, no network.

What the journal can and can't tell you (checked against real journals,
2026-12-18):

- **Friends** fires with Status Online/Offline/Requested/Added. It only fires
  while *your* game is running: an Online at login lists every friend online
  right then, and a later Offline/Online fires on each change. So a friend's
  online history is only ever known for the hours you were playing too. The
  hour-of-day rate below divides by *your* playing hours for that reason —
  counting raw sightings would just draw your own schedule.
- It **never gives another commander's location.** A position only comes from
  being near them: a ShipTargeted scan, a message on the system/local channel,
  an interdiction, a kill. Each of those is pinned to the system you were in.
- A fleet carrier's callsign is in every FSSSignalDiscovered (SignalType
  FleetCarrier) you pick up on arrival, plus Docked/CarrierJump when you're on
  it. Which carrier belongs to which commander isn't journaled anywhere, so
  you link it yourself (contact_store).
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone

_CMDR_DECORATE = re.compile(r"\$cmdr_decorate:#name=(.*);$", re.I)
_CALLSIGN = re.compile(r"\b([A-Z0-9]{3}-[A-Z0-9]{3})\s*$")
# Chat channels a real commander speaks on. "npc" is stations/ships;
# starsystem and local both mean "in the same system as you".
_PLAYER_CHANNELS = {"player", "wing", "friend", "squadron", "squadleaders",
                    "local", "starsystem", "voicechat"}
_SAME_SYSTEM_CHANNELS = {"local", "starsystem"}
# Everything feed() reads, so tests/test_ignored_events.py can check none of
# it is on parser.IGNORED_EVENTS (NPC chat is skipped separately, by channel).
RELEVANT_EVENTS = frozenset({
    "Friends", "ShipTargeted", "ReceiveText", "WingJoin", "WingAdd", "WingInvite",
    "PVPKill", "Interdicted", "Interdiction", "EscapeInterdiction", "Died",
    "FSSSignalDiscovered", "Docked", "CarrierJump", "Shutdown", "Fileheader",
})
MAX_MESSAGES = 50
MAX_SIGHTINGS = 200
GAME_IDLE = timedelta(hours=3)
# The game logs a friend going Online far more reliably than going Offline
# (the author's journals: ~490 Online vs ~60 Offline), so an Online with no Offline
# after it proves nothing an hour later. A friend counts as online for this
# long after their latest Online line (confirmed sessions: median ~85 min);
# past it they're "came on, no sign-off logged", and a session that never got
# an Offline is cut off here rather than running to the end of your game.
ONLINE_FRESH = timedelta(minutes=90)


def key(name: str | None) -> str | None:
    """One identity per commander, however the event spells them:
    'pilot404', 'CMDR pilot404', '$cmdr_decorate:#name=pilot404;'."""
    if not name:
        return None
    s = str(name).strip()
    m = _CMDR_DECORATE.match(s)
    if m:
        s = m.group(1)
    if s.lower().startswith("cmdr "):
        s = s[5:]
    s = s.strip()
    return s.lower() or None


def _plain(name: str) -> str:
    s = str(name).strip()
    m = _CMDR_DECORATE.match(s)
    if m:
        s = m.group(1)
    if s.lower().startswith("cmdr "):
        s = s[5:]
    return s.strip()


def callsign(signal_or_station: str | None) -> str | None:
    if not signal_or_station:
        return None
    m = _CALLSIGN.search(signal_or_station.strip())
    return m.group(1) if m else None


def _dt(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _hour_bucket(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H")


class Tracker:
    """Fed every journal event in order (parser.parse_all); result() once."""

    def __init__(self, ship_name=None):
        self._ship_name = ship_name or (lambda k: k)
        self._people: dict[str, dict] = {}
        self._open: dict[str, str] = {}       # key -> Online-since ts, while your game runs
        self._ping: dict[str, str] = {}       # key -> latest Online line while open
        self._intervals: dict[str, list] = defaultdict(list)
        self._my_hours: set[str] = set()      # "YYYY-MM-DDTHH" buckets you were in game
        self._last_ts: str | None = None
        self._last_event: str | None = None
        self._carriers: dict[str, dict] = {}  # callsign -> {name, sightings}
        # SystemAddress -> name, learned from any event that carries both.
        # Carrier signals are pinned by their own SystemAddress, not by "the
        # last system you jumped to": on arrival the game writes the signal a
        # moment BEFORE the FSDJump, which once put a parked carrier in the
        # system you'd just left.
        self._addr_names: dict[int, str] = {}

    # ------------------------------------------------------------------ people
    def _person(self, raw_name: str) -> dict | None:
        k = key(raw_name)
        if not k:
            return None
        p = self._people.get(k)
        if p is None:
            p = self._people[k] = {
                "key": k, "name": _plain(raw_name), "friend": False,
                "friend_status": None, "friend_status_at": None, "friended_at": None,
                "online_sightings": 0, "first_seen": None, "last_seen": None,
                "scans": [], "messages": [], "sightings": [], "wing": [],
                "pvp": [], "squad_msgs": 0,
            }
        return p

    def _touch(self, p: dict, ts: str | None) -> None:
        if not ts:
            return
        if not p["first_seen"] or ts < p["first_seen"]:
            p["first_seen"] = ts
        if not p["last_seen"] or ts > p["last_seen"]:
            p["last_seen"] = ts

    def _sight(self, p: dict, ts, system, how) -> None:
        if not system:
            return
        s = p["sightings"]
        if s and s[-1]["system"] == system and s[-1]["how"] == how:
            s[-1]["last"] = ts
            s[-1]["count"] += 1
        else:
            s.append({"system": system, "first": ts, "last": ts, "how": how, "count": 1})
            if len(s) > MAX_SIGHTINGS:
                del s[0]

    def _cap(self, k: str, ts: str | None) -> str | None:
        """End of a session that got no Offline: your game's end, but no later
        than ONLINE_FRESH after their last Online line."""
        ping = _dt(self._ping.get(k) or self._open.get(k))
        end = _dt(ts)
        if ping and end and end - ping > ONLINE_FRESH:
            return (ping + ONLINE_FRESH).strftime("%Y-%m-%dT%H:%M:%SZ")
        return ts

    def _close_all(self, ts: str | None) -> None:
        for k, since in self._open.items():
            end = self._cap(k, ts)
            if end and end >= since:
                self._intervals[k].append((since, end))
        self._open.clear()
        self._ping.clear()

    # ------------------------------------------------------------------- feed
    def feed(self, ev: dict, system: str | None) -> None:
        ts = ev.get("timestamp")
        event = ev.get("event")
        if event == "Fileheader":
            # A new journal file = the game was restarted; whatever we knew
            # about who was online ends at the last event of the old file.
            self._close_all(self._last_ts)
        d = _dt(ts)
        if d:
            self._my_hours.add(_hour_bucket(d))
            self._last_ts = ts
        self._last_event = event
        addr = ev.get("SystemAddress")
        if addr and ev.get("StarSystem"):
            self._addr_names[addr] = ev["StarSystem"]

        if event == "Shutdown":
            self._close_all(ts)

        elif event == "Friends":
            p = self._person(ev.get("Name"))
            if not p:
                return
            status = ev.get("Status")
            p["friend_status"], p["friend_status_at"] = status, ts
            if status in ("Online", "Offline", "Added"):
                p["friend"] = True
            if status == "Added" and not p["friended_at"]:
                p["friended_at"] = ts
            if status == "Online":
                p["online_sightings"] += 1
                self._open.setdefault(p["key"], ts)
                self._ping[p["key"]] = ts
                self._touch(p, ts)
            elif status == "Offline":
                since = self._open.pop(p["key"], None)
                self._ping.pop(p["key"], None)
                if since:
                    self._intervals[p["key"]].append((since, ts))
            elif status in ("Lost", "Removed", "Declined"):
                self._open.pop(p["key"], None)
                self._ping.pop(p["key"], None)
                if status != "Declined":
                    p["friend"] = False

        elif event == "ShipTargeted":
            raw = ev.get("PilotName") or ""
            if not _CMDR_DECORATE.match(raw):
                return  # an NPC
            p = self._person(raw)
            if not p:
                return
            ship = ev.get("Ship_Localised") or (self._ship_name(ev["Ship"]) if ev.get("Ship") else None)
            scan = {k: v for k, v in {
                "timestamp": ts, "system": system, "ship": ship,
                "rank": ev.get("PilotRank"), "squadron": ev.get("SquadronID"),
                "power": ev.get("Power"), "faction": ev.get("Faction"),
                "legal_status": ev.get("LegalStatus"), "bounty": ev.get("Bounty"),
                "shield": ev.get("ShieldHealth"), "hull": ev.get("HullHealth"),
                "stage": ev.get("ScanStage"),
            }.items() if v is not None}
            last = p["scans"][-1] if p["scans"] else None
            if last and last.get("ship") == ship and last.get("system") == system \
                    and (_dt(ts) or datetime.min.replace(tzinfo=timezone.utc)) - \
                    (_dt(last["timestamp"]) or datetime.min.replace(tzinfo=timezone.utc)) < timedelta(minutes=10):
                last.update(scan)  # same lock, deeper scan stage
            else:
                p["scans"].append(scan)
            self._touch(p, ts)
            self._sight(p, ts, system, "scanned")

        elif event == "ReceiveText":
            channel = (ev.get("Channel") or "").lower()
            if channel not in _PLAYER_CHANNELS:
                return
            p = self._person(ev.get("From"))
            if not p:
                return
            if channel == "squadron":
                p["squad_msgs"] += 1  # only your own squadron's members can speak here
            p["messages"].append({"timestamp": ts, "channel": channel,
                                  "text": ev.get("Message_Localised") or ev.get("Message") or "",
                                  "system": system if channel in _SAME_SYSTEM_CHANNELS else None})
            if len(p["messages"]) > MAX_MESSAGES:
                del p["messages"][0]
            self._touch(p, ts)
            if channel in _SAME_SYSTEM_CHANNELS:
                self._sight(p, ts, system, "chat")

        elif event in ("WingJoin", "WingAdd", "WingInvite"):
            names = ev.get("Others") if event == "WingJoin" else [ev.get("Name")]
            for n in names or []:
                n = n.get("Name") if isinstance(n, dict) else n
                p = self._person(n)
                if p:
                    p["wing"].append({"timestamp": ts, "kind": event})
                    self._touch(p, ts)

        elif event == "PVPKill":
            p = self._person(ev.get("Victim"))
            if p:
                p["pvp"].append({"timestamp": ts, "kind": "you_killed", "system": system})
                self._touch(p, ts)
                self._sight(p, ts, system, "combat")

        elif event in ("Interdicted", "Interdiction", "EscapeInterdiction"):
            if not ev.get("IsPlayer"):
                return
            who = ev.get("Interdictor") if event != "Interdiction" else ev.get("Interdicted")
            p = self._person(who)
            if p:
                kind = {"Interdicted": "interdicted_you", "Interdiction": "you_interdicted",
                        "EscapeInterdiction": "you_escaped"}[event]
                p["pvp"].append({"timestamp": ts, "kind": kind, "system": system,
                                 "submitted": ev.get("Submitted"), "success": ev.get("Success")})
                self._touch(p, ts)
                self._sight(p, ts, system, "combat")

        elif event == "Died":
            killers = ev.get("Killers") or ([{"Name": ev.get("KillerName"), "Ship": ev.get("KillerShip")}]
                                            if ev.get("KillerName") else [])
            for k in killers:
                n = k.get("Name") or ""
                if not n.lower().startswith("cmdr "):
                    continue  # NPCs never carry the Cmdr prefix
                p = self._person(n)
                if p:
                    p["pvp"].append({"timestamp": ts, "kind": "killed_you", "system": system,
                                     "ship": self._ship_name(k["Ship"]) if k.get("Ship") else None})
                    self._touch(p, ts)
                    self._sight(p, ts, system, "combat")

        elif event == "FSSSignalDiscovered" and ev.get("SignalType") == "FleetCarrier":
            # StartJump (hyperspace) names the destination with its address,
            # so the arrival system is known even on a first visit. An
            # address we can't name is skipped rather than guessed.
            addr = ev.get("SystemAddress")
            where = self._addr_names.get(addr) if addr else system
            self._carrier(ev.get("SignalName"), ts, where, "signal")

        elif event in ("Docked", "CarrierJump") and ev.get("StationType") == "FleetCarrier":
            self._carrier(ev.get("StationName"), ts, ev.get("StarSystem") or system,
                          "docked" if event == "Docked" else "jumped_aboard", ev.get("MarketID"))

    def _carrier(self, signal: str | None, ts, system, how, market_id=None) -> None:
        cs = callsign(signal)
        if not cs or not system:
            return
        c = self._carriers.setdefault(cs, {"callsign": cs, "name": None, "market_id": None,
                                           "sightings": []})
        if market_id:
            c["market_id"] = market_id
        name = signal.strip()[: -len(cs)].strip() if signal and signal.strip() != cs else None
        if name:
            c["name"] = name
        s = c["sightings"]
        if s and s[-1]["system"] == system:
            s[-1]["last"] = ts
            if how != "signal":
                s[-1]["how"] = how
        else:
            s.append({"system": system, "first": ts, "last": ts, "how": how})

    # ----------------------------------------------------------------- result
    def result(self) -> dict:
        """End-of-parse snapshot. Intervals still open stay open (`open_since`):
        if your game is still running, those friends are online right now —
        which only the caller can judge, at request time (game_running())."""
        intervals = {k: list(v) for k, v in self._intervals.items()}
        online_now = dict(self._open)
        for k, since in self._open.items():
            intervals.setdefault(k, []).append((since, self._cap(k, self._last_ts)))

        my_by_hour = [0] * 24
        for b in self._my_hours:
            my_by_hour[int(b[11:13])] += 1

        people = []
        for k, p in self._people.items():
            seen_buckets = set()
            online_secs = 0
            for a, b in intervals.get(k, []):
                da, db = _dt(a), _dt(b)
                if not da or not db:
                    continue
                online_secs += max(0, (db - da).total_seconds())
                h = da.replace(minute=0, second=0)
                while h <= db:
                    seen_buckets.add(_hour_bucket(h))
                    h += timedelta(hours=1)
            seen_by_hour = [0] * 24
            for b in seen_buckets & self._my_hours:
                seen_by_hour[int(b[11:13])] += 1
            last_online = max((b for _, b in intervals.get(k, []) if b), default=None)
            people.append({
                **p,
                "online_since": online_now.get(k),
                "online_ping": self._ping.get(k) if k in online_now else None,
                "last_online": last_online,
                "sessions": [{"start": a, "end": b, "open": a == online_now.get(k)}
                             for a, b in intervals.get(k, [])][-60:],
                "online_hours_seen": round(online_secs / 3600, 1),
                "by_hour_seen": seen_by_hour,
            })
        people.sort(key=lambda p: p["last_seen"] or "", reverse=True)
        return {
            "people": people,
            "my_by_hour": my_by_hour,
            "last_event": self._last_event,
            "last_event_at": self._last_ts,
            "carriers": self._carriers,
        }


# Lighthouse gives someone a code to prove their commander name; they send it as
# a direct message, where the game itself writes who it's from. The code and the
# line are an agreement with Lighthouse: don't change one side alone.
_CODE = re.compile(r"(?<![A-Z0-9])LOR[- ]?([2-9A-HJKMNP-Z]{4})[- ]?([2-9A-HJKMNP-Z]{4})(?![A-Z0-9])", re.I)
CODE_DAYS = 14


def lighthouse_codes(people: list[dict], now: datetime | None = None) -> list[dict]:
    """[{name, code, at, line}] from recent direct messages, newest first. No
    other channel counts: only a direct message is meant for you."""
    since = (now or datetime.now(timezone.utc)) - timedelta(days=CODE_DAYS)
    out = {}
    for p in people:
        for m in p["messages"]:
            at = _dt(m["timestamp"])
            if m["channel"] != "player" or not at or at < since:
                continue
            for a, b in _CODE.findall(m["text"]):
                code = f"LOR-{a}-{b}".upper()
                # Sent twice: the first one is when they proved it.
                if (p["key"], code) not in out or m["timestamp"] < out[p["key"], code]["at"]:
                    out[p["key"], code] = {"name": p["name"], "code": code, "at": m["timestamp"],
                                           "line": f"CMDR {p['name']} | {code} | {m['timestamp']}"}
    return sorted(out.values(), key=lambda c: c["at"], reverse=True)


def game_running(snapshot: dict, now: datetime | None = None) -> bool:
    """Is your game still up? No Shutdown yet, and the journal isn't stale —
    a crash writes no Shutdown, so without the idle cut-off a friend who was
    online when you crashed would read as online forever."""
    now = now or datetime.now(timezone.utc)
    last = _dt(snapshot.get("last_event_at"))
    return (snapshot.get("last_event") not in (None, "Shutdown")
            and last is not None and now - last < GAME_IDLE)


def online_state(p: dict, running: bool, now: datetime | None = None) -> str | None:
    """"online" while their latest Online line is fresh; "unconfirmed" when it
    came with no Offline since but is older than ONLINE_FRESH (the game often
    never logs the Offline); None otherwise."""
    if not (running and p.get("online_since")):
        return None
    ping = _dt(p.get("online_ping") or p["online_since"])
    now = now or datetime.now(timezone.utc)
    return "online" if ping and now - ping < ONLINE_FRESH else "unconfirmed"


def summary_row(p: dict, running: bool, now: datetime | None = None) -> dict:
    """The list view — no per-event detail."""
    last_scan = p["scans"][-1] if p["scans"] else {}
    return {
        "key": p["key"], "name": p["name"], "friend": p["friend"],
        "online_now": online_state(p, running, now) == "online",
        "online_unconfirmed": online_state(p, running, now) == "unconfirmed",
        "online_ping": p.get("online_ping"), "last_online": p["last_online"],
        "last_seen": p["last_seen"], "online_sightings": p["online_sightings"],
        "scans": len(p["scans"]), "messages": len(p["messages"]),
        "wing": len(p["wing"]), "pvp": len(p["pvp"]), "squad_msgs": p.get("squad_msgs", 0),
        "ship": last_scan.get("ship"), "squadron": last_scan.get("squadron"),
        "last_system": p["sightings"][-1]["system"] if p["sightings"] else None,
        "last_system_at": p["sightings"][-1]["last"] if p["sightings"] else None,
    }


def my_squadron_tag(people: list[dict]) -> str | None:
    """Your squadron's tag isn't journaled (SquadronStartup gives its name and
    id, not the 4-letter tag). Anyone who spoke on the squadron channel was in
    it, so the tag most of them were scanned wearing is yours."""
    tags: dict[str, int] = defaultdict(int)
    for p in people:
        if p.get("squad_msgs"):
            tag = next((s["squadron"] for s in reversed(p["scans"]) if s.get("squadron")), None)
            if tag:
                tags[tag.upper()] += 1
    return max(tags, key=tags.get) if tags else None


def is_squadmate(row: dict, tag: str | None) -> bool:
    """Spoke on your squadron channel, or was last scanned wearing its tag."""
    return bool(row.get("squad_msgs")) or bool(tag and (row.get("squadron") or "").upper() == tag)


def hour_rate(seen: list[int], mine: list[int]) -> list[float | None]:
    """Of the hours you were in game at hour-of-day h, the share they were
    online too. None where you've never played at that hour — unknown, not 0."""
    return [round(s / m, 3) if m else None for s, m in zip(seen, mine)]
