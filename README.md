# Raxxla Hunter

A free companion for **Elite Dangerous** that runs on your own computer. It reads the journals the game writes while you fly, and shows you what's in them: where you've been, what you've found, what's left to scan, your fleet, mining, missions, combat, carrier and colonies.

It can also link to [Lighthouse of Raxxla](https://raxxla.app), where squadrons run jobs, pushes and surveys.

## Get it

Download the installer from [the newest release](https://github.com/djmatusiak/raxxla-hunter-app/releases/latest) and open it. It needs Windows 10 or 11, and no admin rights. To remove it, use Windows Settings > Apps.

The installer isn't signed yet, so Windows may warn you or refuse to open it. If it refuses, please don't switch off any protection for it.

## Is it safe?

- **Your journals stay on your computer.** Hunter only reads the game's files, and never changes them.
- **Lighthouse is optional.** Nothing goes there unless you link Hunter to it.
- **It looks things up online** at EDSM, Spansh, Canonn and EDAstro. Those lookups can include the names of the systems and stations you look at.
- **It checks raxxla.app for a new version** when it opens. That check sends nothing about you. You can turn that off, or everything online: see [Privacy](PRIVACY.md).
- **You can read all of the code.** It's right here.

## Run it from the code

You need Python 3.12.

```
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:8765. It works on Windows and Linux. To build the Windows app, see [The Windows app](docs/architecture.md#the-windows-app).

## Code signing policy

Releases aren't signed yet. Once SignPath Foundation accepts Hunter, this is how it will work:

- Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).
- Committer, reviewer and approver: [djmatusiak](https://github.com/djmatusiak). Changes from anyone else are reviewed before they go in, and every release is approved by hand.
- Privacy: [what Hunter sends, and how to switch it off](PRIVACY.md).

## Credits and licence

Hunter is free software under the [GNU GPL v3](LICENSE): use it, change it, share it, and if you share your own version, share its code too. The code in `vendor/` belongs to its authors and keeps its own licences.

Hunter stands on work other commanders did first: the Galactic Exploration Catalog, Canonn Research, EDSM, Spansh, EDDN, Raven Colonial, DaftMav, BGS-Tally, EDTS, and CMDR Arcanic and CMDR Regza for the green gas giant research. The Credits page in the app says who did what.

Hunter is a fan project. Elite Dangerous belongs to Frontier Developments, who don't make or endorse it.

---

# How it works inside

### Live journal ingestion
- Reads every `Journal.*.log` from your Elite install — auto-detected by scanning Steam libraries, overridable in `config.toml` ([config.py](config.py))
- Background watcher polls the journal directory every 2 seconds; when files change, the parse cache is invalidated and an SSE `change` event is pushed to all connected browsers
- Frontend receives the SSE event and re-fetches the active tab — no page reloads, no manual refresh while you fly. Spiral Sweep, Routes, and System Info live-refresh on `change` too, so badges flip from `untouched` → `honked` → `partial` → `fully FSS` and the notable-body chips / route progress update as you scan — all **without any new EDSM/Spansh call** (Sweep re-runs against its already-cached sphere via `cached_only`; Routes/System Info are local reads).
- Manual `↻ Refresh` button forces a re-parse on demand
- `⟲ Restart` beside it re-execs the **server process** — the only way to pick up a change to the Python — then waits for it and reloads the page, restoring the tab you were on. `⏻` unloads the app and drops you on a **launch page** with a Start button: it `execv`s into `standby.py` rather than exiting (113 MB → 31 MB, same pid, same port), because a browser page cannot start a server that isn't running. `Ctrl-C` still quits for real
- **The desktop icon never boots the app directly.** `raxxla-launcher.sh` opens an already-running server, or if nothing's listening, runs the stdlib-only dependency preflight (`check_deps.py`) and lands on the **launch page** — a missing package shows as a plain-English notice instead of a dead browser tab. The app itself only starts once you press **▶ Start server** there
- **Auto-stop.** With no browser tab open (`/api/events`'s connection count at zero) for `auto_stop_idle_minutes` (default 2), the server drops itself to the launch page the same way `⏻` does — a reload's brief disconnect/reconnect is nowhere near that window, so it only fires once every tab is actually closed. `0` disables it
- Connection state is shown by the live-dot indicator in the header

### Recovered visited-systems cache ([parser.py](parser.py), [id64.py](id64.py))
The journals only reach back to when journal-collection began (2026-02-28), but the commander has visited far more systems across years of play. The full history is read straight from the game's binary `VisitedStarsCache.dat` (auto-located under the Proton prefix's `AppData/Local`, synced from Frontier's servers), unioned with the legacy `visited_cache.csv`, and folded in by `merge_visited_cache()`:
- Every visited SystemAddress (id64) is decoded to galactic coordinates **offline** by `id64.decode_coords()` — no EDSM/network call. The decoder is verified against 2,910 ground-truth systems (median 13.7 ly, all inside their boxel).
- Systems already in the journals are flagged `in_visited_cache` and have coords backfilled if `StarPos` was missing.
- Systems the journals never saw become location-only `cache_only` stubs — no scan detail, but full coordinates. Names are recovered in two stages: first a **local id64→name map** (`data/id64_names.json`, harvested from a Spansh dump), then **offline procedural generation** ([procgen.py](procgen.py)) for the truly-lost ids (visited but never uploaded, so no name in any database). Together they reach ~99% name coverage. Generated names carry a `generated_name` flag (trust-but-verify); only ~36 hand-authored-region systems, which the generator safely refuses, keep an `[unmapped <id64>]` placeholder. All still map and distance-score.
- The CSV is unioned in (not replaced) so **lost ids** — systems visited but never uploaded, which a server-side resync would drop — survive.
- These broaden the **visited count**, the **galaxy map** (incl. deep-space treks that never score on Sol-proximity), **location-based candidate scoring** (Old Worlds / distance tiers), and the **sweep cross-reference** (shown with a dashed `visited` badge — "you've been here, but we don't know how thoroughly").

### Canonn / GEC known-location catalog ([canonn.py](canonn.py))
Where signal classification only knows a POI after *you've* flown there, this is the *community's* map of known locations — **4,146 sites across 1,929 systems**: Guardian ruins, Thargoid structures, tourist beacons, Canonn listening posts, and GEC scenic sites. Sourced from Canonn and the Galactic Exploration Catalog into `catalog.db`. Systems are matched by normalized name with a SystemAddress cross-check — **pure local lookups, no per-jump network calls**. Surfaces as `poi_kinds[]` badges on the galaxy map and full `canonn_sites[]` on the system detail, and feeds the route planner.

`catalog.db` is **not tracked in git** and not shipped — it carries per-commander state (`visited` flags, some hand-checked via a checklist, others journal-reconciled) alongside the community data, so it isn't safe to commit or share. The server builds it automatically from live community APIs the first time it's missing (`scripts/build_catalog.py`, run at startup — see [`app.py`](app.py)), so a fresh clone needs no manual step. Rebuild by hand any time from **Settings → Canonn/GEC catalog → Rebuild**, or `python3 scripts/build_catalog.py` — note a rebuild is a clean slate: it does not restore any visited checkmarks you'd set since the last build.

### Route planner ([planner.py](planner.py))
Turns any set of our systems into a flyable itinerary. Pick a start (Sol / current / any system), a source (Canonn POIs or top candidates), and optional filters (unvisited-only, a bubble around a focal system, specific POI kinds); a greedy nearest-neighbour tour orders the waypoints and reports leg + cumulative distance and an estimated jump count. Coordinates for POI systems come from your known systems or an **offline id64 decode**, so the ~1,000 catalogued systems you've never visited are still routable. (Distinct from `routes.py`, which *reads* external Spansh plotter exports.)

### Parsed event coverage ([parser.py](parser.py))
| Event | What it captures |
|---|---|
| `Fileheader` / `Commander` / `LoadGame` | Session list, commander name, current credit balance |
| `Statistics` / `Rank` / `Promotion` / `Progress` | Commander lifetime-totals snapshot + pilot/superpower ranks (with Elite tiers) + Combat/Trading/Mining profit blocks — powers the **Commander** tab, including segmented rank-progress bars (with an estimated credits-to-next-tier for the four ranks whose tier thresholds are publicly known: Trade/Exploration/Mercenary/Exobiologist) |
| `MultiSellExplorationData` / `SellExplorationData` / `SellOrganicData` | Exploration & exobiology turn-ins → live "since snapshot" profit delta so the Commander page matches the in-game Codex |
| `Scan` (astrometrics) | `AxialTilt`, `RotationPeriod`, `OrbitalInclination`, `Age_MY`, `AbsoluteMagnitude` — captured for the Superlatives **Records by attribute** table. Present in the journals all along but previously dropped; without them a personal best can't be compared to EDAstro's leaderboard for the same attribute |
| `Scan` (spectral) | `Subclass` + `Luminosity` — the other two thirds of a star's label. The game prints `TTS5 Va`; the journal stores it as `StarType` + `Subclass` + `Luminosity`, and without the latter two the app could only ever say "an M star", never *which* M star. Powers the **Stellar** glossary. **Subclass 0 is falsy and must survive the capture** — `B0 Vz` is one of the commonest labels in a real save |
| `Loadout` | Current ship's fitted modules (slot/category/engineered blueprint+level/experimental), filtered to non-cosmetic slots, named as the outfitting screen names them (`MODULE_NAMES`: `hpt_drunkmissilerack_fixed_medium` → "Pack-Hound Missile Rack (Medium, Fixed)", `int_powerplant_size8_class5` → "Power Plant (8A)"; bulkheads by grade, e.g. "Lightweight Alloy") and with game blueprint names (`BLUEPRINT_NAMES`, e.g. `PowerDistributor_HighFrequency` → "Charge Enhanced Power"). A module the table lacks takes the journal's own `*_Localised` name from `ModuleBuy`/`ModuleRetrieve`/`StoredModules` etc. before falling back to a de-snaked ID — powers the **Fleet** tab's per-ship fits |
| `LaunchSRV` / `LaunchFighter` / `DockSRV` / `DockFighter` / `RestockVehicle` | Which vehicle is in which ship's hangar, credited only to the ship you were in at the time and voided when that hangar is refitted — the **Fleet** tab's hangar stats. The livery-screen vehicle pick writes nothing, so a hangar shows "?" until one of these fires |
| `StoredShips` / `ShipyardSwap` | Fleet snapshot (type/name/value/location/in-transit) across home and remote stations — powers the **Fleet** tab (under Commander). The snapshot only fires at a shipyard and never includes the ship you're sat in, so later `ShipyardSwap` events are replayed onto it: board a ship and it leaves storage, park one and it rejoins. Without that, the ship you parked stays invisible until your next shipyard visit. Ship display names prefer the journal's own `ShipType_Localised` over the built-in table, so newly released hulls render correctly |
| `Died` | Death log with system, ship flown, and killer (name/ship/rank when the journal has `Killers` data), distinguishing Thargoid Scout vs Interceptor kills |
| `ProspectedAsteroid` / `MiningRefined` / `AsteroidCracked` / `LaunchDrone` | The **Mining** tab, including **Sessions** — the log grouped into contiguous work in one ring. None of these events names a location, so `SupercruiseExit` with `BodyType: PlanetaryRing` is tracked as the ring you're currently in and ridden onto each event. Each session's ore is then followed back out via a per-commodity FIFO inventory to sales, to tritium burned as carrier fuel (`CarrierDepositFuel`, valued at avoided cost since it earns nothing), or to ore lost when the ship was destroyed (`Died`, capped at the hold's last `Cargo` count; `CargoTransfer` keeps carrier cargo out of it). Ore with none of these gets no fate. See [mining_sessions.py](mining_sessions.py) |
| `LaunchSRV` / `DockSRV` (Rhino only) / `MaterialCollected` (Raw, Rhino only) / `SAASignalsFound` (`$PlanetaryMiningLocation_Name;`) | Surface mining sessions (the Rhino SRV, ~Sept 2026) — same **Mining Sessions** model, grouped by `body` instead of `ring` since the ship drop-deploys the SRV rather than landing (no `Touchdown`/`Liftoff` pair fires). Raw materials collected alongside the refined ore tally separately as `raw_materials{}`. **Planetary > Bodies** ranks every body with mining locations as candidate, surveyed or proven ([mining_bodies.py](mining_bodies.py)). **Planetary > Deposits** is a library of spots you mark from `Status.json` or an F10 `Screenshot` event ([deposit_store.py](deposit_store.py)). See [mining_events.py](mining_events.py) |
| `LoadGame` / `GameModeChange` / `Missions` / `Materials` / `ShipLocker` / `PowerplayMerits` | The **Operations** activity. Launching a run and coming back are both logins, so its start, end and name are exact, and its reward is what your credits, materials and locker gained between them. Site visits (`"$Operations_"`-prefixed `SupercruiseDestinationDrop` / `Docked`) say where it was. Merc Coins are only a lifetime total. See [operations_runs.py](operations_runs.py) / [operations_scoring.py](operations_scoring.py) |
| `Powerplay` / `PowerplayMerits` / `PowerplayRank` / `PowerplayJoin` / `PowerplayDefect` / `PowerplayLeave` | The **Commander** page's Powerplay card: standing, next rank and merits by week and system. See [powerplay.py](powerplay.py) |
| `RedeemVoucher` / `MissionCompleted` / `MarketSell` / `SellExplorationData` / `MultiSellExplorationData` | What you did for a faction in a system, counted only for squad pushes you joined. See [faction_work.py](faction_work.py) |
| `MissionAccepted` / `MissionRedirected` / `MissionCompleted` / `MissionFailed` / `MissionAbandoned` / `Missions` | The **Missions** tab: an Open board (what's on your panel now, where each sends you, reward, live countdown, ready-to-hand-in after a redirect) checked against the login `Missions` snapshot, and a filterable History with payouts, material rewards and faction effects. See [mission_events.py](mission_events.py) / [mission_scoring.py](mission_scoring.py) |
| `CargoDepot` (+ `Cargo` / Cargo.json) | **Missions** collect / delivery progress: tonnes delivered on wing jobs, plus what's aboard toward each open collect or delivery job |
| `MissionAccepted` passenger fields + `StarPos` | **Missions** passenger trips: who's aboard and light years covered toward the destination |
| `CommunityGoalJoin` / `CommunityGoal` / `CommunityGoalReward` | The **Community Goals** tab's table — goals joined, contribution/tier/rank while active, reward paid. Plus a **Turned in** column cross-referencing your own `MarketSell` deliveries, exobiology sales, bounty/combat-bond cash-ins, and missions accepted at that CG's system + station inside its active window, since the journal never marks any of them as being *for* a CG. Tonnage and revenue are exact; profit is FIFO-matched and so only covers cargo you were also seen buying — salvaged or mined deliveries read as *profit unknown*, never `0 Cr`. See [community_goal_scoring.py](community_goal_scoring.py) |
| `MarketBuy` / `MarketSell` | The **Trading** tab: a chronological trade log, FIFO-matched round trips, repeated-route detection, and the **Ores ledger** — combined bought/sold totals per high-value ore (tritium, platinum, osmium, painite, gold, silver…) with the markets behind each. Neither event names its system or station, so the system comes from the last jump before the trade and the station from the trade's `MarketID` matched against `Market`/`Docked`. The ledger is gross, not FIFO-matched, because ore you mined has no purchase to pair with and fuel you burned has no sale — both vanish from a round-trip view. See [trading_scoring.py](trading_scoring.py) |
| `CarrierStats` / `CarrierBankTransfer` | Carrier identity/position plus `Finance.CarrierBalance`/`ReserveBalance`, folded into a single "Credits (liquid)" figure alongside personal credits — and the **Carrier** tab's Finances panel. The journal states a *balance*, never a cashflow (upkeep is charged weekly with no event; market income is invisible), so that panel shows observation windows rather than transactions, with the weekly rate inferred from quiet windows. See [carrier_finance.py](carrier_finance.py) |
| `CarrierLocation` / `CarrierJump` / `CarrierJumpRequest` | The **Carrier** tab's hop log. Built from position reports rather than jump events, because `CarrierJump` only fires when you're docked aboard and would miss every hop you sat out; requests are intent, not movement, so they never create a hop. See [carrier_log.py](carrier_log.py) |
| `Friends` / `ShipTargeted` / `ReceiveText` / `Wing*` / `PVPKill` / `Interdicted` / `Died` / `FSSSignalDiscovered` (carriers) | The **Contacts** tab: other commanders' online sessions (only while your game runs), a when-they-play heatmap over your own hours, scans, chat, PvP, and a sightings trail for a carrier you link to them. The journal never gives another commander's location — only being near them places them. See [contacts.py](contacts.py) |
| `LaunchSRV` / `LaunchFighter` | Last-launched buggy/fighter loadout — the journal only ever reveals vehicle-bay contents at the moment of launch, not as standing inventory, so this is a "most recently flown" hint, not a live bay readout |
| `FSDJump` / `CarrierJump` | Jump log, system positions, distance from Sol |
| `Location` | System state on game load |
| `FSSDiscoveryScan` | "Honked" flag, FSS progress, body count |
| `FSSAllBodiesFound` | Fully-FSS flag |
| `Scan` | Star types, planet classes, terraform state, rare-class tally (Earth-like, Ammonia, Water world, exotic gas giants…); per-body **physical detail** (atmosphere, volcanism, surface gravity/temperature, mass, radius, landable), **rings/belts** (class per ring) plus `ReserveLevel` (Pristine/Major/Common/Low/Depleted — only present when the body has rings), and **orbital geometry** (semi-major axis, period, eccentricity, mean anomaly, parents) — powers the System Info orrery; first-discovery credit via `WasDiscovered` on the chronologically first Scan per system |
| `SAAScanComplete` | Per-body DSS-mapped flag |
| `SAASignalsFound` / `FSSBodySignals` | Per-body signal breakdown — biological/geological counts, genera, **planetary mining location count** (`$PlanetaryMiningLocation_Name;`, into its own `mining_location_count` field — the Rhino's hunting grounds; a body-level count only, the journal never reveals which minerals sit at which numbered location), **and non-bio/geo surface signatures** (Thargoid, Guardian, Human) into `other_signals`. `FSSBodySignals` fires from the honk/FSS, so these surface *before* you DSS-map |
| `ScanOrganic` | Per-genus Log/Sample/Analyse progress and species list |
| `ScanBaryCentre` | Multi-body orbital systems |
| `FSSSignalDiscovered` | Passive signal detection incl. USS tracking (filtered to interesting types — see Anomaly notes) → `unresolved_uss`; classified for the UI into **landmarks & phenomena** (beacons, listening posts, generation ships, notable stellar phenomena, wreckage) vs. transient bubble noise — carriers/stations excluded from name matching |
| `USSDrop` | *Space* USS you dropped into → `investigated_uss` (type + threat). Only path non-human contacts in space are logged — never `FSSSignalDiscovered` |
| `MaterialCollected` | Alien materials (Thargoid `tg_*`/`unknown*`, Guardian `guardian_*`) → `alien_materials`, attributed to the current system. Only journal trace of a **surface** non-human site — Sensor Fragment pickups etc. are never logged as signals |
| `Touchdown` / `Liftoff` | Landing/liftoff at a ground POI → `surface_pois`: the body **and exact lat/long** of non-human / Guardian / phenomena sites (classified from `NearestDestination`, e.g. `$POIScene_Wreckage_UA;` = non-human signature). The only place a surface site's coordinates are recorded |
| `SupercruiseDestinationDrop` | Clears an awaiting USS as "investigated" — only when the drop `Type` is a USS (not carriers/stations/bodies) |
| `CodexEntry` | Frontier-flagged discoveries with NEW-entry detection, category/subcategory, region, and **surface lat/long + EntryID** — powers the **Codex** lore-archive tab |

### Per-system record ([parser.py:72-104](parser.py#L72-L104))
Every system tracked builds up a record with: visits, first/last seen, FSS state, scanned bodies, star/planet tallies, codex entries, signals, investigated USS (Thargoid/anomaly drops + threat), alien materials (surface Thargoid/Guardian sites), barycentres, per-body biology (genera, Log/Sample/Analyse counts, mapped flag), per-body physical detail (atmosphere, volcanism, gravity, temperature, mass, radius, landable) and rings/belts, system-level biology roll-up (`bio_total` / `bio_analysed`), and **`first_discovery`** — `True` if you were the first commander to log this system, `False` if it was already known on arrival, `None` if no Scan has fired yet.

### Candidate scoring ([scoring.py](scoring.py))
Every system in the candidate pool (visited *or* EDSM-known via Spiral Sweep) is scored against weighted Dark Wheel breadcrumbs:

| Breadcrumb | Weight | Source |
|---|---:|---|
| Binary neutron star pair | 50 | Holdstock novella decoding |
| Old Worlds Cluster member | 40 | 1984 Elite tech-constraint canon |
| Within 100 LY of Sol | 20 | Pre-FSD ship range |
| Within 500 LY of Sol | 10 | Pre-FSD ship range |
| Near a Raxxla **search anchor** | up to 30 | Proximity to a galaxy-wide anchor (Galactic-Core Siren Song, Pleiades, Witch Head, Old Worlds/Lave, Shinrarta, HIP 22460), tapered by distance band — makes ranking work far from Sol |
| Has codex entry | up to 15 | Frontier auto-flagging |
| **Black hole + Earth-like** (combo) | 15 | "Doorway" + habitable in one system |
| Black hole present | 12 | "Doorway between dimensions" lore |
| **Black hole + neutron** (combo) | 10 | Compound gravitational oddity |
| **Stellar "wheel"** (4+ stars) | 6 | Gravitationally complex, on-theme |
| Earth-like world | 10 | Raxxla = habitable |
| Single neutron | 8 | Partial breadcrumb |
| Ammonia world | 8 | Frontier exotic-habitable hint |
| Unresolved USS (interesting types only) | 5 | Could mask hand-placed assets |
| Multiple barycentres | 4 | Gravitationally interesting |
| Needs revisit (honked, not fully FSS) | 2 | — |

Far-away null-score systems are filtered out to reduce noise. For unvisited EDSM-known systems shown in a Spiral Sweep, score is computed against a synthesized record (coords + name) so location-based breadcrumbs (Old Worlds, distance tiers) still flag.

### Anomaly detection ([parser.py:334-435](parser.py#L334-L435))
Post-pass over parsed data flags:
- `unhonked` — jumped in and out of a system without an FSS Discovery Scan
- `partial_fss` — honked but never finished surveying ("Discovery scan saw N bodies — only X individually identified")
- `binary_neutron` — two or more neutron stars in one system (Dark Wheel match)
- `earthlike` / `ammonia` / `black_hole` — rare body classes
- `unresolved_uss` — **interesting** USS signals never investigated. Only counts USSType `$USS_Type_Anomaly`, `$USS_Type_NonHuman`, `$USS_Type_Aftermath`, `$USS_Type_MissionTarget`. Mundane bubble spawns (Convoy, Salvage, WeaponsFire, DistressSignal, …) are filtered out.
- `codex_entry` — every codex hit, NEW entries marked
- `missed_biology` — DSS shows N biologicals, you analysed fewer than N genera (raised when ≥3 missed)

### Spiral Sweep planner ([sweep.py](sweep.py))
Pick a focal system; the app fetches every EDSM-known system within a sphere around it, organises them into concentric shells by distance from the centre, and cross-references each row with your local journal data so you can fly a deterministic outward sweep.

- **Centres**: 130-option datalist autocomplete combining every system in your journals with all Old Worlds Cluster + lore systems from [lore.py](lore.py). Defaults to your most recent jump destination.
- **Geometry**: radius steps of 10 / 20 / 50 / 70 / 100 LY (100 is EDSM's `sphere-systems` hard cap), always in 10 LY shells. The steps add up: a bigger radius only downloads the part you don't have, and parts a nearby saved sweep already covers are copied. **Saved sweeps** lists everything on disk.
- **Per-system enrichment**: distance from centre, status badge (`untouched` / `honked` / `partial` / `fully FSS`), score + breadcrumb hits, primary-star type, scoopable, permit-locked, population, codex count, **`1st disc`** pill if you got first-commander credit, **`bio N/M`** pill (green = complete, orange = partial), and notable-feature chips including **`TG`/`GDN`/`NSP`** when your journal has recorded Thargoid / Guardian / notable-stellar-phenomena presence in that system.
- **Filters**: All / Untouched only / Honked-or-partial / Score ≥ 20 candidates. Client-side, no refetch.
- **Uncharted systems you've charted**: a system in your journals (with a `StarPos`) that EDSM's sphere and the local Spansh dump both lack is added to the shell's ordinary system list — real place, journal name (not an id64 guess), exact distance, and live scan/map/bio progress. It carries an `uncharted` chip (EDSM and Spansh still lack it) and gains `captured` (your uploader will sync it). Reported as `◈ N yours` per shell. No boxel-inference guessing in the shell rows: an empty shell just means EDSM has no coverage of that area.
- **Unrecorded systems (◇ dialog)**: systems that provably exist (a plotted NavRoute hop, or a gap in a boxel's numbering where the whole cube sits inside the sphere) but that EDSM, Spansh, the id64 map, your journals and VisitedStarsCache all lack. Listed in a dialog, never in the rows, with name + copy button, evidence tier, a distance range to the cube (exact for plotted hops) and what the mass code could hold. The journal settles each one on arrival (first discovery vs already discovered), with a per-region hit rate.
- **Caching**: the sphere is saved in slices (`cache/edsm/sphere_slice__<centre>__<from>-<to>.json`), kept for good and shared by every radius. Building what you already have is pure local work, and a failure part-way keeps the slices that landed; the sweep header shows the data's age and offers an explicit refresh.
- **Live updates**: SSE `change` events trigger a sweep refetch when journals change, so badges update as you fly.
- **Workflow**: open the in-game galaxy map alongside the dashboard. Systems present in the sweep are EDSM-known (someone uploaded data — usually the first discoverer). Systems visible in the galaxy map but **absent** from the sweep are likely first-discovery candidates. Caveat: EDSM only knows about systems uploaded via EDDiscovery / EDMC plugins; non-uploaders are invisible to the cross-reference.

### Missed-biology report
A dedicated tab and `/api/biology/missed` endpoint that compares `SAASignalsFound` biological counts against `ScanOrganic` Analyse-state per genus. For each affected body, you get:
- Total biologicals vs. genera you've actually analysed
- Per-genus status: `complete` / `partial` (Log or Sample without Analyse) / `missing`
- DSS-mapped flag, planet class, distance from Sol
- Sortable by most-missed, closest-to-Sol, or most biologicals total

### Lore reference data ([lore.py](lore.py))
Static, in-app reference:
- **Old Worlds Cluster** — 14 canon 1984 Elite "fixed" systems (Lave, Diso, Leesti, Reorte, Zaonce, Orrere, Tionisla, Riedquat, plus novella worlds), with distances and lore notes
- **Other lore-significant systems** — Sol, Sirius, Shinrarta Dezhra, Achenar, the Pleiades hotspots, Witch Head, etc.
- **Breadcrumb explanations** — each weighted scoring rule with its in-fiction source
- **Lore signals & mysteries** (`LORE_SIGNALS`) — Elite's spectral/audio signals from Canonn's Background Lore Index (Landscape Signal / Siren Song, Numbers Stations, Cobra Signal, Patreus Days, Shamash, Joy Senne). Entries with a triangulated galactic XYZ are cross-referenced against visited systems (`/api/lore` returns nearest-visited + distance); the Landscape Signal source (≈ `14.97 / −25.04 / 25894.96`, near Sgr A*) is the first located one

### Canon Codex ([canon.py](canon.py))
A curated in-fiction field guide with five selectable categories — **◈ Guardian** (ruins layouts,
structures, beacons, artefacts, the Raxxla thread), **⬡ Thargoid** (post-war state, vessel classes,
barnacles, structures/spires, ammonia worlds, Meta-Alloys), **★ Stellar Objects** (black holes,
neutron/white-dwarf jet cones, ELWs, Wolf-Rayets, protostars, Sgr A*), **◎ Notable Sights** (see
below), and **⬢ Gathering Sites** (Dav's Hope, Jameson crash site, crystalline shards, brain trees,
bark mounds, HGEs) with real system/body/lat-long coordinates.

**Notable Sights** is the one category computed entirely from your own log. Where Stellar Objects
asks *what is that thing?*, this asks *why is that arrangement worth the fuel?* — worlds sitting
where moons belong, rings on stars that should have blown them clear, twin Earths, 3 g surfaces,
bodies going round in hours. Each entry matches via `{"kind": "detector"}`, delegating to
[rarity_detectors.py](rarity_detectors.py), so the codex count and the ✦ Notable chip on a system can
never disagree — there is one definition of "striking", surfaced twice.

The open hunt there is **A World Racing a Dead Star**: a body orbiting a neutron star, black hole, or
white dwarf in under 24 hours, close enough that the star visibly tracks across the sky from the
surface. Across a 3,468-system log, 33 bodies orbit a remnant and the fastest takes 389 hours — so it
currently matches nothing, which is the point. It's a target, not a gap in the data.

Each entry cross-references itself against **your** footprint via a `match` spec — the card shows
`✓ N in your log` with the nearest matching systems as clickable chips, or `not found yet`. Matching
runs over the parsed journal (star types, planet classes, genera, alien materials, signals) and the
Canonn catalogue (`poi_label` matches the catalogue's `entry_name`, so barnacles don't count as
spires). Pure-local, no network. Categories with fixed sites also get a **⇢ Plan a run** button — a nearest-neighbour tour of every site in the category (`/api/plan-route?source=canon`), with stops, total LY and estimated jumps. See [docs/features.md](docs/features.md#canon-codex).

### Galaxy map
A custom **Canvas-2D** renderer (`galaxyMap` in app.js) of your full visited footprint — **no WebGL
(works in Brave), no Plotly**. Own orthographic orbit projection with the galactic plane correct
(top-down looks down the thin Y axis onto the X–Z disk, core toward +Z). Orbits **Sgr A\*** (pivot
follows pan); drag / Q E T G rotate, W A S D pan, scroll / Z X zoom, click a system to open it. View
presets (top-down / tilted / edge-on), range filter, **discovery-status** colouring, distance rings
from Sol, starfield backdrop, and Sol / Sgr A* / Raxxla anchors as landmarks. Your **ship** and **fleet
carrier** ride on top with a dashed tether; sharing a system nests the ship inside the carrier's hexagon
(*docked*), decided on the system name rather than on how close the two dots land.

### EDSM enrichment
- Per-system: click into any system → `/api/edsm/system/<name>` proxy fetches system info + body list. Disk-cached at `cache/edsm/sys__*.json` and `cache/edsm/bodies__*.json`; served at any age, refetched only with `?refresh=1`.
- Bulk sphere: Spiral Sweep fetches `/api-v1/sphere-systems` once per slice of distance around a centre and caches to `cache/edsm/sphere_slice__*.json` indefinitely (refresh is explicit).
- 6-10 second timeouts, identifying User-Agent, all failures degrade gracefully.

---

## API

| Method | Path | Returns |
|---|---|---|
| GET | `/` | Static dashboard |
| GET | `/api/summary` | Commander, journal-dir status, totals (jumps, systems, honked, fully FSS, anomaly count, codex count, event-type counts) |
| POST | `/api/refresh` | Force re-parse, returns fresh summary |
| GET | `/api/server` | Process status → `{pid, started_at, uptime, host, port, controls, python, argv}`. `started_at` is the restart witness — `execv` keeps the pid |
| POST | `/api/server/restart` | Re-exec the process (picks up Python changes). Loopback bind + local caller + `X-Raxxla-Control: 1`, else `403` |
| POST | `/api/server/stop` | Unload the app: exec into `standby.py`, which holds the port and serves the launch page. Same gate |
| POST | `/api/server/start` | **Served by standby only.** Exec back into `app.py`. Same gate |
| GET | `/api/jumps` | All FSDJump/CarrierJump events |
| GET | `/api/system-index` | One row per visited system, enriched with the same local-only fields Spiral Sweep/Routes compute (scan/map/bio progress, feature tags, notable/anomaly score + categories, unclaimed value) — powers Jump Log's bulk filter/sort without a per-system fetch. No network, no per-system disk-cache read |
| GET | `/api/superlatives` | Record-holders across your own logs — largest star, largest black hole, most bodies/distinct types/stars/high-value worlds, widest orbit span, most compact system, greatest temperature range. Local-only; see `local_superlatives.py` |
| GET | `/api/stellar` | The Stellar glossary: all 51 journal `StarType` codes with their physical envelope and a six-step Common→Legendary rarity tier, each carrying your own census — count, share, distinct `TTS5 Va`-style labels, record-holders, the planet classes actually found alongside — plus a per-galactic-region breakdown. Local-only; see `stellar.py` |
| GET | `/api/systems?limit=N` | Top-N ranked candidate systems |
| GET | `/api/galaxy` | Full visited footprint (journal + recovered cache) with coords + score + `poi_kinds[]` (Canonn/GEC badges) — powers the galaxy map |
| GET | `/api/system/<name>` | Full per-system record (bodies, scans, signals, codex, organic, first_discovery, bio totals) + `canonn_sites[]` catalogued POIs |
| GET | `/api/canonn/xeno` | Community Guardian-ruin + Thargoid-site catalogue (Canonn) cross-referenced with your visits → `{sites[], total, visited, systems}`; each site `{system, body, category, entry_name, site_type, visited, dist_from_sol}` (local, no network) |
| GET | `/api/naming-anomalies` | Hand-placed system names — curated labels matching no procedural or catalogue convention (Delphi's engine name is `Synuefe IU-M d8-N`) → `{systems[], total, deep}`, each `{name, system_address, dist_from_sol, underlay, visited, in_dump}`, deepest-first (local, no network) |
| GET | `/api/anomalies?type=…` | Anomaly stream, optional type filter, capped at 500 |
| GET | `/api/stats` | Commander lifetime totals from the journal `Statistics` dump + `LoadGame` credits: liquid credits, net worth, exploration & exobiology profits/counts, **ranks** (+ progress, incl. Elite tiers), the snapshot's `statistics_at` timestamp, a **`since_snapshot`** live delta (exploration/organic turn-ins logged after the snapshot, so profit cards match the in-game Codex), plus an app-parsed cross-check |
| GET | `/api/biology/log` | Full exobiology catalogue — every body with recorded biology, per-genus Log/Sample/Analyse status + species, and roll-up totals (bodies/genera/species/systems) |
| GET | `/api/nonhuman` | Galaxy-wide Thargoid/Guardian catalogue: per-system USS, materials, landed `surface_pois` (body + lat/long) and body signals, sorted nearest-Sol |
| GET | `/api/codex` | Codex lore archive: your discoveries **deduped** + grouped by category (Astronomical / Biological-Geological / **Xenological-Guardian**), NEW-flagged, distance + region + lat/long enriched, plus **tourist-beacon locations** (titles are journaled; body text isn't) |
| GET | `/api/biology/missed` | Bodies with un-analysed biologicals |
| GET | `/api/sweep?center=<name>&radius=<10\|20\|50\|70\|100>&cached_only=<0\|1>` | Spiral sweep payload — concentric shells of EDSM-known systems with status, score, first-discovery, bio, notable-body `features[]`, and primary-star metadata. `cached_only=1` = live refresh, cache-only, no network. Systems in your journals that EDSM's sphere and the local Spansh dump both lack are added as `uncharted:true` rows (exact distance, live progress); top-level `gaps_charted` (per shell: `charted`) counts them |
| GET | `/api/sweep/center-options` | Autocomplete pool: every visited system + all lore systems |
| GET | `/api/routes` | Summaries of saved Spansh plotter exports in the library's `routes/`, **fleet-carrier plots included** (local, no network) |
| GET | `/api/routes/<file>` | One saved route → ordered waypoints with `features[]`, landmarks, and journal-cross-referenced status. Carrier routes add per-stop `carrier` detail (leg ly, tritium burnt, `tritium_onboard` reserve, tritium to load, minable icy ring/pristine) and route totals |
| POST | `/api/routes/import` | Import a plotter or fleet-carrier JSON export into the library's `routes/` (a local file write — the fetch was your browser's, not ours) |
| GET | `/api/carrier/tritium` | The carrier's tritium position → `{tank, tank_at, reserve, reserve_known, aboard, ship_hold, mined_since, loaded_since, unloaded_since, deposited_since, movements[]}`. Tank derived from journals; reserve tracked from your baseline (local, no network) |
| POST | `/api/carrier/tritium` | Set the reserve baseline: `{"reserve": <tonnes>}`, or `{"reserve": null}` to forget it. Every journal movement after it is applied on top |
| GET | `/api/plan-route?source=<canonn\|candidates>&start=<sol\|current\|name>&unvisited=1&near=<name>&radius=<ly>&kinds=<…>&max=<n>&jump_range=<ly>` | Build a flyable nearest-neighbour route over our own systems (Canonn/GEC POIs or top candidates) → ordered waypoints with leg/cumulative ly + estimated jumps (local, no network) |
| GET | `/api/corridor?to=<system>&from=<system>&jump_cap=<ly>` | Point-to-point route through *your own systems only* — a min-bottleneck path that reconstructs a corridor you actually flew. Each waypoint carries re-scan flags (`cache_only`/`honked`), `generated_name`, `poi_kinds`, leg/cumulative ly; response adds `max_jump_ly` + `rescan_targets` |
| GET | `/api/claim-nearby?center=<system\|current>&radius=<ly>` | Local claim-sweep — *all* your visited systems within `radius` of a focal system (not just a through-route), nearest-first, each enriched like a corridor stop → `{center, radius, systems[], total, to_claim, re_fly}` (local, no network) |
| GET | `/api/boxel?system=<system\|current>&id64=<n>&limit=<n2>&span=<1-2>` | Enumerate the whole boxel containing `system`, naming every sibling offline from the id64 → `{system, mass_code, boxel_size, coords, you, siblings[], neighborhood, proven_roster, visited, known, unvisited, beyond, to_claim}`. Contiguous numbering means the highest sequence number on record proves every lower one exists; ones you've never visited are flagged (**not** a claim nobody has them — the dump only covers systems you've visited). `neighborhood` scores the surrounding same-mass-code cubes; pass `id64=` to hop to a cube you've never visited (local, no network) |
| GET | `/api/boxel-survey?system=<system\|current>&id64=<n>&mass=<a-h>&edsm=<0\|1>&limit=<n2>` | Feeds the **Boxel 3D** tab — the boxel roster reshaped for the Canvas-2D viewer with GEC POIs, biology, and optional EDSM community coverage → `{generated, gecCategories[], massReference[], center, edsmChecked, boxels:[{name, massCode, edge, totalSysMin, visited, fullScan, edsmKnown, unvisited, unknownCommunity, gecTotal, bioDistribution, systems[]}]}`. Status splits **you** / **community-known (not you)** / **virgin (nobody)** / **unchecked**. `edsm=1` (explicit Survey/search) checks EDSM (cached/throttled), establishes a never-visited cube's roster, and resolves a catalogue name (`HIP 9221`) to the `mass` cube at its EDSM coordinates. `edsm=0`/absent (tab open, live SSE refresh) is cache-only — no fetch, so a journal write never hits the network |
| GET | `/api/lore` | Old Worlds, other lore systems, breadcrumb table, and **search anchors** (galaxy-wide scoring points, each with the nearest system you've visited) |
| GET | `/api/canon` | Canon Codex — curated Guardian / Thargoid / Stellar / Notable-Sights / Gathering reference, each entry cross-referenced against your footprint (`you.count` + nearest systems). Sights match via `{"kind": "detector"}` → `rarity_detectors`. `?category=` filters |
| GET | `/api/edsm/system/<name>` | EDSM info + bodies for one system, disk-cached; `?refresh=1` to refetch |
| GET | `/api/version` | Current state version (bumped on journal change) |
| GET | `/api/events` | Server-Sent Events stream — `change` on journal mutation, heartbeat every 15s |

---

## Frontend ([static/](static/))

Vanilla JS, no build step (Plotly only for the Frontier + route mini-maps, and **only fetched when you open one of them** — it's ~3.5 MB from a CDN, so loading it up front delayed first paint of every tab and hung the app on a machine with no internet; the Galaxy Map is custom Canvas-2D and needs nothing). Eighteen tabs:

- **Lighthouse** — the front page: your squad on raxxla.app, its faction, the systems it wants, your jobs and your profile
- **Collection** — the collection ledger: `have / total` per category, each card expanding in place into a sortable list of everything in it, found or not. Denominators are labelled `complete` / `reported` / `none`, and only a genuinely complete set shows a percentage
- **Stats** — commander lifetime totals (credits, net worth, exploration & exobiology profits/counts) from the journal `Statistics` dump, no network
- **Jump Log** — every hyperspace jump in your journal history, one row per system (`/api/system-index`), the same chip vocabulary as Spiral Sweep/Routes: scan/map/bio/feature/notable/anomaly status visible without opening a system. Filterable by star-type/body-type/"found there" feature tags, the ✦ notable score, the ◈ anomaly channel's categories (folded in from the old Anomalies tab's "My anomalies" mode — hand-placed names, non-human presence, wandering/eccentric orbits, listening posts, ancient probes, ceremonial comms), and "unfinished business" facets (unclaimed bonus, unhonked, partial FSS, pre-log survey gap — folded in from the old Leftovers tab). Required pills combine per a Match ALL/ANY toggle; excluded pills always narrow. Carrier jumps (`CarrierJump` events carry no `JumpDist`) get a 🚚 **Carrier Jump** chip in the Jump column instead of a blank cell. The galaxy-wide "Uncharted leads" hand-placed-name scan (systems you've never visited) lives in the Raxxla tab instead, since it structurally can't be a per-jump filter
- **Non-human** — your journal Thargoid/Guardian traces (the community catalogue is on Catalogued POI)
- **Biology** — merged exobiology catalogue: every body with recorded biology, per-genus Log/Sample/Analyse + species, with an *Incomplete only* toggle and *Most unfinished* sort. Groups by **Regions** too — Elite logs biology per galactic region, so this shows what you've logged in each and **what you've found elsewhere but never here**; each species lists the regions it's turned up in
- **Spiral Sweep** — focal-system shell sweep with EDSM cross-reference, canonical chips, feature filters/sort, live cache-only refresh
- **Routes** — four modes: **Saved routes** (Spansh exports, including **fleet-carrier** plots — those track the carrier's stops, its draining tritium reserve, where to load more, and the icy rings you can mine your own at, instead of body values), **Corridor** (min-jump path through your own systems), **Claim nearby** (local sweep of your systems around a focal point), **Boxel** (enumerate a procedural cube's whole roster offline and flag the systems you've never visited), **Radius scan** (rank nearby cubes by unvisited count, filtered by mass code = star class); with captured/re-fly claim chips
- **Catalogued POI** — every community-catalogued POI as its own row (4,146 across 1,929 systems), as a table with click-to-sort headings: system, type, GEC rating, description, distance. Second view, **Non-human by system**: the Canonn Guardian ruins + Thargoid sites grouped one row per system × your visits
- **System Info** — journal-first system dossier: grouped, dated signals across the full width, boxes (system stats + extremes · biology quick-guide · value + first-disc tally · orrery map) and a digestible body list; live-refreshes as you scan, with on-demand EDSM/Spansh enrichment. Any system carrying a notable or anomaly finding gets a **✦ Worth a look** callout with a **📋 Share this find** button that copies a plain-text write-up (findings, distance/coords, a "found by CMDR …" byline) for posting to the community
- **Galaxy Map** — custom Canvas-2D orbit render (no WebGL → Brave-friendly), distance rings, discovery-status colouring
- **Boxel 3D** — one procedural cube as a rotating Canvas-2D wireframe (no WebGL, so Brave's Shields can't block it), following the system you're parked in as you fly. Four honest status buckets, incl. **VIRGIN·NOBODY** — proven to exist by contiguous numbering and held by neither you nor EDSM. EDSM is checked only on explicit action
- **Stellar** — the star glossary: how to read a spectral label (`TTS5 Va` = class + subclass + luminosity, and the subclass runs *backwards* — 0 is hottest), what each of the 51 journal `StarType` codes physically is, and a six-tier **Common → Legendary** collection ladder over them. Every class card lays your own census on top: how many you've scanned, every distinct label variant, your hottest/heaviest/largest example, the planet classes actually found alongside it in your logs, and **which galactic regions you've found it in**. Region rows show a tier-mix bar and the rarest thing you've logged there, so "what's left to find here" is answerable the way the Biology tab answers it. Frequencies are labelled community estimates; **your share is measured** ([stellar.py](stellar.py))
- **Superlatives** — record-holders from your own logs only, no network: largest star, largest black hole, most bodies / most distinct body types / most stars / most high-value worlds in one system, widest orbit span (outermost apoapsis minus innermost periapsis), most compact full system (smallest outermost orbit among systems with 5+ bodies), greatest single-system temperature range (`local_superlatives.py`; a galaxy-wide Spansh-backed version was tried and scrapped — see the module docstring)
- **Records by attribute** — the same attribute table [EDAstro](https://edastro.com/records/) leaderboards galaxy-wide, computed over your journals so each row is directly quotable against the published record ([superlative_records.py](superlative_records.py)). **Units match EDAstro's**, not the journal's — ring widths in km, gravity in g, tilts in degrees — because reading its ring records as light-seconds makes a 4.9σ ring look ordinary. Belts are split from rings (only the *name* tells them apart, and a belt cluster otherwise wins every ring record by ~170×), and ring width is broken out per composition so a Rocky ring compares to the Rocky Ring page. **Copy for Discord** exports the sheet as paste-ready messages — attribute, value and body only, pre-split to the 2,000-character cap and fenced as code blocks since Discord renders no markdown tables. The table keeps lowest/average/sample size on screen; a quote doesn't need them
- **Frontier** — coverage heatmap of your visited footprint (gaps = unexplored), first-discovery hotspots by sector, and the full list of your first discoveries (planets first-scanned, unmapped, unsold; merged in from Codex); local data, no network
- **Codex** — your in-game Codex as a searchable lore archive (deduped, grouped, NEW/Guardian-flagged, region + lat/long) plus tourist-beacon locations to revisit
- **Canon Codex** — selectable Guardian / Thargoid / Stellar / Notable-Sights / Gathering-site field guide, each entry showing what you've already found and the nearest one
- **Raxxla** — the story as a film over the real galaxy, each chapter ending on its places and how many you have checked; the star charts of the 1984 game to fly; your **Watchlist** (starred systems, nearest first); and **Uncharted leads**
- **Settings** — every on-disk cache this app writes, grouped by backend (**EDSM**, **Spansh**, **Canonn**, **Canonn/GEC catalog**), with per-category age, a stale count, and buttons for **Refresh** (name-bearing entries only — re-fetches just those systems), **Clear** (deletes the cached files; they refill on next use), and, for the Canonn/GEC catalog specifically, **Rebuild** (wipes `catalog.db` and re-fetches every source live — see [Configuration](#configuration)). Every action is an explicit click; nothing here is ever triggered automatically

**Canonical system chips.** One chip vocabulary (`systemChips` in app.js) drives Corridor, Claim-nearby,
Spiral Sweep, and the system modal, fed a normalized model per view: **You** state (untouched / visited
/ honked / FSS / mapped) · **1st disc** · **Community** (`uncharted` = in no dump / `known` = in dump,
via `in_dump`) · **captured** vs **re-fly** (is the scan data already in your journal to sync?) · data
gaps · value · alien · Canonn POIs. Notable-body chips (`BIO`/`ELW`/`WW`/`AW`/`TERRA`/`NS`/`BH`/`WD`,
plus `TG`/`GDN`/`NSP`) fold in.

Every system name carries a **⧉ copy** button (paste into the in-game galaxy map). Click
any system row → modal with full per-system detail — a stat grid, the same grouped **Signals in system** panel as
System Info (anomalies, stations, construction sites, conflict zones, carriers, surface sites, landmarks, codex), and a rich body list with
rings, physical stats and per-genus biology — plus on-demand EDSM/Spansh lookup. UI state (tab, sweep
params, selected route) persists via `localStorage`.

---

## Layout

```
app.py        Flask backend, SSE watcher, EDSM proxy + cache, sweep + routes endpoints
config.py     Per-install config: path auto-detect, config.toml, RAXXLA_* env overrides
dashboard.py  Collection ledger (Collection tab): have/total per category + nearest unfound
http_config.py  Single source of truth for external-API timeouts + user-agent
diskcache.py  Age-aware disk cache: serves cached data at any age, never expires it behind you
parser.py     Journal walker → in-memory model (incl. first_discovery + bio roll-up)
scoring.py    Breadcrumb-weighted system ranking
sweep.py      Spiral-shell planner, EDSM sphere fetcher, shell builder (+ cached_only live refresh)
carrier_fuel.py  Carrier tritium ledger — derived tank + baselined reserve (see docs/features.md)
routes.py     Saved Spansh plotter + fleet-carrier exports → journal-cross-referenced waypoints
body_features.py  Notable-body tag derivation (journal + Spansh), shared by sweep & routes
body_value.py Exact offline exploration value per body — verified to the credit vs EDDiscovery
bio_values.py Vista Genomics species values + ×5 first-log multiplier — verified vs a real sale
rarity_detectors.py  "Notable" attribute detectors (EDAstro-aligned); deliberately conservative
local_superlatives.py  Record-holder categories (largest/most/widest/...) scoped to your own logs
stellar.py    Star glossary: 51 StarType codes tiered common→legendary × your per-region census
system_channels.py   Splits a system into independent channels: value / notable / anomaly
signals.py    Classifies FSSSignalDiscovered into useful vs transient noise
naming.py     Naming-anomaly detector: procedural / catalogue / hand-placed classification
boxel.py      Boxel explorer: enumerates a procedural cube's roster offline from one id64
boxel_survey.py  Boxel survey payload for the 3D viewer (roster + POI + biology)
resolved.py   Manual "mark complete" overrides (suppress anomalies, badge as done)
lore.py       Old Worlds Cluster, lore systems, breadcrumb table
canon.py      Canon Codex: Guardian/Thargoid/Stellar/Sights/Gathering reference × your footprint
cache_status.py  Settings tab data source: per-category cache age/staleness, clear-by-category
visited_cache.csv  Recovered VisitedStarsCache export (SystemAddress,SystemName,X,Y,Z,Source)
catalog.db  Canonn/GEC catalog + your visited state — not tracked, auto-built (see below)
scripts/build_catalog.py  Clean-slate catalog.db rebuild: runs every import_*.py in order
scripts/catalog_schema.sql  catalog.db's schema — the one thing every import script shares
run.sh        cd $here && python3 app.py
run.bat       Windows equivalent of run.sh
raxxla-launcher.sh/.bat  Desktop-shortcut entry point: start server if needed, open browser
install-desktop-shortcut.sh  Generates + installs the Linux .desktop entry pointing at the launcher
run_tests.sh  stdlib unittest suite (no pip install needed) — see tests/README.md
tests/        offline test suite; never touches your journals or cache/edsm/
static/       index.html, app.js, style.css
routes/        drop-in Spansh plotter/fleet-carrier .json exports (the Routes tab reads these)
cache/edsm/   disk cache for EDSM/Spansh responses (per-system + sphere); no TTL — refresh is explicit
```

---

## Run

Requirements: Python 3.11+, Flask. **Nothing is hard-coded to one machine** — on startup the app
scans your Steam libraries for the Elite install and usually finds the journal directory and
`VisitedStarsCache.dat` on its own (they live in two different subtrees). Check the header, or hit
`/api/config`, to see what it resolved.

If auto-detection misses, copy [config.example.toml](config.example.toml) to `config.toml` and set
the paths. See [Configuration](#configuration).

```bash
./run.sh
# or
python3 app.py
```

**Desktop shortcut (Linux):** run the installer once —

```bash
./install-desktop-shortcut.sh          # --uninstall removes it again
```

It generates `raxxla-hunter.desktop` and drops it in `~/.local/share/applications/` (so it shows up
in your application menu) *and* on your Desktop, marking the desktop copy `metadata::trusted` so
GNOME/Cinnamon will actually launch it instead of refusing an untrusted entry. `Exec`, `Path`, and
`Icon` (`static/icons/icon-256.png`) are written as absolute paths for the checkout you ran it from,
which is why the file is generated rather than tracked in git — **re-run the installer if you move
the project folder.**

The entry runs `raxxla-launcher.sh`, so — as above — it opens an already-running server, or else
runs the dependency preflight and lands you on the launch page. It does not boot the app; the Start
button there does.

**Windows:** install Python 3.11+ from [python.org](https://www.python.org/downloads/) (check "Add
python.exe to PATH" in the installer), then from the project folder:

```bat
pip install -r requirements.txt
run.bat
```

For a one-click desktop shortcut, right-click `raxxla-launcher.bat` → Send to → Desktop (create
shortcut), then right-click the new shortcut → Properties → Change Icon → browse to
`static\icons\raxxla-hunter.ico`. The launcher opens an already-running server, or starts one if
it isn't (needs `curl.exe`, built into Windows 10 1803+ and Windows 11) and opens it in your
browser — same idea as the Linux shortcut above, though only the Linux launcher currently runs the
dependency preflight and lands on the standby launch page rather than booting straight into the app;
`raxxla-launcher.bat` still starts `app.py` directly. There's no Windows equivalent of
`install-desktop-shortcut.sh` — the manual Send-to-Desktop above is the whole procedure.

## Configuration

Per-install settings live in `config.toml` — copy [config.example.toml](config.example.toml) to
either the app directory or `~/.config/raxxla-hunter/` (`%APPDATA%\raxxla-hunter\` on Windows).
Everything in it is optional.

Resolution order: **bundled defaults → platform auto-detect → `config.toml` → `RAXXLA_*` env vars.**

| Setting | Purpose |
|---|---|
| `commander` | Overrides the journal-inferred name. Set it on a shared machine or with a second account — it drives "bodies YOU first-logged" attribution |
| `[paths]` | `journal_dir`, `visited_cache_dir` (a *different* subtree), plus `data_dir` / `cache_dir` / `state_dir` / `routes_dir` |
| `network_enabled` | Global kill switch — `false` runs entirely from local cache and journals. Covers EDSM, Spansh, Canonn, the EDDN carrier watch and the catalog build |
| `stale_after_days` | When cached data is *labelled* stale. Display only; never triggers a fetch |
| `auto_stop_idle_minutes` | Minutes with no browser tab open before the server auto-drops to the standby launch page (default 2). `0` disables it |
| `[providers.*]` | Enable/disable EDSM and Spansh per install, with optional API keys (`"$ENV_VAR"` reads from the environment so keys stay out of shared files) |

`GET /api/config` reports the resolved values, whether each path exists, and which config file was
read — the first thing to check on a new machine. It never returns an API key.

### Tests

```bash
./run_tests.sh
```

Stdlib `unittest` — no `pip install`, no venv. Every test is offline and writes only to temp
directories, so your journals and `cache/edsm/` are never touched. See [tests/README.md](tests/README.md).

Then open <http://127.0.0.1:8765>.

The dashboard updates live as you fly — no need to refresh after each jump. After editing Python source, restart the process; after editing frontend assets, hard-refresh the browser (Ctrl+Shift+R).
