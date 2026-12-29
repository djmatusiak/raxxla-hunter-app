"""Classify FSS signals into useful (permanent / interesting) vs bubble noise.

The raw FSSSignalDiscovered stream is dominated by transient traffic — fleet
carriers, resource-extraction sites, conflict zones, generic USS — that despawn
and say nothing about a system's fixed character. This module tags each signal
so the UI can foreground the permanent, lore-relevant ones: nav & tourist
beacons, non-human (Thargoid / Guardian) contacts, and anything anomalous.

`interest`: 2 = high (always show, lore-relevant), 1 = medium (show by default,
worth a glance), 0 = noise (collapsed behind a toggle).
"""
from collections import Counter

# USS types worth surfacing — non-human, anomalous, or hand-placed.
_HIGH_USS = {
    "$USS_Type_NonHuman;": "Non-human USS",   # Thargoid
    "$USS_Type_Anomaly;": "Anomaly USS",      # codex / phenomena
}
_MED_USS = {
    "$USS_Type_Aftermath;": "Combat aftermath",  # occasionally hand-placed / lore
}
# High Grade Emissions family — the FSS-visible SignalName is always the
# generic "$USS_HighGradeEmissions;"/"$USS_DegradedEmissions;" (the honeycomb
# shows "Unidentified signal source" until scanned), but the journal's USSType
# already carries the real resolved salvage grade even at FSS-discovery time —
# confirmed 1:1 against real journals (Salvage always pairs with Degraded
# Emissions; ValuableSalvage/VeryValuableSalvage always pair with High Grade
# Emissions). No need to key off the raw SignalName at all.
_HGE_USS = {
    "$USS_Type_Salvage;": "Degraded Emissions",
    "$USS_Type_ValuableSalvage;": "Encoded Emissions",
    "$USS_Type_VeryValuableSalvage;": "High Grade Emissions",
}

# SignalType -> (category, label, interest)
_TYPE_MAP = {
    "NavBeacon": ("nav_beacon", "Nav Beacon", 2),
    "TouristBeacon": ("tourist_beacon", "Tourist Beacon", 2),
    "Titan": ("non_human", "Thargoid Titan", 2),
    "Codex": ("codex", "Codex", 2),
    "Installation": ("installation", "Installation", 1),
    "Megaship": ("megaship", "Megaship", 1),
    "StationMegaShip": ("megaship", "Megaship", 1),
    "FleetCarrier": ("carrier", "Fleet Carrier", 0),
    "SquadronCarrier": ("carrier", "Squadron Carrier", 0),
    "ResourceExtraction": ("res", "Resource Extraction", 0),
    "Combat": ("combat", "Conflict Zone", 0),
    "Station": ("station", "Station", 0),
    "Outpost": ("station", "Outpost", 0),
    "StationBoK": ("station", "Station", 0),
}

# Substrings in a signal *name* that mean "non-human / out of place" regardless
# of SignalType — catches Guardian/Thargoid surface structures and oddities.
_NONHUMAN_HINTS = ("thargoid", "guardian", "non-human", "nonhuman", "titan", "ammonia life")

# Named exploration POI that hide inside Generic / Codex / NavBeacon signals —
# beacons, listening posts, derelict generation ships, notable stellar phenomena,
# crash/wreckage sites. Matched on the localised signal *name*, most-specific
# first. Only applied to non-carrier/station signals (see `named_object` below)
# so a player fleet carrier called "…Beacon" or "GUARDIAN OF…" isn't promoted.
_NAME_POI = (
    ("notable stellar phenomena", ("stellar_phenomena", "Notable Stellar Phenomena", 2)),
    ("listening post", ("listening_post", "Listening Post", 2)),
    ("ancient probe", ("ancient_probe", "Ancient Probe", 2)),
    ("generation ship", ("generation_ship", "Generation Ship", 2)),
    ("compromised navigation beacon", ("beacon", "Compromised Nav Beacon", 2)),
    ("colonisation beacon", ("beacon", "Colonisation Beacon", 1)),
    ("comms beacon", ("beacon", "Comms Beacon", 1)),
    ("visitor beacon", ("tourist_beacon", "Visitor Beacon", 2)),
    ("crash site", ("crash", "Crash Site", 1)),
    ("crashed", ("crash", "Crash Site", 1)),
    ("salvageable wreckage", ("wreckage", "Salvageable Wreckage", 1)),
    ("wreckage", ("wreckage", "Wreckage", 1)),
)

# Categories the UI groups under "Landmarks & phenomena" rather than plain signals.
LANDMARK_CATEGORIES = frozenset({
    "nav_beacon", "tourist_beacon", "beacon", "listening_post", "ancient_probe",
    "generation_ship", "stellar_phenomena", "wreckage", "crash",
})


def classify_signal(signal_type: str | None, uss_type: str | None = None,
                    signal_name: str | None = None, spawning_state: str | None = None) -> dict:
    st = signal_type or ""
    name = (signal_name or "").lower()
    # Fleet carriers and stations carry player/procedural names that routinely
    # contain "beacon", "guardian", "ship" etc. — skip name matching for them so
    # they stay classified by type (as bubble noise) and don't fake a landmark.
    named_object = st in ("FleetCarrier", "SquadronCarrier") or st.startswith("Station")

    # Colonisation depots arrive as Installations (or a station type, in orbit),
    # but they're temporary: the site is replaced by the finished port.
    if "construction site:" in name and st not in ("FleetCarrier", "SquadronCarrier"):
        return {"category": "construction", "label": "Construction Site", "interest": 1}

    if not named_object:
        # Named exploration POI (beacons / phenomena / generation ships / …).
        for hint, (cat, label, interest) in _NAME_POI:
            if hint in name:
                return {"category": cat, "label": label, "interest": interest}
        # Name-based non-human catch — highest lore relevance.
        if any(h in name for h in _NONHUMAN_HINTS):
            return {"category": "non_human", "label": "Non-human", "interest": 2}

    if st == "USS":
        if uss_type in _HIGH_USS:
            cat = "non_human" if uss_type == "$USS_Type_NonHuman;" else "anomaly"
            return {"category": cat, "label": _HIGH_USS[uss_type], "interest": 2}
        if uss_type in _MED_USS:
            return {"category": "uss", "label": _MED_USS[uss_type], "interest": 1}
        if uss_type in _HGE_USS:
            # Still noise-tier (bubble-common), but a distinct label instead of
            # vanishing into the generic "USS" bucket — and the BGS state that
            # spawned it, when the journal carries one, for context.
            out = {"category": "hge", "label": _HGE_USS[uss_type], "interest": 0}
            if spawning_state:
                out["detail"] = spawning_state
            return out
        return {"category": "uss", "label": "USS", "interest": 0}

    if st in _TYPE_MAP:
        cat, label, interest = _TYPE_MAP[st]
        return {"category": cat, "label": label, "interest": interest}

    # "Generic" is the game's catch-all SignalType — it covers both truly
    # anonymous blips and named one-off objects (rescue ships, FNS tribute
    # ships, memorials, ancient probes, …) that don't have a dedicated type
    # of their own. A name means someone/something bothered to name it, so
    # surface it instead of burying it with fleet-carrier noise; unnamed
    # generics stay noise.
    if st == "Generic":
        return {"category": "generic", "label": "Generic", "interest": 1 if name else 0}

    # Any other station variant (StationCoriolis, StationONeilCylinder, …) is
    # bubble furniture — noise. (StationMegaShip is handled in _TYPE_MAP above.)
    if st.startswith("Station"):
        return {"category": "station", "label": "Station", "interest": 0}

    # Unknown / novel signal types default to medium so nothing new is hidden.
    return {"category": "other", "label": st or "Signal", "interest": 1}


def collapse(raw: list[dict]) -> list[dict]:
    """Classify a system's raw signals, one row per distinct signal.

    The same signal is logged again on every visit. Each row keeps the first
    sighting as `timestamp`, the latest as `last_seen`, and how many separate
    times it was logged as `times_seen` (several copies in one arrival — three
    conflict zones, say — share a timestamp and count once)."""
    rows: dict[tuple, dict] = {}
    times: dict[tuple, set] = {}
    for s in raw:
        key = (s.get("signal_name"), s.get("signal_type"), s.get("uss_type"))
        times.setdefault(key, set()).add(s.get("timestamp"))
        if key not in rows:
            rows[key] = {**s, **classify_signal(s.get("signal_type"), s.get("uss_type"),
                                                s.get("signal_name"), s.get("spawning_state"))}
    for key, row in rows.items():
        stamps = sorted(t for t in times[key] if t)
        row["timestamp"] = stamps[0] if stamps else None
        row["last_seen"] = stamps[-1] if stamps else None
        row["times_seen"] = len(stamps) or 1
    return list(rows.values())


# Non-hotspot surface signal labels — everything else in a body's other_signals
# is a mineral ring hotspot (Painite, Alexandrite, Low Temp. Diamonds, …).
_NON_HOTSPOT = {"Thargoid", "Guardian", "Human"}


def system_notables(rec: dict) -> dict:
    """System-level roll-up of notable recorded signals, from the journal record:
    non-human presence (Thargoid / Guardian), notable stellar phenomena, and the
    set of mineral ring hotspots. Powers the System Info summary + sweep badges."""
    thargoid = guardian = phenomena = False
    hotspots: set[str] = set()

    for b in (rec.get("bodies") or {}).values():
        for label in (b.get("other_signals") or {}):
            low = label.lower()
            if "thargoid" in low:
                thargoid = True
            elif "guardian" in low:
                guardian = True
            elif label not in _NON_HOTSPOT and "human" not in low:
                hotspots.add(label)

    for m in rec.get("alien_materials") or []:
        k = (m.get("kind") or "").lower()
        if "thargoid" in k:
            thargoid = True
        elif "guardian" in k:
            guardian = True

    ceremonial = False
    for u in rec.get("investigated_uss") or []:
        if u.get("uss_type") == "$USS_Type_NonHuman;":
            thargoid = True
        elif u.get("uss_type") == "$USS_Type_Ceremonial;":
            ceremonial = True

    for p in rec.get("surface_pois") or []:
        if p.get("kind") == "thargoid":
            thargoid = True
        elif p.get("kind") == "guardian":
            guardian = True
        elif p.get("kind") == "phenomena":
            phenomena = True

    # A Notable Stellar Phenomenon you actually dropped into (SupercruiseDestinationDrop)
    # — catches NSPs the FSS signal list and Codex both miss (already-discovered
    # ones fire no fresh Codex entry, and not every NSP shows up as a signal source).
    if any(lm.get("category") == "stellar_phenomena" for lm in rec.get("visited_landmarks") or []):
        phenomena = True

    for s in rec.get("signals") or []:
        cat = classify_signal(s.get("signal_type"), s.get("uss_type"),
                              s.get("signal_name"))["category"]
        if cat == "stellar_phenomena":
            phenomena = True
        elif cat == "non_human":
            thargoid = True

    return {
        "thargoid": thargoid,
        "guardian": guardian,
        "phenomena": phenomena,
        "ceremonial": ceremonial,
        "hotspots": sorted(hotspots),
    }


def summarize(classified: list[dict]) -> dict:
    """Aggregate a list of classified signals for the UI header + noise toggle."""
    noise_labels = Counter(s["label"] for s in classified if s.get("interest", 0) == 0)
    return {
        "total": len(classified),
        "interesting": sum(1 for s in classified if s.get("interest", 0) >= 1),
        "noise": sum(1 for s in classified if s.get("interest", 0) == 0),
        # Descending so the biggest noise sources (usually carriers) lead.
        "noise_by_label": dict(noise_labels.most_common()),
    }
