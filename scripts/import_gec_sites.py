#!/usr/bin/env python3
"""
Import the community Galactic Exploration Catalog (GEC, edastro.com) into
catalog.db — nebulae, notable stellar phenomena, sights and scenery, etc.

Unlike the other imports, these aren't investigation leads; they're
worth-seeing waypoints useful for planning stopovers en route to real
targets. GEC's id64 matches the journal's SystemAddress, so a future
reconciliation pass (like extract_beacons.py does for tourist_beacons)
could mark these visited automatically from journal history.

Source: https://edastro.com/gec/json/all

Usage:
    python3 scripts/import_gec_sites.py             # uses cached JSON
    python3 scripts/import_gec_sites.py --refresh     # re-download first
"""

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from config import CFG  # noqa: E402
from fetch import get  # noqa: E402

CATALOG_DB = CFG.catalog_db
JSON_CACHE = CFG.cache_dir.parent / "raw" / "gec_all_raw.json"
VISITED_SYSTEMS = ROOT / "data" / "visited_systems.json"
SCHEMA = ROOT / "scripts" / "catalog_schema.sql"

DATA_URL = "https://edastro.com/gec/json/all"


def ensure_db() -> sqlite3.Connection:
    CATALOG_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(CATALOG_DB)
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.commit()
    return conn


def refresh_json() -> None:
    JSON_CACHE.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {DATA_URL} ...")
    try:
        body = get(DATA_URL, timeout=60)
    except OSError as e:
        print(f"ERROR: download failed ({e})")
        sys.exit(1)
    JSON_CACHE.write_bytes(body)
    print(f"Saved to {JSON_CACHE}")


def parse_sites() -> list[dict]:
    data = json.loads(JSON_CACHE.read_text(encoding="utf-8"))
    sites = []
    for d in data:
        if not d.get("name") or not d.get("galMapSearch"):
            continue
        sites.append({
            "gec_id": d["id"],
            "system_name": d["galMapSearch"],
            "system_address": d.get("id64"),
            "name": d["name"],
            "category": d.get("type") or "Uncategorized",
            "region": d.get("region"),
            "distance_from_sol": d.get("solDistance"),
            "summary": d.get("summary"),
            "poi_url": d.get("poiUrl"),
            # The community's own notability verdict — this is what makes GEC a
            # curated catalogue rather than a raw list, and the app was dropping
            # it. avg_stars is the 1–5 mean; votes is how settled that is; rare
            # is the staff "genuinely rare" flag.
            "avg_stars": d.get("avgStars"),
            "votes": d.get("votes"),
            "rare": 1 if d.get("rare") else 0,
        })
    return sites


def _ensure_rating_columns(conn: sqlite3.Connection) -> None:
    """Add the community-rating columns if an older schema lacks them."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(scenic_sites)")}
    for col, decl in (("avg_stars", "REAL"), ("votes", "INTEGER"),
                      ("rare", "INTEGER DEFAULT 0")):
        if col not in have:
            conn.execute(f"ALTER TABLE scenic_sites ADD COLUMN {col} {decl}")
    conn.commit()


def sync(conn: sqlite3.Connection, sites: list[dict]) -> tuple[int, int]:
    _ensure_rating_columns(conn)
    before = conn.execute("SELECT COUNT(*) FROM scenic_sites").fetchone()[0]
    for s in sites:
        conn.execute(
            """
            INSERT INTO scenic_sites
                (gec_id, system_name, system_address, name, category, region,
                 distance_from_sol, summary, poi_url, avg_stars, votes, rare, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'gec')
            ON CONFLICT(gec_id) DO UPDATE SET
                system_name = excluded.system_name,
                system_address = excluded.system_address,
                category = excluded.category,
                region = excluded.region,
                distance_from_sol = excluded.distance_from_sol,
                summary = excluded.summary,
                poi_url = excluded.poi_url,
                avg_stars = excluded.avg_stars,
                votes = excluded.votes,
                rare = excluded.rare,
                updated_at = datetime('now')
            """,
            (s["gec_id"], s["system_name"], s["system_address"], s["name"], s["category"],
             s["region"], s["distance_from_sol"], s["summary"], s["poi_url"],
             s["avg_stars"], s["votes"], s["rare"]),
        )
    conn.commit()
    after = conn.execute("SELECT COUNT(*) FROM scenic_sites").fetchone()[0]
    return after - before, len(sites)


def reconcile_visited(conn: sqlite3.Connection) -> int:
    """Cross-reference against the commander's full visited-systems history
    (data/visited_systems.json, built from VisitedStarsCache.dat) — GEC's
    id64 is the same value as the journal's SystemAddress. A scenic site is
    a system-level waypoint, so having jumped into the system counts as
    'found' even without a dedicated scan/beacon event.
    """
    if not VISITED_SYSTEMS.exists():
        print(f"Skipping visited-system reconciliation: {VISITED_SYSTEMS} not found")
        return 0
    visited_ids = {s["id64"] for s in json.loads(VISITED_SYSTEMS.read_text(encoding="utf-8"))}

    candidates = conn.execute(
        "SELECT id, system_address FROM scenic_sites WHERE visited = 0 AND system_address IS NOT NULL"
    ).fetchall()
    updated = 0
    for site_id, system_address in candidates:
        if system_address in visited_ids:
            conn.execute(
                "UPDATE scenic_sites SET visited = 1, visited_at = datetime('now'), "
                "updated_at = datetime('now') WHERE id = ?",
                (site_id,),
            )
            updated += 1
    conn.commit()
    return updated


def main() -> None:
    if "--refresh" in sys.argv or not JSON_CACHE.exists():
        refresh_json()

    conn = ensure_db()
    sites = parse_sites()
    print(f"Parsed {len(sites)} scenic sites from GEC")

    added, total = sync(conn, sites)
    print(f"Synced {total} sites ({added} new) into {CATALOG_DB}")

    reconciled = reconcile_visited(conn)
    if reconciled:
        print(f"Marked {reconciled} scenic site(s) visited from your journal history")

    conn.close()


if __name__ == "__main__":
    main()
