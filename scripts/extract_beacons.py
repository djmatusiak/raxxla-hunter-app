#!/usr/bin/env python3
"""
Extract tourist beacon signals from Elite Dangerous journal files and sync
them into the hunt catalog (catalog.db).

The journal never records which beacon was scanned or its message text —
only that FSSSignalDiscovered saw one (with a name) and that DataScanned
later fired (generic, no name). This script populates/refreshes the
per-system beacon list from FSSSignalDiscovered; visited tagging happens
by hand via the checklist page (scripts/serve_beacons.py).

Run scripts/import_canonn_beacons.py first (or after) to seed the catalog
with beacons known from the community spreadsheet but not yet personally
discovered in-game.

Usage:
    python3 scripts/extract_beacons.py
"""

import glob
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
SCHEMA = ROOT / "scripts" / "catalog_schema.sql"
# Resolved per-install like everything else — see config.py.
sys.path.insert(0, str(ROOT))
from config import CFG  # noqa: E402

CATALOG_DB = CFG.catalog_db
JOURNAL_DIR = CFG.journal_dir or Path("/nonexistent/elite-journals")


def ensure_db() -> sqlite3.Connection:
    CATALOG_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(CATALOG_DB)
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.commit()
    return conn


TRACKED_SIGNAL_TYPES = {"TouristBeacon", "Generic"}


def scan_journals() -> list[dict]:
    beacons = {}
    for path in sorted(glob.glob(str(JOURNAL_DIR / "Journal.*.log"))):
        with open(path, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                line = line.strip()
                if '"event":"FSSSignalDiscovered"' not in line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                signal_type = ev.get("SignalType")
                signal_name = ev.get("SignalName", "")
                if signal_type not in TRACKED_SIGNAL_TYPES:
                    continue
                # Generic signals include ships/fixed-events with tokenized
                # names (e.g. "$FIXED_EVENT_CAPSHIP;") — not lore POIs, skip.
                if signal_type == "Generic" and signal_name.startswith("$"):
                    continue
                key = (ev["SystemAddress"], signal_name)
                if key not in beacons or ev["timestamp"] < beacons[key]["first_discovered_at"]:
                    beacons[key] = {
                        "system_address": ev["SystemAddress"],
                        "signal_name": signal_name,
                        "signal_type": signal_type,
                        "first_discovered_at": ev["timestamp"],
                    }
    return list(beacons.values())


def resolve_system_names(conn: sqlite3.Connection, addresses: set[int]) -> dict[int, str]:
    names = {}
    for path in sorted(glob.glob(str(JOURNAL_DIR / "Journal.*.log"))):
        with open(path, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if '"StarSystem"' not in line or '"SystemAddress"' not in line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                addr = ev.get("SystemAddress")
                if addr in addresses and addr not in names:
                    names[addr] = ev["StarSystem"]
        if len(names) == len(addresses):
            break
    return names


def sync(conn: sqlite3.Connection, beacons: list[dict]) -> tuple[int, int]:
    addresses = {b["system_address"] for b in beacons}
    system_names = resolve_system_names(conn, addresses)

    before = conn.execute("SELECT COUNT(*) FROM tourist_beacons").fetchone()[0]
    for b in beacons:
        system_name = system_names.get(b["system_address"], "Unknown")
        # Upgrades a Canonn-only placeholder row to 'journal' (personally
        # confirmed) if one exists for this system+name; inserts fresh otherwise.
        conn.execute(
            """
            INSERT INTO tourist_beacons (system_name, system_address, signal_name, signal_type, source, first_discovered_at)
            VALUES (?, ?, ?, ?, 'journal', ?)
            ON CONFLICT(system_name, signal_name) DO UPDATE SET
                system_address = excluded.system_address,
                signal_type = excluded.signal_type,
                source = 'journal',
                first_discovered_at = COALESCE(MIN(first_discovered_at, excluded.first_discovered_at), excluded.first_discovered_at)
            """,
            (system_name, b["system_address"], b["signal_name"], b["signal_type"], b["first_discovered_at"]),
        )
    conn.commit()
    after = conn.execute("SELECT COUNT(*) FROM tourist_beacons").fetchone()[0]
    return after - before, len(beacons)


def _normalize(name: str) -> str:
    """Loose match key: lowercase, curly quotes/punctuation stripped."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def reconcile_background_sites(conn: sqlite3.Connection) -> int:
    """Some journal-discovered Generic signals (e.g. Pilots' Memorial,
    Memorial - The Second Thargoid War) describe the same physical site as a
    row Canonn's importer already seeded into background_sites under
    slightly different punctuation. Mirror visited/source state across so
    the same site isn't shown as both 'done' and 'not yet found'.
    """
    confirmed = conn.execute(
        "SELECT system_name, signal_name, visited, visited_at FROM tourist_beacons "
        "WHERE signal_type = 'Generic' AND source = 'journal'"
    ).fetchall()
    candidates = conn.execute(
        "SELECT id, system_name, notes FROM background_sites WHERE source = 'canonn'"
    ).fetchall()

    by_system = {}
    for site_id, system_name, notes in candidates:
        by_system.setdefault(system_name, []).append((site_id, notes))

    updated = 0
    for system_name, signal_name, visited, visited_at in confirmed:
        key = _normalize(signal_name)
        for site_id, notes in by_system.get(system_name, []):
            if _normalize(notes) == key:
                conn.execute(
                    "UPDATE background_sites SET source = 'journal', visited = ?, visited_at = ?, "
                    "updated_at = datetime('now') WHERE id = ?",
                    (visited, visited_at, site_id),
                )
                updated += 1
    conn.commit()
    return updated


def main() -> None:
    conn = ensure_db()
    beacons = scan_journals()
    print(f"Found {len(beacons)} distinct tourist beacon signals in journals")

    inserted, total = sync(conn, beacons)
    print(f"Synced {total} beacons ({inserted} new) into {CATALOG_DB}")

    total_rows, visited_rows = conn.execute(
        "SELECT COUNT(*), SUM(visited) FROM tourist_beacons"
    ).fetchone()
    print(f"Catalog now has {total_rows} beacons, {visited_rows or 0} tagged visited")

    reconciled = reconcile_background_sites(conn)
    if reconciled:
        print(f"Reconciled {reconciled} background site(s) with matching journal discoveries")

    conn.close()


if __name__ == "__main__":
    main()
