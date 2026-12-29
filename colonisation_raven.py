"""Raven Colonial's system file, in and out of a colony plan.

Raven Colonial (https://ravencolonial.com, GPL v3) hands a system out with Download and takes
the same file back with Restore, on its system page. The file is the whole system: its own
body numbers, and an id for everything already built. So a plan never goes out alone. merge()
puts it into the file Raven gave, and what is built there stays. Nothing here uses the network.
"""
from __future__ import annotations

import time

# Hunter's facility -> Raven's names for its layouts, from its site-data.ts. The first one
# with a "?" is how Raven writes "layout not chosen yet".
LAYOUTS = {
    "outpost_civilian": ("vesta",), "outpost_commercial": ("plutus",), "outpost_industrial": ("vulcan",),
    "outpost_military": ("nemesis",), "outpost_scientific": ("prometheus",), "outpost_pirate": ("dysnomia",),
    "coriolis": ("no_truss", "dual_truss", "quad_truss", "no truss", "coriolis"), "asteroid": ("asteroid",),
    "orbis": ("apollo", "artemis", "orbis"), "ocellus": ("ocellus",), "dodec": ("dodec", "quint_truss", "dec_truss"),
    "inst_satellite": ("angelia", "eirene", "hermes"), "inst_comms": ("aletheia", "pistis", "soter"),
    "inst_spacefarm": ("demeter",), "inst_pirate": ("apate", "laverna"), "inst_mining": ("euthenia", "phorcys"),
    "inst_relay": ("enodia", "ichnaea"), "inst_military": ("alastor", "vacuna"),
    "inst_security": ("dicaeosyne", "eunomia", "nomos", "poena"), "inst_government": ("harmonia",),
    "inst_medical": ("asclepius", "eupraxia"), "inst_research": ("astraeus", "coeus", "dione", "dodona"),
    "inst_tourist": ("hedone", "opora", "pasithea"), "inst_spacebar": ("bacchus", "dionysus"),
    "pout_civilian": ("atropos", "clotho", "decima", "hestia", "lachesis", "nona"),
    "pout_industrial": ("bia", "hephaestus", "mefitis", "opis", "ponos", "tethys"),
    "pout_scientific": ("ananke", "antevorta", "fauna", "necessitas", "porrima", "providentia"),
    "lpp": ("aphrodite", "hera", "poseidon", "zeus"),
    "set_agriculture": ("consus",), "set_agriculture_medium": ("annona", "picumnus"), "set_agriculture_large": ("ceres", "fornax"),
    "set_extraction": ("ourea",), "set_extraction_medium": ("mantus", "orcus"), "set_extraction_large": ("aerecura", "erebus"),
    "set_industrial": ("fontus",), "set_industrial_medium": ("meteope", "minthe", "palici"), "set_industrial_large": ("gaea",),
    "set_military": ("ioke",), "set_military_medium": ("bellona", "enyo", "polemos"), "set_military_large": ("minerva",),
    "set_bio": ("pheobe",), "set_bio_medium": ("asteria", "caerus"), "set_bio_large": ("chronos",),
    "set_tourism": ("aergia",), "set_tourism_medium": ("comus", "gelos", "comos"), "set_tourism_large": ("fufluns",),
    "hub_extraction": ("tartarus",), "hub_civilian": ("aegle",), "hub_exploration": ("tellus_e",), "hub_outpost": ("io",),
    "hub_scientific": ("athena", "caelus"), "hub_military": ("alala", "ares"), "hub_refinery": ("silenus",),
    "hub_hightech": ("janus",), "hub_industrial": ("eunostus", "molae", "tellus_i", "tellus"),
}
_FACILITY = {name: facility for facility, names in LAYOUTS.items() for name in names}
STARTED = ("build", "complete", "demolish")     # in the game already, whatever a plan says


def is_file(doc) -> bool:
    return (isinstance(doc, dict) and isinstance(doc.get("name"), str) and "id64" in doc
            and isinstance(doc.get("sites"), list) and isinstance(doc.get("bodies"), list))


def facility(build_type) -> str | None:
    """Hunter's facility for one of Raven's build types, or None for one that isn't decided."""
    name = str(build_type or "").replace(" (primary)", "").strip().lower()
    return _FACILITY.get(name.rstrip("?"))


def _build_type(fac: str) -> str:
    names = LAYOUTS[fac]
    return names[0] if len(names) == 1 else names[0] + "?"


def _check(doc: dict) -> None:
    if not is_file(doc):
        raise ValueError("That isn't a file from Raven Colonial. Use Download on the system's page there.")
    ok = all(isinstance(b, dict) and type(b.get("num")) is int and isinstance(b.get("name"), str) for b in doc["bodies"])
    sites = all(isinstance(s, dict) and isinstance(s.get("id"), str) and s["id"] for s in doc["sites"])
    if not ok or not sites:
        raise ValueError("That Raven Colonial file is damaged. Download it again.")


def read(doc: dict, kept: dict | None = None) -> tuple[dict, list[str]]:
    """(plan, names of what couldn't be read) from Raven's file. `kept` is the plan it replaces:
    slot counts Raven doesn't know, and the layout options, carry over from it."""
    _check(doc)
    kept = kept or {}
    body = {b["num"]: b["name"] for b in doc["bodies"]}
    arx = {s["uid"] for s in kept.get("sites") or [] if s.get("arx")}
    sites, unread = [], []
    for s in doc["sites"]:
        fac = facility(s.get("buildType"))
        if fac is None or s.get("status") == "demolish":
            unread.append(str(s.get("name") or s.get("buildType") or "?")[:80])
            continue
        sites.append({"uid": s["id"], "facility": fac, "body": body.get(s.get("bodyNum")), "name": str(s.get("name") or ""), "arx": s["id"] in arx,
                      "status": "built" if s.get("status") == "complete" else "plan"})
    slots = {name: dict(v) for name, v in (kept.get("slots") or {}).items()}
    for num, pair in (doc["slots"] if isinstance(doc.get("slots"), dict) else {}).items():
        name = body.get(int(num)) if str(num).lstrip("-").isdigit() else None
        if name and isinstance(pair, list) and len(pair) == 2:
            for where, n in zip(("orbital", "surface"), pair):
                if type(n) is int and 0 <= n <= 20:
                    slots.setdefault(name, {})[where] = n
    return {**{k: kept[k] for k in ("options", "slot_totals") if k in kept}, "sites": sites, "slots": slots}, unread


def merge(system: str, plan: dict, doc: dict, names: dict[str, str]) -> tuple[dict, dict]:
    """(Raven's file with the plan in it, what changed). The plan's order is the build order.
    Only planned sites of Raven's that the plan doesn't have are taken away."""
    _check(doc)
    if doc["name"].strip().casefold() != system.strip().casefold():
        raise ValueError(f"That file is for {doc['name']}, not {system}.")
    num = {b["name"].casefold(): b["num"] for b in doc["bodies"]}
    theirs = {s["id"]: s for s in doc["sites"]}
    where = lambda s: num.get((s.get("body") or "").casefold(), -1)

    # The same site by its id first, then anything alike on the same body.
    pairs, left = {}, dict(theirs)
    for i, s in enumerate(plan["sites"]):
        if s["uid"] in left:
            pairs[i] = left.pop(s["uid"])
    for i, s in enumerate(plan["sites"]):
        if i in pairs:
            continue
        alike = [t for t in left.values() if facility(t.get("buildType")) == s["facility"] and t.get("bodyNum", -1) == where(s)]
        if alike:
            best = min(alike, key=lambda t: (t.get("name") != s.get("name"), (t.get("status") == "complete") != (s["status"] == "built")))
            pairs[i] = left.pop(best["id"])

    out, added, changed, unplaced = [], 0, 0, []
    used = {str(s.get("name") or "").casefold() for s in theirs.values()}
    stamp = int(time.time() * 1000)
    for i, s in enumerate(plan["sites"]):
        old = pairs.get(i)
        if old is None:
            name = base = s.get("name") or names.get(s["facility"], s["facility"])
            n = 1
            while name.casefold() in used:
                n += 1
                name = f"{base} {n}"
            used.add(name.casefold())
            out.append({"id": f"x{stamp + i}", "name": name, "bodyNum": where(s), "buildType": _build_type(s["facility"]),
                        "status": "complete" if s["status"] == "built" else "plan"})
            added += 1
        elif old.get("status") in ("complete", "demolish"):
            out.append(old)
            continue
        else:
            new = dict(old)
            if facility(old.get("buildType")) != s["facility"]:
                new["buildType"] = _build_type(s["facility"])
            if where(s) != -1:
                new["bodyNum"] = where(s)
            if s.get("name"):
                new["name"] = s["name"]
            if s["status"] == "built":
                new["status"] = "complete"
            changed += new != old
            out.append(new)
        if where(s) == -1:
            unplaced.append(out[-1]["name"])

    stay = [s for s in left.values() if s.get("status") in STARTED or facility(s.get("buildType")) is None]
    gone = [s for s in left.values() if s not in stay]
    # Raven takes the first site as the primary port.
    first = doc["sites"][0]["id"] if doc["sites"] else None
    out = stay + out if any(s["id"] == first for s in stay) else out + stay

    slots = {**(doc["slots"] if isinstance(doc.get("slots"), dict) else {})}
    for name, v in (plan.get("slots") or {}).items():
        n = num.get(name.casefold())
        if n is not None and ("orbital" in v or "surface" in v):
            pair = slots.get(str(n)) or [-1, -1]
            slots[str(n)] = [v.get("orbital", pair[0]), v.get("surface", pair[1])]

    new = {k: v for k, v in doc.items() if k not in ("cmdr", "primaryPortId", "revs")}
    new.update(sites=out, slots=slots, idxCalcLimit=None,
               deleteIDs=sorted({*(doc.get("deleteIDs") or []), *(s["id"] for s in gone)}))
    return new, {"added": added, "changed": changed, "stay": len(stay), "removed": [str(s.get("name") or "?") for s in gone],
                 "unplaced": unplaced}
