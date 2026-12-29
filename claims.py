"""Leftovers — what somebody else found and walked away from.

Elite pays three separate credits for a system, and they have three separate
owners:

  * **first discovery** — the honk and the arrival-star scan, awarded per system
  * **first mapped**    — the DSS probes, awarded **per body**
  * **first footfall / first logged** — the biology, awarded per species per body

A commander who drops in, honks, FSS's the system from the entry point and jumps
out takes the first one and leaves the other two lying there. Every tool that
collapses this into "discovered: yes" throws away the part that is still worth
flying to — Thailooe YP-X e1-17 is 41 bodies, all someone else's discovery, not
one of them ever probed: 0.42M as it stands, 4.15M once probed.

``was_mapped`` is locked to the earliest scan on record and means "sold to
Universal Cartographics by anyone" — the same semantics as ``was_discovered``
(see the note in parser.py). So ``was_mapped is False and not mapped`` is the
honest test for "no probe has ever been fired at this body", by them or by you.

The biology inference: a body's genera are only revealed by a DSS scan, so a
body nobody has probed is a body whose biology nobody has *seen*, and the x5
first-logged bonus is almost certainly still open. Almost — you can land on an
unmapped body and find a plant by eye — so the UI says "likely", never "yours".

Pure and offline: it reads the parsed journal record and nothing else. The
front end computes the same numbers per system in ``systemClaims()``
(static/app.js); the two are kept deliberately identical so the Leftovers tab
and the System Info panel can never tell different stories about one system.
"""
from __future__ import annotations

import math
from typing import Iterable


def is_charted_space(rec: dict) -> bool:
    """Was this system on the charts before any commander got there?

    Nothing in charted space is a commander's first discovery, yet every body in
    it reports `WasDiscovered: false` — which is why Sol came out flagged as this
    commander's own find, Earth and all.

    Two independent tells, because neither covers the other:

    * **the impossible pair** — a body unmapped-by-nobody *and* mapped at the
      same time. Strong (248 in the bubble, 0 of 1,672 in deep space) but it can
      never fire on a **star**, since no star is ever mapped, and it never fires
      in **Sol at all**: all 40 bodies read `disc=False mapped=False`.
    * **population** — someone lives here, so somebody charted it first. Catches
      Sol (18.3 billion) and Alpha Centauri (106,811), including their stars.
    """
    if (rec.get("population") or 0) > 0:
        return True
    return any(b.get("was_discovered") is False and b.get("was_mapped") is True
               for b in (rec.get("bodies") or {}).values())


def first_discovered_by_you(body: dict) -> bool:
    """You were the first commander to log this body, and it is still yours.

    `was_discovered is False` alone is not enough, and believing it was inflated
    a real save's first-discovery count by 359 bodies — **including Founders
    World**. In charted space Elite reports `WasDiscovered: false` because no
    *commander* discovered those bodies; they were on the charts before the
    game's timeline. `is_charted_space` is the test, and it needs both of its
    tells: the impossible pair alone leaves **Sol** — where all 40 bodies read
    `disc=False mapped=False` — and every **star** in the bubble, since no star
    is ever mapped. The commander noticed before the data did: *"it's showing me
    as first discoverer of Earth and Alpha Centauri."*

    The third clause is the one people forget: a first discovery you never sold
    to Universal Cartographics is not a claim, it is cargo. Dying deletes it.
    """
    if body.get("was_discovered") is not False:
        return False
    if body.get("was_mapped") is True:
        return False
    # Stamped per body by the parser from `is_charted_space`, so this stays a
    # one-argument predicate the front end can mirror off the API payload.
    if body.get("charted_space"):
        return False
    return not body.get("scan_lost")


# --- what kind of thing is this, and can you claim anything on it? ----------
#
# "Body" is doing too much work in Elite. The journal calls four different things
# a body, and only one of them can be claimed the way an explorer means it:
#
#   star           — revealed free by the honk. Nobody "scans" one first, they
#                    just arrive first, which is the system-level first-discovery
#                    flag and should not be counted a second time per body.
#   terrestrial    — rocky/icy/metal/HMC/ELW/WW/AW. Scan it, probe it, land on it.
#   gas giant      — same claims, no landing.
#   belt cluster   — cannot be scanned, cannot be probed, worth nothing unless it
#                    happens to hold a signal, and you would only find that out by
#                    dropping into every one of them.
#
# Nyeakaa IU-M b8-0 is why this exists: "4 bodies · 4 mapped · 4 unsold" for a
# system whose four bodies are one M star and three belt clusters. Nothing there
# was scanned, nothing could be mapped, and nothing could be sold.
def is_star(body: dict) -> bool:
    return bool(body.get("star_type"))


def is_planet(body: dict) -> bool:
    """A terrestrial or a gas giant — the only things that carry scan/map value."""
    return bool(body.get("planet_class"))


def is_gas_giant(body: dict) -> bool:
    return is_planet(body) and "giant" in str(body.get("planet_class")).lower()


def is_terrestrial(body: dict) -> bool:
    return is_planet(body) and not is_gas_giant(body)


def is_belt(body: dict) -> bool:
    """Belt clusters and rings — neither star nor planet, and never claimable."""
    return not is_star(body) and not is_planet(body)


def census(rec: dict) -> dict:
    """How many of each kind, so the UI can stop calling them all "bodies"."""
    bodies = (rec.get("bodies") or {}).values()
    return {
        "stars": sum(1 for b in bodies if is_star(b)),
        "terrestrial": sum(1 for b in bodies if is_terrestrial(b)),
        "gas_giants": sum(1 for b in bodies if is_gas_giant(b)),
        "belts": sum(1 for b in bodies if is_belt(b)),
        "planets": sum(1 for b in bodies if is_planet(b)),
    }


def is_probeable(body: dict) -> bool:
    """Could a DSS probe be fired at this body at all?

    Stars cannot be mapped, and neither can belt clusters — but `was_mapped` is
    `False` for every one of them, forever, because nobody can ever map them.
    Counting those as "nobody has probed this" padded the Leftovers body count
    with **1,282 stars out of 5,138** in a real save, one system reporting "5
    bodies nobody has probed" when all five were the stars.
    """
    return is_planet(body)


def probe_open(body: dict) -> bool:
    """No probe has ever been fired at this body — by anyone, including you.

    `was_mapped` is locked to the earliest scan and means "sold to Universal
    Cartographics by anyone". `mapped` is the separate "you did it" flag — but a
    map you never sold is not a claim either, which is what `map_lost` records.
    """
    if not is_probeable(body):
        return False
    if body.get("was_mapped") is not False:
        return False
    return not (body.get("mapped") and not body.get("map_lost"))


def system_claims(rec: dict) -> dict:
    """The unclaimed ledger for one parsed system record."""
    out = {"unmapped": 0, "unmapped_value": 0, "value_now": 0, "value_mapped": 0,
           "bio_unprobed": 0, "bio_signals": 0}
    for b in (rec.get("bodies") or {}).values():
        now = b.get("value_est") or 0
        full = b.get("value_if_mapped")
        full = now if full is None else full
        out["value_now"] += now
        out["value_mapped"] += full
        if not probe_open(b):
            continue
        out["unmapped"] += 1
        out["unmapped_value"] += full - now
        bio = b.get("biological_count") or len(b.get("genera_present") or [])
        if bio:
            out["bio_unprobed"] += 1
            out["bio_signals"] += bio
    return out


def _dist(a, b) -> float | None:
    if not a or not b:
        return None
    return math.dist(a, b)


def leftovers(systems: dict, origin: Iterable[float] | None = None,
              min_value: int = 0) -> list[dict]:
    """Every system holding unclaimed first-mapped credit, richest first —
    whether the arrival star is credited to you, to someone else, or unknown.

    That per-system `first_discovery` flag answers one narrow question (who
    scanned the arrival star first) and says nothing about who did the actual
    body-by-body work — a system you found yourself can still be sitting on
    unmapped bodies and unseen biology exactly like one someone else walked
    away from. The unmapped credit is worth exactly as much either way, so
    this is the single to-do list for it; `first_discovery` rides along on
    each row as an FYI, not a filter.
    """
    origin = list(origin) if origin else None
    rows = []
    for name, rec in systems.items():
        c = system_claims(rec)
        if not c["unmapped"] or c["unmapped_value"] < min_value:
            continue
        pos = rec.get("star_pos")
        d = _dist(pos, origin)
        rows.append({
            "name": name,
            "star_pos": pos,
            "region": rec.get("region"),
            "dist_from_sol": rec.get("dist_from_sol"),
            "dist_from_here": round(d, 1) if d is not None else None,
            "bodies": len(rec.get("bodies") or {}),
            # `fully_fss` matters more here than anywhere else: an unprobed body
            # you have never even honked into existence is not a target, it's a
            # gap in your own survey.
            "fully_fss": bool(rec.get("fully_fss")),
            "visits": rec.get("visits"),
            "last_seen": rec.get("last_seen"),
            "first_discovery": rec.get("first_discovery"),
            **c,
        })
    rows.sort(key=lambda r: -r["unmapped_value"])
    return rows


def summary(rows: list[dict]) -> dict:
    """Roll-up for the tab header: the size of the pile, not just its top."""
    return {
        "systems": len(rows),
        "bodies": sum(r["unmapped"] for r in rows),
        "value": sum(r["unmapped_value"] for r in rows),
        "bio_bodies": sum(r["bio_unprobed"] for r in rows),
        "bio_signals": sum(r["bio_signals"] for r in rows),
        "nearest": min((r["dist_from_here"] for r in rows
                        if r.get("dist_from_here") is not None), default=None),
    }
