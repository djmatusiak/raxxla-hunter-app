# Data sources

Three layers, in order of cost. Understanding which number comes from where explains every apparent
"discrepancy" in the UI.

## 1. Your journals (local, free, live)

Parsed by [parser.py](../parser.py) from every `Journal.*.log` in the Steam/Proton prefix. A 2-second
background watcher re-parses on change and pushes a Server-Sent Event to the browser.

**Recovered visited cache:** journals only reach back to when collection began; the full history is
read from the game's binary `VisitedStarsCache.dat` (auto-located under the Proton `AppData/Local`
prefix, synced from Frontier's servers) and unioned with the legacy `visited_cache.csv`. Every id64 is
decoded to coordinates **offline** by `id64.decode_coords()` (no EDSM call; verified against 2,910
ground-truth systems), so older treks and never-uploaded "lost ids" both map and distance-score.
Names for journal-less visits are recovered from a local id64→name map (`data/id64_names.json`,
Spansh-harvested), then by **offline procedural generation** (`procgen.py`, wrapping the vendored EDTS
`pgnames` reference impl in `vendor/edtslib`) for never-uploaded lost ids — no database can hold them,
but Elite's names are deterministic from position. Combined coverage ~99%. The generator refuses
hand-authored regions (where it could be wrong) rather than risk a bad name; those stay `[unmapped]`.
Generated names are flagged `generated_name`. Verified: 98.8% exact vs 2,910 ground-truth systems.

**Per-body tracking** (`bodies` dict on each system record):
- `was_discovered` / `was_mapped` — `False` = you were first (locked from the chronologically first `Scan`)
- `mapped` — you completed a DSS surface map (`SAAScanComplete`)
- `footfall` — you disembarked on the surface (`Disembark`)
- `biological_count`, `genera_present`, per-genus `organic` Log/Sample/Analyse progress
- `distance_ls`, `terraform`, `star_type` / `planet_class`

**Per-system:** visits, FSS state, `first_discovery`, star/planet tallies, codex, signals, bio roll-up.

## 2. EDSM (per-system, on click, cached indefinitely)

- `/api-v1/system` — coords, allegiance, population, primary star, permit
- `/api-system-v1/bodies` — per-body detail incl. **`discovery.commander`** (who first logged it)

EDSM has a journal-submission API and **backfills from your journal history**, so tools like
EDDiscovery keep it complete even for systems you explored offline. This is why EDSM credits your
first-discoveries reliably.

**Discovery flags:** the Spansh endpoint joins EDSM's `discovery.commander` against your commander
name (case-insensitive) to flag bodies you first-logged (`★ yours`, `my_discoveries`).

## 3. Spansh (on demand, cached indefinitely)

- **`/api/systems/search`** (POST, ≤500/page) — bulk, spatial. Returns `updated_at` (freshness),
  `body_count` (honk total), a `bodies` list with per-body **scan/mapping values**. Used by the sweep
  and coverage audit.
- **`/api/dump/<id64>`** — full system: per-body **signals** (`$SAA_SignalType_Biological;` etc.) and
  **genuses**. Used by the system modal + System Info.

Spansh ingests **live EDDN only** — no journal backfill, no per-commander upload. So anything explored
with no live uploader running is **missing from Spansh** even though EDSM has it. This is the gap the
[Upload Coverage](features.md#upload-coverage) tab audits.

> **Barycentres:** the Spansh *dump* lists invisible mass-centre points of multi-star systems as
> "bodies"; the *search* API and the game's honk do not. The code filters `type == "Barycentre"` so
> body counts stay consistent (otherwise "recorded" can exceed the honk).

### Why three body counts can disagree
For a given system you might see honk=6, Spansh=5, EDSM=4. None is wrong — they measure different
things: the **honk** is the game's ground-truth total; **EDSM** and **Spansh** are independent
databases holding whatever contributors uploaded. `no data = honk − Spansh-recorded`.

## EDDN (the pipe, not a queryable source)

[EDDN](https://eddn.edcd.io/) is the real-time firehose that feeds Spansh (and EDSM/Inara). You don't
query it — tools like **EDDiscovery** broadcast your live journal events to it. Key facts:

- It's **live-only**: uploaders broadcast events as the game writes them and do **not** replay old
  journals. There's no per-commander bulk upload, and stale/historical data isn't the intended use.
- So the only way to get an offline-explored system onto Spansh is to **revisit and re-scan it live**
  with EDDiscovery running. The fresh `Scan` events broadcast normally and land on Spansh.
- EDSM is the exception — it *does* accept journal-history backfill via its own API.

## Caching

All external responses are disk-cached under `cache/edsm/` with **no expiry** — a cached document is served at any age, and only an explicit refresh refetches it ([diskcache.py](../diskcache.py)):

| File pattern | Source |
|---|---|
| `sphere_slice__<centre>__<from>-<to>.json` | EDSM sphere-systems, one slice of distance (sweep) |
| `sphere__<centre>__<radius>.json` | A whole EDSM sphere: the colonisation claim check, and sweeps saved before slices. The sweep cuts the latter into slices on first use, keeping their age |
| `spansh_fresh_slice__<centre>__<from>-<to>.json` | Spansh freshness+coverage index for one slice (sweep) |
| `spansh_fresh__<centre>__<radius>.json` | The same, saved before slices; cut up along with its sphere |
| `sys__<name>.json` / `bodies__<name>.json` | EDSM per-system / per-body |
| `spanshsearch__<name>.json` / `spanshdump__<id64>.json` | Spansh search / dump |
| `state/manual_resolved.json` | Your "mark complete" overrides ([resolved.py](../resolved.py)) |

Repeat operations at the same parameters are pure local work. All fetches use short timeouts, an
identifying User-Agent, and degrade gracefully (a Spansh/EDSM outage just drops that enrichment).

Cache filenames are a readable slug of the system/label name plus a stable digest
([diskcache.py](../diskcache.py)`.safe_key`) — the slug alone isn't collision-safe (punctuation
collapses to `_`, names past 100 chars truncate), so two distinct names could otherwise map to the
same file and silently serve one system's cached data under another's name.

Every read that constructs a `safe_key()` path also checks the pre-digest filename
(`legacy_safe_key()`) via `diskcache.read_migrating()`, and copies a legacy hit forward to the new
name. Without this, adding the digest suffix would have orphaned every cache file written before the
change — a cache-only read finding nothing where real data sits on disk, which either fails closed or
forces the exact unwanted network call the frugality rule exists to prevent. The legacy file is left
in place after migrating (harmless leftover, not deleted); only the new name is ever written to going
forward. A failed migration write (read-only filesystem, full disk) still serves the legacy document —
a failed write must not turn a genuine cache hit into a reported miss.

**A legacy hit is not automatically trusted.** The whole reason for the digest is that two distinct
names could have collided under the old slug-only key, so `read_migrating()` takes an optional
`verify(value) -> bool` — called on the legacy payload before it's served or migrated. Every EDSM/Spansh
per-system cache verifies the payload's own `name` field echoes the requested name; the sphere caches
verify a returned row matches the requested name or coordinates. **A cached `None` or an empty sphere
list is rejected too, not treated as safe** — either is itself an assertion ("this exact name/center was
checked and had nothing"), and serving it for a different, legacy-key-colliding request would silently
promote that request from unchecked to confirmed-absent, which this app must never do. If verification
fails, the read reports a miss — same as "unchecked, needs an explicit fetch" — rather than risk serving
one system's data (or worse, one system's *absence*) under another's name. The Spansh freshness index
(`spansh_fresh__`) skips legacy fallback entirely: its payload is a bare `{id64: facts}` map with no name
or coordinates anywhere in it to verify
against, so per the same rule it cold-starts once rather than blindly trusting an unverifiable hit.

## Network gateway

Every live request — EDSM, Spansh, Canonn — passes through [net_gateway.py](../net_gateway.py), the
only module allowed to call `urllib.request.urlopen`. It doesn't decide *whether* a call happens (each
call site's own cache-read + explicit-fetch check still owns that, exactly as described above); it owns
the wire once a call site has already decided to reach out: a per-provider throttle floor, and a
200-entry in-memory log of every attempt — success or failure — visible at `GET /api/net-audit`. The
log is a live-session diagnostic, not a persisted record: it resets on restart.

It also refuses, before anything is sent: any provider switched off in config (`network_enabled = false`
covers all of them, Canonn included), any address that isn't https, and any provider that answered 429
(or 503 with `Retry-After`) until that wait is over (60 s if it doesn't say, an hour at most). Two things
don't use the gateway but obey the same kill switch: the catalog importers (`scripts/build_catalog.py`,
`curl`) and the EDDN carrier watch, which connects only while a tracked commander has a linked carrier.

## Candidate scoring

[scoring.py](../scoring.py) weights each system against Dark Wheel breadcrumbs:

| Breadcrumb | Weight |
|---|---:|
| Binary neutron pair | 50 |
| Old Worlds Cluster member | 40 |
| Within 100 LY of Sol | 20 |
| Black hole present | 12 |
| Within 500 LY of Sol | 10 |
| Earth-like world | 10 |
| Single neutron / Ammonia world | 8 |
| Codex entry | up to 15 (3×hits) |
| Unresolved interesting USS | 5 |
| Multiple barycentres | 4 |
| Beyond-500 distance tier | 3 |
| Needs revisit (honked, not fully FSS) | 2 |

Far-away null-score systems are filtered to reduce noise. Unvisited EDSM-known systems in a sweep are
scored against a synthesised record so location breadcrumbs still flag.
