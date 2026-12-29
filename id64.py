"""Offline Elite Dangerous id64 (SystemAddress) tools — no network required.

Two capabilities, both reverse-engineered and verified against 2,910
ground-truth (id64, coords) pairs from a Spansh dump (median error 13.7 ly,
0 systems outside their boxel):

1. ``decode_coords`` — turn a SystemAddress into galactic coordinates. The
   id64 deterministically encodes a boxel (a 10-1280 ly cube depending on
   mass code); we return that boxel's centre. The real star sits somewhere
   inside the boxel, so expect up to half a boxel-diagonal of offset.

2. ``read_visited_stars_cache`` — parse the game's binary
   ``VisitedStarsCache.dat`` into the list of visited SystemAddresses. This is
   the commander's *entire* visit history as synced from Frontier's servers,
   far beyond what the journals still cover.

The point: a system the commander visited but never uploaded ("lost id") still
has a decodable position and can be placed on the map, cross-referenced against
the Canonn/GEC catalogs, and distance-scored — all locally.
"""
from __future__ import annotations

import struct
from pathlib import Path

from config import CFG as _CFG

# Galaxy boxel-grid origin (min corner) and sector size, in light-years.
_X0, _Y0, _Z0 = -49985.0, -40985.0, -24105.0
_SECTOR = 1280.0

# Sector-index bit widths per axis. Y is the galactic vertical (thin disk), so
# it needs only 64 sectors (6 bits); X and Z span the plane and use 7.
_SB_Z, _SB_Y, _SB_X = 7, 6, 7


def mass_code(id64: int) -> int:
    """Mass code 0..7 (procedural name letters a..h). Boxel size = 10*2^code ly."""
    return id64 & 0x7


def boxel_size(id64: int) -> float:
    """Edge length of this system's boxel, in light-years (10, 20, 40 … 1280)."""
    return 10.0 * (1 << mass_code(id64))


def decode_coords(id64: int) -> tuple[float, float, float]:
    """Decode a SystemAddress to the galactic coordinates of its boxel centre.

    Verified correct: every one of 2,910 ground-truth systems decodes to inside
    its own boxel. Use for map placement and distance scoring, not for claiming
    a star's exact position.
    """
    v = id64
    m = v & 0x7
    v >>= 3
    n = 7 - m  # boxel-index bits per axis

    def take(bits: int) -> int:
        nonlocal v
        out = v & ((1 << bits) - 1)
        v >>= bits
        return out

    boxel_z = take(n)
    sector_z = take(_SB_Z)
    boxel_y = take(n)
    sector_y = take(_SB_Y)
    boxel_x = take(n)
    sector_x = take(_SB_X)

    b = 10.0 * (1 << m)
    x = _X0 + sector_x * _SECTOR + (boxel_x + 0.5) * b
    y = _Y0 + sector_y * _SECTOR + (boxel_y + 0.5) * b
    z = _Z0 + sector_z * _SECTOR + (boxel_z + 0.5) * b
    return x, y, z


# --- Boxel addressing --------------------------------------------------------
# Everything below the sequence number is the boxel's own address: 3 mass-code
# bits + 3×n boxel bits + 20 sector bits, where n = 7 - mass code. So systems in
# the same boxel share every low bit and differ only in the n2 sequence number
# that sits above them — which means we can enumerate a boxel's siblings
# arithmetically. Verified: Col 359 Sector CH-L d8-38 -> n2 == 38.

def boxel_shift(id64v: int) -> int:
    """Bit position where the in-boxel sequence number (n2) starts."""
    return 44 - 3 * (id64v & 7)


def boxel_n2(id64v: int) -> int:
    """This system's sequence number within its boxel (the `-N` in `d8-38`)."""
    return id64v >> boxel_shift(id64v)


def boxel_base(id64v: int) -> int:
    """The boxel address itself — the id64 with the sequence number stripped."""
    s = boxel_shift(id64v)
    return id64v & ((1 << s) - 1)


def sibling_id64(id64v: int, n2: int) -> int:
    """The id64 of the n2'th system in the same boxel as ``id64v``."""
    s = boxel_shift(id64v)
    return (id64v & ((1 << s) - 1)) | (n2 << s)


def decode_fields(id64v: int) -> dict:
    """Split an id64 into its packed fields (the inverse of ``encode_fields``).

    Field order from the LSB: mass code (3) | boxel_z (n) | sector_z (7) |
    boxel_y (n) | sector_y (6) | boxel_x (n) | sector_x (7) | n2, where n = 7-m.
    """
    v = id64v
    m = v & 0x7
    v >>= 3
    n = 7 - m
    mask = (1 << n) - 1
    boxel_z = v & mask; v >>= n
    sector_z = v & 0x7F; v >>= _SB_Z
    boxel_y = v & mask; v >>= n
    sector_y = v & 0x3F; v >>= _SB_Y
    boxel_x = v & mask; v >>= n
    sector_x = v & 0x7F; v >>= _SB_X
    return {"m": m, "n": n, "n2": v,
            "sector_x": sector_x, "boxel_x": boxel_x,
            "sector_y": sector_y, "boxel_y": boxel_y,
            "sector_z": sector_z, "boxel_z": boxel_z}


def encode_fields(f: dict) -> int:
    """Repack the fields from ``decode_fields`` back into an id64."""
    n = 7 - f["m"]
    v = f["n2"]
    v = (v << _SB_X) | f["sector_x"]
    v = (v << n) | f["boxel_x"]
    v = (v << _SB_Y) | f["sector_y"]
    v = (v << n) | f["boxel_y"]
    v = (v << _SB_Z) | f["sector_z"]
    v = (v << n) | f["boxel_z"]
    return (v << 3) | f["m"]


def boxel_at_coords(coords: tuple[float, float, float], m: int) -> int:
    """The id64 (sequence number 0) of the mass-code-``m`` boxel that CONTAINS
    ``coords`` — the inverse of ``decode_coords`` at the boxel granularity.

    Used to survey the procedural cube around a hand-named catalogue system
    (e.g. HIP 9221) whose own id64 is unreliable in EDSM but whose coordinates
    are trustworthy. ``m`` picks which of the eight overlapping cube sizes
    (a=10 ly … h=1280 ly) to snap to. Clamped to the galaxy's sector grid.
    """
    x, y, z = coords
    n = 7 - m
    span = 1 << n
    b = 10.0 * (1 << m)

    def split(c: float, origin: float, sector_bits: int) -> tuple[int, int]:
        # global boxel index along this axis (>=0 across the whole galaxy),
        # then sector = index // 2^n, boxel = index % 2^n  (since 2^n*b == 1280).
        g = int((c - origin) // b)
        g = max(0, min((1 << sector_bits) * span - 1, g))
        return divmod(g, span)

    sx, bx = split(x, _X0, _SB_X)
    sy, by = split(y, _Y0, _SB_Y)
    sz, bz = split(z, _Z0, _SB_Z)
    return encode_fields({"m": m, "n2": 0,
                          "sector_x": sx, "boxel_x": bx,
                          "sector_y": sy, "boxel_y": by,
                          "sector_z": sz, "boxel_z": bz})


def neighbor_boxel(id64v: int, dx: int, dy: int, dz: int) -> int | None:
    """The id64 of the boxel ``(dx, dy, dz)`` cubes away, at sequence number 0.

    A boxel's index within its sector is exactly n bits wide (sector 1280 ly /
    boxel 10*2^m ly == 2^(7-m) == 2^n), so a per-axis global boxel index is just
    ``sector * 2^n + boxel`` — stepping it carries into the sector cleanly.
    Returns None if the step falls outside the galaxy's sector grid.
    """
    f = decode_fields(id64v)
    n = f["n"]
    span = 1 << n
    limits = {"x": 1 << _SB_X, "y": 1 << _SB_Y, "z": 1 << _SB_Z}
    for axis, d in (("x", dx), ("y", dy), ("z", dz)):
        g = f[f"sector_{axis}"] * span + f[f"boxel_{axis}"] + d
        if g < 0 or g >= limits[axis] * span:
            return None
        f[f"sector_{axis}"], f[f"boxel_{axis}"] = divmod(g, span)
    f["n2"] = 0
    return encode_fields(f)


# --- VisitedStarsCache.dat ---------------------------------------------------

_VSC_MAGIC = b"VisitedStars"
_VSC_FOOTER = bytes.fromhex("dec0fe5adec0fe5a")


def read_visited_stars_cache(path: Path | str) -> list[int]:
    """Parse VisitedStarsCache.dat into its list of visited SystemAddresses.

    Raises ValueError if the header magic doesn't match, so a corrupt or
    unexpected file fails loudly rather than returning garbage.
    """
    raw = Path(path).read_bytes()
    if raw[:12] != _VSC_MAGIC:
        raise ValueError(f"not a VisitedStarsCache (bad magic): {raw[:12]!r}")
    _version, data_off, count, rec_size = struct.unpack_from("<IIII", raw, 0x10)

    addrs: list[int] = []
    end = len(raw) - len(_VSC_FOOTER) if raw.endswith(_VSC_FOOTER) else len(raw)
    off = data_off
    while off + rec_size <= end and len(addrs) < count:
        (sysaddr,) = struct.unpack_from("<Q", raw, off)
        addrs.append(sysaddr)
        off += rec_size
    return addrs


# Where Elite stores the cache: Local AppData, a *different* subtree from the
# journals (Saved Games), so it is configured and detected independently — a
# user may legitimately have one and not the other. Resolved in config.py.
_VSC_BASE = _CFG.visited_cache_dir or Path("/nonexistent/elite-appdata")


def find_visited_cache(base: Path | None = None) -> Path | None:
    """Locate the newest VisitedStarsCache.dat under the per-account subfolder.

    The game nests the cache one level deep under a numeric Frontier account id
    (e.g. ``7876884/``), so we glob for it and take the most recently written.
    """
    root = base or _VSC_BASE
    if not root.exists():
        return None
    caches = sorted(
        root.glob("*/VisitedStarsCache.dat"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return caches[0] if caches else None
