"""deposit_layout.py — how many rigs a traced deposit holds, and where.

Rigs closer together than SPACING_M are said to share ore, so this looks for the
largest set of spots inside the outline that are all at least that far apart, up
to the six rigs the Rhino carries. Spots may sit on the edge. Candidates are a
grid plus points along the outline, searched exhaustively within a time limit,
so the count is the best on that grid rather than a mathematical proof.

Of the sets with that many rigs, the one with the most room to spare is kept:
`margin_m` is how much further apart they could all be before one has to go.
"""
from __future__ import annotations

import itertools
import math
import time

# Community-measured, not checked against our own runs.
SPACING_M = 80.0
MAX_RIGS = 6
TIME_LIMIT_S = 2.0
# Tried in turn for the margin, as metres on top of SPACING_M.
_EXTRA = (2, 4, 6, 8, 10, 15, 20, 30, 40, 60)
_CANDIDATES = 380


def _inside(x: float, y: float, ring: list) -> bool:
    hit, (x2, y2) = False, ring[-1]
    for x1, y1 in ring:
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
        x2, y2 = x1, y1
    return hit


def _candidates(outline: list, holes: list) -> list[tuple[float, float]]:
    xs, ys = [p[0] for p in outline], [p[1] for p in outline]
    area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(outline, outline[1:] + outline[:1]))) / 2
    step = max(2.0, math.sqrt(area / _CANDIDATES))
    out = []
    for i in range(int((max(xs) - min(xs)) / step) + 1):
        for j in range(int((max(ys) - min(ys)) / step) + 1):
            x, y = min(xs) + (i + 0.5) * step, min(ys) + (j + 0.5) * step
            if _inside(x, y, outline) and not any(_inside(x, y, h) for h in holes):
                out.append((x, y))
    # Along the edge at the same pitch: the widest sets nearly always use it.
    left = 0.0
    for a, b in zip(outline, outline[1:] + outline[:1]):
        length = math.dist(a, b)
        while left < length:
            t = left / length
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            left += step
        left -= length
    return out


def _find(points: list, spacing: float, want: int, deadline: float) -> tuple[list[int], bool]:
    """The largest set all `spacing` apart, stopping at `want`. False when time
    ran out before the answer was certain."""
    n = len(points)
    far = [0] * n
    for i in range(n):
        xi, yi = points[i]
        for j in range(i + 1, n):
            if (points[j][0] - xi) ** 2 + (points[j][1] - yi) ** 2 >= spacing * spacing:
                far[i] |= 1 << j
                far[j] |= 1 << i
    best: list[int] = []
    certain = True

    def grow(chosen: list[int], left: int) -> bool:
        nonlocal best, certain
        if len(chosen) > len(best):
            best = chosen
        if len(best) >= want:
            return True
        # Split what's left into groups that are all too close to each other.
        # Each can give one rig at most, which rules out most branches.
        order, groups, rest = [], 0, left
        while rest:
            groups += 1
            pool = rest
            while pool:
                v = (pool & -pool).bit_length() - 1
                order.append((v, groups))
                rest &= ~(1 << v)
                pool &= ~(1 << v) & ~far[v]
        for v, bound in reversed(order):
            if len(chosen) + bound <= len(best):
                return False
            if time.monotonic() > deadline:
                certain = False
                return True
            if grow(chosen + [v], left & far[v]):
                return True
            left &= ~(1 << v)
        return False

    grow([], (1 << n) - 1)
    return best, certain


def _shortest_drive(spots: list) -> list:
    if len(spots) < 3:
        return spots
    return list(min(itertools.permutations(spots),
                    key=lambda p: sum(math.dist(a, b) for a, b in zip(p, p[1:]))))


def plan(outline: list, holes: list = (), limit_s: float = TIME_LIMIT_S) -> dict:
    """{spots [[east, north]], spacing_m, margin_m, certain}: spots in driving
    order, in the outline's own metres."""
    outline = [tuple(p) for p in outline]
    points = _candidates(outline, [[tuple(p) for p in h] for h in holes])
    deadline = time.monotonic() + limit_s
    chosen, certain = _find(points, SPACING_M, MAX_RIGS, deadline)
    margin = 0
    if len(chosen) > 1:
        for extra in _EXTRA:
            wider, _ = _find(points, SPACING_M + extra, len(chosen), deadline)
            if len(wider) < len(chosen):
                break
            chosen, margin = wider, extra
        spots = _shortest_drive([points[i] for i in chosen])
    else:
        # One rig: as central as the shape allows.
        cx, cy = (sum(p[k] for p in points) / len(points) for k in (0, 1))
        spots = [min(points, key=lambda p: math.dist(p, (cx, cy)))]
    return {"spots": [[round(e, 1), round(n, 1)] for e, n in spots], "spacing_m": SPACING_M,
            "margin_m": margin if len(spots) > 1 else None, "certain": certain}
