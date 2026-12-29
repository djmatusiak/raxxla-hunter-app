# Resource export format, version 2

For anything that reads the .zip from **System Info → Resource export** (first of all Lighthouse, the sales site).
Made by [system_export.py](../system_export.py). The zip is the only link between the two: Hunter knows nothing about
clients, prices to them or payment.

## Rules for a reader

1. Check `format` is `raxxla-hunter/system-resources` and `version` is one you know. Refuse anything else.
2. Build the report from `data.json`. The pictures and .csv files are for people to download.
3. **Everything outside `preview/` is private until the client has paid.** Show unpaid clients only what's in `preview/`.
   Never make your own preview by hiding fields of the full version.
4. A system is `system.address`. Importing the same one again replaces it. A deposit or marked picture keeps its `id`
   from one export to the next, even if it's renamed.
5. A section that wasn't switched on is **missing**. One that is there but empty has nothing in it.
6. All text was typed by a person or came from the game. Escape it.
7. Take pictures only from the paths `data.json` names. They sit in `deposits/` and `pictures/`.

## What's in the zip

| Path | What it is |
|---|---|
| `data.json` | The full version, described below |
| `map.png` | The whole report as one tall picture |
| `places.csv` | The ranked list |
| `deposits.csv`, `biology.csv`, `materials.csv`, `notes.csv` | One per section, when it has something. `survey` has none |
| `deposits/*.png` | Outline and rig layout of each deposit that has one |
| `pictures/*.jpg` | Marked ring and planet screenshots |
| `preview/data.json`, `preview/places.csv`, `preview/preview.png` | The version that's safe before payment |

A zip saved as **Preview** has just those last three, without the folder. Its `detail` is `preview`.

## data.json, full version

Distances are in light seconds (`_ls`), light years (`_ly`) or metres (`_m`). Dates are UTC. `body` is a full name
(`HIP 14480 B 4`) and `name` the short one (`B 4`). Anything unknown is `null`.

| Field | What it holds |
|---|---|
| `format`, `version`, `detail` | `detail` is `full` or `preview` |
| `exported_on`, `surveyor`, `priced_on` | `priced_on`: the oldest of the average prices used |
| `system` | `name`, `address`, `position` [x, y, z], `from_sol_ly`, `body_count`, `all_bodies_found` |
| `counts` | How many places are `proven`, `detected`, `possible`, `tried` |
| `minerals[]` | Totals for the system: `name`, `price` (Cr per t), `places`, `tons` |
| `places[]` | Where to mine, best first (below) |
| `map[]` | Every star, planet and moon: `id`, `name`, `star`, `type`, `distance_ls`, `radius_m`, `orbits` (the planet's `id`), `around` (the star's `id`), `ranks[]` (which `places` are there) |

**`places[]`**: `rank`, `kind` (`planet` or `ring`), `body`, `name`, `type`, `label`, `why` (a sentence), `minerals[]`
(`name`, `tons` mined, `hotspots`, `price`), `locations` (mining locations), `gravity_g`, `distance_ls`, `volcanism`,
`reserve`, `last_visit`, `mapped_deposits`, `deposits[]`.

`label` is how sure it is: **proven** (ore was refined there), **detected** (a probe or scan named the mineral),
**possible** (minerals unknown) or **tried** (nothing came out).

**`places[].deposits[]`**, only the ones picked for this export:

| Field | What it holds |
|---|---|
| `id` | Stays the same between exports |
| `name`, `location_no` | |
| `lat`, `lon` | Where the deposit is |
| `span_m`, `area_m2` | Size, when it was outlined |
| `rigs[]` | [lat, lon] for each rig, at least 80 m apart. A rig drops 8 m behind the Rhino's nose |
| `outline` | The shape, or `null` |
| `picture` | Path of its picture in the zip, or `null` |
| `survey` | Any of `mineral`, `density`, `amount`, `surveyed_on`, `landing`, `hazards` |
| `tons` | {mineral: tons mined there} |

**`outline`** is ready to draw. Every point is [metres east, metres north] of `origin` [lat, lon], so flip the second
one for a screen, where y runs down:

- `points[]`: the edge, closed from last to first. `holes[]`: gaps inside it, each a list of points.
- `rigs[]`: the same rigs as above, in these metres, in the same order.
- `doubts[]`: sentences to show beside it, such as `size not confirmed`. Empty when it checked out.

### Sections

| Field | What it holds |
|---|---|
| `biology[]` | `body`, `name`, `found[]` (`name`, `status`: `sampled`, `seen` or `probe only`, `value` in Cr), `unidentified` |
| `materials[]` | `body`, `name`, `geological_sites`, `rigs`, `rocks`, `rigs_per_100_t`, `suspected[]` |
| `notes[]` | `body`, `name`, `text` |
| `pictures[]` | `id`, `body`, `name`, `title`, `file` (path in the zip), `marks[]` |

| `survey` | The whole system: every star and planet, and what to pin on a 3D planet (below) |

**`survey`** is the same document a squad gets ([lighthouse.md](lighthouse.md)), without `exported_at`: `format`
(`raxxla-hunter/system-survey`), `version`, `system`, `bodies[]` and `sites[]`. Hotspots per ring are in `bodies[].rings[]`.
Body notes are in it only when `notes` is switched on too. It adds **`pins[]`**: `body`, `kind`, `name`, `lat`, `lon`,
and `ship` (true) when that is where the ship stood, not the thing itself.

- `kind` is `settlement`, `biology`, `geology`, `guardian`, `thargoid`, `phenomena`, `site` or `landing`. More may come.
- The game gives coordinates only for settlements you came near, things you logged in the codex on foot or by SRV, and
  places you landed. Everything else a scan finds is a count on its body, and ring hotspots have no position at all.
- Saved deposits aren't in it: they're in `places[].deposits[]`. A landing within 3 km of a deposit that wasn't picked is left
  out, so that deposit still leaves no trace.

- **Materials found**: `rigs` {name: how many} came up with the ore, `rocks` {name: how many} was shot from rocks and
  crystals. **`suspected[]`** (`name`, `percent`, `grade` 1–4) is only what the planet scan says, minus what was already
  found in `rocks`. It doesn't predict what rigs bring up, so never mix the two.
- **Marks** have `x`, `y`, `kind` (`hotspot`, `location`, `biology`, `geology`, `other`) and `label`. They're already drawn on
  the picture. `x` and `y` run from 0 to 1 across the screenshot itself, which sits in the .jpg below an 84-pixel title
  strip and above a 52-pixel key.

## data.json, preview version

`format`, `version`, `detail`, `exported_on`, `surveyor`, `priced_on`, `counts`, `minerals[]`, `from_sol` (a range), `full_adds[]` (which
sections the full version has) and `places[]` with only `rank`, `kind`, `label`, `type`, `why`, up to three `minerals[]`,
`mapped_deposits` (a count) and ranges for `locations`, `gravity` and `distance`. No names, coordinates, map or ids.
Tons are exact.

## Versions

- **2, added 2026-12-28**: the `survey` section. A reader that doesn't know it can ignore it.
- **2** (2026-12-27): deposits gained `id`, `outline` and `picture`; marked pictures gained `id`; `preview/` was added.
  `materials[]` swapped `collected` and `ground` for `rigs`, `rocks`, `rigs_per_100_t` and `suspected`.
  `deposits.csv` has separate latitude and longitude columns for each rig.
- **1** (2026-12-26): first version.
