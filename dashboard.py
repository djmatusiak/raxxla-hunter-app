"""Collection ledger — what you have, what's missing, and what's nearest.

The organising idea: **the to-do list is the gap in the collection.** Rather than
keeping "found" and "still to find" in separate places, every category reports
`have / of` plus the nearest thing you haven't got. The unfound rows *are* the
worklist, so there is nothing to keep in sync.

Honesty rules this module exists to enforce:

* A category with no real denominator says so, rather than inventing one.
  Frontier ships no public list of every codex entry, so the codex reports
  entries and regions and explicitly carries ``total=None``.
* "Nearest" is measured from your current position when the journals know it,
  falling back to Sol — and says which it used.
* Counts of *your* things come from the journals; denominators come from
  community catalogs. Never conflate the two: absence from a catalog means the
  catalog lacks it, not that the galaxy does.

Pure-local. Every number here is a journal read or a catalog join.
"""

from __future__ import annotations

import math

import claims
import ggg_predict

import bio_values
import parser as parser_mod
import canon
import canonn
import lore
import system_channels


def _dist(a, b) -> float | None:
    if not a or not b or len(a) != 3 or len(b) != 3:
        return None
    return math.dist(a, b)


def _origin(systems: dict, current: str | None) -> tuple[list | None, str]:
    """Measure from where you are; fall back to Sol and say so."""
    rec = systems.get(current or "")
    if rec and rec.get("star_pos"):
        return rec["star_pos"], current
    return [0.0, 0.0, 0.0], "Sol"


def _nearest_missing(items, origin, origin_name="you") -> dict | None:
    """Closest not-yet-collected item — and how that distance was measured.

    Catalogs differ in what they carry. Some rows have a real position, some
    only a distance from Sol, some nothing at all. Rather than silently mixing
    those, prefer true 3D distance and fall back to Sol-distance, reporting
    which was used. A number whose meaning is ambiguous is worse than none.
    """
    best = None
    for it in items:
        if it.get("visited"):
            continue
        d = _dist(it.get("star_pos"), origin)
        basis = f"from {origin_name}"
        approx = bool(it.get("pos_approx"))
        if d is None:
            d = it.get("dist_from_sol")
            basis, approx = "from Sol", True
        if d is None:
            continue
        if best is None or d < best["distance"]:
            best = {"name": it.get("name") or it.get("system") or "?",
                    "system": it.get("system") or it.get("name"),
                    "distance": round(d), "basis": basis, "approx": approx}
    return best


# What kind of denominator a category has. This distinction matters more than it
# looks: a community catalog only records what somebody bothered to *report*.
# Years of commanders found things and never submitted them, and that data lives
# with Frontier alone. So "0 of 65 green gas giants" does not mean 65 exist — it
# means 65 were reported. Presenting a reported floor as a total is the same
# class of lie as inventing a number outright.
COMPLETE = "complete"     # the set is genuinely finite and fully known
REPORTED = "reported"     # a community floor — the real total is unknowable
NONE = "none"             # no denominator at all


def _card(key, label, have, total, *, tab, kind=COMPLETE, note=None,
          nearest=None, detail=None) -> dict:
    """One ledger row. `total=None` means no honest denominator exists."""
    return {
        "key": key,
        "label": label,
        "have": have,
        "total": total,                       # None => unknowable, not zero
        "denominator": (NONE if total is None else kind),
        # A percentage of a reported floor would overstate your progress, so
        # only compute one where the set is genuinely complete.
        "pct": (round(100 * have / total) if total and kind == COMPLETE else None),
        "tab": tab,                           # where clicking through goes
        "note": note,
        "nearest_missing": nearest,
        "detail": detail or {},
    }


def build(data: dict, bio_log: dict | None = None) -> dict:
    """Assemble the ledger. `bio_log` is the /api/biology/log payload, passed in
    rather than recomputed so the dashboard costs one parse, not two."""
    systems = data.get("systems") or {}
    origin, origin_name = _origin(systems, data.get("current_system"))
    cards = []

    # --- Biology -----------------------------------------------------------
    # Denominator is the species table the value estimator already ships.
    bio = bio_log or {}
    totals = bio.get("totals") or {}
    left_behind = sum(1 for b in (bio.get("bodies") or []) if b.get("left_behind"))
    # Denominator is the union of the shipped species table and anything you've
    # analysed that it doesn't list — so finding an unlisted species grows the
    # total rather than pushing you over 100%. Must match rows("biology").
    mine_species = {s.get("species") for s in (bio.get("by_species") or []) if s.get("species")}
    species_known = set(getattr(bio_values, "SPECIES_VALUE", {}) or {}) | mine_species
    # Elite logs biology per galactic REGION, so a galaxy-wide species count
    # hides the question that actually plans a trip: what have I not found
    # *here*? The card stays galaxy-wide (that's its denominator) but carries the
    # region spread, and the tab behind it groups by region.
    by_region = bio.get("by_region") or []
    cards.append(_card(
        "biology", "Biology", len(mine_species), len(species_known) or None,
        tab="biolog",
        note="species analysed, of every species we know exists — Elite logs "
             "these per galactic region, so group by Regions to see what's "
             "missing where you are",
        detail={"genera": totals.get("genera", 0), "regions": len(by_region),
                "left_behind_bodies": left_behind,
                "unclaimed_value": totals.get("value_unclaimed", 0),
                # Different from unclaimed_value above: that's samples never
                # finished analysing; this is completed Analyse scans still
                # sitting in your ship, not yet sold at a Vista Genomics
                # terminal — the number that actually vanishes on death.
                "unsold_value": data.get("unsold_organic_value", 0)}))

    # --- Codex -------------------------------------------------------------
    # No public list of every possible entry exists, so there is no denominator
    # to report. What the game itself refuses to show — a lifetime total across
    # regions rather than per-region — we can.
    entries = data.get("codex_entries") or []
    regions = {e.get("region") for e in entries if e.get("region")}
    cards.append(_card(
        "codex", "Codex", len(entries), None, tab="codex",
        note="no galaxy-wide total is published — regions are the game's own unit",
        detail={"regions": len(regions),
                "new_to_you": sum(1 for e in entries if e.get("is_new"))}))

    # --- Green Gas Giants --------------------------------------------------
    ggg = canonn.green_gas_giants(systems, data.get("codex_entries"))
    ggg_pts = [{"visited": g["visited"], "star_pos": g.get("star_pos"),
                "pos_approx": g.get("pos_approx"), "dist_from_sol": g.get("dist_from_sol"),
                "name": g.get("community_name") or g["body"], "system": g["system"]}
               for g in ggg]
    cards.append(_card(
        "green_giants", "Green gas giants",
        sum(1 for g in ggg if g["visited"]), len(ggg) or None, tab="codex",
        kind=REPORTED,
        note="a rendering bug, not a body class — but the codex fires when you "
             "FSS one, so your own finds count too. "
             + ("65 is what commanders reported; the real number is known only to Frontier"
                if any(g.get("number") for g in ggg) else "The list of the ones reported so far is at edGGG (see Credits)"),
        nearest=_nearest_missing(ggg_pts, origin, origin_name)))

    # --- Notable sights -----------------------------------------------------
    # An honestly COMPLETE denominator, unusually: the set of arrangements this
    # app can detect is finite and defined in rarity_detectors. So "9 of 10" is a
    # claim about *this checklist*, not about the galaxy, and the note says so
    # plainly — same discipline as the green-gas-giant floor above.
    sights = canon.catalog(systems, "sights")["entries"]["sights"]
    sight_ids = {s["id"] for s in sights}
    # The catalog() call above already scanned every system for firing
    # detectors; re-scanning here to count the flagged ones doubled the most
    # expensive step in the build for an answer we were already holding.
    detector_cats = canon.detector_cats(systems)
    flagged = sum(1 for name in systems
                  if sight_ids & detector_cats.get(name, frozenset()))
    cards.append(_card(
        "sights", "Notable sights", sum(1 for s in sights if s["you"]["count"] > 0),
        len(sights) or None, tab="canon",
        note="kinds of striking arrangement on this app's checklist — a finite "
             "list of things to look for, not a count of what the galaxy holds",
        detail={"systems_flagged": flagged,
                "still_to_find": [s["name"] for s in sights if s["you"]["count"] == 0]}))

    # --- Xeno sites (Guardian / Thargoid) ----------------------------------
    xeno = canonn.xeno_catalog(systems)
    cards.append(_card(
        "xeno", "Guardian & Thargoid sites",
        sum(1 for x in xeno if x.get("visited")), len(xeno) or None, tab="poi",
        kind=REPORTED,
        note="what Canonn has catalogued — a floor, not the galaxy's total",
        nearest=_nearest_missing(xeno, origin, origin_name)))

    # --- Community POI systems --------------------------------------------
    poi = canonn.catalog_systems(systems)
    cards.append(_card(
        "poi", "Catalogued POI systems",
        sum(1 for p in poi if p.get("visited")), len(poi) or None, tab="poi",
        kind=REPORTED,
        note="what Canonn and the GEC have catalogued — a floor, not a total",
        nearest=_nearest_missing(poi, origin, origin_name)))

    # --- Lore & breadcrumbs -------------------------------------------------
    # Previously stranded in its own tab and, in the owner's words, forgotten.
    # It has a real denominator, so it belongs on the ledger like anything else.
    lore_names = [n for (n, _note) in lore.OLD_WORLDS_CLUSTER] + \
                 [n for (n, _note) in lore.OTHER_LORE_SYSTEMS]
    lore_items = []
    for n in lore_names:
        rec = systems.get(n)
        lore_items.append({
            "name": n, "system": n,
            "visited": bool(rec and (rec.get("visits", 0) > 0
                                     or rec.get("in_visited_cache"))),
            "star_pos": (rec or {}).get("star_pos"),
        })
    cards.append(_card(
        "lore", "Lore systems", sum(1 for x in lore_items if x["visited"]),
        len(lore_items) or None, tab="raxxla",
        note="Old Worlds cluster + other in-fiction systems",
        nearest=_nearest_missing(lore_items, origin, origin_name)))

    # --- Your own exploration ledger ---------------------------------------
    # No denominator: the galaxy's total is 400 billion. Reported as facts.
    first_disc = sum(1 for r in systems.values() if r.get("first_discovery") is True)
    unsold_disc = sum(r.get("unsold_first_disc_bodies", 0) for r in systems.values())
    unsold_map = sum(r.get("unsold_first_mapped_bodies", 0) for r in systems.values())
    unsold_expl_value = sum(r.get("unsold_value", 0) for r in systems.values())
    cards.append(_card(
        "firsts", "Your first discoveries", first_disc, None, tab="frontier",
        note="systems where nobody had claimed the arrival star",
        detail={"unsold_first_scan_bodies": unsold_disc,
                "unsold_first_mapped_bodies": unsold_map,
                "unsold_value": unsold_expl_value}))

    return {
        "origin": {"name": origin_name, "star_pos": origin,
                   "is_current": origin_name == data.get("current_system")},
        "cards": cards,
    }


# ---------------------------------------------------------------------------
# Row detail
# ---------------------------------------------------------------------------
# A card that says "0 of 65" has to be able to show you the 65. Several of these
# categories have no tab of their own — green gas giants and first discoveries
# exist nowhere else in the app — so linking a card to the nearest plausible tab
# showed data it had not promised. Each category returns its rows here instead,
# in one shape the table renderer can sort generically.
#
# Row shape: {name, system, have, star_pos, dist_from_sol, note, approx, extra{}}

def _row(name, system, have, *, star_pos=None, dist=None, note=None,
         approx=False, **extra) -> dict:
    return {"name": name, "system": system, "have": bool(have),
            "star_pos": star_pos, "dist_from_sol": dist, "note": note,
            "approx": approx, "extra": extra}


def rows(key: str, data: dict, bio_log: dict | None = None) -> list[dict]:
    """Every item in a category, collected or not."""
    systems = data.get("systems") or {}

    # Catalogues carry different things: some a position, some only a distance
    # from Sol, some just a name. Resolve both from our own systems map where we
    # can, so every list is sortable by distance rather than silently no-oping.
    by_norm = {(n or "").strip().upper(): r for n, r in systems.items()}

    def locate(name, pos=None, dist=None):
        rec = by_norm.get((name or "").strip().upper())
        pos = pos or (rec or {}).get("star_pos")
        if dist is None:
            dist = (rec or {}).get("dist_from_sol")
        if dist is None and pos and len(pos) == 3:
            dist = round(math.dist(pos, (0, 0, 0)), 1)
        return pos, dist

    if key == "green_giants":
        return [_row(g.get("community_name") or g["body"], g["system"], g["visited"],
                     star_pos=g.get("star_pos"), dist=g.get("dist_from_sol"),
                     approx=bool(g.get("pos_approx")),
                     note=g.get("ggg_class"),
                     discovered_by=g.get("discovered_by"),
                     discovered=g.get("discovered_date"), number=g.get("number"))
                for g in canonn.green_gas_giants(systems)]

    if key == "sights":
        # One row per *kind* of sight, not per body: the checklist is the thing
        # being tracked. A row's location is its nearest known example, so an
        # unfound kind honestly has none.
        out = []
        for s in canon.catalog(systems, "sights")["entries"]["sights"]:
            you = s["you"]
            example = (you["nearest"] or [{}])[0].get("name")
            pos, dist = locate(example)
            out.append(_row(s["name"], example, you["count"] > 0,
                            star_pos=pos, dist=dist, note=s["subtitle"],
                            count=you["count"], rarity=s["rarity"]))
        return out

    if key == "lore":
        # Journal-only, like every other row here — no fallback to a
        # hand-typed distance. A system this app hasn't seen (in your logs
        # or the EDSM cache /api/lore has already resolved) has no position
        # yet, and says so rather than guessing.
        out = []
        for nm, note in (lore.OLD_WORLDS_CLUSTER + lore.OTHER_LORE_SYSTEMS):
            rec = systems.get(nm)
            out.append(_row(nm, nm,
                            bool(rec and (rec.get("visits", 0) > 0
                                          or rec.get("in_visited_cache"))),
                            star_pos=(rec or {}).get("star_pos"),
                            dist=(rec or {}).get("dist_from_sol"), note=note))
        return out

    if key == "xeno":
        return [_row(x.get("entry_name") or x.get("site_type") or "site",
                     x.get("system"), x.get("visited"),
                     dist=x.get("dist_from_sol"), approx=True,
                     note=x.get("category"), body=x.get("body"))
                for x in canonn.xeno_catalog(systems)]

    if key == "poi":
        out = []
        for p in canonn.catalog_systems(systems):
            pos, dist = locate(p.get("name"), p.get("star_pos"))
            out.append(_row(p.get("name"), p.get("name"), p.get("visited"),
                            star_pos=pos, dist=dist,
                            # A catalogue position is a boxel-centre id64 decode
                            # unless we have been there ourselves.
                            approx=not (systems.get(p.get("name")) or {}).get("star_pos"),
                            note=", ".join(p.get("kinds") or []),
                            # The community rating — surfaced as its own fields so
                            # the UI renders stars, not a raw "stars 4.9" chip,
                            # and the list can lead with what's worth the detour.
                            stars=p.get("best_stars"), rare=p.get("rare"),
                            pois=p.get("poi_count")))
        # Best-rated first by default: the catalogue's whole value is its verdict.
        out.sort(key=lambda r: (r["extra"].get("stars") or 0), reverse=True)
        return out

    if key == "firsts":
        # Systems where nobody had claimed the arrival star when you arrived.
        out = []
        for nm, r in systems.items():
            if r.get("first_discovery") is not True:
                continue
            out.append(_row(nm, nm, True, star_pos=r.get("star_pos"),
                            dist=r.get("dist_from_sol"),
                            note=("%d planets unsold" % r.get("unsold_first_disc_bodies", 0)
                                  if r.get("unsold_first_disc_bodies") else None),
                            bodies=r.get("first_disc_bodies", 0),
                            mapped=r.get("first_mapped_bodies", 0),
                            unsold=r.get("unsold_first_disc_bodies", 0)))
        return out

    if key == "biology":
        # Enumerate the WHOLE species table, not just what you've analysed.
        # The card reads "61 of 98"; a detail list containing only your 61 could
        # never show the 37 you have never found — which is the one thing a
        # collection ledger exists to tell you.
        bio = bio_log or {}
        mine = {s.get("species"): s for s in (bio.get("by_species") or [])}
        out = []
        for species, value in sorted(getattr(bio_values, "SPECIES_VALUE", {}).items()):
            got = mine.get(species)
            near = (got or {}).get("nearest") or ""
            npos, ndist = locate(near, dist=(got or {}).get("nearest_dist"))
            out.append(_row(species, near, bool(got),
                            star_pos=npos, dist=ndist,
                            note=(got or {}).get("genus") or species.split(" ")[0],
                            bodies=(got or {}).get("bodies") or 0,
                            value=value))
        # Anything you have analysed that the value table doesn't list — keep it
        # visible rather than silently dropping a real find.
        for species, got in mine.items():
            if species not in getattr(bio_values, "SPECIES_VALUE", {}):
                out.append(_row(species, got.get("nearest") or "", True,
                                dist=got.get("nearest_dist"),
                                note=got.get("genus"), bodies=got.get("bodies") or 0,
                                unlisted=True))
        return out

    if key == "codex":
        out = []
        for e in (data.get("codex_entries") or []):
            pos, dist = locate(e.get("system"), dist=e.get("dist_from_sol"))
            out.append(_row(e.get("name"), e.get("system"), True,
                            star_pos=pos, dist=dist,
                            note=e.get("region"), category=e.get("category"),
                            is_new=e.get("is_new")))
        return out

    return []


_ANOMALY_CATEGORY_LABELS = {
    "hand_placed": "Hand-placed name",
    "phenomena": "Notable Stellar Phenomena",
    "nonhuman": "Non-human presence",
    "wanderer": "Wandering orbit",
    "eccentric_orbit": "Eccentric orbit",
    "listening_post": "Listening post",
    "ancient_probe": "Ancient probe",
    "ceremonial": "Ceremonial comms",
}


def anomaly_log(data: dict, origin=None) -> dict:
    """Every journaled system the ◈ anomaly channel flags as Raxxla-relevant,
    grouped by category. `system_channels._anomaly()` is the single
    definition of what counts — this just aggregates it across every system
    you've been to instead of scoring one at a time (routes/sweep/system-info
    all call `system_channels.scan()` the same way)."""
    systems = data.get("systems") or {}
    origin = list(origin) if origin else None
    rows = []
    by_category: dict[str, int] = {}
    for name, rec in systems.items():
        rep = system_channels.scan(name, rec)
        if rep.anomaly_score <= 0:
            continue
        pos = rec.get("star_pos")
        d = _dist(pos, origin)
        cats = sorted({f["category"] for f in rep.anomaly_findings})
        rows.append({
            "system": name,
            "star_pos": pos,
            "region": rec.get("region"),
            "dist_from_sol": rec.get("dist_from_sol"),
            "dist_from_here": round(d, 1) if d is not None else None,
            "score": rep.anomaly_score,
            "findings": rep.anomaly_findings,
            "categories": cats,
        })
        for cat in cats:
            by_category[cat] = by_category.get(cat, 0) + 1
    rows.sort(key=lambda r: -r["score"])
    return {
        "rows": rows,
        "by_category": [
            {"key": k, "label": _ANOMALY_CATEGORY_LABELS.get(k, k), "count": v}
            for k, v in sorted(by_category.items(), key=lambda kv: -kv[1])
        ],
    }


def biology_brief(data: dict, bio_log: dict | None = None) -> dict:
    """What's missing *where you are*, and what you last cashed in.

    The Biology card used to expand into all 100 species — a wall with a dead
    distance sort, duplicating what the Biology tab does properly. The card's job
    is the two questions the tab makes you go looking for: what's left in **this
    region**, and what did I just sell.

    "Left here" is measured against the **full known catalogue** (bio_conditions),
    not just what you've logged in other regions: species aren't region-locked, so
    anything in the zoo could turn up here. The list is what you personally have
    no record of in this region — not a claim about what's findable there, which
    nobody publishes.
    """
    bio = bio_log or {}
    loc = bio.get("current_region") or {}
    region = loc.get("region")
    here = next((r for r in (bio.get("by_region") or [])
                 if r["region"] == region), None)

    # Turn-ins, newest first. Two kinds land in one stream (`MultiSellExploration
    # Data` / `SellOrganicData`), and which is which is the interesting part.
    sales = sorted((data.get("sales") or []),
                   key=lambda s: s.get("timestamp") or "", reverse=True)[:8]

    return {
        "region": region,
        "region_source": loc.get("source"),
        "logged_here": (here or {}).get("species_count", 0),
        "left_behind_here": (here or {}).get("left_behind", 0),
        "unclaimed_here": (here or {}).get("value_unclaimed", 0),
        # The actionable list. Key must match app.py's region roll-up — a rename
        # here reads as "nothing missing" rather than failing, which is how this
        # silently returned [] for weeks after `elsewhere_not_here` became
        # `not_found_here`. tests/test_bio_region_contract.js now pins it.
        "missing_here": (here or {}).get("not_found_here", []),
        "missing_here_count": (here or {}).get("not_found_here_count", 0),
        "recent_sales": [{"timestamp": s.get("timestamp"), "kind": s.get("kind"),
                          "earnings": s.get("earnings", 0)} for s in sales],
        "note": ("Known species you have no record of in this region. Species "
                 "aren't region-locked, so any of them could turn up here — this "
                 "is what you haven't personally confirmed locally, not a count "
                 "of what occurs here; nobody publishes that."),
    }


def poi_brief(data: dict) -> dict:
    """The best-rated catalogued POIs you haven't been to, nearest first.

    The card used to expand into all 1,929 POI systems — a weaker copy of the
    Catalogued POI tab, which sorts by any column and carries each site's own
    rating and description. Duplicating a good table with a worse one is not
    worth a click, so the card answers the question the table's default view
    doesn't: *of the places the community rated highly, which are near me and
    still unvisited?*
    """
    systems = data.get("systems") or {}
    origin, origin_name = _origin(systems, data.get("current_system"))

    rated = []
    for p in canonn.catalog_pois(systems):
        if p.get("visited") or not p.get("stars"):
            continue
        d = _dist(p.get("star_pos"), origin)
        if d is None:
            continue
        rated.append({
            "system": p["system"], "label": p.get("label"),
            "detail": p.get("detail"), "stars": p.get("stars"),
            "rare": p.get("rare"), "kind_label": p.get("kind_label"),
            "distance": round(d), "approx": bool(p.get("pos_approx")),
        })

    # Nearest first among the genuinely well-rated, then let a strong rating pull
    # a slightly farther one up — a 4.8 at 900 ly beats a 2.5 at 500.
    rated.sort(key=lambda r: (r["distance"] / max(r["stars"], 0.1)))
    return {
        "origin": origin_name,
        "rated_total": len(rated),
        "nearest_rated": rated[:10],
        "note": ("Community-rated sites you haven't visited, ordered by distance "
                 "weighted against the rating. The full table sorts by any column."),
    }


def codex_matrix(data: dict) -> dict:
    """Codex entries as region x category — the view the game will not give you.

    In-game, the codex shows one region at a time and makes you back out to the
    galaxy map to switch, which is exactly why it is tedious to answer "how many
    have I got overall". The taxonomy here deliberately mirrors Frontier's own
    (Astronomical Bodies / Biological and Geological / Xenological) so the
    numbers are directly comparable to what the codex screen shows.

    Important limitation, surfaced rather than hidden: the in-game codex holds
    your *lifetime* discoveries, while this is built from journals only. Any era
    the journals do not cover is missing here — the same blind spot that loses
    pre-journal systems. Treat this as a floor, not a total.
    """
    entries = data.get("codex_entries") or []
    cats: list[str] = []
    by_region: dict[str, dict[str, int]] = {}
    for e in entries:
        region = e.get("region") or "Unknown region"
        cat = e.get("category") or "Uncategorised"
        if cat not in cats:
            cats.append(cat)
        by_region.setdefault(region, {})
        by_region[region][cat] = by_region[region].get(cat, 0) + 1

    cats.sort()
    rows = []
    for region, counts in by_region.items():
        rows.append({"region": region,
                     "counts": {c: counts.get(c, 0) for c in cats},
                     "total": sum(counts.values())})
    rows.sort(key=lambda r: -r["total"])
    return {
        "categories": cats,
        "regions": rows,
        "total": len(entries),
        "note": "Built from your journals. The in-game codex covers your whole "
                "playing history, so any pre-journal era is missing here — this "
                "is a floor, not a lifetime total.",
    }


# Every gas giant class the game generates. The community's green catalog only
# covers some of them, and a class with no catalogued green example means
# **nobody has ever found one** — the sharpest kind of target this app can name.
GAS_GIANT_CLASSES = [
    ("Sudarsky class I gas giant", "Class I"),
    ("Sudarsky class II gas giant", "Class II"),
    ("Sudarsky class III gas giant", "Class III"),
    ("Sudarsky class IV gas giant", "Class IV"),
    ("Sudarsky class V gas giant", "Class V"),
    ("Helium-rich gas giant", "Helium-Rich"),
    ("Helium gas giant", "Helium"),
    ("Water giant", "Water Giant"),
    ("Water giant with life", "Water Giant with Life"),
    ("Gas giant with water based life", "Water-Based Life"),
    ("Gas giant with ammonia based life", "Ammonia-Based Life"),
]


def green_class_frontier(data: dict) -> dict:
    """Gas giant classes with no catalogued green example anywhere.

    A green gas giant is a colour-algorithm bug rather than a body class, so in
    principle *any* class can turn up green. The community catalog covers seven
    classes; the rest have never had one reported. Finding a green in one of
    those would be a first of its kind, not merely a personal first — which is
    a materially different prize, and worth naming separately.

    Also reports how many of each class you have already scanned, since a class
    you fly past constantly is a more realistic target than one you never see.
    """
    catalogued = {g["ggg_class"] for g in canonn.green_gas_giants({})}

    mine: dict[str, int] = {}
    for rec in (data.get("systems") or {}).values():
        for b in (rec.get("bodies") or {}).values():
            pc = b.get("planet_class")
            if pc:
                mine[pc] = mine.get(pc, 0) + 1

    rows = []
    for journal_name, catalog_name in GAS_GIANT_CLASSES:
        rows.append({
            "class": catalog_name,
            "journal_class": journal_name,
            "green_known": catalog_name in catalogued,
            "you_scanned": mine.get(journal_name, 0),
        })
    # Without the community's list nothing can be called unreported.
    unclaimed = [r for r in rows if catalogued and not r["green_known"]]
    return {
        "classes": rows,
        "unclaimed": [r["class"] for r in unclaimed],
        "note": "Classes with no catalogued green example — a green one here "
                "would be the first ever reported of its kind. The cloud-ladder "
                "prediction barely reaches these: helium-rich and Class V only at "
                "the video's listed temperatures, the rest not at all — so mostly "
                "you have to look at it.",
    }


# The one gas giant class whose green variant produces NO codex entry. Every
# other class reports itself, so for those the codex has already answered the
# question. See the edGGG catalog notes: the water-based-life green codex slot
# is bugged and taken by the ammonia-based-life entry.
GREEN_SILENT_CLASS = "Gas giant with water based life"


# Journal planet_class -> the edGGG catalogue's class label.
_GGG_CLASS_MAP = {
    "sudarsky class i gas giant": "class i",
    "sudarsky class ii gas giant": "class ii",
    "sudarsky class iii gas giant": "class iii",
    "sudarsky class iv gas giant": "class iv",
    "sudarsky class v gas giant": "class v",
    "water giant": "water giant",
    "gas giant with water based life": "water-based life",
    "gas giant with ammonia based life": "ammonia-based life",
}


def green_temperature_neighbours(data: dict, limit: int = 25) -> dict:
    """Your gas giants ranked by how near their temperature sits to a **known**
    green giant of the same class.

    The research this rests on is narrower than "temperature matters": ongoing
    community work suggests green giants **with water-based life** may appear at
    *exactly* certain temperatures — not around them, at them. Two GGGs had been
    found this way as of Aug 2023 (Boelts QJ-Y d1-1149 5 and Thaileia PJ-O
    d7-74 D 3), by searching crowd-sourced databases for candidates whose
    discoverers never noticed or never reported them.

    Two consequences for how this is presented. The theory is about *exact*
    equality, so a near-miss is not weak evidence — it is no evidence. And it is
    about one class, so a tight delta on a Class I giant means nothing at all.
    Other classes are still listed, because the same trick is what you would use
    to check them, but nothing here treats them as candidates.

    It is emphatically **not** a match test, and this function will not call
    anything a match. It reports the delta in kelvin and lets you judge. Two
    reasons for that discipline:

    * The one true positive in a real save lands at **exactly 0.0000** — Blu Thua
      IS-B c13-6 2 against Rose Quartz, the same body in both datasets.
    * The nearest *other* pair is **0.0087 K** apart (LTT 5212 ABC 2 at 129.573
      against "Distant Wonder" at 129.582). A previous attempt here used a
      ±0.01 tolerance and duly reported that as an exact match. It is not one.

    And 15 of the catalogue's 65 temperatures are whole numbers, so some are
    plainly rounded by hand and cannot support exact comparison at all.
    """
    known = {}
    for g in canonn.green_gas_giants({}):
        temp = g.get("temperature_k")
        cls = (g.get("ggg_class") or "").lower()
        if temp is not None and cls:
            known.setdefault(cls, []).append(
                (temp, g.get("community_name") or g.get("system")))

    out = []
    for name, rec in (data.get("systems") or {}).items():
        for b in (rec.get("bodies") or {}).values():
            cls = _GGG_CLASS_MAP.get((b.get("planet_class") or "").lower())
            temp = b.get("temperature")
            if not cls or temp is None:
                continue
            for ktemp, klabel in known.get(cls, []):
                out.append({
                    "system": name, "body": b.get("name"),
                    "planet_class": b.get("planet_class"),
                    "temperature_k": temp,
                    "nearest_green": klabel,
                    "nearest_green_k": ktemp,
                    "delta_k": round(abs(temp - ktemp), 4),
                    "exact": abs(temp - ktemp) == 0.0,
                    "star_pos": rec.get("star_pos"),
                    "dist_from_sol": rec.get("dist_from_sol"),
                })
    out.sort(key=lambda r: r["delta_k"])
    return {
        "rows": out[:limit],
        "compared": len(out),
        "note": ("Distance in kelvin to a catalogued green giant of the same class. "
                 "A hint, never a test. The research is about **water-based-life** "
                 "giants appearing at EXACTLY certain temperatures — so a near-miss "
                 "is no evidence at all, and a tight delta on another class means "
                 "nothing. The only exact match in a real save is a body already in "
                 "the catalogue; the nearest other pair (0.0087 K) is a documented "
                 "false positive. 15 of 65 catalogue temperatures are whole numbers "
                 "and are plainly rounded."),
    }


def green_silent_zones(data: dict) -> dict:
    """Where a *future* green giant would arrive with no codex alert at all.

    The codex fires the first time you see a green giant of a given class in a
    given region. After that the pairing is spent: find a second Class II in the
    same region and the game says nothing, writes no journal event, and the find
    exists only in that class's in-game "Record Highest/Lowest in region" table.
    You would be tracking it yourself.

    So this answers a question the commander actually asked — *if I find another
    one, will I be told?* — by listing the (class, region) pairs already used up.
    Everything not listed still has one alert left in it.

    The water-based-life class is spent everywhere and always: its codex entry is
    bugged and never fires in any region.
    """
    spent = {}
    for e in (data.get("codex_entries") or []):
        cls = parser_mod.GREEN_ENTRY_CLASS.get(e.get("entry_id"))
        if not cls:
            continue
        region = e.get("region") or "Unknown region"
        spent.setdefault((cls, region), e.get("timestamp"))

    rows = [{"planet_class": cls, "region": region, "logged_at": when}
            for (cls, region), when in sorted(spent.items())]
    return {
        "spent": rows,
        "count": len(rows),
        "note": ("A green giant of one of these classes, found again in the same "
                 "region, fires NO codex entry and leaves NO journal event — you'd "
                 "be tracking it yourself. Any other class-and-region pairing still "
                 "has an alert left. Water-based-life never fires anywhere: its "
                 "codex entry has been bugged since 2018."),
    }


def green_blind_spot(data: dict) -> dict:
    """Bodies where you could have found a green one and never been told.

    This is deliberately NOT a candidate list. What it *is*: the set your
    journals cannot rule out.

    **The codex fires once per class, per region — not per find.** Community
    documentation, and the reason this used to overclaim: you get an entry the
    first time you see a green giant *of that class* in your *current region*.
    After that there is no alert and no journal event at all; the find only shows
    up in-game under that class's "Record Highest/Lowest in region" table. So an
    absence of green codex entries is **not** a clean answer — it means either
    you never found one, or you found one in a class-and-region you had already
    logged. Two blind spots, not one:

    * the **water-based-life** variant, whose green codex slot is bugged and
      never fires at all, and
    * any **repeat** of a class you have already logged in that region.

    On temperature: surface temperature is a confirmed contributor to whether a
    giant renders green, and exactly two GGGs in the game's history were found by
    searching datasets for it. But it is a hint, not a test — see
    `green_temperature_neighbours`, which reports the *distance* to a known
    green giant's temperature and never asserts a match.
    """
    entries = data.get("codex_entries") or []
    green_codex = [e for e in entries
                   if "green" in (e.get("name") or "").lower()
                   and "giant" in (e.get("name") or "").lower()]

    rows = []
    for name, rec in (data.get("systems") or {}).items():
        for b in (rec.get("bodies") or {}).values():
            if (b.get("planet_class") or "") != GREEN_SILENT_CLASS:
                continue
            rows.append({
                "system": name,
                "body": b.get("name") or "?",
                "scanned_at": b.get("scanned_at"),
                "temperature_k": b.get("temperature"),
                "mapped": bool(b.get("mapped")),
                "first_discovery": claims.first_discovered_by_you(b),
                "star_pos": rec.get("star_pos"),
                "dist_from_sol": rec.get("dist_from_sol"),
            })
    rows.sort(key=lambda r: r.get("scanned_at") or "", reverse=True)
    return {
        "bodies": rows,
        "count": len(rows),
        "silent_class": GREEN_SILENT_CLASS,
        "green_codex_entries": len(green_codex),
        "note": "The codex only fires the FIRST time you see a green giant of a "
                "given class in a given region — after that there's no alert and no "
                "journal event, so an absent codex entry never proves absence. "
                "Water-based-life is worse still: its green codex slot is bugged and "
                "never fires. This list is not a prediction — the cloud-ladder "
                "prediction above is. For anything it can't call, you have to look.",
    }


def green_predicted(data: dict) -> dict:
    """Your own gas giants that the cloud-ladder model says render green.

    Unlike `green_temperature_neighbours` this IS a test: bulk density and
    surface temperature set where seven cloud-layer rungs fall, and a rung
    exactly on a zone border stays default green (see ggg_predict). Checked
    against a real save: every predictable catalogued GGG in it was flagged and
    no other gas giant was.

    A prediction that is not in the edGGG catalogue is a possible rediscovery,
    worth going to look at. ``unpredictable`` counts the gas giants the model
    can't speak for (Class II, cold Class III, Class V), where no flag does not
    mean not green.
    """
    catalogued = {(g.get("body") or "").strip().lower(): g
                  for g in canonn.green_gas_giants({}) if g.get("body")}
    rows, checked, unpredictable = [], 0, 0
    for name, rec in (data.get("systems") or {}).items():
        for b in (rec.get("bodies") or {}).values():
            cls = b.get("planet_class") or ""
            if cls.lower() not in _GGG_CLASS_MAP and cls != ggg_predict.HELIUM_RICH:
                continue
            temp = b.get("temperature")
            if ggg_predict.predictable(cls, temp) and b.get("mass_em") and b.get("radius"):
                checked += 1
            else:
                unpredictable += 1
            p = ggg_predict.predict(cls, temp, b.get("mass_em"), b.get("radius"))
            cat = catalogued.get((b.get("name") or "").strip().lower())
            if p is None:
                if cat and not ggg_predict.predictable(cls, temp):
                    # A known green giant the model can't call (Class II is
                    # always nudged). Shown so it reads as "can't predict",
                    # not as a miss.
                    rows.append({
                        "system": name, "body": b.get("name"),
                        "planet_class": cls, "temperature_k": temp,
                        "density": round(ggg_predict.density(b["mass_em"], b["radius"]), 1)
                                   if b.get("mass_em") and b.get("radius") else None,
                        "confidence": "unpredictable", "rung": None, "border": None,
                        "locked": None,
                        "reason": "nudged before the ladder is built — can't be predicted",
                        "catalogue_number": cat.get("number"),
                        "catalogue_name": cat.get("community_name"),
                        "star_pos": rec.get("star_pos"),
                        "dist_from_sol": rec.get("dist_from_sol"),
                    })
                continue
            rows.append({
                "system": name, "body": b.get("name"),
                "planet_class": cls, "temperature_k": temp,
                "density": round(p.density, 1) if p.density else None,
                "confidence": p.confidence, "rung": p.rung, "border": p.border,
                "locked": p.locked, "reason": p.reason,
                "catalogue_number": cat.get("number") if cat else None,
                "catalogue_name": cat.get("community_name") if cat else None,
                "star_pos": rec.get("star_pos"),
                "dist_from_sol": rec.get("dist_from_sol"),
            })
    # New finds first, then strong predictions, "possible", and last the known
    # giants the model can't call.
    rank = {"predicted": 0, "possible": 1, "unpredictable": 2}
    rows.sort(key=lambda r: (r["catalogue_number"] is not None,
                             rank[r["confidence"]], r["body"] or ""))
    return {
        "rows": rows,
        "predicted": sum(1 for r in rows if r["confidence"] != "unpredictable"),
        "checked": checked,
        "unpredictable": unpredictable,
        "listed": bool(catalogued),     # False: no list here, so nothing can be called new
        "new": sum(1 for r in rows if r["catalogue_number"] is None),
        "note": "Bulk density sets how far a giant's seven cloud layers reach in "
                "temperature; a layer landing exactly on a zone border gets no "
                "colour and stays default green (CMDR Arcanic & CMDR Regza, \"The "
                "Mystery Property: Revealed\"). Class II, Class III below 415 K and "
                "Class V are nudged before the ladder is built and can't be "
                "predicted. \"Possible\" means the temperature is on the video's "
                "list for a class nobody has confirmed yet.",
    }


# What a row's distance actually measures, per category. This differs and the
# difference matters: for most categories the distance is to the thing itself,
# but a *species* has no location — the only distance we can offer is to the
# nearest system where you already found it, which by definition does not exist
# for one you have never found. Saying so beats an unexplained empty column.
DIST_MEANS = {
    "biology": "nearest system where you've found it — species you haven't "
               "found have no location, so those rows have no distance",
    "codex": "the system the entry was logged in",
    "green_giants": "the system the giant is in",
    "sights": "your nearest example of that sight — kinds you haven't found "
              "yet have no location, so those rows have no distance",
    "xeno": "the site's system, from the Canonn catalogue (Sol-relative only)",
    "poi": "the catalogued system",
    "lore": "the lore system itself",
    "firsts": "the system you discovered",
}
