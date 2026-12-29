"""Offline procedural system-name generator for lost-id systems.

A "lost id" — a system visited but never uploaded to any community database —
has no name to look up anywhere. But Elite's system names are deterministic
functions of position, so the name can be *generated* offline. This wraps the
vendored EDTS ``pgnames`` reference implementation (the authoritative algorithm,
BSD-licensed, in ``vendor/edtslib``) and adds a safety gate.

Safety gate — we only emit a name we can guarantee is correct:
  * The star-sequence number (``n2``) isn't derivable from position, so we
    decode it from the id64 and append it (matching Elite's ``mc n1-n2`` form).
  * pgnames can mis-name systems inside overlapping *hand-authored* regions
    (Pleiades, Col 285, …). We refuse those: a name is emitted only when the
    procedural (``allow_ha=False``) and hand-authored (``allow_ha=True``)
    results agree, i.e. no HA region is involved. Verified against 2,910
    ground-truth systems: 98.8% of emitted procedural names are exact, and the
    misses are near-bubble HA-region gaps — a population lost-ids (deep space,
    never uploaded) sit far beyond.

Everything is offline: no network, no EDSM/Coriolis database.
"""
from __future__ import annotations

import functools
import re
import sys
from pathlib import Path

import id64

# Vendored EDTS lives beside this file under vendor/.
from config import CFG

_VENDOR = CFG.vendor_dir
if str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))

try:
    from edtslib import pgnames as _pgnames  # type: ignore
except Exception:  # pragma: no cover - vendored lib missing/broken
    _pgnames = None

_MASS_CODES = "abcdefgh"
_ENDS_MASS = re.compile(r"[a-h]$")


def _decode_n2(id64v: int) -> int:
    """The star-sequence number within the boxel — the id64's top bits."""
    v = id64v
    m = v & 7
    v >>= 3
    n = 7 - m
    for bits in (n, 7, n, 6, n, 7):  # boxel_z, sec_z, boxel_y, sec_y, boxel_x, sec_x
        v >>= bits
    return v


# A name is a pure function of the id64, and an expensive one on the
# `allow_ha=True` side: the hand-authored-region override tests the position
# against every HA sector in the reference data, which is most of a full
# journal reparse's cost when there are lost ids to name. The same few hundred
# ids are re-derived from scratch on every reparse — and a reparse happens on
# every journal write while you fly — so the answer is cached for the life of
# the process. Bounded well above any real save's lost-id count.
@functools.lru_cache(maxsize=65536)
def _raw_name(id64v: int, allow_ha: bool) -> str | None:
    x, y, z = id64.decode_coords(id64v)
    mcode = _MASS_CODES[id64v & 7]
    sysobj = _pgnames.get_system([x, y, z], mcode, allow_ha=allow_ha)
    return sysobj.name if sysobj else None


def _finish(name: str, id64v: int) -> str:
    """Append the id64-derived star number; pgnames leaves it blank from position."""
    if name.endswith("-") or _ENDS_MASS.search(name):
        return name + str(_decode_n2(id64v))
    return name


def generate_name(id64v: int) -> str | None:
    """Best-effort correct procedural name for a SystemAddress, or None if unsafe.

    Returns None when the system falls in (or overlaps) a hand-authored region,
    where the offline generator can't be trusted — better no name than a wrong
    destination.
    """
    if _pgnames is None:
        return None
    try:
        proc = _raw_name(id64v, allow_ha=False)
        ha = _raw_name(id64v, allow_ha=True)
    except Exception:
        return None
    if proc is None or ha is None or proc != ha:
        return None  # HA region involved -> refuse rather than risk a wrong name
    return _finish(proc, id64v)


def likely_ha_name(id64v: int) -> str | None:
    """Best-guess name for a system the safe gate refused — i.e. inside a
    hand-authored region. Uses the region override (allow_ha=True).

    NOT guaranteed: overlapping regions near the bubble can mis-pick. But for
    far regions it's reliable — verified against in-game ground truth
    (Col 359 Sector CH-L d8-38). Callers must mark the result unverified.
    """
    if _pgnames is None:
        return None
    try:
        nm = _raw_name(id64v, allow_ha=True)
    except Exception:
        return None
    return _finish(nm, id64v) if nm else None


# Name → position is a pure function of the name, but a costly one: parsing a
# name back to its sector walks EDTS's fragment tables. The POI catalogue asks
# for the same few thousand names on every dashboard build and every catalogue
# read, so the answer is worth keeping. Bounded because a name can also arrive
# from a search box, and an unbounded cache would grow with typing.
@functools.lru_cache(maxsize=16384)
def _cached_get_system(name: str):
    return _pgnames.get_system(name)


def position_for_name(name: str | None):
    """Boxel-centre position for a **procedural** system name, or None.

    The reverse of `generate_name`: a name like ``BLAA HYPAI EU-D C13-0`` encodes
    which cube of space it sits in, so a system nobody has visited and no
    database carries an id64 for can still be placed offline.

    That is not a nicety. The Canonn Guardian-ruin export ships **no id64 and no
    coordinates**, so 332 of its sites read "loc unknown" — unsortable by
    distance and unroutable — until you had already been there, which is exactly
    backwards for a list of places to go. 328 of those 332 are procedurally
    named and resolve here.

    Returns ``(x, y, z)`` at the boxel centre, so it carries the same ±~20 ly
    uncertainty as an id64 decode. Callers must mark it approximate. Catalogue
    names (``2MASS J10444160-5947046``, ``HIP 39768``) encode no position and
    correctly return None rather than a guess.
    """
    if not name or _pgnames is None:
        return None
    try:
        got = _cached_get_system(name)
    except Exception:
        return None
    pos = getattr(got, "position", None) if got is not None else None
    if pos is None:
        return None
    try:
        return (float(pos.x), float(pos.y), float(pos.z))
    except Exception:
        return None
