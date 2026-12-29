"""deposit_ore.py — which saved deposit each refined ton came from.

MiningRefined names a commodity and nothing else. While the app runs it logs
where the Rhino is (deposit_store.py's track), and the Rhino refines parked at a
rig, so the position logged just before each ton says which deposit it was.

A ton is credited to the nearest deposit on that body when the Rhino was inside
its outline or close to it, or close to a rig mark. A ton refined while the app
was closed, or too far from anything saved, is credited to nothing: it still
counts for the body and the session, just not here. Pure functions, no I/O.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from datetime import datetime

import deposit_layout
import deposit_shape
import surface_position

# The track has a point at least every minute while the app runs, so an older
# one means it wasn't running.
MAX_AGE_S = 75
# A point is stamped when it's logged, up to a poll after the move.
LATE_S = 2
# How far outside the outline, from a rig mark, or from the saved spot of a
# deposit with no outline, still counts as being at it.
NEAR_M, NEAR_SPOT_M = 25, 75
VISIT_GAP_S = 45 * 60


def _epoch(ts) -> float | None:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None


def _to_edge(p: tuple, ring: list) -> float:
    best = float("inf")
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        dx, dy = x2 - x1, y2 - y1
        size = dx * dx + dy * dy
        t = max(0.0, min(1.0, ((p[0] - x1) * dx + (p[1] - y1) * dy) / size)) if size else 0.0
        best = min(best, ((p[0] - x1 - t * dx) ** 2 + (p[1] - y1 - t * dy) ** 2) ** 0.5)
    return best


def _away(dep: dict, here: tuple) -> float | None:
    """How far outside this deposit you are: 0 inside it, None when not at it."""
    gaps = [d for m in dep["rigs"].values()
            if (d := surface_position.distance_m(surface_position.rig_spot(m, dep["radius"]), here,
                                                 dep["radius"])) <= NEAR_M]
    if dep["shape"]:
        ring = dep["shape"]["outline"]
        p = deposit_shape.to_local(*here, *dep["shape"]["anchor"], dep["radius"])
        gap = 0.0 if deposit_layout._inside(*p, ring) else _to_edge(p, ring)
        gaps += [gap] if gap <= NEAR_M else []
    else:
        gap = surface_position.distance_m((dep["lat"], dep["lon"]), here, dep["radius"])
        gaps += [gap] if gap <= NEAR_SPOT_M else []
    return min(gaps, default=None)


def assign(mining_log: list[dict], track: list[dict], deposits: list[dict]) -> dict[int, str]:
    """{index in mining_log: deposit uid} for every ton that can be credited."""
    on_body = defaultdict(list)
    for dep in deposits:
        on_body[dep["body"]].append(dep)
    points = defaultdict(list)
    for p in track:
        t = _epoch(p["at"])
        if t is not None and p["body"] in on_body:
            points[p["body"]].append((t, (p["lat"], p["lon"])))
    for body in points.values():
        body.sort()
    out, known = {}, {}
    for i, r in enumerate(mining_log):
        body = r.get("surface_body")
        if r.get("kind") != "refined" or not r.get("commodity") or body not in points:
            continue
        t = _epoch(r.get("timestamp"))
        if t is None:
            continue
        n = bisect_right(points[body], t + LATE_S, key=lambda p: p[0]) - 1
        if n < 0 or t - points[body][n][0] > MAX_AGE_S:
            continue
        # A load is a dozen tons from one parked spot, so remember the answer.
        if (body, n) not in known:
            here = points[body][n][1]
            at = [(gap, dep["uid"]) for dep in on_body[body] if (gap := _away(dep, here)) is not None]
            known[body, n] = min(at)[1] if at else None
        if known[body, n]:
            out[i] = known[body, n]
    return out


def visits(mining_log: list[dict], credited: dict[int, str]) -> dict[str, dict]:
    """{uid: {visits, last}}: separate trips, split where nothing was refined
    there for 45 minutes."""
    out: dict[str, dict] = {}
    for i in sorted(credited, key=lambda i: mining_log[i]["timestamp"]):
        ts = mining_log[i]["timestamp"]
        v = out.setdefault(credited[i], {"visits": 0, "last": None})
        if v["last"] is None or _epoch(ts) - _epoch(v["last"]) > VISIT_GAP_S:
            v["visits"] += 1
        v["last"] = ts
    return out
