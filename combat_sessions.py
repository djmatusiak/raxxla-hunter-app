"""combat_sessions.py — turns the merged combat log into engagements: one
record per stretch of fighting at one place, the unit the Combat tab shows.

Pure functions over already-structured records (combat_events.py's log plus
the death records app.py merges in, and parser.py's voucher_log) — no journal
I/O, unit-testable with synthetic dicts.

WHAT A SESSION IS
------------------
Kills (Bounty, FactionKillBond, PVPKill) are the anchors. Consecutive kills in
the same system at the same place, no more than GAP_MIN apart, are one
session. "Place" is what parser.py attached to each kill: the settlement you
were at, else the last supercruise drop in this system (a RES, a nav beacon,
a conflict zone, an Operations site), else just "in space" / "on foot". A
change of place starts a new session even inside the gap: a RES and the nav
beacon next door are two different hunts.

Deaths and interdictions are not anchors. A death belongs to the session in
the same system it falls inside (or within GAP_MIN after the last kill);
an interdiction to the one it falls within GAP_MIN either side of, since
you're usually pulled out on the way in or out. What attaches nowhere is
returned separately: lone deaths become cards of their own, lone
interdictions are travel and go to the rail.

ON-FOOT CONFLICT ZONES
-----------------------
conflict_zones.py knows which bonds belong to which on-foot zone, how intense it
was and, when a cash-in can be pinned to it, what it really paid (several times
its logged bonds). Given those zones, each becomes its own session, typed by
intensity, starting at the dropship deploy and worth what was turned in.

OPERATIONS
-----------
operations_scoring.py knows when each Operations run started and ended and which
operation it was. Every bounty hunt or on-foot fight inside one belongs to it,
is typed by operation, and is placed at its site when the kill had no place of
its own. Without runs, only kills at an "$Operations_" site are recognised.

TIME
-----
The journal has no "left the site" event worth trusting, so a session ends at
its last logged event. It starts at the supercruise drop into the site when
the first kill came within GAP_MIN of that drop, else at the first kill. Rates
(Cr/h, kills/h) are only given for sessions of at least RATE_MIN_MIN minutes:
two kills a minute apart make a meaningless Cr/h.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import datetime

GAP_MIN = 30
RATE_MIN_MIN = 10

ANCHORS = {"bounty", "combat_bond", "pvp_kill"}

_CZ_PREFIX = "$Warzone_PointRace_"
_AX_PREFIX = "$Warzone_TG"
_OPS_PREFIX = "$Operations_"
FOOT_CZ = "On-foot Conflict Zone"


def _t(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None


def _secs(a: str | None, b: str | None) -> float | None:
    ta, tb = _t(a), _t(b)
    if ta is None or tb is None:
        return None
    return (tb - ta).total_seconds()


def _is_ax(r: dict) -> bool:
    site = (r.get("site") or "").lower()
    st = r.get("site_type") or ""
    return (st.startswith(_AX_PREFIX) or site.startswith("ax ") or "nonhuman" in site
            or "thargoid" in (r.get("victim_faction") or "").lower())


def is_foot(r: dict) -> bool:
    """On foot: a Bounty on a suit archetype, or any kill while you were out
    of the ship (parser.py's Disembark/Embark state) or at a settlement's
    ground zone. FactionKillBond carries no target, so the state is all a
    ground-CZ bond has when no settlement was approached (dropship, relog)."""
    if r.get("kind") == "bounty":
        return bool(r.get("on_foot"))
    return bool(r.get("on_foot_state") or (r.get("kind") == "combat_bond" and r.get("settlement")))


# Drop types whose localised name says nothing useful on its own.
SITE_LABEL = {"$USS_Type_MissionTarget;": "Mission target"}

# Places you roam between rather than sit in: hopping from one mission-target
# signal to the next in the same system is one hunt, not five.
ROAMING = {"Mission target", "In space"}


def _roams(place_type: str | None, site_type: str | None = None) -> bool:
    return place_type in ROAMING or (site_type or "").startswith("$USS")


# Place types too vague to rank: a rate for "somewhere in space" helps no one.
UNRANKED = {"In space", "On foot", "Named site"}


# Bigger interceptors first when listing what an AX fight was against.
_THARGOID_RANK = {"Hydra": 6, "Medusa": 5, "Basilisk": 4, "Orthrus": 3, "Cyclops": 2, "Scout": 1}


def faction_name(f: str | None) -> str | None:
    """Pilots' Federation pay-outs (AX bounties, some bonds) arrive as an
    un-localised "$faction_PilotsFederation;" on the kill and as an empty
    name on the cash-in."""
    if not f:
        return None
    if f.startswith("$faction_"):
        return {"PilotsFederation": "Pilots' Federation"}.get(f[9:].rstrip(";"), f[9:].rstrip(";"))
    return f


def kill_kind(r: dict) -> str:
    """Which kind of fighting one kill was: hunt (ship bounties), cz (space
    conflict zone), ax (Thargoids), ground (on foot / ground CZ) or ops
    (an "$Operations_" site: cargo depots, megaships, compromised beacons)."""
    st = r.get("site_type") or ""
    if r.get("kind") == "combat_bond":
        if _is_ax(r):
            return "ax"
        if is_foot(r):
            return "ground"
        if st.startswith(_OPS_PREFIX):
            return "ops"
        return "cz"
    if is_foot(r):
        return "ground"
    if st.startswith(_OPS_PREFIX):
        return "ops"
    return "hunt"


def place_of(r: dict) -> tuple[str, str]:
    """(place name, place type) for one kill. The type is what the rail
    ranks: every Hazardous RES is the same kind of place, wherever it is."""
    if r.get("settlement"):
        typ = FOOT_CZ if r.get("kind") == "combat_bond" else "Settlement on foot"
        return r["settlement"], typ
    if is_foot(r):
        return "On foot", "On foot"
    st = r.get("site_type") or ""
    site = SITE_LABEL.get(st) or r.get("site")
    if site:
        if st.startswith(_OPS_PREFIX) or st.startswith(_CZ_PREFIX) or st.startswith(_AX_PREFIX) \
                or st.startswith("$MULTIPLAYER_SCENARIO") or st.startswith("$USS"):
            return site, site
        # A named megaship, station or installation: the name is unique, so
        # the type is generic.
        return site, "Named site"
    return "In space", "In space"


def _new_session(r: dict, place: str, place_type: str) -> dict:
    return {"system": r.get("system"), "place": place, "place_type": place_type,
            "start": r.get("timestamp"), "end": r.get("timestamp"),
            "events": [], "site_since": r.get("site_since") if r.get("site") and not is_foot(r) else None}


def _attach(sessions: list[dict], r: dict, before_s: float, after_s: float) -> bool:
    ts = r.get("timestamp")
    best = None
    for s in sessions:
        if r.get("system") and s["system"] and r.get("system") != s["system"]:
            continue
        lo, hi = _secs(s["start"], ts), _secs(s["end"], ts)
        if lo is None or hi is None:
            continue
        if lo >= -before_s and hi <= after_s:
            best = s  # sessions are oldest first: the latest match wins
    if best is None:
        return False
    best["events"].append(r)
    return True


def _zone_finder(zones: list[dict] | None):
    """timestamp -> the on-foot zone it falls in, or None."""
    ground = sorted((z for z in zones or [] if z.get("ground") and z.get("start")), key=lambda z: z["start"])
    starts = [z["start"] for z in ground]

    def find(ts):
        i = bisect_right(starts, ts or "") - 1
        return ground[i] if i >= 0 and ts <= (ground[i].get("end") or ts) else None
    return find


def _run_finder(runs: list[dict] | None):
    """kill -> the Operations run it was part of, or None. Conflict zones and
    Thargoids are never an operation, even if you're still in its wing."""
    runs = sorted((r for r in runs or [] if r.get("start")), key=lambda r: r["start"])
    starts = [r["start"] for r in runs]

    def find(r):
        ts = r.get("timestamp") or ""
        i = bisect_right(starts, ts) - 1
        if i < 0 or ts > (runs[i].get("end") or ts) or r.get("kind") == "pvp_kill":
            return None
        if kill_kind(r) in ("cz", "ax") or place_of(r)[1] == FOOT_CZ:
            return None
        return runs[i]
    return find


def _run_site(run: dict) -> str | None:
    clue = run.get("clue")
    if clue:
        return clue["site"]
    return next((s for s in run.get("sites") or [] if s != "Frontline Runner"), None)


def _majority_type(kills: list[dict], s: dict) -> str:
    types = (s.get("run") or {}).get("operation_types") or []
    if len(types) == 1:
        return types[0]
    zone = s.get("zone")
    if zone:
        return f"{FOOT_CZ} [{zone['intensity']} Intensity]" if zone.get("intensity") else FOOT_CZ
    c = Counter(place_of(r)[1] for r in kills)
    return c.most_common(1)[0][0] if c else s["place_type"]


def _finish(s: dict) -> dict:
    ev = sorted(s["events"], key=lambda r: r.get("timestamp") or "")
    kills = [r for r in ev if r.get("kind") in ANCHORS]
    first = kills[0]["timestamp"] if kills else s["start"]
    start = first
    since = s.get("site_since")
    if since and since <= first:
        gap = _secs(since, first)
        if gap is not None and gap <= GAP_MIN * 60:
            start = since
    zone = s.get("zone")
    if zone and zone["start"] <= first:
        start = zone["start"]
    end = max((r.get("timestamp") or "" for r in ev), default=s["end"])
    dur = _secs(start, end) or 0
    kinds = Counter(kill_kind(r) for r in kills)
    bounty = sum(r.get("total_reward") or 0 for r in kills if r["kind"] == "bounty")
    bonds = sum(r.get("reward") or 0 for r in kills if r["kind"] == "combat_bond")
    logged = bonds
    # What the zone paid stands in for its logged bonds, if they're all here.
    turned_in = zone.get("turned_in") if zone and s["zone_kills"] == zone["kills"] else None
    extra = turned_in - zone["bond_total"] if turned_in is not None else 0
    bonds += extra
    paid: Counter = Counter()
    for r in kills:
        if r["kind"] == "bounty":
            for w in r.get("rewards") or []:
                if w.get("faction"):
                    paid[faction_name(w["faction"])] += w.get("reward") or 0
        elif r["kind"] == "combat_bond" and r.get("awarding_faction"):
            paid[faction_name(r["awarding_faction"])] += r.get("reward") or 0
    if extra and zone.get("side"):
        paid[faction_name(zone["side"])] += extra
    ships = Counter(r.get("ship") for r in kills if r.get("ship") and not is_foot(r))
    victims = Counter(r.get("victim_faction") for r in kills if r.get("victim_faction"))
    targets = Counter(r.get("target") for r in kills if r["kind"] == "bounty" and r.get("target"))
    thargoids = Counter(r.get("thargoid") for r in kills if r.get("thargoid"))
    sides = Counter(r.get("awarding_faction") for r in kills
                    if r["kind"] == "combat_bond" and r.get("awarding_faction"))
    total = bounty + bonds
    rated = dur >= RATE_MIN_MIN * 60
    place_type = _majority_type(kills, s)
    foot_cz = place_type.startswith(FOOT_CZ)
    run = s.get("run")
    kind = kinds.most_common(1)[0][0] if kinds else "death"
    if run and kind != "ground":
        kind = "ops"
    return {
        "id": f"{s['system'] or '?'}|{start}",
        "kind": kind,
        "operation": {"types": run["operation_types"], "start": run["start"]} if run else None,
        "kinds": dict(kinds),
        "system": s["system"],
        # A roaming hunt is named after where most of its kills were.
        "place": s["places"].most_common(1)[0][0] if s.get("places") else s["place"],
        "place_type": place_type,
        "foot_cz": foot_cz,
        "intensity": zone.get("intensity") if zone else None,
        "places": [{"place": p, "kills": n} for p, n in (s.get("places") or Counter()).most_common()],
        "start": start,
        "end": end,
        "duration_s": round(dur),
        "kills": len(kills),
        "ship_kills": sum(1 for r in kills if r["kind"] != "pvp_kill" and not is_foot(r)),
        "foot_kills": sum(1 for r in kills if is_foot(r)),
        "pvp_kills": sum(1 for r in kills if r["kind"] == "pvp_kill"),
        "bounty_cr": bounty,
        "bond_cr": bonds,
        "bond_logged_cr": logged,
        "turned_in_cr": turned_in,
        "total_cr": total,
        "cr_per_h": round(total / dur * 3600) if rated and dur else None,
        "kills_per_h": round(len(kills) / dur * 3600, 1) if rated and dur else None,
        "ship": ships.most_common(1)[0][0] if ships else None,
        "ships": dict(ships),
        "factions_paid": [{"faction": f, "cr": v} for f, v in paid.most_common()],
        "side": sides.most_common(1)[0][0] if sides else None,
        "enemy": victims.most_common(1)[0][0] if victims and (kinds.get("cz") or foot_cz) else None,
        "victim_factions": [{"faction": f, "kills": n} for f, n in victims.most_common(5)],
        "targets": [{"target": t, "kills": n} for t, n in targets.most_common(6)],
        # Biggest first: one Hydra outranks a swarm of scouts on the card.
        "thargoids": [{"type": t, "kills": n} for t, n in sorted(
            thargoids.items(), key=lambda kv: (-_THARGOID_RANK.get(kv[0], 0), -kv[1]))],
        "deaths": sum(1 for r in ev if r.get("kind") == "died"),
        "interdicted": sum(1 for r in ev if r.get("kind") == "interdicted"),
        "interdictions": sum(1 for r in ev if r.get("kind") == "interdiction"),
        "events": ev,
    }


def build_sessions(log: list[dict], gap_min: int = GAP_MIN, zones: list[dict] | None = None,
                   runs: list[dict] | None = None) -> dict:
    """log = the merged combat log (any order; crimes are ignored), zones =
    conflict_zones.py's zones, for the on-foot ones, runs =
    operations_scoring.py's sessions.
    Returns {"sessions": newest first, "lone_deaths", "lone_interdictions"}."""
    rows = sorted((r for r in log if r.get("kind") != "crime"), key=lambda r: r.get("timestamp") or "")
    gap = gap_min * 60
    sessions: list[dict] = []
    used_drops: set = set()
    cur = None
    zone_at = _zone_finder(zones)
    run_of = _run_finder(runs)
    for r in rows:
        if r.get("kind") not in ANCHORS:
            continue
        place, ptype = place_of(r)
        zone = zone_at(r.get("timestamp")) if r["kind"] == "combat_bond" else None
        if zone and zone.get("settlement"):
            place = zone["settlement"]
        run = run_of(r) if not zone else None
        if run and place in ("In space", "On foot"):
            place = _run_site(run) or place
        if cur is not None:
            d = _secs(cur["end"], r.get("timestamp"))
            same_place = place == cur["place"] or (_roams(ptype, r.get("site_type")) and cur["roams"])
            if zone and cur["zone"] and zone is not cur["zone"]:
                same_place = False  # refought the same settlement: two zones
            if run is not cur["run"]:
                same_place = False
            if d is not None and d <= gap and r.get("system") == cur["system"] and same_place:
                cur["zone"] = cur["zone"] or zone
                cur["zone_kills"] += zone is not None
                cur["places"][place] += 1
                cur["events"].append(r)
                cur["end"] = r.get("timestamp")
                continue
        cur = _new_session(r, place, ptype)
        cur["roams"] = _roams(ptype, r.get("site_type"))
        cur["places"] = Counter({place: 1})
        cur["zone"], cur["zone_kills"] = zone, int(zone is not None)
        cur["run"] = run
        if cur["site_since"] and cur["site_since"] in used_drops:
            cur["site_since"] = None  # that drop already opened an earlier session
        elif cur["site_since"]:
            used_drops.add(cur["site_since"])
        cur["events"].append(r)
        sessions.append(cur)

    lone_deaths, lone_interdictions = [], []
    for r in rows:
        k = r.get("kind")
        if k == "died":
            if not _attach(sessions, r, 0, gap):
                lone_deaths.append(r)
        elif k in ("interdicted", "interdiction"):
            if not _attach(sessions, r, gap, gap):
                lone_interdictions.append(r)

    out = [_finish(s) for s in sessions]
    for d in lone_deaths:
        out.append({
            "id": f"{d.get('system') or '?'}|{d.get('timestamp')}|death", "kind": "death", "kinds": {},
            "system": d.get("system"), "place": None, "place_type": None,
            "start": d.get("timestamp"), "end": d.get("timestamp"), "duration_s": 0,
            "kills": 0, "ship_kills": 0, "foot_kills": 0, "pvp_kills": 0,
            "bounty_cr": 0, "bond_cr": 0, "total_cr": 0, "cr_per_h": None, "kills_per_h": None,
            "ship": d.get("ship"), "ships": {}, "factions_paid": [], "side": None, "enemy": None,
            "victim_factions": [], "targets": [], "deaths": 1, "interdicted": 0, "interdictions": 0,
            "events": [d],
        })
    out.sort(key=lambda s: s["start"] or "", reverse=True)
    return {"sessions": out,
            "lone_interdictions": sorted(lone_interdictions, key=lambda r: r.get("timestamp") or "",
                                         reverse=True)}


def _ledger_key(f: str | None) -> str | None:
    """Unnamed and Pilots' Federation vouchers are one pile: the kill names
    "$faction_PilotsFederation;", the cash-in an empty string."""
    if not f or f.startswith("$faction_PilotsFederation"):
        return None
    return f


def bounty_ledger(log: list[dict], vouchers: list[dict]) -> dict:
    """Bounty vouchers earned vs cashed, as a running per-faction balance.

    +Rewards[] per Bounty, per paying faction; a RedeemVoucher of type bounty
    takes each faction it names back towards zero (never below: a Powerplay
    bonus, crew cut or a pre-journal voucher can make a cash-in exceed what
    the log shows as owed). Through an Interstellar Factors broker the Amount
    is after the cut, so it's grossed back up. A ship death loses every
    voucher carried; an on-foot death isn't taken to (ship vouchers survive
    it). An estimate, not a book: the journal never lists what you hold.
    Combat bonds aren't attempted: bond cash-ins also pay out for Operations
    and ground zones that log no per-kill bond, so redeemed bonds exceed the
    bonds the journal shows you earning."""
    ev = []
    for r in log:
        if r.get("kind") == "bounty":
            parts = [(_ledger_key(w.get("faction")), w.get("reward") or 0) for w in r.get("rewards") or []]
            if not parts and r.get("total_reward"):
                parts = [(None, r["total_reward"])]
            ev.append((r.get("timestamp") or "", 0, parts))
        elif r.get("kind") == "died" and not r.get("on_foot"):
            ev.append((r.get("timestamp") or "", 2, []))
    for v in vouchers or []:
        if (v.get("type") or "").lower() != "bounty":
            continue
        pct = v.get("broker_pct") or 0
        gross = (lambda a: round(a / (1 - pct / 100))) if 0 < pct < 100 else (lambda a: a)
        parts = [(_ledger_key(f.get("faction")), gross(f.get("amount") or 0)) for f in v.get("factions") or []]
        if not parts:
            parts = [(None, gross(v.get("amount") or 0))]
        ev.append((v.get("timestamp") or "", 1, parts))
    ev.sort(key=lambda e: (e[0], e[1]))
    held: Counter = Counter()
    cashed = lost = 0
    for _, kind, parts in ev:
        if kind == 0:
            for f, amt in parts:
                held[f] += amt
        elif kind == 1:
            for f, amt in parts:
                cashed += amt
                if f is None:  # no faction named: the unnamed pile first, then the rest
                    for k in sorted(held, key=lambda k: k is not None):
                        take = min(held[k], amt)
                        held[k] -= take
                        amt -= take
                else:
                    held[f] = max(0, held[f] - amt)
        else:
            lost += sum(held.values())
            held.clear()
    return {"cashed": cashed, "unclaimed": sum(v for v in held.values() if v > 0), "lost_at_death": lost}


def _rank(rows: list[dict]) -> list[dict]:
    for r in rows:
        unranked = r.get("place_type") in UNRANKED
        r["cr_per_h"] = round(r["rated_cr"] / r["rated_s"] * 3600) if r["rated_s"] and not unranked else None
        r["hours"] = round(r["seconds"] / 3600, 2)
        del r["rated_cr"], r["rated_s"]
    return sorted(rows, key=lambda r: (r["cr_per_h"] is not None, r["cr_per_h"] or 0, r["cr"]), reverse=True)


def aggregates(sessions: list[dict]) -> dict:
    """The rail: place types, factions and ships ranked by your own Cr/h.
    Only sessions long enough to carry a rate count towards a rate."""
    def blank(**kw):
        return {**kw, "sessions": 0, "kills": 0, "cr": 0, "seconds": 0, "rated_cr": 0, "rated_s": 0}

    places: dict = {}
    best_sys: dict = defaultdict(Counter)
    factions: dict = {}
    ships: dict = {}
    for s in sessions:
        if not s["kills"]:
            continue
        rated = s["cr_per_h"] is not None
        key = s["place_type"]
        p = places.setdefault(key, blank(place_type=key, kind=s["kind"]))
        p["sessions"] += 1
        p["kills"] += s["kills"]
        p["cr"] += s["total_cr"]
        p["seconds"] += s["duration_s"]
        if rated:
            p["rated_cr"] += s["total_cr"]
            p["rated_s"] += s["duration_s"]
            if s["system"]:
                best_sys[key][s["system"]] += s["total_cr"]
        for fp in s["factions_paid"]:
            f = factions.setdefault(fp["faction"], blank(faction=fp["faction"]))
            f["sessions"] += 1
            f["cr"] += fp["cr"]
            f["seconds"] += s["duration_s"]
            if rated:
                f["rated_cr"] += fp["cr"]
                f["rated_s"] += s["duration_s"]
        if s["ship"]:
            sh = ships.setdefault(s["ship"], blank(ship=s["ship"], deaths=0))
            sh["sessions"] += 1
            sh["kills"] += s["ship_kills"] + s["pvp_kills"]
            sh["cr"] += s["total_cr"]
            sh["seconds"] += s["duration_s"]
            if rated:
                sh["rated_cr"] += s["total_cr"]
                sh["rated_s"] += s["duration_s"]
    for s in sessions:
        for e in s["events"]:
            if e.get("kind") == "died" and e.get("ship") in ships:
                ships[e["ship"]]["deaths"] += 1
    for k, p in places.items():
        top = best_sys[k].most_common(1)
        p["best_system"] = top[0][0] if top else None
    # A faction's kills: its bonds and the bounties it paid on.
    return {
        "places": _rank(list(places.values())),
        "factions": sorted(_rank(list(factions.values())), key=lambda f: f["cr"], reverse=True),
        "ships": _rank(list(ships.values())),
    }


def kpis(sessions: list[dict], log: list[dict], ledger: dict) -> dict:
    rated = [s for s in sessions if s["cr_per_h"] is not None]
    rated_s = sum(s["duration_s"] for s in rated)
    bounty = sum(r.get("total_reward") or 0 for r in log if r.get("kind") == "bounty")
    bonds = sum(s["bond_cr"] for s in sessions)  # on-foot zones at what they paid
    deaths = sum(1 for r in log if r.get("kind") == "died")
    kills = [r for r in log if r.get("kind") in ANCHORS]
    return {
        "bounty_cr": bounty,
        "bond_cr": bonds,
        "cr_per_h": round(sum(s["total_cr"] for s in rated) / rated_s * 3600) if rated_s else None,
        "hours": round(sum(s["duration_s"] for s in sessions) / 3600, 1),
        "sessions": sum(1 for s in sessions if s["kills"]),
        "kills": len(kills),
        "ship_kills": sum(s["ship_kills"] for s in sessions),
        "foot_kills": sum(s["foot_kills"] for s in sessions),
        "pvp_kills": sum(1 for r in kills if r["kind"] == "pvp_kill"),
        "deaths": deaths,
        "kd": round(len(kills) / deaths, 1) if deaths else None,
        "interdicted": sum(1 for r in log if r.get("kind") == "interdicted"),
        "submitted": sum(1 for r in log if r.get("kind") == "interdicted" and r.get("submitted")),
        "interdictions": sum(1 for r in log if r.get("kind") == "interdiction"),
        "interdictions_won": sum(1 for r in log if r.get("kind") == "interdiction" and r.get("success")),
        **{f"bounty_{k}": v for k, v in ledger.items()},
    }


def summary(log: list[dict], vouchers: list[dict] | None = None, zones: list[dict] | None = None,
            runs: list[dict] | None = None) -> dict:
    log = [r for r in log if r.get("kind") != "crime"]
    built = build_sessions(log, zones=zones, runs=runs)
    sessions = built["sessions"]
    ledger = bounty_ledger(log, vouchers or [])
    return {
        "kpis": kpis(sessions, log, ledger),
        "sessions": sessions,
        "lone_interdictions": built["lone_interdictions"],
        **aggregates(sessions),
    }
