"""mining_bodies.py — every body you could take the Rhino to, and what came of it.

The Mining tab's Planetary > Bodies list. Pure functions over the parsed model
(no journal I/O, no network): bodies come from parser.py's system records,
results from mining_sessions.py's surface sessions, and Rhino deployments from
the mining log.

STATUS
    proven     you refined ore there. Tons and credits are for the whole body.
    surveyed   you deployed the Rhino there, or saved a deposit, and refined
               nothing. The journal never records what a location contained, so
               this may be a dud or a drive that was cut short.
    candidate  it has mining locations and you've done neither.

LEAD
    A community survey found monazite far more often on rocky bodies with
    metallic magma volcanism than on rocky bodies with none. Your own runs don't
    settle it, so it only orders candidates and never hides any:
        2  rocky body with metallic magma
        1  any other body with metallic magma
        0  everything else

Figures here are per body: MiningRefined carries no position and no location
number. deposit_ore.py credits deposits, from positions logged by the app.
"""
from __future__ import annotations

from collections import defaultdict

import mining_finder

ROCKY = "Rocky body"
G = 9.81


def lead(planet_class: str | None, volcanism: str | None) -> int:
    if "metallic magma" not in (volcanism or "").lower():
        return 0
    return 2 if (planet_class or "").lower() == ROCKY.lower() else 1


def _new_result() -> dict:
    return {"sessions": 0, "tons": 0, "minutes": 0, "sold_value": 0, "fuel_value": 0,
            "total_value": 0, "lost_tons": 0, "tons_by_commodity": defaultdict(int),
            "last": None}


def _results(sessions: list[dict]) -> dict[tuple, dict]:
    """Surface sessions that refined something, totalled per (system, body)."""
    out: dict[tuple, dict] = defaultdict(_new_result)
    for s in sessions:
        if not s.get("surface") or not s.get("tons"):
            continue
        r = out[(s.get("system"), s.get("body"))]
        r["sessions"] += 1
        r["minutes"] += s.get("duration_minutes") or 0
        for key in ("tons", "sold_value", "fuel_value", "total_value", "lost_tons"):
            r[key] += s.get(key) or 0
        for commodity, tons in (s.get("tons_by_commodity") or {}).items():
            r["tons_by_commodity"][commodity] += tons
        r["last"] = max(r["last"] or "", s.get("started_at") or "") or None
    return out


def _deployments(mining_log: list[dict]) -> dict[tuple, dict]:
    out: dict[tuple, dict] = defaultdict(lambda: {"count": 0, "last": None})
    for r in mining_log:
        if r.get("kind") != "srv_deployed" or not r.get("surface_body"):
            continue
        d = out[(r.get("system"), r["surface_body"])]
        d["count"] += 1
        d["last"] = max(d["last"] or "", r.get("timestamp") or "") or None
    return out


def _row(system, name, body, rec, result, deployed, origin_pos, saved=0) -> dict:
    status = "proven" if result else "surveyed" if deployed or saved else "candidate"
    pos = (rec or {}).get("star_pos")
    gravity = body.get("gravity")
    dates = [x["last"] for x in (result, deployed) if x and x["last"]]
    row = {
        "system": system,
        "body": name,
        "status": status,
        "lead": lead(body.get("planet_class"), body.get("volcanism")),
        "locations": body.get("mining_location_count") or 0,
        "planet_class": body.get("planet_class"),
        "volcanism": body.get("volcanism") or None,
        "gravity_g": round(gravity / G, 2) if gravity is not None else None,
        "distance_ls": body.get("distance_ls"),
        "distance_ly": (round(mining_finder.distance_ly(origin_pos, pos), 1)
                        if origin_pos and pos else None),
        "deployments": deployed["count"] if deployed else 0,
        "deposits": saved,
        "last_visit": max(dates) if dates else None,
    }
    if result:
        row["result"] = {**result, "tons_by_commodity": dict(result["tons_by_commodity"])}
    return row


def build(systems: dict, sessions: list[dict], mining_log: list[dict],
          origin_pos=None, saved: dict | None = None) -> dict:
    """`sessions` is mining_sessions.build()["sessions"]; `origin_pos` is where
    you are now, or None when unknown (distances are then None). `saved` counts
    your saved deposits per (system, body)."""
    saved = saved or {}
    results = _results(sessions)
    deployed = _deployments(mining_log)
    used = set(results) | set(deployed) | set(saved)

    rows, seen = [], set()
    for system, rec in systems.items():
        for body in (rec.get("bodies") or {}).values():
            key = (system, body.get("name"))
            if not body.get("mining_location_count") and key not in used:
                continue
            seen.add(key)
            rows.append(_row(system, key[1], body, rec, results.get(key),
                             deployed.get(key), origin_pos, saved.get(key, 0)))
    # Mined or driven on, but never scanned: keep it rather than lose the tons.
    for key in used - seen:
        rows.append(_row(key[0], key[1], {}, systems.get(key[0]), results.get(key),
                         deployed.get(key), origin_pos, saved.get(key, 0)))

    rows.sort(key=lambda r: (r["system"] or "", r["body"] or ""))
    counts = {s: sum(1 for r in rows if r["status"] == s)
              for s in ("candidate", "surveyed", "proven")}
    return {
        "bodies": rows,
        "summary": {
            "total": len(rows), **counts,
            "metallic_rocky": sum(1 for r in rows if r["lead"] == 2),
            "metallic_rocky_untried": sum(
                1 for r in rows if r["lead"] == 2 and r["status"] == "candidate"),
            "tons": sum(r["result"]["tons"] for r in rows if "result" in r),
            "total_value": sum(r["result"]["total_value"] for r in rows if "result" in r),
            "fuel_value": sum(r["result"]["fuel_value"] for r in rows if "result" in r),
        },
    }
