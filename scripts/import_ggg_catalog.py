#!/usr/bin/env python3
"""
Import the community Green Gas Giant catalog (edGGG) into catalog.db.

Green Gas Giants are a rendering bug, not a body class: an oversight in the
gas-giant colour algorithm leaves certain planets at the default bright green.
Because they are *not* a distinct class, **no Scan field identifies one**. The
only direct journal trace is a CodexEntry — and even that is missing for the
water-based-life variant, whose codex slot is bugged. Most can be *predicted*
from Scan density and temperature (ggg_predict.py); this catalog is what
commanders have actually reported, which is what a prediction is checked against.

That makes GGGs a pure collection target: 66 known in the whole galaxy, each
individually named and photographed by the community.

Source: https://github.com/ed-ggg/edggg  (the site behind ed-ggg.github.io)
Raw snapshot lives in data/raw/ggg_catalog.json — scraped, then imported here,
so the app itself never touches the network.

Usage:
    python3 scripts/import_ggg_catalog.py
"""

import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from config import CFG  # noqa: E402

CATALOG_DB = CFG.catalog_db
# Your own copy beside your saves first: an installed app doesn't come with the list.
RAW = next((p for p in (CFG.library_dir / "ggg_catalog.json", CFG.data_dir / "raw" / "ggg_catalog.json") if p.is_file()), None)

SCHEMA = """
CREATE TABLE IF NOT EXISTS green_gas_giants (
    id                INTEGER PRIMARY KEY,
    ggg_number        INTEGER,
    body_name         TEXT NOT NULL,
    system_name       TEXT NOT NULL,
    ggg_class         TEXT,
    temperature_k     REAL,
    mass              TEXT,
    gravity           TEXT,
    radius            TEXT,
    discovered_by     TEXT,
    discovered_date   TEXT,
    community_name    TEXT,
    source            TEXT DEFAULT 'edGGG',
    UNIQUE(body_name)
);
CREATE INDEX IF NOT EXISTS idx_ggg_system ON green_gas_giants(system_name);
"""

# A procedural body name is "<Sector> <XX-Y> <mass><n1>[-<n2>]" followed by the
# body designator. Splitting there gives us the system to match on.
_PROC = re.compile(r"^(.*?\s[A-Z]{2}-[A-Z]\s[a-h]\d+(?:-\d+)?)\s+(.+)$")
# Catalogue names ("Ngalu 2", "Artumes AB 2") — strip a trailing body suffix.
_NAMED = re.compile(r"^(.*?)\s+(?:[A-Z]{1,3}\s+)?\d+(?:\s+[a-z])?$")


def split_body(body: str) -> tuple[str, str]:
    """('Shaulai DL-P d5-274 7') -> ('Shaulai DL-P d5-274', '7')."""
    m = _PROC.match(body)
    if m:
        return m.group(1), m.group(2)
    m = _NAMED.match(body)
    if m and m.group(1):
        return m.group(1), body[len(m.group(1)):].strip()
    return body, ""


def main() -> int:
    if not RAW:
        print("no green gas giant list here; the predictor works without it")
        return 0
    records = json.loads(RAW.read_text(encoding="utf-8"))

    conn = sqlite3.connect(CATALOG_DB)
    conn.executescript(SCHEMA)

    added = skipped = 0
    for r in records:
        body = (r.get("body") or "").strip()
        cls = (r.get("ggg_class") or "").strip()
        if not body or not cls:
            skipped += 1
            continue
        # "Water World" is the catalog's own easter-egg entry, not a real GGG.
        if cls == "Water World":
            skipped += 1
            continue
        system, _ = split_body(body)
        conn.execute(
            """INSERT OR REPLACE INTO green_gas_giants
               (ggg_number, body_name, system_name, ggg_class, temperature_k,
                mass, gravity, radius, discovered_by, discovered_date,
                community_name, source)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,'edGGG')""",
            (r.get("number"), body, system, cls, r.get("temperature_k"),
             r.get("mass"), r.get("gravity"), r.get("radius"),
             r.get("discovered_by"), r.get("discovered_date"),
             r.get("community_name")))
        added += 1

    conn.commit()
    total = conn.execute("SELECT COUNT(*) FROM green_gas_giants").fetchone()[0]
    print(f"imported {added}, skipped {skipped} — {total} green gas giants in catalog.db")
    for cls, n in conn.execute(
            "SELECT ggg_class, COUNT(*) FROM green_gas_giants "
            "GROUP BY ggg_class ORDER BY COUNT(*) DESC"):
        print(f"   {cls:<22} {n}")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
