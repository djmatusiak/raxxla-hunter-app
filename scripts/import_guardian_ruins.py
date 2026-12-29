#!/usr/bin/env python3
"""
Import Guardian ruin sites from ruins.canonn.tech into catalog.db as
'known but not yet personally discovered' rows.

Source: https://ruins.canonn.tech/data/getRuinList.json
(found via ruins.canonn.tech/scripts/ruins.js -> $.get('/data/getRuinList.json'))

Usage:
    python3 scripts/import_guardian_ruins.py             # uses cached JSON
    python3 scripts/import_guardian_ruins.py --refresh    # re-download first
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
JSON_CACHE = CFG.cache_dir.parent / "raw" / "canonn_guardian_ruins_raw.json"
SCHEMA = ROOT / "scripts" / "catalog_schema.sql"

DATA_URL = "https://ruins.canonn.tech/data/getRuinList.json"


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
        body = get(DATA_URL, timeout=30)
    except OSError as e:
        print(f"ERROR: download failed ({e})")
        sys.exit(1)
    JSON_CACHE.write_bytes(body)
    print(f"Saved to {JSON_CACHE}")


def parse_ruins() -> list[dict]:
    data = json.loads(JSON_CACHE.read_text(encoding="utf-8"))
    sites = []
    for site in data["data"]["grsites"]:
        system = site.get("system") or {}
        body = site.get("body") or {}
        system_name = system.get("systemName")
        if not system_name:
            continue
        sites.append({
            "system_name": system_name,
            "body": body.get("bodyName"),
            "site_type": (site.get("type") or {}).get("type"),
            "external_id": str(site.get("siteID")),
        })
    return sites


def sync(conn: sqlite3.Connection, sites: list[dict]) -> tuple[int, int]:
    before = conn.execute("SELECT COUNT(*) FROM xeno_sites").fetchone()[0]
    for s in sites:
        conn.execute(
            """
            INSERT INTO xeno_sites (system_name, body, site_type, category, entry_name, external_id, source)
            VALUES (?, ?, ?, 'Guardian', 'Guardian Ruins', ?, 'canonn')
            ON CONFLICT(system_name, COALESCE(body, ''), entry_name, COALESCE(external_id, '')) DO NOTHING
            """,
            (s["system_name"], s["body"], s["site_type"], s["external_id"]),
        )
    conn.commit()
    after = conn.execute("SELECT COUNT(*) FROM xeno_sites").fetchone()[0]
    return after - before, len(sites)


def main() -> None:
    if "--refresh" in sys.argv or not JSON_CACHE.exists():
        refresh_json()

    conn = ensure_db()
    sites = parse_ruins()
    print(f"Parsed {len(sites)} Guardian ruin sites")

    added, total = sync(conn, sites)
    print(f"Synced {total} sites ({added} new) into {CATALOG_DB}")
    conn.close()


if __name__ == "__main__":
    main()
