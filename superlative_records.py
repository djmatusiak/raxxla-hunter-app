"""superlative_records.py — your personal bests, in EDAstro's own categories.

EDAstro publishes galaxy-wide "Records by Attribute" leaderboards: for each
measurable property of a system, star, planet or ring it gives the highest,
lowest, average and standard deviation across every body the community has
uploaded. This computes the same table over **only the bodies in your journals**,
so "my widest ring" can be quoted against "the galaxy's widest ring" without
converting anything by hand.

Three things this is careful about:

**Units.** EDAstro quotes each attribute in the unit commanders actually use —
solar radii, g, atmospheres, AU, days — while the journal stores SI (metres,
m/s², pascals, seconds) or, for tilts, radians. Every attribute therefore
carries its own conversion and label, and the pair is defined once, in the
registry below, so a value can't be displayed in one unit and compared in
another. That mismatch is not hypothetical: EDAstro's ring widths are in
**kilometres**, and read as light-seconds they make a 4.9-sigma ring look
ordinary.

**Scope.** A record is only as meaningful as its denominator, so every row
reports the `count` it was drawn from. "Highest surface pressure of 7,265
planets you've scanned" is a claim; "highest surface pressure" alone is not.

**Silence over guessing.** An attribute with no populated bodies yields no row
at all rather than a zero — the same rule the rest of the app follows. Age and
absolute magnitude exist only on stars, surface pressure only on planets with an
atmosphere, and rings only where there are rings.

Two entry points:

``records(systems)``     -> grouped attribute tables, highest/lowest/stats.
``to_discord(payload)``  -> a paste-ready block for chat.
"""
from __future__ import annotations

import math
import statistics

# --- unit constants -------------------------------------------------------
SOLAR_RADIUS_M = 6.957e8
SOLAR_MASS_KG = 1.98847e30
EARTH_RADIUS_M = 6.371e6
AU_M = 1.495978707e11
LS_M = 2.99792458e8
DAY_S = 86400.0
ATM_PA = 101325.0
G_MS2 = 9.80665

# Sagittarius A*, for the distance record EDAstro also publishes.
SGR_A_POS = (25.21875, -20.90625, 25899.96875)

TOP_N = 5


def _is_star(b: dict) -> bool:
    return bool(b.get("star_type"))


def is_belt(r: dict) -> bool:
    """Belt Cluster vs true ring.

    Both arrive in the same journal ``Rings`` array and a belt's ``RingClass``
    is an ordinary composition, so **only the name gives it away** (see
    parse_rings in parser.py, which makes the same point). This matters more
    than it looks: belts are far larger than rings, so leaving them in swamps
    every ring record — on one real save the "widest ring" was an 842,000,000 km
    belt cluster, and the actual widest ring was 174x smaller.
    """
    return "Belt" in (r.get("name") or "")


def _ring_rows(systems: dict, *, belts: bool = False, ring_class: str | None = None):
    """Rings (or belts) you've scanned, optionally filtered to one class.

    EDAstro leaderboards each ring composition separately — its Rocky Ring page
    is a different record from its Icy Ring page — so the class filter is what
    makes a personal best directly quotable against the published one.
    """
    for sysname, rec in systems.items():
        for b in (rec.get("bodies") or {}).values():
            for r in b.get("rings") or []:
                if r.get("inner_rad") is None or r.get("outer_rad") is None:
                    continue
                if is_belt(r) is not belts:
                    continue
                if ring_class is not None and r.get("class") != ring_class:
                    continue
                yield sysname, b, r


# The game's own labels, misspelling included ("Metalic" is what it emits).
RING_CLASSES = ("Rocky", "Icy", "Metal Rich", "Metalic")


def _ring_area_m2(r: dict) -> float | None:
    inner, outer = r.get("inner_rad"), r.get("outer_rad")
    if inner is None or outer is None:
        return None
    return math.pi * (outer ** 2 - inner ** 2)


def _ring_density(r: dict) -> float | None:
    """Mass per unit area (tonnes/km²) — EDAstro's ring 'Density'.

    Areal, not volumetric: a ring's thickness isn't reported, so mass over
    surface area is the only density the journal can support.
    """
    area = _ring_area_m2(r)
    mass = r.get("mass_mt")
    if not area or mass is None:
        return None
    return mass / (area / 1e6)          # MT per km²


# --- the registry ---------------------------------------------------------
#
# Each attribute: (key, label, unit, convert, source). `source` yields
# (value, body_label, system_name) triples. `convert` maps the journal's stored
# unit to the display unit named in `unit`; None means already correct.

def _bodies(systems, pick, want_star=None):
    for sysname, rec in systems.items():
        for b in (rec.get("bodies") or {}).values():
            if want_star is not None and _is_star(b) is not want_star:
                continue
            v = pick(b)
            if v is None:
                continue
            yield v, (b.get("name") or sysname), sysname


def _system_values(systems, pick):
    for sysname, rec in systems.items():
        v = pick(rec)
        if v is None:
            continue
        yield v, sysname, sysname


def _dist(pos, origin=(0.0, 0.0, 0.0)):
    if not pos or len(pos) != 3:
        return None
    return math.dist(pos, origin)


def _count_class(rec, *classes):
    n = 0
    for b in (rec.get("bodies") or {}).values():
        if b.get("planet_class") in classes:
            n += 1
    return n or None


def build_registry():
    """The attribute table, grouped the way EDAstro groups it.

    Built as a function rather than a module constant so the closures over
    `systems` stay explicit at call time and nothing is captured at import.
    """
    return [
        ("System attributes", [
            ("body_count", "Body count (honk)", "bodies", None,
             lambda s: _system_values(s, lambda r: r.get("body_count"))),
            ("bodies_scanned", "Bodies scanned by you", "bodies", None,
             lambda s: _system_values(s, lambda r: len(r.get("bodies") or {}) or None)),
            ("stars", "Stars in system", "stars", None,
             lambda s: _system_values(
                 s, lambda r: sum(1 for b in (r.get("bodies") or {}).values() if _is_star(b)) or None)),
            ("earthlikes", "Earth-like worlds in system", "worlds", None,
             lambda s: _system_values(s, lambda r: _count_class(r, "Earth-like world"))),
            ("waterworlds", "Water worlds in system", "worlds", None,
             lambda s: _system_values(s, lambda r: _count_class(r, "Water world"))),
            ("ammonia", "Ammonia worlds in system", "worlds", None,
             lambda s: _system_values(s, lambda r: _count_class(r, "Ammonia world"))),
            ("sol_distance", "Distance from Sol", "ly", None,
             lambda s: _system_values(s, lambda r: _dist(r.get("star_pos")))),
            ("sgra_distance", "Distance from Sgr A*", "ly", None,
             lambda s: _system_values(s, lambda r: _dist(r.get("star_pos"), SGR_A_POS))),
        ]),
        ("Planet attributes", [
            ("mass_em", "Earth masses", "EM", None,
             lambda s: _bodies(s, lambda b: b.get("mass_em"), want_star=False)),
            ("gravity", "Surface gravity", "g", lambda v: v / G_MS2,
             lambda s: _bodies(s, lambda b: b.get("gravity"), want_star=False)),
            ("surface_pressure", "Surface pressure", "atm", lambda v: v / ATM_PA,
             lambda s: _bodies(s, lambda b: b.get("surface_pressure") or None, want_star=False)),
            ("planet_radius", "Planet radius", "R⊕", lambda v: v / EARTH_RADIUS_M,
             lambda s: _bodies(s, lambda b: b.get("radius"), want_star=False)),
        ]),
        ("Star attributes", [
            ("solar_radius", "Solar radius", "R☉", lambda v: v / SOLAR_RADIUS_M,
             lambda s: _bodies(s, lambda b: b.get("radius"), want_star=True)),
            ("solar_mass", "Solar masses", "M☉", None,
             lambda s: _bodies(s, lambda b: b.get("mass_em"), want_star=True)),
            ("age", "Age", "MY", None,
             lambda s: _bodies(s, lambda b: b.get("age_my"), want_star=True)),
            ("absolute_magnitude", "Absolute magnitude", "mag", None,
             lambda s: _bodies(s, lambda b: b.get("absolute_magnitude"), want_star=True)),
        ]),
        ("Star / planet attributes", [
            ("temperature", "Surface temperature", "K", None,
             lambda s: _bodies(s, lambda b: b.get("temperature"))),
            ("distance_ls", "Distance from arrival", "ls", None,
             lambda s: _bodies(s, lambda b: b.get("distance_ls") or None)),
            ("orbital_period", "Orbital period", "days", lambda v: v / DAY_S,
             lambda s: _bodies(s, lambda b: b.get("orbital_period"))),
            ("semi_major", "Semi-major axis", "AU", lambda v: v / AU_M,
             lambda s: _bodies(s, lambda b: b.get("semi_major"))),
            ("eccentricity", "Orbital eccentricity", "", None,
             lambda s: _bodies(s, lambda b: b.get("eccentricity"))),
            ("orbital_inclination", "Orbital inclination", "°", None,
             lambda s: _bodies(s, lambda b: b.get("orbital_inclination"))),
            # The journal reports AxialTilt in radians; EDAstro quotes degrees.
            ("axial_tilt", "Axial tilt", "°", math.degrees,
             lambda s: _bodies(s, lambda b: b.get("axial_tilt"))),
            ("rotation_period", "Rotational period", "days", lambda v: v / DAY_S,
             lambda s: _bodies(s, lambda b: b.get("rotation_period"))),
        ]),
        ("Ring attributes", [
            ("ring_width", "Ring width", "km", lambda v: v / 1000.0,
             lambda s: ((r["width"], r["name"], sysname)
                        for sysname, b, r in _ring_rows(s) if r.get("width") is not None)),
            ("ring_outer", "Ring outer radius", "km", lambda v: v / 1000.0,
             lambda s: ((r["outer_rad"], r["name"], sysname) for sysname, b, r in _ring_rows(s))),
            ("ring_inner", "Ring inner radius", "km", lambda v: v / 1000.0,
             lambda s: ((r["inner_rad"], r["name"], sysname) for sysname, b, r in _ring_rows(s))),
            ("ring_mass", "Ring mass", "MT", None,
             lambda s: ((r["mass_mt"], r["name"], sysname)
                        for sysname, b, r in _ring_rows(s) if r.get("mass_mt") is not None)),
            ("ring_area", "Ring area", "km²", lambda v: v / 1e6,
             lambda s: ((a, r["name"], sysname) for sysname, b, r in _ring_rows(s)
                        if (a := _ring_area_m2(r)) is not None)),
            ("ring_density", "Ring density", "MT/km²", None,
             lambda s: ((dn, r["name"], sysname) for sysname, b, r in _ring_rows(s)
                        if (dn := _ring_density(r)) is not None)),
        ] + [
            # Per-composition width, because EDAstro's Rocky Ring page is a
            # different record from its Icy Ring page — this is the row you can
            # actually quote against the published one.
            (f"ring_width_{c.lower().replace(' ', '_')}", f"{c} ring width", "km",
             lambda v: v / 1000.0,
             (lambda cls: lambda s: ((r["width"], r["name"], sysname)
                                     for sysname, b, r in _ring_rows(s, ring_class=cls)
                                     if r.get("width") is not None))(c))
            for c in RING_CLASSES
        ]),
        ("Belt cluster attributes", [
            ("belt_width", "Belt width", "km", lambda v: v / 1000.0,
             lambda s: ((r["width"], r["name"], sysname)
                        for sysname, b, r in _ring_rows(s, belts=True)
                        if r.get("width") is not None)),
            ("belt_mass", "Belt mass", "MT", None,
             lambda s: ((r["mass_mt"], r["name"], sysname)
                        for sysname, b, r in _ring_rows(s, belts=True)
                        if r.get("mass_mt") is not None)),
            ("belt_outer", "Belt outer radius", "km", lambda v: v / 1000.0,
             lambda s: ((r["outer_rad"], r["name"], sysname)
                        for sysname, b, r in _ring_rows(s, belts=True))),
        ]),
    ]


def _stats(rows, convert):
    """rows -> {highest[], lowest[], count, average, stdev} in display units."""
    vals = []
    for raw, body, sysname in rows:
        try:
            v = convert(raw) if convert else float(raw)
        except (TypeError, ValueError, ZeroDivisionError):
            continue
        if v is None or not math.isfinite(v):
            continue
        vals.append({"value": float(v), "body": body, "system": sysname})
    if not vals:
        return None
    vals.sort(key=lambda e: -e["value"])
    numbers = [e["value"] for e in vals]
    return {
        "count": len(vals),
        "average": statistics.fmean(numbers),
        # A single sample has no spread; reporting 0 would imply one was measured.
        "stdev": statistics.pstdev(numbers) if len(numbers) > 1 else None,
        "highest": vals[:TOP_N],
        "lowest": list(reversed(vals[-TOP_N:])),
    }


def records(systems: dict) -> dict:
    """Your personal record table, grouped as EDAstro groups it.

    Attributes with nothing to measure are omitted entirely rather than emitted
    empty — a record over zero bodies is not a record.
    """
    groups = []
    total = 0
    for group_label, attrs in build_registry():
        rows = []
        for key, label, unit, convert, source in attrs:
            st = _stats(source(systems), convert)
            if st is None:
                continue
            rows.append({"key": key, "label": label, "unit": unit, **st})
            total += 1
        if rows:
            groups.append({"group": group_label, "attributes": rows})
    return {"groups": groups, "attribute_count": total}


# --- export ---------------------------------------------------------------

def _fmt(v: float) -> str:
    """Human-readable across 20 orders of magnitude (eccentricity to ring mass)."""
    a = abs(v)
    if a == 0:
        return "0"
    if a >= 1e12 or a < 1e-4:
        return f"{v:.4g}"
    if a >= 100:
        return f"{v:,.0f}"
    if a >= 1:
        return f"{v:,.2f}"
    return f"{v:.4f}".rstrip("0").rstrip(".")


DISCORD_LIMIT = 2000


def _attr_lines(attr: dict, top: int) -> list[str]:
    """One line per record: attribute, value, unit, body.

    Deliberately *not* the on-screen table. Lowest / average / sample size are
    context you want while reading your own records, and noise when quoting one
    in chat — dropping them also roughly halves the character count, which is the
    binding constraint on a 2,000-char message.
    """
    unit = attr["unit"]
    best = attr["highest"][0]
    lines = [f"{attr['label']:<26.26} {_fmt(best['value']):>15} {unit:<7.7} {best['body']}"]
    for e in attr["highest"][1:top]:
        lines.append(f"{'':<26} {_fmt(e['value']):>15} {unit:<7.7} {e['body']}")
    return lines


def to_discord(payload: dict, commander: str | None = None, top: int = 1,
               limit: int = DISCORD_LIMIT) -> list[str]:
    """A paste-ready record sheet for chat, split into postable messages.

    Two constraints drive the layout:

    * **Discord does not render markdown tables.** So the rows go inside a
      fenced code block with padded columns — the one layout that survives the
      paste with its alignment intact. Headings sit outside the fence so they
      still render bold.
    * **Discord caps a message at 2,000 characters**, and a full record sheet is
      several times that. So this returns a *list* of messages rather than one
      string, split on group boundaries where possible and mid-group when a
      single group is too big. Every chunk closes its own fence, so each one
      pastes standalone without breaking the formatting of the next.

    `top` is how many runners-up to show under each record; the default of 1
    (the record alone) is what fits.
    """
    who = f" — CMDR {commander}" if commander else ""
    header = (f"**Personal astrometric records{who}**\n"
              "_Measured from my own journals — bodies I've personally scanned._")

    # Build each group as one or more self-contained fenced blocks, then pack
    # blocks into messages. Splitting these two steps apart is what keeps a
    # group from being cut after a single row: a block is only ever divided when
    # the group genuinely cannot fit in one message on its own.
    def blocks_for(group) -> list[str]:
        rows: list[str] = []
        for attr in group["attributes"]:
            rows.extend(_attr_lines(attr, top))
        head, fence = f"**{group['group']}**", "```"
        overhead = len(head) + 2 * len(fence) + 4
        out, cur, cur_len = [], [], 0
        for row in rows:
            if cur and overhead + cur_len + len(row) + 1 > limit:
                out.append("\n".join([head, fence, *cur, fence]))
                cur, cur_len = [], 0
            cur.append(row)
            cur_len += len(row) + 1
        if cur:
            out.append("\n".join([head, fence, *cur, fence]))
        return out

    all_blocks = [b for g in (payload.get("groups") or []) for b in blocks_for(g)]

    messages: list[str] = []
    cur: list[str] = [header]
    cur_len = len(header)
    for block in all_blocks:
        if cur_len + len(block) + 1 > limit and cur:
            messages.append("\n".join(cur))
            cur, cur_len = [], 0
        cur.append(block)
        cur_len += len(block) + 1
    if cur:
        messages.append("\n".join(cur))
    return messages or [header]
