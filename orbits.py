"""orbits.py — bodies whose orbits behave oddly.

the author's hypothesis, and the reason this exists: *"Raxxla could be in a place that's
not a place — a planet with a huge orbit that takes it outside the system at
times."* Whether or not that pans out, it is a testable claim, and the parser
already stores everything needed (`semi_major`, `eccentricity`, `parents`), so
it costs nothing to look.

Feeds the **anomaly** channel, not the notable one. A wildly eccentric world is a
*Raxxla-relevant oddity*, not a sightseeing recommendation, and the three channels
are deliberately never blended (see system_channels).

What this deliberately does NOT flag
------------------------------------
The obvious first cut — "body whose apoapsis dwarfs its siblings" — finds only
**wide binary companion stars**. In a real 3,468-system save, 14 systems have a
body orbiting 100x further out than the next widest, and in *every one* that body
is a star; the count of far-flung **planets** is zero. One of the 14 is Proxima
Centauri, which really does orbit Alpha Centauri at roughly 13,000 AU. A distant
companion star is ordinary astronomy, not an anomaly — flagging it would repeat
the `shared_barycentre` mistake of dressing up a normal multi-star system as a
find. So stars are excluded and the ratio test is gone.

What it does flag
-----------------
Eccentricity, which measures the thing the hypothesis is actually about: how far a
body's orbit takes it out and back. At e=0.98 a world sits 121x further from its
parent at apoapsis than at periapsis — it genuinely leaves its neighbourhood and
returns.

Calibration against the same save (5,713 bodies carrying orbital geometry):

    median e   0.0013        e >= 0.5    20 planets
    p99        0.38          e >= 0.8     6 planets  <- ECCENTRIC
    p99.9      0.798         e >= 0.9     3 planets

EDAstro's galactic records put the average eccentricity for an ammonia world at
0.0372, so 0.8 is extreme against the galaxy and not merely against one commander's
log. `WANDERER` additionally requires the body to swing outside *every* sibling's
orbit — the literal "outside the system at times" case, which 6 bodies satisfy.

Sanity check, and the reason to trust the arithmetic: run over Sol, this finds
**Sedna** (e=0.854) and **Persephone** (e=0.600, apoapsis 558,886 Ls) — the real
outer-solar-system bodies Elite models. If a change to this file stops finding
those two, the change is wrong.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

# Light-second in metres — journal distances are metres, the UI speaks Ls.
LS = 299_792_458.0

# Extreme by any measure: p99.9 of a real save, and ~20x the galactic average
# EDAstro reports per body class.
ECCENTRIC = 0.8

# A body needs a real orbit to be called a wanderer, but the *defining* trait is
# swinging outside everything else rather than the eccentricity alone.
WANDERER_MIN_ECC = 0.5


@dataclass
class OddOrbit:
    body: str
    kind: str            # "wanderer" | "eccentric"
    detail: str
    eccentricity: float
    apoapsis_ls: float
    periapsis_ls: float
    swing: float         # apoapsis / periapsis
    weight: int


def _geometry(body: dict):
    """(apoapsis, periapsis) in metres, or None without a usable orbit."""
    sma = body.get("semi_major")
    if not sma or sma <= 0:
        return None
    ecc = body.get("eccentricity") or 0.0
    if ecc < 0 or ecc >= 1:          # parabolic/hyperbolic values are bad data
        return None
    return sma * (1 + ecc), sma * (1 - ecc)


def odd_orbits(rec: dict) -> List[OddOrbit]:
    """Every oddly-orbiting body in a parsed system record.

    Stars are skipped throughout: a wide or eccentric stellar companion is
    normal architecture (see the module docstring).
    """
    bodies = list((rec.get("bodies") or {}).values())
    geo = []
    for b in bodies:
        g = _geometry(b)
        if g:
            geo.append((b, g[0], g[1]))

    out: List[OddOrbit] = []
    for body, apo, peri in geo:
        if body.get("star_type"):
            continue
        ecc = body.get("eccentricity") or 0.0
        if ecc < WANDERER_MIN_ECC:
            continue

        # Does it swing outside every other orbit in the system?
        others = [a for other, a, _p in geo if other is not body]
        outermost = bool(others) and apo > max(others)
        swing = apo / peri if peri > 0 else 0.0
        name = body.get("name") or "A body"

        if outermost and ecc >= WANDERER_MIN_ECC:
            out.append(OddOrbit(
                body=name, kind="wanderer",
                detail=(f"{name} swings from {peri / LS:,.0f} Ls out to "
                        f"{apo / LS:,.0f} Ls — beyond every other orbit here "
                        f"(eccentricity {ecc:.2f})"),
                eccentricity=ecc, apoapsis_ls=apo / LS, periapsis_ls=peri / LS,
                swing=swing, weight=9))
        elif ecc >= ECCENTRIC:
            out.append(OddOrbit(
                body=name, kind="eccentric",
                detail=(f"{name} orbits on an eccentricity of {ecc:.3f} — "
                        f"{swing:,.0f}x further out at apoapsis than periapsis"),
                eccentricity=ecc, apoapsis_ls=apo / LS, periapsis_ls=peri / LS,
                swing=swing, weight=6))
    return out


if __name__ == "__main__":
    # Sol is the fixture that matters: Elite models the real outer bodies, so a
    # correct implementation must surface Sedna and Persephone.
    import app

    d = app.data()
    sol = (d["systems"] or {}).get("Sol")
    if sol:
        found = {o.body: o for o in odd_orbits(sol)}
        print(f"[orbits] Sol -> {len(found)} odd orbits: {', '.join(sorted(found)) or 'none'}")
        for want in ("Sedna", "Persephone"):
            got = found.get(want)
            assert got, f"expected to find {want} in Sol"
            print(f"[orbits]   {want}: e={got.eccentricity:.3f} "
                  f"{got.periapsis_ls:,.0f} -> {got.apoapsis_ls:,.0f} Ls ({got.kind})")

    tally = {}
    worst = []
    for name, rec in (d["systems"] or {}).items():
        for o in odd_orbits(rec):
            tally[o.kind] = tally.get(o.kind, 0) + 1
            worst.append((o.eccentricity, name, o.body, o.kind))
    worst.sort(reverse=True)
    total = sum(tally.values())
    print(f"[orbits] whole save: {tally} ({total} bodies across "
          f"{len(d['systems'])} systems)")
    for e, n, b, k in worst[:5]:
        print(f"[orbits]   e={e:.3f}  {k:<9} {n} — {b}")

    # A star on a wide or eccentric orbit is ordinary; never flag one.
    binary = {"bodies": {1: {"name": "A", "star_type": "M", "semi_major": 1e12,
                             "eccentricity": 0.9},
                         2: {"name": "B", "star_type": "M", "semi_major": 1e9,
                             "eccentricity": 0.0}}}
    assert odd_orbits(binary) == [], odd_orbits(binary)
    print("[orbits] self-test OK — wide/eccentric companion stars stay unflagged")
