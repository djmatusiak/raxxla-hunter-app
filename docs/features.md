# Features

The app has eighteen tabs, opening on **Lighthouse** (incl. **Stats**, **Non-human**, **Biology**, **Codex**, **Stellar**, **Frontier**, **Canon Codex**, and **Watchlist**). Everything is driven by your parsed journals; external data (EDSM,
Spansh) is pulled on demand and cached.

> **Copy a system name anywhere.** Every system name across the app has a small **⧉** button beside
> it that copies the name to your clipboard — paste straight into the in-game galaxy map search. The
> system-modal title and System Info header have one too.

> **Remembered between reloads.** Your last active tab, sweep centre/radius/filter/sort, and
> selected route + filter are saved in the browser (`localStorage`). On reload the app reopens your
> last tab and restores the controls — but the sweep won't auto-rebuild (that's a deliberate,
> cache-or-network action; press **Build sweep**).

> **↻ Refresh vs ⟲ Restart vs ⏻** (header, top right). **Refresh** re-reads your journals — the right
> button for "I just flew somewhere". It can never pick up a change to the *Python*, which was loaded
> when the process started: editing `app.py` or any module meant a terminal trip, then a hard reload
> here for the new static files. **Restart** does both from the header — it re-execs the server, waits
> for it, and reloads the page, which restores the tab you were on from `localStorage`. **⏻** unloads
> the app and lands you on the **launch page**, which has a **▶ Start server** button.
>
> The trick that makes Stop reversible from a browser: it does **not** exit. It `execv`s into
> [standby.py](../standby.py), a listener with a Start button and nothing else, holding the same port.
> Measured on a real save, that takes the process from **113 MB to 31 MB** — same pid, whole image
> replaced, every parsed system freed — while keeping something alive for the tab to talk to. Same
> origin, same port, so your `localStorage` survives and Start returns you to the tab you left.
>
> An earlier version really did `os._exit(0)`, and it stranded the tab on a dead socket with no way
> back but a terminal. **A page cannot start a server that isn't running** — that is why EDCoPilot ships
> a native controller window, and why the process here never fully exits instead. Quitting for real is
> still `Ctrl-C`. The desktop icon (`raxxla-launcher.sh`) no longer boots the app directly either — it
> runs the stdlib-only dependency preflight, then lands on the launch page; the app itself only starts
> once you press Start there. `./run.sh` alone still boots straight into the app from a terminal;
> `./run.sh --standby` lands on the launch page. On Linux the icon itself comes from
> `./install-desktop-shortcut.sh`, which generates `raxxla-hunter.desktop` (`Exec=raxxla-launcher.sh`,
> absolute paths for the checkout it was run from) into `~/.local/share/applications/` and your
> Desktop, and marks the desktop copy `metadata::trusted` — GNOME/Cinnamon silently refuse to launch
> an untrusted `.desktop`, which looks exactly like a broken shortcut. Re-run it if you move the
> project folder.
>
> All three controls only appear when the server is bound to loopback **and** the request came from this
> machine, and all require a header a cross-origin page cannot set — an install shared on the LAN
> (`host = "0.0.0.0"`) offers no process control at all, and no web page you happen to have open can
> stop your server behind your back. Transitions are confirmed by the `mode` field and a **newer
> `started_at`**, never by the pid (`execv` keeps it) and never by "did it answer" (both images answer).
> If the new code fails to import, nothing comes back and the UI says so instead of spinning.
>
> **Auto-stop.** The app also drops itself to the launch page on its own, with nobody touching ⏻ —
> `/api/events` (the SSE stream the live-status dot already rides on) tracks how many tabs are
> connected, and once that count has sat at zero for `auto_stop_idle_minutes` (default 2, `0` disables
> it), a background thread triggers the same `execv` into `standby.py`. The count, not a clock, is what
> starts the timer, so a tab left open overnight never trips it and a page reload's brief
> disconnect/reconnect is nowhere near the window; it only fires once every tab is actually closed.

---

## Exobiology & body values (accurate)

Value estimates match the game. Biology is valued **per species** (not per genus) from an authoritative
Vista Genomics table ([bio_values.py](../bio_values.py), 98 species, served once via `/api/bio-values`):
Frutexa *Acus* is 7,774,700, Frutexa *Flammasis* 10,326,000 — a per-genus guess got these badly wrong.
**First footfall / first logged = ×5** (Frutexa Acus first-footfall = 38,873,500). System Info's Biology
box shows *base* and *×5 first-footfall*; body-value estimates were rebuilt to realistic first-discovered +
mapped figures (exact values still come from EDSM/Spansh on demand).

## The three channels (valuable ≠ notable ≠ anomalous)

Every parsed system is scored on **three independent channels** ([system_channels.py](../system_channels.py))
that deliberately never blend into one number:

- **💰 Exploration** — routine but real worth: ELW/WW/AW/terraformable value + biology value. *A payday.*
- **✦ Notable** — community-documented **rare finds** ([rarity_detectors.py](../rarity_detectors.py)): CJ
  carbon stars, Wolf-Rayets, a water world in a moon slot, ringed Earth-likes, metal-polluted white
  dwarfs, stellar nurseries, paired compact remnants, multi-ELW systems. Includes a documented **zero-weight "looks rare
  but isn't"** set (neutron stars, black holes, ringed gas giants) so common things never inflate the list.
- **◈ Anomaly** — the **Raxxla-relevant** channel: hand-placed (non-procedural) names deep in procedural
  space, Notable Stellar Phenomena, non-human presence.

A system can top one channel and be blank in the others — that separation is how the app stays honest that
Raxxla might not exist. The channels surface as their own chips in **Spiral Sweep** rows, a three-box panel
in **System Info**, and the `finds` on **Boxel 3D** points.

The `✦` chip's visible label is always a short, human-readable category name (`Close Orbit`, `Wolf-Rayet
Star`, `Helium-Dominant Atmosphere`, …), never the finding's full data sentence — `NOTABLE_LABEL` in
[app.js](../static/app.js) maps each `rarity_detectors.py` category to its short form, falling back to an
auto-titlecased category slug for anything unmapped. The full sentence (exact ratios, K/atm/g readings,
etc.) stays available in the chip's hover tooltip. With more than one finding, the chip collapses to
`N notable` instead, with every finding's category + detail listed in the tooltip.

## Header identity bar
Who and where you are, on every tab, in the app header: **CMDR** (click → Commander page), the
**ship** you're flying (type underneath; hover for the ident), your current **system** and your
**carrier**'s system with its distance from you ("here" when you share a system; hover for its name and
callsign) — both open the system modal — and **liquid** credits (wallet + carrier bank). It's built
from `/api/summary` by `renderIdentityBar()`, and every place that fetches the summary goes through
`applySummary()`, so it refreshes with whatever tab you're on, live journal updates included.

It replaced three copies of the same facts: the old Dashboard's "You are here" / "Carrier" boxes, the
Commander page's location line, and the avatar pop-out (the sidebar avatar now opens the Commander
page directly). Narrow windows shed detail rather than squeeze it: below 1500px the ship type goes,
below 1250px the carrier, below 1000px the whole bar.

## Collection
Under **Catalogue**. It was called the Dashboard and was the landing tab until [Lighthouse](#lighthouse) took that place. It is the app's answer to "what have I got, and what's missing?" It replaced the old
Overview tab, which was a wall of counts nobody read.

**The organising idea: the to-do list *is* the gap in the collection.** Found and unfound live in one
card, so they cannot drift apart. Each card shows `have / total`, and clicking it expands in place
into a sortable row list of every item in that category — collected or not — rather than navigating
away. Rows sort by name, found-first, or distance, in whichever frame the global **distance toggle**
selects (Sol or you).

Cards: **Biology**, **Codex**, **Notable sights**, **Green gas giants**, **Guardian & Thargoid
sites**, **Catalogued POI systems**, **Lore systems**, and **Your first discoveries**.

### Honest denominators
The one rule this tab exists to keep. A percentage bar looks better than a bare count, which is
exactly why it's tempting to invent the number under it. Every card declares which kind it is:

| Kind | Meaning | Shows a % ? |
|---|---|---|
| `complete` | The set is genuinely finite and fully known | **Yes** |
| `reported` | A community floor — the real total is unknowable | No |
| `none` | No honest denominator exists at all | No |

So the Codex card shows a count and no total, because Frontier publishes no list of every possible
entry. "0 of 65 green gas giants" means *65 were reported to the community catalogue*, not that 65
exist. **Notable sights** is `complete` — but only because it counts kinds of sight on this app's
own checklist, and the card note says so rather than letting the percentage imply anything about the
galaxy.

Two cards answer in place rather than expanding into a list the tab already does better:
**Biology** shows the current region's gap plus recent turn-ins, and **Catalogued POI** shows the
best-rated unvisited sites nearest you — the question the table's default view doesn't answer.
Both carry a link through to their tab.

Where a row's *item* is the system itself (POI, lore, first discoveries), the name renders once as a
single clickable cell; printing it in both the name and system columns misaligned the grid.

Unfound things carry no location, so their rows have no distance. Each category documents what its
distance actually measures (`DIST_MEANS`), and if nothing currently shown has one, the tab says the
sort is a dead control instead of looking broken.

## Anomalies
Filterable list of exploration anomalies flagged by a post-parse pass:

| Type | Meaning |
|---|---|
| `unhonked` | Jumped in and out without an FSS Discovery Scan — **one row per system**, with a transit count. **Inhabited systems are excluded**: a populated system is already charted, so honking gains no data anyone lacks and no first-discovery credit is possible, and those are exactly the systems crossed repeatedly on trade and engineering runs. `Population` comes straight from `FSDJump`, so it's the game's own answer. Cut 225 rows to 110 — 60 duplicates, the rest inhabited |
| `partial_fss` | Honked but never finished surveying — **real outstanding work** |
| `pre_log_survey` | The honk reported **100% already surveyed**: you surveyed it in a session predating your journals. `FSSDiscoveryScan.Progress` is the game's per-commander survey record and persists across sessions, and the game re-emits nothing for work already done — a whole visit produces `StartJump`, `FSDJump`, `FSSDiscoveryScan` and not one `Scan`, not even the arrival star's auto-scan. **Nothing outstanding; revisiting recovers no data.** Previously reported as `partial_fss`, which read as a to-do and sent you back for nothing — 94 of 163 were this |
| `binary_neutron` | Two+ neutron stars in one system (Dark Wheel match) |
| `earthlike` / `ammonia` / `black_hole` | Rare body classes |
| `unresolved_uss` | Interesting USS *discovered* (`FSSSignalDiscovered`) but never dropped into (Anomaly / NonHuman / Aftermath / MissionTarget only — bubble noise filtered out) |
| `investigated_uss` | Interesting USS you actually **dropped into** (`USSDrop`), with type + threat. Non-human (Thargoid/Guardian) contacts reach the journal *only* as `USSDrop`, so this is the sole record of real *space* Thargoid encounters |
| `nonhuman_presence` | Confirmed non-human site, from **any** journal trace: a non-human `USSDrop`, collected alien materials (`alien_materials`), a **landed** surface site (`surface_pois` — Thargoid/Guardian), or a Thargoid/Guardian **body signal** (FSS/DSS). Splits Thargoid vs Guardian and lists the evidence. A complete galaxy-wide index of the non-human data in your whole log history. Strongest Thargoid/Guardian breadcrumb |
| `odd_orbit` | A **planet** whose orbit carries it far out and back — eccentricity ≥ 0.8, or ≥ 0.5 while swinging beyond every other orbit in the system (`wanderer`). Tests the author's premise that Raxxla could sit *in a place that's not a place*. Companion **stars** are excluded: the naive "widest orbit" test finds only wide binaries — in a 3,468-system save, 14 systems have a body orbiting 100× beyond the next widest and **every one is a star** (one is Proxima Centauri, which really does orbit Alpha Centauri at ~13,000 AU). Ground truth: run over Sol this finds **Sedna** and **Persephone**, the real outer bodies Elite models. 11 bodies in the whole save |
| `codex_entry` | Every codex hit, NEW entries marked. **One row per (system, entry)** with a `×N` count — the game re-fires an entry for each instance scanned, so twelve obelisks at one Guardian site produced twelve identical rows (381 → 331) |
| `missed_biology` | DSS found N biologicals, you analysed fewer than N genera |

## Commander
Who you are on one screen, from the journal's `Statistics` dump and `LoadGame` credit balance —
**no network**. A nav tab under Lighthouse; the sidebar avatar and the **CMDR** name in the header bar
also open it (it used to be a hidden Profile page behind an avatar pop-out). Top to bottom:

- **Your picture** ([avatar.py](../avatar.py)) — click it to choose a file (cropped to a square), take the
  one from your Lighthouse profile, or remove it. The one it replaces is kept as `avatar-previous.png`.
- **Four KPIs** — net worth, liquid credits (wallet + carrier bank), time played (with jumps and ly),
  and the ship you're flying (value, jump range).
- **Earnings by playstyle** — one bar splitting lifetime profit across exploration, exobiology, combat,
  trading and mining. Each legend entry opens that playstyle's tab; hover for the breakdown.
- **Ranks** — all eight ladders as compact bars with Elite tiers highlighted. The tier and Frontier's %
  show on the line; the full reading (way to the top rank, estimated credits to next tier where the
  thresholds are known) is the tooltip.
- **Powerplay** ([powerplay.py](../powerplay.py)) — your power, rank, total merits, this week's merits and the
  distance to the next rank, then the last 12 weeks as bars. Pick a week to list the systems its merits
  arrived in and who held each when you last saw it. The journal never says where merits were earned, so
  the place is where you were when they arrived. Weeks start on Thursday at 07:00 UTC. Hidden if you never pledged.
- **Fleet / Deaths / Lifetime tiles** — ship count and total value, death count with the latest one,
  systems visited and firsts. **Fleet** opens the Fleet tab; the other two open their folded section
  below: the **Death log** and the full **Exploration / Exobiology** counters. Open sections stay open
  across live refreshes.

Commander has three tabs of its own nested under it in the nav, because they're about you rather than a
playstyle: **Fleet** (below), the on-foot **Loadouts** (moved out of Playstyles) and **Contacts**.

### Contacts ([contacts.py](../contacts.py), [contact_store.py](../contact_store.py))

Every other commander your journals mention, built to track one down (first use: hunting a squadron
leader for a promotion fight). **No network.** List on the left (Tracked / Friends / Squadron / Everyone, search),
one commander in full on the right. A green dot on the nav tab means someone you track is online.

What the journal does and doesn't give, checked against real journals:
- **`Friends`** (`Online` / `Offline` / `Added` / `Requested`) only fires while *your* game is running: at
  login it lists who's online, then each change. So online history is only known for hours you played
  too. Sessions run from Online to their Offline, or to your Shutdown / the end of that journal file
  ("online until at least"). **Online now** needs your game running: no `Shutdown` yet and a journal
  event in the last 3 hours (a crash writes no Shutdown).
- **When they play** is a 24-cell UTC heatmap: of the hours you were in game at hour *h*, the share they
  were online too. Divided by your hours on purpose; raw counts would just redraw your own schedule.
  Hatched cells are hours you've never played (unknown, not zero).
- **Location is never journaled for another commander.** They're placed only by being near you: a
  `ShipTargeted` on a CMDR (ship, rank, squadron, power, legal status), a message on the `starsystem` /
  `local` channel, an interdiction (`IsPlayer`), `PVPKill`, or a `Died` whose killer carries the `Cmdr`
  prefix. Squadron / wing / player chat is kept as messages but places no one.
- **Carriers**: every `FSSSignalDiscovered` of type `FleetCarrier` (on arrival in a system), plus
  `Docked` / `CarrierJump` on one, builds a per-callsign trail. Which carrier belongs to whom isn't
  journaled, so you link it (Track → carrier callsign); until you do, carriers flying the commander's
  last-scanned squadron tag are offered as candidates. The trail is "where *you* saw it", not where it is.

**Lighthouse codes.** Lighthouse gives a new client a code to prove their commander name, and they send it to you as a direct
message in game. When one arrives (`LOR-XXXX-XXXX`, last 14 days, direct messages only) a box at the top of Contacts shows
who the game says sent it, with a button to copy the line for Lighthouse's Surveyor Console. Nothing is sent anywhere.

**Alerts** (🔔 in the filter row, on by default, saved per browser): when someone you track comes
online, three rising pings and a spoken "Target online"; when their carrier turns up in a new system
(your journal, Spansh or the live watch), two low pulses and "Target carrier moved". Each also leaves
a toast (click it to open Contacts). Checked on every live change, whatever tab is open; the first
check after loading only sets the baseline, so opening the app never alerts by itself. Browsers allow
sound only after a click on the page, so click anywhere once after loading (**Test** plays it).
Online alerts need your game running, the same as the online dot.

**Going offline often isn't journaled either.** The game writes a friend coming Online far more
reliably than going Offline (about 490 to 60 in these journals), so an Online with nothing after it
stops counting as "online now" 90 minutes after their latest Online line. After that the list shows
"came on X ago, maybe gone". A session that never got an Offline is cut off at that point too, so
the hours-online figure and the when-they-play chart no longer stretch to the end of your own game.

**Friends' locations aren't journaled.** The in-game friends panel shows a friend's system ("OPEN:
<system>"), but that comes straight from Frontier's servers to the game screen: the `Friends` event
carries only `Name` and `Status` (checked across ~3,000 events), and the location appears in no
journal or other game file. So log it by hand: **Where you've seen them** on a commander's card has a
**Log location** box (type the system, press Enter). It suggests systems from your journals, the same list as System Info's search: arrow keys and Enter pick one, Enter again logs it; a system you've never visited can still be typed in full. Logged locations join the trail tagged "you
logged it", with distance from you, and become the list's "last placed in" when newest; × removes a
typo. They're stored with the commander's saved info (`state/contacts.json`, local only); logging
someone you hadn't saved saves them, untracked. API: `POST|DELETE /api/contacts/<name>/location`.

**Squadron** filter: your squadron's 4-letter tag isn't journaled (`SquadronStartup` gives its name
and id only). Anyone who spoke on the `squadron` chat channel was in it, so the tag most of them were
scanned wearing is taken as yours. A squadmate is anyone who spoke there, or was last scanned with that
tag. Commanders who never did either won't show, and someone who has since left still will.
A **pasted roster** adds to that (Inara only lists members registered there, so it can't replace it);
the squad tag's tooltip says which source put each commander there. Paste one name per line, or rows copied from the squadron's Inara
roster page (first column is the name; "Name (Other Name)" matches either). Stored in
`state/squadron_roster.json`; `POST /api/contacts/roster`. Roster members never seen in your journals
are still listed.

**Finding the carrier now** ([carrier_watch.py](../carrier_watch.py)). A commander can't be followed
from outside: EDDN obfuscates uploader names and forbids Cmdr-specific data in uploads. Their carrier
can, and it's often the only location you have. Two sources on the carrier card, both only for
carriers linked to someone you track; sightings merge into the trail tagged by source and persist in
`state/carrier_sightings.json`:
- **Where is it now? (Spansh)**: one Spansh search by callsign, only on the button. The station record
  is the last time *anyone's* uploader reported it. Respects the Spansh provider switch.
- **Live watch (EDDN)**: a background thread on `tcp://eddn.edcd.io:9500`, **off by default**, its
  on/off saved in `state/carrier_watch.json` and resumed at startup (not when offline). EDDN can't
  filter server-side, so the whole feed arrives; a byte test for the callsign/MarketID drops nearly
  every message before decoding. Matches: `fsssignaldiscovered` (signal name with the callsign: anyone
  arriving in its system), `journal` Docked/CarrierJump/Location (StationName or MarketID), `commodity`
  (marketId: anyone opening its market). `fcmaterials` has no system and is skipped. A move refreshes
  open tabs at once without a re-parse; repeat reports of the same system at most once a minute.
  Needs `pyzmq` (optional in requirements.txt). Connects and failures show in the network audit as `eddn`.

Saved info (carrier callsign, Inara link, notes) and **tracking** are separate. You can save info on
anyone without tracking them. ☆ Track pins someone to the top and puts their carrier on the live
watch, and stopping tracking keeps their info. Both are stored in `state/contacts.json`, out of band
like system notes, so a re-parse never touches it. API: `GET /api/contacts?scope=`, `GET /api/contacts/<name>`,
`POST /api/contacts/<name>/info` (saves only the fields sent), `POST|DELETE /api/contacts/<name>/track`, `POST /api/contacts/<name>/carrier/locate`,
`GET|POST /api/carrier-watch`.

### Fleet
Every ship you own, as its own tab (it used to be a folded list at the bottom of the Commander page).
The ship name in the header bar opens it too.

- **Summary strip** — the ship you're flying, ship count and how many systems they're parked in, fleet
  value with your current rebuy, and engineered modules across every ship with a recorded fit (ships
  you've never flown since the journals start are counted apart).
- **Roster** (left) — a card per ship: name, type, where it's parked, value, engineered-module count,
  or "no fit recorded". Sort by **Value** (current ship first), **Location** (grouped by system, where
  you are first) or **Type**. The pick and the sort persist across reloads.
- **Ship detail** (right) — name, ident, type, location and when the fit was recorded; value, rebuy,
  jump range, cargo, fuel, unladen mass, hull health and engineered count, all read from that ship's
  last `Loadout`; the EDSY copy-export; then the module grid.
- **Modules** — grouped as in outfitting. The same module with the same engineering takes one line with a
  count and its slots ("×4 · Slot 1, 2, 3, 4"). The planetary approach suite isn't listed: every ship has one.
- **Module names** match the outfitting screen: "Pack-Hound Missile Rack (Medium, Fixed)", "Mk II Cargo
  Rack (8E)", "Lightweight Alloy", blueprints like "Charge Enhanced Power" and "Short-Range Blaster".
  Hardpoints are labelled by size (Large 1, Medium 2…), and the newer hulls' Military/Cargo/approach-suite
  slots sit with the optional internals. Four newer Mk II modules have no name anywhere in the journal
  (Mk II Vessel Hangar, Gravity Optimised and Agile Boost thrusters, the Mk II SCO drive); those are
  named by the game's Mk II pattern and still need checking against an outfitting screen.
- **Hangars** — an **SRV hangar** / **Vessel hangar** stat in the ship's header row for each hangar it
  actually has; a ship with none shows none. Hover for how and when the vehicle was seen. `Loadout` lists hangar *modules* but never their
  contents, and picking a vehicle on the livery screen writes no event at all (checked against a real
  refit, 2026-12-17). So a vehicle is named only from evidence in **that ship**: a `LaunchSRV`,
  `LaunchFighter`, `DockSRV`, `DockFighter` or `RestockVehicle` while you were in it, with the date and
  how it was seen. Any `Loadout` where that ship's hangars of that kind differ voids it, even if the same
  module is later refitted. Until then it's a dashed **?** (tooltip: not known yet), never borrowed
  from another ship. The Nomad counts as a ship-launched vessel: it launches through `LaunchFighter` and
  docks back as `DockSRV` `lander01`. A fighter whose hull no event names stays unnamed rather than
  guessed (`parser.finish_ship_vehicles`).

The old "what this app has parsed" banner is gone: every count on it is a headline on its own tab
(Codex, Frontier, Biology, Non-human).

> **Snapshot caveat, handled:** `Statistics` is only rewritten when you *load into the game*, so between
> sessions its counts lag the live Codex. The header shows the snapshot time, and **exploration and
> exobiology profit are brought live** — it adds up `MultiSellExplorationData` / `SellOrganicData`
> turn-ins logged *after* the snapshot (`since_snapshot`), so they match the in-game numbers to the
> credit. Combat, trading, mining, credits and net worth read "at last load" until your next load.

## Non-human
Galaxy-wide catalogue of every Thargoid / Guardian trace in your entire log history — the same data
behind the `nonhuman_presence` anomaly, laid out as a browsable list. Per system: Thargoid/Guardian
badges, evidence chips (USS + threat, materials, body signals), and **landed surface sites with the
body and exact lat/long** to fly back to. Sortable by distance from Sol / most materials / highest
threat, filterable to Thargoid-only or Guardian-only. Fly-bys you never touched down at aren't here —
the game logs nothing for them.

## Codex
The record of what you **found**: the codex archive. Your first discoveries used to be a second mode
here; they moved to **Frontier**, where the map already plots them, so there's one list instead of two.

The tab **leads with the region × category matrix** (`dashboard.codex_matrix`): in-game the Codex
shows one region at a time, so every region at once is the thing it refuses to do.

| Mode | What it holds |
|---|---|
| **Discoveries** | Every codex entry, deduped (they re-log on revisits). **Grouped by region** by default — the game's own unit — collapsible, or a flat list. Sort by newest / distance / name; filter by category, NEW-only, or free-text search across name, system, region and subcategory |
| **Tourist beacons** | Where they are. Frontier never logs beacon *text*, so this points you back to read them in-game |

Distances follow the header's **Sol / you** toggle — codex entries carry `star_pos`, not just a
Sol-distance, so the toggle actually works here.

**Honest framing, stated on the tab:** this is built from journals, so it is a **floor, not a lifetime
total**. The in-game codex covers the whole playing history; any pre-journal era is missing from here.

## Spiral Sweep
The core planning tool. Pick a focal system; the app fetches every EDSM-known system within a sphere
(max **100 LY**, EDSM's hard cap), bins them into concentric shells by distance, and cross-references
each against your journals.

**Centre picker** — a search box over your visited + lore systems, with an **⦿ Here** button that
fills in your current in-game system. Picking a result, pressing Enter and **⦿ Here** only set the
centre; nothing is searched until you press **Build sweep**. Defaults to your current location.

**Radius** — steps of **10 / 20 / 50 / 70 / 100 LY** that add up, always in 10 LY shells. What you
have fetched is saved for good and shared between steps, so going from 20 to 50 only downloads the
part in between, and going back down downloads nothing. A **●** on a step means it's saved; hover for
its age and system count, or a rough estimate of how many systems it would bring.

**Build sweep** works from the centre outwards and draws each shell as it lands, so 100 LY is one
press, not five. The outer steps are fetched in several smaller pieces, because 70–100 LY alone is two
thirds of the whole sphere. If EDSM gives up part-way, everything closer in stays on screen and the
next Build carries on from there. Sweeps saved before this (one file per radius) are reused as they are.

**Overlapping sweeps are reused.** Build looks for saved sweeps nearby and copies every ring one of
them wholly contains, then downloads the rest. With a 100 LY sweep saved, a new one 10 LY away only
downloads 90–100. Copies keep the age of the data they came from. **Refresh from network** never copies.

**Saved sweeps** lists every sweep on disk, old ones included: centre, how far out it's saved, system
count, age, and distance from you. Picking one fills in the centre and radius; Build shows it.

A shell with more than 200 rows starts closed; its rows are drawn when you open it.

**Per-row data:**
- **Effort tier** — the 5-pip ladder `○○○○○ untouched` → `●●●●● mapped` (see
  [Effort tiers & filters](#effort-tiers--filters) below)
- **Notable-body chips** — `BIO` / `ELW` / `WW` / `AW` / `TERRA` / `NS` / `BH` / `WD` (see
  [Notable-body chips](#notable-body-chips) below). Works for *unvisited* systems too, sourced from
  the one Spansh sphere call — so you can spot an Earth-like or terraformable before you fly there.
- **⟳ freshness** — how long since anyone last uploaded the system to Spansh (`updated_at`).
  Colour-scaled so *older = greener = better hunting* (nobody's been recently).
- **`scan N/M` + `map N/M`** — **your own** progress: planets/moons you've scanned, and planets you've
  DSS-mapped. **These update live as you fly.** Both count **planets and moons only — stars are
  excluded from both sides**, because a star is never a job: the honk reveals every star in the system
  instantly and proximity auto-scans it (`ScanType=AutoScan`), so you never choose to scan one.
  Counting stars only manufactures a gap you can't close — a star auto-scanned on a visit older than
  your journals leaves no Scan record and the game will never re-emit one, so the row would nag forever
  about impossible work. (`sweep._scan_progress`: the honk's `BodyCount` **is** stars + planets and
  excludes rings/belts — verified on a system reporting `BodyCount=27` that holds exactly 5 stars + 22
  planets — so the denominator is `BodyCount − max(len(star_types), 1)`, every system having at least
  one star. Never honked the system? There's no known total, so the chip shows a bare `scan N`.)
- **⬡ body coverage** — `recorded / honk`, with a red `+N no data` flag when the FSS honk reports
  more bodies than are catalogued (discovered-but-never-uploaded — prime first-tag territory).

> **`scan N/M` vs `⬡ N/M` — different questions, different clocks.** `scan 8/9` is *your* scan count from
> your journal; it moves the moment you scan. `⬡ 1/9 · +8 no data` is what **the community** has
> uploaded to Spansh — it is *not* your progress, and it won't budge as you scan (it only changes when
> your uploader syncs and Spansh re-dumps, days later). A row reading `scan 8/9` next to `⬡ 1/9` means
> you've surveyed nearly the whole system and almost none of it exists in any public database — which
> is exactly the first-tag jackpot this app hunts for.
- Score + breadcrumb hits, primary star, scoopable, permit, population, `1st disc` pill, `bio N/M`.

> **⚠️ `pre-log` — survey work the journals can't see.** Verified in-game: **Elite does not re-emit
> exploration you've already done.** Revisiting a system you surveyed in an earlier session emits
> `FSSDiscoveryScan` with `Progress=1.0` and **zero `Scan` events**; flying to an already-mapped planet
> emits nothing at all (`SAAScanComplete` only fires for a probe map you actually complete now). So if
> the work predates your journal history, **re-flying and re-honking will not recover it** — it exists
> only in EDDiscovery's own database or EDSM, if your uploader was running at the time.
>
> The honk's own `Progress` is the game's per-commander survey record and *does* persist, so the app
> uses it. `parser` stores it as **`honk_progress`** — deliberately separate from `fss_progress`,
> because `FSSAllBodiesFound` also drives that to 1.0 and would conflate "I finished it just now" with
> "it was already finished when I arrived". Two consequences:
> - `sweep._status` counts `honk_progress >= 1.0` as **fully FSS'd**. Without it, a system you
>   thoroughly surveyed years ago reads `partial` forever, since `FSSAllBodiesFound` can't fire when
>   there's nothing new to find.
> - A row shows **`scan 2/21 ⚠ pre-log`** when `honk_progress >= 1.0` *and* no `FSSAllBodiesFound` of
>   ours explains it *and* the journals hold fewer bodies than the honk counted. It means: the game
>   says you surveyed all of this, but this app can only see part of it, and no amount of flying will
>   change that.
>
> **Known limitation:** mapping done pre-log is invisible the same way, so `map N/M` and the
> `●●●●● mapped` tier under-report on those systems. Nothing local can fix it.

**Filters:** All / Score ≥ 20 / Missing body data only, a **Your progress** group (Visited — any
effort / Visited but unfinished / one option per effort tier), plus a
**Notable bodies** group (any notable body / biology / ELW / water / ammonia / terraformable /
notable star). **Sort:** Distance / Score / Notable bodies — applied *within* each shell (shells stay
distance-ordered so the expanding-sphere structure holds). Client-side, no refetch.

**Summary & shell roll-ups:** the summary line under the controls tallies notable bodies across the
whole sweep (`ELW 3 · WW 5 · TERRA 8 …`), and each shell header shows its own roll-up so you can see
which shells hold the prizes without expanding them.

**⦿ You are here:** the system you're physically in (from the journal watcher) is highlighted with a
yellow marker; a **⦿ my system** button in the summary scrolls to it and flashes the row.

**Live refresh:** the sweep **re-cross-references your journals on every jump** — status badges flip
`untouched → honked → fully FSS`, chips and progress update as you scan — **without any new network
call**. It re-reads the *already-cached* EDSM/Spansh sphere (`cached_only`); only the explicit
**Build sweep** button ever hits the network. Your expanded shells and scroll position are preserved
across the live re-render. A cached sphere is reused **at any age** — it never expires behind you —
so live refresh keeps working indefinitely. The sweep header shows how old the data is and offers
**Refresh from network** when you want to spend an API call updating it.

### Effort tiers & filters
Your progress on a system renders as a **5-pip effort ladder** (shared by every view via
`youStateChip`, so it's one vocabulary): `○○○○○ untouched` → `●○○○○ visited` (in your star cache, no scan
data) → `●●○○○ honked` → `●●●○○ partial` FSS → `●●●●○ FSS` (every body resolved) → `●●●●● mapped`
(every body resolved *and* every planet DSS-mapped). The colour ramp climbs with the tier, and the
**Chip legend** renders the ladder from the same code path as the rows so the key can't drift.

`sweep.py` emits `bodies_mapped` / `bodies_mappable` / `fully_mapped` for this. Only **planets** are
DSS-mappable (stars never are), so mapping is measured against the planets in your own scan record,
not the honk's body count. A manual `fully_mapped` override asserts the top tier outright.

The **Show** filter has a matching *Your progress* group: `Visited — any effort`, `Visited but
unfinished` (anything short of fully mapped), and one option per exact tier.

### The anchor note — header only, never per-row
The Spiral Sweep **never** shows a per-row `◎` Raxxla-anchor chip (`sweepChipModel` hard-sets
`anchor: null`); `renderSweep` states the sweep's anchors once in the header (`.sweep-anchor-note`).

Why: a sweep is a small sphere sitting far from every anchor, so the whole sphere lands in the same
distance-taper band and the anchor can't separate rows in any way worth acting on.

- **Uniform** (one anchor) → measured on a real sweep, the anchor was identical on **1,108 of 1,108
  rows**, scoring the same `+4` on every one. The header says so and names a better sort.
- **Several in range** → the header lists each with counts and points. Even here the spread is tiny:
  a real sweep from Wredguia QT-M b48-0 spans Pleiades ×429 (+4), Old Worlds ×190 (+4) and Shinrarta
  Dezhra ×170 (+3) — a **1-point spread on a ~14 score**. Not worth a chip on 984 rows.

**Candidates keeps its per-row `◎` chip** — that tab ranks across the whole galaxy, where anchor
proximity genuinely discriminates. The distinction is the sphere, not the chip.

### Uncharted systems you've charted
The known-system list is EDSM's coordinate-indexed sphere. A system you've **visited but never uploaded**
(and that the local Spansh dump doesn't carry either) is absent from it — so the sweep adds it back straight
from your journals: the game's own name (ground truth, not an id64 guess), exact `StarPos` distance, and live
`scan N/M` / `map N/M` / bio / features / score that move as you work it. It carries an `uncharted` chip
(EDSM and Spansh still lack it) and a `captured` chip (the scan data is in your journal, so your EDDN uploader
syncs it without another trip). The summary reports these on their own line (`◈ N uncharted systems you've
charted yourself`) and each shell adds `◈ N yours`.

**A note on `1st ×N` here.** The system-level "first discovery" flag comes from the arrival star's
`WasDiscovered`, which Elite sets when the data was **sold to Universal Cartographics** — not when a
community database holds it. Those two come apart on exactly these systems: EDDiscovery will show the star
as *Already Discovered* while EDSM and Spansh have never heard of the place. So an uncharted row can
legitimately read `1st ×16 · uncharted` — sixteen bodies were yours to claim, the system itself wasn't.

### Unrecorded systems (◇ dialog)
Systems that **provably exist** but that no source we can check holds (EDSM, Spansh, the id64 map, your
journals, VisitedStarsCache). They never appear in the shell rows. One `◇ N unrecorded` badge in the summary
opens a dialog listing them (`unrecorded.py`). "Unrecorded", never "undiscovered": only Frontier knows
discovery status, and many will turn out to be discovered-but-never-uploaded.

The first line of the dialog is a plain verdict: how many were found, that nothing is missing, that gaps still
need checking, or that too little is known to tell. It only counts gaps a database has answered for.

Two kinds of evidence, shown on every row:
- **plotted**: a hop from `NavRoute.json`. The game supplies its real name, star class and exact position,
  so the distance is exact. Hops are kept in the ledger after the route clears, until you have a record of
  the system.
- **proven gap**: a missing sequence number in a boxel with a higher known member (boxels are numbered
  contiguously from 0). Named offline with procgen; names in hand-authored regions are flagged *unverified*.
  The position is only known to the cube, so the row shows a **distance range** (nearest to farthest point of
  the cube), never a single number.

A gap in a cube **wholly inside the sphere** is settled by the sphere itself. A cube that **sticks out**
can have members EDSM knows that were never fetched, and that false positive (Stuemeae UY-S b3-0) is why the
July 2026 boxel guesser was removed. So those gaps are looked up **by id64** in both EDSM and Spansh (at most
1,000 per sweep) and listed only if neither has them, marked *id64-checked*. Never by name: a numbered slot
can be a catalogue star, and the databases hold it under that name (Synuefai GR-T d4-0 is HIP 13666; a name
check called it unrecorded, and the galaxy map showed otherwise). Most of the proof lives here: a
d cube is 80 ly across, wider than most sweeps. Answers are cached per name in
`cache/edsm/unrecorded_id64_checks.json`, so live refresh keeps them; names not yet asked show as
"+N to check" until the next Refresh from network.

A cube holding a **catalogue or hand-named** system (HIP, Gliese, Sol) isn't judged: hand-placed systems
break the contiguous numbering. Around Sol this removes about 60 false entries.

The search starts from the **grid**, not from the databases: every cube of every mass code reaching into the
sweep is listed from geometry alone, then filled with what is known (sphere, Spansh, id64 map, journals,
NavRoute). The dialog's *Cubes reaching into this sweep* table counts each cube as no known system, only slot
0 known, skipped (hand-named), or checked for gaps. Individual systems can't be listed up front: a cube's
population isn't derivable, and only the numbering of known members proves a count.

**Estimated tier (separate section: "Estimated — may not exist").** Not proof. Each row is the *next*
numbered slot of one cube, one that no database holds, with the chance it exists (`unrecorded_estimate.py`):

- **q**: how many systems similar cubes hold. For one mass code, the cubes wholly inside the sweep (or,
  when fewer than 5 are, the occupied cubes that stick out, whose counts are only floors) give rosters.
  The chance slot *k* exists, given slots below *P* exist, is the smoothed share of those cubes reaching *P*
  that go past *k*. At least 3 cubes must reach *P*. Empty cubes also scale by occupancy, but only with
  wholly-inside samples.
- **u**: how much of what provably exists here is missing from the databases. It's measured from the proven
  tier: unrecorded numbered slots ÷ all numbered slots below known ones (per mass code, pooled under 10 slots).
- **Chance shown = q·u / (q·u + 1 − q)**: the chance that a slot no database holds exists. Where everything
  is recorded (u ≈ 0, near Sol or on the busy lanes), a missing slot is almost certainly empty space, and
  nothing is listed. Rows are shown at 30% or better.

For cubes that stick out of the sphere, the next slots are checked by id64 first (up to 30 per cube, 1,200 per
sweep). If a database knows a higher slot, the cube's roster grows and the absent slots below it move to the
**proven** list. Every estimated row carries its reasoning ("Known numbers end at 98. 8 d cubes here hold…").

**Scoring the estimates.** They're logged with the chance given. A visit settles one; a galaxy-map search
that finds nothing is recorded with **✗ not there** (`POST /api/unrecorded/absent`), and a later visit
overrides that. The dialog shows how many were there against the average chance the estimates gave, kept
apart from the proven tier's hit rate.

Rows rank by mass-code potential: neutron stars from **d**, black holes from **e**, Wolf-Rayets in **h**
only (community rules of thumb, labelled as such), then nearest first. A plotted hop ranks by its real class.

**The journal settles each one.** Everything listed is logged to `userdata/unrecorded_ledger.json`. When you
arrive, the main star's `WasDiscovered` records it as *first discovery* or *already discovered, never
uploaded*, and the dialog shows the hit rate per region. A visit with no arrival scan stays open.

Near the bubble the list is normally empty: the databases know everything there.

## Routes
A **nav-log flight computer** with two modes, sharing one HUD treatment (stat tiles, an amber route
spine, per-stop state chips):

- **Saved routes** — renders **Spansh plotter exports** from the library's `routes/` (exobiology,
  road-to-riches, etc.) as an ordered, journal-cross-referenced waypoint list. Pure local file reads.
- **Fleet-carrier routes** — the [fleet-carrier plotter's](https://spansh.co.uk/fleet-carrier) export
  imports through the same **Import** button and lands in the same list. Its shape differs (stops live
  in `result.jumps`, and `parameters` names the endpoints only by id64), so `routes.py` flattens it into
  the same waypoint list — meaning a carrier plot gets the identical journal cross-reference, chips,
  map and live refresh as any other route. What changes is what's worth showing: no body values or FSD
  range, so the tiles read **stops · total ly · tritium burnt · tritium to load · % flown**, each stop
  shows its leg and running fuel (`499 ly · −97 t · tank 1,000 t · reserve 1,993 t`) plus distance-to-go,
  and chips mark the two things you'd stop *for* — `⛽ load N t` and `🧊 mine` / *pristine*. Filters swap
  to *Load tritium / Minable / Pristine*. This **tracks** the carrier's stops; it doesn't re-plot them —
  all fuel maths is read from Spansh's own answer rather than recomputed into a second, disagreeing one.

  Two of Spansh's field names read backwards, and the UI deliberately doesn't repeat them.
  `tritium_in_market` is the tritium aboard **your own carrier's** market — its reserve, not stock a
  station is selling — and it's the number that actually drains: it falls by exactly the fuel used each
  jump while the tank is topped up from it, so the row shows it as **reserve**, and the one stop where it
  hits zero is chipped `reserve dry` (from there the tank itself drains with nothing behind it).
  `is_system_pristine` is about **mining**, not scenery: pristine reserves are a better yield on the same
  icy rings, so it only counts alongside one — the header reads `🧊 mine at 8 · ✦ 8 pristine`, and a
  pristine system with no icy ring is no tritium to you and isn't counted.

### Carrier tritium ledger ([carrier_fuel.py](../carrier_fuel.py))
Spansh's fuel columns are not measurements — they're computed from whatever its form was told, and a plot
made with *calculate starting fuel* assumes an **empty carrier**, so it demands you load the entire trip's
tritium even when it's already aboard. The distances and per-leg burn are real; the fuel state is an
assumption about a carrier Spansh never saw. This replaces it with yours.

**The tank is derived; the reserve can't be.** That asymmetry is the whole design:

- **Tank** — `CarrierStats.FuelLevel` and `CarrierDepositFuel.Total` both state it outright, so the latest
  of the two is ground truth. No input, ever. (Measured on a live carrier: `FuelLevel 195` at 14:50:09,
  then a deposit reporting `Total: 1000` — the panel read 1,000 t with nothing typed.)
- **Reserve** — not derivable at all. `CarrierDepositFuel` draws from your **ship's** hold, so pairing it
  with the `toship` transfer that fed it double-counts every top-up; and fatally, when another commander
  sells into your carrier's buy order **your journal records nothing**. Reconstructing from zero over one
  real commander's full history landed ~20,000 t adrift. So you state it once and every journal movement
  after that timestamp is applied exactly.

**Mining is tracked with the distinction the game makes.** `MiningRefined` puts tritium in your *ship's
hold*, not aboard the carrier — it becomes reserve only on `CargoTransfer … tocarrier`. So the panel shows
ship hold separately, and "Since your baseline" reads `mined 391 t · loaded aboard 391 t`. Crediting the
refine would hand you fuel still sitting in your cargo rack.

**What it changes on a carrier route.** With a known reserve the stops re-project from what you're really
holding, anchored at the system you're **parked in** — nine stops into a 35-stop plot, the fuel question is
about the 26 ahead, not the tritium already burnt. Tiles switch to *stops left · ly left · t aboard · t
needed (spare / short)*, each row's tank and reserve become yours instead of Spansh's, the `reserve dry`
marker moves to where it'll really happen, and Spansh's `⛽ load N t` chip disappears — superseded by a
`⚠ out of tritium` flag on the stop you'd actually be stranded at, if any. Spansh's own numbers stay in
the payload (`tritium_onboard`, `fuel_in_tank`) so the plot's answer remains inspectable. With no baseline
set there is **no projection at all** rather than a guessed one, and the reserve reads as unknown, never a
confident 0.
- **Corridor** — the built-in planner: enter a destination from your trail and it plots a
  point-to-point route **through your own systems only** (`/api/corridor`), reconstructing a corridor
  you actually flew. Each stop shows `visited`, `uncharted`/`known`, `captured`/`re-fly`, and Canonn POI
  chips; tiles split the claim list into captured (couch-sync) vs re-fly. Filter by *All / To claim /
  Needs re-flying / Captured / POI*.
- **Claim nearby** — a local claim-sweep (`/api/claim-nearby`): pick a centre (or leave blank for your
  current system) and radius, and it lists **every** one of your systems in that bubble, nearest-first —
  not just what's on a through-route. Built for when you're parked out in the black and want every
  lost-id around you to honk. Same chips and captured/re-fly filters as the corridor.
- **Boxel** — sweep a procedural cube (`/api/boxel`). Give it a system (or leave blank for where you're
  parked) and it enumerates the boxel's **entire roster offline from the id64** and names every sibling,
  no network and no in-game name-guessing.

**All three list modes live-refresh as you fly.** On every journal change the active view re-runs itself
(`refreshRoutesLive`) — a saved route re-reads its file; the corridor and claim-nearby sweeps re-fetch
their endpoint using the parameters the *last result echoed back* (never whatever is half-typed in the
box), so claim/visited status advances and a newly-honked system slots in without a page reload or a
network call to EDSM/Spansh. It stays a no-op until you've actually loaded a route / plotted a corridor /
run a sweep, and a "current system" claim-sweep stays anchored to the system it resolved, not your ship.

### Boxel sweeps
A boxel is Elite's procedural cube (10–1280 ly by mass code). Its systems share a name stem and differ
only by the trailing sequence number — `Col 359 Sector CH-L d8-0`, `d8-1`, `d8-2` … — which is exactly
the high bits of the id64, so the roster is pure arithmetic (`id64.sibling_id64`) plus offline naming.

**The inference that makes it useful:** Elite numbers a boxel's systems **contiguously from 0**, so the
highest sequence number known to exist *proves every lower one exists*. Having visited
`Col 359 Sector CH-L d8-38` proves `d8-0 … d8-37` are all real — 38 systems you can fly to today.
Subtract the ones you've been to and what's left is **unvisited**: provably real, and you've never
been there.

> **"Unvisited" is not "undiscovered".** The community dump we check against (`data/id64_names.json`)
> is *your own visited ids* cross-referenced against Spansh — it contains nothing you haven't visited.
> So for a system you've never been to, "absent from the dump" is true by construction and says nothing
> about whether anyone else has recorded it. Only an EDSM/Spansh lookup can answer that; the tool will
> not pretend otherwise. The `uncharted` chip on a system **you have visited** is a different and valid
> claim — there, absence from the dump really does mean Spansh lacks it.

**Tiles:** proven roster / unvisited / yours (+ still to claim) / known. **Rows** carry the sequence
number, the offline-generated name, the usual chips, and an `unvisited` or `beyond?` flag. **Filters:**
*Unvisited only (the targets) / Whole roster / Proven to exist / Visited by you / Beyond proven*.
**⧉ Copy next stop** copies the first unvisited target straight to the clipboard for the galaxy map.

Rows past the proven roster are marked **`beyond?`** and are honest guesses — a boxel's real population is
Stellar Forge's business, so those may simply not exist. Verify in-game. Everything at or below the proven
high-water mark is solid.

#### Minimap
Two panes, two honest scales.

- **Locator** — top-down (X/Z, core up), auto-fitted to Sol, the cube, and you. Range rings from Sol, a
  corner compass pointing at Sag A*, and a galaxy-scale inset. The cube is drawn as a square **at true
  scale**.
- **Neighbouring cubes** — the 3×3 slice of adjacent cubes at the chosen Y layer (`+Y / · / −Y`), each
  scored `unvisited of N proven`. **Click any cube to sweep it** — including cubes you've never visited, which
  works because the grid addresses them by id64 rather than by name. That's the "which cube next" loop:
  scan the neighbours, click the one with the most unvisited systems, copy the first target, fly.

What the minimap deliberately does **not** do is plot the individual siblings inside a cube. An id64 encodes
the *boxel*, not the star's position within it — every sibling decodes to the same centre, which is why they
all report the same distance. Scattering dots inside the square would be invented data.

Cubes with **no record at all** are drawn dashed and read `— no record — unscored`. With nothing recorded
there, no roster can be inferred. That is *not* a claim the cube is empty. Neighbours are **same mass code
only**: the neighbours of a `d` cube are the next `d` cubes over, since an overlapping `c` cube is a
different roster with a different name stem.

### Radius scan — "which cube next?"
`/api/boxel-scan`. Ranks every **scoreable** boxel around a centre by how many systems it provably
contains that you've never visited. Controls: centre (blank = where you're parked), radius
(100 ly → everywhere), **mass code**, and sort (most unvisited / nearest). Clicking a cube sweeps it in
Boxel mode.

**Mass code is a star-class filter, not just a size.** A boxel is sized to the rarity of its primary, so
the code tells you what you'll find. The ladder is confirmed against the commander's **own scans**, and
the picker shows that measured mix per code rather than quoting lore:

| code | cube | primary | measured (his sample) |
|---|---|---|---|
| `a` | 10 ly | brown dwarfs | Y 45%, T 32%, L 20% |
| `b` | 20 ly | red dwarfs | M 94% |
| `c` | 40 ly | K/G dwarfs — Sol-like | K 72%, G 14% |
| `d` | 80 ly | F/A + neutron | N 45%, F 20%, G 16% |
| `e` | 160 ly | B + neutron | N 45%, B 36% |
| `f` | 320 ly | B giants | B 100% |
| `g` | 640 ly | O stars | O 100% |
| `h` | 1280 ly | black holes / most massive | H 100% |

So *"find me black holes"* is **scan `h` cubes**. The percentages are a **sample of his flying**, not a
claim about the galaxy — someone who plots neutron routes over-counts `N` at `d`/`e`. `n` is shown per
code so a 1-system sample reads as one.

**Only cubes with at least one record can be scored** — a record proves a roster, and nothing proves
nothing. A cube with no record is *absent from the results*, which is **not** the same as empty. And the
same caveat as above applies to every count here: **unvisited ≠ undiscovered**.

## Boxel 3D

A dedicated tab that renders one procedural cube as a **rotating 3D wireframe** in **Canvas-2D** — a
hand-rolled orbit renderer (yaw/pitch, depth-sorted painter's draw, nearest-point picking) turning
around the cube's centre. **No WebGL, no Three.js, no bundler** — deliberately, because
**Brave's Shields block WebGL** (the same reason the Galaxy Map is Canvas-2D). It's fed by
`/api/boxel-survey`, which reshapes the same offline `boxel.explore` roster the 2D Boxel mode uses, then
folds in two extra local layers: **GEC points of interest** (from `catalog.db` scenic sites, coloured per
category) and **per-system biology** (genus/species from your scans, shown as a distribution bar chart).

- **Follows your current system** as you fly — the tab re-surveys the cube you're parked in on every SSE
  journal change, **cache-only, with zero network calls** (same contract as Sweep/Routes live refresh).
  Untick *follow current*, or type a system name / raw id64 and hit **Survey** to pin a target, including a
  cube you've never visited.
- **Four honest status buckets:** **SCANNED / VISITED·PARTIAL** (you) · **KNOWN·NOT YOU** (the community
  has it — EDSM or the local catalogue — you haven't) · **VIRGIN·NOBODY** (proven to exist by contiguous
  numbering, and *neither you nor EDSM* has it) · **UNVISITED·COMM?** (proven to exist, you've never been,
  but EDSM wasn't checked so community status is unknown). The distinction that matters for Raxxla-hunting —
  *is this truly untouched, or just untouched by me?* — needs community data, so **virgin** is only ever
  asserted after an EDSM check actually comes back empty. Notable finds render larger in gold; GEC POIs
  layer on top with a per-category facet you can toggle.
- **EDSM is opt-in, on explicit action only.** Hitting **Survey**, **↻ EDSM**, or searching a name checks
  the boxel's serials against EDSM (`edsm=1`; cached in `cache/edsm/`, throttled) — this is what separates
  *known* from *virgin*, establishes the roster for a never-visited cube, and places community-known systems
  at their **real EDSM coordinates** instead of scatter. The passive tab-open and the live SSE refresh never
  fetch — they read the EDSM cache only, so a journal write still triggers no network call.
- **Searching a catalogue name** (e.g. `HIP 9221`) resolves it via EDSM **coordinates** (its EDSM *id64* is
  unreliable for hand-named systems) to the **mass-code cube that contains it** — pick the cube size (a–h)
  from the selector; a note explains that it's a catalogue system shown inside its enclosing procedural cube.
- **NEARBY BOXEL SIZES** lists all eight mass codes a–h with cube size (10–1280 ly), primary-star type, and
  how many such cubes near here you have a record of / haven't visited. **Click any mass code** to jump to
  and survey the **nearest cube of that mass to your current system** (preferring one that still has
  unvisited systems) — the fast "take me to a red-dwarf / black-hole / Sol-like boxel and let me go
  discover" loop. Reuses `/api/boxel-scan` (mass filter + distance sort).
- **Positions:** community-known systems sit at their real EDSM coordinates; everything else is
  deterministic scatter (an id64 encodes the *boxel*, not a star's spot inside it), and the detail panel
  says which. Click any point to select it — the name carries the app's **⧉ copy** button and opens the
  System Info modal, same as every other tab.

*Why this shape?* The 3D viewer began as a Claude.ai artifact that cross-referenced EDSM and GEC live on
every render. Raxxla Hunter already holds GEC locally (`catalog.db`) and its live refresh is strictly
cache-only — a journal write must never trigger a call. So the port drops the artifact's `GECClient`
entirely and gates its `EDSMClient` behind an explicit action, reusing the app's own cached `edsm_get`
rather than a second cache.

### Saved-route details
**Tiles:** stops, total jumps, est. credits on route, and legs-flown %. Header carries
source → destination, round-trip marker, and the same notable-body summary as the sweep.

**Per-waypoint:** ordering number, status chip (cross-referenced against your journals), landmark
**biology species** (`2× Stratum Tectonicas`), `bio N/M`, notable-body chips, `1st disc`, per-stop
jump count, and per-stop estimated value.

- **Show** filter — All / Untouched only / by notable body.
- **⧉ Copy next stop** — copies the next *untouched* waypoint's name for the galaxy map, so you can
  fly the route without hunting for your place.
- **Plot on map** — draws the route as a polyline over the galactic plane (untouched stops orange,
  flown ones dim cyan, start starred); click any node to open its system.
- **⦿ You are here** highlight + jump button, same as the sweep.

**Live refresh:** because it's a local read, the per-leg badges and progress advance **live as you
scan the route** — no network involved.

## Carrier
Your fleet carrier as a ship, not a shop: identity, where it's parked, what it's holding, and everywhere
it's been. **Deliberately no market or commodity-price tracking** — the trade side of a carrier is a
separate job, and folding it in here would bury the two things this page is for.

**Tritium** reuses the ledger described under [Carrier tritium ledger](#carrier-tritium-ledger-carrier_fuelpy):
tank with a fill bar (derived, always right), reserve (yours to state), and the total aboard. The reserve
baseline is settable **from the page** — previously it could only be set through the API — and with none
set it reads *reserve not stated*, never a confident 0.

**Both long tables fold by month**, the same way the Operations, Wings and Trading cards do: the last 30
days stay as rows, older months collapse to one clickable line. A hop-log month reads hops, total ly and how
many were off-board; a finance month reads its window count, summed net and (with upkeep set) how many
windows were flagged. Neither table scrolls inside itself any more; the page is the only scroller.

### Finances ([carrier_finance.py](../carrier_finance.py))
**The journal reports a balance, not a cashflow**, and that limit shapes the whole panel. `CarrierStats`
writes a *snapshot* only when you open the carrier panel; upkeep is charged weekly with **no journal event
of any kind**; and when another commander trades at your carrier your journal records nothing — the same
blind spot that makes the tritium reserve underivable. Over one real four-month history, exactly **one**
money event (`CarrierBankTransfer`) was individually attributable, and `CarrierCrewServices` never appeared
at all.

So a labelled transaction ledger is not possible, and the panel doesn't pretend otherwise. Each row is an
**observation window** between two snapshots, carrying `net` and `unexplained` (facts), the logged events
inside it (labelled), and a residual *band*.

**Upkeep is a range, not a figure.** It's charged as a weekly lump whose phase is unknown, so a window of
W weeks holds either floor(W) or floor(W)+1 charges. Prorating would invent precision the journal can't
support — one real 0.39-week window absorbed 51.8M, which no per-week proration produces.

**`beyond_upkeep`** flags a window where money is missing *even after* assuming the most charges the
calendar allows. That's the signature of the double-charging that shipped with Frontier's Operations
update, and it shouldn't hide inside a wide band. On one real history it caught 9 of 73 windows.

**Hull maintenance is priced; the rest of the activity cost isn't.** The in-game finance panel states the
jump rate outright — 2,200,000 CR over 22 jumps — so `HULL_MAINTENANCE_PER_JUMP` is **100,000**, applied
against each window's carrier-jump count and taken out of the residual rather than left to muddy it. Other
activity costs have no stated rate, so the jump count also just marks which windows were *busy* — the
difference between an expensive window and a suspicious one.

Weekly upkeep is itself composite and **not constant**: the panel breaks it into core costs (5,000,000,
fixed), accrued costs, projected costs and hull maintenance, the middle two moving with how much you
actually use the carrier. That's why a single stated rate is a baseline rather than a law, and why one real
history needed 30,081,621 where an earlier stretch fitted 27,950,000.

Pricing hull maintenance and using the real rate took one real history from **9 flagged windows to 1** —
the remaining one being the 7/14 double charge, which is exactly the outcome you want from a model: the
ordinary spending explains itself and the genuine anomaly stays lit.

### At your carrier
The panel that answers "I sell a fortune aboard — why is the carrier balance flat?" **Selling data pays
you, not the carrier.** The Finance block prices tariffs for shipyard, rearm, refuel, repair and pioneer
supplies only — there is no cut on Universal Cartographics or Vista Genomics — so on one real history
4.1 billion CR of biology, exploration and ship sales moved the commander's personal balance and left the
carrier's untouched. Only service spend feeds the carrier, through its tariff.

Most of these events (`MultiSellExplorationData`, `RefuelAll`, `RepairAll`, `BuyAmmo`) carry **no
`MarketID` at all**, so "at your carrier" is resolved from docking state — the last `Docked` before the
event, cleared by `Undocked`/`FSDJump`. `SellOrganicData` and `ShipyardSell` do carry one and use it
directly.

`held_in_services` is `CarrierBalance - AvailableBalance`: money sitting in the carrier's own tills, which
the game splits across Commodity Trading / Concourse Bar / Secure Warehouse. The journal gives only the
total, and that much is exact.

**The rate is a baseline, and it's inferred as a suggestion.** A cost table keyed on the activated `Crew`
list was tried and rejected — published per-service figures reproduced a plausible total, but one real
carrier's cleanest debit was 28,850,000 against a table-derived 27,950,000, a 900,000 gap no combination of
its services closed (the rate had changed mid-history when a service was added). Instead
`suggest_upkeep()` infers the rate from windows with no logged activity: every quiet window proposes a
rate, and the one that best explains *all* of them wins. On real data that landed on **27,950,019** —
within 19 credits of the game's own figure, driven by a 4.61-week quiet window that came to 4 × the rate to
within 76 credits. It's offered in the input box, never applied on its own; `upkeep_known` stays false until
you set it, and with none set there's no runway figure and no residual band rather than a guessed one.

### Hop log ([carrier_log.py](../carrier_log.py))
Built from **position reports, not jump events**, and that distinction is the whole point:

- `CarrierJump` fires only when you're **docked aboard** as it jumps. A log built from it alone silently
  loses every hop you sat out — on one real commander's history, 62 of 224.
- `CarrierLocation` is a bare position report emitted regardless of where you are. It's the only reason
  off-board hops are visible at all.
- `CarrierJumpRequest` is an *intent*, not an arrival: it can be cancelled (`CarrierJumpCancelled`) or
  simply lapse, so a request never creates a hop. It only annotates the arrival that it named, and
  cancellations are reported separately.

So every change of system is one hop. Consecutive reports of the same system collapse; a genuine
there-and-back doesn't, because it has a different system between.

**When a hop happened vs when you heard about it.** `CarrierLocation` fires when the game feels like it —
typically when you next open the carrier panel — so its timestamp can trail the real arrival by hours. Real
case: the carrier reached Blaa Phoe XW-F b27-15 at **07:03**, and the report confirming it didn't land until
**17:40**. The jump request carries a `DepartureTime`, which is when the carrier actually goes, so arrivals
are dated by the request that named that system. This agrees with EDDiscovery to the second. A request only
counts if it was never cancelled and had already departed by the time the arrival was reported, so a
cancelled plot can neither date nor invent a hop; arrivals with no matching request are marked `·seen` and
show the report time instead.

**Coordinates and the ≈ marker**, in descending order of trust:

1. `CarrierJump`'s `StarPos` — you were aboard, so the game stated it.
2. **The system's exact position from your own travels.** You very often fly the same systems the carrier
   does, and your `FSDJump` there states the position exactly — which is why most *off-board* hops still
   come out exact. This lifted one real log from 21 exact distances to 203 of 224.
3. An offline id64 decode, which resolves to the **boxel origin** rather than the system. Measured against
   real journal positions that runs **8–45 ly out** — enough to push a legitimate 499 ly hop over a
   carrier's 500 ly maximum, which is exactly how the discrepancy was first spotted.

`distance_exact` is true only when **both** ends are exact; one decoded endpoint is enough to skew the
result, so a hop with exact coordinates of its own still can't claim an exact distance. A hop whose
coordinates can't be resolved at all reports `null`, never `0`, so the total never quietly understates.

**Own-carrier filtering happens after parsing, not during**, and it is stricter than it looks. Position
events are emitted for every carrier you can see, notably your squadron's; `CarrierID` identifies yours,
but `CarrierStats` can appear *later* in the journal than the first position report, so filtering at parse
time would drop the early history. Records are collected unfiltered and `carrier_log.build` applies the
owned ID across the whole history.

The trap is `CarrierJump`: it fires whenever you're docked aboard **any** carrier as it jumps — including a
squadmate's — and identifies it by `MarketID`/`StationName` rather than `CarrierID`. Some of those events
carry **no identity fields at all**. Treating an unidentifiable record as yours put a **36,000 ly hop** in a
real log and then skewed the next genuine hop's distance too, since that was measured from it — together
inflating the lifetime total by 72,000 ly. So once `CarrierStats` has named the owned carrier, an
unattributable record is *not* yours: a positive test was available and it failed. The permissive fallback
survives only when the owned ID is unknown, which is the case it exists for.

**Live refresh:** journal + your own baseline only, so refreshing is free and picks up hops made while you
were off flying something else.

## Anomalies — Hand-placed names
A second mode on the Anomalies tab: a **naming-anomaly scan** ([naming.py](../naming.py)). Every Elite
system has a procedural name from its boxel position; FDev overlays curated names on notable ones. A
name matching **neither** the procedural form **nor** a real catalogue designation is **hand-placed** —
a human deliberately named it (Delphi's engine name is `Synuefe IU-M d8-N`). Each row shows the system,
its exposed **procedural underlay**, distance, and visited/uncharted chips; filter Deep / Unvisited /
All. Famous landmarks (Beagle Point, Sagittarius A*, Colonia) are the controls; the deep, obscure,
uncharted hand-placed names are the Raxxla-relevant breadcrumbs. *(Corpus is currently your systems +
the catalogues; full power would need the Spansh galaxy dump.)*

## Non-human, and Known sites on the POI tab
**Non-human** is your own traces only: every Thargoid/Guardian trace in your log history, dropped-into
USS, collected alien materials, landed surface sites (body + lat/long), and body signals.

**Known sites** moved to the **POI** tab as its second view, **Non-human by system** (next to *Every
site*), so every community catalogue lives in one place. A saved Known-sites view on the old tab opens
POI on that view once. It's the Canonn catalogue **grouped by system**. A system is what you fly
to, so that's the row: 2,454 structures collapse to 554 systems, each listing what's there
("Guardian Ruins ×3", "Coral Root ×2 · Coral Tree ×2 · …"). Ungrouped, a Guardian system holding three
ruins appeared three times and read as duplication — it isn't, and the counts preserve it.

Distances follow the header's **Sol / you** toggle, and sorting includes *Closest*, *Unvisited first*
and *Most structures*.

### Placing the Guardian sites
Canonn's Guardian export ships **no id64 and no coordinates**, so 332 of its 335 sites read
"loc unknown" — unsortable and unroutable until you'd already been there, which is backwards for a
list of places to go.

Those systems are procedurally named, and a procedural name encodes its own cube. `procgen.position_for_name()`
reverses it offline via the vendored EDTS `pgnames`, placing **328 of the 332**. Unplaced went 332 → 4.

Boxel-centre, so those positions carry the same ~20 ly uncertainty as an id64 decode and render with a
leading **≈**. Catalogue names (`2MASS J10444160-5947046`, `HIP 39768`) encode no position and stay
unplaced rather than being guessed — a wrong coordinate is worse than none, since it would sort into
the "nearest" list and send you somewhere empty.

## Biology (merged)
The former **Biology** and **Bio Log** tabs are now one. Your full exobiology catalogue — every body with recorded biology, per-genus Log/Sample/Analyse progress and species — with an **Incomplete only** toggle and a **Most unfinished** sort to surface what you've left on the table (credits + codex still to claim).

### Galactic regions — the unit Elite actually uses
Elite logs exobiology **per galactic region**. Logging a species you already have, in a region you
don't, fires a fresh `CodexEntry` with `IsNewEntry` — which is why the in-game Codex is organised that
way, and why a galaxy-wide species count is the wrong unit for planning a trip. "I have 63 species"
doesn't tell you what's missing *where you are*.

Group by **Regions** (or use the **Region** filter on any view) for:

- **What you've logged in each region** — species and genera, with bodies, systems, and unclaimed value
- **Logged elsewhere, not here** — the actionable gap, and the honest one
- **Per species: which regions it's turned up in**, and how many bodies in each

**On "what's remaining".** Your own journals cannot tell you whether a species you've never logged
even *occurs* in this region. So the tab's own answer stays honest: "you've logged this in another
region but have no record of it here" — proof the species exists, proof you haven't got it on this
side of the galaxy. A to-do list, not a guarantee each one occurs here.

**Then ask Canonn.** Every one of those gap chips is a button. Clicking it looks the species up in
[Canonn's codex dumps](../canonn_codex.py) — the recorded location of *every* find any commander has
reported — buckets them by region, and answers the real question: **how many have been found in this
region, and which are nearest to you.** "Nobody has reported it in this region" is itself a useful
answer: it may simply not occur here.

This is the only lookup on the Biology tab that leaves your machine, and it happens **only on that
click** (`fetch=1`). One species at a time, cached forever — never a bulk pull.

### Where a region comes from
Journals only *name* a region when a codex entry fires — in a real save that's 128 systems, about 58%
of the ones with biology. The rest come from the **galactic region map**
([vendor/regionmap](../vendor/regionmap), klightspeed's MIT-licensed `EliteDangerousRegionMap`): a
93x30 polar grid at ~49.35 ly spacing, run-length encoded, whose boundaries were mapped by observing
the region name Elite displays when jumping. Pure arithmetic over a lookup table — no network.

Resolution order:

1. **The game said so** — a `CodexEntry` carries the region Elite itself assigned.
2. **The map, by boxel** — `findRegionForBoxel(id64)`.
3. **The map, by exact position** — only when there's no id64 to decode.

**Step 2 before step 3 is load-bearing.** Elite assigns a codex entry's region from the system's
*boxel* coordinates, not its exact position. Against the 128 systems the game itself labelled:

| Method | Agreement with the game |
|---|---|
| **By boxel id64** | **128/128 — 100%** |
| By exact coordinates | 127/128 — 99.2% |

The single disagreement is real and worth knowing: **Byua Auwsy EL-P e5-31** sits at coordinates
inside *The Veils*, but Elite files its codex entries under *Formorian Frontier* — the boxel/coordinate
discrepancy the upstream README documents. Matching the game beats being geometrically right here,
because the game is what decides whether your codex entry counts. Re-run the check with
`python3 regions.py`.

Coverage is **100%** of a real save (3,468/3,468 systems), so region grouping isn't limited to places
you happen to have codex entries. Rows show where a region came from — **game-named** when Elite said
it, **from map** otherwise. That's provenance, not a confidence caveat: the map agreed with the game
on every system the game named.

> This replaced a 3-nearest-neighbour vote over GEC scenic sites that scored 99.2% and only worked
> near systems you'd already labelled. The map is exact, covers everything, and doesn't get better or
> worse depending on how much codex you have.

## Canonn / GEC catalog
The community's **known-locations map** — 4,146 sites across 1,929 systems (Guardian ruins, Thargoid
structures, tourist beacons, Canonn listening posts, GEC scenic sites), ingested into
`catalog.db`. Unlike signal classification (which only knows a POI once *you've* been there),
this tells you what's there before you go. Surfaces as **badges on the galaxy map** (`poi_kinds`),
coloured **dots on the Boxel Survey** (`GEC_COLORS`, keyed off the GEC's own `category` field), a
full **catalogued-POI list in System Info and the system popup** (`canonn_sites`, with that same
`category`), and — for five of those GEC categories (Nebulae, Notable Stellar Phenomena, Mystery and
Xenology, Historical, Memorials) — their own **Deep Sky** tab in the Canon Codex. Matched by name +
id64, **pure-local — no per-jump network calls**.

## Route planner
Turns any set of our systems into a **flyable itinerary** (`/api/plan-route`). Choose a start (Sol /
current / any system), a source (**Canonn/GEC POIs** or **top candidates**), and optional filters —
unvisited-only, a bubble around a focal system (`near`+`radius`), or specific POI kinds — and a greedy
nearest-neighbour tour orders the waypoints with leg + cumulative distance and an estimated jump
count. POI-system coordinates resolve from your known systems or an **offline id64 decode**, so the
~1,000 catalogued systems you've never visited are still routable. Distinct from **Routes** above,
which renders external Spansh exports.

## System Info
Full breakdown of one target system. **Journal-first and instant** — no API calls until
you ask. Search or **⦿ Here** to select. Every section **refreshes live** as you scan/map/sample.

**Signals in system** gets the full page width at the bottom of the page, below the bodies. **Anomalies & non-human** is split out and pinned to the top of the page either way.

**Grouped boxes (horizontal).**
- **System** — distance, FSS %, and the body census **split by kind**: *Stars* · *Planets* (terrestrial /
  gas giant) · *Belts*. "Body" covers four different things in the journal and only planets carry a claim
  you can act on — a star arrives free with the honk, and a belt cluster can be neither scanned nor
  probed. Then physical extremes, each scoped to the bodies it can actually mean something for.
  **Highest gravity** is measured over **landable** bodies — the only gravity that can flatten you —
  with the system's true maximum shown beside it when that one is out of reach. Thailooe YP-X e1-17
  used to flag `high-g!` at **6.98 g on a Sudarsky class IV gas giant**; excluding giants alone would
  not have fixed it either, since the highest terrestrial there is 3.90 g and is *also* unlandable.
  The landable number is **1.41 g**. (The rules disagree in 151 and 323 systems respectively.)
  **Largest / smallest** are **terrestrial-only** — a gas giant wins on radius every time, which made
  the row as useless as when it was naming the primary star.
- **Biology** — an EDCoPilot-style quick guide: each body's genera with Log/Sample/Analyse status
  (○ / ◐ / ✓) and a rough total value estimate. With no genus there is no value, so a body whose
  signals came from the FSS alone reads *genera unknown until probed* rather than a made-up number.
- **Value** — two numbers, because they differ by an order of magnitude: **full scan + map** (what the
  system pays once you have flown the probes in) and **⬡ +N.NNM unprobed — first-map open** (the part
  of that nobody has claimed). Plus **★ your first-discovery value still unsold** (bodies where you'd
  be the first to sell) and the top bodies, priced and ordered by their *probed* value — a probe target
  list. Uses exact EDSM/Spansh values when pulled, else per-class estimates (`*`).
- **System map** — the orrery minimap (below).

Then a cleaner, digestible **body list**.

**Orrery minimap (free):** a top-down **system map** beside the summary. It respects the real orbital
**hierarchy** from the journal `Parents` chain — planets ring the star by arrival distance (log-scaled),
and **moons orbit their parent planet** in their own small orbits — with each body coloured by type
(star / ELW / water / ammonia / gas giant / icy / rocky) and **ringed bodies** / **✿ biology** flagged.
**Drag to rotate & tilt, scroll to zoom, ⟳ to reset** (the view persists across live refreshes). Pure
SVG — no WebGL — and hover any body for its name / class / distance / bio.

> **First-discovery is locked to the first scan on record.** `WasDiscovered` reports whether a body's
> data has been sold to Universal Cartographics — and it flips to `true` once *anyone* sells it,
> including you. So re-scanning a system you personally discovered and sold would otherwise report
> "already discovered" and erase your own credit. Both the system-level verdict
> ([parser.py](../parser.py), main-star scan) and the per-body flags keep only the **earliest** value
> ever seen and ignore later scans. This matters during re-fly recovery of systems whose journals were
> lost: flying back to re-scan bodies is safe and cannot downgrade a `first_discovery: True`. It also
> means a system first seen *after* its journals were lost may read `False` — the app only knows what
> the earliest surviving journal saw.

> **Somebody else's system is not a picked-over system.** Three credits, three separate owners: first
> **discovery** (the honk and arrival-star scan), first **mapped** (the probes, awarded *per body*), and
> first **footfall / logged** biology. A commander who drops in, honks, FSS's from the entry point and
> jumps out takes the first and leaves the other two untouched — so a header chip reads
> **⬡ N unprobed by anyone** whenever the system is someone else's discovery but `was_mapped` is still
> `false` (and you haven't mapped it either). Real case: *Thailooe YP-X e1-17*, 41 bodies, all someone
> else's, not one ever probed — **0.42M as it stands, 4.15M once probed**, and the whole 3.73M gap is
> unclaimed first-mapped bonus. Biology follows the same logic: **genera are only revealed by a DSS
> scan**, so if nobody has probed a body, nobody has seen what grows there and the ×5 first-logged
> bonus is almost certainly still open — flagged **★ first-log likely · unprobed**. It is *likely*, not
> proven: you can land on an unmapped body and find a plant by eye. Logic lives in `systemClaims()`
> ([static/app.js](../static/app.js)), pinned by [tests/test_system_claims.js](../tests/test_system_claims.js).

**System summary (free):** a stat grid pulled straight from your journal — distance from Sol, visit
count + first/last seen, FSS state, **first-discovery** verdict, scanned/total body count, system-level
**biology** roll-up (`analysed/total` genera), star types, neutron / black-hole / Earth-like / Ammonia
tallies, a **Ring hotspots** row (mineral hotspots recorded in the system's ring/body signal
breakdowns — Painite, Alexandrite, …), and a **Non-human / phenomena** row flagging recorded Thargoid /
Guardian / notable-stellar-phenomena presence. Once online data is pulled, a Spansh line adds
recorded-body coverage and estimated full scan+map credits.

**Signals in system (free):** everything recorded here besides the bodies, in collapsible full-width
groups. Each group shows a count and when anything in it was last seen; each entry shows its own
**last-seen date** and `×N` for how many separate times it was logged.

- **Anomalies & non-human** (pinned) — Thargoid / Guardian / anomaly signals, USS you dropped into,
  alien materials (quantities summed), bodies with a Thargoid or Guardian surface signature, and
  non-human ground sites you've landed at
- **Stations & installations** — stations, outposts, installations, megaships
- **Construction sites** — colonisation depots, orbital or planetary. The game logs them as
  Installations; an old last-seen date usually means the port was finished
- **Conflict zones & resource sites**, latest first
- **Carriers** — **yours** first (orange), then those of commanders you **track** (green, ★), then
  anyone else whose carrier you've linked in Contacts and your squadron's (cyan), then the rest by date. A linked
  carrier says whose it is, tracked or not. Starts closed unless one of these is there
- **Surface sites** — wreckage and crash sites you've *landed at*, one entry per body and kind of site.
  Click one for each spot's exact lat/long (from the `Touchdown`/`Liftoff` `NearestDestination`)
- **Landmarks & phenomena** — **⚑ beacons**, **📡 listening posts**, **🛸 generation ships**, **✦ notable
  stellar phenomena**, **✵ wreckage / crash sites**, merged with the Canonn/GEC community catalogue so a
  site you've seen and the catalogue knows is one entry. Catalogue links open in a new tab (🌌)
- **Codex** — grouped by name and category, since twelve obelisks at one site is one codex entry
- **Signal sources** — emissions and other USS, plus the unresolved count. Starts closed

A group longer than 12 entries starts closed. Groups you open or close stay that way through live
refreshes, until the page is reloaded.

> This whole block, plus the three-way **channels row** (💰 exploration value / ✦ notable rarity / ◈
> Raxxla anomaly, from `system_channels.scan`), is shared code (`sysPoiHtml`, `sysChannelsBox`)
> between the System Info tab and the click-through system popup — a system's Notable findings (a
> carbon star, a metal-polluted white dwarf, …) and its catalogued POIs now show in **both** places,
> not just the dedicated tab.

> Landmark matching keys off the signal *name* but is skipped for fleet carriers and stations, so a
> player carrier called "…Beacon" or "GUARDIAN OF…" stays classified as bubble traffic, not a landmark.

> **Non-human USS caveat:** a "Nonhuman Signature" you see in the in-game nav panel is a live
> in-supercruise contact — Elite writes *nothing* to the journal until you **drop into it** (`USSDrop`
> → non-human contact) or FSS-resolve the body it sits on. Until then the app has no record to show.
> Surface Thargoid/Guardian signals, by contrast, are journaled via `FSSBodySignals`/`SAASignalsFound`
> and appear under *Non-human body signatures* as soon as you honk/scan the body.

**Bodies (free):** every body you scanned, tagged **★ 1st disc** / scanned, **★ 1st mapped** / mapped,
**👣 footfall**, **landable**. Each row carries a **physical line** (atmosphere · volcanism · gravity in
_g_ · surface temperature in _K_), **✿ bio** / **⛰ geo** signal counts, a **◍ rings / belts** chip
listing ring classes (e.g. _Metal Rich ×2_) plus the body's **reserve level** when known (e.g.
_Metal Rich — Pristine_, from the journal's `Scan.ReserveLevel`, only ever present on ringed bodies),
a **⛏ mining locations** chip (the DSS-probed `Planetary Mining Location` count — the Rhino's hunting
grounds, split out of the generic surface-signal bag so it doesn't read like a Human/Thargoid
signature), and a **per-genus biology** strip showing analysis progress — **✓ analysed** (green),
**◐ logged/sampled but not analysed** (orange), or plain _detected_.

> **Mining location count is body-level only.** The journal tells you *how many* mining locations a
> DSS-probed body has (`SAASignalsFound`'s `$PlanetaryMiningLocation_Name;` count) and, later,
> *what you actually refined* there (`MiningRefined`) — but never which minerals sit at which numbered
> location. That per-location breakdown is HUD-only (visible when you highlight a POI in the nav
> panel in-game) and isn't written to the journal in any form, so it can't be pre-known from data —
> only the body-level location count, reserve level, and elemental `Materials%` can inform which
> bodies are worth working.

**Pull EDSM & Spansh (one cached call):** enriches each row with per-body **scan + mapping values**,
**bio / geo / other signals**, genera, **rings**, atmosphere/gravity/temperature, and **★ yours** EDSM
discovery credit. The two sources **merge by body name**, so your offline gaps are visible inline —
bodies you scanned that Spansh lacks render dimmed (journal-only).

> Footfall caveat: the journal logs a `Disembark`, so it can show you *set foot* on a body — but the
> game writes no "first footfall" flag, so *first* footfall is an inference (combine with ★ 1st disc).

**Planet view** ([body_globe.py](../body_globe.py), [globe.js](../static/globe.js)) shows each planet you've landed on or
saved a deposit on as a globe you can spin, with those spots pinned at their real coordinates. Click a pin, or its name in
the list, to fly down to the ground: a deposit shows its outline and rig spots to scale. Drag to turn it, use + and − to
zoom (or the wheel, once you've clicked the planet), and arrow keys work too. Planets with deposits come first.

- If Windows has animation effects off, the planet starts still and pins open without the flight. Press **Spin** to turn
  motion on; it's remembered until you press Stop.
- The surface is made up from the planet's type and name. The game never says what a planet looks like.
- A landing pin is where your ship stood, named after the nearest thing the journal gave, such as *Mining location 20*.
  If you sampled biology there, it's named after the species instead and shown in green. A sample has no position of its own,
  so it counts for the landing you made it from, up to when you took off again.
  Landings within 500 m of each other near the same thing share a pin.
- A planet scan only counts mining locations, so ones you haven't landed near can't be pinned.
- The panel is hidden when there's nothing to pin.

**Resource export** ([system_export.py](../system_export.py)) packs what you know of one system's mining for
someone else. **Save package** gives a .zip with a picture (system map plus ranked list), `places.csv` and
`data.json`. Every place carries how sure it is:
- **Proven**: you refined ore there.
- **Detected**: a ring probe or a deposit scan named the mineral.
- **Possible**: it has mining locations, or it's a ring nobody probed. The minerals are unknown.
- **Tried**: the Rhino was out and refined nothing.

Proven places, and the minerals within them, are ordered by the credits of ore that came out at average prices, the rest by the best-paying
mineral. On the picture, untried places have nothing to rank them by, so they go in name order, as the map does. A
coloured square by each name says how sure it is. A preview has no names, so it keeps numbers to refer to. Saved deposits are left out until you tick them, one by one. A ticked one is listed on the picture and in
`deposits.csv` with its coordinates, size and rig spots, and its outline picture goes in `deposits/` if it has one; an unticked one isn't mentioned at all, not even as a
count (the body's own label and tons still show). Your notes and verdict never go in. In a preview, ticked deposits are only counted.
**Also include** switches on extra sections, one by one and off to begin with. Each adds to the picture, the data file and
its own spreadsheet:
- **Biology**: each species, whether you sampled it, saw it or only probed it, and its base value.
- **Raw materials**: what you **found**, split into what the mining rigs brought up (and how much per 100 t of ore) and what
  you shot from rocks and crystals. The journal doesn't name the source, but a rig hands materials over one at a time as it
  refines and a rock gives three at once. Kept apart is what's only **suspected**: the planet scan's shares, minus anything
  already picked up from rocks there. The scan doesn't predict rig finds, which can include materials it doesn't list.
- **Body notes** ([body_notes.py](../body_notes.py)): what the journal never records, like crystalline structures or needle
  clusters. You write them in the same panel, one per body, for the client to read. They live in `userdata/body_notes.json`.

**Marked pictures** ([marked_pictures.py](../marked_pictures.py)) show where a ring's hotspots or a planet's signals are,
which the journal never says. In **Mark up a ring or planet picture**, pick an F10 shot from this system (in space or not),
choose a file or paste one, then click to add hotspots, mining locations, biology, geology or anything else, each with a
label. Drag a mark to move it. The app keeps its own copy in `userdata/marked_pictures/` with the marks separate, so you can
edit them later. Like deposits, pictures go in one by one, and an unticked one isn't mentioned to the client. Your HUD is in
the shot, so check it for anything private.

In a system with more than 30 bodies the map gives each moon one line, and once more than 12 places have nothing to tell them
apart but their numbers, they share lines at the end of the list. Nothing is left out.

A full package also holds the preview version, in `preview/`, so one file carries both. Another program can build its own
report from `data.json`: [export-format.md](export-format.md) describes every field.

A preview only names the sections the full version adds.

The **Preview** version is safe to send first: no system or body names, coordinates or map (a layout can be looked
up), and ranges for distance, gravity and location counts. Tons mined stay exact. Its fields are an allow-list, so a new field can't leak by accident.

## Galaxy Map
Everywhere you've been (journals + recovered `VisitedStarsCache`), flown like the map in the game
([galaxy.js](../static/galaxy.js)). It's **Canvas-2D, no WebGL**, so it works in Brave.
- **Moving:** you are always over one point on a flat plane, level with the galaxy. **Drag** slides along it and never
  changes your height. **Scroll** goes toward it, and the closer you are, the less a drag moves you. **Right-drag** turns and
  tilts around that point. **Shift-drag** goes up and down. Keys: WASD move, R F up and down, Q E turn, T G tilt, Z X zoom.
  You can't tilt underneath, where everything would be mirrored.
- **Picking a system** puts the plane at that system, centres it and zooms in. A card says what you know about it.
  Click empty space or press Esc to let go.
- **Fly to:** search for a system you've visited, a landmark or a region, or use You, Carrier, Sol, Core and Everything.
- **Close in,** a line from each system shows how far it sits above or below the plane, and names appear where they fit.
- **Regions:** the 42 galactic regions. The ones you've been to are lit, the one you're over is orange. The outlines are in
  `static/regions.json`, made from the region map by [build_region_borders.py](../scripts/build_region_borders.py).
- **Flights:** your jumps in order, old ones blue and faint, new ones orange. Carrier jumps are dashed. A leg is only drawn
  if the journal shows you flew it, so a gap in your journals stays a gap. The bar at the bottom replays them.
- **Work** ([map_places.py](../map_places.py)): pins for your open missions, your Lighthouse jobs, open jobs of your squad, squad pushes and survey requests, each with
  a picture of the kind of work. A green tick means a mission is ready to hand in. Your squad's faction is a violet ring, which
  fades and then breaks up as the news gets older than 2 and 7 days. The card says what's wanted. **Work** flies to all of it at once.
  Other open jobs are only a number with a link to the job board: a client shows the system once you're let in.
- **Places you haven't been** come with a name but no position. **Find on EDSM** looks them up, only when you press it, and keeps the answer.
- **Your ship and carrier** are marked on top. The carrier's hexagon grows round your ship when you're docked, which goes by
  system **name**: zoomed out, a few pixels is a thousand LY.
- **Colour by** discovery status, first discoveries, candidate score or Powerplay.
- **Powerplay** ([powerplay.py](../powerplay.py)) gives each power a color. Bigger is stronger, and a stronghold has a ring. A system
  nobody holds is a white dot, with a ring in the power's color once it is past 30% there, and a ring split between them
  when two or more are (contested). It all fades after 7 and 30 days, because it's what you saw on your last visit. The legend
  counts them, and picking a power there dims the rest. The card says who holds the system, or how far along each power is.
- **It opens where you are**, close in. **Everything** shows the whole galaxy.
- **Your view is kept** when the journals change or you visit another tab.
- The spiral arms and dust behind it all are an illustration. Systems, regions and flights are real.

## Leftovers
Systems **somebody else found and walked away from**. Elite pays three separate credits with three
separate owners — first **discovery** (the honk and arrival-star scan, per system), first **mapped**
(the DSS probes, **per body**), and first **footfall / logged** (the biology, per species per body) —
and a commander who drops in, honks, FSS's from the entry point and jumps out takes the first and
leaves the other two lying there. Every tool that collapses that into *"discovered: yes"* throws away
the part still worth flying to.

Nothing here touches the network, and it needs no community data: these are systems **you have already
flown to**, and your own scan recorded `WasMapped: false`, which is the game telling you nobody had
probed that body. Ranked by unclaimed value, the pile is real — a 3,536-system save holds **608
systems, 3,755 unprobed bodies, 60.4M Cr** of first-mapped bonus nobody has claimed.

- **The ledger per system** — `⬡ N.NNM Cr unclaimed` (the gap between what the system is worth as it
  stands and what it pays once probed), `N / M unprobed`, `✿ N unseen bio`.
- **Sort** by unclaimed value · distance from you · unseen biology · unprobed bodies · distance from Sol.
- **Filter** to within 100/1000 LY of where you are now, to systems carrying unseen biology, and
  (**on by default**) to systems you finished honking — an unprobed body in a half-surveyed system is
  your own unfinished business, not someone else's leftover, and the count is a floor anyway.
- **Your own discoveries are excluded.** Their unprobed bodies are worth exactly as much, but nobody
  walked away from them; mixing the two would bury the leftovers under your unfinished business.
- The list is **re-fetched on every journal update**, so it empties as you fly it.

> **The three claims, and what disqualifies each.** Measured, not assumed:
>
> | | test | why the obvious version is wrong |
> |---|---|---|
> | **first discovery** | `was_discovered False` · not `was_mapped` · not `charted_space` · not `scan_lost` | `was_discovered False` alone credited **359 bodies including Founders World**, and had the app announcing it discovered **Sol**. `is_charted_space` needs *both* its tells: the impossible pair (unmapped-by-nobody *and* mapped — **248 in the bubble, 0 of 1,672 in deep space**) cannot fire on a star and does not fire in Sol at all, where all 40 bodies read `disc=False mapped=False`; **population** catches those |
> | **counted at all** | has a `planet_class` | *"stars are not bodies"*. **Nyeakaa IU-M b8-0** read **"4 bodies · 4 mapped · 4 unsold"** for one M star and three belt clusters — nothing scanned, nothing probeable, nothing sellable. Stars come free with the honk (that *is* the system-level ★, counting it again per body double-counts it) and belts can never be claimed. Save-wide this moved first-discoveries from 1,481 to **837 planets + 197 stars**, the other ~450 being belt clusters |
> | **first mapped** | has `planet_class` · `was_mapped False` · not (`mapped` and not `map_lost`) | stars and belt clusters report `was_mapped False` forever, because nobody can map them — they padded the count with **1,282 stars and 1,779 belt clusters out of 5,138** |
> | **first logged** | no probe ever fired at the body | see below |
>
> **A claim you never sold is cargo, not a claim.** Exploration data lives in the ship until Universal
> Cartographics has it; dying deletes it and the body reverts to unclaimed *for everyone*. Verified
> against a real loss — 60 body scans and 6 DSS maps between a 04:19 sale and a 06:07 impact, including
> maps of Thailooe YP-X e1-17 that the app went on reporting as mapped for an hour afterwards.

> **First footfall and first logged are different accolades.** The game keeps them as separate
> statistics — `FIRST FOOTFALLS: 223` under Exploration, `FIRST LOGGED: 259` under Exobiology — and the
> ×5 follows the **logging**, not the landing. You can be first to walk on a body with no biology to
> lure you down, and you can log bio first on a body somebody else first-footfell but never sampled.
> So the bonus goes to whoever **registers the organic data first for that (species, body)**, which is
> also why the same species pays it many times over, and why 259 first-logged spreads across at most
> 223 footfall bodies — about two species per body (80 bonused rows over 39 bodies in the sample).
> Sale order therefore *can* decide a contested body; your journals cannot see the other commander, so
> the app never claims otherwise. An unprobed body remains the strong predictor, because nobody has
> sampled what nobody has seen.

> **The biology inference.** A body's genera are only revealed by a **DSS probe**. So a body nobody has
> probed is a body whose biology nobody has *seen*, and the ×5 first-logged bonus is almost certainly
> still open — even in a system carrying someone else's name. Not proven, since you can land on an
> unmapped body and find a plant by eye, but far stronger than a hedge. Across **186 Vista Genomics
> sales attributed to a single body** in these journals:
>
> | body state when sampled | ×5 paid | base only | rate |
> |---|---|---|---|
> | nobody had probed it | **40** | **0** | **100%** |
> | someone had already mapped it | 13 | 104 | 11% |
> | populated (bubble) system | 0 | 17 | 0% |
>
> Every bonus is exactly 4× the base across 200 rows. It is **not** a per-species galaxy-first — that
> could fire once ever, and `Bacterium Aurasus` collected it more than twenty times, interleaved with
> base-only sales of the same species. The Biology tab asserted the opposite in a tooltip for months;
> it no longer does. The 11% row is its own finding: mapping from orbit is not landing.

Ledger in [claims.py](../claims.py) ([tests](../tests/test_claims.py)); the System Info panel computes
the identical numbers in `systemClaims()` ([static/app.js](../static/app.js),
[tests](../tests/test_system_claims.js)) so the tab and the panel can never disagree about one system.

## Frontier
Where you're breaking new ground — built entirely from `/api/galaxy` (no network). A **coverage
heatmap** of your visited footprint on the galactic plane (X–Z), where the dark gaps are space nobody
has uploaded — prime Raxxla-hiding territory. Your **first-discoveries** are overlaid as bright points
(click to open the system). Below: **Frontier hotspots** — 1000-LY sectors ranked by how many
first-discoveries you've logged there (a sector that's `12/12 first-disc` is 100% virgin), in the rail
beside **Your first discoveries**: the full list, merged in from Codex. Each row carries planets you were
first to scan, planets still unmapped, and **unsold** (data still in your ship, unrecorded by anyone
until you sell it). Sort by distance / most bodies / unsold-first, or unsold only; the first 60 show,
with *Show all*. The range pills (1000 / 5000 / All LY) filter the map, hotspots and list together.
The dashboard's *Your first discoveries* card links here.


## Mining — Ring and Planetary
The tab opens on a **Ring / Planetary** switch, and remembers the last choice. Ring holds Sessions, Hotspots
and Finder; Planetary holds **Bodies**, **Deposits** and Sessions. Both Sessions views are the same model,
cut to their own kind of mining, with the headline figures re-totalled to match. Rhino runs with no ore are
hidden behind **+ N without ore**; limpets collecting salvage near a planet count as Ring's limpet-only.

**Systems**, under both, lists every system with something known to mine, surest and best-paying first, using the
labels of the [resource export](#system-info). Filter by mineral, sort by distance or places known, and **☆** the
ones worth offering: the shortlist lives in this browser, apart from the Raxxla watchlist. **Export** opens the
system's resource export. A system whose only lead is an unprobed ring isn't listed, since most have one.

**Bodies** ([mining_bodies.py](../mining_bodies.py)) lists every scanned body with planetary mining locations:
- **Candidate**: has locations, and you've never had the Rhino out there or saved a deposit.
- **Surveyed**: you had the Rhino out, or saved a deposit, and refined nothing. A dud, or a drive cut short; the journal can't say which.
- **Proven**: you refined ore there, with tons, credits and time for the whole body. The journal gives no position
  with refined ore, so nothing can be credited to a single deposit.

**Best lead** puts proven bodies first by credits, then candidates (rocky with metallic magma first, then
nearest), then surveyed ones. Metallic magma is a community-survey lead that the author's own monazite doesn't settle
(similar tonnage from bodies with and without it), so it orders and can be filtered on, but hides nothing by
default.

**Deposits** is your own library of spots ([deposit_store.py](../deposit_store.py),
[surface_position.py](../surface_position.py)):
- **Live position**: body, latitude, longitude and heading, once a second while the view is open, with distance,
  bearing and which way to turn for each deposit saved on that body.
- **Save and mark** from where you are, or from an **F10 screenshot**. F10 writes your position to the journal,
  so you can mark spots in game and assign them afterwards. Steam's F12 doesn't.
  New and deleted shots show up in the lists by themselves within a few seconds.
- **Calibrate**: mark rigs 1 and 2 well apart, 40 m or more. Best **on foot**: stand on each one and press Mark, at
  any time after it deploys. Or from the **Rhino**, right after it drops the rig and before you move: the app allows
  for the rig landing 7.9 m behind the Rhino's logged position (measured on two rigs, 7.5 and 8.3 m). The two kinds
  can be mixed, and rigs can be outside the purple. Two rocks you can recognise from above work too, marked on foot.
  Lock a mark to stop it being replaced. The game never reports a rig itself.
- **Trace from a screenshot**: with rigs 1 and 2 marked, open an F10 shot (or any picture file) and click inside
  the purple. The outline is found from its colour in your browser; Add, Erase and the Colour slider fix mistakes.
  Scroll over the picture to zoom in where you point, up to 12 times, and drag to move it (right button while
  painting); **Fit** shows it all again. The brush gets finer as you zoom in.
  Click the rigs, press Calculate, and you get the shape north up with its size and area
  ([deposit_shape.py](../deposit_shape.py)).
  - **Scale unchecked**: two rigs fit any picture, even a slanted one. Click the **Rhino's nose** (F10 shots taken from it), or a
    marked check rig, to test it. Either has to be well off the line between the two rigs.
  - **Size is rough**: the Rhino or check rig is a little too far from where the two rigs put it, as a slight camera
    lean or uneven ground does. The shape is usable. **Doesn't fit**: it is more than 2.5 times the limit out, so a
    click or a mark is probably on the wrong rig.
  - **Straightened**: with all three rigs and the Rhino's nose clicked, a picture that doesn't fit is checked for a
    leaning camera. If one explains it (up to 30°), the outline is corrected before it's measured, and the lean and
    the remaining miss are shown. If not, the picture is left as it was and says so. A rig marked in the wrong place
    can occasionally pass for a lean.
  - **Swapped rig clicks** are put right for you when another order clearly fits and the one given doesn't. That needs
    a check rig or the Rhino's nose; with only two rigs clicked a swap can't be seen.
  - The whole outline and the rigs must be in one shot. The picture itself isn't copied or changed.
- **Rig layout**: every outline shows how many rigs fit 80 m apart, up to the Rhino's six, with the spots lettered on
  the map and listed with coordinates in driving order ([deposit_layout.py](../deposit_layout.py)). "Only just" means
  one might not fit if the spacing or outline is a few metres out. Rocks and slopes aren't considered, and 80 m is
  other players' figure. Outlines saved before this existed get spots too.
- **Live guidance** to each spot: range and turn from far off, then metres ahead or back and left or right within 20 m.
  In the Rhino it allows for the rig landing 7.9 m behind, so "drop it here" means the rig lands on the spot.
- **Tons and credits per deposit** ([deposit_ore.py](../deposit_ore.py)). The game never says where a ton was refined,
  but while the app runs it logs where the Rhino is, so each ton goes to the deposit you were parked at: inside its
  outline or within 25 m of it, within 25 m of a rig mark, or within 75 m of the saved spot when there's no outline.
  Sales are followed the same way as for sessions. Ore mined with the app closed, or away from a saved deposit, isn't
  credited to any deposit; it still counts in Sessions and Bodies.
- **Name, location number, your verdict (Untested, Worth it, Dud) and notes** per deposit, plus a **survey**: the mineral, Density and
  Mineral Amount the scan showed, when you read them, and the landing point, hazards and screenshot names. Export / Import to move them between machines.
- **Save picture** on a deposit with an outline makes one PNG to share: the shape with its lettered rig spots, a scale
  bar, the place, coordinates and tons mined. Your notes aren't in it. An outline that isn't sure says so on the picture.

The library is `deposits.db` in the user config folder (`%APPDATA%\raxxla-hunter`, `~/.config/raxxla-hunter`),
outside the app folder, with a daily copy kept for 14 days of changes; `library_dir` in `config.toml` moves it.
While the app is running it also logs where the SRV drives, which is what credits ore to a deposit.
It stops when the app does, including the automatic standby after the last tab closes.

## Mining — Sessions
Your mining log grouped into **sessions**: contiguous work in one ring, with overview tallies, per-session
detail, and the ore followed back out to what became of it.

**What a session is.** The journal has no "started mining" event. What it does state is where you are —
a `SupercruiseExit` with `BodyType: PlanetaryRing` is the only journal statement that you're *in* a ring
— so a session runs until the ring changes or mining stops for longer than the gap threshold (selectable;
45 minutes by default). That default matters: a real session isn't continuous, it's fill-the-hold →
fly to the carrier → unload → come back, and the author's logs show 8–12 minute round trips inside one trip. A
tighter threshold would shatter a single session into dozens of fragments.

Each row gives duration, t/h, prospecting hit rate (rocks reading Medium/High — the ones a prospector
limpet earns its keep by letting you skip), cores cracked and limpets launched. Click for the detail:
tonnage per commodity, limpet types, **what the rocks actually contained** whether or not you took it
(the refined tally can't show that, since you skip what you don't want), and where the ore was sold.

**Following the ore out.** Tonnage mined is half the question; the other half is what happened to it.
Ore leaves the hold by sale (`MarketSell`), as carrier fuel (`CarrierDepositFuel`), or **lost with the
ship** (`Died`), and each session shows a chip for each. Ore with none of these gets **no** chip — the app
doesn't claim it's "still held" (and there's no Held filter).

**Deaths.** Each FIFO lot knows whether it's aboard (ship or SRV) or in the carrier, from `CargoTransfer`
(`tocarrier` / `toship`; a `toship` with nothing of that commodity in the carrier is the Rhino unloading,
and changes nothing). A ship or SRV death (not on foot) writes off aboard ore, newest first, capped at the
hold's last `Cargo` count, which parser.py stamps on the death record as `cargo_aboard`. The cap matters:
ore with no recorded fate stays "aboard" in the model forever, and 15 of the author's 18 deaths came with an
empty hold. The case that prompted it: 206 t of Synuefai monazite in the hold on 2026-12-18, a `Died`
nine minutes later, and the next session's 1,104 t sale at Sasaki Creations had been split 898/206
between the two sessions. It now credits all 1,104 t (919,755,648 Cr) to the session that mined it, and
the Synuefai session shows **lost 206 t · ship destroyed**. A per-commodity **FIFO inventory** runs
over sources (mining *and* purchases) and sinks (sales, fuel) in order, attributing each disposal back
to the lot it drew from. That's what stops a haul trader's tritium runs from being counted as mining
income: a sale drawing on a *purchased* lot credits nothing to any session. Where the model runs out of
lots to draw on it says so rather than inventing a source.

**Tritium used as fuel** — the awkward one, because it earns nothing, so counting only revenue makes a
tritium session look worthless when not having to buy the stuff is the entire point of mining it. It's
valued instead at **avoided cost**: what that tonnage would have cost at the price you actually pay,
taken as the tonnage-weighted mean of your own purchases. The valuation always travels with its basis
and range, because that range can be enormous — the author has paid 2,565/t at a carrier and 53,416/t at a
station, a 20× spread — so it's a defensible midpoint, never a precise figure. With no purchases on
record there's no price to value it against and the figure is *absent*, not zero.

A group with nothing prospected, cracked or refined is **limpet-only** — collection limpets doing
salvage, not mining. Those are flagged and hidden by default rather than deleted (they're real journal
activity, and silently dropping them would make the limpet totals impossible to reconcile), and they're
excluded from every headline rate so a salvage run can't drag down your t/h.

**Surface mining (Rhino SRV).** Odyssey added a second mining mechanic (~Sept 2026): the ship
drop-deploys the Rhino SRV onto a landable body from ~30m up rather than actually landing — there's no
`Touchdown`/`Liftoff` pair anywhere around it. DSS scanning a body now also surfaces a
`"Planetary Mining Location"` signal (16–21 per body seen so far), and driving the Rhino there fires
`MiningRefined` (the same event ring mining uses) *and* raw `MaterialCollected` engineering materials
in lockstep — the Rhino scoops both at once. These sessions use the exact same session model as ring
mining, just grouped by `body` instead of `ring` (there is no ring at all), and show up in `sessions[]`
with `surface: true` alongside a `raw_materials{}` tally the ring case never produces.

**Tied to what System Info knows about that body.** `mining_events.py` never has a body's mining
location count, reserve level, or elemental composition — that's System Info's territory (see
[Notable-body chips](#notable-body-chips) above). `/api/mining/sessions` joins the two by (system,
body name) after `mining_sessions.build()` returns: each surface session gets a `body_info` block
(`mining_location_count`, `reserve_level`, `materials`) read straight off that body's parser.py record,
so an expanded Rhino session shows *both* what the body offered (⛏ location count, ring reserve level if
ringed, top elemental %s) and what you actually refined there — the two halves of "did the high-count
body actually pay off" in one place, without a separate System Info lookup. The join is name-based
because mining events carry no `BodyID` at all (see the README's journal-event table) — a body renamed
between visits (vanishingly rare) would silently miss the join, same caveat as every other name-keyed
join in the app.

**Multi-site outings** — mining_sessions.py deliberately splits on any ring/body change, which is
correct for tonnage attribution but can fragment one real outing (checking 2-3 rings for a better
hotspot, or a Rhino drop that missed and a second one nearby) into several separate cards. The session
list **consolidates client-side** by system + a 60-minute gap, the same idea the Combat tab's
clustering uses — a singleton renders as a plain session row exactly as before, and only a genuine
multi-site outing gets the extra "N sites" wrapper card, expandable to the individual ring/body
sessions underneath. The underlying sessions (and their FIFO ore attribution) are untouched either way.

## Combat
Bounties, combat bonds, PvP kills, interdictions, and deaths, straight from the journal
(`/api/combat/log` / `/api/combat/stats`). Rows are **clustered client-side** by system: a run of
bounty kills all logged in the same system within a 30-minute window renders as one expandable card
(kill count, total bounty, any deaths) rather than one flat row per kill — the same "a bunch of
bounties from the same place is one fight" read the Operations tab already needed, applied here since
the raw combat log carries no session concept of its own. A system change, or too long a gap, always
starts a new cluster; events with no system attached never merge with anything.

Each bounty kill also carries a **ship (🚀) or on-foot (🥾) icon**, from the raw `Bounty` event's
`Target` field — a ship internal name (`python_nx`, `viper_mkiv`, …) versus one of the 5 Odyssey suit
archetypes (`assaultsuitai_class2`, `heavysuitai_class3`, …), which always contain "suitai" and never
collide with a ship name. A cluster's header shows the ship/on-foot kill counts split, so a squad
Operations run's mixed ship-and-on-foot fighting (Tactical Takedown, Reclamation Point) reads at a
glance instead of blending into one number.

A death whose killer is **your own fleet carrier** (a docking-bay collision, a stray weapon — the author's own
logs show it more than once) reads as "killed by YOUR OWN DAMN CARRIER" instead of the raw callsign.
Matched by comparing the death's `KillerName` against the carrier's own `Callsign` from `CarrierStats`,
as a post-pass once the whole journal is read (the callsign isn't reliably known yet at the point a
mid-session death is first recorded).

**Conflict Zones** (`/api/combat/conflict-zones`, `conflict_zones.py`) lists every faction-war zone as a
receipt a squad can pay against: side, enemy, kills, bonds, time in zone. A space zone opens on its
`SupercruiseDestinationDrop`, which names the intensity. An **on-foot** zone opens on a planetary
`DropshipDeploy` and closes on the retreat dropship, a taxi or a relog; being downed only logs another
deploy, so it stays one zone. On-foot rows name the settlement. Their intensity
comes from bond size, since Low, Medium and High pay separate amounts. The `Statistics` counter
(`ConflictZone_<Low|Medium|High>`, +2 per ground zone, written at login) is the cross-check: a firm
disagreement is shown on the row, and a zone with no bonds takes the counter's answer. Reaching a ground zone in your own ship logs no deploy, so that isn't picked up.

An on-foot zone pays well beyond its logged `FactionKillBond`s (about 2x in Medium, 4x in Low and High),
and only the cash-in shows it. A zone therefore carries `turned_in`, but only when that cash-in can't have
paid for anything else: every bond logged for that faction since its last cash-in came from the one zone,
with no Operations site, death or kill-less ground zone in between. Otherwise the row shows logged bonds.

**On-foot zones in Engagements.** `combat_sessions.py` takes the same zones, so each is its own card,
tagged On foot, Conflict zone and its intensity, and found under either filter chip. Its credits, Cr/h, "Who
paid you" and Best places (ranked per intensity) use `turned_in` where known. Space zones still count logged
bonds, though their cash-ins are often bigger too.

**Thargoid kills are named by their bond.** The journal never says which Thargoid you killed: targeting
one logs a `ShipTargeted` with no ship field, and the `FactionKillBond` carries only
`$faction_Thargoid;`. But each variant pays a fixed bond, so the value is the identification
(`combat_events.THARGOID_BOND_TYPES`): 80k Scout, 8M Cyclops, 15M Orthrus, 24M Basilisk, 40M Medusa,
60M Hydra. An AX card reads "vs 1 Cyclops, 12 Scouts" (biggest first), event rows say "◈ Cyclops", and
interceptor kills stand taller (violet) in the kill strip. An unrecognised value says "Thargoid" rather
than guessing. The table is Frontier's AX bond table as the community records it; Orthrus's 15M is the
only value not yet seen in real journals.

## Crime
Every `CommitCrime`, on its own tab (`/api/crime`, crime_scoring.py) so a murder spree doesn't bury
the Combat log. Crimes group into **sprees** (same system, no gap over 30 minutes) showing murders,
assaults, authority kills, bounties incurred, peak bounty and factions. Expanding a spree lists each
crime with the victim's **ship, rank, faction and legal status**. CommitCrime only names the victim,
so these come from your own last `ShipTargeted` scan of that pilot within 15 minutes
(crime_events.ScanBook). That's why ShipTargeted is no longer on `parser.IGNORED_EVENTS`; parse
time didn't change measurably. Victims are tagged **CMDR** only from the game's own markers: a
`$cmdr_decorate` scan name, or a `PVPKill` naming the same commander within 60 s. Police and ATR are
tagged **Authority**. An unscanned bare name stays untagged rather than guessed.

Bounty totals are the sum of each crime's own `Bounty`, which matches the game's lifetime
`Statistics.Crime.Total_Bounties` exactly. They are *incurred*, not *owed*: the journal has no event
for a bounty expiring. **By faction** lists every faction wronged, most-murdered first, with murders
per UTC day for following a BGS campaign. Notoriety comes from the login `Statistics` dump and is
labelled with that time.

## Colonisation
System Colonisation from the journal (`Colonisation*` events, colonisation_events.py), in three modes.

**Builds** — every construction depot you've delivered to, one per MarketID. Depot events name
neither station nor system, so they're placed by the current dock; the Colonisation Ship docks as
`$EXT_PANEL_ColonisationShip; <name>` with StationType `SurfaceStation`, so it's recognised by name.
A depot can be renamed mid-build (HIP 17468: "Oluwusi Venture" became "Nightingale Prospect" at
~45%), so older names are kept as aliases. Remaining is the last depot screen less anything you
delivered after it. Each facility has a fixed bill of materials, so a depot's total tonnage
names it — verified exact for a primary Orbis/Ocellus (242,742 t), a Large Planetary Port
(216,030 t), a T1 installation (6,721 t) and a Tourism settlement (large, 8,538 t). Docks in the
system say what each finished build became: a planetary site keeps its MarketID (Nightingale
Prospect → CraterPort); a Colonisation Ship never reports completing if someone else makes the
last delivery, so a new port docked at in the same system afterwards completes it (HIP 17468:
Boscovich Territory, last seen at 99.6%, → Tamara Elizabeth, Ocellus). Claims show the 4-week
primary-port deadline.

**Candidates** — unpopulated systems you've scanned, scored (colonisation_finder.py) on what a
colony could make of them: ELW/water/ammonia worlds, landables, landable moons of those worlds or of
gas giants (strong links only form on the same body), rich rings, bio/geo, terraformables, exotic
stars, body count; partial scans are discounted. Body slot counts aren't in the journal, so it's
potential, not a build list. Range is pre-checked offline against populated systems you've visited
(15 ly grid); **Check** asks EDSM (15 ly sphere) and Spansh (system dump) whether it's populated,
already has stations/construction, or has anything populated in range, and remembers the answer in
`cache/colonisation_checks.json`.

**Planner** — lay out sites on a system's scanned bodies, or **Generate a layout**
(colonisation_layout.py): pick a goal (balanced / population / wealth / tech / security), the
primary port (Ocellus — free in points but ~243k t inside the deadline — Coriolis or an outpost)
and how many extra T3 ports; it picks a hub body (key world or gas giant with landable moons),
places the T3 ports, then greedily adds whatever the points, slots and prerequisites allow that
best serves the goal and links strongly to a port. The plan is then a **milestone checklist**:
sites you've hauled for tick themselves off from the journal (matched by facility), the rest by
hand; each row expands to the buffs it adds (score deltas after multipliers), its economy,
services it unlocks, and its bill of materials. The materials table shows the next site's needs
beside everything still to deliver. Body slot counts aren't in the journal, so they start as a
guess from body type and size. The colonisation contact's system map shows the system's totals
("Orbital / Surface Construction Sites" — Synuefai HR-T d4-7: 25 / 30 against a 17 / 26 guess);
entered on the plan, they're shared out over the bodies by size and type, and any body's own
counts you've set are kept. The generator's site limit then defaults to the system total. **Saved plans** sit at the top of the Planner with each plan's progress, big ports and next milestone, and Open / Export / Raven Colonial / Delete. **Raven Colonial** ([colonisation_raven.py](../colonisation_raven.py)): Import takes the file its Download gives. To send a plan there, download the system's file, give it to the plan's Raven Colonial button, and Restore the new file on their page. What is already built there never changes, and nothing is sent by Hunter. Plans live in the app's git-ignored `userdata/` folder (not `cache/`, which is disposable downloads): every change keeps the version it replaces, labelled by what replaced it (generate, suggest order, restore, import, delete), restorable from **History & snapshots**; named snapshots are never pruned; the file is copied to `userdata/backups/` daily; a file that won't parse is set aside rather than read as empty. **Export all** / **Import…** move plans between machines.

**Markets** (estimate): each port's market is modelled as selling the construction commodities its economies produce (economies with ≥20% of its estimated mix; produced-by data from DaftMav v3, with surface-/orbital-only goods). The plan shows each port's goods, how many of the 55 the system makes, what's missing and who'd make it, and how much of the haul still to come could be bought in-system. The generator's **Markets** goal builds for that: port targets on bodies whose economies are new to the system, and each placement priced by the commodities (and tonnage share) it adds to the system's markets — Synuefai HR-T d4-7 goes from 31/55 (5% of the haul) to 55/55 (100%) at the same population.

**Materials** tracks what you're holding against the next unbuilt site (colonisation_stock.py): the ship hold is exact (Cargo.json), carriers — your own and your squadron's — count your transfers and trades there from a starting point you set (**Start counting carrier deliveries**), since another commander's sales into or purchases from a carrier never reach your journal; ✎ sets a carrier's real count of a commodity and counting continues from it. Hover **Have** for ship / carrier / squadron carrier. Each carrier's CarrierStats cargo total is shown for reference only: it's one lump (tritium, other goods, anything else stored aboard) with no breakdown, so it bounds the count but can't check it. The first site is the primary port. The
forecast walks the build order for T2/T3 points (T1 +1 T2; T2 builds cost T2, give T3; T3 ports
cost 6 T3) with the community-derived escalation (non-primary T2/T3 ports share a counter; from the
third, T3 = 6+6k, T2 = 3+⌊2.25k⌋), flags missing prerequisites, unlandable bodies and point
shortfalls, sums system scores with the 4.2.2.0 multipliers, estimates port and system economies
from body types and strong/weak links, and totals haul tonnage. **Suggest order** reorders to reach
the T3 ports as early as points allow. The facility catalogue is
`data/colonisation_facilities.json`, built by `scripts/build_colonisation_facilities.py`: tiers,
effects and economies hand-entered from Frontier's notes and cross-checked against RavenColonial
and BGS-Tally; per-facility bills of materials copied from RavenColonial's cost table as data; and from DaftMav's Colonization Construction v3.4 sheet (`data/raw/daftmav_v3_colonisation.json`): exact primary-port bills (the Ocellus one matches two real depots exactly), the Military Outpost bill, +1/+1 population on settlements and hubs, hub security penalties, and unlocks split into system-wide vs strong-link-only (a Satellite's Universal Cartographics / Vista Genomics only reach a port on its own body — the planner shows which sites have one, and the generator prefers those spots). The app makes no RavenColonial calls.

## Missions

Every mission from the journal, in the Crime tab's layout: a KPI row (open missions, credits waiting on
the board, time until the next deadline, credits earned, success rate, credits donated), then two views.

- **Open** is the mission panel as it stands now, grouped by the system each mission sends you to,
  soonest deadline first. Each card says where to go (destination station or settlement), what the job
  is (cargo, kill count and target faction, named target, passengers), the reward and the influence and
  reputation it promises, who issued it and where, and a live countdown with a bar for how much of its
  time has gone. After a `MissionRedirected` (the objective's done) it turns green as **Ready to hand
  in** and points at the hand-in station. Missions with no destination (crash-site grabs, local on-foot
  jobs) say **Work in** the issuing system. A mission past its deadline with no event yet shows
  **Expired · will fail**. The rail sums each destination system and each issuing faction.
- **History** is every finished mission, newest first; the last 30 days are open and older months fold
  away. Filter by outcome, kind and free text; the 900-odd donation missions are hidden unless you tick
  them in. A card shows what it paid against what was offered (on-foot jobs pay less when you take a
  material instead), the materials or commodities you got, and how long it took; click it for where you
  took it, the destination, where you handed it in, the deadline and the faction effects. The rail splits
  each kind into completed / failed / abandoned-or-ran-out, and ranks the factions you've worked for.

**Massacre progress.** The journal has no per-mission kill count (only the redirect when one's done),
so open massacres re-play your kills: each kill of the target faction counts for the *oldest* unfinished
massacre from *each* issuing faction; civil-war massacres (`Mission_Massacre_Conflict_*`) count
`FactionKillBond`s, the rest `Bounty` kills. Against the author's 65 past massacres the count hit the kill count
exactly at the redirect for 16 of 18 solo pirate and civil-war missions; wing massacres finished 0-10
kills later than counted and deserter (`Legal_Military`) ones up to 20, since the game counts only the
target type and Bounty doesn't record it, so those show as "≈". On-foot massacres get a **pool**: every
`onFoot_murder` in the target faction's jurisdiction since you took it (the journal doesn't say if the
victim was a guard, technician or citizen). Spec Ops (`Illegal_BLOPS`) kills are ship murders that don't
name the victim's faction, so they aren't counted. The rail's **Massacre stacks** panel shows kills left
to clear each target: the largest issuer's remaining total, since one kill counts once per issuer.

**Collect and delivery progress.** Ship collect / mining jobs (`Mission_Collect*`, `Mission_Mining*`) and
cargo deliveries (`Mission_Delivery*`) get a tonnes bar: **delivered** (solid) plus **aboard** (striped).
Delivered comes from `CargoDepot`, which only wing jobs write (running `ItemsDelivered` of
`TotalItemsToDeliver`); a solo collect job goes in whole at hand-in, so it shows 0 delivered until then.
Aboard for a collect job is the loose cargo of that commodity in your ship's hold (the Colonisation
stock's ship record, or the game's Cargo.json when newer), matched on the internal commodity name and
shared out soonest-expiry first between jobs that want the same thing; mission-tagged cargo is never
counted toward a collect. Aboard for a delivery is the Cargo.json cargo tagged with that mission.
"Enough to hand in" shows once delivered + aboard covers the job. Carrier stock of the commodity is
listed underneath when the Colonisation tab is counting carriers. On-foot fetches have no bar: the
game's redirect when you pick the item up already flips them to ready.

**Passenger progress.** None of the author's journals has a `Passengers` manifest event: passengers board at
`MissionAccepted` (`PassengerCount`, type, VIP, wanted) and leave at hand-in, with nothing between. So a
passenger card shows who's aboard plus the trip: straight-line light years from the system you took it in
to the destination, and how much you've covered from where you are now (positions from journal
`StarPos`, else decoded from the system's id64). A destination you've never visited has no known
position, so the card gives only your distance from the start. In the destination system it turns green:
dock to drop them off.

**Open vs finished.** A mission is open when it has no `MissionCompleted` / `MissionFailed` /
`MissionAbandoned` and either the newest `Missions` event (written at every login: the game's own panel)
lists it, or you took it after that login. One taken before the newest login that the panel no longer
lists, and that never got an event, ran out quietly: outcome **Ran out**. Only the newest `Missions`
event is kept in the parsed log. Failures fire wherever you happen to be (often at login, on a carrier),
so only completed missions get a hand-in place.

**Kinds** are read from the mission's internal `Name` (Frontier publishes no type): `OnFoot` is checked
first, so `Mission_OnFoot_Salvage_MB` is **On foot**, not mining; ship `Mission_Salvage` is **Salvage**.
See [mission_events.py](../mission_events.py) / [mission_scoring.py](../mission_scoring.py) `board()`.

## Folded intros
Every tab's long explanatory paragraph (over 150 characters; 48 of them) shows only its first line,
ending in "…", with an **ⓘ** that opens the rest and folds it back. The prose is unchanged, just out of
the way of the data. `foldIntros()` in app.js does it once at load, for static paragraphs only: one with
an `id` is rewritten by code, one holding a control has to stay usable, and rail notes are already short.
**Carrier** writes its explanations in code (tritium, the finance notes), so it calls
`foldIntros(tab, true)` after each render, which folds those too, ids included. The hop-log note stays
open: a paragraph with class `no-fold` is never folded. A line break inside a
folded paragraph is hidden until it's opened, so it really is one line.

## Page layout: Operations, Wings, Trading
These three tabs share the Combat/Crime layout: a KPI strip, filter chips, cards for the last 30 days
with older months folded to one line each (`foldMonths` / `renderFolded` in app.js), and a rail on the
right whose rows filter the list when clicked.

- **Operations**: cards headed by the confirmed operation type (never guessed for an unmapped site),
  with bounty, kills, Cr/h and squad. Rail: Cr/h by operation type, and the squadmates you've run with
  most (within the chosen type).
- **Wings**: no longer a tab of its own. It's the second view inside **Operations** (Runs | Wings),
  since a squad run's boundaries come from the same wing sessions. A saved or linked `wings` tab
  opens Operations on that view. One card per wing session. Rail: everyone you've flown with, by sessions and time
  together (`wing_scoring.wingmates`); clicking a name shows only your sessions together. **Your own
  commander is dropped from every wing**: since Aug 2026 an Operations squad logs a `WingAdd` naming
  you, which made you your own most frequent wingmate.
- **Trading (Log)**: back-to-back trips with the same commodity, route and Community Goal collapse into
  one card ("9 trips", average prices). Filters: Community Goals vs open market, commodity. Rail:
  profit by commodity, and profit delivered per Community Goal (click to filter, same as arriving from
  the Community Goals tab).

## Operations
A ship-panel-launched activity — solo or in a squad of up to 4 commanders — spanning combat, on-foot
work, and (per the author, untried so far) settlement raids, at a real, randomly-picked system and site each
time. No accepted, completed or reward event is ever written. But launching one is a login of its own, and
so is coming back, and that is enough (`operations_runs.py`):

- **Start and end** are those two logins (`GameModeChange` marks them since 3 Sept 2026; before that, the
  login that lands you at an `"$Operations_"` site). A relog into the same mission id is the same run.
- **The name** is in the `Missions` list written as you load in.
- **The reward** is what changed between the two: your balance, your ship materials and your on-foot
  locker, plus any `PowerplayMerits` logged inside. Checked on 214 runs (2026-12-26): every credit payout
  is a whole number of thousands. On-foot materials include anything looted and carried out.
- **No payout** means nothing at all arrived, usually a failed or abandoned run. A run you are still in
  reads "not recorded yet".

Earnings and Cr/h on the page are **payouts plus bounties**. Bounties are vouchers you cash yourself, so
they're never part of the payout. "By operation" counts unpaid runs in Cr/h, and averages rewards over the
runs that paid. **Merc Coins** exist only as a lifetime total in the `Statistics` dump, never per run.

Frontline Solutions' own text calls the staging carrier the **"Operation Runner"** — "anchors the flow
of the Operation," the point every squad launches from — which is the journal's `"Frontline Runner"`
site. Since it shows up in nearly every session and isn't the objective, it's demoted to a muted
"via Frontline Runner" tag rather than competing with the real site (Hijacked Megaship, Compromised
Cargo Depot, Research Vessel, …).

**If the journal gives no name**, the site does (`OPERATION_TYPE_BY_SITE`: Research Vessel = Biohazard
Takedown, Compromised Cargo Depot = Terminal Prosecution, Cargo Vessel = Reclamation Point, Hijacked
Megaship = Tactical Takedown, Derelict Megaship = Found Adrift), then what the run left behind
(`_identify`): the site on the scanner; a settlement plus docks at a station named exactly "Rescue Ship" =
Rapid Response; ship kills at a settlement, then getting out on foot = Under Siege. These agreed with the
journal's name on all 205 runs that had both. Anything less clear stays "Unconfirmed type".

**Operation fights in Combat.** `/api/combat/sessions` takes these same runs. Every hunt or on-foot fight
inside one is tagged Operations plus its type, filed under "Operation fights" (on-foot ones under On foot
too), and ranked in Best places by operation. Conflict zones and Thargoid kills are never counted as one.

**The squad** is the wing formed inside the run, or the lobby wing that closed as it loaded. A site visit
outside every logged run falls back to the older grouping: a wing's Join/Leave, or visits close together.

Short wing blips (an instant disconnect-and-rejoin) are dropped by a minimum-duration filter — but a
real run that simply paid nothing (a failed mission, or the author's bugged unresettable breaker panel forcing
a quit) is kept, because "the run happened but failed" and "the run never happened" are not the same
thing.

## Community Goals
Which CGs you joined, your contribution and rank while they ran, what you were paid — and a **Hauled
in** column showing what your own trade log says you actually delivered: tonnes, revenue, delivery
count and the commodities. Clicking a goal opens the Trading tab filtered to exactly those trades.

The journal never stamps a sale "for this CG", so the match is by **system + station + active window**
— the same rule behind the `CG:` tags in the Trading log, and behind the exobiology sales already shown
there. A CG your journal never recorded can't be matched at all, and isn't guessed.

**Tonnage and revenue are exact; profit often isn't.** Profit is FIFO-matched against purchases, so it
only covers cargo the log also saw you buy. A CG you fed with *mined or salvaged* goods has no purchase
to net off — the Guardian Artefacts CG is 1,398 t of salvage — so the cell reads *profit unknown* or
*N of M t* rather than reporting a misleading `0 Cr`. Counting deliveries gross rather than FIFO is
also what makes those CGs visible at all: a round-trip view drops them entirely.

Where the matched tonnage lands exactly on the journal's own `PlayerContribution`, the row shows
**✓ matches journal tally** — the inference confirmed against Frontier's own number. That check is
one-directional on purpose: `PlayerContribution` has no stated unit and varies by CG type (credits,
tonnes, kills), so a *disagreement* usually just means the CG counts something other than tonnes, and
flagging it would cry wolf on every combat and exploration goal.

**Combat and mission CGs** fill the same column. Combat: bounty vouchers and combat bonds you cashed in
at the CG's station, one line per type — when one type's total equals your contribution it's confirmed
and the other is marked *not counted* (the Redonesses CG took bonds, not the bounty claimed alongside).
Missions: those you *accepted* at the CG's station and completed inside its window, with passengers;
the CG credits the reward as offered (or the payout, if a bonus made it larger), so a late-delivery cut
shows as a separate *paid* figure rather than a tally mismatch.

## Trading — Ores ledger
Everything you've bought and sold at markets for the high-value ores — tritium, platinum, osmium,
painite, gold, silver, the core minerals (void opals, LTDs, alexandrite…) and the industrial ores —
combined into one row per commodity: tonnes bought, weighted average buy price, spend, tonnes sold,
weighted average sell price, revenue, net, and the buy/sell imbalance. Rows group by category and sort
by turnover; clicking one expands the **markets** behind it — every system + station you traded that
ore at, with tonnage, credits, trade count and the best unit price seen there.

**These are gross totals, not round trips.** The Log mode FIFO-matches each buy against a later sale
and discards whatever doesn't pair — the right call for "did this run turn a profit", the wrong one for
"how much tritium have I moved". Ore you *mined* and sold has no purchase to match against and drops
out of that view entirely; tritium you bought and *burned as carrier fuel* has no sale and drops out
too. The ledger counts every trade at face value and names the two gaps instead:

- **`N t unbought`** — sold without ever buying: mined, salvaged, or mission cargo. Its revenue sits in
  Net with no cost against it.
- **`N t not resold`** — bought and not sold back: still in the hold, on the carrier, or burnt.

So **Net is not a margin.** It's revenue minus spend across your whole journal history, which for a
mined ore reads as pure revenue and for carrier fuel as pure spend. Both numbers are honest; neither is
profit, and the tab says so rather than quietly presenting one as the other.

A checkbox drops the high-value filter and shows **every** commodity you've traded, each uncatalogued
one grouped under *Other* — so a commodity the catalog doesn't know about is still findable rather than
silently missing.

The catalog exists because the journal names one commodity two ways: `Type` is an internal symbol
(`lowtemperaturediamond`, `opal`) and `Type_Localised` the display name (`Low Temp. Diamonds`,
`Void Opals`) — and `Type_Localised` is absent entirely when the symbol already reads as English, which
is why a real journal shows a lowercase `tritium` next to a title-case `Power Generators`. Matching
strips case and punctuation so both spellings land on one row instead of splitting into two.
See [trading_reference.py](../trading_reference.py) and [trading_scoring.py](../trading_scoring.py).

## Trading — Colony prices
What the stations in your planned colony systems pay for mined goods (`SELL_WATCH` in
[colonisation_markets.py](../colonisation_markets.py)), from cached Spansh dumps and the Market.json
snapshots you open in game — nothing fetched. The watch list covers the Rhino surface-mining update's
goods (4.4.1.0: Bastnäsite, Deuterium, Diamond, Helium, Helium-3, Iridium, Magnesite, Olivine,
Periclase dunite, Quartz pyroxenite, Ruby, Sapphire, Thortveitite, tagged **Rhino**) plus Haematite,
Thorium and Uraninite, which planetary mining signals carry. Spansh-sourced stations show them at once;
a market stored from Market.json only gains them the next time you open it.

Each good folds to one row: its best offer (station, pad, state, price, vs usual, demand · age) with
the station count; click it for every station that buys it, or **Expand / fold all**. Sort by best
price, best vs usual, total demand or name; filter by good or system; narrow to large pads, or hide
stale (>7 day) markets.

## Raxxla
- **The story** ([story.js](../static/story.js)): a film played over the galaxy, in chapters. Each chapter is a
  list of scenes (how long, what's said, what the camera looks at), and every frame is worked out from the
  time alone, so it can be paused, dragged and replayed. Four chapters: **1984** (the novella and the first star
  chart), **The Dark Wheel** (the in-game Codex), **The toast** (the Dark Wheel's toast, line by line) and
  **Where to look** (where pilots have followed the clues). The text is in our own words, each chapter says what
  it's told from, and the last two label every scene as from the Codex or as pilots' theory. With reduced motion on, the camera cuts instead of flying.
- **Places**: each chapter ends on what it points to, how many you've checked and the nearest one left.
  `/api/raxxla-story` ([raxxla_story.py](../raxxla_story.py)) answers from your journals, with no network: the
  29 worlds of the first 1984 chart that still exist near Lave, the systems the Codex names, the systems the toast
  and the other clues have been read as (each with the reason), and every eighth
  moon of a gas giant you've scanned (the Codex puts the Dark Wheel's lost station at one, and not which).
- **1984 charts** ([elite84.js](../static/elite84.js)): the eight galaxies of the 1984 game, grown from its three
  starting numbers. Click a world to read it, jump there within 7 LY, and see whether it's still there today.
- **Watchlist**: systems you've starred (☆ beside any system name anywhere), nearest first.
- **Uncharted leads**: names someone placed by hand.

Candidate scores and the lore lists used to be here. The score still colors the Galaxy Map
(see [data-sources.md](data-sources.md#candidate-scoring)), and `/api/lore` still gives the map its landmarks.

Click the **☆** beside any system name — in Candidates, the Frontier list, the system modal, anywhere —
to add it to your **Watchlist** (the star fills ★; the tab shows a live count). The tab lists your
starred systems **ordered nearest-first from where you are right now**, so it reads as a scout route,
each with distance-from-Sol, distance-from-you, and score. **⧉ Copy all (scout order)** puts the whole
list on your clipboard (paste into a plotter or the in-game route); **clear all** empties it. Stored in
the browser (`localStorage`) — no account, no network.

---

## Stellar

The star glossary (`stellar.py` → `/api/stellar`): what a spectral label *means*, what each class
physically is, and which ones you've collected. Reference and census in one tab — the Canon Codex's
**★ Stellar Objects** category answers "why fly to one"; this answers "what is it, and how many have
I got".

**Reading a label.** A journal `Scan` spells a star across three fields, and the game prints them as
one string:

| Field | Journal | Means |
|---|---|---|
| Class | `"StarType":"TTS"` | The family — main sequence (OBAFGKM), brown dwarf (LTY), protostar (TTS/AeBe), dying (W/carbon/S), remnant (D\*/N/H) |
| Subclass | `"Subclass":5` | Temperature step *inside* that family, **0 hottest → 9 coolest**. The Harvard sequence, ordered by hydrogen-line strength before anyone knew it was a temperature ladder — which is why it runs backwards |
| Luminosity | `"Luminosity":"Va"` | Size class, I (supergiant) → VII (degenerate). **The axis that separates a red dwarf from a red giant**: `M3 Va` and `M3 III` are the same colour and temperature and differ ten-thousand-fold in output. A `z` suffix (`B0 Vz`) means zero-age — just arrived on the main sequence |

`Subclass` and `Luminosity` were **not previously captured** — the app could say "an M star" but never
*which* M star. Both are now on the body record (see the `Scan` table in the README).

**Tier ladder.** Six tiers, Common → Legendary, over all 51 `StarType` codes the journal can emit.
Hand-assigned by how often you'll actually meet one, which correlates with hotter/brighter/rarer but
isn't identical to it: a **Y dwarf is the coldest thing with a StarType and still Tier I**, because
the galaxy is full of them. Each tier card is a completion bar (`3/7 found`) with every code at that
tier shown — the ones you own lit, the ones you don't as **empty slots rather than zeros**, since the
gaps are the to-do list. Frequencies on the cards are order-of-magnitude community estimates and
labelled as such; **the only exact share on screen is your own**, which is measured.

**Your census, per class.** Count, systems, share of your stars, first-discoveries, every distinct
`TTS5 Va`-style label you've scanned with its tally, and your hottest / heaviest / largest example of
that class by name and system. Plus **what was actually in those systems** — the top planet classes
co-occurring with that star in your own logs, measured, sitting next to the hand-written "seen with"
generalisation.

**Per region.** Elite files discoveries per galactic region, so "what's left to find *here*" is a real
question — the same one the Biology tab answers for species, resolved through the same
[regions.py](../regions.py) map. Each region row gives classes/stars/systems, a stacked tier-mix bar,
its top classes, and **the rarest thing you've logged there** as the headline. A region showing
nothing above Tier II has work left in it.

**Luminosity table.** All fourteen classes (`0`, `Ia0`, `Ia`, `Iab`, `Ib`, `II`, `III`, `IV`, `V`,
`Va`, `Vab`, `Vb`, `Vz`, `VI`, `VII`) with what each one means and the size it implies.

One thing the label never carries: **fuel**. Only **K G B F O A M** are scoopable — brown dwarfs,
protostars, carbon stars and every remnant will leave you dry, and each card says which it is.

A `StarType` the glossary has never heard of is **surfaced, not swallowed** (`summary.unlisted`).
Frontier can add a class; a tab that quietly dropped it would be wrong rather than visibly
incomplete.

## Canon Codex
A curated in-fiction field guide to the things worth flying to, in six selectable categories
(`canon.py` → `/api/canon`):

| Category | Covers |
|---|---|
| **◈ Guardian** | Ancient Ruins (Alpha/Beta/Gamma layouts, obelisks, relic towers, cairns), Guardian Structures (the shape-named sites, pylon→terminal→blueprint loop), Beacons & Ancient Keys, the artefact/material tables, and the Guardian↔Raxxla thread |
| **⬡ Thargoid** | Current war state (all eight Titans dead — Cocijo over Sol, 18 Dec 3310), vessel classes (Scouts, Cyclops→Hydra, Orthrus, Glaive/Scythe), barnacles & Meta-Alloys, structures/spires, and ammonia worlds as the Thargoid signature |
| **★ Stellar Objects** | *What a thing is.* Grouped by kind (stars → worlds → gas giants → landmark, not source order): black holes, neutron stars (×4 jet cone), white dwarfs (×1.5) and their rarer metal-polluted/variable subtype, Wolf-Rayets, carbon & S-type (zirconium) stars, protostars, brown dwarfs, **Earth-like World / Water World / Ammonia World as tabbed cards** (Any / Terraformable / Multiple / Multiple Terraformable — see below), **Terraformable Metal-Rich** and **Terraformable Ammonia World** (a genuine anomaly against the game's own documented candidate list, not just rare), ammonia's sibling gas giants **with life**, helium & helium-rich gas giants, water giants, **Green Gas Giant** (a rendering bug, not a body class — 65 reported galaxy-wide, confirmed either by the community catalogue or your own codex), and Sagittarius A* / the Landscape Signal |
| **◎ Notable Sights** | *How a thing is arranged*, not what it is — worlds in moon slots, worlds mutually orbiting other habitable-quality worlds, ringed atmospheric worlds, rings on collapsed stars, landable rare atmospheres, high-g surfaces, and bodies racing a dead star. Every entry here delegates to a `rarity_detectors` category and nothing else. See below |
| **✺ Deep Sky** | Not a body at all — nebulae, Notable Stellar Phenomena, Mystery & Xenology, and historical/memorial sites, cross-referenced from the cached GEC (edastro.com) catalogue rather than derived from scan data |
| **⬢ Gathering Sites** | Named, repeatable material farms with real coordinates: Dav's Hope, the Jameson crash site, crystalline shards, brain trees, bark mounds, HGEs, and Guardian sites as a mat source |

**Green Gas Giant used to appear on both Stellar Objects and Notable Sights** as two near-identical
entries — one matching the community catalogue by system name, the other matching your own codex.
They're now one Stellar Objects entry whose `match` is `{"kind": "any", "specs": [...]}`, checking
both ways at once. `helium_giants` and `water_giant` moved the other direction, out of Notable
Sights and into Stellar Objects — they're body classes (`PlanetClass`), not configurations, so they
never belonged in the detector-only category.

**Two Gathering Sites bugs, both "a detector that can never fire on the real thing"**: Crystalline
Shards matched `{"kind": "named", "names": ["Outotz LS-K d8-3"]}` — one hardcoded example system, so
every *other* Crystalline Shards find in the galaxy silently scored zero. Bark Mounds & Amphora Plants
matched `{"kind": "genus", "contains": "bark"}` alone, so an Amphora Plant with no Bark Mound anywhere
in the save never marked the card found despite being named in the title. Both now match by genus
(Crystalline Shards on its own substring; Bark Mounds & Amphora Plants as an `{"kind": "any"}` of the
two). See [tests/test_canon_materials.py](../tests/test_canon_materials.py).

**Earth-like World / Water World / Ammonia World are single tabbed cards**, not four (or more)
separate entries. Each shares one name/lore/find description with four independently-matched
subtabs — Any / Terraformable / Multiple / Multiple Terraformable — so you can compare "how many
ELWs have I found" against "how many are in multi-ELW systems" without leaving the card. The old
standalone "Twin Earths" Notable Sight was absorbed into the ELW card's Multiple subtab rather than
duplicated. `canon.catalog()` computes each subtab against its own `match` spec and unions their
hits for the card-level found/missing filter, so a tabbed card behaves exactly like a normal one to
every other part of the app. See `canon.py`'s `_resolve_facts`/subtabs handling and
`static/app.js`'s `canonTabbedEntryHtml`.

**Every "Rate" fact is computed live, not hardcoded.** A fact value containing the literal token
`{rate}` gets it substituted at request time from that entry's/subtab's own match count over the
commander's *current* total system count — recalculated on every `/api/canon` call. This replaced
~20 facts across the file that used to read "About 1 system in 3,400" as a frozen snapshot from
whatever save calibrated them, silently drifting wrong as the log grew. (One of these frozen numbers
was independently confirmed wrong before the fix even landed: a hand-typed "15 of 3,573" for
`world_pair` had double-counted a system with two separate findings — the live version reports the
correct 10 systems automatically.) Community-sourced stats that aren't about the commander's own log
at all — Green Gas Giant's "65 known galaxy-wide", the landable-atmosphere census below — stay as
plain text; there's no `total` for them to be a rate of.

**Two atmosphere-related dead-code bugs, both "reads a field that doesn't exist."** `rare_atmosphere`
and `extreme_temperature` read `body["atmosphere_type"]` and `body["surface_temperature"]` — the
actual parser fields are `atmosphere` and `temperature`, so both detectors silently scored zero
forever. `extreme_pressure` had no bug to fix because there was no `surface_pressure` field at all;
`parser.py` now captures the journal's `SurfacePressure`. Fixed and recalibrated against a real
5,890-planet save: the original "rare" atmosphere guess (neon/argon/sulphur dioxide) turned out to
be 6-8% of all planets — more common than water — and got replaced with the three types that
actually cleared the bar (silicate vapour, ammonia+oxygen, metallic vapour).

**Landability is the real rarity signal for several atmosphere types — not the gas itself.** A
galaxy-wide community journal census (u/TheRabbitman001, r/EliteDangerous) found that Silicate
Vapour is ~99% of Metal-Rich atmospheres in bulk but only ~0.2% of *those* are landable; landable
Ammonia-rich is ~10 known in the entire galaxy (rarer than Green Gas Giant's 65); landable Metallic
Vapour has **never been confirmed to exist at all**. Five new `landable_*` detectors track this,
gated on the journal's own `landable` flag rather than parsing "thin" vs "thick" out of the
atmosphere text. Confirmed against a real save: 0 of 3,567 landable bodies carry Ammonia-rich,
Metallic Vapour, or Silicate Vapour; exactly 3 each carry Water and Oxygen, matching the community's
own rarity ordering.

**`world_pair` — a real "same barycentre ≠ orbiting each other" bug, twice.** Grouping planets by
shared *immediate* Null barycentre id repeated a mistake this file already fixed for stars: a real
save has 5 planets nominally sharing one Null, 47-285 Ls apart with five different orbital periods —
ordinary hierarchical bookkeeping, not bodies orbiting each other. Fixed by requiring **matching
orbital periods** (the actual physical signature of mutual orbit — verified against real mass/radius
data that a genuine pair's semi-major-axis ratio matches its mass ratio to within 0.1%, per Kepler's
centre-of-mass balance). Second bug: a gas giant partner is *always* the dominant mass in such a
pair, so that same balance pushes the lighter world 27-130+ Ls out — real physics, just never the
tight, visually striking sight the detector exists to find. Gas giant partners are excluded
entirely, and only another ELW/WW/AW, or a **terraformable** HMC/Metal Rich/Rocky body, counts as a
qualifying partner — an ordinary (non-terraformable) one is no different from the routine HMC+HMC
pairs already excluded.

**Brain Tree / Crystalline Shards / Bark Mound / Amphora Plant are biological, not geological** — an
easy mistake, since the community (and this app, briefly) calls the shoot-for-materials mechanic
"geological". All four are Fungal Life genera: they appear in `genera_present`
(`Genus_Localised` from `SAASignalsFound`/`FSSBodySignals`), the same channel as Bacterium or Tussock,
confirmed by Brain Tree's own in-game HUD category (`hud_category=Biology` on Canonn's map tool). True
geological signals (Fumarole, Gas Vent, Lagrange Cloud) are a separate, inert, scan-only channel —
`geological_count` from FSS/DSS, and the specific type only from a `CodexEntry` once you're on the
surface (`geological_signals`, attributed per-body via the event's `BodyID`, confirmed live). See
[body_features.py](../body_features.py) and [rarity_detectors.py](../rarity_detectors.py).

**A body's exact material composition is known from the `Scan` event alone** — no DSS, no landing.
`parser.py` captures `Materials[]` (name + percent) into each body's `materials`, graded against the
real 28-element raw-material table (grades 1–4; there is **no Grade 5 raw material** — that's
Encoded/Manufactured materials, a separate pool, though the community still calls the rarest raw tier
"G5"). Per Canonn: whatever geological structure or harvestable organism ends up on a body, "the
materials which drop are the ones listed on the planet's details" — so this is exact, not a guess. The
System Info body list shows the highest-grade material found in the body's own composition.

**Volcanism does not reliably predict which fumarole/geyser chemistry a body will have** — checked
against real logs (`Volcanism` vs. the eventual `CodexEntry` name for the same `BodyID`) and 2 of 3
paired samples contradicted the naive assumption (a "metallic magma" and a "rocky magma" body both
produced *Sulphur Dioxide* sites). No prediction is shown; geology type stays confirmed-on-visit-only,
same as biology's Genus reveal.

### Deep Sky — the GEC categories that aren't a body

Nebulae, Notable Stellar Phenomena and the rest don't have a `PlanetClass` to match against — they're
communal knowledge about a *system*, sourced from the cached GEC scenic-sites import
(`scripts/import_gec_sites.py` → `catalog.db`). A new `{"kind": "poi_category"}` match spec
(and an `{"kind": "any"}` combinator for entries that span more than one GEC category, like
Historical + Memorials) cross-references your visited systems against the GEC's own `category`
field on each scenic site — the same field the Boxel Survey's `GEC_COLORS` map has always coloured
by, now surfaced as its own Codex tab too.

### Notable Sights — the one category computed from your log

Stellar Objects answers *"what is that thing?"* Notable Sights answers *"why is that arrangement
worth the fuel?"* — how close two bodies sit, how fast one goes round the other, what is wearing
rings it has no business wearing, which stars are still assembling. EDAstro/GEC tag these per body on their POI pages; here each is a
live query against your journals.

> **Every match, not the first six.** An entry's **Yours** row lists your nearest hits and used to stop
> at six with a dead `+8 more` label — and those eight systems never left the server, so the question
> the entry begs (*which* ones?) had no answer anywhere in the app. The chip is now a real toggle over
> the full list, with **⧉ copy all** beside it, since these names exist to be pasted into the in-game
> galaxy map search. Sending them all costs nothing: the largest entry in a 3,546-system save is 106
> systems and all 42 entries together come to 380 rows.

Every entry matches with `{"kind": "detector", "category": ...}`, which delegates to
`rarity_detectors`. **The thresholds live in exactly one place**, so a card's count and the ✦ Notable
chip on a system can never disagree. Adding a detector there and an entry here is all it takes to
grow the list.

The denominator is honest and *complete* for once — the checklist is finite and defined in code — so
the dashboard card shows a real percentage. It counts **kinds of sight on this app's list**, not
anything about the galaxy, and the card note says so.

> **The helium hint.** Every gas giant is mostly hydrogen and helium, so the *fraction* is the only way
> to see one sitting near the class boundary. Across **464 distinct gas giants** in a real log the median
> is **26.4%** helium and the maximum is **31.46%**, with **nothing above 32%** — that ceiling is where
> the game stops calling it a Sudarsky class and starts calling it helium-rich. Giants over 30% are
> flagged at weight 2: a pointer, not a prize, and 5 fire in that log. The community claim that these
> cluster by boxel is recorded as **unverified** — those 5 sit in 3 catalogue-named systems, far too few
> to test it. The gate matters: without *gas giant only*, this fired **431 times on icy and rocky
> bodies**, which routinely carry 85–98% helium atmospheres and mean something else entirely.

Every card's **Rate** fact is computed live from your own log (see `{rate}` above) rather than a
number frozen in this doc — check the app itself for current figures rather than this list, which
would only go stale the same way the old hardcoded facts did. As of writing, the Notable Sights are:

Fast Orbit · Close Orbit · Wide Ring · Ringed Star · Ringed Compact (a remnant wearing true rings) ·
Ringed Atmospheric World (ringed ELW/WW/AW — never landable, thick atmospheres block it) ·
A World in a Moon's Seat (ELW/WW/AW parented to a planet, not a star) ·
A World Orbiting a World (two habitable-quality worlds mutually orbiting each other) ·
Two Dead Stars (2+ black holes or neutron stars) ·
A Protostar and Its World (a T Tauri and a gas giant sharing a barycentre) ·
Stellar Nursery · High-G Landable ·
five **landable rare atmosphere** sights (Ammonia-rich, Metallic Vapour, Water, Oxygen, Silicate
Vapour) · **A World Racing a Dead Star** (see below).

**A World Racing a Dead Star** is the open hunt. A body orbiting a neutron star, black hole, or white
dwarf in under 24 hours — land on one and the star visibly tracks across the sky instead of hanging
fixed. The window is wider than the 10 h general fast-orbit rule because *the parent* is what makes
it a sight. Across the whole log, 33 bodies orbit a remnant and the fastest takes **389 hours**, so
nothing trips it yet. That zero is the feature: it is a target, not a gap in the data.

Moons don't count — the parent walk stops at a `Planet`, because a fast moon is orbiting its planet,
not the dead star.

**What makes it a hunting tool rather than a wiki:** every entry carries a `match` spec, so the card
reports *your* relationship to it — `✓ 6 in your log` with the nearest matching systems as clickable
chips, or `not found yet`. Matching runs against the parsed journal (star types, planet classes,
genera, alien materials, signals) and the Canonn catalogue (`poi_label` matches the catalogue's own
`entry_name`, so barnacles don't count as spires). Pure-local — no EDSM/Spansh calls. Entries with no
`match` spec are labelled `reference` rather than claiming a false zero. Filter by
Everything / You've found these / Still to find.

**Plan a run.** Categories with hand-authored *fixed* sites (currently Gathering Sites) get a
**⇢ Plan a run** control: pick a start (current system / Sol) and a jump range, and it builds a
nearest-neighbour tour of every site in the category via `/api/plan-route?source=canon` —
stops, total LY, estimated jumps, and per-leg distances, with each stop click-through to the system
modal and copy-to-clipboard for the galaxy-map search box. Categories describing a *class* of thing
("black holes") have no single place to fly to, so the control stays hidden for them. Coordinates
resolve from your own systems first, then an offline id64 decode — sites that can be placed nowhere
are reported as `unplaceable` rather than silently dropped.

---

## Notable-body chips
Spiral Sweep and Routes share one set of colour-coded badges for high-value bodies, with a
collapsible **ⓘ Chip legend** in each tab:

| Chip | Meaning | Source |
|---|---|---|
| `BIO` | Biological signals | journal `bio_total` · Spansh/route landmarks of an exobiology genus or organic structure |
| `GEO` | Geological signals present (count only — type unknown until you visit) | journal `geological_count` · Spansh/route landmarks of a vent type (Fumarole / Gas Vent / Geyser / Lava Spout) |
| `G5` | Brain Tree / Crystalline Shards on a body — **biological** genera, not geological, and the only two that guarantee a Grade 4 ("G5" colloquially) raw material | journal `genera_present` · Spansh/route landmark type |
| `HRV` | Bark Mound / Amphora Plant on a body — same shoot-for-materials mechanic, yield follows body composition instead of being guaranteed | journal `genera_present` · Spansh/route landmark type |
| `ELW` | Earth-like world | journal `earthlike_count` · Spansh subtype |
| `WW` | Water world | journal rare-planet · Spansh subtype |
| `AW` | Ammonia world | journal `ammonia_count` · Spansh subtype |
| `TERRA` | Terraformable **candidate** (not already terraformed) | journal `TerraformState` · Spansh `terraforming_state` |
| `NS` / `BH` / `WD` | Neutron star / Black hole / White dwarf | journal star type · Spansh subtype |
| `TG` / `GDN` / `NSP` | Recorded Thargoid / Guardian / notable-stellar-phenomena presence | journal surface signals (`FSSBodySignals`/`SAASignalsFound`), alien materials, non-human USS, phenomena signals · Spansh/route Guardian, Thargoid and Lagrange-cloud landmarks |
| `MINE` | A body with 15+ DSS-probed planetary mining locations (Rhino SRV surface mining, ~Sept 2026) | journal `mining_location_count` (`SAASignalsFound`'s `$PlanetaryMiningLocation_Name;` signal) · Spansh, if/when its dump backfills the same signal |

Both filter menus carry a **Thargoid / Guardian / phenomena** option that matches any of the
`TG`/`GDN`/`NSP` trio. Tags are derived with **zero extra network cost**: from your journal roll-up
(authoritative for anything you've scanned) unioned with the bodies already present in the Spansh
sphere response (sweep) or the route export (routes). See [body_features.py](../body_features.py).
Because unvisited-system tags come from Spansh, they populate on the next fresh **Build sweep** —
sphere caches built before this feature only carry journal-derived tags until rebuilt.

**Landmarks are not all biology.** Spansh's per-body `landmarks` array is Canonn's entire surface-POI
catalogue — exobiology genera sit in it next to fumaroles, Guardian structures, tourist beacons and
surface stations. Each landmark is classified by its `type` (`_BIO_LANDMARKS` / `_GEO_LANDMARKS` /
`_PHENOMENA_LANDMARKS` in `body_features.py`); an unrecognised type earns **no** chip, because a
missing chip costs you nothing while a wrong one sends you flying to a vent. Sphere caches store only
the derived tag list, not the bodies, so an index built before this classification existed cannot be
recomputed offline — `sweep.FEATURE_SCHEMA_VERSION` marks those, their untrustworthy `bio` tag is
dropped on read, and the cache line says **"BIO from Spansh suppressed (old cache)"** until you
**Refresh from network**. Journal-derived tags are never affected.

## Lighthouse

The front page: everything between you and your squad on [raxxla.app](https://raxxla.app). Connect with a one-time code from
raxxla.app/hunter.

**Illuminate** checks for orders and sends everything new in one go: faction, profile, wanted systems, and the war score and your
bonds for each job. The lighthouse lights up as each one lands, and what fails stays dark. Your notes, deposits and location go only
where you ticked them the last time. A system you delivered on a survey contract is left for you to send.

To choose piece by piece instead: **Check for orders** asks the site once, says **Checking…** while it does, and then what is new. Each block
says whether it is up to date, and shows what would go before anything goes.

- **Squad Faction:** how many of its systems you have newer numbers for. **Send automatically** sends them as you fly. The
  faction, the squad's systems, sightings of its contacts and your place for distances can go by themselves, and each starts off. The leader sets the faction under Squad Settings on the site.
- **My Profile:** ship, carrier name, ranks and career, and where you are only if you tick it. Hunter keeps a copy of what you
  sent, so it can say what has changed since: *Changed: ship, career numbers.*
- **My Jobs:** for each job, the war as you last saw it, what you added to it, what is ready to send and what you still hold. What you cashed in earlier in
  the same war counts, up to 7 days before the job was posted. A job can pay ship and
  on-foot bonds differently, take only one of them, or name the station to cash in at. The card says so, and a cash-in that does
  not count says why. When one cash-in has both kinds, Hunter splits it by what the kills were worth, which is an estimate.
  **Send my bonds** sends the cash-ins you tick. They count on the job at once, with no screenshot. The client approves the pay.
- **Squad Systems:** kept up to date as you fly if you switch that on, otherwise by **Illuminate**; **Show distances from me** lets you sort them by distance on the website. One row per system, with what you have of each thing asked for. **New data** means your scans there have
  changed since you sent them, not just that you have been back.

See [lighthouse.md](lighthouse.md).

## The system modal
Clicking any system row anywhere opens a modal, which shares the System Info tab's render helpers so
it shows the same depth:
1. **Your journal data** (if visited) — a stat grid (distance, visits, FSS state, first-discovery,
   biology, body/star tallies), the same **Signals in system** panel as the tab, and the full
   **Bodies** list with rings, physical stats and per-genus biology.
2. **EDSM cross-reference** — coords, allegiance, population, primary star, known discoverers (your name highlighted **★**), body count.
3. **Spansh — biology & signals** — body coverage, bio/geo signal totals, genera, est. scan/mapping value, landmark value, per-body **signal sources** with **★ yours** discovery flags.

### Signal filtering
The raw `FSSSignalDiscovered` stream is mostly fleet-carrier churn. Signals are **deduped** (they
append on every visit) and **classified** by category and interest. Named exploration POI are matched on the signal *name* (only
for non-carrier/station signals, so a carrier called "…Beacon" isn't promoted):

- **High** — Nav / Tourist / Compromised / Visitor Beacons, **Listening Posts**, **Generation Ships**, **Notable Stellar Phenomena**, non-human (Thargoid/Guardian, by USS type *or* name), Anomaly USS, Titans, Codex
- **Medium** — Comms / Colonisation Beacons, **wreckage / crash sites**, Installations, Megaships, construction sites, combat-aftermath USS, any *unrecognised* signal type (so nothing novel gets hidden), and **named `Generic`-type signals** — the game dumps one-off named objects (FNS tribute ships, rescue ships, memorials, an "Ancient probe", …) under the same catch-all `Generic` SignalType as truly anonymous blips; a real signal name now promotes it out of noise instead of hiding it next to carriers
- **Low** — Fleet/Squadron Carriers, Resource Extraction, Conflict Zones, all Stations, *unnamed* Generic, mundane USS

The interest level feeds the popup's "useful of total" count and the scoring; it no longer decides what
System Info shows. `systemSignalGroups()` in `app.js` sorts signals into the groups listed under
[System Info](#system-info) by category (`SIG_CATEGORY_GROUP`).

Signals are deduped by *identity* (`signals.collapse`), keeping the first and latest sighting. Carriers
are keyed off their trailing ID rather than their full display name, since the same carrier can log as
either `"N4N-P5P"` or `"THE TEAPOT N4N-P5P"` depending on when it was scanned (dash-ID format for
Fleet Carriers, bare/`"NAME | ID"` format for Squadron Carriers) — both collapse to one row, keeping
whichever name is fuller.
