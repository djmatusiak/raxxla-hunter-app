"""ggg_predict.py — predict Green Gas Giants from a body's own Scan data.

A GGG is a rendering bug, not a body class. CMDR Arcanic and CMDR Regza worked
out the mechanism ("The Mystery Property: Revealed", youtu.be/e2IEBzJY5tY):

* Every gas giant gets seven cloud layers — rungs on a temperature *ladder*.
  The bottom rung is the journal's SurfaceTemperature; the rungs are evenly
  spaced at ``step = (top - T) / 7``.
* How far the ladder reaches is its *depth*, set by bulk density::

      depth = (5/9 * 1300) * (T / 1300) ** 1.2 * density ** 0.2

  ``top = T + depth``, clamped to a per-class, per-temperature-band *ceiling*.
  Once clamped, density stops mattering and only T moves the rungs.
* Each class has cloud-zone *borders*. A rung landing exactly on one gets no
  colour (an exclusive ``>`` where ``>=`` was meant) and stays the engine's
  default green.

"Exactly" is float32-exact, so a hit is judged by how far T sits from the
temperature that would put the rung on the border, measured in float32 ULPs
at T. The video's published hit ranges (176.666641-176.666702, 217.499985-
217.500015, 1149.999878-1150) are all within 2 ULPs; we allow 2.5.

Validated against the video's "Every Always-Green Surface Temperature" tables
and, offline, against a real save: the three catalogued GGGs it held that are
predictable were all flagged, and none of 984 other gas giants were.

Not predictable: Class II (the ladder's base is always nudged before it is
built), Class III below 415 K, and Class V — the nudge moves the bottom rung
to an unknown temperature. Helium-rich giants, water giants and Class V get
the video's listed temperatures only, marked ``possible``: none has been
found green at those yet, and the ladder model doesn't fully reproduce their
lists.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from typing import Optional

EARTH_MASS_KG = 5.97219e24
RUNGS = 7
ULP_TOLERANCE = 2.5

CLASS_I = "Sudarsky class I gas giant"
CLASS_II = "Sudarsky class II gas giant"
CLASS_III = "Sudarsky class III gas giant"
CLASS_IV = "Sudarsky class IV gas giant"
CLASS_V = "Sudarsky class V gas giant"
WATER_LIFE = "Gas giant with water based life"
HELIUM_RICH = "Helium rich gas giant"
WATER_GIANT = "Water giant"


@dataclass(frozen=True)
class Band:
    """One surface-temperature band of a class: its ladder ceiling, the zone
    borders a rung can land on, and the minimum rung step (Class III above
    490 K is forced to >= 30 K, Class IV above 900 K to >= 50 K)."""
    lo: float
    hi: float
    ceiling: float
    borders: tuple
    min_step: float = 0.0


# Ladder-model classes. Every "always green" temperature in the video for
# these classes falls out of these bands (see tests/test_ggg_predict.py).
BANDS = {
    CLASS_I: (Band(75, 330, 340, (115, 250, 270)),),
    WATER_LIFE: (Band(150, 250, 340, (210, 270)),),
    CLASS_III: (
        Band(490, 680, 700, (700,), min_step=30),
        Band(680, 900, 1200, (700, 900)),
    ),
    CLASS_IV: (
        Band(800, 900, 1200, (900,)),
        Band(900, 1500, 1500, (900, 1400), min_step=50),
    ),
}

# Classes the ladder model can't reach (nudged, or the lists don't follow it):
# the video's listed temperatures, flagged "possible" rather than "predicted".
LISTED = {
    HELIUM_RICH: (370, 700, 780, 850, 1150, 1325, 1400),
    WATER_GIANT: (158,),
    CLASS_V: (1400,),
    CLASS_III: (370,),
}

UNPREDICTABLE = {CLASS_II, CLASS_V}


@dataclass(frozen=True)
class Prediction:
    confidence: str          # "predicted" | "possible"
    rung: Optional[int]      # 1 = bottom (the surface), 7 = top
    border: float            # zone border the rung lands on, K
    density: Optional[float]  # kg/m^3
    locked: Optional[bool]   # ladder clamped at the ceiling (density-independent)
    reason: str


def density(mass_em: float, radius_m: float) -> float:
    return mass_em * EARTH_MASS_KG / (4 / 3 * math.pi * radius_m ** 3)


def depth(temperature: float, rho: float) -> float:
    return (5 / 9 * 1300) * (temperature / 1300) ** 1.2 * rho ** 0.2


def ulp(x: float) -> float:
    """Gap to the next float32 above ``x`` — the journal's temperature grain."""
    bits = struct.unpack("<I", struct.pack("<f", x))[0]
    return struct.unpack("<f", struct.pack("<I", bits + 1))[0] - struct.unpack(
        "<f", struct.pack("<I", bits))[0]


def _ladder(band: Band, t: float, rho: float):
    """Return (step, locked, d_step/dT)."""
    reach = depth(t, rho)
    if t + reach >= band.ceiling:
        step, locked, dstep = (band.ceiling - t) / RUNGS, True, -1 / RUNGS
    else:
        step, locked, dstep = reach / RUNGS, False, 1.2 * reach / t / RUNGS
    if step < band.min_step:
        return band.min_step, locked, 0.0
    return step, locked, dstep


def predict(planet_class: str, temperature: float,
            mass_em: Optional[float] = None,
            radius_m: Optional[float] = None) -> Optional[Prediction]:
    """Predict whether a gas giant renders green. ``None`` means no — or that
    the class can't be predicted at that temperature."""
    if temperature is None:
        return None
    t = float(temperature)
    tol = ULP_TOLERANCE * ulp(t)
    rho = density(mass_em, radius_m) if mass_em and radius_m else None

    for band in BANDS.get(planet_class, ()):
        if rho is None or not band.lo <= t <= band.hi:
            continue
        step, locked, dstep = _ladder(band, t, rho)
        for k in range(RUNGS):
            for border in band.borders:
                miss = t + k * step - border
                slope = 1 + k * dstep  # d(rung)/dT: turns a rung miss into a T miss
                if slope > 0 and abs(miss / slope) <= tol:
                    how = ("ceiling-locked, density-independent" if locked
                           else f"density {rho:.0f} kg/m³ sets the reach")
                    return Prediction("predicted", k + 1, border, rho, locked,
                                      f"rung {k + 1} lands on the {border:g} K border ({how})")

    for listed in LISTED.get(planet_class, ()):
        if abs(t - listed) <= ULP_TOLERANCE * ulp(listed):
            return Prediction("possible", None, listed, rho, None,
                              f"{listed:g} K is on the video's always-green list for this "
                              "class, but the class is nudged or unconfirmed")
    return None


def predictable(planet_class: str, temperature: Optional[float]) -> bool:
    """Whether a miss from ``predict`` actually means "not green"."""
    if planet_class in UNPREDICTABLE or temperature is None:
        return False
    if planet_class == CLASS_III and temperature < 415:
        return False
    return planet_class in BANDS
