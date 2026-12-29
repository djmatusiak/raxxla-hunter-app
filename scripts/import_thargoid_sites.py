#!/usr/bin/env python3
"""
Import Thargoid structure sightings from Canonn's Codex API into catalog.db
as 'known but not yet personally discovered' rows.

Source: https://us-central1-canonn-api-236217.cloudfunctions.net/query/codex/ref?hierarchy=1
(found via map.canonn.tech/data/MapData-Codex.js)

That hierarchy endpoint lists every codex entry type under 'Thargoid', each
with a per-system occurrence dump CSV (SystemName,X,Y,Z,entryid,systemAddress,...).
We fetch all of them — structures (spires, barnacle matrices, shipwrecks,
devices) as well as barnacle/organism entries, since sizes are modest
(dozens to a few hundred rows each).

Usage:
    python3 scripts/import_thargoid_sites.py             # uses cached JSON
    python3 scripts/import_thargoid_sites.py --refresh    # re-download first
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
JSON_CACHE = CFG.cache_dir.parent / "raw" / "canonn_thargoid_sites_raw.json"
SCHEMA = ROOT / "scripts" / "catalog_schema.sql"

HIERARCHY_URL = "https://us-central1-canonn-api-236217.cloudfunctions.net/query/codex/ref?hierarchy=1"


def ensure_db() -> sqlite3.Connection:
    CATALOG_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(CATALOG_DB)
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.commit()
    return conn


def _get_json(url: str) -> dict:
    return json.loads(get(url))


def _get_text(url: str) -> str:
    return get(url).decode("utf-8", "replace")


def refresh_json() -> None:
    JSON_CACHE.parent.mkdir(parents=True, exist_ok=True)
    print(f"Fetching Codex hierarchy from {HIERARCHY_URL} ...")
    hierarchy = _get_json(HIERARCHY_URL)
    thargoid = hierarchy.get("Thargoid", {})

    entries = []
    for sub_class, names in thargoid.items():
        for entry_name, info in names.items():
            dump_url = info.get("dump")
            if not dump_url:
                continue
            print(f"  Downloading {entry_name} ({dump_url}) ...")
            csv_text = _get_text(dump_url)
            for line in csv_text.strip().splitlines():
                cols = [c.strip().strip('"') for c in line.split(",")]
                if len(cols) < 6:
                    continue
                try:
                    system_address = int(cols[5])
                except ValueError:
                    system_address = None
                entries.append({
                    "system_name": cols[0],
                    "system_address": system_address,
                    "entry_name": entry_name,
                    "external_id": str(info.get("entryid")),
                })

    JSON_CACHE.write_text(json.dumps(entries), encoding="utf-8")
    print(f"Saved {len(entries)} occurrences to {JSON_CACHE}")


def sync(conn: sqlite3.Connection, sites: list[dict]) -> tuple[int, int]:
    before = conn.execute("SELECT COUNT(*) FROM xeno_sites").fetchone()[0]
    for s in sites:
        conn.execute(
            """
            INSERT INTO xeno_sites (system_name, system_address, category, entry_name, external_id, source)
            VALUES (?, ?, 'Thargoid', ?, ?, 'canonn')
            ON CONFLICT(system_name, COALESCE(body, ''), entry_name, COALESCE(external_id, '')) DO NOTHING
            """,
            (s["system_name"], s["system_address"], s["entry_name"], s["external_id"]),
        )
    conn.commit()
    after = conn.execute("SELECT COUNT(*) FROM xeno_sites").fetchone()[0]
    return after - before, len(sites)


def main() -> None:
    if "--refresh" in sys.argv or not JSON_CACHE.exists():
        refresh_json()

    conn = ensure_db()
    sites = json.loads(JSON_CACHE.read_text(encoding="utf-8"))
    print(f"Loaded {len(sites)} Thargoid site occurrences")

    added, total = sync(conn, sites)
    print(f"Synced {total} sites ({added} new) into {CATALOG_DB}")
    conn.close()


if __name__ == "__main__":
    main()
