"""cache_status.py — data-freshness summary for the Settings tab.

Pure read: walks the on-disk caches diskcache.py already writes (`cache/edsm/`,
`cache/canonn/`) and reports age per category. It never fetches anything itself
— refreshing stays next to the functions that made the original request
(edsm_system, spansh_system in app.py) so this module can't drift from their
cache-key scheme. See [[api-frugality]]: the same "age is display-only, never
auto-triggers a fetch" rule from diskcache.py applies here at the aggregate
level too.

Some categories carry a real system name in their cache key (EDSM system/body
lookups, Spansh name search — safe_key() only mangles a handful of characters,
so a reverse map from the app's own known systems recovers it exactly) and so
can be refreshed one-by-one or in a batch. Others (sweep spheres, Spansh
system-address dumps, boxel EDSM batches, Canonn species dumps) are keyed by
something opaque (a hash, an id64, an entry id) or would require re-fetching a
large reference document per item — those are reported in aggregate only; each
already has its own Refresh action on its own tab.
"""

from __future__ import annotations

import time
from pathlib import Path

import diskcache
from config import CFG

CANONN_CACHE_DIR = CFG.cache_dir.parent / "canonn"

# (category key, label, dir, glob, name-bearing?, source)
_GROUPS: list[tuple[str, str, Path, str, bool, str]] = [
    ("edsm_system", "System lookups", CFG.cache_dir, "sys__*.json", True, "EDSM"),
    ("edsm_bodies", "Body scans", CFG.cache_dir, "bodies__*.json", True, "EDSM"),
    ("sweep_sphere", "Spiral Sweep — spheres", CFG.cache_dir, "sphere_*.json", False, "EDSM"),
    ("boxel_batch", "Boxel Survey — batch lookups", CFG.cache_dir, "boxelsweep__*.json", False, "EDSM"),
    ("spansh_search", "Name search", CFG.cache_dir, "spanshsearch__*.json", True, "Spansh"),
    ("spansh_dump", "System dumps", CFG.cache_dir, "spanshdump__*.json", False, "Spansh"),
    ("sweep_spansh", "Spiral Sweep — index", CFG.cache_dir, "spansh_fresh_*.json", False, "Spansh"),
    ("canonn_ref", "Codex reference", CANONN_CACHE_DIR, "codex_ref.json", False, "Canonn"),
    ("canonn_dump", "Species location dumps", CANONN_CACHE_DIR, "dump_*.json", False, "Canonn"),
]


def _reverse_name_map(systems: dict) -> dict[str, str]:
    """safe_key(name) -> name, for every system the app currently knows about.
    Lets a name-bearing cache filename resolve back to its real system name
    without guessing at the (lossy) safe_key transform in the other direction.
    """
    return {diskcache.safe_key(name): name for name in systems}


def _group_items(files: list[Path], stale_after_days: float,
                  names: dict[str, str] | None) -> list[dict]:
    out = []
    for f in files:
        doc = diskcache.read(f)
        if doc is None:
            continue
        item = {
            "path": f.name,
            "age_days": round(doc.age_days, 1),
            "fetched_at": doc.fetched_at,
            "stale": doc.age_days > stale_after_days,
            "approximate": doc.legacy,
        }
        if names is not None:
            key = f.stem.split("__", 1)[-1] if "__" in f.stem else f.stem
            item["name"] = names.get(key)
        out.append(item)
    out.sort(key=lambda d: -d["age_days"])
    return out


def clear_category(key: str) -> int:
    """Delete every on-disk file for one network-cache category. Returns the
    count removed. catalog.db isn't a glob-matched category — callers handle
    it separately (delete + let the next server start rebuild it, or trigger
    scripts/build_catalog.py directly)."""
    group = next((g for g in _GROUPS if g[0] == key), None)
    if group is None:
        raise KeyError(key)
    _, _, base, pattern, _, _ = group
    files = list(base.glob(pattern)) if base.exists() else []
    for f in files:
        f.unlink()
    return len(files)


def summarize(systems: dict) -> dict:
    """Age summary for every known cache category.

    `systems` is the parsed journal systems dict — used only to resolve
    name-bearing cache keys back to real system names, never to trigger a
    fetch.
    """
    names = _reverse_name_map(systems)
    stale_after = CFG.stale_after_days
    groups = []
    for key, label, base, pattern, name_bearing, source in _GROUPS:
        files = sorted(base.glob(pattern)) if base.exists() else []
        items = _group_items(files, stale_after, names if name_bearing else None)
        ages = [it["age_days"] for it in items]
        groups.append({
            "key": key,
            "label": label,
            "source": source,
            "count": len(items),
            "oldest_days": max(ages) if ages else None,
            "newest_days": min(ages) if ages else None,
            "stale_count": sum(1 for it in items if it["stale"]),
            "refreshable": name_bearing,
            "updatable": False,
            "clearable": True,
            "rebuildable": False,
            "items": items[:25],  # stalest first — a glance, not an export
        })

    catalog_db = CFG.catalog_db
    catalog_age_days = None
    if catalog_db.exists():
        catalog_age_days = round((time.time() - catalog_db.stat().st_mtime) / 86400.0, 1)
    groups.append({
        "key": "catalog_db",
        "label": "Guardian ruins, Thargoid sites, tourist beacons, GEC scenic sites",
        "source": "Canonn / GEC",
        "count": 1 if catalog_db.exists() else 0,
        "oldest_days": catalog_age_days,
        "newest_days": catalog_age_days,
        "stale_count": 0,
        "refreshable": False,
        "updatable": True,
        "clearable": True,
        "rebuildable": True,
        "items": [],
        "note": "Not a network cache — a local SQLite catalog. Update re-fetches every "
                "source live and merges in anything new, without touching the existing "
                "file. Clear and Rebuild (below) are destructive — see Danger zone.",
    })

    return {"stale_after_days": stale_after, "groups": groups}
