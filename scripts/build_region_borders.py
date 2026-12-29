#!/usr/bin/env python3
"""Turn the region map into outlines the Galaxy Map can draw.

Dev-time only: the app reads the JSON this writes (static/regions.json). The source is
klightspeed's MIT-licensed EliteDangerousRegionMap in vendor/regionmap, a grid of cells
about 49 LY wide. Borders are thinned to TOLERANCE, so neighbours still share one line.

    python scripts/build_region_borders.py
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "vendor" / "regionmap"))
from RegionMap import regionmap, regions, x0, z0  # noqa: E402

CELL = 4096 / 83
TOLERANCE = 1.6     # cells
OUT = ROOT / "static" / "regions.json"


def edges(rows):
    """Unit edges between cells of different regions, as {corner: {next corner: (a, b)}}."""
    links = defaultdict(dict)

    def link(p, q, pair):
        links[p][q] = links[q][p] = tuple(sorted(pair))
    width = max(len(r) for r in rows) + 1
    rows = [[0] * (width + 1)] + [[0] + r + [0] * (width - len(r)) for r in rows] + [[0] * (width + 1)]
    for z, row in enumerate(rows):
        for x in range(1, len(row)):
            if row[x] != row[x - 1]:
                link((x, z), (x, z + 1), (row[x], row[x - 1]))
        if z:
            above = rows[z - 1]
            if row != above:
                for x, v in enumerate(row):
                    if v != above[x]:
                        link((x, z), (x + 1, z), (v, above[x]))
    return links


def thin(line):
    """Douglas-Peucker."""
    if len(line) < 3:
        return line
    keep, stack = {0, len(line) - 1}, [(0, len(line) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, az), (bx, bz) = line[a], line[b]
        dx, dz = bx - ax, bz - az
        size = (dx * dx + dz * dz) ** 0.5
        far, at = TOLERANCE, None
        for i in range(a + 1, b):
            px, pz = line[i][0] - ax, line[i][1] - az
            d = abs(px * dz - pz * dx) / size if size else (px * px + pz * pz) ** 0.5
            if d > far:
                far, at = d, i
        if at:
            keep.add(at)
            stack += [(a, at), (at, b)]
    return [line[i] for i in sorted(keep)]


def chains(links):
    """Borders cut where three or more meet: [(pair, corners)]."""
    out, used = [], set()

    def follow(p, q):
        line, pair = [p, q], links[p][q]
        used.add(frozenset((p, q)))
        while len(links[q]) == 2 and q != line[0]:
            n = next(c for c in links[q] if c != p)
            if frozenset((q, n)) in used:
                break
            used.add(frozenset((q, n)))
            line.append(n)
            p, q = q, n
        out.append((pair, line))
    for want in (True, False):       # from the meeting points first; what's left are closed rings
        for p in list(links):
            if want and len(links[p]) == 2:
                continue
            for q in list(links[p]):
                if frozenset((p, q)) not in used:
                    follow(p, q)
    return out


def rings(parts):
    """Join one region's borders, end to end, into closed rings of signed border numbers."""
    left, out = dict(parts), []
    while left:
        i, (a, b) = left.popitem()
        ring, first, at = [i + 1], a, b
        while at != first:
            j, (p, q) = next((j, e) for j, e in left.items() if at in e)
            del left[j]
            ring.append(j + 1 if p == at else -(j + 1))
            at = q if p == at else p
        out.append(ring)
    return out


def main() -> int:
    rows = [[v for n, v in row for _ in range(n)] for row in regionmap]
    found = chains(edges(rows))
    # Corner (x, z) is one cell along because edges() puts an empty cell round the map.
    def ly(c, start):
        return round((c - 1) * CELL + start)
    borders = [[n for x, z in thin(line) for n in (ly(x, x0), ly(z, z0))] for _, line in found]
    ends = defaultdict(dict)
    for i, (pair, line) in enumerate(found):
        for r in pair:
            ends[r][i] = (line[0], line[-1])
    middle = defaultdict(lambda: [0, 0, 0])
    for z, row in enumerate(rows):
        for x, v in enumerate(row):
            if v:
                m = middle[v]
                m[0] += x
                m[1] += z
                m[2] += 1
    out = []
    for r in range(1, len(regions)):
        sx, sz, n = middle[r]
        # The middle of a curved region can lie outside it: take its nearest own cell.
        cx, cz = sx / n, sz / n
        x, z = min(((x, z) for z in range(0, len(rows), 8) for x in range(0, len(rows[z]), 8) if rows[z][x] == r),
                   key=lambda c: (c[0] - cx) ** 2 + (c[1] - cz) ** 2)
        out.append({"name": regions[r], "at": [ly(x + 1, x0), ly(z + 1, z0)], "size": round((n ** 0.5) * CELL), "rings": rings(ends[r])})
    OUT.write_text(json.dumps({"borders": borders, "regions": out}, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{len(out)} regions, {len(borders)} borders, {sum(map(len, borders)) // 2} points, {OUT.stat().st_size / 1000:.0f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
