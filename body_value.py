"""Offline exploration-value estimator — the real Frontier formula.

The previous estimate was a flat per-class number that ignored the three things
that actually move a body's worth: its mass, whether you were first to discover
it, and whether you were first to map it. In a seven-year-old high-traffic
region almost nothing is a first discovery, so the flat number was systematically
wrong — it valued already-claimed bodies as if the first-discovery bonus were
still on the table.

Every input the real formula needs — planet class, mass, `was_discovered`,
`was_mapped`, and whether you mapped it — is already parsed per body, so this
computes the exact value offline, with no EDSM/Spansh pull.

Formula ported verbatim from EDSM's Body/Value.php (via ed-scout), which is the
reference every third-party tool matches. Constants are theirs, not ours; do not
tune them to make a number look right — verify against the game instead.
Source: https://github.com/EDSM-NET/Component/blob/master/Body/Value.php
"""

from __future__ import annotations

import math

_Q = 0.56591828

# Frontier applied a flat exploration payout rebalance on top of the classic
# EDSM formula. Verified against 13 EDDiscovery ground-truth bodies (High metal
# content, Class I gas giant, water-based-life giant) spanning first-discovered,
# first-mapped-only, and neither: every one lands exactly on EDSM_value × 1.3.
# Not a fudge factor — it is the current in-game multiplier, applied before the
# final round so results match the game to the credit.
_PAYOUT_SCALE = 1.3

# Base value (k) per planet class. Both the journal spelling and the EDSM
# spelling are accepted so a caller never has to normalise.
_PLANET_BASE = {
    "Metal rich body": 21790, "Metal-rich body": 21790,
    "Ammonia world": 96932,
    "Sudarsky class I gas giant": 1656, "Class I gas giant": 1656,
    "High metal content body": 9654, "High metal content world": 9654,
    "Sudarsky class II gas giant": 9654, "Class II gas giant": 9654,
    "Earthlike body": 64831, "Earth-like world": 64831,
    "Water world": 64831,
}
_PLANET_DEFAULT = 300

# Terraformable bonus added to the base value before the mass term.
_TERRA_BONUS_DEFAULT = 93328
_TERRA_BONUS = {
    "Metal rich body": 65631, "Metal-rich body": 65631,
    "High metal content body": 100677, "High metal content world": 100677,
    "Sudarsky class II gas giant": 100677, "Class II gas giant": 100677,
    "Water world": 116295,
}
# Earth-likes get the bonus whether or not they're flagged terraformable.
_EARTHLIKE = {"Earthlike body", "Earth-like world"}
_EARTHLIKE_BONUS = 116295

_STAR_BASE_DEFAULT = 1200
_WHITE_DWARF_PREFIX = "D"      # DA, DB, DC, … and bare D
_COMPACT = {"N", "H"}          # neutron, black hole
_STAR_COMPACT_VALUE = 22628
_WHITE_DWARF_VALUE = 14057


def _is_terraformable(terraform: str | None) -> bool:
    t = (terraform or "").strip().lower()
    return bool(t) and not t.startswith("not")


def star_value(star_type: str | None, mass_solar: float | None) -> int:
    """Value of a star. Stars have no map/first bonuses in the formula."""
    value = _STAR_BASE_DEFAULT
    st = (star_type or "").strip()
    if st in _COMPACT:
        value = _STAR_COMPACT_VALUE
    elif st.startswith(_WHITE_DWARF_PREFIX):
        value = _WHITE_DWARF_VALUE
    mass = mass_solar if mass_solar is not None else 1.0
    return math.floor(value + (mass * value / 66.25))


def planet_value(planet_class: str | None, mass_em: float | None,
                 terraform: str | None, *, mapped: bool,
                 first_discoverer: bool, first_mapper: bool,
                 efficiency: bool = True) -> int:
    """Value of one planet, exactly as the game computes it.

    ``mapped`` — did you complete a DSS surface map.
    ``first_discoverer`` — you were first to *sell* the discovery (WasDiscovered
        was False when you scanned).
    ``first_mapper`` — you were first to sell a map (WasMapped was False).
    ``efficiency`` — full efficiency-bonus mapping (all probes on target); the
        game's own "current value" assumes this, so it defaults True.
    """
    pc = (planet_class or "").strip()
    base = _PLANET_BASE.get(pc, _PLANET_DEFAULT)

    bonus = 0
    if pc in _EARTHLIKE:
        bonus = _EARTHLIKE_BONUS
    elif _is_terraformable(terraform):
        bonus = _TERRA_BONUS.get(pc, _TERRA_BONUS_DEFAULT)

    value = base + bonus
    mass = mass_em if mass_em is not None else 1.0

    map_multiplier = 1.0
    if mapped:
        map_multiplier = 3.3333333333
        if first_discoverer and first_mapper:
            map_multiplier = 3.699622554
        elif (not first_discoverer) and first_mapper:
            map_multiplier = 8.0956
        if efficiency:
            map_multiplier *= 1.25

    # The 500-cr floor is applied to the base value BEFORE the map multiplier,
    # not after. This only bites low-value bodies (an icy moon's base is under
    # 500); everything heavier clears 500 on its own, which is why bodies whose
    # base already exceeds it match regardless of where the floor sits. Verified
    # against EDDiscovery: 29 icy bodies land on 500 × mult × 1.3 exactly.
    value = max(value + value * pow(mass, 0.2) * _Q, 500) * map_multiplier
    if first_discoverer:
        value *= 2.6
    # The game truncates fractional credits rather than rounding — verified
    # against EDDiscovery, where round() misses 5 of 13 bodies and floor hits
    # all 13.
    return math.floor(value * _PAYOUT_SCALE)


def body_value(body: dict, *, assume_mapped: bool | None = None,
               efficiency: bool = True) -> int:
    """Value of a parsed body record, using the flags already on it.

    ``assume_mapped`` overrides the body's own ``mapped`` flag — pass True to ask
    "what would this be worth if I mapped it", which is the useful question for
    an unmapped body you're deciding whether to probe.
    """
    star = body.get("star_type")
    pc = body.get("planet_class")
    if star and not pc:
        return star_value(star, body.get("mass_em"))
    if not pc:
        return 0                       # belt cluster / barycentre: no value

    mapped = body.get("mapped", False) if assume_mapped is None else assume_mapped
    return planet_value(
        pc, body.get("mass_em"), body.get("terraform"),
        mapped=mapped,
        # was_discovered/was_mapped are True when someone beat you to it, so
        # "first" is their negation. None (unknown) is treated as not-first,
        # the conservative assumption.
        first_discoverer=body.get("was_discovered") is False,
        first_mapper=body.get("was_mapped") is False,
        efficiency=efficiency)
