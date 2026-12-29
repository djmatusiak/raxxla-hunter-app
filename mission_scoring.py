"""mission_scoring.py — derived stats over a parsed mission_events log.

Pure functions over already-structured records, not raw journal dicts —
testable independently of parsing, same split as mining_scoring.py/
combat_scoring.py.
"""
from __future__ import annotations

from collections import defaultdict


def outcomes_by_mission(log: list[dict]) -> dict[int, str]:
    """MissionID -> final outcome ('completed'/'failed'/'abandoned'/
    'in_progress'). A mission with only an 'accepted' record and no later
    kind is genuinely still open (or its outcome fell outside your journal
    history) — reported as such, never guessed."""
    outcome: dict[int, str] = {}
    for r in log:
        mid = r.get("mission_id")
        if mid is None:
            continue
        kind = r["kind"]
        if kind == "accepted":
            outcome.setdefault(mid, "in_progress")
        elif kind in ("completed", "failed", "abandoned"):
            outcome[mid] = kind
    return outcome


def completion_summary(log: list[dict]) -> dict:
    outcomes = outcomes_by_mission(log)
    counts = {"completed": 0, "failed": 0, "abandoned": 0, "in_progress": 0}
    for o in outcomes.values():
        counts[o] += 1
    resolved = counts["completed"] + counts["failed"] + counts["abandoned"]
    total_reward = sum(r.get("reward") or 0 for r in log if r.get("kind") == "completed")
    return {
        "accepted": len(outcomes),
        "completed": counts["completed"],
        "failed": counts["failed"],
        "abandoned": counts["abandoned"],
        "in_progress": counts["in_progress"],
        "completion_rate": (counts["completed"] / resolved) if resolved else None,
        "total_reward": total_reward,
    }


def by_category(log: list[dict]) -> dict[str, dict]:
    """Accepted count + completed reward, grouped by the heuristic category
    (see mission_events.category) — combat vs. courier vs. passenger, etc."""
    accepted: dict[str, int] = defaultdict(int)
    reward: dict[str, int] = defaultdict(int)
    for r in log:
        cat = r.get("category") or "other"
        if r.get("kind") == "accepted":
            accepted[cat] += 1
        elif r.get("kind") == "completed":
            reward[cat] += r.get("reward") or 0
    cats = set(accepted) | set(reward)
    return {c: {"accepted": accepted.get(c, 0), "total_reward": reward.get(c, 0)} for c in cats}


def by_system(log: list[dict]) -> dict[str, int]:
    """Where missions were accepted, by system — the location this app can
    actually attribute (turn-in/destination systems are separately visible
    per-row; this is specifically the accept location)."""
    counts: dict[str, int] = defaultdict(int)
    for r in log:
        if r.get("kind") == "accepted" and r.get("system"):
            counts[r["system"]] += 1
    return dict(counts)


def cards(log: list[dict]) -> list[dict]:
    """One card per MissionID: the 'accepted' record's details merged with
    whatever resolved it (completed/failed/abandoned), when both exist.
    Sorted by resolution time (falling back to accept time for missions
    still in progress), most recent first.

    A mission whose 'accepted' fell outside your retained journal history
    (only a resolution was captured) still gets a card, built from whatever
    the resolving event alone carries — never dropped."""
    accepted_by_id: dict = {}
    resolved_by_id: dict = {}
    for r in log:
        mid = r.get("mission_id")
        if mid is None:
            continue
        if r["kind"] == "accepted":
            accepted_by_id[mid] = r
        elif r["kind"] in ("completed", "failed", "abandoned"):
            resolved_by_id[mid] = r  # normally exactly one resolution ever fires

    out = []
    for mid in set(accepted_by_id) | set(resolved_by_id):
        acc = accepted_by_id.get(mid) or {}
        res = resolved_by_id.get(mid)
        base = acc or res or {}
        out.append({
            "mission_id": mid,
            "name": base.get("name"),
            "category": base.get("category"),
            "faction": acc.get("faction") or (res or {}).get("faction"),
            "system": acc.get("system"),
            "destination_system": acc.get("destination_system"),
            "destination_station": acc.get("destination_station"),
            "accepted_at": acc.get("timestamp"),
            "resolved_at": (res or {}).get("timestamp"),
            "outcome": res["kind"] if res else "in_progress",
            "reward_expected": acc.get("reward"),
            "reward_actual": res.get("reward") if res and res["kind"] == "completed" else None,
            "fine": res.get("fine") if res else None,
            "wing": acc.get("wing"),
            "target": acc.get("target"),
            "target_faction": acc.get("target_faction"),
            "kill_count": acc.get("kill_count"),
            "commodity": acc.get("commodity"),
            "count": acc.get("count"),
        })

    out.sort(key=lambda c: c["resolved_at"] or c["accepted_at"] or "", reverse=True)
    return out


def summary(log: list[dict]) -> dict:
    return {
        "completion": completion_summary(log),
        "by_category": by_category(log),
        "by_system": by_system(log),
    }


# --- the Missions board: what's open now, and everything that's finished ----

def _place(system, station=None, settlement=None) -> dict:
    return {"system": system or None, "station": station or None, "settlement": settlement or None}


def board(log: list[dict], now: str, hold: dict | None = None, where: dict | None = None) -> dict:
    """The Missions tab in one pass.

    `active`: missions still on your panel, soonest to expire first. A
    mission is open when it has no Completed/Failed/Abandoned event and either
    the newest login snapshot (the `Missions` event) lists it or you took it
    after that login. Each says where to go next: its destination, or after a
    MissionRedirected (objective done) where to hand it in.

    `history`: everything finished, newest first, with what it paid. A
    mission taken before the newest login that the snapshot no longer lists,
    and that never got an event, ran out quietly: outcome "lapsed".

    `now` is an ISO UTC timestamp; expiry checks compare against it.

    `hold` (optional) is what you're carrying, for collect/delivery progress:
    {"ship": {commodity_key: n}, "mission_cargo": {mission_id: n},
     "elsewhere": {commodity_key: [{"where", "count"}]}}. See cargo_progress().

    `where` (optional) is where you are, for passenger trips:
    {"system": current system, "locate": fn(system name) -> (x, y, z) or None}.
    See trip_progress()."""
    accepted, resolved, redirects, kills, depots = {}, {}, {}, {}, {}
    snapshot = None
    for r in log:
        kind, mid = r.get("kind"), r.get("mission_id")
        if kind == "snapshot":
            snapshot = r
        elif kind == "kills":
            kills[mid] = r
        elif kind == "depot":
            depots[mid] = r               # running totals: the newest wins
        elif mid is None:
            continue
        elif kind == "accepted":
            accepted[mid] = r
        elif kind in ("completed", "failed", "abandoned"):
            resolved[mid] = r
        elif kind == "redirected":
            redirects[mid] = r            # the latest redirect wins

    snap_ts = (snapshot or {}).get("timestamp") or ""
    snap_active = set((snapshot or {}).get("active") or [])
    snap_complete = set((snapshot or {}).get("complete") or [])
    snap_failed = set((snapshot or {}).get("failed") or [])

    active, history = [], []
    for mid in set(accepted) | set(resolved):
        acc = accepted.get(mid) or {}
        res = resolved.get(mid)
        red = redirects.get(mid)
        base = acc or res or {}
        card = {
            "mission_id": mid,
            "name": acc.get("name") or (res or {}).get("localised_name") or base.get("name"),
            "category": base.get("category") or "other",
            "faction": acc.get("faction") or (res or {}).get("faction"),
            "accepted_at": acc.get("timestamp"),
            "expiry": acc.get("expiry"),
            "from": _place(acc.get("system"), acc.get("station")),
            "destination": _place(acc.get("destination_system"), acc.get("destination_station"),
                                  acc.get("destination_settlement")),
            "reward": acc.get("reward"),
            "donation": acc.get("donation"),
            "influence": acc.get("influence"),
            "reputation": acc.get("reputation"),
            "wing": bool(acc.get("wing")),
            "commodity": acc.get("commodity"),
            "count": acc.get("count"),
            "kill_count": acc.get("kill_count"),
            "target": acc.get("target"),
            "target_type": acc.get("target_type"),
            "target_faction": acc.get("target_faction"),
            "passengers": acc.get("passenger_count"),
            "passenger_type": acc.get("passenger_type"),
            "passenger_vips": acc.get("passenger_vips"),
            "passenger_wanted": acc.get("passenger_wanted"),
        }
        if res:
            card.update({
                "outcome": res["kind"],
                "resolved_at": res.get("timestamp"),
                # Only a hand-in has a place; failures fire wherever you are
                # (often at login), so their location means nothing.
                "turned_in": _place(res.get("system"), res.get("station")) if res["kind"] == "completed" else None,
                "paid": res.get("reward") if res["kind"] == "completed" else None,
                "donated": res.get("donated"),
                "materials": res.get("materials") or [],
                "commodities": res.get("commodities") or [],
                "effects": res.get("effects") or [],
                "fine": res.get("fine"),
            })
            history.append(card)
            continue

        acc_ts = acc.get("timestamp") or ""
        if snapshot and acc_ts <= snap_ts and mid not in snap_active | snap_complete | snap_failed:
            # Gone from the panel at the newest login with no event: it ran out.
            card.update({"outcome": "lapsed", "resolved_at": acc.get("expiry") or snap_ts})
            history.append(card)
            continue
        if mid in snap_failed:
            card.update({"outcome": "failed", "resolved_at": snap_ts})
            history.append(card)
            continue

        ready = bool(red) or mid in snap_complete
        go = (_place(red.get("new_destination_system"), red.get("new_destination_station"),
                     red.get("new_destination_settlement")) if red else card["destination"])
        if not go["system"] and not go["station"] and not go["settlement"]:
            # No destination given (crash-site grabs, local jobs): the work is
            # in the system you took it in; once done you hand it in there.
            go = card["from"] if ready else _place(card["from"]["system"])
        card["local"] = not (card["destination"]["system"] or card["destination"]["station"]
                             or card["destination"]["settlement"])
        k = kills.get(mid)
        if k and card["kill_count"]:
            # mode: "kills" (counted per mission), "pool" (on foot: every
            # murder of the target faction since you took it), None (can't
            # be counted). approx: why a "kills" count may run short.
            # See mission_events._KillCounter.
            card["kills"] = {"counted": card["kill_count"] if ready else min(k["kills"], card["kill_count"]),
                             "raw": k["kills"], "need": card["kill_count"], "mode": k["mode"],
                             "last_kill": k["last_kill"],
                             "approx": "wing" if card["wing"] else "type" if "Military" in (acc.get("raw_name") or "") else None}
        card["_raw"] = acc.get("raw_name") or ""
        card["_key"] = acc.get("commodity_key")
        card["_depot"] = depots.get(mid)
        card.update({
            "outcome": "active",
            "ready": ready,
            "ready_at": (red or {}).get("timestamp"),
            "go": go,
            "expired": bool(acc.get("expiry") and acc["expiry"] <= now),
        })
        active.append(card)

    active.sort(key=lambda c: (c["expiry"] or "9999", c["accepted_at"] or ""))
    cargo_progress(active, hold)
    trip_progress(active, where)
    history.sort(key=lambda c: c.get("resolved_at") or c.get("accepted_at") or "", reverse=True)

    counts = {"completed": 0, "failed": 0, "abandoned": 0, "lapsed": 0}
    for c in history:
        counts[c["outcome"]] = counts.get(c["outcome"], 0) + 1
    finished = sum(counts.values())
    live = [c for c in active if not c["expired"]]
    kpis = {
        "active": len(active),
        "ready": sum(1 for c in active if c["ready"]),
        "expired": sum(1 for c in active if c["expired"]),
        "on_board": sum(c["reward"] or 0 for c in live),
        "next_expiry": min((c["expiry"] for c in live if c["expiry"]), default=None),
        "earned": sum(c.get("paid") or 0 for c in history),
        "donated": sum(c.get("donated") or 0 for c in history if c["outcome"] == "completed"),
        "success_rate": counts["completed"] / finished if finished else None,
        **counts,
    }

    cats: dict[str, dict] = {}
    for c in history:
        s = cats.setdefault(c["category"], {"category": c["category"], "completed": 0, "failed": 0,
                                            "abandoned": 0, "lapsed": 0, "earned": 0})
        s[c["outcome"]] += 1
        s["earned"] += c.get("paid") or 0
    factions: dict[str, dict] = {}
    for c in history:
        if not c.get("faction"):
            continue
        f = factions.setdefault(c["faction"], {"faction": c["faction"], "missions": 0, "completed": 0,
                                               "earned": 0, "systems": set(), "last": ""})
        f["missions"] += 1
        f["completed"] += c["outcome"] == "completed"
        f["earned"] += c.get("paid") or 0
        if c["from"]["system"]:
            f["systems"].add(c["from"]["system"])
        f["last"] = max(f["last"], c.get("resolved_at") or "")
    fac_rows = sorted(({**f, "systems": sorted(f["systems"])} for f in factions.values()),
                      key=lambda f: (-f["missions"], f["faction"]))
    return {
        "now": now,
        "snapshot_at": snap_ts or None,
        "massacre_stacks": massacre_stacks(active),
        "kpis": kpis,
        "active": active,
        "history": history,
        "by_category": sorted(cats.values(), key=lambda s: -sum(s[k] for k in counts)),
        "factions": fac_rows,
    }


def _cargo_mode(raw: str) -> str | None:
    if "OnFoot" in raw:
        return None                       # backpack items: the redirect says when
    if "Collect" in raw or "Mining" in raw:
        return "collect"                  # source it yourself, hand it in
    if "Delivery" in raw:
        return "delivery"                 # cargo given to you, take it there
    return None


def cargo_progress(active: list[dict], hold: dict | None) -> None:
    """Attach `cargo` to each open collect / delivery card (in place).

    delivered — handed in so far. Only wing jobs report part-deliveries
        (CargoDepot); a solo job goes in whole at hand-in, so it's 0 until then.
    aboard — what your ship holds toward it. A collect job counts your hold's
        loose cargo of that commodity, shared out soonest-expiry first when
        several jobs want the same thing (one tonne can only be handed in
        once). A delivery job counts the cargo tagged with its mission.
    elsewhere — the same commodity on your carriers (only when you're
        counting carrier stock in the Colonisation tab), not shared out.
    enough — delivered + aboard covers it: go hand it in.

    Cards leave with their private _raw/_key/_depot working fields removed."""
    hold = hold or {}
    ship = dict(hold.get("ship") or {})
    tagged = hold.get("mission_cargo") or {}
    elsewhere = hold.get("elsewhere") or {}
    known = hold.get("ship") is not None      # False: no cargo record to read
    for c in active:
        raw, key, depot = c.pop("_raw", ""), c.pop("_key", None), c.pop("_depot", None)
        mode = _cargo_mode(raw)
        need = c.get("count") or (depot or {}).get("total") or 0
        if not mode or not need:
            continue
        delivered = min((depot or {}).get("delivered") or 0, need)
        if c["ready"]:
            delivered = need
        left = need - delivered
        if mode == "collect":
            have = ship.get(key, 0) if key else 0
            aboard = min(have, left)
            if key:
                ship[key] = have - aboard
        else:
            aboard = min(tagged.get(c["mission_id"], tagged.get(str(c["mission_id"]), 0)), left)
        c["cargo"] = {
            "mode": mode,
            "need": need,
            "delivered": delivered,
            "collected": (depot or {}).get("collected"),
            "aboard": aboard,
            "elsewhere": elsewhere.get(key, []) if mode == "collect" and key else [],
            "enough": delivered + aboard >= need,
            "known": known,
            "last_hand_in": (depot or {}).get("timestamp"),
        }


def _ly(a, b) -> float | None:
    if not a or not b:
        return None
    return sum((float(p) - float(q)) ** 2 for p, q in zip(a, b)) ** 0.5


def trip_progress(active: list[dict], where: dict | None) -> None:
    """Attach `trip` to each open passenger card (in place).

    The journal has no passenger manifest for these (no `Passengers` event in
    any of the author's journals): passengers board when you accept and leave when you
    hand in. So progress is the trip: light years from the system you took it
    in to its destination, and how much of that you've covered from where you
    are now. A destination you've never been to has no known position, so
    only `here` / `from_start_ly` are given then."""
    where = where or {}
    here = where.get("system")
    locate = where.get("locate") or (lambda _n: None)
    for c in active:
        if c.get("category") != "passenger" and not c.get("passengers"):
            continue
        start, dest = c["from"]["system"], c["destination"]["system"]
        p_start, p_dest, p_here = locate(start), locate(dest), locate(here)
        total, left = _ly(p_start, p_dest), _ly(p_here, p_dest)
        arrived = bool(here and dest and here.lower() == dest.lower())
        covered = None
        if total is not None and left is not None:
            covered = max(0.0, min(total, total - left))
        if arrived:
            left, covered = 0.0, total
        c["trip"] = {
            "passengers": c.get("passengers"),
            "type": c.get("passenger_type"),
            "vips": bool(c.get("passenger_vips")),
            "wanted": bool(c.get("passenger_wanted")),
            "here": here,
            "arrived": arrived,
            "total_ly": round(total, 1) if total is not None else None,
            "left_ly": round(left, 1) if left is not None else None,
            "covered_ly": round(covered, 1) if covered is not None else None,
            "from_start_ly": round(_ly(p_start, p_here), 1) if _ly(p_start, p_here) is not None else None,
        }


def massacre_stacks(active: list[dict]) -> list[dict]:
    """Open massacres grouped by the faction you're killing. One kill counts
    for one mission per issuing faction, so the kills still needed to clear a
    stack is the largest issuer's remaining total, not the sum."""
    stacks: dict[str, dict] = {}
    for c in active:
        k = c.get("kills")
        if not k or c["ready"] or c["expired"]:
            continue
        s = stacks.setdefault(c["target_faction"] or "?", {"target_faction": c["target_faction"], "missions": 0,
                                                           "reward": 0, "by_issuer": {}, "untracked": 0,
                                                           "system": (c.get("go") or {}).get("system")})
        s["missions"] += 1
        s["reward"] += c.get("reward") or 0
        if k["mode"] != "kills":
            s["untracked"] += 1
            continue
        s["by_issuer"][c["faction"]] = s["by_issuer"].get(c["faction"], 0) + k["need"] - k["counted"]
    out = []
    for s in stacks.values():
        left = s.pop("by_issuer")
        s["kills_left"] = max(left.values(), default=0)
        s["issuers"] = len(left)
        out.append(s)
    return sorted(out, key=lambda s: -s["reward"])
