"""Unrecorded systems around a Spiral Sweep centre: the proven tier.

"Unrecorded" means no community database we can check (EDSM, Spansh, the
local id64 map) and none of your own records (journals, VisitedStarsCache)
holds the system. It never means "undiscovered": only Frontier knows that. Many
of these turn out to be systems someone discovered and never uploaded. The
journal settles each one when you arrive (see `settle`).

Two kinds of evidence, both proof that the system exists:

* **plotted**: a NavRoute.json entry. The game gave us its real name, star
  class and exact StarPos, so it gets an exact distance.
* **gap**: a missing sequence number in a boxel. Elite numbers a boxel's
  systems contiguously from 0, so a known ``d8-5`` proves ``d8-0`` to ``d8-4``
  exist. The name comes from procgen. The position is only known to the cube,
  so these get a distance *range*, never a single number.

A cube that sticks out of the sphere needs one more check. The EDSM list is a
sphere, so such a cube can have members EDSM knows that simply weren't
fetched, and they would look unrecorded. That is the false positive (Stuemeae
UY-S b3-0) that got the July version removed. So a gap in a cube that isn't
wholly inside is only listed once EDSM and Spansh, asked by id64, both say
they don't have it (`check_by_id64`). Never by name: the slot can be a
catalogue star (Synuefai GR-T d4-0 is HIP 13666). Most of the proof lives in these cubes: a d cube is
80 ly across, wider than most sweeps.

A cube holding any catalogue or hand-named system (HIP, Gliese, Sol) is not
judged at all. Hand-placed systems don't follow the contiguous numbering, so
the "gaps" there are not proof of anything. Around Sol that rule removes about
60 false entries.

There is deliberately no estimated tier here: a boxel with no known member
proves nothing, and guessing its population is a separate, later model.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import id64
import procgen
import unrecorded_estimate as est
from config import CFG

try:
    import regions
except Exception:                     # region map missing: hit rate goes galaxy-wide
    regions = None

MASS_CODES = "abcdefgh"
# In userdata/, beside the colonisation plans: your own history,
# not a cache that can be refetched.
STORE = CFG.userdata_dir / "unrecorded_ledger.json"
LIST_CAP = 400                        # rows returned to the dialog, best first
CHECK_CAP = 1000                      # names asked of EDSM per sweep (20 requests)

# What a cube of each mass code could hold. Neutron stars from d, black holes
# from e, Wolf-Rayets only in h: community rules of thumb (Guru951's
# infographic), not confirmed game rules. The UI says so.
MASS_HOLDS = {
    "a": "brown dwarfs (L/T/Y)",
    "b": "red dwarfs (M)",
    "c": "K/G dwarfs",
    "d": "F/A stars · neutron stars possible",
    "e": "B stars · neutron stars, black holes possible",
    "f": "B giants · neutron stars, black holes possible",
    "g": "O stars · neutron stars, black holes possible",
    "h": "most massive · black holes, neutron stars, Wolf-Rayets possible",
}


def _potential(mass_code: str) -> int:
    """Rank weight from the rules of thumb above."""
    return {"d": 1, "e": 2, "f": 2, "g": 2, "h": 3}.get(mass_code, 0)


def _star_potential(star_class: str | None) -> int | None:
    """Rank weight from a plotted system's real StarClass, when the game gave one."""
    if not star_class:
        return None
    s = star_class.upper()
    if s == "H" or s.startswith("SUPERMASSIVE"):
        return 4
    if s == "N" or s.startswith("W"):
        return 3
    if s in ("O", "B") or s.startswith("D"):     # white dwarfs (DA, DB, ...) too
        return 2
    return 0


def cube_distance_range(center: tuple, base: int) -> tuple[float, float]:
    """(nearest, farthest) distance from ``center`` to any point of the cube."""
    cx, cy, cz = id64.decode_coords(base)
    h = id64.boxel_size(base) / 2
    near = math.sqrt(sum(max(abs(p - c) - h, 0.0) ** 2
                         for p, c in zip(center, (cx, cy, cz))))
    far = math.sqrt(sum((abs(p - c) + h) ** 2 for p, c in zip(center, (cx, cy, cz))))
    return near, far


def cubes_in_range(center: tuple, radius: float) -> dict[int, tuple[float, float]]:
    """Every boxel, of every mass code, that reaches into the sphere.

    ``{base id64: (nearest, farthest)}``. This is the whole grid, known members
    or not: plain geometry, no data needed. Sample points one cube-width apart
    across the bounding box (ends included) land in every cube it touches.
    """
    out: dict[int, tuple[float, float]] = {}
    for m in range(8):
        b = 10.0 * (1 << m)
        steps = max(1, math.ceil(2 * radius / b))
        axis = [[c - radius + min(i * b, 2 * radius) for i in range(steps + 1)] for c in center]
        for x in axis[0]:
            for y in axis[1]:
                for z in axis[2]:
                    base = id64.boxel_at_coords((x, y, z), m)
                    if base in out:
                        continue
                    near, far = cube_distance_range(center, base)
                    if near <= radius:
                        out[base] = (near, far)
    return out


def read_navroute(journal_dir: Path | None) -> list[dict]:
    """Route entries from NavRoute.json: {name, id64, pos, star_class}.

    The journal's NavRoute event carries no route, only the file does. A
    cleared route, a missing file or a half-written one all give []."""
    if not journal_dir:
        return []
    try:
        doc = json.loads((Path(journal_dir) / "NavRoute.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for hop in (doc or {}).get("Route") or []:
        try:
            out.append({"name": hop["StarSystem"], "id64": int(hop["SystemAddress"]),
                        "pos": [float(v) for v in hop["StarPos"]],
                        "star_class": hop.get("StarClass")})
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _is_procedural(name: str) -> bool:
    try:
        import naming
        return naming.classify(name) == "procedural"
    except Exception:
        return True


def find(center: dict, radius: float, edsm_rows: list, spansh_ids: set,
         spansh_state: str, local_systems: dict, dump_addrs: set,
         plotted: list) -> dict:
    """Proven-unrecorded systems within ``radius`` of ``center``.

    Pure: reads only what it is handed, touches no disk and no network.
    ``plotted`` is NavRoute entries (current route plus ones seen earlier).

    Gaps in cubes that stick out of the sphere come back in ``to_check``, not
    ``systems``: they need an id64 check before they can be listed (see
    ``check_by_id64``).
    """
    c = (center["x"], center["y"], center["z"])

    known: set[int] = set()
    known_names: set[str] = set()
    named: dict[int, str] = {}
    for r in edsm_rows or []:
        if r.get("id64") is not None:
            known.add(int(r["id64"]))
            if r.get("name"):
                named[int(r["id64"])] = r["name"]
        if r.get("name"):
            known_names.add(r["name"].lower())
    known |= {int(a) for a in spansh_ids}
    known |= {int(a) for a in dump_addrs}
    for nm, rec in local_systems.items():
        if rec.get("system_address"):
            known.add(int(rec["system_address"]))
            named.setdefault(int(rec["system_address"]), nm)
        known_names.add(nm.lower())

    out: list[dict] = []
    seen: set[int] = set()

    # Plotted: exact name, class and position straight from the game.
    for hop in plotted:
        a = hop["id64"]
        if a in known or a in seen or hop["name"].lower() in known_names:
            continue
        d = math.dist(c, hop["pos"])
        if d > radius:
            continue
        mc = MASS_CODES[a & 7]
        sp = _star_potential(hop.get("star_class"))
        out.append({
            "id64": a, "name": hop["name"], "name_verified": True,
            "tier": "plotted", "mass_code": mc, "holds": MASS_HOLDS[mc],
            "star_class": hop.get("star_class"), "checked": None,
            "dist_min": round(d, 2), "dist_max": round(d, 2), "exact": True,
            "potential": sp if sp is not None else _potential(mc),
        })
        seen.add(a)

    # Gaps: every member that proves a boxel's roster, grouped by boxel.
    members: dict[int, int] = {}
    hand: set[int] = set()
    for a in known | {h["id64"] for h in plotted}:
        b = id64.boxel_base(a)
        n2 = id64.boxel_n2(a)
        if n2 > members.get(b, -1):
            members[b] = n2
        if a in named and not _is_procedural(named[a]):
            hand.add(b)
    # The grid first: every cube reaching into the sweep, then what is known
    # about each. A cube with no known member is reported, not skipped
    # silently: nothing can be proven there yet (that is the estimated tier's
    # job), and an empty stretch on the map is usually exactly that.
    judged = skipped_hand = 0
    cubes = {mc: {"in_range": 0, "empty": 0, "single": 0, "hand": 0, "judged": 0}
             for mc in MASS_CODES}
    cube_info: list[dict] = []
    # Coverage: how many numbered slots below known ones are missing from the
    # databases. The estimated tier needs it: where everything is recorded, a
    # slot nobody has is most likely not there.
    cov = {mc: {"slots": 0, "missing": 0, "out_gaps": 0} for mc in MASS_CODES}
    for base, (near, far) in cubes_in_range(c, radius).items():
        mc = MASS_CODES[base & 7]
        cell = cubes[mc]
        cell["in_range"] += 1
        top = members.get(base, -1)
        cube_info.append({"base": base, "near": round(near, 1), "far": round(far, 1),
                          "inside": far <= radius, "top": top, "hand": base in hand})
        if top < 0:
            cell["empty"] += 1        # no known member: proves nothing
            continue
        if base in hand:
            cell["hand"] += 1         # hand-placed members break the numbering
            skipped_hand += 1
            continue
        if top == 0:
            cell["single"] += 1       # only slot 0 known: nothing missing below it
            continue
        cell["judged"] += 1
        judged += 1
        inside = far <= radius
        cv = cov[mc]
        cv["slots"] += top                   # slots 0..top-1, each known or a gap
        for n2 in range(top):
            a = id64.sibling_id64(base, n2)
            if a in known or a in seen:
                continue
            if inside:
                cv["missing"] += 1
            else:
                cv["out_gaps"] += 1          # settled by the id64 check
            out.append({
                "id64": a, "name": None, "name_verified": None,
                "tier": "gap", "mass_code": mc, "holds": MASS_HOLDS[mc],
                "star_class": None,
                # Wholly inside: the sphere already answers for both databases.
                # Sticking out: they have to be asked by id64.
                "checked": "sphere" if inside else None,
                "dist_min": round(near, 1), "dist_max": round(far, 1), "exact": False,
                "potential": _potential(mc),
            })
            seen.add(a)

    # Ranked before naming: procgen is the slow part, and a dense boxel can
    # hold thousands of gaps of which only the best are shown or checked.
    out.sort(key=lambda r: (-r["potential"], r["tier"] != "plotted", r["dist_min"], r["id64"]))
    ready: list[dict] = []
    to_check: list[dict] = []
    for r in out:
        if len(ready) >= LIST_CAP and len(to_check) >= CHECK_CAP:
            break
        if r["name"] is None:
            nm = procgen.generate_name(r["id64"])
            r["name_verified"] = nm is not None
            if nm is None:
                nm = procgen.likely_ha_name(r["id64"])
            if not nm or nm.lower() in known_names:
                continue
            r["name"] = nm
        if r["tier"] == "gap" and r["checked"] is None:
            if len(to_check) < CHECK_CAP:
                to_check.append(r)
        elif len(ready) < LIST_CAP:
            ready.append(r)
    return {
        "systems": ready,
        "to_check": to_check,
        "plotted": sum(1 for r in ready if r["tier"] == "plotted"),
        "boxels_judged": judged,
        "boxels_hand": skipped_hand,
        "cubes": cubes,
        # Private to check_by_id64, which turns it into the "estimated" list.
        "_est": {**_estimate_plan(cube_info, known_names), "cov": cov},
        # A Spansh index that isn't complete can't rule anything out, so some
        # rows may be systems Spansh has. Said in the dialog.
        "spansh_state": spansh_state,
    }


def _name_for(a: int, known_names: set[str]) -> tuple[str, bool] | None:
    nm = procgen.generate_name(a)
    verified = nm is not None
    nm = nm or procgen.likely_ha_name(a)
    if not nm or nm.lower() in known_names:
        return None
    return nm, verified


def _estimate_plan(cube_info: list[dict], known_names: set[str]) -> dict:
    models = est.build_models(cube_info)
    ready, probes = est.plan(cube_info, models)
    return {"models": models, "ready": ready, "probes": probes,
            "known_names": known_names}


def _est_row(cb: dict, model: dict, checked: str, known_names: set[str],
             u: float, cov_slots: int) -> dict | None:
    a = id64.sibling_id64(cb["base"], cb["slot"])
    got = _name_for(a, known_names)
    if got is None:
        return None
    mc = MASS_CODES[cb["base"] & 7]
    return {
        "id64": a, "name": got[0], "name_verified": got[1],
        "tier": "estimated", "mass_code": mc, "holds": MASS_HOLDS[mc],
        "chance": round(cb["chance"], 2), "known_in_cube": cb["top"] + 1,
        "basis": est.basis_text(model, mc, cb["top"] + 1, u, cov_slots), "model": model["basis"],
        "unrecorded_rate": round(u, 3),
        "checked": checked, "dist_min": cb["near"], "dist_max": cb["far"], "exact": False,
        "potential": _potential(mc),
    }


def check_by_id64(listing: dict, cache_path: Path, providers: list[str],
                  fetchers: dict | None = None) -> dict:
    """Ask the community databases about the gaps in cubes that stick out of the sphere.

    By id64, never by name. A slot's procedural name is not the only name it
    can have: Synuefai GR-T d4-0 is HIP 13666, a catalogue star both EDSM and
    Spansh hold under its HIP name with exactly that id64. A name check called
    it unrecorded; an id64 check finds it.

    ``providers`` are the databases that must all say "don't have it" before a
    gap is listed (the enabled ones, even offline). ``fetchers`` maps a
    provider to ``fn(ids) -> set of ids it knows`` (raises on a network
    failure); None means a live refresh, which uses cached answers only.
    Answers are cached per id64 in ``cache_path``. A gap any database has is
    dropped; one without an answer from every provider counts as ``unchecked``.
    """
    pending = listing.pop("to_check", [])
    plan_ = listing.pop("_est", None) or {"models": {}, "ready": [], "probes": [], "known_names": set()}
    probe_ids = [id64.sibling_id64(pr["base"], k) for pr in plan_["probes"] for k in pr["slots"]]
    all_ids = [r["id64"] for r in pending] + probe_ids
    try:
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    failed = False
    if fetchers:
        now = int(time.time())
        changed = False
        for prov, fn in fetchers.items():
            # Anything one database already has needs no second opinion.
            ask = [a for a in dict.fromkeys(all_ids)
                   if prov not in cache.get(str(a), {})
                   and not any(v is True for k, v in cache.get(str(a), {}).items() if k != "at")]
            for i in range(0, len(ask), 50):
                batch = ask[i:i + 50]
                try:
                    have = {int(a) for a in fn(batch)}
                except Exception:
                    failed = True
                    break
                for a in batch:
                    cache.setdefault(str(a), {})[prov] = a in have
                    cache[str(a)]["at"] = now
                changed = True
        if changed:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(cache), encoding="utf-8")

    def state(a: int) -> str | None:
        ans = cache.get(str(a), {})
        if any(ans.get(p) is True for p in providers):
            return "known"            # a database has it (maybe under another name)
        if not providers or any(p not in ans for p in providers):
            return None
        return "absent"

    checked_by = "+".join(providers)
    unchecked = 0
    cov = {mc: dict(v) for mc, v in plan_.get("cov", {}).items()}
    for mc, v in cov.items():
        v["slots"] -= v["out_gaps"]        # counted back in as they are answered
    for r in pending:
        st = state(r["id64"])
        if st is None:
            unchecked += 1
            continue
        v = cov[r["mass_code"]]
        v["slots"] += 1
        if st == "absent":
            v["missing"] += 1
            r["checked"] = checked_by
            listing["systems"].append(r)

    # Estimated tier. Kept in its own list: never mixed with the proven one.
    names = plan_["known_names"]
    estimated = []
    est_unchecked = 0
    listed = {r["id64"] for r in listing["systems"]}
    resolved = []
    for pr in plan_["probes"]:
        model = plan_["models"][pr["base"] & 7]
        gaps, known_slots, cb, open_ = est.resolve(pr, model, state)
        if open_:
            est_unchecked += 1
            continue
        resolved.append((pr, model, gaps, cb))
        v = cov[MASS_CODES[pr["base"] & 7]]
        v["slots"] += len(gaps) + len(known_slots)
        v["missing"] += len(gaps)
    pooled_slots = sum(v["slots"] for v in cov.values())
    pooled_missing = sum(v["missing"] for v in cov.values())

    def rate(mc):
        v = cov.get(mc, {"slots": 0, "missing": 0})
        u = est.coverage(v["slots"], v["missing"])
        if u is not None:
            return u, v["slots"]
        u = est.coverage(pooled_slots, pooled_missing)
        return (u, pooled_slots) if u is not None else (None, 0)

    def add_est(cb, model, checked):
        mc = MASS_CODES[cb["base"] & 7]
        u, n = rate(mc)
        if u is None:
            return
        p = est.posterior(cb["q"], u)
        if p < est.SHOW_AT:
            return
        row = _est_row({**cb, "chance": p}, model, checked, names, u, n)
        if row:
            estimated.append(row)

    for cb in plan_["ready"]:
        add_est(cb, plan_["models"][cb["base"] & 7], "sphere")
    for pr, model, gaps, cb in resolved:
        mc = MASS_CODES[pr["base"] & 7]
        for k in gaps:            # a database knew a higher slot: these are proven now
            a = id64.sibling_id64(pr["base"], k)
            got = _name_for(a, names)
            if got is None or a in listed:
                continue
            listed.add(a)
            listing["systems"].append({
                "id64": a, "name": got[0], "name_verified": got[1],
                "tier": "gap", "mass_code": mc, "holds": MASS_HOLDS[mc],
                "star_class": None, "checked": checked_by,
                "dist_min": pr["near"], "dist_max": pr["far"], "exact": False,
                "potential": _potential(mc),
            })
        if cb:
            add_est(cb, model, checked_by)

    listing["systems"].sort(
        key=lambda r: (-r["potential"], r["tier"] != "plotted", r["dist_min"], r["id64"]))
    listing["total"] = len(listing["systems"])
    listing["systems"] = listing["systems"][:LIST_CAP]
    estimated.sort(key=lambda r: (-r["potential"], -r["chance"], r["dist_min"], r["id64"]))
    listing["estimated_total"] = len(estimated)
    listing["estimated"] = estimated[:est.EST_CAP]
    listing["estimated_unchecked"] = est_unchecked
    listing["coverage"] = {mc: {"slots": v["slots"], "missing": v["missing"]}
                           for mc, v in cov.items() if v["slots"]}
    if regions is not None:
        for r in listing["systems"] + listing["estimated"]:
            r.setdefault("region", regions.region_for_id64(r["id64"]))
    listing["unchecked"] = unchecked
    listing["check_failed"] = failed
    return listing


# --- Ledger: what was listed, and how the journal settled it ------------------

def _load(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(doc, dict):
            doc.setdefault("listed", {})
            doc.setdefault("plotted", {})
            return doc
    except (OSError, ValueError):
        pass
    return {"version": 1, "listed": {}, "plotted": {}}


def _save(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    tmp.replace(path)


def remember_plotted(path: Path, route: list[dict]) -> list[dict]:
    """Add the current route to the ledger's plotted store and return all of it.

    NavRoute.json is overwritten on every plot and emptied on arrival, so a
    route seen once is kept here until the system turns up in your records."""
    doc = _load(path)
    changed = False
    for hop in route:
        k = str(hop["id64"])
        if k not in doc["plotted"]:
            doc["plotted"][k] = hop
            changed = True
    if changed:
        _save(path, doc)
    return list(doc["plotted"].values())


def settle(path: Path, listing: dict, local_systems: dict) -> dict:
    """Record what was listed, settle what you've since flown to, report hit rates.

    On arrival the main star's Scan carries WasDiscovered, already parsed into
    ``first_discovery``: True means you are the first, False means somebody
    discovered it and never uploaded it. A visit with no arrival scan (a
    VisitedStarsCache-only record) can't settle anything and stays open.
    """
    doc = _load(path)
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    changed = False
    for r in (listing.get("systems") or []) + (listing.get("estimated") or []):
        k = str(r["id64"])
        if k not in doc["listed"]:
            doc["listed"][k] = {"name": r["name"], "tier": r["tier"],
                                "region": r.get("region"), "mass_code": r["mass_code"],
                                "listed_at": now}
            if r["tier"] == "estimated":
                doc["listed"][k]["chance"] = r["chance"]   # kept to calibrate against
            changed = True

    by_addr = {int(rec["system_address"]): rec for rec in local_systems.values()
               if rec.get("system_address")}
    for k, ent in doc["listed"].items():
        if ent.get("outcome") in ("first", "known"):
            continue                  # a visit is final; a "not there" mark isn't
        rec = by_addr.get(int(k))
        if rec is None or rec.get("first_discovery") is None:
            continue
        ent["outcome"] = "first" if rec["first_discovery"] else "known"
        ent["settled_at"] = now
        changed = True
    # A plotted hop you've now got a record of is done with.
    for k in [k for k in doc["plotted"] if int(k) in by_addr]:
        del doc["plotted"][k]
        changed = True
    if changed:
        _save(path, doc)

    rates: dict[str, dict] = {}
    settled = []
    est_stats = {"first": 0, "known": 0, "absent": 0, "open": 0, "said": 0.0, "settled": 0}
    proven_absent = 0
    for k, ent in doc["listed"].items():
        out = ent.get("outcome")
        if ent.get("tier") == "estimated":
            # The estimated tier keeps its own score, never mixed with proven.
            if not out:
                est_stats["open"] += 1
                continue
            est_stats[out] += 1
            est_stats["said"] += ent.get("chance") or 0
            est_stats["settled"] += 1
            settled.append({"id64": int(k), **ent})
            continue
        if not out:
            continue
        settled.append({"id64": int(k), **ent})
        if out == "absent":
            proven_absent += 1      # a proof that failed: should never happen
            continue
        reg = ent.get("region") or "Unknown region"
        cell = rates.setdefault(reg, {"region": reg, "first": 0, "known": 0})
        cell[out] += 1
    settled.sort(key=lambda e: e.get("settled_at") or "", reverse=True)
    first = sum(c["first"] for c in rates.values())
    known = sum(c["known"] for c in rates.values())
    n = est_stats.pop("settled")
    said = est_stats.pop("said")
    est_stats["settled"] = n
    est_stats["expected"] = round(said / n, 2) if n else None   # mean chance given
    return {
        "hit_rate": sorted(rates.values(), key=lambda c: -(c["first"] + c["known"])),
        "first": first, "known": known, "proven_absent": proven_absent,
        "open": sum(1 for e in doc["listed"].values()
                    if not e.get("outcome") and e.get("tier") != "estimated"),
        "estimated": est_stats,
        "recent": settled[:10],
    }


def mark_absent(path: Path, id64v: int) -> bool:
    """You searched the galaxy map and the system isn't there. Only you can
    record that: the journal can't see a system that doesn't exist."""
    doc = _load(path)
    ent = doc["listed"].get(str(int(id64v)))
    if ent is None or ent.get("outcome") in ("first", "known"):
        return False
    ent["outcome"] = "absent"
    ent["settled_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    _save(path, doc)
    return True
