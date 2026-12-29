"""Route builder — order a set of systems into a flyable itinerary.

Distinct from [routes.py], which *reads* Spansh plotter exports. This *builds* a
route from our own systems (candidates, the recovered trail, or Canonn/GEC POI
systems) so the commander can actually fly them: pick a start, and we order the
waypoints by a greedy nearest-neighbour tour and report leg + cumulative
distance plus an estimated jump count.

Nearest-neighbour (not optimal TSP) is deliberate: for trip planning it's
within a few percent of optimal, runs instantly on hundreds of points, and
gives an intuitive "always fly to the closest unvisited target next" path.
Everything here is pure math on coordinates — no network.
"""
from __future__ import annotations

import heapq
import math

SOL = (0.0, 0.0, 0.0)


def _dist(a, b) -> float:
    return math.sqrt((a[0]-b[0])**2 + (a[1]-b[1])**2 + (a[2]-b[2])**2)


def nearest_neighbour(points: list[dict], start_pos=SOL) -> list[dict]:
    """Greedy nearest-neighbour tour over ``points`` (each needs ``star_pos``).

    Returns the points in visit order, each annotated with ``leg_ly`` (distance
    from the previous stop) and ``cumulative_ly``. Points without coordinates
    are dropped."""
    remaining = [p for p in points if p.get("star_pos")]
    ordered: list[dict] = []
    cur = list(start_pos)
    cumulative = 0.0
    while remaining:
        nxt_i = min(range(len(remaining)),
                    key=lambda i: _dist(cur, remaining[i]["star_pos"]))
        nxt = remaining.pop(nxt_i)
        leg = _dist(cur, nxt["star_pos"])
        cumulative += leg
        ordered.append({**nxt, "leg_ly": round(leg, 1),
                        "cumulative_ly": round(cumulative, 1)})
        cur = nxt["star_pos"]
    return ordered


def corridor_path(points: list[dict], start_name: str, target_name: str,
                  jump_cap: float = 2000.0) -> dict:
    """Point-to-point route from start to target through ``points`` only.

    Unlike a nearest-neighbour tour (visit everything), this finds the chain of
    the commander's *own* systems that gets from ``start_name`` to
    ``target_name`` — reconstructing the corridor he actually flew. It minimises
    the **longest single jump** (a min-bottleneck path), so the route hugs the
    densest part of his trail rather than making big leaps. ``jump_cap`` bounds
    which pairs are considered adjacent.

    Returns ``{waypoints[], stops, total_ly, max_jump_ly}`` with each waypoint
    carrying ``leg_ly`` + ``cumulative_ly``, or an ``error`` if unreachable.
    """
    node = {p["name"]: p for p in points if p.get("star_pos")}
    if start_name not in node:
        return {"error": f"start system '{start_name}' not in your systems"}
    if target_name not in node:
        return {"error": f"target system '{target_name}' not in your systems"}

    names = list(node)
    pos = [node[n]["star_pos"] for n in names]
    index = {n: i for i, n in enumerate(names)}
    si, ti = index[start_name], index[target_name]

    def neighbours(i):
        xi, yi, zi = pos[i]
        for j, (x, y, z) in enumerate(pos):
            if j == i:
                continue
            d = math.sqrt((x-xi)**2 + (y-yi)**2 + (z-zi)**2)
            if d <= jump_cap:
                yield j, d

    # Dijkstra minimising the maximum edge (bottleneck) from start to target.
    best = [math.inf] * len(names)
    prev = [-1] * len(names)
    best[si] = 0.0
    pq = [(0.0, si)]
    while pq:
        b, i = heapq.heappop(pq)
        if b > best[i]:
            continue
        if i == ti:
            break
        for j, d in neighbours(i):
            nb = max(b, d)
            if nb < best[j]:
                best[j] = nb
                prev[j] = i
                heapq.heappush(pq, (nb, j))
    if best[ti] == math.inf:
        return {"error": f"no path within {jump_cap:.0f} ly hops through your systems"}

    chain = []
    c = ti
    while c != -1:
        chain.append(c)
        c = prev[c]
    chain.reverse()

    waypoints = []
    cumulative = 0.0
    max_jump = 0.0
    for k, i in enumerate(chain):
        leg = 0.0 if k == 0 else math.dist(pos[chain[k-1]], pos[i])
        cumulative += leg
        max_jump = max(max_jump, leg)
        waypoints.append({**node[names[i]], "leg_ly": round(leg, 1),
                          "cumulative_ly": round(cumulative, 1)})
    return {
        "waypoints": waypoints,
        "stops": len(waypoints),
        "total_ly": round(cumulative, 1),
        "max_jump_ly": round(max_jump, 1),
    }


def plan_route(points: list[dict], start_pos=SOL, jump_range: float | None = None,
               max_stops: int | None = None) -> dict:
    """Build an itinerary: ordered waypoints, totals, and a jump estimate.

    ``jump_range`` (ly per jump) turns leg distances into approximate jump
    counts. ``max_stops`` caps the tour — useful when there are far more targets
    than one trip can cover; the nearest ones win because of the greedy order.
    """
    ordered = nearest_neighbour(points, start_pos)
    unroutable = len(points) - len(ordered)
    if max_stops is not None:
        ordered = ordered[:max_stops]
    total = ordered[-1]["cumulative_ly"] if ordered else 0.0
    jumps = None
    if jump_range and jump_range > 0:
        jumps = sum(math.ceil(wp["leg_ly"] / jump_range) for wp in ordered)
    return {
        "start_pos": list(start_pos),
        "waypoints": ordered,
        "stops": len(ordered),
        "total_ly": round(total, 1),
        "estimated_jumps": jumps,
        "jump_range": jump_range,
        "unroutable": unroutable,  # targets dropped for lacking coordinates
    }
