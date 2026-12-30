# API reference

All routes served from `http://127.0.0.1:8765`. JSON unless noted.

## Core / summary

| Method | Path | Returns |
|---|---|---|
| GET | `/` | Static dashboard |
| GET | `/api/summary` | Commander, **`current_system`**, **`you`** (your ship's `{name, star_pos, dist_from_sol}`) + **`carrier`** (fleet carrier `{callsign, name, system, star_pos, dist_from_sol}` — from CarrierJump/CarrierLocation/CarrierStats), journal-dir status, totals (jumps, systems, honked, fully-FSS, anomaly/codex counts, event-type counts) |
| POST | `/api/refresh` | Force re-parse, returns fresh summary |
| GET | `/api/version` | State version (bumped on journal change) |
| GET | `/api/events` | Server-Sent Events — `change` on journal mutation, heartbeat every 15s. Also the tab-open signal for auto-stop: the connection count backs the idle watchdog that drops the server to `standby.py` once it's been at zero for `auto_stop_idle_minutes` (config, default 2; `0` disables) |

## Systems & exploration

| Method | Path | Returns |
|---|---|---|
| GET | `/api/jumps` | All FSDJump / CarrierJump events |
| GET | `/api/systems?limit=N` | Top-N ranked candidate systems |
| GET | `/api/galaxy` | Full visited footprint (journal + recovered cache) with coords + score + `poi_kinds[]` (Canonn/GEC catalog badges) + `region` + `powerplay` (null, or `{power, state, seen_at, reinforced, undermined, race: [[power, 0 to 1]], leading: [powers past 30%]}` as last seen) — powers the map |
| GET | `/api/map-places` | Systems with something waiting: `{places[] {name, star_pos, region, pushes[], jobs[], open[], missions[], orders[], faction}, missing[], asked, hidden_jobs, connected, site, power}`. `power` is the one you're pledged to. `open` are jobs you could take; `hidden_jobs` counts open ones whose system Lighthouse doesn't give out. `missing` has no known position; `asked` counts those EDSM didn't have either. No network |
| POST | `/api/map-places/find` | Asks EDSM where the `missing` ones are, 50 to a request, and returns the same as above |
| GET | `/api/system/<name>` | Full per-system record + **`channels`** (three independent scores: `exploration.{value,notes}` · `notable.{score,findings[]}` from rarity_detectors · `anomaly.{score,flags[]}` Raxxla-relevant — never blended). Bodies (per-body `was_discovered`/`was_mapped`/`mapped`/`footfall`/`landable`, physical `atmosphere`/`volcanism`/`gravity`/`temperature`/`surface_pressure`/`mass_em`/`radius`, `rings[]`, `biological_count`/`geological_count`, `geological_signals` (specific type per name, from `CodexEntry` — count only until then), `genera_present` (also carries the biological Brain Tree/Crystalline Shards/Bark Mound/Amphora Plant harvest genera — see `body_features.py`), `materials[]` (`{name, percent, grade}`, exact from the `Scan` event's own `Materials[]`, no DSS/landing needed), `other_signals` (Thargoid/Guardian/Human/hotspot surface signals from `FSSBodySignals`/`SAASignalsFound`), **orbital geometry** (`semi_major`/`orbital_period`/`eccentricity`/`mean_anomaly`/`periapsis`/`parents` — for the orrery), `organic`), scans, **classified+deduped `signals` + `signal_summary`** (each signal: first sighting `timestamp`, latest `last_seen`, `times_seen`; carriers add `my_carrier`, `carrier_of` (the commander linked to it in Contacts), `carrier_tracked` and `my_squadron`), `notables` (`thargoid`/`guardian`/`phenomena` flags + mineral `hotspots[]`), codex, `investigated_uss`, `alien_materials`, `surface_pois` (landed non-human/Guardian/phenomena sites with `body`/`lat`/`lon`/`label`/`kind`/`timestamp`/`last_seen`), barycentres, `first_discovery`, bio totals, **`canonn_sites[]`** (community-catalogued POIs: `{kind, label, body, detail, url, category, region, gec_id, stars, votes, rare}` — `category`/`region`/`gec_id`/`stars`/`votes`/`rare` populated only for `kind: "scenic"` GEC sites) |
| GET | `/api/system/<name>/globe` | Planets with something to pin ([body_globe.py](../body_globe.py)): `bodies[]`, each with `name`, `type`, `radius_m`, `atmosphere`, `gravity_g`, `temperature_k`, `locations`, `deposits[]` (`uid`, `lat`, `lon`, `outline`, `rigs[]`, `tons`) and `landings[]` (`lat`, `lon`, `near`, `bio[]`, `times`, `first`, `last`). **404** for a system you haven't visited |
| GET | `/api/anomalies?type=…` | Anomaly stream, optional type filter, capped 500 |
| GET | `/api/naming-anomalies` | **Hand-placed** system names (curated labels matching no procedural/catalogue convention — Delphi's engine name is `Synuefe IU-M d8-N`) → `{systems[], total, deep}`, each `{name, system_address, dist_from_sol, underlay, visited, in_dump}`, deepest-first. Local |
| GET | `/api/server` | Which image is running → `{mode, pid, started_at, uptime, host, port, controls, …}`. Served by **both** `app.py` (`mode: "running"`) and `standby.py` (`mode: "standby"`), so one poller drives start, stop and restart. **`started_at` is the restart witness** — `execv` keeps the pid, so a pid comparison can never see a restart, and "does it answer" is satisfied by the old image still serving. Local |
| POST | `/api/server/restart` | Re-exec `app.py`, picking up Python changes on disk. **Gated twice**: refused unless `host` is a loopback bind *and* the caller is on this machine *and* the request carries `X-Raxxla-Control: 1` (a cross-origin page can POST to 127.0.0.1, but cannot set a custom header without a preflight this app never answers). Seals inherited fds first — werkzeug marks its listening socket inheritable for its own reloader, and the new image would otherwise lose the port to itself. Returns before exec'ing; the client polls for a newer `started_at`, then reloads |
| POST | `/api/server/stop` | Exec into `standby.py` — the launch page — rather than exiting. Same gate. Frees everything the app had parsed (113 MB → 31 MB measured) while keeping the port held, so the browser has something to press Start on. An earlier `os._exit(0)` version stranded the tab with no way back |
| POST | `/api/server/start` | **Served by `standby.py` only.** Exec back into `app.py`. Same gate. The app has no such route (it is already started) and standby has no `stop` (it is the floor — `Ctrl-C` quits for real) |
| GET | `/api/leftovers?min_value=N` | Systems somebody else discovered and never probed → `{origin, summary{systems,bodies,value,bio_bodies,bio_signals,nearest}, systems[]}`, each `{name, star_pos, region, dist_from_sol, dist_from_here, bodies, unmapped, unmapped_value, value_now, value_mapped, bio_unprobed, bio_signals, fully_fss, visits, last_seen, first_discovery}`, richest-first. First-mapped is awarded **per body**, so a system carrying another commander's discovery flag can still hold every probe credit it ever had — `was_mapped is False and not mapped` is the test. Systems **you** discovered are excluded (unfinished business, not leftovers). Distances are from your current system. [claims.py](../claims.py). Local, no network |
| GET | `/api/poi` | Every catalogued POI as **its own row** (4,146 across 1,929 systems) → `{pois[], total, systems, visited, rated, unplaced, kinds[]}`; each `{system, star_pos, pos_approx, dist_from_sol, visited, kind, kind_label, label, body, detail, url, stars, votes, rare}`. One row per POI rather than per system because type/rating/description belong to the site — a system holding a beacon and a 5-star scenic site cannot report one of each. Powers the sortable Catalogued POI table. Local |
| GET | `/api/canonn/xeno` | Community Guardian-ruin + Thargoid-site catalogue (Canonn) × your visits → `{sites[], system_rows[], total, visited, systems, systems_visited, unplaced}`. `sites[]` is per structure `{system, body, category, entry_name, site_type, visited, star_pos, pos_approx, dist_from_sol}`; **`system_rows[]` groups them by system** — the unit you fly to — as `{system, star_pos, pos_approx, dist_from_sol, visited, categories[], bodies[], sites[{label,count}], site_count, summary}`. Guardian rows carry no id64 in the export, so position is decoded from the **procedural system name** (boxel centre → `pos_approx: true`), taking unplaced sites from 332 to 4. Local |
| GET | `/api/codex` | The Codex tab's whole payload: `{entries[], totals, tourist_beacons[], matrix, firsts[]}`. Entries are deduped by (entry_id, system) with a sticky NEW flag, and carry `star_pos` as well as `dist_from_sol` so the Sol/you toggle works. `matrix` is the region × category grid the game refuses to show (one region at a time in-game); `firsts` is `dashboard.rows("firsts")` — your first-discovery systems with bodies/mapped/unsold. Local |
| GET | `/api/biology/missed` | Bodies with un-analysed biologicals |
| GET | `/api/biology/log` | Full exobiology catalogue (Biology tab) — every body with recorded biology, per-genus Log/Sample/Analyse + species, **accurate Vista Genomics value** per genus (best confirmed species, else genus floor), `sector`, `dist_from_current` (from where you are now), and `value_base`/`value_ff` (×5 first-footfall). Each body also carries `region` + `region_source` (`codex` = Elite named it, `map` = galactic region map looked up by boxel, which matched the game on all 128 systems it did name — see regions.py). Plus **`by_species` / `by_genus` / `by_region` roll-ups**: species rows add `regions[]` + `region_count`; region rows give `species[]`, `genera[]`, bodies/systems, `left_behind`, `value_unclaimed`, `region_stated`, and **`not_found_here[]`** / `not_found_here_count` — species from the **full known catalogue** (`bio_conditions.py`) with no record in this region. Species aren't region-locked, so any of them could turn up there; this is what you personally haven't confirmed in that region, not a claim about what's findable. (Superseded `elsewhere_not_here`, which counted only species logged in some *other* region — a denominator that never mattered once region-locking was ruled out.) Also `current_region` and `totals` incl. `value_unclaimed` |
| GET | `/api/biology/where?species=&region=&limit=&fetch=1` | **Where the community has recorded one species** — Canonn codex dumps (every location any commander reported), bucketed by galactic region → `{species, found, variants, total, in_region, by_region[], nearest[], cached_only}`. The one question the journals cannot answer: *is this species even found around here?* **Network only on `fetch=1`/`refresh=1`** (a button); without it returns `cached_only: true` and an empty result rather than fetching. Dumps are cached forever, one species at a time — never bulk |
| GET | `/api/stellar` | The Stellar tab's whole payload: `{families[], tiers[], luminosity[], entries[], regions[], summary}`. `entries[]` is the hand-authored glossary — one per journal `StarType` code (51 of them) with `temp`/`mass`/`radius`/`colour`/`frequency`/`company`/`scoopable`/`tier` — each carrying a `you{}` census computed from your journals: `count`, `systems`, `share` (% of your stars), `first_discovered`, `labels[]` (every distinct `TTS5 Va`-style label with its tally), `regions[]`, `companions[]` (planet classes actually co-occurring in those systems), and `hottest`/`heaviest`/`largest` record-holders. `tiers[]` is the six-step Common→Legendary ladder with `found`/`total`/`found_codes`. `regions[]` gives per-galactic-region `classes`, `stars`, `systems`, `by_tier{}` and `rarest`. `summary.unlisted[]` surfaces any `StarType` the glossary doesn't know — never swallowed. Reference table + parsed journals, **no network** |
| GET | `/api/bio-values` | Authoritative per-species Vista Genomics sale values + genus fallback + `firstFootfallMult` (5). One source of truth the frontend loads once so estimates match the game. Static, no network |
| GET | `/api/stats` | Commander lifetime totals + ranks + `powerplay` (null if never pledged: `{power, rank, merits, pledged_at, next: {rank, from, to}, weeks[]}`, newest week first, each `{start, merits, places: [{system, merits, last, held}]}`; `system` null = arrived while the game was closed) + **`records`** (journal-derived leaderboards): `top_bio_systems` (accurate value, base + ×5 FF), `most_variety`, `genus_ranked` (most-found genera), `top_fd_sectors` (first-discovery hotspots), `codex_firsts_total` + `top_codex_sectors` + `codex_firsts[]` |
| GET | `/api/superlatives` | Record-holders from your own logs (`local_superlatives.py`) **plus `records`** — the attribute table EDAstro leaderboards galaxy-wide, computed over your journals (`superlative_records.py`). Grouped as EDAstro groups it; each attribute gives `highest[]`/`lowest[]` (with body + system), `count`, `average`, `stdev`. **Values are in EDAstro's display units, not the journal's** — ring width km, gravity g, tilt degrees, periods days, semi-major AU. An attribute with nothing measured is omitted, never zeroed; `stdev` is `null` for a single sample |
| GET | `/api/superlatives/export?top=` | The record table as **paste-ready chat messages**: `{messages: [...]}`. A list, not a string — Discord caps a message at 2,000 chars and a full sheet exceeds it, so it's pre-split on group boundaries with every fence closed so each pastes standalone. Rows sit in fenced code blocks because Discord renders no markdown tables. Carries **attribute, value, unit and body only** — lowest/average/sample size are on-screen context, and omitting them roughly halves the character count |
| GET | `/api/nonhuman` | Your journal Thargoid/Guardian traces (USS, materials, landed surface sites, body signals), nearest-Sol |

## Manual completion overrides

| Method | Path | Returns |
|---|---|---|
| POST | `/api/system/<name>/resolve` | Mark complete. Body: `{fully_fss?, fully_mapped?, note?}` |
| DELETE | `/api/system/<name>/resolve` | Clear the override |
| GET / POST | `/api/system/<name>/resources` | One system's ranked mining as a document ([system_export.py](../system_export.py)). `?detail=preview` drops names, positions and exact figures; Each `?deposits=<uid>` puts in one saved deposit (coordinates when full, a count in a preview); a full GET adds `choices[]`, the ones to pick from, which never goes in the file. Each `?sections=` switches on `deposits` (outline pictures), `biology`, `materials` or `notes`; a full GET also has `has{}` (how much each would show), `bodies[]`, `body_notes{}`, `subjects[]` and `saved_pictures[]` for the page. POST form files (30 MB at most in all): `map`, plus one named by uid per ticked deposit (PNG) by id per ticked picture (`?pictures=<id>`, JPEG), and `preview`, the preview's own picture, which a full one must have → a .zip of pictures, `places.csv`, `data.json` and a .csv per section, with the preview version in `preview/`. The files are described in [export-format.md](export-format.md). **404** for a system you haven't visited |
| POST | `/api/system/<name>/body-notes` | Save a shareable note on one body: `{body, text}` (300 characters at most, empty removes it) → `{body_notes: {<body>: text}}` |
| GET / POST | `/api/system/<name>/pictures` | GET `{shots[]}`: F10 shots from this system whose file is still there, in space or not. POST form files `picture` (JPEG, 10 MB at most) and `details` (`{body, title, width, height, marks[{x, y, kind, label}]}`, positions as fractions) → **201** `{id}` |
| GET / PUT / DELETE | `/api/system/<name>/pictures/<id>` | The unmarked JPEG; change `{body, title, marks[]}`; or remove it |
| GET | `/api/resolved` | All manual overrides |

## Sweep

| Method | Path | Returns |
|---|---|---|
| GET | `/api/sweep?center=<name>&radius=<10\|20\|50\|70\|100>&cached_only=<0\|1>` | Concentric 10 LY shells of EDSM-known systems, each with status, score, first-disc, bio, primary star, **notable-body `features[]`**, **Spansh `updated_at` freshness + body coverage (`bodies_honk`/`bodies_recorded`/`bodies_no_data`)**. Top-level **`spansh_state`** ∈ `complete`/`partial`/`unchecked`/`unavailable` — an empty per-row Spansh enrichment must never be read as "Spansh confirms nothing" unless this is `complete`; `unchecked` (cache-only, nothing cached) looks identical at a glance but means the opposite (see `sweep.read_spansh_index`). `cached_only=1` (live refresh) reads only the disk cache and never hits the network — a cache miss returns **404** so the client skips silently. If only part of the radius is saved, `radius` is how far the whole shells reach and `requested_radius` what was asked for. `cache` is the age of the oldest ring in view, with each ring in `cache.tiers[]`. Systems **present in your journals with a `star_pos`** but absent from EDSM's sphere and the local Spansh dump are added to the shell's `systems[]`, fully enriched, carrying `uncharted:true` + `id64`/`mass_code`/`boxel_size` and an **exact** distance — real places you've charted that the community hasn't; top-level **`gaps_charted`** (per shell: `charted`) counts them. Never-visited systems are **not** added to the shells. Top-level **`unrecorded`** lists systems that provably exist but no source holds: `systems[]` (each `id64`, `name`, `name_verified`, `tier` `plotted`\|`gap`, `mass_code`, `holds`, `star_class`, `dist_min`/`dist_max`, `exact`, `region`), `checked` (`sphere`\|`edsm+spansh`), `total`, `plotted`, `boxels_judged`, `boxels_hand`, `unchecked`, `check_failed`, `spansh_state`, and `ledger` (`first`, `known`, `open`, `proven_absent`, `hit_rate[]` per region, `estimated` {first, known, absent, open, settled, expected}, `recent[]`). **`estimated[]`** (separate list, never mixed): next slot per cube with `chance`, `basis`, `known_in_cube`, `unrecorded_rate`, `model` (`inside`\|`floors`); plus `estimated_total`, `estimated_unchecked`, `coverage` per mass code. Gaps in cubes that stick out of the sphere are looked up by id64 in EDSM and Spansh (network builds only, cached per id64). Boxels with catalogue/hand-named members are skipped. Reads `NavRoute.json`; writes `userdata/unrecorded_ledger.json`. `cached_only` uses cached answers only |
| POST | `/api/unrecorded/absent` `{id64}` | Mark a listed system as not in the galaxy map (scores the estimated tier). 404 if not listed or already settled by a visit |
| GET | `/api/sweep/saved` | Every sweep on disk → `{from, sweeps[]}` (`name`, `radius`, `systems`, `age_days`, `distance` from your current system). Cache-only, always |
| GET | `/api/sweep/tiers?center=<name>` | What is already saved around a centre: `slices[]` (`lo`, `hi`, `saved`, `nearby` = the saved sweep it can be copied from) and `tiers[]` (`radius`, `saved`, `on_disk`, `systems`, `estimate`, `age_days`). `estimate` scales up the density closer in, from 20 LY out. Cache-only, always |
| GET | `/api/sweep/slice?center=<name>&lo=<ly>&hi=<ly>&fetch=1` | Fetch and save one slice, or copy it if a nearby saved sweep contains it (`refresh=1` always refetches). **Build sweep** calls this once per missing slice, centre outwards. Without `fetch`/`refresh` it does nothing. A failure is a **502** with `slices_done`/`slices_total` |
| GET | `/api/sweep/center-options` | Autocomplete pool: every visited system + all lore systems |

## Routes

Saved Spansh plotter exports in the library's `routes/`. **Pure local file reads — no network.**

| Method | Path | Returns |
|---|---|---|
| GET | `/api/routes` | Summaries of every `*.json` export: `{file, kind, carrier, source, destination, loop, jump_range, min_value, waypoints, total_jumps, total_value}` |
| GET | `/api/routes/<file>` | One route expanded to `waypoints_list[]` — each `{index, name, id64, coords, jumps, value, landmarks[], features[], status, bio_total, bio_analysed, first_discovery}`, cross-referenced against your journals. **404** on unknown file, **400** on parse error |
| POST | `/api/routes/import` | Save a plotter export: `{"data": <plotter JSON>, "name": <optional>}`, or the plotter JSON as the whole body. **400** if it's neither a `result` list nor a fleet-carrier `result.jumps` |

**Fleet-carrier exports** are accepted by the same endpoints. Spansh puts their stops in `result.jumps`
(an object, not a list) and names the endpoints in `parameters` only by id64, so `routes.py` flattens the
stops into the same `waypoints_list` and takes `source`/`destination` from the first and last stop. Such
a route reports `kind: "Fleet Carrier"`, `carrier: true`, and the carrier totals
`{total_ly, tritium_used, restock_stops, restock_total, icy_ring_stops, pristine_stops, capacity,
capacity_used, tritium_stored}`; `total_jumps` is the leg count (stops − 1, since a carrier stop *is* a
jump). Each waypoint gains a `carrier` block —
`{distance, distance_to_destination, fuel_used, fuel_in_tank, restock, restock_amount, tritium_onboard,
icy_ring, pristine, is_destination}` — read verbatim from the plotter, never recomputed. Ship routes
carry no `carrier` block at all.

**Two field meanings worth stating, because both read backwards at a glance.**
Spansh's `tritium_in_market` is the tritium aboard **your own carrier's** market — its reserve, not stock
a station is selling; it's the figure that actually drains, falling by exactly `fuel_used` each jump while
the tank is topped up from it, and only once it's empty does `fuel_in_tank` start falling. It's surfaced
as **`tritium_onboard`** so nothing downstream can re-read it as a market listing. And `is_system_pristine`
matters only alongside `has_icy_ring`: pristine reserves are a better **mining** yield on the same rings,
so `pristine_stops` counts icy-**and**-pristine stops — a pristine system with no icy ring is no tritium
to you.

## Carrier tritium

The fleet carrier's fuel position. **Local — journal-derived plus your own baseline, no network.**

| Method | Path | Returns |
|---|---|---|
| GET | `/api/carrier` | Everything the Carrier tab shows: `{carrier, tritium, finance, hops[], totals, cancelled_requests}`. No market/commodity data — the trade side of a carrier is a different job |
| POST | `/api/carrier/upkeep` | Set the weekly upkeep the journal never states: `{"weekly": <credits>}`, optionally `core`/`services` for display. `{"weekly": null}` forgets it. **400** on a missing, non-numeric or negative value |
| GET | `/api/carrier/tritium` | `{tank, tank_at, tank_capacity, reserve, reserve_known, baseline, aboard, ship_hold, ship_hold_at, mined_since, loaded_since, unloaded_since, deposited_since, movements[]}` |
| POST | `/api/carrier/tritium` | Set the reserve baseline: `{"reserve": <tonnes>}`. `{"reserve": null}` forgets it. **400** on a missing, non-numeric or negative value |

Each hop is `{arrived_at, reported_at, arrival_from_departure, system, id64, star_pos, coords_exact,
distance, distance_exact, aboard, departure_at}`; `totals` is `{hops, distance, measured_hops, exact_hops,
aboard, off_board, systems}`.

- `arrived_at` prefers the jump request's `DepartureTime` (when the carrier actually goes) over
  `reported_at` (when `CarrierLocation` got around to saying so, which can trail by hours);
  `arrival_from_departure` says which was used.
- `distance` is `null`, never `0`, when either end's coordinates couldn't be resolved.
- `distance_exact` requires **both** ends exact — one boxel-decoded endpoint skews the result by 8–45 ly.

See [carrier_log.py](../carrier_log.py) for why the log is built from position reports rather than
`CarrierJump`, and why an unidentifiable `CarrierJump` is not treated as yours.

`finance` is `{balance, reserve, available, tax, services[], upkeep, upkeep_known, suggested_upkeep,
weeks_of_runway, windows[], totals}`. Each window is an **observation window between two balance
snapshots, not a transaction** — see [carrier_finance.py](../carrier_finance.py) for why a labelled
transaction ledger is impossible:

- `net` and `unexplained` are facts; `attributed` covers only the rare individually-logged events.
- `expected_upkeep` is a **range** (`upkeep_charges` gives the possible weekly-charge count), because
  upkeep is a weekly lump whose phase is unknown. `residual` is the corresponding band.
- `beyond_upkeep` flags money missing even after assuming the most charges the calendar allows.
- `hops` counts carrier jumps in the window; `hull_maintenance` prices them at the rate the game's finance
  panel states (100,000/jump), so that cost leaves the residual instead of muddying it.
- `activity` is `{earned[], spent[], earned_total, spent_total}` — what you transacted *aboard*. Data sales
  pay **you**, not the carrier (no tariff on cartographics or genomics), which is why they can total
  billions while the carrier balance stays flat. Attributed by docking state, since most of those events
  carry no `MarketID`.
- `held_in_services` is `CarrierBalance - AvailableBalance` — money in the carrier's own tills.
- `suggested_upkeep` is `{weekly, fit, windows_used, explained}`, inferred from quiet windows. **Offered,
  never applied** — `upkeep_known` stays false until the commander sets a rate.

**Tank is derived, reserve is not** — see [carrier_fuel.py](../carrier_fuel.py) for the full reasoning.
`CarrierStats.FuelLevel` / `CarrierDepositFuel.Total` state the tank outright, so it never needs input.
The reserve can't be reconstructed at any accuracy: `CarrierDepositFuel` draws from your **ship's** hold
(so pairing it with the `toship` transfer that fed it double-counts every top-up), and a commander selling
into your carrier's buy order writes **nothing** to your journal. Hence one baseline plus exact deltas.
With no baseline, `reserve` is `null` and `reserve_known` is `false` — never a confident 0.

`mined_since` counts `MiningRefined` tonnes, which land in your **ship's hold**, not the carrier; only
`CargoTransfer … tocarrier` (`loaded_since`) moves them aboard.

Given a known reserve, `/api/routes/<file>` re-projects a carrier route against it: the summary gains
`projection: {from_index, from_system, anchored, stops_ahead, ly_ahead, aboard, needed, spare, reachable,
strands_at, strands_system, dry_index, dry_system, arrive_tank, arrive_reserve, minable_ahead}` — anchored
at your current system — and each stop from there on gains `projected_tank`/`projected_reserve`/
`projected_short` beside Spansh's own figures. Without a baseline, `projection` is `null`.

## Route planner

Builds a flyable route over **our own** systems (not external exports). Greedy nearest-neighbour; **pure local math — no network.**

| Method | Path | Returns |
|---|---|---|
| GET | `/api/plan-route` | Ordered itinerary `{start_pos, waypoints[], stops, total_ly, estimated_jumps, jump_range, unroutable, source}`; each waypoint adds `leg_ly` + `cumulative_ly`. Params: `source=canonn\|candidates\|canon` (`canon` = the Canon Codex's fixed sites, `&category=` to scope to one codex category), `start=sol\|current\|<name>`, `unvisited=1`, `near=<name>`+`radius=<ly>` (bubble filter), `kinds=guardian,thargoid,tourist_beacon,listening_post,scenic`, `max=<n>` stops, `jump_range=<ly>`. POI-system coords resolve from your known systems or an offline id64 decode; targets with no resolvable coords are counted in `unroutable` |
| GET | `/api/corridor?to=<system>&from=<system>&jump_cap=<ly>` | Point-to-point route through **your own systems only** — min-bottleneck path (minimises the longest single jump) reconstructing a corridor you flew. Returns `{waypoints[], stops, total_ly, max_jump_ly, rescan_targets, from, to}`; waypoints carry `leg_ly`/`cumulative_ly`/`cache_only`/`generated_name`/`ha_likely`/`in_dump`/`honked`/`poi_kinds`. `from` defaults to Sol. **404** if either system isn't in your set or no path within `jump_cap` (default 2000 ly) |
| GET | `/api/claim-nearby?center=<system\|current>&radius=<ly>` | Local claim-sweep — **all** your visited systems within `radius` of a focal system (not a through-route), nearest-first → `{center, radius, systems[], total, to_claim, re_fly}`. `center` defaults to your current system. Local, no network |
| GET | `/api/boxel-scan?center=<system\|current>&radius=<ly>&mass=<a-h\|all>&sort=<unvisited\|distance>&limit=<n>` | Rank the **scoreable** boxels around a point by how many systems they provably contain that you've never visited → `{center, center_pos, radius, mass, sort, cubes[], total_cubes, total_unvisited, shown, by_mass, mass_notes, mass_profile}`. Each cube is `{id64, label, mass_code, boxel_size, x, y, z, dist, proven, visited, known, recorded, unvisited, ha_likely}`. `mass` filters by mass code, which is effectively a **star-class filter** (boxel size tracks primary mass: `h` = black holes, `a` = brown dwarfs); `mass_profile` reports the measured star mix per code from the commander's own scans. Only cubes with a record can be scored — cubes with none are absent, not empty. Local, no network |
| GET | `/api/boxel?system=<system\|current>&id64=<n>&limit=<n2>&span=<1-2>` | Enumerate the whole boxel containing `system` → `{system, mass_code, boxel_size, coords, boxel_dist_from_sol, here_n2, you, siblings[], neighborhood, proven_roster, visited, known, unvisited, beyond, to_claim}`. Each sibling is `{n2, id64, name, visited, in_dump, exists, unvisited, beyond, is_here, poi_kinds, …}`. `neighborhood` is `{span, cells[], boxel_size, unrecorded}` where each cell is `{d:[dx,dy,dz], id64, label, ha_likely, x, y, z, is_here, proven, visited, known, recorded, unvisited}` — the surrounding cubes of the **same mass code**, scored for coverage. Pass `id64=` instead of `system=` to explore a boxel by raw address (how you hop to a neighbouring cube you've never visited). `limit` is the highest sequence number to enumerate (default 32, capped 255). Local, no network |
| GET | `/api/boxel-survey?system=<system\|current>&id64=<n>&mass=<a-h>&edsm=<0\|1>&limit=<n2>` | The **Boxel 3D** tab's data feed — the `boxel.explore` roster reshaped for the Canvas-2D viewer, with GEC POIs (from `catalog.db` scenic sites), per-system biology, and (optionally) EDSM community coverage folded in. Returns `{generated, gecCategories[], massReference[], nearbyRadius, center, centerId64, edsmChecked, massChoice, resolvedNote?, boxels:[<boxel>]}`. The boxel is `{name, massCode, edge, origin:[x,y,z], totalSysMin, probed, visited, fullScan, edsmKnown, unvisited, unknownCommunity, notables, bioDistribution, gecTotal, gecByCategory, systems[]}`; each system is `{name, serial, status, pos, coordsLY, finds[], bio[], gec[]}` (`pos` is real EDSM coords when known, else null → scatter). **Status** ∈ `scanned`/`partial` (you) · `edsm_known` (community has it, not you) · `unvisited_candidate` (**virgin** — you AND EDSM both lack it; requires EDSM checked) · `unknown_community` (proven exists, you lack it, EDSM unchecked). **`edsm=1`** (an explicit Survey/search) sweeps the roster's serials against EDSM (cached in `cache/edsm/`, throttled) so community-known separates from virgin, establishes the roster for a never-visited cube, and resolves a catalogue **name** (`HIP 9221`) to the `mass`-code (default `d`) cube containing its EDSM coordinates — its EDSM id64 is unreliable, so coordinates are used. **`edsm=0`/absent** (tab open, live SSE refresh) is strictly **cache-only** — reads the EDSM disk cache but never fetches, so a journal write triggers no network call. `massReference` is the a-h cube-size table with nearby recorded/unvisited cube counts. `id64=` surveys a cube by raw address. `limit` default 128, capped 255 |

## EDSM & Spansh enrichment

| Method | Path | Returns |
|---|---|---|
| GET | `/api/config` | What this install resolved to: detected journal / VisitedStarsCache paths and whether they exist, which `config.toml` was read, commander, provider enable state, and bundled-asset checks. **The first thing to look at on a new machine.** Never returns an API key |
| GET, POST | `/api/journal-folder` | The game folder being read, and picking another: `{"path": "..."}`, or `null` to go back to finding it. Used from the next start |
| POST | `/api/journal-folder/browse` | Opens the computer's own folder window; `{path}`, or `{path: null}` if you cancelled |
| GET | `/api/dashboard` | Collection ledger: per-category `have / total`, nearest unfound thing, and a drill-through tab. `total: null` means no published denominator exists — render the count, never a percentage. Pure-local, and cached per parse (`derived`) — it's the first fetch of every page load and it re-ran on every live refresh |
| GET | `/api/dashboard/<key>` | Every item in one ledger category, collected or not — `{name, system, have, star_pos, dist_from_sol, note, extra}`. Biology enumerates the **whole** species table so the ones you've never found are visible, not just your finds |
| GET | `/api/dashboard/green_giants` | Adds `temperature_neighbours`: your gas giants ranked by how near their surface temperature sits to a **catalogued green giant of the same class**, as `{rows[], compared, note}` with `delta_k` and `exact`. Temperature is a confirmed contributor and found 2 GGGs in the game's history — but this reports a **distance, never a match**: the only exact hit is a body already in the catalogue, and the nearest other pair (0.0087 K) is a documented false positive a ±0.01 tolerance once called exact |
| GET | `/api/green-giants` | Green Gas Giant collection: 65 known galaxy-wide joined against your visited systems, with per-class progress. Pure-local catalog join — never a network call |
| GET | `/api/edsm/system/<name>` | EDSM `{info, bodies}` for one system, disk-cached; `?refresh=1` refetches |
| GET | `/api/spansh/system/<name>` | Spansh cross-reference: system summary, per-body **signals + genuses + scan/mapping values + rings/ring_classes + atmosphere/gravity/temperature**, EDSM discovery join (`my_discoveries`, per-body `mine`/`discovered_by`), body coverage. Disk-cached; `?refresh=1` refetches |

## Network audit

| Method | Path | Returns |
|---|---|---|
| GET | `/api/net-audit` | Last 200 live network attempts this server process has made (EDSM/Spansh/Canonn/Lighthouse), oldest first → `[{provider, url, ok, elapsed_ms, error, at}]`. Every entry is a real attempt routed through [net_gateway.py](../net_gateway.py) — cache hits never appear here. Pure read of an in-memory log; taking this call never itself touches the network. Cleared on restart |

## Lighthouse

See [lighthouse.md](lighthouse.md). The POSTs need the `X-Raxxla-Control: 1` header and a loopback `host`.

| Method | Path | What |
|---|---|---|
| GET | `/api/lighthouse` | Whether this app is connected, and the systems asked for at the last check beside what you have on each → `{connected, commander, blocked, checked_at, orders[], jobs[], profile_at, profile {now, changed, shown}, faction, squadron_faction, site}`. No network, never the key |
| GET | `/api/lighthouse/survey/<order>?notes=1&deposits=1` | Exactly what Send would send (local, no network) |
| GET | `/api/lighthouse/bonds/<job>?at=<time>&at=…` | Exactly what Send would send for a job, with those cash-ins (local, no network) |
| GET | `/api/lighthouse/faction` | Exactly what Send would send for your squad's faction (local, no network) |
| POST | `/api/lighthouse/<connect\|disconnect\|picture\|check\|send\|bonds\|faction\|auto>` | One request to raxxla.app each. `connect` takes `{code}`, `send` takes `{order, notes, deposits}`, `bonds` takes `{job, cash_ins[]}`, `auto` takes `{on}` and asks the site nothing itself |
| POST, DELETE | `/api/avatar` | Your picture: POST its bytes (PNG, JPG or WebP), or DELETE it. `GET /avatar.png` shows it |

## Mining sessions

| Method | Path | Returns |
|---|---|---|
| GET | `/api/mining/sessions` | `{sessions[], overview, fuel_value_basis, gap_minutes}`. `?gap=` sets the split threshold in minutes (default 45, range 1–1440; **400** on anything else) |
| GET | `/api/mining/systems` | `{systems[], from}`, best first: `{system, distance_ly, best, counts{proven, detected, possible, tried}, unprobed_rings, minerals[{name, price, tons, hotspots, places}], locations, lead, deposits, all_bodies_found}`. Local only |
| GET | `/api/mining/bodies` | `{bodies[], summary, from}`: every body with planetary mining locations, or where you've had the Rhino out. Journal-only |

| GET | `/api/mining/position` | `{position, near[]}`: live surface position from `Status.json` (`null` off a surface) and range to each deposit saved on that body, nearest first, with `spots[]` (`{distance_m, bearing, turn, ahead_m, right_m}`) guiding a rig onto each planned spot. In the Rhino these are measured from where the rig would land, not from the Rhino. Polled each second by the Deposits view; never touches the parse |
| GET / POST | `/api/mining/deposits` | `{deposits[], shots[], path}`. POST saves one at your position, or at an F10 shot with `{"shot": <its time>}` → **201** plus `added`, or **200** plus `existing` when a deposit is already saved within 5 m |
| PUT / DELETE | `/api/mining/deposits/<uid>` | PUT any of `{name, location_no, verdict, notes, survey}`; `survey` is `{mineral, density, amount, surveyed_on, landing, hazards, evidence}` and replaces the old one; `verdict` is `untested`, `paid` or `dud` |
| POST / PUT / DELETE | `/api/mining/deposits/<uid>/rig/<1..3>` | POST marks a rig (same `shot` option; on foot or from the Rhino, not from a ship), PUT `{"locked": bool}`, DELETE clears. **409** when locked, on another body, or with no position |
| POST / DELETE | `/api/mining/deposits/<uid>/shape` | POST `{points{slot: [x, y]}, rhino: [x, y], size: [w, h], outline[], holes[], clipped, shot, save}` in pixels (`rhino`, its nose, is optional and needs `shot` to be an F10 shot taken from it) → the outline in metres as `shape`, with its rig `layout`, plus `moved`: the rig clicks put in the right order when they were swapped, else `null`. Stored only with `"save": true`. **400** with a reason when it can't be scaled. DELETE removes it |
| GET | `/api/mining/deposits/ore` | `{ore: {<uid>: {tons, tons_by_commodity, sold_tons, sold_value, fuel_tons, fuel_value, total_value, lost_tons, unsold_tons, visits, last}}}`: what was refined at each deposit while the app was running ([deposit_ore.py](../deposit_ore.py)). Deposits with none are left out. Needs the parsed journals, so it is separate from the list |
| GET | `/api/mining/shots` | `{shots[]}`: just the F10 shots. Checked every few seconds by the Deposits view, so new and deleted shots show up by themselves |
| GET | `/api/mining/shot?at=<event time>` | The picture for one F10 shot. **404** when the file is gone or its name now belongs to a later shot |
| GET | `/api/mining/deposits/export` | Deposits, rigs and outlines as JSON (not the track) |
| POST | `/api/mining/deposits/import` | Merges an export by id: newer copies win, nothing is deleted, a bad file changes nothing (**400**) → adds `imported{added, updated, skipped}` |

`position` is `{body, lat, lon, heading, altitude, radius, vehicle, at, age}`, `vehicle` being `srv`, `ship` or
`foot`. Each deposit is `{uid, created_at, updated_at, system, body, radius, lat, lon, name, location_no,
verdict, notes, rigs{slot: {lat, lon, heading, at, source, locked, vehicle}}, calibration}`. `calibration` is `null`
until rigs 1 and 2 are marked, then `{distance_m, bearing, heading, check_offset_m, warnings[]}` with warnings
`close` and `check_in_line`; `heading` is `null` unless the Rhino dropped both within 10° of each other. A rig's
`lat`/`lon` is the mark as made: `vehicle` `foot` is the rig itself, `srv` is the Rhino, 7.9 m ahead of it.
`shape` is `null` or `{anchor, outline[], holes[], area_m2, longest_m, m_per_px, up_bearing, rigs_m, rigs_used,
check{state, by, error_m, tolerance_m, lean_deg, tried}, clipped, shot, stale, layout{spots[], spacing_m, margin_m, certain, at[]}}`: points are metres east and north of rig 1 itself, and
`state` is `ok`, `weak`, `tilted` or `unchecked`, `by` `rig`, `rhino` or `all`. `lean_deg` is
the camera lean that was corrected (`by` is then `all`), else `null`; `tried` says whether that was attempted, which
needs `size`, all three rigs and the Rhino ([deposit_shape.py](../deposit_shape.py)).
`layout.spots` are in the same metres and `at` the same spots as `[lat, lon]`; `margin_m` is how much further apart
than `spacing_m` they could all be (`null` for one rig), and `certain` is false when the search ran out of time
([deposit_layout.py](../deposit_layout.py)). Each of `shots[]`
has `picture`, whether its file is still there, and `vehicle`, `foot` or `srv`. All local, no network. See
[deposit_store.py](../deposit_store.py) and [surface_position.py](../surface_position.py).

Each body is `{system, body, status, lead, locations, planet_class, volcanism, gravity_g, distance_ls,
distance_ly, deployments, deposits, last_visit, result?}`. `status` is `candidate`, `surveyed` (Rhino out or a
deposit saved, nothing refined) or `proven`; only proven bodies carry `result` (`sessions, tons, minutes, sold_value, fuel_value,
total_value, lost_tons, tons_by_commodity, last`). `lead` is 2 for rocky with metallic magma, 1 for metallic
magma on another body class, else 0. `distance_ly` is from your current system (`from`), `null` when unknown.

Each session is `{index, system, ring, started_at, ended_at, duration_minutes, prospected,
prospect_hits, hit_rate, cracked, tons, tons_by_commodity, commodities[], tons_per_hour, limpets,
limpets_total, materials_seen, event_count, limpet_only, sold_tons, sold_value, sold_by_commodity,
fuel_tons, fuel_value, unsold_tons, sale_venues[], total_value}`, newest first.

- **A session is contiguous activity in one ring.** No journal event says "started mining"; a
  `SupercruiseExit` with `BodyType: PlanetaryRing` is the only statement that you're *in* a ring, and
  parser.py rides that onto every mining event as `ring`. A session splits on a ring change or a gap
  longer than `gap`. The 45-minute default is deliberate — real sessions include 8–12 minute unload
  runs to the carrier, and a tighter threshold shatters one trip into fragments.
- **`limpet_only`** marks a group with nothing prospected, cracked or refined — collection limpets
  doing salvage, not mining. Kept in `sessions[]` but excluded from every `overview` rate, so a salvage
  run can't drag down t/h. `overview.limpet_only_sessions` counts them.
- **Sales are attributed by a per-commodity FIFO inventory** over mining *and* purchases, so tritium
  you bought and resold is never mining income (`overview.purchased_tons_sold` tracks that separately).
  A disposal with nothing on hand to draw from lands in `unattributed_sold_tons`/`unattributed_fuel_tons`
  rather than being charged to a session that didn't mine it.
- **Commodity names are normalised through `trading_reference.canonical_commodity`.** Not cosmetic:
  `MiningRefined` says `Tritium` and `MarketBuy` says `tritium`, and two separate FIFO pools would
  charge every fuel deposit to mined tonnage.
- **Fuel is valued at avoided cost.** `CarrierDepositFuel` earns nothing, so mined tritium burned as
  fuel is priced at the tonnage-weighted mean of your own purchases — `fuel_value_basis` carries
  `{unit_price, min_price, max_price, purchases, units}` because that spread can be wide (the author's spans
  2,565–53,416/t), making it a midpoint and never a precise figure. **With no purchases on record
  there is no basis and `fuel_value` is `null`, not `0`** — zero would read as "the fuel was worthless".
- `total_value` is sale revenue plus avoided fuel cost. It counts no ship, limpet or time cost, so it
  is the value of the ore, not profit.
- **Surface (Rhino SRV) sessions are the same model, one level down.** The Rhino (added ~Sept 2026)
  is drop-deployed onto a landable body — the ship never actually lands, so there's no ring at all.
  These sessions group by `body` instead (a DSS `"Planetary Mining Location"` signal, surfaced
  separately as `planetary_mining_sites` — see data-sources.md), carry `body`/`surface: true`/`rhino` (false when it was only limpets near a planet)/
  `raw_materials{}` (the engineering mats the Rhino scoops up alongside its refinery), `rock_materials{}` (the part of those shot from rocks and crystals), and
  `overview.surface_sites` counts them apart from `overview.rings`.

## Missions

`GET /api/missions/board` — the Missions tab in one response (`mission_scoring.board()`):

| Key | What |
|---|---|
| `kpis` | `active, ready, expired, on_board` (Cr offered by unexpired open missions), `next_expiry, earned, donated, success_rate, completed, failed, abandoned, lapsed` |
| `active[]` | open missions, soonest expiry first: `name, category, faction, accepted_at, expiry, from{system,station}, destination{system,station,settlement}, go{…}` (where to go now), `ready` (redirected / listed Complete), `local` (no destination given), `expired`, `reward, donation, influence, reputation`, task fields (`commodity, count, kill_count, target, target_type, target_faction, passengers…`) |
| `history[]` | finished missions, newest first: the same fields plus `outcome` (`completed/failed/abandoned/lapsed`), `resolved_at, paid, donated, materials[], commodities[], effects[], fine, turned_in` (completed only) |
| `by_category[]`, `factions[]` | outcome counts and Cr earned per kind; missions, completions, Cr and accept systems per issuing faction |
| `active[].kills` | massacres only: `{counted, raw, need, mode, approx, last_kill}`. `mode`: `kills` (per mission, stacking rule), `pool` (on foot: every murder of the target faction since accept), `null` (Spec Ops, not countable). `approx`: `wing` / `type` when the count can run short |
| `active[].cargo` | ship collect / mining / delivery jobs only: `{mode, need, delivered, collected, aboard, elsewhere[{where,count}], enough, known, last_hand_in}`. `mode`: `collect` (hold's loose cargo, shared soonest-expiry first) or `delivery` (cargo tagged with the mission). `delivered` from `CargoDepot` (wing jobs only). `known` false when no cargo record exists yet |
| `active[].trip` | passenger jobs only: `{passengers, type, vips, wanted, here, arrived, total_ly, covered_ly, left_ly, from_start_ly}`. Straight-line from the issuing system to the destination; `total_ly`/`left_ly` null when the destination's position is unknown (never visited) |
| `massacre_stacks[]` | per target faction: `missions, reward, system, issuers, kills_left` (largest issuer's remaining), `untracked` |
| `snapshot_at` | time of the newest login `Missions` event the open list was checked against |

`GET /api/missions/cards`, `/api/missions/stats` and `/api/missions/log` remain (older card list, summary, raw parsed log).

## Operations

| Method | Path | Returns |
|---|---|---|
| GET | `/api/operations` | `{sessions[], session_count, solo_sessions, squad_sessions, bounty_total, payout_total, merits_total, paid_sessions, unpaid_sessions, kills, merccoins}`. `?gap=` sets the solo-session grouping threshold in minutes (default 30, range 1–1440); `?min_duration=` drops aborted/blip sessions shorter than this many minutes (default 1, range 0–60) |

Each session is `{mode, start, end, duration_minutes, members[], sites[], operation_types[], clue,
systems[], bounty_total, kills, crimes, end_reason, reward}`, newest first.

- **Start, end, name and `reward` come from the logins around each run** (`operations_runs.py`).
  `reward` is `{credits, materials[], locker[], merits, paid}`, the lists as `{name, count}`. `paid` is
  `false` when nothing arrived and `null` when the login after the run hasn't happened yet.
- **`operation_types`** is the journal's own name for the run, or, without one, worked out from the site
  (`operations_scoring.OPERATION_TYPE_BY_SITE`) and `_identify()`; empty when unclear.
- **`clue`** is `{site, why}`: the settlement or scanner site a run without a named drop happened at.
  `why` is set only when that is also what named it.
- **Site visits outside every logged run** use the older grouping (a wing's Join/Leave, else visits
  within `gap` minutes, padded `gap` past the last; those carry `visit_span_minutes`) and have no `reward`.
- **Only Bounty/crime events inside a run count.** Bounties are never part of `reward`.
- **`min_duration` filters aborted joins, not failed runs.** A wing session that's only seconds long
  (a bad connection, an instant rejoin) is dropped; a real session that paid zero bounty and zero Merc
  Coins (a bugged settlement, a quit) is kept — the two are not the same thing.
- **`merccoins` is a lifetime snapshot, never a per-session figure.** Merc Coins only ever appear as a
  running total inside the periodic `Statistics` dump (`MercCoins_Current/Total_Spent/
  Spent_On_MercGear/Spent_On_Engineering`) — there is no way to attribute a balance delta to one
  session, so it's surfaced once, separately, same caveat `/api/combat/stats`'s `cqc` block already
  carries for the same reason.

## Community Goals

Carried on `/api/stats` as `community_goals[]`, newest-joined first —
`CommunityGoalJoin`/`CommunityGoal`/`CommunityGoalReward` merged per CGID. Each row also carries what
your own log says you turned in there:

| Field | Meaning |
|---|---|
| `bio_match` | `{name, sale_count, total_earnings}` — exobiology sales at the CG's system + station inside its active window |
| `trade_match` | `{name, delivery_count, units, revenue, commodities[], first_delivery, last_delivery, profit, profit_units, profit_complete}` — `MarketSell` deliveries, same match |
| `voucher_match` | `{name, by_type: {bounty\|combatbond: {count, amount}}}` — `RedeemVoucher` cash-ins at the station you were docked at, same match. Combat types only |
| `mission_match` | `{name, mission_count, credited, offered, paid, passengers, categories[]}` — missions *accepted* at the CG's station and completed inside its window |

- **The journal never marks a sale "for this CG".** Both are system + station + active-window matches
  (`community_goal_scoring.match`), and a CG your journal never recorded — joined on another commander,
  or before this history starts — can't be matched at all. Never guessed.
- **`units`/`revenue` are gross; only sells count.** The purchase that stocked your hold happened at
  another station and contributes to nothing. Counting gross rather than FIFO-matching is what lets a
  CG fed with *mined or salvaged* cargo still report its tonnage — the author's Guardian Artefacts CG is 1,398 t
  of salvage with no purchase anywhere in the log, and a round-trip view shows nothing for it at all.
- **`profit` is the one incomplete figure.** It's FIFO-matched, so it only covers units the log also saw
  you buy; `profit_units` says how many, and `profit_complete` is `profit_units >= units`. When
  incomplete, callers must show the coverage rather than presenting `profit` as the whole run — a
  fully-salvaged CG has `profit: 0`, which means *unpriced*, not *break-even*.
- `player_contribution` comes from the journal and has **no stated unit** (credits, tonnes, kills — it
  varies by CG type). Where it equals `trade_match.units` the match is confirmed against Frontier's own
  tally; where it doesn't, that is normally a different unit and not a discrepancy.
- **Vouchers are split by type** because a CG counts one and ignores the other: the Redonesses combat CG
  credited its 11 combat bonds (53,368,621 — exactly `PlayerContribution`) and not a bounty claimed at
  the same counter. Neither `RedeemVoucher` nor `Mission*` carries a station, so parser.py places them
  by the station you're docked at (`Docked`/`Location`, cleared on `Undocked`).
- **`mission_match.credited` is per mission `max(offered, paid)`.** A late-delivery cut lowers the
  payout but not the contribution; a bonus raises both. Confirmed step-by-step against the Lhou Mans
  evacuation CG (27 missions, 905,580,252). Zero-credit, zero-passenger missions (donations) are skipped.

## Trading

Your own market trades. **Local — journal-derived, no network, no live market prices.** History starts
wherever your journal history starts.

| Method | Path | Returns |
|---|---|---|
| GET | `/api/trading/log` | Chronological buy/sell log → `[{timestamp, kind, system, station, commodity, count, unit_price, total, ...}]`. `MarketBuy`/`MarketSell` carry neither a system nor a station name, so system comes from the last jump before the trade and station from the trade's `MarketID` matched against `Market`/`Docked` events |
| GET | `/api/trading/stats` | FIFO round-trip matching per commodity → `{total_profit, trip_count, total_quantity, avg_margin_per_unit, round_trips[]}`, each trip optionally tagged `community_goal` |
| GET | `/api/trading/ores` | Gross bought/sold totals per high-value ore → `{rows[], totals, category_order[], include_all}`. `?all=1` drops the high-value filter |
| GET | `/api/trading/routes` | Buy/sell system pairs you've profitably round-tripped more than once |
| GET | `/api/trading/reference` | Static economy-type / illegal-goods / high-value-commodity tables. No journal data involved — works for a fresh commander |

Each `/api/trading/ores` row is `{commodity, category, high_value, bought_units, bought_cost,
avg_buy_price, sold_units, sold_revenue, avg_sell_price, net_cr, unsold_units, unbought_units,
turnover, buy_trades, sell_trades, first_traded, last_traded, buy_venues[], sell_venues[]}`, sorted by
turnover. A venue is `{system, station, units, total, trades, best_price, worst_price}` — `best_price`
is the *cheapest* price seen when buying and the *dearest* when selling.

- **`ores` is deliberately not `stats`.** `stats` FIFO-matches buys against sells and drops whatever
  doesn't pair, which is right for "did this run profit" and wrong for "how much tritium have I moved":
  ore you mined has no purchase to match and vanishes entirely, as does fuel you bought and burned.
  `ores` counts every `MarketBuy` and `MarketSell` at face value and reports the two imbalances instead
  — `unbought_units` (sold without buying: mined, salvaged, mission cargo) and `unsold_units` (bought
  and not sold back: in the hold, on the carrier, or burnt as fuel).
- **`net_cr` is not a margin.** It is revenue minus spend over the whole history, so a mined ore reads
  as pure revenue and carrier fuel reads as pure spend. Both are honest; neither is profit.
- **Commodity names are matched through a catalog**, not compared directly. The journal spells one
  commodity two ways — `Type` is an internal symbol (`lowtemperaturediamond`, `opal`) and
  `Type_Localised` the display name (`Low Temp. Diamonds`, `Void Opals`) — and `Type_Localised` is
  absent entirely when the symbol already reads as English, which is why real journals show a lowercase
  `tritium` beside a title-case `Power Generators`. See `HIGH_VALUE_COMMODITIES` in
  [trading_reference.py](../trading_reference.py); matching strips case and punctuation.
- `avg_buy_price`/`avg_sell_price` are **tonnage-weighted** (spend ÷ tonnes), not a mean of prices, and
  are `null` rather than `0` when there were no trades on that side.
- `total` from the journal (`TotalCost`/`TotalSale`) is trusted over `count × unit_price` and only
  recomputed when the journal omits it.

## Lore

| Method | Path | Returns |
|---|---|---|
| GET | `/api/lore` | Old Worlds Cluster, other lore systems, breadcrumb table |
| GET | `/api/canon` | Canon Codex: `{categories[], entries{guardian,thargoid,stellar,deep_sky,sights,materials}, total}`. Each entry `{id, name, subtitle, lore, find, facts[], rarity, tags[], links[], you}` where `you = {count, has, nearest[]}` cross-references the entry against your own footprint. **Tabbed entries** (Earth-like World, Water World, Ammonia World) carry `subtabs[]` instead of a flat `facts`/`rarity`: each `{key, label, rarity, facts[], you}` is independently matched (Any / Terraformable / Multiple / Multiple Terraformable) — the entry's own top-level `you` is the *union* across all subtabs, so filtering by have/missing still works without the caller knowing subtabs exist. Any fact value containing the literal token `{rate}` is resolved server-side, every request, from that entry's/subtab's own `you.count` over the commander's total system count — never a hardcoded snapshot, so it can't go stale as the log grows. `?category=` filters to one. **sights** entries match exclusively via `{"kind": "detector"}` (or `{"kind": "any"}` over several), delegating to `rarity_detectors` so the codex and the notable channel share one definition; **deep_sky** entries match via `{"kind": "poi_category"}` against the cached GEC scenic-site catalogue instead, since a nebula has no `PlanetClass` to test. Local |

---

## Colonisation

| Route | Network | Returns |
|---|---|---|
| `GET /api/colonisation` | none | `{projects[], claims[], totals, commodities[], systems[], cargo_capacity}` — one project per construction depot (MarketID): `name, aliases[], system, site_kind (primary\|orbital\|surface), guess {tonclass, label, exact}, status, progress, required, provided, remaining, mine, share, earned, deliveries, resources[]` |
| `GET /api/colonisation/candidates` | none | `{origin, claim_range_ly, candidates[], checks{}}` — unpopulated scanned systems ranked by `score` with `breakdown[], tags[], economies[], highlights[], flags[], near_populated` (nearest populated system *you've visited* within 15 ly); `checks` is the last live check per system |
| `GET /api/colonisation/check?system=X` | intent | `{status: claimable\|claimed\|populated\|out-of-range\|unknown\|unchecked, population, stations[], nearest_populated, populated_in_range, checked_at}` — one EDSM 15 ly sphere + one Spansh dump (by SystemAddress); journal systems only |
| `GET /api/colonisation/facilities` | none | the facility catalogue, `data/colonisation_facilities.json` |
| `GET /api/colonisation/plans` | none | `[{system, sites, updated_at}]`, newest first |
| `GET\|PUT\|DELETE /api/colonisation/plan/<system>` | none | `{plan, saved, forecast}` — PUT body `{sites: [{uid, facility, body, status: plan\|built, name}]}`; first site is the primary port. `forecast`: per-site `cost, gives, escalated, balance {t2,t3}, tonnage, warnings[]`; `points`, `scores`, `economies {system[], ports[]}`, `haul {total, remaining, trips, buy_list[], no_bill[]}`, `bodies[]` |
| `POST /api/colonisation/plan/<system>/suggest` | none | the posted plan reordered to reach its T3 ports soonest (not saved) |
| `POST /api/colonisation/stock/start` · `POST /api/colonisation/stock/count` · `DELETE /api/colonisation/stock` | none | start counting carrier deliveries from now / set a carrier's count of one commodity `{carrier, commodity, count}` / stop. Plan forecasts carry `stock` and per-commodity `have`, `have_by[]`, `short_next`, plus `haul.next_collected/next_needed` |
| `POST /api/colonisation/plan/<system>/generate` | none | a whole proposed layout (colonisation_layout.py) from your scans and the plan's saved slots: `{plan, notes[], forecast}`, not saved. Body `{options: {goal: balanced\|population\|wealth\|tech\|security, primary: t3\|t2\|outpost, extra_t3: 0-4, max_sites}}` |

- Plans live in `userdata/colonisation_plans.json` (git-ignored; copied once from `cache/`), with every
  replaced version in `userdata/colonisation_plans_history.json` and a daily copy in `userdata/backups/`.
  `GET /api/colonisation/plans` lists them with progress (and deleted ones); `/plans/export` downloads
  everything; `POST /plans/import` brings an export back, or a system file from Raven Colonial (`unread` names
  the sites left out) (replaced plans go to history first);
  `GET /plan/<system>/history`, `POST /plan/<system>/snapshot {label}`, `POST /plan/<system>/restore {id}`.
  `POST /plan/<system>/raven` takes that system's Raven Colonial file and answers with the plan in it: `{text, added,
  changed, stay, removed[], unplaced[]}`. It saves nothing.
  A plan carries
  `slots: {body: {orbital, surface}}` — real slot counts — and `slot_totals: {orbital, surface}`,
  the system totals from the game, shared out over bodies without their own counts.
- Forecast sites carry `state: built|building|planned` (your tracked builds in the system match
  onto sites by facility; the `built` checkbox covers the rest), `journal`, `effects` (score
  deltas with multipliers), `economy`, `unlocks[]` and `need[]` (bill, or the depot's remaining).
  Also `milestones {total, built, building, next, complete}`, `unlocks[]`, `other_stations[]`,
  and `haul.buy_list[]` with `next` = the next unbuilt site's share.
- Projects carry `became {name, station_type, market_id, how}` — what a finished build turned
  into (same market, or a new port for a Colonisation Ship) — and `guess.facilities[]`.
- Escalation and economy weights are community-derived / estimated — see colonisation_model.py.

## Notes

- **Network intent (all EDSM/Spansh routes):** cache-only by default. `?fetch=1` permits a network
  call for anything not cached; `?refresh=1` also bypasses the cache. Responses may carry
  `unchecked: true` meaning *we never asked* — distinct from "not found". Legacy `cached_only=1`
  (sweep) and `edsm=1` (boxel survey) still work and only ever reduce network use.
- **Caching:** every EDSM/Spansh route is disk-cached under `cache/edsm/` with **no expiry** — cached data is served at any age and refetched only on an explicit `?refresh=1`. Responses carry a `cache` block (`age_days`, `fetched_at`, `approximate`) so the UI can offer a refresh. See
  [data-sources.md](data-sources.md#caching).
- **Graceful degradation:** external failures return partial data or an `{error}` field rather than a
  5xx — the sweep/modal still render from what's available.
- **Every EDSM/Spansh/Canonn request is routed through [net_gateway.py](../net_gateway.py)** — the only
  module allowed to open a socket to a provider. Per-provider throttling and the last 200 attempts
  (`GET /api/net-audit`) live there; per-route cache/fetch policy is unchanged and stays above it.
- **`in_dump` has three values:** `true`/`false` from `data/id64_names.json`, or `null` when that optional
  file is absent. Null means unknown, so nothing is called uncharted, and `/api/claim-nearby` returns `null`
  for `to_claim` and `re_fly`.
- **Other sites are refused:** any `/api/` request a browser marks as coming from another site gets a 403,
  reads included, so a web page can't spend your EDSM/Spansh calls.
- **Geometry limits:** sweep `radius` is one of 10, 20, 50, 70 or 100 (EDSM `sphere-systems` hard cap); shells are always 10 LY.
