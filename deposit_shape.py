"""deposit_shape.py — a deposit outline traced on a screenshot, put to scale.

The browser finds the purple and sends pixel positions; this turns them into
metres. Two rigs clicked on the picture, with known positions on the ground, fix
scale, rotation and place exactly:

    ground = a * pixel + b        (complex numbers, image y flipped)

Two points always fit, whatever the camera angle, so they can't reveal a shot
that wasn't straight down. A third known point can: where the first two say it
should be, against where it really is. That is a check rig, or the Rhino in an
F10 shot, whose logged position is its nose. Without either the scale is
"unchecked".

When that check fails and three rigs and the Rhino are all clicked, there is
enough to work out how far the camera leaned and undo it (`_straighten`).

Metres are east and north of rig 1 itself, not of where the Rhino stood.
"""
from __future__ import annotations

import cmath
import itertools
import math

import surface_position

MAX_POINTS = 5000
# Clicks closer than this make the scale mostly clicking error.
MIN_CLICK_PX = 20
# How far off the check rig may be: a few metres of parking and clicking, or
# this share of the rig 1 - rig 2 distance when that is longer.
CHECK_FLOOR_M, CHECK_SHARE = 3.0, 0.04
# Straightening: the steepest lean believed, and how near a rig the Rhino may
# stand before it says nothing the rig didn't.
MAX_LEAN_DEG, LEAN_APART_M = 30, 10
# How close every point must land afterwards, as a share of the tolerance and of
# the miss before. In trials with one rig marked 6 to 25 m wrong, 5 to 17% still
# passed as a lean; at a half it was up to 35%. Any stricter and real leans with
# clicks a pixel out start to fail.
LEAN_FIT = 0.25


class BadShape(ValueError):
    """Said to the user as is."""


def to_local(lat: float, lon: float, lat0: float, lon0: float, radius: float) -> tuple[float, float]:
    """(east, north) metres from an anchor. Flat-ground, fine over a deposit."""
    dlon = (lon - lon0 + 180) % 360 - 180
    return (math.radians(dlon) * radius * math.cos(math.radians((lat + lat0) / 2)),
            math.radians(lat - lat0) * radius)


def to_latlon(east: float, north: float, lat0: float, lon0: float, radius: float) -> tuple[float, float]:
    """The reverse of to_local."""
    lat = lat0 + math.degrees(north / radius)
    return lat, lon0 + math.degrees(east / (radius * math.cos(math.radians((lat + lat0) / 2))))


def _area(ring: list) -> float:
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))) / 2


def _ring(raw, what: str, limit: float = 1e5) -> list[tuple[float, float]]:
    if not isinstance(raw, list) or not 3 <= len(raw) <= MAX_POINTS:
        raise BadShape(f"The {what} needs 3 to {MAX_POINTS} points")
    return [_point(p, what, limit) for p in raw]


def _point(p, what: str, limit: float = 1e5) -> tuple[float, float]:
    if (not isinstance(p, (list, tuple)) or len(p) != 2
            or any(isinstance(v, bool) or not isinstance(v, (int, float))
                   or not math.isfinite(v) or abs(v) > limit for v in p)):
        raise BadShape(f"The {what} has a bad point")
    return float(p[0]), float(p[1])


def _upright(p, centre: tuple, focal: float, lean: tuple) -> complex:
    """Where a pixel would be had the camera pointed straight down."""
    x, y, z = p[0] - centre[0], p[1] - centre[1], focal
    a, b = lean
    x, z = x * math.cos(a) - z * math.sin(a), x * math.sin(a) + z * math.cos(a)
    y, z = y * math.cos(b) - z * math.sin(b), y * math.sin(b) + z * math.cos(b)
    # Level with the horizon or above it there is no ground to hit.
    return complex(x / z, -y / z) * focal if z > focal * 0.01 else complex(math.inf, math.inf)


def _level(pixels: list, ground: list, centre: tuple, focal: float, lean: tuple):
    """Best scale, turn and shift for this lean: (a, b, how far each point misses)."""
    z = [_upright(p, centre, focal, lean) for p in pixels]
    if not all(map(cmath.isfinite, z)):
        return None
    mz, mg = sum(z) / len(z), sum(ground) / len(ground)
    a = sum((g - mg) * (p - mz).conjugate() for p, g in zip(z, ground)) / sum(abs(p - mz) ** 2 for p in z)
    b = mg - a * mz
    return a, b, [abs(a * p + b - g) for p, g in zip(z, ground)]


def _straighten(pixels: list, ground: list, size: tuple, tolerance: float):
    """(fit, lean in degrees, worst miss) with the camera's lean taken out, or
    None when that isn't clearly what's wrong.

    `pixels` and `ground` are rigs 1 to 3, then the Rhino. Their eight numbers
    fix six unknowns, so only two are left to tell a lean from a bad mark, which is
    why LEAN_FIT is strict and why some bad marks still get through.
    The width of the camera's view isn't known, so 90 degrees is assumed. A
    different width changes the angle found far more than it changes the shape."""
    w = [complex(*g) for g in ground]
    one, two, three, rhino = w
    if (abs(((three - one) * (two - one).conjugate()).imag) < abs(two - one) ** 2 * surface_position.CHECK_MIN_RATIO
            or min(abs(rhino - r) for r in w[:3]) < LEAN_APART_M):
        return None
    centre, focal = (size[0] / 2, size[1] / 2), max(size) / 2

    def miss(lean):
        found = _level(pixels, w, centre, focal, lean)
        return sum(e * e for e in found[2]) if found else math.inf

    lean, least, step = (0.0, 0.0), miss((0.0, 0.0)), 0.05
    while step > 1e-5:
        tries = [(lean[0] + i * step, lean[1] + j * step) for i in (-1, 0, 1) for j in (-1, 0, 1) if i or j]
        value, near = min((miss(t), t) for t in tries)
        if value < least:
            lean, least = near, value
        else:
            step /= 2
    before = max(_level(pixels, w, centre, focal, (0.0, 0.0))[2])
    a, b, after = _level(pixels, w, centre, focal, lean)
    degrees = math.degrees(math.acos(math.cos(lean[0]) * math.cos(lean[1])))
    if degrees > MAX_LEAN_DEG or max(after) > min(tolerance, before) * LEAN_FIT:
        return None

    def fit(p):
        g = a * _upright(p, centre, focal, lean) + b
        if not cmath.isfinite(g):
            raise BadShape("Part of the outline is too close to the horizon to measure")
        return g.real, g.imag
    return fit, degrees, max(after)


def _check(known: dict, fit, two: tuple) -> dict:
    """`known` is {"rig" or "rhino": (clicked pixel, true metres)}. With both, a
    miss outranks a match and a match outranks one that proves little."""
    length = math.hypot(*two)
    tolerance = max(CHECK_FLOOR_M, length * CHECK_SHARE)
    results = []
    for by, (pixel, actual) in known.items():
        error = math.dist(fit(pixel), actual)
        off_line = abs(actual[0] * two[1] - actual[1] * two[0]) / length
        state = ("tilted" if error > tolerance
                 # In line with rigs 1 and 2, agreement proves little.
                 else "weak" if off_line < length * surface_position.CHECK_MIN_RATIO else "ok")
        results.append({"state": state, "by": by, "error_m": round(error, 1), "tolerance_m": round(tolerance, 1)})
    if not results:
        return {"state": "unchecked", "by": None, "error_m": None, "tolerance_m": None}
    return min(results, key=lambda r: (("tilted", "ok", "weak").index(r["state"]), -r["error_m"]))


def build(marks: dict[int, dict], radius: float, payload: dict, rhino: dict | None = None) -> dict:
    """The outline in metres. `marks` are the deposit's rigs; `payload` holds
    `points` {slot: [x, y]}, `outline`, `holes`, `clipped`, `shot`, and `rhino`
    [x, y] when its nose was clicked. `rhino` is then where the shot logged it.
    `size`, the picture's [width, height], is needed to straighten it."""
    if not isinstance(payload, dict) or not isinstance(payload.get("points"), dict):
        raise BadShape("Need the outline and the rigs you clicked")
    cal = surface_position.calibration(marks, radius)
    if not cal:
        raise BadShape("Mark rigs 1 and 2 on this deposit first")
    if cal["distance_m"] < 10:
        raise BadShape("Rigs 1 and 2 are marked almost on the same spot, so there's nothing to scale from")
    points = {}
    for slot in (1, 2, 3):
        raw = payload["points"].get(str(slot))
        if raw is not None:
            points[slot] = _point(raw, "rig click")
    nose = payload.get("rhino")
    if nose is not None:
        nose = _point(nose, "Rhino click")
        if not rhino:
            raise BadShape("Only an F10 shot taken from the Rhino says where it was, so its click can't be used here")
    if 1 not in points or 2 not in points:
        raise BadShape("Click rig 1 and rig 2 on the picture")
    if math.dist(points[1], points[2]) < MIN_CLICK_PX:
        raise BadShape("The two rig clicks are almost on the same spot")
    outline = _ring(payload.get("outline"), "outline")
    raw_holes = payload.get("holes") or []
    if not isinstance(raw_holes, list) or len(raw_holes) > 200:
        raise BadShape("The outline has too many holes")
    holes = [_ring(h, "outline") for h in raw_holes]
    if len(outline) + sum(map(len, holes)) > MAX_POINTS:
        raise BadShape("The outline has too many points")

    anchor = surface_position.rig_spot(marks[1], radius)
    rigs = {s: to_local(*surface_position.rig_spot(m, radius), *anchor, radius) for s, m in marks.items()}
    z = {s: complex(x, -y) for s, (x, y) in points.items()}
    a = (complex(*rigs[2]) - complex(*rigs[1])) / (z[2] - z[1])
    b = complex(*rigs[1]) - a * z[1]

    def fit(p):
        w = a * complex(p[0], -p[1]) + b
        return w.real, w.imag

    known = {}
    if 3 in points and 3 in rigs:
        known["rig"] = (points[3], rigs[3])
    if nose:
        known["rhino"] = (nose, to_local(rhino["lat"], rhino["lon"], *anchor, radius))
    check = {**_check(known, fit, rigs[2]), "lean_deg": None, "tried": False}
    size = _point(payload["size"], "picture size") if payload.get("size") is not None else (0, 0)
    if check["state"] == "tilted" and len(known) == 2 and min(size) >= MIN_CLICK_PX:
        pixels, ground = zip((points[1], rigs[1]), (points[2], rigs[2]), known["rig"], known["rhino"])
        level = _straighten(list(pixels), list(ground), size, check["tolerance_m"])
        check["tried"] = True
        if level:
            fit = level[0]
            check.update(state="ok", by="all", error_m=round(level[2], 1), lean_deg=round(level[1]))

    ring = [fit(p) for p in outline]
    gaps = [[fit(p) for p in h] for h in holes]
    # A long outline is thinned for this: the longest span needs no more.
    step = ring[::max(1, len(ring) // 400)]
    # Scale and direction in the middle of the picture; a leaning one has no single value.
    mid = (size[0] / 2, size[1] / 2)
    up = complex(*fit((mid[0], mid[1] - 1))) - complex(*fit(mid))
    tidy = lambda pts: [[round(e, 2), round(n, 2)] for e, n in pts]
    shot = payload.get("shot")
    return {
        "anchor": list(anchor), "outline": tidy(ring), "holes": [tidy(h) for h in gaps],
        "area_m2": round(max(0.0, _area(ring) - sum(map(_area, gaps)))),
        "longest_m": round(max(math.dist(p, q) for p in step for q in step), 1),
        "m_per_px": round(abs(up), 4),
        "up_bearing": round(math.degrees(math.atan2(up.real, up.imag))) % 360,
        "rigs_used": {str(s): [marks[s]["lat"], marks[s]["lon"]] for s in points if s in marks},
        "rigs_m": {str(s): [round(v, 2) for v in rigs[s]] for s in points if s in rigs},
        "check": check,
        "clipped": bool(payload.get("clipped")),
        "shot": shot[:40] if isinstance(shot, str) else None,
    }


def sort_clicks(marks: dict[int, dict], radius: float, points: dict, nose=None,
                rhino: dict | None = None) -> dict[str, list] | None:
    """The same rig clicks, matched to the marks they fit, or None to leave them.

    The rigs look alike from above and the picture is rarely north up, so clicks
    get swapped. They are only moved when the order given misses the check, and
    another fits at least three times better than it and twice as well as any
    other. `points` has been through build()."""
    slots = [s for s in (1, 2, 3) if points.get(str(s)) is not None and s in marks]
    lat0, lon0 = surface_position.rig_spot(marks[1], radius)
    true = {s: complex(*to_local(*surface_position.rig_spot(marks[s], radius), lat0, lon0, radius)) for s in slots}
    seen = complex(*to_local(rhino["lat"], rhino["lon"], lat0, lon0, radius)) if nose and rhino else None
    if len(slots) < 3 and seen is None:
        return None
    pixel = lambda p: complex(p[0], -p[1])

    def miss(order):
        z = {s: pixel(points[str(o)]) for s, o in zip(slots, order)}
        if abs(z[2] - z[1]) < MIN_CLICK_PX:
            return math.inf
        a = (true[2] - true[1]) / (z[2] - z[1])
        fit = lambda q: true[1] + a * (q - z[1])
        errors = [abs(fit(z[3]) - true[3])] if 3 in z else []
        if seen is not None:
            errors.append(abs(fit(pixel(nose)) - seen))
        return max(errors)

    given = miss(slots)
    ranked = sorted((miss(o), o) for o in itertools.permutations(slots))
    (best, order), second = ranked[0], ranked[1][0]
    tolerance = max(CHECK_FLOOR_M, abs(true[2] - true[1]) * CHECK_SHARE)
    if given <= tolerance or best * 3 > given or best * 2 > second:
        return None
    return {str(s): points[str(o)] for s, o in zip(slots, order)}


def stale(shape: dict, marks: dict[int, dict]) -> bool:
    """A rig this outline was scaled from has since been moved or cleared."""
    return any(int(s) not in marks or [marks[int(s)]["lat"], marks[int(s)]["lon"]] != list(at)
               for s, at in shape["rigs_used"].items())


def check_import(s) -> dict:
    """A shape from an export file, or BadShape."""
    try:
        num = lambda v, lo, hi: v if (not isinstance(v, bool) and isinstance(v, (int, float))
                                      and lo <= v <= hi) else _bad()
        check = s["check"]
        if check["state"] not in ("ok", "weak", "tilted", "unchecked") or set(s["rigs_used"]) - {"1", "2", "3"}:
            _bad()
        opt = lambda v: None if v is None else num(v, 0, 1e6)
        pos = lambda p: [num(p[0], -90, 90), num(p[1], -180, 180)]
        if len(s["holes"]) > 200:
            _bad()
        return {
            "anchor": pos(s["anchor"]), "outline": [list(p) for p in _ring(s["outline"], "outline")],
            "holes": [[list(p) for p in _ring(h, "outline")] for h in s["holes"]],
            "area_m2": num(s["area_m2"], 0, 1e10), "longest_m": num(s["longest_m"], 0, 1e6),
            "m_per_px": num(s["m_per_px"], 0, 1e4), "up_bearing": num(s["up_bearing"], 0, 360),
            "rigs_used": {k: pos(v) for k, v in s["rigs_used"].items()},
            "rigs_m": {k: list(_point(v, "outline")) for k, v in s["rigs_m"].items() if k in s["rigs_used"]},
            "check": {"state": check["state"], "by": check.get("by") if check.get("by") in ("rig", "rhino", "all") else None,
                      "lean_deg": opt(check.get("lean_deg")), "tried": check.get("tried") is True,
                      "error_m": opt(check["error_m"]),
                      "tolerance_m": opt(check["tolerance_m"])},
            "clipped": bool(s["clipped"]),
            "shot": s["shot"][:40] if isinstance(s["shot"], str) else None,
            **({"layout": _layout(s["layout"], num)} if s.get("layout") else {}),
        }
    except (KeyError, TypeError, IndexError, AttributeError) as e:
        raise BadShape("bad outline in the file") from e


def _layout(v, num) -> dict:
    if not 1 <= len(v["spots"]) <= 6:
        _bad()
    return {"spots": [list(_point(p, "outline")) for p in v["spots"]], "spacing_m": num(v["spacing_m"], 1, 1e4),
            "margin_m": None if v["margin_m"] is None else num(v["margin_m"], 0, 1e4), "certain": bool(v["certain"])}


def _bad():
    raise BadShape("bad outline in the file")
