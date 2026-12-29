"""Estimated tier: the next system a cube probably holds, and how likely it is.

Separate from the proven tier on purpose. Nothing here is proof. Every row is
a slot that no database holds (checked by id64 where the sphere can't answer)
and that **may not exist at all**. The galaxy map settles that: a name that
doesn't resolve isn't there, and the dialog's "✗ not there" button records it.

The model is empirical and local. For one mass code in one sweep, take the
cubes whose roster is fully visible (wholly inside the sphere, so every
recorded member was fetched):

* ``rosters``: how many systems each occupied cube holds (highest known
  number + 1; contiguous numbering makes that a count, or a floor of one).
* ``occupancy``: what share of those cubes hold anything at all.

Then the chance that slot *k* of a cube exists, given that slots below *P*
are known to, is the share of similar cubes that go past *k* among those that
reach *P*. For an empty cube (*P* = 0) it is scaled by occupancy.

When fewer than ``MIN_SAMPLES`` cubes sit wholly inside (anything from d
upward, at 50 ly), the occupied cubes that stick out are used instead. Their
rosters are only floors, so the chance is understated, and there is no
occupancy figure, so empty cubes get no estimate at all.

Why only one row per cube: the lowest unknown slot is the one most likely to
exist (higher numbers only exist if it does), and it's the one to plot.
"""
from __future__ import annotations

import id64

MIN_SAMPLES = 5        # cubes needed before any estimate is made
SHOW_AT = 0.30         # a row is listed at this chance or better
PROBE_AT = 0.10        # cubes leaving the sphere: slots checked down to this chance
PROBE_MAX = 30         # slots checked per cube
EST_CHECK_CAP = 1200   # slots checked per sweep
EST_CAP = 300          # rows returned


def build_models(cubes: list[dict]) -> dict:
    """Per mass code: {"rosters": [...], "occupancy": float|None, "basis": str, "n": int}.

    ``cubes`` entries: {"base", "inside", "top", "hand"} (top -1 = no member).
    """
    models = {}
    by_mc: dict[int, list[dict]] = {}
    for cb in cubes:
        if not cb["hand"]:
            by_mc.setdefault(cb["base"] & 7, []).append(cb)
    for m, cs in by_mc.items():
        inside = [cb for cb in cs if cb["inside"]]
        occ_inside = [cb["top"] + 1 for cb in inside if cb["top"] >= 0]
        if len(occ_inside) >= MIN_SAMPLES:
            models[m] = {"rosters": sorted(occ_inside), "n": len(inside),
                         "occupancy": len(occ_inside) / len(inside), "basis": "inside"}
            continue
        floors = [cb["top"] + 1 for cb in cs if cb["top"] >= 0]
        if len(floors) >= MIN_SAMPLES:
            models[m] = {"rosters": sorted(floors), "n": len(floors),
                         "occupancy": None, "basis": "floors"}
    return models


MIN_REACH = 3         # similar cubes that must reach a slot before it gets a chance
MIN_SLOTS = 10        # numbered slots needed to measure coverage


def _self_in(model: dict, cb: dict) -> bool:
    """Is this cube one of the model's own samples? Then it can't vote on itself."""
    return cb["top"] >= 0 and (model["basis"] == "floors" or cb["inside"])


def chance(model: dict, k: int, P: int, self_in: bool = False) -> float:
    """Chance slot ``k`` exists in a cube whose slots below ``P`` are known to.

    Smoothed, and zero unless ``MIN_REACH`` similar cubes reach ``P``: one or
    two cubes can't tell you anything, and a raw share of 1/1 reads as 100%.
    """
    rs = model["rosters"]
    above = sum(1 for r in rs if r > k)
    if P == 0:
        if model["occupancy"] is None or len(rs) < MIN_REACH:
            return 0.0
        n_occ, n = len(rs), model["n"]
        return (n_occ + 0.5) / (n + 1) * (above + 0.5) / (len(rs) + 1)
    reaching = [r for r in rs if r >= P]
    if self_in and P in reaching:          # this cube's own count is P exactly
        reaching.remove(P)
    reach = len(reaching)
    if reach < MIN_REACH:
        return 0.0
    above = sum(1 for r in reaching if r > k)
    return (above + 0.5) / (reach + 1)


def coverage(slots: int, missing: int) -> float | None:
    """Unrecorded rate: share of numbered slots below known ones that no
    database holds. None when too few slots were seen to say."""
    if slots < MIN_SLOTS:
        return None
    return (missing + 0.5) / (slots + 1)


def posterior(q: float, u: float) -> float:
    """Chance a slot no database holds actually exists.

    ``q``: chance it exists at all (from the rosters). ``u``: chance an
    existing system here is missing from every database (from the proven
    tier). Where everything is recorded (u near 0), absence from the
    databases means the slot almost certainly isn't there.
    """
    q = min(max(q, 0.0), 1.0)
    num = q * u
    return num / (num + (1 - q)) if num + (1 - q) > 0 else 0.0


def plan(cubes: list[dict], models: dict) -> tuple[list[dict], list[dict]]:
    """(ready, probes). ``ready``: cubes wholly inside, answered by the sphere.
    ``probes``: cubes leaving the sphere, whose next slots need an id64 check.
    """
    ready, probes = [], []
    budget = EST_CHECK_CAP
    for cb in sorted(cubes, key=lambda c: c["near"]):
        model = models.get(cb["base"] & 7)
        if cb["hand"] or model is None:
            continue
        P = cb["top"] + 1
        me = _self_in(model, cb)
        q = chance(model, P, P, me)
        if q < SHOW_AT:           # the posterior is never higher than q
            continue
        if cb["inside"]:
            ready.append({**cb, "slot": P, "q": q})
            continue
        slots = []
        k = P
        while len(slots) < PROBE_MAX and chance(model, k, P, me) >= PROBE_AT:
            slots.append(k)
            k += 1
        if budget - len(slots) < 0:
            continue
        budget -= len(slots)
        probes.append({**cb, "slots": slots})
    return ready, probes


def resolve(probe: dict, model: dict, state) -> tuple[list[int], list[int], dict | None, bool]:
    """Fold the id64 answers for one probed cube back into it.

    ``state(id64)`` gives "known", "absent" or None (not asked yet).
    Returns (proven gap slots, known slots, estimated cube or None, unchecked).

    A database knowing a higher slot raises the cube's roster: every absent
    slot below it is then *proven* to exist, not estimated.
    """
    base = probe["base"]
    states = {k: state(id64.sibling_id64(base, k)) for k in probe["slots"]}
    if any(s is None for s in states.values()):
        return [], [], None, True
    known = [k for k, s in states.items() if s == "known"]
    P = probe["top"] + 1
    top = max(known) if known else probe["top"]
    gaps = [k for k in range(P, top + 1) if states.get(k) == "absent"]
    nxt = top + 1
    if nxt not in states:              # past what was checked: nothing to say
        return gaps, known, None, False
    # Its own count only votes if the check didn't change it.
    q = chance(model, nxt, nxt, _self_in(model, probe) and top == probe["top"])
    if q < SHOW_AT:
        return gaps, known, None, False
    return gaps, known, {**probe, "top": top, "slot": nxt, "q": q}, False


def basis_text(model: dict, mc: str, P: int, u: float, cov_slots: int) -> str:
    rs = model["rosters"]
    lo, hi = rs[len(rs) // 4], rs[(3 * len(rs)) // 4]
    span = f"{lo}" if lo == hi else f"{lo}–{hi}"
    if model["basis"] == "inside":
        pool = f"{len(rs)} of {model['n']} {mc} cubes wholly inside this sweep hold known systems, typically {span} each"
    else:
        pool = (f"{len(rs)} {mc} cubes here hold known systems, at least {span} each "
                f"(counts are floors)")
    head = "No known system in this cube" if P == 0 else f"Known numbers end at {P - 1}"
    cov = (f"Around here {round(u * 100)}% of numbered systems are missing from the databases "
           f"(from {cov_slots} slots)")
    return f"{head}. {pool}. {cov}."
