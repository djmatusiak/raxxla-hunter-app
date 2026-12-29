-- catalog.db schema. Single source of truth for every scripts/import_*.py
-- and extract_beacons.py — each calls ensure_db() which runs this file with
-- CREATE TABLE/INDEX IF NOT EXISTS, so it's safe to apply to a brand-new
-- file or an existing one. Tracked in git: this is structure, not data —
-- catalog.db itself stays untracked (its `visited` flags are per-commander).

CREATE TABLE IF NOT EXISTS xeno_sites (
    id INTEGER PRIMARY KEY,
    system_name TEXT NOT NULL,
    system_address INTEGER,
    body TEXT,                         -- Guardian only
    site_type TEXT,                    -- Guardian ruin layout (Alpha/Beta/Gamma/...), null for Thargoid
    category TEXT NOT NULL,            -- 'Guardian' | 'Thargoid'
    entry_name TEXT NOT NULL,          -- 'Guardian Ruins' or specific Thargoid structure name
    external_id TEXT,                  -- source's own site/entry id, for reference
    source TEXT NOT NULL DEFAULT 'canonn',

    visited BOOLEAN NOT NULL DEFAULT 0,
    visited_at TEXT,

    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- SQLite's UNIQUE treats NULL as distinct from every other NULL, and `body`
-- is always NULL for Thargoid rows (Guardian-only column) — a plain
-- UNIQUE(system_name, body, entry_name, external_id) constraint therefore
-- never dedups Thargoid sites at all. COALESCE to '' first so two NULLs
-- compare equal.
CREATE UNIQUE INDEX IF NOT EXISTS idx_xeno_sites_unique ON xeno_sites (
    system_name, COALESCE(body, ''), entry_name, COALESCE(external_id, '')
);

CREATE TABLE IF NOT EXISTS tourist_beacons (
    id INTEGER PRIMARY KEY,
    system_name TEXT NOT NULL,
    system_address INTEGER,            -- null until personally discovered in-game
    signal_name TEXT NOT NULL,
    signal_type TEXT NOT NULL DEFAULT 'TouristBeacon',
    -- 'journal' = personally discovered via FSS in-game
    -- 'canonn'  = known from the community spreadsheet, not yet personally found
    source TEXT NOT NULL DEFAULT 'journal',
    first_discovered_at TEXT,          -- null for canonn-only rows

    visited BOOLEAN NOT NULL DEFAULT 0,
    visited_at TEXT,

    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),

    UNIQUE (system_name, signal_name)
);

CREATE TABLE IF NOT EXISTS scenic_sites (
    id INTEGER PRIMARY KEY,
    gec_id INTEGER NOT NULL UNIQUE,    -- GEC's own site id, stable for re-sync
    system_name TEXT NOT NULL,
    system_address INTEGER,            -- id64, matches journal SystemAddress
    name TEXT NOT NULL,
    category TEXT NOT NULL,            -- GEC 'type', e.g. 'Notable Stellar Phenomena'
    region TEXT,
    distance_from_sol REAL,
    summary TEXT,
    poi_url TEXT,
    source TEXT NOT NULL DEFAULT 'gec',
    avg_stars REAL,
    votes INTEGER,
    rare INTEGER DEFAULT 0,

    visited BOOLEAN NOT NULL DEFAULT 0,
    visited_at TEXT,

    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS background_sites (
    id INTEGER PRIMARY KEY,
    system_name TEXT NOT NULL,
    body TEXT,
    site_id TEXT,                      -- Canonn site code, e.g. 'KPX-663-A'; null if uncoded
    category TEXT NOT NULL,            -- 'site' | 'memorial' (source table on the Canonn page)
    notes TEXT NOT NULL,               -- e.g. 'Generation Ship Odysseus', 'Pilots'' Memorial'
    source TEXT NOT NULL DEFAULT 'canonn',

    visited BOOLEAN NOT NULL DEFAULT 0,
    visited_at TEXT,

    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Same NULL-vs-NULL pitfall as xeno_sites: `body` is optional here too.
CREATE UNIQUE INDEX IF NOT EXISTS idx_background_sites_unique ON background_sites (
    system_name, COALESCE(body, ''), notes
);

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
