"""canonn_codex.py — "where has anyone found this species?"

The Biology tab can say which species you've logged in a region and which you've
logged *elsewhere but not here*. What it could never say is whether a species you
haven't got has ever been recorded in this region at all — because no per-region
species list is published.

Canonn publishes one, in effect. Their codex reference lists every codex entry
(1,072 of them, 816 Biology) and each carries a `dump`: a CSV of **every location
anyone has ever recorded it at**, with coordinates and id64. Bucket those by
[regions] and you have the real answer — "the community has found this here, go
get it" — instead of a guess.

Two deliberate limits:

**Explicit action only.** Nothing here is called on a journal tick, an SSE
refresh, or a tab open. A dump is fetched when the commander asks for one
species, and never again — [[api-frugality]]. Cached through diskcache, which
serves at any age and refetches only on an explicit `refresh`.

**Per species, not in bulk.** Downloading all 816 dumps to precompute a full
species-by-region matrix would be well over a gigabyte off Canonn's storage, for
data mostly never looked at. One species at a time, on request, kept forever.

Colour variants: Elite gives each species-colour pair its own entry id (Stratum
Tectonicas - Green / Emerald / Lime are three). Colour is driven by the host
star's class, not by the organism, so entries are merged back to the species.
"""
from __future__ import annotations

import csv
import io
import json
import math

import diskcache
import id64
import net_gateway
import regions
from config import CFG

CODEX_REF_URL = "https://us-central1-canonn-api-236217.cloudfunctions.net/query/codex/ref"
CACHE_DIR = CFG.cache_dir.parent / "canonn"
TIMEOUT = 30

# Dumps are big (one common species ran to 74,743 rows). Cap what we hand back;
# the region roll-up is computed over everything before trimming.
MAX_ROWS = 400


def _get(url: str, timeout: int = TIMEOUT) -> bytes:
    return net_gateway.fetch("canonn", url, timeout=timeout)


def codex_ref(refresh: bool = False) -> dict:
    """Canonn's codex reference, keyed by entry id. Cached indefinitely.

    Returns {} rather than raising if Canonn is unreachable — a biology tab that
    still works offline beats one that errors because a lookup service is down.
    """
    path = CACHE_DIR / "codex_ref.json"
    if not refresh:
        cached = diskcache.read(path)
        if cached:
            return cached.value or {}
    try:
        data = json.loads(_get(CODEX_REF_URL))
    except Exception:
        cached = diskcache.read(path)
        return (cached.value if cached else {}) or {}
    diskcache.write(path, data)
    return data


def _species_of(english_name: str) -> str:
    """'Stratum Tectonicas - Green' -> 'Stratum Tectonicas'."""
    return (english_name or "").split(" - ")[0].strip()


def entries_for_species(species: str, refresh: bool = False) -> list[dict]:
    """Every colour-variant codex entry for one species."""
    want = (species or "").strip().lower()
    out = []
    for entry in (codex_ref(refresh) or {}).values():
        if not isinstance(entry, dict) or entry.get("hud_category") != "Biology":
            continue
        if _species_of(entry.get("english_name")).lower() == want:
            out.append(entry)
    return out


def _locations(entry: dict, refresh: bool = False) -> list[tuple]:
    """[(system, x, y, z, id64)] for one entry id, from its dump CSV.

    Columns are positional and unlabelled: system, x, y, z, entryid, id64, ...
    """
    eid = entry.get("entryid")
    dump = entry.get("dump")
    if not eid or not dump:
        return []
    # No verify= needed on the migrating read below: entryid is a plain
    # digit string, so legacy_safe_key produces the exact same slug safe_key
    # does (nothing non-alphanumeric to collapse, nothing long enough to
    # truncate) — this key genuinely cannot have collided under the old
    # scheme, unlike the name-keyed EDSM/Spansh caches.
    path = CACHE_DIR / f"dump_{diskcache.safe_key(str(eid))}.json"
    legacy_path = CACHE_DIR / f"dump_{diskcache.legacy_safe_key(str(eid))}.json"
    if not refresh:
        cached = diskcache.read_migrating(path, legacy_path)
        if cached:
            return [tuple(r) for r in (cached.value or [])]
    try:
        raw = _get(dump).decode("utf-8", "replace")
    except Exception:
        cached = diskcache.read_migrating(path, legacy_path)
        return [tuple(r) for r in ((cached.value if cached else []) or [])]

    rows = []
    for row in csv.reader(io.StringIO(raw)):
        if len(row) < 6:
            continue
        try:
            name, x, y, z, addr = row[0], float(row[1]), float(row[2]), float(row[3]), int(row[5])
        except (TypeError, ValueError):
            continue
        # A handful of rows carry 0,0,0 rather than real coordinates. Left alone
        # they sort to the top of any "nearest to me" list as phantom neighbours
        # of Sol — which is exactly where they do the most damage. The id64 is
        # still good, so recover the position from it instead of dropping the
        # sighting.
        if x == 0.0 and y == 0.0 and z == 0.0:
            try:
                x, y, z = id64.decode_coords(addr)
            except Exception:
                continue
        rows.append((name, x, y, z, addr))
    diskcache.write(path, rows)
    return rows


def is_cached(species: str) -> bool:
    """Is every dump for this species already on disk?

    Lets a route answer from cache without touching the network, and tell the UI
    honestly whether a lookup would need one.
    """
    ref_doc = diskcache.read(CACHE_DIR / "codex_ref.json")
    if not ref_doc:
        return False
    entries = entries_for_species(species)
    if not entries:
        return False
    return all(diskcache.read_migrating(
                   CACHE_DIR / f"dump_{diskcache.safe_key(str(e['entryid']))}.json",
                   CACHE_DIR / f"dump_{diskcache.legacy_safe_key(str(e['entryid']))}.json")
               for e in entries if e.get("entryid"))


def where_found(species: str, origin=None, *, region: str | None = None,
                limit: int = 40, refresh: bool = False) -> dict:
    """Where the community has recorded `species`, nearest to `origin` first.

    `region` filters to one galactic region — the "is it even here?" question.
    The per-region tally is always computed over the *whole* dump, so the counts
    describe the galaxy even when the list is filtered and trimmed.
    """
    entries = entries_for_species(species, refresh)
    if not entries:
        return {"species": species, "found": False, "total": 0,
                "by_region": [], "nearest": [], "variants": 0,
                "note": "Canonn lists no codex entry for that species."}

    seen = set()
    rows = []
    tally: dict[str, int] = {}
    for entry in entries:
        for name, x, y, z, addr in _locations(entry, refresh):
            if addr in seen:
                continue
            seen.add(addr)
            reg = regions.region_for_id64(addr)
            if reg:
                tally[reg] = tally.get(reg, 0) + 1
            rows.append((name, x, y, z, addr, reg))

    scoped = [r for r in rows if r[5] == region] if region else rows
    if origin and len(origin) == 3:
        scoped.sort(key=lambda r: math.dist((r[1], r[2], r[3]), origin))
    nearest = [{
        "system": name, "star_pos": [x, y, z], "system_address": addr, "region": reg,
        "dist": (round(math.dist((x, y, z), origin), 1)
                 if origin and len(origin) == 3 else None),
    } for name, x, y, z, addr, reg in scoped[:max(1, min(limit, MAX_ROWS))]]

    return {
        "species": species,
        "found": True,
        "variants": len(entries),
        "total": len(rows),
        "in_region": len(scoped) if region else None,
        "region": region,
        "by_region": [{"region": r, "count": n}
                      for r, n in sorted(tally.items(), key=lambda t: (-t[1], t[0]))],
        "nearest": nearest,
        "source": "Canonn codex dumps — every location any commander has reported",
    }


if __name__ == "__main__":
    ref = codex_ref()
    bio = [e for e in ref.values()
           if isinstance(e, dict) and e.get("hud_category") == "Biology"]
    print(f"[canonn_codex] reference: {len(ref)} entries, {len(bio)} Biology")
    species = sorted({_species_of(e.get("english_name")) for e in bio})
    print(f"[canonn_codex] {len(species)} distinct species after merging colour variants")

    got = where_found("Stratum Tectonicas", origin=[0, 0, 0], limit=3)
    print(f"[canonn_codex] Stratum Tectonicas: {got['total']:,} recorded finds "
          f"across {len(got['by_region'])} regions ({got['variants']} colour variants)")
    for r in got["by_region"][:3]:
        print(f"[canonn_codex]    {r['region']:<28} {r['count']:,}")
    for n in got["nearest"]:
        print(f"[canonn_codex]    nearest: {n['system']} — {n['dist']} ly ({n['region']})")
