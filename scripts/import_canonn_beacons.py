#!/usr/bin/env python3
"""
Import the Canonn Research community tourist/visitor beacon spreadsheet into
catalog.db as 'known but not yet personally discovered' rows.

Source: https://canonn.science/codex/tourist-and-visitor-beacons/
Sheet:  https://docs.google.com/spreadsheets/d/1eu30UyjpQrWexAglwD1Ax_GaDz4d7l8KD76kSzX4DEk
        (tab gid=0 — the raw submission log with Site Name + System columns)

Rows imported here get source='canonn' and no system_address (we don't know
it until FSS actually discovers the signal in-game). Running
extract_beacons.py afterward will upgrade any of these to source='journal'
once you've personally found them, without creating a duplicate row.

Usage:
    python3 scripts/import_canonn_beacons.py                    # uses cached CSV
    python3 scripts/import_canonn_beacons.py --refresh          # re-download first
"""

import csv
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from config import CFG  # noqa: E402
from fetch import get  # noqa: E402

CATALOG_DB = CFG.catalog_db
CSV_CACHE = CFG.cache_dir.parent / "raw" / "canonn_tourist_beacons_raw.csv"
SCHEMA = ROOT / "scripts" / "catalog_schema.sql"

SHEET_ID = "1eu30UyjpQrWexAglwD1Ax_GaDz4d7l8KD76kSzX4DEk"
SHEET_GID = "0"
SHEET_URL = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/export?format=csv&gid={SHEET_GID}"

TYPE_MAP = {"TOURIST": "TouristBeacon", "VISITOR": "VisitorBeacon"}


def ensure_db() -> sqlite3.Connection:
    CATALOG_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(CATALOG_DB)
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.commit()
    return conn


def refresh_csv() -> None:
    CSV_CACHE.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {SHEET_URL} ...")
    try:
        body = get(SHEET_URL, timeout=30)
    except OSError as e:
        print(f"ERROR: download failed ({e})")
        sys.exit(1)
    CSV_CACHE.write_bytes(body)
    print(f"Saved to {CSV_CACHE}")


def parse_rows() -> list[dict]:
    with open(CSV_CACHE, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))

    header_idx = next(i for i, r in enumerate(rows) if r[1:3] == ["No.", "Site Name"])
    beacons = []
    for r in rows[header_idx + 1:]:
        if len(r) < 6:
            continue
        signal_name, system_name, canonn_type = r[2].strip(), r[3].strip(), r[5].strip()
        if not signal_name or not system_name:
            continue
        beacons.append({
            "signal_name": signal_name,
            "system_name": system_name,
            "signal_type": TYPE_MAP.get(canonn_type, "TouristBeacon"),
        })
    return beacons


def sync(conn: sqlite3.Connection, beacons: list[dict]) -> tuple[int, int]:
    before = conn.execute("SELECT COUNT(*) FROM tourist_beacons").fetchone()[0]
    for b in beacons:
        # Never overwrite a row we've personally confirmed in-game (source='journal').
        conn.execute(
            """
            INSERT INTO tourist_beacons (system_name, signal_name, signal_type, source)
            VALUES (?, ?, ?, 'canonn')
            ON CONFLICT(system_name, signal_name) DO NOTHING
            """,
            (b["system_name"], b["signal_name"], b["signal_type"]),
        )
    conn.commit()
    after = conn.execute("SELECT COUNT(*) FROM tourist_beacons").fetchone()[0]
    return after - before, len(beacons)


def main() -> None:
    if "--refresh" in sys.argv or not CSV_CACHE.exists():
        refresh_csv()

    conn = ensure_db()
    beacons = parse_rows()
    print(f"Parsed {len(beacons)} beacons from Canonn spreadsheet")

    added, total = sync(conn, beacons)
    print(f"Synced {total} beacons ({added} new) into {CATALOG_DB}")

    total_rows, visited_rows, canonn_only = conn.execute(
        "SELECT COUNT(*), SUM(visited), SUM(source = 'canonn') FROM tourist_beacons"
    ).fetchone()
    print(f"Catalog now has {total_rows} beacons total: {visited_rows or 0} visited, "
          f"{canonn_only or 0} known but not yet personally discovered")
    conn.close()


if __name__ == "__main__":
    main()
