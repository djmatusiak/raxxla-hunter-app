"""colonisation_model.py — forecast a colony plan: points, scores, economies, haul.

Pure functions. Inputs are a plan (colonisation_plans), the system's parser
record (bodies), the facility catalogue (colonisation_data.load()) and,
optionally, your tracked builds there (colonisation_scoring.projects) so the
plan doubles as a milestone checklist.

What's modelled, and how sure it is:

  * Tier points — exact rules: T1 builds give +1 T2; T2 builds cost T2 and
    give T3; T3 ports cost T3. The primary port costs nothing.
  * Escalation — community-derived (RavenColonial / forum reports, not
    published by Frontier): non-primary T2/T3 *ports* share one counter; the
    first `free` cost base price, then T3 = 6+6k and T2 = 3+⌊2.25k⌋.
  * Scores — catalogue effects × the 4.2.2.0 multipliers (primary boosted,
    later facilities reduced). Population figures are unscaled.
  * Economies — an ESTIMATE. The official rules say which body types and
    features push which economies and that same-body links are strong; the
    weights aren't published, so this uses 1 for a port's own economies,
    1 (×1.5 boosted, ×0.5 reduced) per strong-linked facility and 0.25 per
    weak-linked one. Good for comparing layouts, not for exact percentages.
  * Materials — the catalogue's bill per facility (exact for later builds;
    a primary port's bill is scaled to its known total unless you've seen a
    real one, see observed_bills). A build already under way uses what its
    depot says is still needed.
  * Slots — the journal never says how many build slots a body has (you see
    them in game after claiming). default_slots() is a guess from body type
    and size; a plan's own `slots` override it.
"""
from __future__ import annotations

import math
from collections import Counter

import colonisation_data
import colonisation_finder as cf

SCORE_KEYS = ("sec", "tech", "wealth", "sol", "dev")


# ---------------------------------------------------------------------------
# Bodies
# ---------------------------------------------------------------------------

def _volcanic(b: dict) -> bool:
    v = (b.get("volcanism") or "").strip().lower()
    return bool(v) and v not in ("none", "no volcanism")


def _radius_km(b: dict) -> float | None:
    r = b.get("radius")
    if not r:
        return None
    return r / 1000 if r > 50000 else r   # journal Radius is metres


def too_hot(v: dict) -> bool:
    """A landable too hot for surface construction (hot_surface_k in the
    catalogue — observed, see scripts/build_colonisation_facilities.py)."""
    limit = colonisation_data.load().get("hot_surface_k")
    return bool(limit and v.get("temperature_k") and v["temperature_k"] > limit)


def default_slots(v: dict) -> dict:
    """A guess at a body's build slots: big worlds and gas giants hold more
    orbital stations, larger landables more surface sites, none on landables
    too hot to build on. Replace with the real counts from the game's
    colonisation system map once you have them."""
    k = v["kind"]
    if k in ("gas_giant", "elw", "water", "ammonia"):
        orbital = 2
    elif k in ("star", "exotic_star"):
        orbital = 1
    else:
        orbital = 1 if (v.get("radius_km") or 0) >= 1000 else 0
    surface = 0
    if v["landable"] and not too_hot(v):
        r = v.get("radius_km") or 0
        surface = 1 if r < 1000 else 2 if r < 2500 else 3
    return {"orbital": orbital, "surface": surface}


def _share(total: int, weights: dict[str, float]) -> dict[str, int]:
    """Split `total` over keys in proportion to weight (largest remainder)."""
    wsum = sum(weights.values())
    if total <= 0 or wsum <= 0:
        return {k: 0 for k in weights}
    raw = {k: total * w / wsum for k, w in weights.items()}
    out = {k: int(v) for k, v in raw.items()}
    for k in sorted(raw, key=lambda k: -(raw[k] - out[k]))[:total - sum(out.values())]:
        out[k] += 1
    return out


def apply_totals(views: list[dict], totals: dict | None) -> None:
    """Make the guessed slots add up to the system totals the game shows on
    the colonisation contact ("Orbital / Surface Construction Sites") —
    Synuefai HR-T d4-7 reads 25 / 30 where the guesses summed to 17 / 26.
    Bodies with counts you set keep them; the rest share what's left, bigger
    bodies (and anything the guess already favoured) taking more. Only
    landables get surface slots."""
    if not totals:
        return
    for loc in ("orbital", "surface"):
        total = totals.get(loc)
        if total is None:
            continue
        free = [v for v in views if loc not in v["slots_set_locs"]
                and (loc == "orbital" or (v["landable"] and not v["too_hot"]))]
        fixed = sum(v["slots"][loc] for v in views if loc in v["slots_set_locs"])
        size = lambda v: min((v.get("radius_km") or 0) / 5000, 2.0)
        weights = {v["name"]: max(v["slots"][loc] + size(v), 0.3) for v in free}
        shares = _share(max(0, total - fixed), weights)
        for v in free:
            v["slots"][loc] = shares[v["name"]]
            v["slots_from_totals"] = True
        for v in views:
            if loc == "surface" and (not v["landable"] or v["too_hot"]) and loc not in v["slots_set_locs"]:
                v["slots"]["surface"] = 0


def body_views(rec: dict, slots: dict | None = None, totals: dict | None = None) -> list[dict]:
    """The system's bodies as the planner shows them, nearest first, each
    with its slots (plan override, else default_slots scaled to the
    system totals if you've entered them)."""
    bodies = (rec.get("bodies") or {}).values()
    by_id = {b.get("id"): b for b in bodies}
    name = rec.get("name") or ""
    out = []
    for b in bodies:
        kind = cf.body_kind(b)
        if not kind or not b.get("name"):
            continue
        par = by_id.get(cf.parent_id(b))
        v = {
            "name": b["name"],
            "short": cf._short(name, b["name"]) if b["name"] != name else b["name"],
            "kind": kind,
            "class": b.get("planet_class") or (f"{b['star_type']} star" if b.get("star_type") else None),
            "landable": bool(b.get("landable")),
            "rings": bool(b.get("rings")),
            "ring_classes": sorted({r.get("class") for r in b.get("rings") or [] if r.get("class")}),
            "reserve": b.get("reserve_level"),
            "dist_ls": b.get("distance_ls"),
            "radius_km": _radius_km(b),
            "temperature_k": b.get("temperature"),
            "parent": par.get("name") if par else None,
            "parent_kind": cf.body_kind(par) if par else None,
            "bio": b.get("biological_count") or 0,
            "geo": b.get("geological_count") or 0,
            "terraformable": (b.get("terraform") or "").lower().startswith("terraform"),
            "volcanism": _volcanic(b),
            "atmosphere": cf.has_atmosphere(b),
        }
        v["too_hot"] = too_hot(v)
        override = {k: n for k, n in ((slots or {}).get(b["name"]) or {}).items() if k in ("orbital", "surface")}
        v["slots"] = {**default_slots(v), **override}
        v["slots_set"] = bool(override)
        v["asteroid_site"] = bool(((slots or {}).get(b["name"]) or {}).get("asteroid"))
        # Per slot type: a body with only its orbital count entered still
        # takes its share of the system's surface total (and vice versa).
        v["slots_set_locs"] = sorted(k for k in (override or {}) if k in ("orbital", "surface"))
        out.append(v)
    out.sort(key=_tree_order(out))
    apply_totals(out, totals)
    return out


def _natural(name: str) -> tuple:
    import re
    return tuple(int(t) if t.isdigit() else t for t in re.findall(r"\d+|\D+", name or ""))


def _tree_order(views: list[dict]):
    """Sort key giving the system as a tree: each star (nearest first), then
    its planets in name order, each followed by its moons. Plain distance put
    moons ahead of their planet (5 a at 575 ls before 5 at 576 ls) and a
    second star's planets ahead of the star. When a body's recorded parent is
    a barycentre (not a body), its name says whose it is: "B 6 f" -> "B 6"."""
    vby = {v["name"]: v for v in views}

    def parent(v):
        if v["parent"] in vby:
            return vby[v["parent"]]
        name = v["name"]
        while " " in name:
            name = name.rsplit(" ", 1)[0]
            if name in vby and name != v["name"]:
                return vby[name]
        return None

    def chain(v):
        out, seen = [v], {v["name"]}
        while True:
            par = parent(out[-1])
            if par is None or par["name"] in seen:
                break
            out.append(par)
            seen.add(par["name"])
        return out[::-1]                 # topmost (usually a star) first

    def key(v):
        c = chain(v)
        root = c[0]
        return ((root["dist_ls"] is None, root["dist_ls"] or 0, _natural(root["short"])),
                tuple(_natural(x["short"]) for x in c[1:]))
    return key


def body_features(v: dict, exotic_in_system: bool) -> set[str]:
    """Link-modifier features (colonisation_facilities.json link_modifiers)."""
    f = set()
    if v["terraformable"]:
        f.add("terraformable")
    if v["bio"]:
        f.add("bio")
    if v["geo"]:
        f.add("geo")
    if v["volcanism"]:
        f.add("volcanism")
    if v["reserve"] in cf.RICH_RESERVES:
        f.add("rich_reserves")
    if v["reserve"] in cf.POOR_RESERVES:
        f.add("poor_reserves")
    if v["kind"] == "icy":
        f.add("icy")
    # A port orbiting body X, or sitting on a moon of X, "orbits" X.
    for k in (v["kind"], v["parent_kind"]):
        if k in ("elw", "ammonia", "water"):
            f.add(f"orbits_{k}")
    if exotic_in_system:
        f.add("exotic_in_system")
    return f


# ---------------------------------------------------------------------------
# Points
# ---------------------------------------------------------------------------

def escalated_cost(fac: dict, prior_ports: int, esc: dict) -> tuple[dict, bool]:
    """(cost {t2, t3}, escalated?) for a non-primary build, given how many
    non-primary T2/T3 ports came before it."""
    cost = dict(fac["needs"])
    if not (fac["port"] and fac["tier"] >= 2):
        return cost, False
    k = prior_ports - esc["free"] + 1
    if k <= 0:
        return cost, False
    if fac["tier"] == 3:
        cost["t3"] = esc["t3_base"] + esc["t3_step"] * k
    else:
        cost["t2"] = esc["t2_base"] + math.floor(esc["t2_step"] * k)
    return cost, True


def _prereq_met(prereq: str | None, earlier: list[str]) -> bool:
    # "set_military" is satisfied by a military settlement of any size.
    return not prereq or any(e == prereq or e.startswith(prereq + "_") for e in earlier)


def site_effects(fac: dict, primary: bool, mult: dict) -> dict:
    """What one facility adds to the system scores, multipliers applied."""
    m = mult["primary"] if primary else mult["later"]
    out = {k: round(fac["effects"][k] * m.get(k, 1.0), 2) for k in SCORE_KEYS if fac["effects"][k]}
    for k in ("pop", "mpop"):
        if fac["effects"][k]:
            out[k] = fac["effects"][k]
    return out


# ---------------------------------------------------------------------------
# Milestones: your tracked builds matched onto the plan
# ---------------------------------------------------------------------------

def match_projects(sites: list[dict], projects: list[dict]) -> dict[int, dict]:
    """{site index: project} — each build you've worked on in this system
    claims a plan site whose facility it can be (from its tonnage and
    finished station type). A site named after the build (its construction
    name, an alias, or what it became) wins; otherwise the first free
    candidate in build order. A Colonisation Ship only matches site 0."""
    out: dict[int, dict] = {}

    def names(p):
        return {n.lower() for n in [p.get("name"), *(p.get("aliases") or []),
                                    (p.get("became") or {}).get("name")] if n}

    ordered = sorted(projects or [], key=lambda p: p.get("first_seen") or "")
    for by_name in (True, False):
        for p in ordered:
            if p in out.values():
                continue
            cands = set((p.get("guess") or {}).get("facilities") or [])
            if not cands:
                continue
            idxs = [0] if p.get("site_kind") == "primary" else range(1, len(sites))
            for i in idxs:
                if i >= len(sites) or i in out or sites[i]["facility"] not in cands:
                    continue
                if by_name and (sites[i].get("name") or "").lower() not in names(p):
                    continue
                out[i] = p
                break
    return out


# ---------------------------------------------------------------------------
# Facilities already in the system that the plan doesn't account for
# ---------------------------------------------------------------------------

_SETTLEMENT_BY_ECONOMY = {"Agriculture": "set_agriculture", "Extraction": "set_extraction",
                          "Industrial": "set_industrial", "Military": "set_military",
                          "High Tech": "set_bio", "Tourism": "set_tourism"}
_SITE_PREFIXES = ("Planetary Construction Site:", "Orbital Construction Site:")


def _settlement_guess(economies: dict) -> tuple[str | None, str]:
    """A docked settlement's facility from its StationEconomies: the
    dominant economy names the family, its proportion the size (measured on
    the squad's settlements: medium 1.4, large 1.8)."""
    if not economies:
        return None, "no economy reported"
    econ, w = max(economies.items(), key=lambda kv: kv[1] or 0)
    base = _SETTLEMENT_BY_ECONOMY.get(econ)
    if not base:
        return None, f"{econ} {w:.2f}"
    size = "" if w < 1.2 else "_medium" if w < 1.6 else "_large"
    return base + size, f"{econ} {w:.2f} at the settlement"


def existing_facilities(rec: dict, colonisation_log: list[dict], projects: list[dict],
                        rows: list[dict]) -> list[dict]:
    """Stations, settlements and installations the journal shows in this
    system but no plan site accounts for — usually other commanders' builds,
    which never appear in your own depot events (HIP 17468: three settlements
    and six installations around Tamara Elizabeth and Nightingale Prospect).

    Sources: your docks (type and economies — enough to name a settlement and
    its size) and your FSS signals (installations by name only, so their type
    is left for you to pick). Each comes with `guess` (a facility id or None)
    and `candidates` to choose from."""
    system = rec.get("name")
    claimed = {(r.get("name") or "").lower() for r in rows}
    for r in rows:
        j = r.get("journal") or {}
        claimed.add((j.get("name") or "").lower())
        claimed.add(((j.get("became") or {}).get("name") or "").lower())
    for p in projects or []:
        claimed.update(n.lower() for n in [p.get("name"), *(p.get("aliases") or []),
                                           (p.get("became") or {}).get("name")] if n)
    claimed.discard("")
    out: dict[str, dict] = {}

    def add(name, **kw):
        key = name.lower()
        if key in claimed or key in out:
            return
        out[key] = {"name": name, **kw}

    orbital_inst = sorted(f["id"] for f in colonisation_data.facilities()
                          if f["category"] == "installation")
    settlements = sorted(f["id"] for f in colonisation_data.facilities() if f["category"] == "settlement")
    surface_all = sorted(f["id"] for f in colonisation_data.facilities() if f["location"] == "surface")

    # Docks: the richest source.
    latest = {}
    for r in colonisation_log or []:
        if r.get("kind") == "dock" and r.get("system") == system and r.get("market_id") is not None:
            latest[r["market_id"]] = r
    for r in latest.values():
        name, stype = r.get("station") or "", r.get("station_type") or ""
        if stype in ("OnFootSettlement",):
            guess, why = _settlement_guess(r.get("economies") or {})
            add(name, kind="settlement", location="surface", guess=guess, candidates=settlements,
                evidence=f"docked: {why}")
        else:
            ids = sorted(colonisation_data.STATION_TYPE_FACILITIES.get(stype, ()))
            if ids:
                add(name, kind="port", location=colonisation_data.by_id()[ids[0]]["location"],
                    guess=ids[0] if len(ids) == 1 else None, candidates=ids, evidence=f"docked: {stype}")

    # FSS signals: installations by name, and construction sites.
    for s in rec.get("signals") or []:
        name, stype = s.get("signal_name") or "", s.get("signal_type") or ""
        if stype != "Installation" or not name:
            continue
        if name.startswith(_SITE_PREFIXES):
            site = name.split(":", 1)[1].strip()
            loc = "surface" if name.startswith("Planetary") else "orbital"
            add(site, kind="construction", location=loc, guess=None,
                candidates=surface_all if loc == "surface" else orbital_inst,
                evidence="construction site seen in FSS — under way, or finished under this name")
        else:
            add(name, kind="installation", location="orbital", guess=None, candidates=orbital_inst,
                evidence="installation seen in FSS — the journal doesn't say which kind")
    # A construction site that was later docked under the same name is the
    # finished settlement, already listed from the dock.
    return sorted(out.values(), key=lambda e: (e["kind"] != "port", e["kind"] != "settlement", e["name"]))


# ---------------------------------------------------------------------------
# Forecast
# ---------------------------------------------------------------------------

def forecast(plan: dict, rec: dict, catalogue: dict, observed_bills: dict | None = None,
             cargo_capacity: int | None = None, projects: list[dict] | None = None) -> dict:
    facs = {f["id"]: f for f in catalogue["facilities"]}
    esc = catalogue["escalation"]
    mult = catalogue["score_multipliers"]
    views = body_views(rec, plan.get("slots"), plan.get("slot_totals"))
    vby = {v["name"]: v for v in views}
    exotic = any(v["kind"] == "exotic_star" for v in views)
    sites = [s for s in (plan.get("sites") or []) if s.get("facility") in facs]
    matched = match_projects(sites, projects or [])

    t2 = t3 = 0
    prior_ports = 0
    earlier: list[str] = []
    used = Counter()
    scores = {k: 0.0 for k in SCORE_KEYS}
    pop = mpop = 0
    rows = []
    warnings: list[str] = []
    for i, site in enumerate(sites):
        fac = facs[site["facility"]]
        primary = i == 0
        w: list[str] = []
        body = vby.get(site.get("body")) if site.get("body") else None
        if primary and not fac["primary_ok"]:
            w.append("the first site is the primary port — it must be an orbital starport or outpost")
        if site.get("body") and not body:
            w.append("body not in your scans of this system")
        if body and fac["location"] == "surface" and not body["landable"]:
            w.append(f"{body['short']} isn't landable")
        if body and fac["id"] == "asteroid" and not body["rings"]:
            w.append(f"{body['short']} has no ring or belt scanned")
        elif body and fac["id"] == "asteroid" and not body["asteroid_site"]:
            w.append(f"check {body['short']}'s ring has an asteroid site in game, then tick it in the slots table")
        if body:
            used[(body["name"], fac["location"])] += 1
            cap = body["slots"][fac["location"]]
            if used[(body["name"], fac["location"])] > cap:
                how = ("set" if fac["location"] in body["slots_set_locs"]
                       else "estimated" if body.get("slots_from_totals") else "assumed")
                w.append(f"more {fac['location']} sites on {body['short']} than its "
                         f"{cap} {how} slot{'s' if cap != 1 else ''}")
        if not _prereq_met(fac["prereq"], earlier):
            pre = facs.get(fac["prereq"], {}).get("name", fac["prereq"])
            w.append(f"needs a {pre} built first")

        if primary:
            cost, escalated = {"t2": 0, "t3": 0}, False
        else:
            cost, escalated = escalated_cost(fac, prior_ports, esc)
            if fac["port"] and fac["tier"] >= 2:
                prior_ports += 1
        t2 -= cost["t2"]
        t3 -= cost["t3"]
        if t2 < 0 or t3 < 0:
            w.append(f"short of points ({'T2 ' + str(t2) if t2 < 0 else ''}"
                     f"{' ' if t2 < 0 and t3 < 0 else ''}{'T3 ' + str(t3) if t3 < 0 else ''})")
        t2 += fac["gives"]["t2"]
        t3 += fac["gives"]["t3"]

        eff = site_effects(fac, primary, mult)
        for k in SCORE_KEYS:
            scores[k] += eff.get(k, 0)
        pop += fac["effects"]["pop"]
        mpop += fac["effects"]["mpop"]

        # Milestone state: your journal beats the checkbox for "building";
        # either one can say "built".
        proj = matched.get(i)
        if site.get("status") == "built" or (proj and proj["status"] == "complete"):
            state = "built"
        elif proj and proj["status"] == "active":
            state = "building"
        else:
            state = "planned"
        if state == "building":
            need = {r["key"]: r["remaining"] for r in proj["resources"] if r.get("remaining")}
        elif state == "built" or site.get("arx"):
            # Built, or bought with ARX: nothing to haul. An ARX build still
            # pays its tier points when the site is placed (confirmed in game,
            # Giger Beacon, 2026-11: the ticket replaces the haul, not the T3).
            need = {}
        else:
            need = (observed_bills or {}).get(fac["tonnage"]["tonclass"] + "_primary") if primary else None
            need = {k: v[1] for k, v in need.items()} if need else colonisation_data.bill(fac, primary)
        tons = (fac["tonnage"]["primary"] if primary and fac["tonnage"]["primary"]
                else fac["tonnage"]["later"])
        rows.append({
            "uid": site["uid"], "facility": fac["id"], "facility_name": fac["name"],
            "name": site.get("name") or "", "body": site.get("body"),
            "body_short": body["short"] if body else None,
            "status": site.get("status", "plan"), "state": state, "primary": primary,
            "arx": bool(site.get("arx")),
            "journal": ({"name": proj["name"], "status": proj["status"], "progress": proj["progress"],
                         "became": proj.get("became"), "mine": proj.get("mine"),
                         "others": proj.get("others"),
                         # Last depot snapshot — for a finished build, when it
                         # completed (colonisation_architect: which weekly tick
                         # first counted it).
                         "completed_at": proj.get("last_seen") if proj["status"] == "complete" else None}
                        if proj else None),
            "tier": fac["tier"], "category": fac["category"], "location": fac["location"],
            "cost": cost, "gives": fac["gives"], "escalated": escalated,
            "balance": {"t2": t2, "t3": t3}, "tonnage": tons, "remaining": sum(need.values()),
            "need": [{"key": k, "name": colonisation_data.commodity_name(k), "amount": a}
                     for k, a in sorted(need.items(), key=lambda kv: -kv[1]) if a],
            "effects": eff, "economy": fac["economy"], "unlocks": fac.get("unlocks", []),
            "tonclass": fac["tonnage"]["tonclass"], "warnings": w,
        })
        earlier.append(fac["id"])
        warnings.extend(f"{fac['name']}{' on ' + body['short'] if body else ''}: {x}" for x in w)

    economies = _economies(rows, facs, vby, catalogue, exotic, rec.get("population") or 0)
    haul = _haul(rows, cargo_capacity)
    # Strong-link unlocks only reach a port on the facility's own body.
    port_bodies = {r["body"] for r in rows if facs[r["facility"]]["port"] and r["body"]}
    for r in rows:
        strong = facs[r["facility"]].get("strong_unlocks") or []
        r["strong_linked"] = bool(r["body"] and r["body"] in port_bodies and not facs[r["facility"]]["port"])
        r["strong_unlocks"] = strong
        if r["strong_linked"]:
            r["unlocks"] = r["unlocks"] + [f"{u} (via its body's port)" for u in strong]
        r["enables"] = facs[r["facility"]].get("enables") or []
    phases = annotate_phases(rows, facs)
    out = {
        "system": plan.get("system") or rec.get("name"),
        "sites": rows,
        "points": {"t2": t2, "t3": t3},
        "scores": {k: round(v, 1) for k, v in scores.items()} | {"pop": pop, "mpop": mpop},
        "economies": economies,
        "haul": haul,
        "markets": _markets(economies, haul, catalogue),
        "market_min": _model(catalogue)["market_min"],
        "market_model": {"_source": colonisation_data.market_model().get("_source")},
        "commodity_names": catalogue.get("commodities", {}),
        "milestones": _milestones(rows),
        "phases": phases,
        "unlocks": sorted({u for r in rows for u in r["unlocks"]}),
        "warnings": warnings,
        "bodies": views,
        "slot_totals": plan.get("slot_totals") or {},
        "slots_used": {loc: sum(1 for r in rows if r["body"] and r["location"] == loc)
                       for loc in ("orbital", "surface")},
    }
    out["goal_score"] = goal_score(out, catalogue)
    return out


_EFFECT_WORDS = {"sec": "security", "tech": "tech", "wealth": "wealth", "sol": "standard of living",
                 "dev": "development", "pop": "population", "mpop": "max population"}


def _top_effects(eff: dict, n: int = 2) -> str:
    best = sorted(eff.items(), key=lambda kv: -kv[1])[:n]
    return ", ".join(f"+{v:g} {_EFFECT_WORDS[k]}" for k, v in best if v > 0)


def annotate_phases(rows: list[dict], facs: dict) -> list[dict]:
    """Group the build order into phases and give each row a reason.

    Phase 0 is the primary port. Each later phase ends with a T2/T3 port —
    the T1 builds before it earn T2, the T2 builds turn that into T3, and the
    port goes in once enough is banked. Whatever follows the last port is the
    fill-out phase. Sets row["phase"] and row["why"]; returns the phases.
    """
    phases: list[dict] = []
    if not rows:
        return phases
    # Ports after the primary close a phase.
    ends = [i for i, r in enumerate(rows) if i and facs[r["facility"]]["port"] and r["tier"] >= 2]
    later_prereqs: dict[int, list[str]] = {}
    for i, r in enumerate(rows):
        pre = facs[r["facility"]]["prereq"]
        if not pre:
            continue
        for j in range(i - 1, -1, -1):
            fid = rows[j]["facility"]
            if fid == pre or fid.startswith(pre + "_"):
                later_prereqs.setdefault(j, []).append(r["facility_name"])
                break

    def new_phase(title, start):
        phases.append({"n": len(phases), "title": title, "start": start, "end": start})

    first = rows[0]
    new_phase(f"Primary port: {first['facility_name']}"
              f"{' on ' + first['body_short'] if first['body_short'] else ''}", 0)
    first["phase"] = 0
    first["why"] = ("Must come first: the Colonisation Ship has to be finished within 4 weeks "
                    "before anything else can be built. Free in points"
                    + (f"; gives {_pts(first['gives'])}." if _pts(first["gives"]) else "."))

    target_i = 0
    for i, r in enumerate(rows[1:], start=1):
        while target_i < len(ends) and ends[target_i] < i:
            target_i += 1
        target = rows[ends[target_i]] if target_i < len(ends) else None
        if i == 1 or rows[i - 1] is (rows[ends[target_i - 1]] if target_i else None):
            if target:
                new_phase(f"Build toward {target['facility_name']}"
                          f"{' on ' + target['body_short'] if target['body_short'] else ''}", i)
            else:
                new_phase("Fill out the system", i)
        r["phase"] = phases[-1]["n"]
        phases[-1]["end"] = i
        f = facs[r["facility"]]
        bits: list[str] = []
        if target is r:
            cost = _pts(r["cost"])
            bits.append(f"Affordable now: costs {cost}{' (escalated)' if r['escalated'] else ''}"
                        f", leaving {r['balance']['t2']} T2 / {r['balance']['t3']} T3.")
        elif target is not None:
            need_t3 = target["cost"]["t3"]
            need_t2 = target["cost"]["t2"]
            if f["gives"]["t3"]:
                bits.append(f"Turns 1 T2 into +{f['gives']['t3']} T3 toward the {target['facility_name']}"
                            + (f" ({min(r['balance']['t3'], need_t3)} of {need_t3})." if need_t3 else "."))
            elif f["gives"]["t2"]:
                if need_t2:
                    bits.append(f"Earns +1 T2 toward the {target['facility_name']}"
                                f" ({min(r['balance']['t2'], need_t2)} of {need_t2}).")
                else:
                    bits.append("Earns +1 T2 to pay for the next Tier 2 build.")
        else:
            eff = _top_effects(r["effects"])
            bits.append(f"Adds {eff}." if eff else "Rounds out the system.")
            if f["gives"]["t2"]:
                bits.append("Its +1 T2 pays for a later Tier 2 build.")
        if target is not None and target is not r:
            eff = _top_effects(r["effects"], 1)
            if eff:
                bits.append(f"Also {eff}.")
        if i in later_prereqs:
            bits.append("Needed before: " + ", ".join(dict.fromkeys(later_prereqs[i])) + ".")
        if r["unlocks"]:
            bits.append("Unlocks " + ", ".join(r["unlocks"]) + ".")
        r["why"] = " ".join(bits)

    for ph in phases:
        rs = rows[ph["start"]:ph["end"] + 1]
        ph["sites"] = len(rs)
        ph["built"] = sum(1 for r in rs if r["state"] == "built")
        ph["tonnage"] = sum(r["tonnage"] or 0 for r in rs)
        ph["remaining"] = sum(r["remaining"] for r in rs)
    return phases


def _pts(c: dict) -> str:
    return " + ".join(x for x in (f"{c['t2']} T2" if c.get("t2") else "",
                                  f"{c['t3']} T3" if c.get("t3") else "") if x)


def _milestones(rows) -> dict:
    built = [r for r in rows if r["state"] == "built"]
    nxt = next((r for r in rows if r["state"] != "built"), None)
    return {
        "total": len(rows), "built": len(built),
        "building": sum(1 for r in rows if r["state"] == "building"),
        "next": ({"uid": nxt["uid"], "facility_name": nxt["facility_name"], "body": nxt["body_short"],
                  "state": nxt["state"], "remaining": nxt["remaining"],
                  "short": [x for x in nxt["warnings"] if x.startswith("short of points")]}
                 if nxt else None),
        "complete": bool(rows) and len(built) == len(rows),
    }


def port_base(fac: dict, v: dict | None, catalogue: dict) -> set[str]:
    """A port's own economies: fixed ones as listed; a "colony" port takes its
    body's (and the body's rings / bio / geo) per the 4.1.2.0 rules."""
    if fac["economy"] != "colony":
        return {fac["economy"]}
    feat_econ = catalogue["feature_economies"]
    base = set(catalogue["body_economies"].get(v["kind"], [])) if v else set()
    if v:
        if v["rings"]:
            base.update(feat_econ["rings"])
        if v["bio"]:
            base.update(feat_econ["bio"])
        if v["geo"]:
            base.update(feat_econ["geo"])
    return base or {"Colony"}


_DEFAULT_MODEL = {"base": 1.2, "base_boost": 1.5, "base_reduce": 0.5, "weak": 0.05, "market_min": 1.0,
                  "facility_weight": {}}


def _model(catalogue: dict) -> dict:
    return catalogue.get("economy_model") or _DEFAULT_MODEL


def link_weight(fac: dict, strong: bool, catalogue: dict) -> float:
    """What one supporting facility adds to a port's economy (calibrated on
    real station proportions — see economy_model in the catalogue): its full
    weight when it's on the port's body, ~5% of it from anywhere else."""
    m = _model(catalogue)
    w = m["facility_weight"].get(fac["tonnage"]["tonclass"], 1.0)
    return w if strong else w * m["weak"]


def base_mix(base: set[str], feats: set[str] | None, catalogue: dict, kind: str | None = None) -> Counter:
    """A port's own economies, each at the model's base weight — boosted or
    reduced by its body's features (Nigh Landing: volcanic, Extraction 1.8) —
    unless the body type fixes it (water world: Tourism 1.4)."""
    m = _model(catalogue)
    mods = catalogue.get("link_modifiers", {})
    fixed = (m.get("base_override") or {}).get(kind) or {}
    mix = Counter()
    for e in base:
        if e in fixed:
            mix[e] += fixed[e]
            continue
        w = m["base"]
        md = mods.get(e, {})
        if feats and feats & set(md.get("boost", [])):
            w *= m["base_boost"]
        if feats and feats & set(md.get("reduce", [])):
            w *= m["base_reduce"]
        mix[e] += w
    return mix


def market_economies(mix: Counter, catalogue: dict) -> list[str]:
    floor = _model(catalogue)["market_min"]
    return sorted(e for e, w in mix.items() if w >= floor and e != "Colony")


def produces(economies, location: str, catalogue: dict) -> set[str]:
    """Construction commodities a market with these economies sells."""
    econs = set(economies)
    out = set()
    for key, ce in (catalogue.get("commodity_economies") or {}).items():
        for prod in ce["produced"]:
            if prod["economy"] in econs and prod["only"] in (None, location):
                out.add(key)
                break
    return out


def commodity_weights(catalogue: dict) -> dict[str, float]:
    """Each construction commodity's share of all the tonnage every facility
    needs — so covering steel counts for more than covering tea."""
    tot = Counter()
    for f in catalogue["facilities"]:
        for k, n in (f.get("bill") or {}).items():
            tot[k] += n
    grand = sum(tot.values()) or 1
    return {k: n / grand for k, n in tot.items()}


# ---------------------------------------------------------------------------
# Market stock (data/market_model.json, learned from 1,858 real colony ports)
# ---------------------------------------------------------------------------

# A system with no population on record (a candidate) is priced as if it had
# this many, so layouts still compare; tonnages then mean little.
NOMINAL_POP = 20_000_000


def stock(mix: Counter, location: str, population: float, catalogue: dict) -> dict[str, dict]:
    """Construction goods a port with this economy mix should sell, each with
    the producing weight, "bulk" (weight >= the model's bulk weight: on sale
    at ~95% of real stations, deep) or "trickle" (on sale at 15-30%, ~30x
    shallower), and an expected stock in tonnes."""
    mm = colonisation_data.market_model()
    models = mm.get("commodities") or {}
    bulk_w = mm.get("bulk_weight", 1.0)
    lp = math.log(max(population or NOMINAL_POP, 1))
    out = {}
    for key, spec in (catalogue.get("commodity_economies") or {}).items():
        w = sum(mix.get(p["economy"], 0) for p in spec["produced"] if p["only"] in (None, location))
        if w <= 0:
            continue
        m = models.get(key) or {}
        kind = "bulk" if w >= bulk_w else "trickle"
        est = None
        if "a" in m:
            base = m["a"] + m["b"] * lp
            est = math.exp(base + m["g"] * math.log(w)) if kind == "bulk" else math.exp(base) * m.get("trickle_frac", 0.1)
            # Only expected where the good is reliably sold at all.
            est *= (m.get("bulk_rate") or 1) if kind == "bulk" else (m.get("trickle_rate") or 0.2)
        out[key] = {"w": round(w, 2), "kind": kind, "est": int(est) if est is not None else None}
    return out


def _economies(rows, facs, vby, catalogue, exotic, population=0) -> dict:
    mods = catalogue["link_modifiers"]
    ports = [r for r in rows if facs[r["facility"]]["port"]]
    # Strong links go to the highest-tier port on the body (earliest on a tie).
    anchor: dict[str, str] = {}
    for r in ports:
        b = r["body"]
        if b is None:
            continue
        cur = next((p for p in ports if p["uid"] == anchor.get(b)), None)
        if cur is None or r["tier"] > cur["tier"]:
            anchor[b] = r["uid"]

    out_ports = []
    system = Counter()
    for p in ports:
        fac = facs[p["facility"]]
        v = vby.get(p["body"])
        feats = body_features(v, exotic) if v else set()
        mix = base_mix(port_base(fac, v, catalogue), feats, catalogue, v["kind"] if v else None)
        for r in rows:
            f = facs[r["facility"]]
            if f["port"] or not f["economy"]:
                continue
            strong = bool(r["body"] and anchor.get(r["body"]) == p["uid"])
            mix[f["economy"]] += link_weight(f, strong, catalogue)
        total = sum(mix.values()) or 1
        pct = [{"economy": e, "pct": round(100 * w / total), "weight": round(w, 2)} for e, w in mix.most_common()]
        market = market_economies(mix, catalogue)
        out_ports.append({"uid": p["uid"], "name": p["name"] or p["facility_name"],
                          "body": p["body_short"], "mix": pct, "features": sorted(feats),
                          "location": fac["location"], "market_economies": market,
                          "produces": sorted(produces(market, fac["location"], catalogue)),
                          "pad": fac.get("pad"), "state": p["state"],
                          "stock": stock(mix, fac["location"], population, catalogue),
                          # Community-observed: wing mining missions only appear at a
                          # station with no Extraction or Refinery in its mix at all —
                          # even a ~0.05 weak link from a facility on another body
                          # blocks them.
                          "mining_missions": not any(mix.get(e, 0) > 0 for e in ("Extraction", "Refinery")),
                          "mining_blockers": sorted({r["facility_name"] + (f" on {r['body_short']}" if r["body_short"] else "")
                                                     for r in rows if not facs[r["facility"]]["port"]
                                                     and facs[r["facility"]]["economy"] in ("Extraction", "Refinery")}),
                          "built": p["state"] == "built"})
        for e, w in mix.items():
            system[e] += w / total * p["tier"]
    st = sum(system.values()) or 1
    return {"ports": out_ports,
            "system": [{"economy": e, "pct": round(100 * w / st)} for e, w in system.most_common(4)]}


def _markets(economies: dict, haul: dict, catalogue: dict) -> dict:
    """What the system's markets should sell of the construction commodities,
    and how much of the haul still to come that would cover (estimate).
    "Made" means in bulk somewhere; `best` names, per good, where to buy it:
    the deepest bulk stock, an orbital large-pad port first."""
    all_keys = sorted((catalogue.get("commodity_economies") or {}).keys())
    made = set()
    best: dict[str, dict] = {}
    rank = lambda c: (c["kind"] == "bulk", c["location"] == "orbital" and c["pad"] == "L", c["est"] or 0)
    for p in economies["ports"]:
        for k, s in p["stock"].items():
            if s["kind"] == "bulk":
                made.add(k)
            cand = {"key": k, "port": p["name"], "body": p["body"], "location": p["location"], "pad": p["pad"],
                    "kind": s["kind"], "est": s["est"], "w": s["w"], "built": p["built"]}
            if k not in best or rank(cand) > rank(best[k]):
                best[k] = cand
    rem = {b["key"]: b["amount"] for b in haul["buy_list"]}
    rem_total = sum(rem.values())
    covered = sum(n for k, n in rem.items() if k in made)
    ce = catalogue.get("commodity_economies") or {}
    surface_only = {k for k in all_keys if location_bound_to(ce, k) == "surface"}
    return {
        "best": best,
        # Where you'd rather buy (orbital, large pads) vs everywhere else
        # (planetary, or a medium-pad orbital outpost).
        "bulk_orbital": sorted(k for k in made if best[k]["location"] == "orbital" and best[k]["pad"] == "L"),
        "bulk_surface": sorted(k for k in made if not (best[k]["location"] == "orbital" and best[k]["pad"] == "L")),
        "surface_only": sorted(surface_only),
        "trickle": sorted(k for k in best if k not in made),
        "produced": sorted(made), "count": len(made), "of": len(all_keys),
        "missing": [{"key": k, "name": colonisation_data.commodity_name(k),
                     "made_by": sorted({x["economy"] for x in ce[k]["produced"]})}
                    for k in all_keys if k not in made],
        "haul_covered_pct": round(100 * covered / rem_total) if rem_total else None,
        "haul_covered": covered,
        "conditional": sorted(k for k in made if ce.get(k, {}).get("conditional")),
    }


def location_bound_to(ce: dict, key: str) -> str | None:
    """"surface" / "orbital" when every producer of a good is restricted to
    that kind of market (CMM Composite: surface only), else None."""
    only = {p["only"] for p in (ce.get(key) or {}).get("produced") or []}
    return next(iter(only)) if len(only) == 1 and None not in only else None


# "Max the system": one overall score, weighted to what's known to matter in
# game — population (it fills the markets), construction goods buyable in
# bulk (orbital large-pad best; surface-only goods count fully at a surface
# port) and services — with security held above a floor for safe hauling.
# The other scores have no confirmed effect, so they count lightly.
MAX_WEIGHTS = {"pop": 1.0, "bulk": 3.0, "services": 2.0, "minor": 0.1, "floor_penalty": 1.5}
SECURITY_FLOOR = 30


def goal_score(fc: dict, catalogue: dict) -> dict:
    mk = fc["markets"]
    ce = catalogue.get("commodity_economies") or {}
    sc = fc["scores"]
    cond = {k for k, v in ce.items() if v.get("conditional")}
    surface_only = set(mk.get("surface_only") or [])
    bulk_pts = 0.0
    for k, b in (mk.get("best") or {}).items():
        if b["kind"] == "bulk":
            pts = 1.0 if (b["location"] == "orbital" and b["pad"] == "L") or k in surface_only else 0.7
        else:
            pts = 0.15
        bulk_pts += pts * (0.5 if k in cond else 1.0)
    services = len(fc.get("unlocks") or [])
    sec = sc.get("sec", 0)
    w = MAX_WEIGHTS
    parts = {
        "pop": w["pop"] * (sc.get("pop", 0) + sc.get("mpop", 0)),
        "bulk": w["bulk"] * bulk_pts,
        "services": w["services"] * services,
        "minor": w["minor"] * sum(sc.get(k, 0) for k in ("tech", "wealth", "sol", "dev")),
        "security": -w["floor_penalty"] * max(0, SECURITY_FLOOR - sec),
    }
    return {"total": round(sum(parts.values()), 1), "parts": {k: round(v, 1) for k, v in parts.items()},
            "bulk_orbital": len(mk.get("bulk_orbital") or []), "bulk_surface": len(mk.get("bulk_surface") or []),
            "trickle": len(mk.get("trickle") or []), "missing": mk["of"] - len(mk.get("best") or {}),
            "of": mk["of"], "services": services, "security": sec, "security_floor": SECURITY_FLOOR,
            "population": sc.get("pop", 0), "max_population": sc.get("mpop", 0)}


def _haul(rows, cap) -> dict:
    """Materials still to deliver: everything not built, and for the next
    unbuilt site on its own (the milestone you're hauling for now)."""
    total = sum(r["tonnage"] or 0 for r in rows if not r.get("arx"))
    remaining = sum(r["remaining"] for r in rows)
    buy = Counter()
    names: dict[str, str] = {}
    for r in rows:
        for n in r["need"]:
            buy[n["key"]] += n["amount"]
            names[n["key"]] = n["name"]
    nxt = next((r for r in rows if r["state"] != "built"), None)
    nxt_need = {n["key"]: n["amount"] for n in nxt["need"]} if nxt else {}
    return {
        "total": total, "remaining": remaining,
        "trips": math.ceil(remaining / cap) if cap else None, "cargo_capacity": cap,
        "next_site": nxt["facility_name"] if nxt else None,
        "buy_list": [{"key": k, "name": names[k], "amount": a, "next": nxt_need.get(k, 0)}
                     for k, a in buy.most_common()],
    }


def observed_bills(colonisation_log: list[dict]) -> dict:
    """{tonclass: {commodity: (name, required)}} from real depot snapshots
    whose total matches a catalogue class exactly. Primary-port bills are
    keyed `<class>_primary` (they're heavier than the same port built later)."""
    out: dict[str, dict] = {}
    for r in colonisation_log:
        if r.get("kind") != "depot" or not r.get("resources"):
            continue
        total = sum(x["required"] for x in r["resources"])
        g = colonisation_data.guess_class(total, r.get("site_kind") or "unknown")
        if not g or not g["exact"]:
            continue
        key = g["tonclass"] + ("_primary" if r.get("site_kind") == "primary" else "")
        out[key] = {x["key"]: (x["name"], x["required"]) for x in r["resources"]}
    return out


# ---------------------------------------------------------------------------
# Suggested order
# ---------------------------------------------------------------------------

def suggest_order(plan: dict, catalogue: dict) -> dict:
    """Reorder a plan to reach its T3 ports as early as the points allow.

    Keeps the primary first and anything already built in place, then
    greedily: a T3 port if affordable, else a T2 port if affordable (ports
    first — they share the escalation counter, so cheaper early), else the
    T2 facility giving the most T3, else a T1 build (+1 T2), respecting
    prerequisites. Unplaceable leftovers go last in their original order.
    """
    facs = {f["id"]: f for f in catalogue["facilities"]}
    esc = catalogue["escalation"]
    sites = list(plan.get("sites") or [])
    if not sites:
        return plan
    fixed = [sites[0]] + [s for s in sites[1:] if s.get("status") == "built"]
    pool = [s for s in sites[1:] if s.get("status") != "built"]
    order = list(fixed)
    t2 = t3 = 0
    prior_ports = 0
    for i, s in enumerate(order):
        f = facs[s["facility"]]
        if i:
            c, _ = escalated_cost(f, prior_ports, esc)
            if f["port"] and f["tier"] >= 2:
                prior_ports += 1
            t2 -= c["t2"]
            t3 -= c["t3"]
        t2 += f["gives"]["t2"]
        t3 += f["gives"]["t3"]

    def placeable(s):
        f = facs[s["facility"]]
        c, _ = escalated_cost(f, prior_ports, esc)
        return (_prereq_met(f["prereq"], [o["facility"] for o in order])
                and t2 - c["t2"] >= 0 and t3 - c["t3"] >= 0), c

    def rank(s):
        f = facs[s["facility"]]
        if f["tier"] == 3:
            return 0
        if f["tier"] == 2 and f["port"]:
            return 1
        if f["tier"] == 2:
            return 2 - f["gives"]["t3"] / 10
        return 3

    while pool:
        best = None
        for s in pool:
            ok, c = placeable(s)
            if ok and (best is None or rank(s) < rank(best[0])):
                best = (s, c)
        if best is None:
            break
        s, c = best
        f = facs[s["facility"]]
        t2 += f["gives"]["t2"] - c["t2"]
        t3 += f["gives"]["t3"] - c["t3"]
        if f["port"] and f["tier"] >= 2:
            prior_ports += 1
        order.append(s)
        pool.remove(s)
    order.extend(pool)
    return {**plan, "sites": order}
