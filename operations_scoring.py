"""operations_scoring.py — groups the Operations site-visit log into
sessions and folds in Merc Coins, wing membership, and combat totals.

Pure functions over already-structured records (operations_log from
operations_events.py, wing sessions from wing_scoring.sessions(), combat_log
from combat_events.py, the statistics dump parser.py already retains), same
split as mining_sessions.py/combat_scoring.py — no journal I/O.

LOGGED RUNS COME FIRST
-----------------------
operations_runs.py reads each run's real start, end, name and reward from the
game sessions around it. Everything below about wings, gaps and padding is only
for site visits that fall outside every logged run.

TWO KINDS OF FALLBACK SESSION
------------------------------
Squad Operations (a wing is present): wing_scoring.sessions() already gives
an exact boundary from WingJoin/WingAdd through WingLeave (or its Shutdown/
supersede fallback) — built for exactly this kind of multiplayer activity.
Any wing session that overlaps at least one Operations site visit is a squad
Operations session, and everything inside its [start, end] window is
attributed with confidence, since the boundary itself is real journal fact,
not inference.

Solo Operations (no wing): there is no boundary at all — a site visit is the
only real-time signal solo play leaves behind, and it only marks the start.
Consecutive site visits within `gap_minutes` are grouped into one run (same
shape of heuristic as mining_sessions.sessionize()), and the window used to
attribute kills is padded `gap_minutes` past the last visit — the only way
to catch the kills that happen *after* the drop, since nothing in the
journal ever says "the Operations run ended here". This is a deliberate
best-effort, not a mission log: a burst of unrelated bounty-hunting within
that trailing window would get swept in, same honesty mining_sessions
already applies to its own gap threshold.

TELLING A REAL OPERATIONS KILL FROM SHIP-BUILD TESTING
--------------------------------------------------------
the author tests ship builds by solo bounty-hunting at ordinary resource sites —
real kills, real journal Bounty events, nothing to do with Operations. The
site name is the only thing that tells the two apart: only Bounty/
CommitCrime records whose timestamp falls inside a real site-visit window
(solo or squad) get attributed here. A ship-testing kill with no Operations
site ever visited near it contributes nothing.

CANCELLED / RECONNECTED / GLITCHED SQUAD RUNS
-----------------------------------------------
the author: some wing sessions in the raw log are only seconds long — a join
immediately followed by a leave (a bad connection, a rejoin after a server
hiccup), not a real run. `min_duration_minutes` (default 1) drops these
squad sessions before they reach a summary. It does NOT require a Merc
Coins payout to keep a session — a failed or bugged run (the author: a settlement
with an unresettable breaker panel, forcing a quit) is still a real session
that just paid nothing, and hiding it would make "quit due to a bug"
indistinguishable from "never happened". Solo sessions have no equivalent
short-blip problem (a site visit already proves real presence), so the
filter is a no-op for them in practice.

WHAT ISN'T ATTRIBUTED
-----------------------
Merc Coins are a lifetime-total-only figure (see the Statistics dump) — the
journal gives no way to split a balance delta into "which session earned
this coin". They're surfaced as a separate snapshot (merccoins_summary),
never as a per-session number.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from operations_events import VISITS

DEFAULT_GAP_MINUTES = 30
DEFAULT_MIN_DURATION_MINUTES = 1
LOBBY_MINUTES = 2


def _parse_ts(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None


def _minutes_between(a: str | None, b: str | None) -> float | None:
    ta, tb = _parse_ts(a), _parse_ts(b)
    if ta is None or tb is None:
        return None
    return (tb - ta).total_seconds() / 60.0


def _add_minutes(ts: str | None, minutes: float) -> str | None:
    t = _parse_ts(ts)
    if t is None:
        return ts
    return (t + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def _in_window(ts: str | None, start: str | None, end: str | None) -> bool:
    t = _parse_ts(ts)
    s = _parse_ts(start)
    if t is None or s is None:
        return False
    e = _parse_ts(end)
    if e is None:
        return t >= s
    return s <= t <= e


def merccoins_summary(statistics: dict | None) -> dict:
    """Merc Coins live inside the periodic Statistics dump, lifetime-total
    only — same shape as combat_scoring.cqc_summary's CQC block, same
    caveat: a snapshot, never a history, since no other event names them."""
    def _find(d):
        if isinstance(d, dict):
            if "MercCoins_Current" in d:
                return d
            for v in d.values():
                found = _find(v)
                if found:
                    return found
        elif isinstance(d, list):
            for v in d:
                found = _find(v)
                if found:
                    return found
        return None

    mc = _find(statistics or {}) or {}
    return {
        "current": mc.get("MercCoins_Current"),
        "total_earned": mc.get("MercCoins_Total_Earned"),
        "total_spent": mc.get("MercCoins_Total_Spent"),
        "spent_on_gear": mc.get("MercCoins_Spent_On_MercGear"),
        "spent_on_engineering": mc.get("MercCoins_Spent_On_Engineering"),
    }


def _site_names(records: list[dict]) -> list[str]:
    return sorted({r["site"] for r in records if r.get("site")})


def _systems(records: list[dict]) -> list[str]:
    return sorted({r["system"] for r in records if r.get("system")})


# Which Operation each objective *site* belongs to.
# Two tiers of evidence, both confirmed 2026-09-03, neither a lexical-match
# hunch (see the retracted "Compromised Cargo Depot -> Tactical Takedown"
# guess this replaced):
#
# Confirmed by the author actually playing them:
#   - Research Vessel -> Biohazard Takedown ("i know bio-hazard is the
#     research vessel")
#   - Compromised Cargo Depot -> Terminal Prosecution (his description
#     matches exactly: pure ship combat, 3 waves — 1st/2nd elite NPCs, 3rd
#     elite NPCs + the general as final target — fought in open space at an
#     asteroid megaship base)
#
# Confirmed by Frontier's own internal event-key naming (SupercruiseDestin-
# ationDrop's Type/Docked's StationName carry both; the raw key is checked
# against the journal, not guessed from flavor text):
#   - Cargo Vessel -> Reclamation Point. Internal key is literally
#     "Operations_Megaship_Massacre_Megaship_RECLAIM_name" — distinct from
#     "Compromised Cargo Depot" above, a different site entirely despite the
#     similar name.
#   - Hijacked Megaship -> Tactical Takedown. Internal key is
#     "Operations_COUNTERATTACK_Megaship_name" — matches Tactical Takedown's
#     flavor text ("compromised by a rival faction... bring firepower to
#     bear on the general") and the author's own tentative "I believe", corroborated
#     by Power Regulator mission items tied to specific MissionIDs in his
#     ShipLocker matching his description of resetting 4 power regulators.
#
# "Frontline Runner" is the staging hub (Frontier's own text: "Operation
# Runner"), never a mission type — deliberately absent from this table.
#
# "Derelict Megaship" -> Found Adrift rests on less: one run (2026-10-25), whose
# "Classified Material" pickup matches the Pilots Trade Network guide's
# description (an abandoned megaship, extract a classified material).
#
# Rapid Response and Under Siege happen at an ordinary settlement, so they have
# no site name: see _identify().
#
# All of this is the FALLBACK, for a run operations_runs.py couldn't name. The
# journal's Missions list names the Operation as you load in; it agrees with
# these rules on every run that has both.
OPERATION_TYPE_BY_SITE = {
    "Research Vessel": "Biohazard Takedown",
    "Compromised Cargo Depot": "Terminal Prosecution",
    "Cargo Vessel": "Reclamation Point",
    "Hijacked Megaship": "Tactical Takedown",
    "Derelict Megaship": "Found Adrift",
}


_HUB = "Frontline Runner"


def _operation_types(records: list[dict]) -> list[str]:
    return sorted({OPERATION_TYPE_BY_SITE[s] for s in _site_names(records) if s in OPERATION_TYPE_BY_SITE})


def _identify(records: list[dict], kills: int, squad: bool) -> tuple[list[str], dict | None]:
    """(operation types, the clue that named them when no visited site did).

    Checked 2026-12-26 against all 208 of the author's runs. In the 185 with a visited
    site, the scanner showed that same site every time and nothing else, and
    none approached a settlement or docked at a Rescue Ship. The other 23:
    6 had the site on the scanner only, 12 shuttled between a settlement and
    the Rescue Ship, 4 fought ships at a settlement then got out on foot."""
    types = _operation_types([r for r in records if r["kind"] in VISITS])
    if types:
        return types, None
    signals = [r for r in records if r["kind"] == "signal" and r["site"] in OPERATION_TYPE_BY_SITE]
    if signals:
        return _operation_types(signals), {"site": signals[0]["site"], "why": "seen on the scanner, no drop logged"}
    settlement = next((r["site"] for r in records if r["kind"] == "settlement"), None)
    if settlement is None:
        return [], None
    kinds = {r["kind"] for r in records}
    if "rescue_dock" in kinds:
        return ["Rapid Response"], {"site": settlement, "why": "shuttled between here and a Rescue Ship"}
    # Squad only: a solo run's window is padded past its last visit, so an
    # ordinary raid straight after would look the same.
    if squad and kills and "on_foot" in kinds:
        return ["Under Siege"], {"site": settlement, "why": "fought here, then got out on foot"}
    return [], None


def _attribute_combat(start: str | None, end: str | None,
                       combat_log: list[dict]) -> tuple[int, int, int]:
    bounty_total = 0
    kills = 0
    crimes = 0
    for r in combat_log:
        if not _in_window(r.get("timestamp"), start, end):
            continue
        if r.get("kind") == "bounty":
            bounty_total += r.get("total_reward") or 0
            kills += 1
        elif r.get("kind") == "crime":
            crimes += 1
    return bounty_total, kills, crimes


def _group_solo_visits(site_log: list[dict], gap_minutes: float) -> list[list[dict]]:
    """Gap-based grouping of site-visit records only — same shape as
    mining_sessions.sessionize(), one level simpler since there's no ring/
    body concept here, only elapsed time."""
    groups: list[list[dict]] = []
    current: list[dict] = []
    for r in sorted(site_log, key=lambda x: x["timestamp"]):
        if not current:
            current = [r]
            continue
        gap = _minutes_between(current[-1]["timestamp"], r["timestamp"])
        if gap is not None and gap > gap_minutes:
            groups.append(current)
            current = [r]
        else:
            current.append(r)
    if current:
        groups.append(current)
    return groups


def _reward(run: dict) -> dict:
    """What a run paid. paid: True/False, or None when the journal can't say
    (still running, or the login after it is missing)."""
    out = {k: run.get(k) for k in ("credits", "materials", "locker", "merits")}
    known = [out[k] for k in ("credits", "materials", "locker") if out[k] is not None]
    out["paid"] = True if out["merits"] or any(known) else False if out["credits"] is not None else None
    return out


def _logged_session(run: dict, operations_log: list[dict], wing_sessions: list[dict],
                    combat_log: list[dict]) -> dict:
    """A session from operations_runs.py: real start, end, name and reward."""
    start, end = run["start"], run["end"]
    records = [r for r in operations_log if _in_window(r["timestamp"], start, end)]
    visits = [r for r in records if r["kind"] in VISITS]
    # The squad forms in the lobby, and that wing closes as the run loads. It
    # usually re-forms inside; when it doesn't, the lobby's names are the squad.
    inside = [w for w in wing_sessions if _in_window(w.get("start"), start, end) and w.get("members")]
    lobby = [w for w in wing_sessions if w.get("end") and _in_window(w["end"], _add_minutes(start, -LOBBY_MINUTES), start)]
    members = sorted({m for w in inside or lobby[-1:] for m in w.get("members") or []})
    bounty_total, kills, crimes = _attribute_combat(start, end, combat_log)
    types, clue = _identify(records, kills, True)
    if run.get("name"):
        types = [run["name"]]
        if clue is None and not any(s != _HUB for s in _site_names(visits)):
            place = next((r["site"] for r in records if r["kind"] == "settlement"), None)
            clue = {"site": place} if place else None
        clue = {"site": clue["site"], "why": None} if clue else None
    return {
        "mode": "squad" if members else "solo",
        "start": start,
        "end": end,
        "duration_minutes": _minutes_between(start, end),
        "members": members,
        "sites": _site_names(visits),
        "operation_types": types,
        "clue": clue,
        "systems": _systems(visits) or _systems(records),
        "bounty_total": bounty_total,
        "kills": kills,
        "crimes": crimes,
        "end_reason": None,
        "reward": _reward(run),
    }


def sessions(operations_log: list[dict], wing_sessions: list[dict],
             combat_log: list[dict], gap_minutes: float = DEFAULT_GAP_MINUTES,
             min_duration_minutes: float = DEFAULT_MIN_DURATION_MINUTES,
             runs: list[dict] | None = None) -> list[dict]:
    """The Operations session list. `runs` (operations_runs.py) come first and
    are exact. Site visits outside all of them are grouped the older way:
    wing_scoring's boundaries, then gap-based solo groups."""
    out: list[dict] = []
    for run in runs or []:
        s = _logged_session(run, operations_log, wing_sessions, combat_log)
        short = s["duration_minutes"] is not None and s["duration_minutes"] < min_duration_minutes
        if not short or s["reward"]["paid"]:
            out.append(s)
    squad_windows: list[tuple[str | None, str | None]] = []

    visits = [r for r in operations_log if r["kind"] in VISITS
              and not any(_in_window(r["timestamp"], run["start"], run["end"]) for run in runs or [])]

    for w in wing_sessions:
        start, end = w.get("start"), w.get("end")
        claimed = [r for r in visits if _in_window(r["timestamp"], start, end)]
        if not claimed:
            continue
        squad_windows.append((start, end))
        duration = _minutes_between(start, end)
        if duration is not None and duration < min_duration_minutes:
            continue
        bounty_total, kills, crimes = _attribute_combat(start, end, combat_log)
        types, clue = _identify([r for r in operations_log if _in_window(r["timestamp"], start, end)], kills, True)
        out.append({
            "mode": "squad",
            "start": start,
            "end": end,
            "duration_minutes": duration,
            "members": w.get("members", []),
            "sites": _site_names(claimed),
            "operation_types": types,
            "clue": clue,
            "systems": _systems(claimed),
            "bounty_total": bounty_total,
            "kills": kills,
            "crimes": crimes,
            "end_reason": w.get("end_reason"),
        })

    def _claimed_by_squad(ts: str) -> bool:
        return any(_in_window(ts, s, e) for s, e in squad_windows)

    solo_log = [r for r in visits if not _claimed_by_squad(r["timestamp"])]
    for group in _group_solo_visits(solo_log, gap_minutes):
        start = group[0]["timestamp"]
        last_visit = group[-1]["timestamp"]
        # Padded past the last visit — the only way to catch kills after the
        # drop, since nothing marks "the run ended here" for solo play.
        end = _add_minutes(last_visit, gap_minutes)
        bounty_total, kills, crimes = _attribute_combat(start, end, combat_log)
        types, clue = _identify([r for r in operations_log if _in_window(r["timestamp"], start, end)], kills, False)
        out.append({
            "mode": "solo",
            "start": start,
            "end": end,
            "duration_minutes": _minutes_between(start, end),
            "visit_span_minutes": _minutes_between(start, last_visit),
            "members": [],
            "sites": _site_names(group),
            "operation_types": types,
            "clue": clue,
            "systems": _systems(group),
            "bounty_total": bounty_total,
            "kills": kills,
            "crimes": crimes,
            "end_reason": None,
        })

    out.sort(key=lambda s: s["start"] or "", reverse=True)
    return out


def summary(operations_log: list[dict], wing_sessions: list[dict],
            combat_log: list[dict], statistics: dict | None,
            gap_minutes: float = DEFAULT_GAP_MINUTES,
            min_duration_minutes: float = DEFAULT_MIN_DURATION_MINUTES,
            runs: list[dict] | None = None) -> dict:
    sess = sessions(operations_log, wing_sessions, combat_log, gap_minutes, min_duration_minutes, runs)
    rewards = [s["reward"] for s in sess if s.get("reward")]
    return {
        "sessions": sess,
        "session_count": len(sess),
        "solo_sessions": sum(1 for s in sess if s["mode"] == "solo"),
        "squad_sessions": sum(1 for s in sess if s["mode"] == "squad"),
        "bounty_total": sum(s["bounty_total"] for s in sess),
        "kills": sum(s["kills"] for s in sess),
        "payout_total": sum(r["credits"] or 0 for r in rewards),
        "merits_total": sum(r["merits"] or 0 for r in rewards),
        "paid_sessions": sum(1 for r in rewards if r["paid"]),
        "unpaid_sessions": sum(1 for r in rewards if r["paid"] is False),
        "merccoins": merccoins_summary(statistics),
    }
