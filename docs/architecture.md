# Architecture

Vanilla-JS frontend + Flask backend, no build step. Runs on `localhost:8765`.

## Modules

| File | Responsibility |
|---|---|
| [config.py](../config.py) | Per-install configuration: Steam-library scan to auto-detect the journal and `VisitedStarsCache` trees, `config.toml`, `RAXXLA_*` env overrides, provider enable/keys. **The only module that knows about machine-specific paths** — everything else reads `CFG` |
| [check_deps.py](../check_deps.py) | Pre-flight check run by `run.sh`/`run.bat` **before** `app.py` even starts — `app.py` imports Flask at module scope, so a missing dependency there is a raw traceback instead of a fix. Checks Python 3.11+ and everything in `requirements.txt`; if something's missing and stdin is a real terminal, offers to `pip install` it, otherwise (the desktop-shortcut launcher runs the server minimized, output piped to a log) prints the fix and exits rather than blocking forever on an invisible prompt. Stdlib only — it can't assume the thing it's checking for exists. `raxxla-launcher.sh` runs it **before ever touching Flask**, for the same reason twice over: if Flask itself is what's missing, `standby.py` (also Flask) can't come up to report that — so the launcher renders `static/preflight-error.html` (the missing-package message baked into a copy of the standby page's own styling) and opens that file directly instead of a dead `http://` tab |
| [net_gateway.py](../net_gateway.py) | The **only** module allowed to call `urllib.request.urlopen` for a live provider — app.py/sweep.py/canonn_codex.py all route through its `fetch`/`fetch_json` instead of opening a socket themselves. Owns per-provider throttling (a floor under whatever pacing a call site already does, not a replacement) and a 200-entry audit log of every attempt, success or failure (`/api/net-audit`). Deliberately **no** in-flight request coalescing — two simultaneous identical requests are a rare accident on a single-commander local server, and de-duplication is a concurrency-bug risk out of proportion to the benefit. Cache-read and allow-fetch/cache-only decisions are unchanged and still live at each call site — this module only owns the wire |
| [dashboard.py](../dashboard.py) | The collection ledger behind the Collection tab. Cards **expand in place** into their own rows (`/api/dashboard/<key>`) rather than navigating to a tab — several categories (green gas giants, first discoveries) exist nowhere else, so linking to "the nearest plausible tab" showed data the card never promised. A card's headline and its row list are computed from the same denominator and are asserted equal. One card per category: `have / of`, plus the nearest thing you haven't got. **Denominators are classified `complete` / `reported` / `none`.** A community catalogue only records what somebody submitted — years of finds were never uploaded, and that data exists only inside Frontier — so "0 of 65 green gas giants" means 65 were *reported*, not that 65 exist. A percentage is computed only for genuinely finite sets (biology species, lore systems); a reported floor renders "of N reported" with no bar; a category with no denominator at all reports `total=None` rather than inventing one, which is why the codex shows a count and regions and never a fake percentage. "Nearest" prefers true 3D distance from your position and falls back to Sol-distance, reporting which it used |
| [app.py](../app.py) | Flask backend: routes, SSE watcher, EDSM + Spansh proxies with disk cache, discovery joins |
| — Carrier tracking | `CarrierLocation` fires for **every** carrier you can see, not just yours — in a squadron, your own and the squadron's report seconds apart. Position is matched on identity (`CarrierID` from `CarrierStats`, which is only emitted for the carrier you own; `CarrierType != SquadronCarrier` for events before the first one), never on recency |
| — Ring dimensions | `parse_rings` captures `InnerRad`/`OuterRad`/`MassMT` and a derived `width` (metres). It dropped all three for a long time, which is what made EDAstro's **Wide Ring** uncomputable — the journal supplies them on every ringed Scan (648 entries in a real save, none missing) |
| — Geological signals vs. harvestable organisms | Two different channels, easy to conflate. `geological_count` (FSS/DSS `Signals[]`) is a bare count — no type, unlike biology's `Genuses[]`. The specific type (Fumarole, Gas Vent, Lagrange Cloud) only appears once a `CodexEntry` fires from surface proximity, filed under `SubCategory_Localised == "Geology and anomalies"` and attributed to `geological_signals[body_id]` via the event's own `BodyID` — confirmed live to be the actual body, unlike the green-giant codex fire whose `BodyID` is always 0. Brain Tree / Crystalline Shards / Bark Mound / Amphora Plant are a **separate, biological** thing — Fungal Life genera read off `genera_present`, not this channel; see `harvestable_genus`/`is_g5_genus`. An earlier version of this file gated the G5 flag behind `SubCategory_Localised == "Geology and anomalies"`, which would never have fired for a real Brain Tree (its HUD category is Biology) |
| — Body material composition | `Materials[]` on a `Scan` event is exact and known the moment you scan — no DSS, no landing. Captured into each body's `materials` (name + percent, richest-first) and graded against `RAW_MATERIAL_GRADES` (the real 28-element table: grades 1–4, **no Grade 5 raw material exists** — that's Encoded/Manufactured, a separate pool). Per Canonn, this is what any geological structure or harvestable organism on the body will actually yield — not a prediction, just surfacing data the game already gave |
| [parser.py](../parser.py) | Journal walker → in-memory model (systems, bodies, jumps, anomalies, codex, biology, `current_system`, per-body discovery/mapping/footfall). Reads the game's binary `VisitedStarsCache.dat` live and unions it in; recovers names for journal-less visits (`data/id64_names.json`, then offline generation); flags `first_discovery` (arrival star), `first_disc_bodies`, `in_dump`, `generated_name`, `ha_likely`. `IGNORED_EVENTS` skips JSON-decoding the events nothing in the app consults (`ShipLocker`/`Backpack` inventory dumps, `Music` cues, …) — 35% of the lines and 28% of the bytes, worth ~0.6 s of every reparse. A name may only go on that list if it appears nowhere else in the project, since a skipped event would be silently invisible rather than an error; `tests/test_ignored_events.py` enforces it |
| — Anomaly noise | Two classes of finding are true but useless, and both were reported for months. `pre_log_survey` vs `partial_fss`: `honk_progress == 1.0` means the system was surveyed before the journals existed, so nothing is outstanding (94 of 163 were this). `unhonked` on **inhabited** systems: a populated system is charted and yields no first-discovery credit, and those are the ones crossed repeatedly on trade runs — plus the anomaly fired per *departure*, so one system appeared eight times (225 rows → 110). Both decisions are extracted as pure functions (`survey_anomaly`, `unhonked_anomalies`) because they lived inside `parse_all()`, which reads real journals and cannot take a fixture |
| [id64.py](../id64.py) | Offline id64 (SystemAddress) tools: `decode_coords` (verified against 2,910 ground-truth systems), `read_visited_stars_cache`, boxel addressing (`boxel_n2`/`sibling_id64`) and grid walking (`decode_fields`/`encode_fields`/`neighbor_boxel`) — no network |
| [procgen.py](../procgen.py) | Offline procedural system-name generator wrapping the vendored EDTS `pgnames` (`vendor/edtslib`). Safe-gated (`generate_name`) + best-guess hand-authored-region names (`likely_ha_name`) |
| [naming.py](../naming.py) | Naming-anomaly detector: classifies each name procedural / catalogue / **hand-placed**, exposes the deep hand-placed ones (`/api/naming-anomalies`) |
| [canonn.py](../canonn.py) | Canonn/GEC known-location catalogue (`catalog.db`): per-system POI lookup by name + id64, xeno-site catalogue, routable POI systems. GEC scenic sites carry the **community rating** (`avg_stars`, `votes`, `rare`) — the catalogue is curated and human-rated, so its own verdict is the notability signal no algorithm can derive; the dashboard POI list leads with it. Re-import via `scripts/import_gec_sites.py` (reads `data/raw/gec_all_raw.json`) |
| — Green Gas Giant blind spot | Every gas giant class except **water-based-life** fires a `CodexEntry` when green, so an absence of green codex entries genuinely answers the question for those. Water-based-life's green codex slot is bugged, making those bodies the only ones a commander's own journals cannot rule out. Surfaced as an open question, never as a candidate list — scan data does not indicate green, and a temperature-matching experiment produced only a false positive from a sloppy tolerance |
| — Green Gas Giants | `catalog.db → green_gas_giants` (65 reported galaxy-wide, from the edGGG community catalog), **unioned with the ones you confirm yourself**. A GGG is a **rendering bug, not a body class**, so a `Scan` carries nothing that identifies one — but a **`CodexEntry` does**: the game fires `Green gas giant (Astronomical Bodies)` the moment you FSS it. Proven live on 2026-07-21 at Blu Thua IS-B c13-6 (GGG #52, "Rose Quartz"). This file previously asserted that *no* journal event could identify one, which was half right and cost a real capability: a confirmed green giant the catalogue lacks is a **new discovery worth reporting**, and a pure catalog join can never surface one (`source="journal"`, no `number`). **Absence is never evidence**, for two documented reasons: (1) the codex fires only the **first time you see a green giant of a given class in a given region** — a repeat gives no alert and **no journal event**, appearing only under that class's in-game "Record Highest/Lowest in region" table; (2) the **water-based-life** variant's green codex slot is bugged and never fires. The detector confirms; it never rules out. Surface temperature is a confirmed contributor and exactly two GGGs were ever found by dataset temperature search, so `dashboard.green_temperature_neighbours` reports the *delta* to a known green giant and never asserts a match — the one exact hit is a body already in the catalogue, and the nearest other pair (0.0087 K) is a documented false positive that a ±0.01 tolerance once reported as exact. The event's `BodyID` is 0 (the arrival star), so the codex names the *system* and never which body is green — hence a system-level find matched by system name. Re-import via `scripts/import_ggg_catalog.py` |
| — Green Gas Giant tells | Two, both narrow. **K10-Type Anomalies**: in the **Galactic Centre** and **Ryker's Hope** only, a Notable Stellar Phenomenon spawns in systems holding a green giant — visible on the left panel at any distance, so it beats scanning every giant. It does *not* make them commoner there, only easier to notice, and the region gate is the whole detector (NSPs fire in 27 systems in a real save). **Temperature**: community research says green giants *with water-based life* appear at **exactly** certain temperatures — so a near-miss is no evidence, and a tight delta on another class means nothing. Two GGGs were ever found this way. |
| — Which body is green? | The codex never says — its `BodyID` is 0, the arrival star. But it names the **class**, and that identifies the body by elimination whenever the system holds exactly one giant of that class (`parser.mark_green_giant` → `green_giant` on the body; several matches → `green_candidate` on each, never a guess). Blu Thua IS-B c13-6: codex says Green Class II, one Class II body, so body 2 is named |
| — Silent zones | `dashboard.green_silent_zones` lists the (class, region) pairs already logged. A second find of a spent pairing fires **no codex entry and writes no journal event** — it exists only in the game's in-region records table and the commander tracks it by hand. Answers "if I find another, will I be told?" |
| — The life-bearing codex mislabel | Since Dec 2018 an **ammonia**-based-life green giant registers under the **water**-based-life codex entry (1200402), and an actual water-based-life one registers **nothing**. Frontier aware, unfixed as of Jan 2025. `_GREEN_GIANT_ENTRY_IDS` therefore reports 1200402 as *ammonia*-based life with the bug named — labelling it "water-based life" would repeat the game's own error |
| [planner.py](../planner.py) | Route builder over *our own* systems: nearest-neighbour tour (`plan_route`) + min-bottleneck point-to-point corridor (`corridor_path`) |
| [boxel.py](../boxel.py) | Boxel explorer: enumerates every system in a procedural cube from one id64 (`explore`), names each offline, and classifies visited / known / **virgin** / beyond. `neighborhood` scores the surrounding cubes for the minimap's "which cube next" grid |
| [sweep.py](../sweep.py) | Spiral-shell planner: EDSM sphere fetch + Spansh freshness/coverage index, shell builder, `cached_only` live-refresh mode. Systems in your journals (with a `star_pos`) that EDSM's sphere and the local Spansh dump both lack are added as `uncharted:true` rows — real places you've charted; counted in `gaps_charted`. No boxel-inference guessing of never-visited systems: an empty shell just means EDSM has no coverage there |
| [superlative_records.py](../superlative_records.py) | Personal bests in EDAstro's own attribute categories, so a row is directly quotable against the published galaxy-wide record. A declarative registry pairs each attribute with **its display unit and conversion in one place** — the journal stores SI and radians, EDAstro quotes solar radii/g/atm/AU/days/degrees and ring widths in **km**, and getting that wrong makes a 4.9σ ring look ordinary. Belts are separated from rings (only the name distinguishes them; a belt otherwise wins every ring record by ~170×) and ring width is split per composition. `to_discord()` returns a *list* of ≤2,000-char fenced messages, since Discord caps message length and renders no markdown tables |
| [carrier_finance.py](../carrier_finance.py) | The carrier's balance history, powering the **Carrier** tab's Finances panel. The journal reports a *balance*, not a cashflow — upkeep is charged weekly with no event at all, and market income is invisible — so this yields **observation windows between snapshots, not transactions**. Upkeep cost is a *range* (a weekly lump of unknown phase), `beyond_upkeep` flags money missing beyond the most charges the calendar allows (the Operations-update double-charge signature), and `suggest_upkeep()` infers the rate from quiet windows as an offer, never applying it |
| [carrier_log.py](../carrier_log.py) | The fleet carrier's hop log, powering the **Carrier** tab. Built from `CarrierLocation` position reports rather than `CarrierJump`, which only fires when you're docked aboard and so misses every hop you sat out (62 of 224 on one real history). `CarrierJumpRequest` is intent, not movement, and never creates a hop. Off-board hops have no `StarPos`, so coordinates come from an offline id64 decode to the boxel origin and carry `coords_exact: false`. Own-carrier filtering is applied in `build()`, not at parse time, because `CarrierStats` can name the owned carrier later than the first position report |
| [body_globe.py](../body_globe.py) | What to pin on each planet for System Info's planet view: saved deposits, their rigs and your landings (`landings` in the model). [globe.js](../static/globe.js) draws it on a plain canvas, no WebGL |
| [lighthouse.py](../lighthouse.py) | The link to raxxla.app: keeps the key, fetches the squad's list, and builds and sends one system at a time when asked ([lighthouse.md](lighthouse.md)) |
| [faction_watch.py](../faction_watch.py) | The latest look at every faction in each system: influence, states, conflicts, control and powers. For the squad's faction on Lighthouse |
| [powerplay.py](../powerplay.py) | Your power, rank and every merit gain with the system it arrived in, plus who held each system when you last saw it. Gains are counted from the running total, because the game sometimes logs one twice |
| [bond_ledger.py](../bond_ledger.py) | Combat bonds held, every cash-in with where and how it was earned, and each system's wars from `Conflicts`. Fed event by event in the parser; an empty `Status` means the war is over |
| [system_export.py](../system_export.py) | One system's mining as a ranked list and a file to hand over, and the rows of Mining's Systems list. Pure: `places()` ranks, `build()` makes the full or preview document (the preview is an allow-list), `package()` zips it. The page draws the picture from that same document |
| [body_notes.py](../body_notes.py) | Hand-written notes on a body, meant to be shared through the resource export. `userdata/body_notes.json`; a damaged file raises instead of reading as empty |
| [marked_pictures.py](../marked_pictures.py) | Ring and planet screenshots with marks on them, for the resource export. JPEGs plus `index.json` in `userdata/marked_pictures/`; the page draws the marks |
| [carrier_fuel.py](../carrier_fuel.py) | The fleet carrier's tritium ledger. **Tank** is fully derived (`CarrierStats.FuelLevel` / `CarrierDepositFuel.Total`); **reserve** cannot be — a commander selling into your buy order writes nothing to your journal — so it takes one baseline from you and applies every movement after it. `collect()` normalises journal events into compact records the model keeps; `fold()` folds them against the baseline on demand (the baseline changes without a re-parse) |
| [routes.py](../routes.py) | Reads saved Spansh plotter exports from the library's `routes/` → ordered waypoints, cross-referenced with journals (no network). Includes **fleet-carrier** plots, whose stops live in `result.jumps` rather than `result` — `_stops` flattens both shapes so a carrier route gets the same cross-reference, and per-stop tritium/restock detail rides along in a `carrier` block |
| [body_features.py](../body_features.py) | Derives notable-body tags (`bio`/`geo`/`g5`/`harvest`/`elw`/`water`/`ammonia`/`terraform`/star types) from journal + Spansh bodies; shared by sweep & routes. `g5` (Brain Tree/Crystalline Shards) and `harvest` (Bark Mound/Amphora Plant) read `genera_present` — biological, not `geological_signals`. Spansh `landmarks` are Canonn's whole surface-POI catalogue (genera *and* fumaroles, Guardian sites, stations), so each is classified by `type` — an unknown type earns no chip rather than a wrong one |
| [body_value.py](../body_value.py) | Exact offline exploration value per body — the real Frontier formula (EDSM's, plus the current 1.3× payout rebalance and credit truncation), using mass + `was_discovered` + `was_mapped`. **Verified to the credit against EDDiscovery** (13 ground-truth bodies + full-system total, frozen as tests). Replaces a flat per-class guess that was wrong by up to 50% on a single body in a picked-over region. The parser stamps `value_est` and `value_if_mapped` on every body |
| [regions.py](../regions.py) | Which **galactic region** a system sits in — the unit Elite uses for exobiology (the same species in a new region is a fresh codex entry). Order: the region a `CodexEntry` names, then the vendored region map (`vendor/regionmap`, klightspeed MIT) by **boxel id64**, then by exact position. **Boxel before position is load-bearing and measured**: Elite assigns a codex region from the system's boxel, not its true coordinates, so against the 128 systems the game itself labelled, boxel scores **128/128** and exact coordinates 127/128 (Byua Auwsy EL-P e5-31 sits in The Veils but the game files it under Formorian Frontier). 100% coverage of a real save; no network. Replaced a nearest-neighbour vote that scored 99.2% and only worked near already-labelled systems — re-run either with `python3 regions.py` |
| [canonn_codex.py](../canonn_codex.py) | "Where has anyone found this species?" — Canonn's codex reference (1,072 entries, 816 Biology) plus the per-entry `dump` CSV of every location a commander reported, bucketed by region. Supplies the one fact the journals cannot: whether a species you lack is even *found* in this region. **On explicit action only, one species at a time, cached forever** — bulk-ingesting all 816 dumps would be >1 GB off Canonn's storage for data mostly never read. Colour variants (Stratum Tectonicas Green/Emerald/Lime are 3 entry ids; colour tracks the host star's class) merge back to the species. A few dump rows carry 0,0,0 instead of coordinates and would sort to the top of any nearest-first list as phantom neighbours of Sol — the id64 is good, so position is recovered from it rather than the row being dropped |
| [bio_values.py](../bio_values.py) | Vista Genomics species values + the ×5 first-log multiplier. **Verified against a real sale** — a whole system's base (16,857,600) and first-log total (84,288,000) matched the game exactly. The app shows base *and* the ×5 ceiling rather than predicting which species earn the bonus, since that needs per-body community records it doesn't have |
| [boxel_survey.py](../boxel_survey.py) | Builds the Boxel 3D viewer payload: the cube's proven roster, per-system classification, GEC POIs and biology. Its per-system EDSM **name lookup** is the authoritative "does the community know this system" check — stronger than the sweep's bulk coordinate query, which is why the two can disagree |
| [orbits.py](../orbits.py) | Bodies whose orbits leave the neighbourhood and return — feeds the **anomaly** channel (Raxxla-relevant), never the notable one. Eccentricity is the signal, because it measures the thing the hypothesis is about: at e=0.98 a world sits 121× further out at apoapsis than periapsis. **Companion stars are excluded deliberately** — the obvious "apoapsis dwarfs its siblings" test finds only wide binaries (14 such systems in a real save, all stars, far-flung planets = 0, one of them Proxima Centauri), which would repeat the `shared_barycentre` mistake. Thresholds calibrated on 5,713 bodies with orbital geometry: median e 0.0013, p99 0.38, p99.9 0.798 → `ECCENTRIC = 0.8`; EDAstro's galactic average for an ammonia world is 0.0372. **Sol is the regression fixture** — a correct implementation must surface Sedna and Persephone |
| [server_control.py](../server_control.py) + [standby.py](../standby.py) | Two images on one port, handing it to each other with `os.execv`: `app.py` (the whole thing) and `standby.py` (a listener, a Start button, nothing else). Stop does **not** exit — an `os._exit(0)` first version stranded the browser tab on a dead socket, and **a page cannot start a server that isn't running**, which is why EDCoPilot ships a native controller window. Keeping the process alive in a 31 MB image (from 113 MB, measured) buys a Start button in the tab, same origin, `localStorage` and last-active-tab intact. Two bugs found by clicking it rather than reasoning about it: (1) the new image died with **"Address already in use" on its own port** — werkzeug sets `socket.set_inheritable(True)` for its reloader, so the exec'd image inherited the listening socket and lost the port to itself (`seal_inherited_fds`); (2) **`execv` keeps the pid**, so a "wait for a different pid" check reports failure on every successful restart — the witness is `mode` plus a newer `started_at`. Gated on loopback bind + local caller + a custom header (CSRF: any page you have open can POST to 127.0.0.1). A third, found the same way: `exec_after_response`'s failure path printed to a `nohup`-redirected stdout without `flush=True` — block-buffered once it's not a tty, so a failed `execv` (e.g. the venv it was launched under got deleted from under it) left the old image serving indefinitely with the one line explaining why sitting in an unflushed buffer nobody would see until the process eventually exited |
| — idle watchdog ([app.py](../app.py)) | Auto-stop's other half: `/api/events` increments `_sse_clients` on connect and decrements it (in a `finally`, so a dropped connection counts the same as a clean close) when the generator's `GeneratorExit` fires on disconnect. A daemon thread polls every 5s and, once the count has been zero for `CFG.auto_stop_idle_minutes`, calls the same `exec_after_response` Stop uses. The count gates the clock rather than a fixed schedule specifically so a reload's brief reconnect gap and a tab merely backgrounded never trip it — only every tab actually closing does |
| — the three claim predicates | `first_discovered_by_you` / `is_probeable` / `probe_open` are the single definition, mirrored in app.js as `firstDiscoveredByYou` / `isProbeable` / `probeOpen` and cross-tested. Each encodes a measured correction: `was_discovered False` alone credited **359 phantom first-discoveries incl. Founders World** (charted space reports it; the tell is the impossible `was_discovered False` + `was_mapped True` pair — 248 in the bubble, **0 of 1,672 in deep space**); stars and belt clusters report `was_mapped False` forever and padded the unprobed count by **3,061 of 5,138**; and a claim never sold to UC is destroyed by death (`scan_lost`/`map_lost`), verified against a real 60-scan / 6-map loss. The ×5 exobiology bonus follows the **probe** test, not species-first-to-sell: 40/40 on unprobed bodies vs 13/117 on mapped ones, across 186 attributed sales |
| [claims.py](../claims.py) | The **Leftovers** ledger: what somebody else found and walked away from. Elite pays first **discovery** per system but first **mapped** per *body*, so a system carrying another commander's flag can still hold every probe credit it ever had — `was_mapped` is locked to the earliest scan and means "sold to UC by anyone", making `was_mapped is False and not mapped` the honest "no probe has ever been fired at this body" test. Found by a system whose panel read **0.42M under a caption promising the mapped value** while the real probed figure was 4.15M (Thailooe YP-X e1-17, 41 bodies, none ever probed). A real save holds 608 such systems / 3,755 bodies / 60.4M Cr. Biology rides the same inference: genera are only revealed by a DSS probe, so unprobed = unseen by anyone = the ×5 first-logged bonus is *likely* (never *certainly*) open. `systemClaims()` in app.js is the deliberate frontend twin, so the tab and the System Info panel cannot disagree about one system |
| [system_channels.py](../system_channels.py) | Splits a system into three *independent* channels — exploration **value**, **notable** rarity, and Raxxla **anomaly** — deliberately never blended into one score. A system can top one and be blank in the others; that separation is the point |
| [scoring.py](../scoring.py) | Breadcrumb-weighted system ranking |
| [rarity_detectors.py](../rarity_detectors.py) | Offline "notable" detectors over parsed bodies — the **single** definition of "striking", surfaced as the Sweep chip, the System Info/popup Notable channel, and the Canon Codex (`canon.py` matches with `{"kind": "detector"}`, alone or wrapped in `{"kind": "any"}`, rather than re-implementing any test). Notable Sights entries are detector-only by convention (tested); several Stellar Objects entries — carbon/S-type stars, the rare white-dwarf subtype, helium/water giants, Green Gas Giant — also delegate here, for body classes distinct enough to warrant their own Stellar entry rather than living only as a "sight". The chip shows a **count** of finds (each named in the tooltip), not the summed weight — "✦ notable 23" read as a rating. Deliberately conservative: 112 of 3,573 systems in a real save flag anything. Does **not** flag ordinary multi-star architecture (a shared barycentre alone is not a sight; 2+ black holes/neutron stars is). Belts are not rings — the belt filter must test class **and** name together, since a belt's class is a plain composition and only its "… A Belt" name gives it away |
| — `g5_organism` / `harvestable_organism` | Brain Tree / Crystalline Shards (guaranteed Grade 4 "G5") and Bark Mound / Amphora Plant (composition-dependent yield) — read from `genera_present`, kept local (not imported from `parser.py`) so this module stays a pure, dependency-free reader of parsed records. Deliberately **not** a "has a Rare-grade raw material" detector: a body normally carries one per composition category, so that would fire on nearly every scanned body — noise, per this file's `LOOKS_RARE_BUT_ISNT` philosophy |
| — Joining a body to its parent | `rec["bodies"]` is keyed by body id and each record repeats it as `id` — but **`body_id` is `None` on every body**. A parent join through `body_id` matches nothing and the detector silently reports zero, which is easily misread as "the data can't support this" (it cost the `compact_fast_orbit` detector one false burial; see issue #2). Use `_bodies_by_id` + `_parent_star`, which normalise int/str keys and skip past `Null` barycentres and `Ring` entries. A `Planet` in the chain **ends** the walk: a fast moon orbits its planet, not the star |
| — `he_exceeds_h` | The codex's literal Helium Gas Giant rule (He% > H%, no percentage floor), computed straight from `atmosphere_composition` rather than trusted off `PlanetClass`. Runs independently of the named `helium_gas_giant` check, so it both confirms a correctly-classified body from source data AND would catch one under a buggy/mismatched class — the forum community's own research found proc-gen "HGGs" sharing exact atmosphere compositions with unrelated icy bodies elsewhere in the galaxy |
| — `rare_atmosphere` / `extreme_temperature` / `extreme_pressure` | Read `body["atmosphere"]`, `body["temperature"]`, `body["surface_pressure"]` — **not** `atmosphere_type`/`surface_temperature`, which don't exist anywhere in the parser's output and would silently score zero forever. `rare_atmosphere` normalises the journal's inconsistent `Atmosphere` string (sometimes descriptive text, sometimes a raw CamelCase `AtmosphereType` fallback) before matching; the original neon/argon/sulphur-dioxide guess at "rare" was wrong (6-8% of planets in a real save, more common than water) and got replaced with the three types that actually cleared the bar: silicate vapour, ammonia+oxygen, metallic vapour |
| — `landable_ammonia_rich` / `landable_metallic_vapour` / `landable_water` / `landable_oxygen` / `landable_silicate_vapour` | Landability is the real rarity signal for several atmosphere types, not the gas itself — Silicate Vapour is ~99% of Metal-Rich atmospheres in bulk but only ~0.2% of *those* are landable. Calibrated against a galaxy-wide community journal census (u/TheRabbitman001, r/EliteDangerous) rather than local frequency, the same situation as `green_gas_giant` — Ammonia-rich landable is ~10 known galaxy-wide (outranks `green_gas_giant`'s 65), Metallic Vapour landable has **never been confirmed at all**, the single rarest thing this app can flag if it ever fires |
| — `terraformable_metal_rich` / `terraformable_ammonia_world` | The documented terraforming-candidate classes are HMC, Metal Rich, Rocky, and Water World — **not** Ammonia World, despite the in-game Codex's own text claiming otherwise (an acknowledged Frontier bug). A `TerraformState` on either class is a genuine anomaly, not just a rare roll; confirmed 0 of 64 Metal Rich and 0 of 28 Ammonia World bodies terraformable in a real save |
| — `world_pair` | A cautionary tale in two parts. First: grouping bodies by shared *immediate* Null barycentre id alone repeated a mistake this file already fixed for stars (the removed `shared_barycentre` detector) — a real save has 5 planets nominally sharing one Null, 47-285 Ls apart with five different orbital periods, ordinary hierarchical bookkeeping, not bodies orbiting each other. Fixed by requiring **matching orbital periods** within the group (the actual physical signature of mutual orbit). Second: a gas giant partner is *always* the dominant mass in such a pair, so Kepler's own centre-of-mass balance pushes the lighter world 27-130+ Ls out — real physics (verified: mass ratio and semi-major-axis ratio agree to within 0.1%), just never the tight, visually striking sight this detector exists to find. Excluded entirely, along with any non-terraformable HMC/Metal Rich/Rocky partner — only another ELW/WW/AW, or a *terraformable* HMC/Metal Rich/Rocky, counts as a qualifying partner |
| — Semi-major axis is about the IMMEDIATE parent | `SemiMajorAxis` is measured against whatever a body *directly* orbits, which is often a `Null` barycentre with no radius. **Pluto** is the cautionary case: its parents are `[{Null: 31}, {Star: 0}]` and its semi-major axis is 2,034 km — its orbit about the Pluto–Charon barycentre, not about Sol. Walking past the Null to divide by Sol's radius yields 0.003 parent radii and declares Pluto to be hugging the Sun. `_direct_parent` refuses to walk (unlike `_parent_star`, which must); 1,614 of 5,522 bodies in a real save orbit a barycentre and are simply not answerable |
| [signals.py](../signals.py) | Classifies `FSSSignalDiscovered` signals into useful vs noise |
| — Signal attribution | Elite writes a destination's `FSSSignalDiscovered` events **before** the `FSDJump` that names it — same timestamp, wrong order — so any "which system are we in now" approach files them under the *previous* system. Every such event carries its own `SystemAddress`, so signals are buffered by id64 and resolved to names in a post-pass, which is order-independent. `SupercruiseDestinationDrop` carries no address, so USS drops are counted during the pass and applied after resolution |
| — Non-human ingestion | Three disjoint paths: `FSSSignalDiscovered` = passive detection → `unresolved_uss`; `USSDrop` = *space* USS dropped into → `investigated_uss`; `MaterialCollected` of alien mats (`tg_*`/`unknown*`/`guardian_*`) → `alien_materials`; `Touchdown`/`Liftoff` `NearestDestination` → `surface_pois` (landed site's body + lat/long); `FSSBodySignals`/`SAASignalsFound` non-bio/geo types → per-body `other_signals`. `USSDrop` + `alien_materials` + `surface_pois` + Thargoid/Guardian body signals all fold into the `nonhuman_presence` anomaly (a complete history-wide index). A `SupercruiseDestinationDrop` clears an awaiting USS **only when its `Type` is a USS** — never for carrier/station/body drops |
| [lore.py](../lore.py) | Old Worlds Cluster, lore systems, breadcrumb table |
| [canon.py](../canon.py) | Canon Codex: curated in-fiction reference (Guardian / Thargoid / Stellar / Sights / Deep Sky / Gathering sites). Each entry carries a `match` spec that cross-references it against the commander's own footprint (`_hit` matchers: `counter`, `star_type`, `planet_class`, `named`, `alien_material`, `genus`, `signal_contains`, `ggg`, `poi`, `poi_label`, `poi_category`, `detector`, and `any` — a combinator that ORs a list of sub-specs, e.g. Green Gas Giant checking the community catalogue *or* your own codex, or Deep Sky's Historical+Memorials spanning two GEC categories) — pure-local, no network. `poi_category` is the newest: it filters `canonn.sites_for()`'s scenic-kind POIs by their GEC `category` field (Nebulae, Notable Stellar Phenomena, …), the same field the Boxel Survey's `GEC_COLORS` map colours by. `fixed_sites()`/`route_targets()` expose the pinned sites as planner points (`/api/plan-route?source=canon`) |
| [stellar.py](../stellar.py) | The star glossary: hand-authored reference for all 51 journal `StarType` codes (physical envelope, what tends to share the system, a six-step Common→Legendary rarity tier) meeting a census of the commander's own scans. `spectral_label()` reassembles the game's printed label from the journal's three separate fields — `StarType` + `Subclass` + `Luminosity` → `TTS5 Va` — which is why `parser.py` now keeps the latter two; **subclass 0 is falsy and must survive** (`B0 Vz` is one of the commonest labels in a real save), and the composite giant codes (`M_RedGiant`, `A_BlueWhiteSuperGiant`) already *are* the label so nothing may be appended to them. `catalog()` adds per-class counts, distinct labels, record-holders, measured co-occurring planet classes, and a **per-galactic-region** breakdown via `regions.Resolver` — the same map the Biology tab uses. Tiers are hand-assigned by how often you'll meet one, not derived: a Y dwarf is the coldest thing with a `StarType` and still Tier I. An unrecognised `StarType` lands in `summary.unlisted` rather than being dropped. No network |
| [resolved.py](../resolved.py) | Manual "mark complete" overrides (suppress anomalies, badge as done) |
| [static/](../static/) | `index.html`, `app.js`, `style.css` — the dashboard |

## Data flow

```
Journal.*.log ──► parser.parse_all() ──► in-memory model ──► /api/* ──► app.js ──► DOM
     ▲                    ▲                                     │
     │              (cached; invalidated                       ├─► EDSM  (per-system, cached, no expiry)
 2s watcher          on file change)                           └─► Spansh (search+dump, cached, no expiry)
     │
     └──► bumps _state_version ──► SSE `change` ──► browser re-fetches active tab
```

- **Parse cache:** `parse_all()` runs once; the result is cached in `_cache["data"]` and invalidated
  when the watcher detects a journal change or on `/api/refresh`.
- **One parse at a time.** `data()` lets the first caller parse and makes the rest wait on
  `_parse_done` for its result. The server is threaded and a page load fires ~8 requests at once, so
  on a cold cache every one of them used to start its own full walk of every journal — 8 parses,
  ~57 s of work, for one answer they all wanted equally. That is also the state after *every journal
  write*, i.e. every couple of seconds while you fly, so it was the app's worst pile-up rather than a
  cold-start curiosity. The parse still runs **outside** the lock, so a request that only wants
  already-cached data is never stuck behind one, and the version check still means a parse that was
  in flight when the journals moved is served to its caller but never cached as current.
- **Derived cache:** `derived(key, build)` / `derived_json(key, build)` in [app.py](../app.py) cache
  payloads that are pure, expensive functions of one parse — `/api/dashboard`, `/api/system-index`,
  `/api/galaxy`, `/api/stats`, `/api/poi`, `/api/superlatives`, `/api/biology/log`, and `/api/canon`
  (keyed per category, its only input that isn't itself derived from the parse). Keyed on the
  **identity** of the dict `data()` returns, so a stale entry is unreachable the moment the watcher
  swaps in a new parse; there is no second invalidation path to keep in step. `derived_json` caches
  the serialized body for the big read-only ones (3.5 MB of text against 7.3 MB of Python objects,
  and no re-encoding per request). All of these re-ran on every page load *and* every live refresh —
  up to half a second each, over and over, for answers that cannot move until the journals do. The
  whole set costs ~12 MB against a ~157 MB parse. Same idea one level down in
  `canon.detector_cats()`, which memoizes the whole-save rarity-detector scan a dashboard build used
  to ask for three times, and in `procgen._raw_name`, where naming a lost id tests its position
  against every hand-authored region — the most expensive part of a reparse that has lost ids to name.
- **Live updates:** the watcher thread polls the journal dir every 2s. On change it bumps
  `_state_version` and notifies SSE clients via `/api/events`; the frontend re-fetches the active tab.
  The stream announces its current version to any newly-opened connection, so a `change` event is not
  by itself proof of a change: the client tracks `liveVersion` and refreshes only when the version
  actually moved. Without that, the connect-time replay landed while the page was still making its
  first fetches and doubled every request on every page load; the comparison also keeps a reconnect
  from re-fetching everything when nothing happened while the tab was away, while still catching up
  when something did.
  Spiral Sweep, Routes, and System Info **do** live-refresh as you fly — but **without new network
  calls**: Sweep re-runs against its *already-cached* sphere (`cached_only=1`, silently skips on a
  cache miss), while Routes and System Info are pure-local reads.
- **External enrichment:** EDSM and Spansh are only hit on an explicit action — **Build sweep**,
  **Pull online data** or **Survey** (boxel) — each cached on disk
  indefinitely. The distinction that matters is *network calls*, not re-rendering: live refresh
  re-cross-references journal data against cache, never the wire. **Opening a system modal does
  not fetch** — it renders whatever is cached and offers a *Pull online data* button. (It used to
  fire up to 5 requests per click: EDSM info + bodies, Spansh search + dump, and a second EDSM
  bodies call for the discoverer join.)

## Frontend

Single-page, twenty-four tabs, tab-switch driven by `initTabs()` / `switchTab()`. Several tabs have modes
(Routes: Saved / Corridor / Claim-nearby / Boxel; Non-human: My traces / Canonn; Anomalies: journal /
hand-placed names; Canon Codex: Guardian / Thargoid / Stellar / Sights / Deep Sky / Gathering). A
shared system modal (`showSystem`) renders journal + EDSM + Spansh detail for any clicked system row,
led by the canonical chips — including the same `sysChannelsBox` (exploration/notable/anomaly) and
`sysSignalsHtml` (codex/signals/**Canonn+GEC community catalogue**) blocks the System Info tab uses, so a
system's Notable-channel findings and catalogued POIs read identically in both places.

Key client state:
- `sweepState` — current sweep payload + shared `centerOptions` (system search pool)
- `routesState` — mode (saved/corridor/nearby/boxel) + loaded route/corridor/nearby/boxel payloads,
  plus `boxelLayer` (which Y slice the neighbour grid shows)
- `nonhumanState` / `anomaliesState` — tab mode + cached community-catalogue / naming-anomaly payloads
- `canonState` — Canon Codex category + found/missing filter + cached codex payload
- `GalaxyMap` / `GalaxyMath` ([galaxy.js](../static/galaxy.js)) — the galaxy map, and its sums, which a test runs on their own
- `GalaxyArt` (same file) — the painted galaxy, shared with `RaxxlaStory` / `StoryMath` ([story.js](../static/story.js))
- `Elite84` / `Charts84` ([elite84.js](../static/elite84.js)) — the 1984 galaxies and their charts
- `sysinfoState` — selected system's journal + online data (merged by body name)
- SSE `EventSource` on `/api/events` drives the live dot + auto-refresh, gated on `liveVersion`
- `store` — thin `localStorage` wrapper (`rh_*` keys) persisting active tab, sweep params/filter/sort,
  selected route/filter across reloads

**Render cost.** Three rules keep a big save responsive, all of them things that went wrong once:
- Free-text search boxes are `debounce`d (`#poi-search`, `#codex-search`). A filter here re-runs the
  whole filter → sort → `innerHTML` rebuild, and typing a system name fired one per letter.
- Autocompletes (`firstMatches`) fold each option's name to lowercase **once**, at load, and stop
  scanning at the twelve rows they can show — not once per option per keystroke.
- `wireSystemClicks()` walks the *whole document*, because every tab's markup stays in the DOM once
  visited. It must stay guarded by `_systemWired`, which skips a name that has already been through
  it; without that guard, one keystroke pays for every system name in the app.

**Plotly is loaded on demand**, by `ensurePlotly()`, only when the Frontier or Routes map is opened —
the two things in the app that use it. It is ~3.5 MB from a CDN, and as a blocking `<script>` in
`<head>` it delayed first paint of every tab (including ones with no chart) and hung the app outright
on a machine with no internet. A failure to load now costs the map alone: the rest of the Frontier
tab is local data and still renders.

**Distance reference frame** — one global toggle in the header (`⊙ Sol` / `◈ You`) decides what every
distance in the app measures. This was previously two separate *sort* options, so the figure shown
depended on how you happened to be sorting: choosing "Name" silently reverted to Sol. Reference frame
is a display decision, not an ordering one. `rowDistance()` resolves a row in the active frame,
`distLabel()` always states which frame it used, and the choice persists via `localStorage`. Selecting
"you" without a position fix falls back to Sol rather than showing nothing.

**One scroller per page.** `<main>` is the only thing inside a tab that scrolls. Lists used to sit in
`.scroll-area` boxes capped at 70vh (plus `.cr-jobs`, `.dd-table`, `.bio-found` and an inline cap on
Carrier's finance windows), each with its own scrollbar inside the scrolling page: the wheel moved
whichever box the pointer was over, and stalled when that box hit its end. Lists now flow at full
length and `data-table` headers stick to the top of `<main>`. `.scroll-area` survives only as a class
hook. Two consequences to keep: a wrapper around a sticky header must not set `overflow: hidden`
(it becomes the scroll container and the header stops sticking; `.shell-card` uses `overflow: clip`),
and code that preserves scroll position across a live refresh saves `$("main").scrollTop`.
`switchTab()` resets `<main>` to the top. A `.cr-rail` pins beside its list (`.cr-fits`, set by
`initRailFit()`'s ResizeObserver) only while it fits in the viewport; a taller rail scrolls with the
page instead of getting a scrollbar. Overlays (modal, autocomplete dropdowns, colonisation picker)
and the sidebar keep their own scrolling.

Shared helpers: `featureChips` / `featureSummary` / `matchesFeatureFilter` render the notable-body
badges; `wireSystemClicks` injects the **⧉** copy button beside every system name; `currentSysLower`
+ `scrollToCurrent` drive the "you are here" highlight.

**Canonical system chips** (`systemChips` / `youStateChip` in app.js) — one chip vocabulary fed a
normalized model, used across Corridor, Claim-nearby, Spiral Sweep, and the System modal: YOU state
(untouched/visited/honked/FSS/mapped) · 1st-disc · COMMUNITY (uncharted/known via `in_dump`) ·
captured/re-fly · data gaps · value · alien · Canonn POIs. Per-view model builders map each view in.

**Galaxy Map** ([galaxy.js](../static/galaxy.js)): a perspective view on plain Canvas-2D (no WebGL → runs in Brave). The camera is a
point on a level plane (`at`), a distance, a turn and a tilt. Everything that moves it goes through `GalaxyMath`.

## Layout

```
app.py            Flask backend, SSE watcher, EDSM/Spansh proxies + cache
net_gateway.py    Single choke point for live EDSM/Spansh/Canonn requests — throttling + audit log
check_deps.py     Pre-flight Python/Flask check, run by run.sh/run.bat before app.py starts
parser.py         Journal + VisitedStarsCache → model (first_discovery, in_dump, name recovery, current_system)
id64.py           Offline id64 → coords decode + VisitedStarsCache.dat reader
procgen.py        Offline procedural name generation (wraps vendored EDTS pgnames)
naming.py         Naming-anomaly detector (hand-placed system names)
canonn.py         Canonn/GEC known-location catalogue lookup
planner.py        Route builder: nearest-neighbour tour + min-bottleneck corridor
boxel.py          Boxel explorer: cube roster + virgin systems + neighbour grid
canon.py          The Canon Codex: curated "things worth flying to", matched to your data
sweep.py          Spiral-shell planner + Spansh freshness/coverage index (+ cached_only)
avatar.py         The commander's picture
body_globe.py     Pins for the planet view (deposits, rigs, landings)
lighthouse.py     The squad's list on raxxla.app, and sending a system to it
faction_watch.py  Every system's factions as you last saw them
powerplay.py      Your power, rank, and each week's merits
bond_ledger.py    Combat bonds held, cash-ins, and the wars they were for
system_export.py  Ranked mining export for one system, and the Mining systems list
body_notes.py     Shareable notes on a body, for the resource export
marked_pictures.py  Marked ring and planet screenshots, for the resource export
carrier_fuel.py   Carrier tritium ledger: derived tank + baselined reserve, from journals
superlative_records.py Personal bests in EDAstro's attribute categories, in
                  EDAstro's units, + a Discord-paste export
carrier_finance.py Carrier balance windows + inferred upkeep; the journal gives a
                  balance, never a cashflow, so these are windows not transactions
carrier_log.py    Carrier hop log from position reports (not CarrierJump — that misses
                  every hop you weren't aboard for); own-carrier filtered after parsing
routes.py         Saved Spansh plotter + fleet-carrier exports → cross-referenced waypoints
body_features.py  Notable-body tag derivation (journal + Spansh), shared by sweep & routes
scoring.py        Breadcrumb-weighted ranking
signals.py        FSS signal classifier (useful vs noise)
lore.py           Old Worlds Cluster, lore systems, breadcrumbs
canon.py          Canon Codex: curated Guardian/Thargoid/Stellar/Gathering reference × your footprint
stellar.py        Star glossary: 51 StarType codes, tiered common→legendary, × your
                  per-region census; reassembles "TTS5 Va" from the journal's 3 fields
resolved.py       Manual "mark complete" overrides
visited_cache.csv Legacy VisitedStarsCache export (unioned with the live .dat for names/lost-ids)
data/             catalog.db (Canonn/GEC), id64_names.json (name recovery), raw/ dumps
vendor/edtslib/   Vendored EDTS pgnames (BSD) — offline procedural name engine
scripts/          Canonn/GEC importers (re-ingest catalog.db from data/raw/)
run.sh            check_deps.py, then cd $here && python3 app.py
install-desktop-shortcut.sh  Generates + installs the Linux .desktop entry (Exec=raxxla-launcher.sh)
static/           index.html, app.js, style.css
routes/            drop-in Spansh plotter/fleet-carrier .json exports (the Routes tab reads these)
cache/edsm/       disk cache (EDSM + Spansh), no TTL + state/manual_resolved.json
docs/             this documentation
```

## Conventions

- External fetches: short timeouts, identifying User-Agent, best-effort (failures degrade, never crash).
  Timeouts and User-Agent all come from [http_config.py](../http_config.py) — never
  re-declare them in a module. EDSM single/sphere calls get 10s, the 50-system batch lookup 20s
  (bigger response), Spansh 12s.
- **Every live request goes through [net_gateway.py](../net_gateway.py) — no exceptions.** It's the one
  place in the app allowed to call `urllib.request.urlopen`; new provider code that reaches for `urllib`
  directly bypasses per-provider throttling and the audit log. The gateway doesn't decide *whether* a
  request happens — each call site's own cache-read + explicit-fetch check still owns that, unchanged —
  it only owns the wire once a call site has already decided to reach out. `GET /api/net-audit` shows
  the last 200 attempts, success or failure; it resets on restart.
- **API frugality is opt-in, enforced in one place.** `_network_intent()` in app.py is the single
  gate: **cache-only is the default**, so a route that never calls it — or a client that sends
  nothing — physically cannot reach EDSM or Spansh. Two escalations, both requiring a deliberate
  user action:
  | Param | Meaning |
  |---|---|
  | *(none)* | cache-only. Serves what's stored, reports `unchecked` for what isn't. |
  | `?fetch=1` | network permitted — fill in whatever isn't cached |
  | `?refresh=1` | network permitted **and** bypass the cache (implies fetch) |
  Responses distinguish **`unchecked`** ("we never asked") from **not found** ("the provider has no
  such system"). Never collapse those — for a tool that hunts unrecorded systems, they are opposite
  claims. Legacy spellings `cached_only=1` (sweep) and `edsm=1` (boxel survey) are still honoured,
  but only ever make a route *more* frugal.
- **Cached data never expires by itself.** [diskcache.py](../diskcache.py) serves a cached document at
  *any* age and reports how old it is; a refetch happens only when nothing is cached, or when the user
  explicitly asks (`?refresh=1`). Age is advisory — it labels data stale in the UI, it never triggers a
  network call. (Before this, a 24h TTL meant 84 of 91 cached spheres were treated as absent, so live
  refreshes gave up on data sitting readable on disk.)
- Cache files record `fetched_at` inside the document, not via mtime — a backup restore or `rsync`
  would otherwise make every cached system look freshly fetched. Files predating this carry no
  envelope; their age falls back to mtime and is flagged `approximate`.
- After editing Python, **restart** the process (no reloader). After frontend edits, hard-refresh the browser.

## Where files live

Nothing of yours is kept beside the code, so replacing the app never touches it ([saves.py](../saves.py)).

| What | Windows | Linux |
|---|---|---|
| Library: `deposits.db`, `lighthouse.json`, `catalog.db`, `avatar.png`, `userdata/`, `state/`, `routes/`, the picked game folder | `%APPDATA%\raxxla-hunter` | `~/.config/raxxla-hunter` |
| Downloads that can be fetched again: `edsm/`, `canonn/`, `raw/` | `%LOCALAPPDATA%\raxxla-hunter\cache` | `~/.cache/raxxla-hunter/cache` |

The first start after this change copies an older install's `userdata/`, `cache/`, `spanshRoutes/`, `avatar.png`
and `data/catalog.db` across. It never moves, deletes or overwrites, and `brought_over.json` records that it is done.

A missing catalogue is built in the background after the page is up. A source that fails then is tried again at the next start.
It isn't in the installer: some of it may be passed on only on terms that open source doesn't allow.

## The Windows app

[desktop.py](../desktop.py) runs the same server in a window of its own (pywebview on WebView2), so nobody needs Python
or a terminal. One runs at a time; opening it again brings the window forward, and closing the window quits. It refuses to
start beside a browser Hunter, because two would save over each other. Its output goes to
`%LOCALAPPDATA%\raxxla-hunter\hunter.log`, with the run before in `hunter.old.log`.

`server_control.DESKTOP` is how the server knows: Restart, Stop and the folder window ask it instead of starting a script.

[scripts/build_app.py](../scripts/build_app.py) makes the app folder and the installer
([installer.iss](../scripts/installer.iss)); how to set it up is at the top of the file. What ships is listed there by name.
Raise [version.py](../version.py) for each release. The installer is per user and never touches saves.

### The shell and the code

The installed app is a small shell ([shell.py](../shell.py), [versions.py](../versions.py), Python and the libraries) and a folder with
Hunter's own code. The shell picks the folder: the one the installer brought, or a newer one in
`%LOCALAPPDATA%\raxxla-hunter\versions`. An update only adds a folder, so there is no installer to run and no new program for
Windows to judge.

A new version is on trial until its page has opened once. If it can't start, or twice never gets that far, the version before it
comes back and this one isn't offered again. Settings lists the versions still here, to switch by hand.

An update can't change the shell. When a library is added, or `versions.py` changes, raise `SHELL` there and `NEEDS_SHELL` in
[version.py](../version.py): older shells are then offered the whole installer instead. A test fails if a library is added without it.

### Updates

[updates.py](../updates.py) reads `raxxla.app/hunter-version.json` when the app opens and when Check for Updates is pressed.
Nothing installs until Update and Restart is pressed, and the download has to match the size and SHA-256 in that file.

To release: raise [version.py](../version.py), say what's new in [CHANGES.md](../CHANGES.md), and push. GitHub runs the tests, builds
the installer and the update, and leaves them as a draft release ([release.yml](../.github/workflows/release.yml)). Publishing that draft offers
it to everyone: raxxla.app reads `hunter-version.json` from the newest release. A draft isn't offered. Pushing again before it is
published makes the draft again; once it is published, that version is done.

To try an update out: `python shell.py` with `RAXXLA_UPDATE_URL` set to a version file served from this computer.

Sign the build first. Windows 11's Smart App Control can block an unsigned app outright, and an update it blocks would replace
a Hunter that worked. Its log is Event Viewer > CodeIntegrity > Operational, event 3077.
