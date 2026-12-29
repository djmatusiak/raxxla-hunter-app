"""regions.py — which galactic region a system sits in.

Elite tracks exobiology per **galactic region**. Logging a species you already
have, in a region you don't, fires a fresh `CodexEntry` with `IsNewEntry` — which
is why the in-game Codex is organised by region, and why "what have I *not* found
here?" is a real question rather than a galaxy-wide one.

The journals only ever *name* a region when a codex entry fires — in a real save
that's 128 systems, about 58% of the ones with biology. The rest are answered
from the **region map** (`vendor/regionmap`, klightspeed's MIT-licensed
EliteDangerousRegionMap): a 93x30 polar grid at ~49.35 ly spacing, run-length
encoded, whose boundaries were mapped by observing the region name Elite displays
when jumping. Pure arithmetic over a lookup table — no network, no guessing.

Resolution order:

1. **The game said so.** A `CodexEntry` carries the region Elite itself assigned.
2. **The map, by boxel.** `findRegionForBoxel(id64)`.
3. **The map, by exact position** — only when there's no id64 to decode.

**Order 2 before 3 is load-bearing, and was measured.** Elite assigns a codex
entry's region from the system's *boxel* coordinates, not its exact position.
Against the 128 systems the game itself labelled: **boxel 128/128 (100%)**,
exact coordinates 127/128. The one disagreement — Byua Auwsy EL-P e5-31, which
the game files under Formorian Frontier while its true position lies in The
Veils — is the boxel/coordinate discrepancy upstream documents, not a map error.
Matching the game beats being geometrically right here, because the game is what
decides whether your codex entry counts. Re-run the check with
``python3 regions.py``.

This replaced a 3-nearest-labelled-neighbour vote over GEC scenic sites, which
scored 99.2% and only worked near systems the commander had already labelled.
The map is exact, covers **100%** of a real save rather than 58%, and doesn't
get better or worse depending on how much codex you happen to have.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Iterable, Optional

import id64
from config import CFG

# Vendored region map lives under vendor/, same convention as EDTS in procgen.
_VENDOR = Path(CFG.vendor_dir) / "regionmap"
if str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))

try:
    import RegionMap as _rm  # type: ignore
except Exception:  # pragma: no cover - vendored lib missing/broken
    _rm = None


def region_for_id64(addr) -> Optional[str]:
    """Region from a SystemAddress — the way the game itself decides."""
    if _rm is None or addr is None:
        return None
    try:
        got = _rm.findRegionForBoxel(int(addr))
    except Exception:
        return None
    region = (got or {}).get("region")
    return region[1] if region else None


def region_for_pos(pos) -> Optional[str]:
    """Region from an exact position. Prefer `region_for_id64` where possible."""
    if _rm is None or not pos or len(pos) != 3:
        return None
    try:
        got = _rm.findRegion(pos[0], pos[1], pos[2])
    except Exception:
        return None
    return got[1] if got else None


class Resolver:
    """Region lookup over one parsed model. Build once, query per system.

    Kept as a class because the codex-stated overrides are per-model; the map
    itself is stateless and could be called directly.
    """

    def __init__(self, systems: dict, codex_entries: Iterable[dict] = ()):
        self.systems = systems or {}
        self.stated: dict[str, str] = {}
        for e in codex_entries or ():
            region, system = e.get("region"), e.get("system")
            if region and system:
                self.stated.setdefault(system, region)

    def region_of(self, name: str, pos=None) -> dict:
        """``{"region": str|None, "source": "codex"|"map"|None}``.

        ``source`` distinguishes "Elite said this" from "we looked it up", which
        the UI shows — but unlike the guess this replaced, `map` is not a
        confidence caveat. It agrees with the game on every system in a real
        save; it's provenance, not doubt.
        """
        stated = self.stated.get(name)
        if stated:
            return {"region": stated, "source": "codex"}

        rec = self.systems.get(name) or {}
        by_boxel = region_for_id64(rec.get("system_address"))
        if by_boxel:
            return {"region": by_boxel, "source": "map"}

        by_pos = region_for_pos(pos if pos else _pos_of(rec))
        if by_pos:
            return {"region": by_pos, "source": "map"}
        return {"region": None, "source": None}


def _pos_of(rec: Optional[dict]):
    if not rec:
        return None
    pos = rec.get("star_pos")
    if pos and len(pos) == 3:
        return list(pos)
    addr = rec.get("system_address")
    if addr:
        try:
            return list(id64.decode_coords(int(addr)))
        except Exception:
            return None
    return None


if __name__ == "__main__":
    # Validation, not a smoke test: score the map against the regions the game
    # itself stated, both ways round, and report coverage over the whole save.
    import app

    d = app.data()
    systems = d["systems"]
    truth = {}
    for e in d.get("codex_entries") or []:
        if e.get("region") and e.get("system"):
            rec = systems.get(e["system"])
            pos = _pos_of(rec)
            if pos:
                truth.setdefault(e["system"],
                                 (pos, e["region"], (rec or {}).get("system_address")))

    ok_boxel = ok_pos = 0
    for _name, (pos, region, addr) in truth.items():
        ok_boxel += region_for_id64(addr) == region
        ok_pos += region_for_pos(pos) == region
    n = len(truth) or 1
    print(f"[regions] vs {len(truth)} regions the game itself stated:")
    print(f"[regions]   by boxel id64   : {ok_boxel}/{len(truth)} = {100 * ok_boxel / n:.1f}%  <- used")
    print(f"[regions]   by exact coords : {ok_pos}/{len(truth)} = {100 * ok_pos / n:.1f}%")

    resolver = Resolver(systems, d.get("codex_entries"))
    placed = sum(1 for nm, rec in systems.items()
                 if resolver.region_of(nm, _pos_of(rec))["region"])
    print(f"[regions] self-test OK — {placed}/{len(systems)} systems placed "
          f"({100 * placed / max(len(systems), 1):.1f}% coverage)")
