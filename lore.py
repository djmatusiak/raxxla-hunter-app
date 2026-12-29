"""Dark Wheel / Raxxla lore breadcrumbs and the Old Worlds Cluster.

Only names and hand-written lore notes live here — no coordinates, no
distances. Every system named below is resolved the same way any other
system in this app is: journal/visited-cache first, then a cached (or
explicitly fetched) EDSM lookup — see ``app.py``'s ``/api/lore``. A name that
resolves to nothing on either is not a real, flyable Elite Dangerous system
(several Dark Wheel novella names were never implemented in the game), and
the app says so rather than guessing a distance.
"""

# Old Worlds Cluster — original 1984 Elite "fixed" systems, several of which
# are canon in ED. (name, notable lore)
OLD_WORLDS_CLUSTER = [
    ("Lave",      "Dark Wheel founding system; cradle of the Pilots Federation"),
    ("Diso",      "Old Worlds Cluster; agricultural"),
    ("Leesti",    "Old Worlds Cluster; industrial"),
    ("Reorte",    "Old Worlds Cluster"),
    ("Zaonce",    "Old Worlds Cluster; banking hub in lore"),
    ("Orrere",    "Old Worlds Cluster"),
    ("Tionisla",  "Old Worlds Cluster; site of the Galactic Cemetery"),
    ("Riedquat",  "Old Worlds Cluster; close to Sol"),
    ("Uszaa",     "Old Worlds (novella)"),
    ("Quator",    "Old Worlds (novella)"),
    ("Aronar",    "Old Worlds (novella)"),
    ("Inera",     "Old Worlds (novella)"),
    ("Esuso",     "Old Worlds (novella)"),
    ("Anlian",    "Old Worlds (novella)"),
]

# Guardian Beacons — space-based structures (NOT surface ruins), first
# reported by Ram Tah (Galnet, 29 AUG 3304) in NGC 2451A, IC 2391, and the
# Synuefe EN-H region. Only appear within 1000 Ls; three Guardian Energy
# Pylons must be activated by weapon fire within a time limit, then the data
# point scans for an Ancient Key pointing to a nearby 'Medium' Guardian
# Structure (source of Guardian Vessel Blueprints — not available any other
# way). A small, partial sample from Canonn's tracking sheet — the author's own
# pre-log "ancient probe ~1500 ly from the Synuefe cluster" memory sits right
# in this same neighbourhood, which is why this list exists at all.
# Source: https://canonn.science/codex/guardian-beacons/
GUARDIAN_BEACONS = [
    ("Synuefe IT-F d12-5",              "Points to Synuefe EN-H d11-28, body 8 b — Robolobster layout"),
    ("Synuefe KU-F b44-4",              "Points to Synuefe EU-Q c21-15, body A 1 — Squid layout"),
    ("NGC 2451A Sector LX-U d2-25",     "Points to NGC 2451A Sector VJ-R c4-22, body A 1 — Stickyhand layout"),
    ("IC 2391 Sector MX-T b3-6",        "Points to IC 2391 Sector FL-X b1-7, body A 3 — Squid layout"),
    ("Synuefe QA-E b45-4",              "Points to Synuefe PF-E b45-5, body B 2 — Stickyhand layout"),
    ("Synuefe IL-N c23-15",             "Points to Synuefe IL-N c23-19, body B 2 — Squid layout"),
    ("Synuefe ZG-J c10-49",             "Points to Synuefe AH-J d10-20, body A 3 — Stickyhand layout"),
    ("Synuefe RL-C b46-6",              "Points to Synuefe EN-H d11-96, body 7 a — Stickyhand layout"),
    ("Synuefe DK-P c22-35",             "Points to Synuefe EN-H d11-29, body 6 b — Robolobster layout"),
]

# Other lore-significant nearby systems to fold into the candidate set.
OTHER_LORE_SYSTEMS = [
    ("Sol",                          "Earth; origin point"),
    ("Alpha Centauri",               "Closest stellar neighbour"),
    ("Sirius",                       "Sirius Corp HQ"),
    ("Tau Ceti",                     "Early human colony"),
    ("Vega",                         "Federation core"),
    ("Shinrarta Dezhra",             "Founders World; Pilots Federation HQ"),
    ("Achenar",                      "Imperial capital"),
    ("Asellus Primus",               "Old core world; Asellus Primary Port"),
    ("Beta Hydri",                   "Federation core"),
    ("Altair",                       "Federation territory"),
    ("Procyon",                      "Federation core"),
    ("HIP 22460",                    "Far God / Codex anomaly research site"),
    ("Merope",                       "Pleiades; Thargoid hotzone; barnacle clusters"),
    ("Maia",                         "Pleiades; thargoid activity"),
    ("Witch Head Sector IR-W c1-7",  "Witch Head Nebula — exploration target"),
]


# Dark Wheel breadcrumbs — the in-fiction clues from the Holdstock novella
# and ED-era lore that any Raxxla candidate should plausibly match.
BREADCRUMBS = [
    {
        "id": "binary_neutron",
        "name": "Binary neutron star pair",
        "weight": 50,
        "source": "Holdstock novella; community decoding of the Dark Wheel poem",
        "check": "Two neutron stars in the same system (ScanBaryCentre with neutron children).",
    },
    {
        "id": "old_worlds",
        "name": "Within the Old Worlds Cluster",
        "weight": 40,
        "source": "1984 Elite tech constraint; Dark Wheel based at Lave",
        "check": "Distance from Sol ≲ 150 LY, near the canon Old Worlds.",
    },
    {
        "id": "close_to_sol",
        "name": "Within 500 LY of Sol",
        "weight": 20,
        "source": "Pre-FSD ship range constraint",
        "check": "Reachable by 1984-era hyperdrive technology.",
    },
    {
        "id": "earthlike",
        "name": "Earth-like world present",
        "weight": 10,
        "source": "Raxxla is described as a habitable world",
        "check": "Scan event with PlanetClass = Earthlike body.",
    },
    {
        "id": "ammonia",
        "name": "Ammonia world present",
        "weight": 8,
        "source": "Frontier's exotic-habitable hint pattern",
        "check": "Scan event with PlanetClass = Ammonia world.",
    },
    {
        "id": "black_hole",
        "name": "Black hole present",
        "weight": 12,
        "source": "'Doorway to another dimension' lore",
        "check": "Scan event with StarType beginning with H (or D for white dwarf companion).",
    },
    {
        "id": "codex_entry",
        "name": "Has codex entry",
        "weight": 15,
        "source": "Frontier flags anomalies via the in-game Codex",
        "check": "Any CodexEntry event recorded in this system.",
    },
    {
        "id": "uss_unresolved",
        "name": "Has unresolved USS",
        "weight": 5,
        "source": "Unknown Signal Sources can mask hand-placed assets",
        "check": "FSSSignalDiscovered event in the system not followed by a drop.",
    },
]


# Known Elite lore signals & spectral mysteries, catalogued from Canonn's
# Background Lore Index (https://canonn.science/codex/background-lore-index/).
# `coords` is galactic XYZ where a source has actually been triangulated —
# only then can we cross-reference it against visited systems. Most of these
# have no fixed point yet (`coords: None`) and ride along as a reference
# checklist. Add coords as the community pins them down.
LORE_SIGNALS = [
    {
        "name": "The Landscape Signal (Siren Song of Raxxla)",
        "category": "Audio / spectral",
        "coords": [14.971, -25.043, 25894.964],  # Canonn triangulation, ±0.075 ly
        "location": "Galactic core, ~near Sagittarius A* (boxel shared by ~20k systems)",
        "description": (
            "Audible galaxy-wide at constant volume, repeating ~every 1:49; points "
            "toward Sgr A* and vanishes when facing away. Spectrogram renders a "
            "'landscape' with mountains, a sideways 'A', a tail-curl, and creatures "
            "near the core. Theorised to be the Raxxla story told as a frieze."
        ),
        "source": "https://canonn.science/codex/cartographics/the-landscape-signal/",
    },
    {
        "name": "Numbers Stations",
        "category": "Audio / spectral",
        "coords": None,
        "location": "Station antennas, the Bubble",
        "description": "Antennas emit non-repeating patterns of letters and digits 0-9; the sequence varies per commander.",
        "source": "https://canonn.science/codex/background-lore-index/",
    },
    {
        "name": "Cobra Signal",
        "category": "Audio / spectral",
        "coords": None,
        "location": "Ships / SRVs (unconfirmed)",
        "description": "Intermittent cockpit sound; spectrogram displays the shape of a Cobra Mk III.",
        "source": "https://canonn.science/codex/background-lore-index/",
    },
    {
        "name": "Patreus Days",
        "category": "Audio / spectral",
        "coords": None,
        "location": "Installations & Fleet Carriers",
        "description": "Spectrogram spells out 'SENATOR PATREUS YOUR DAYS ARE NUMBERED'.",
        "source": "https://canonn.science/codex/background-lore-index/",
    },
    {
        "name": "Shamash Murder Signal",
        "category": "Audio / spectral",
        "coords": None,
        "location": "Garrett Orbital / Grey Swan (Generation Ship Thetis events)",
        "description": "Signal that drove personnel to kill each other; tied to the Thetis generation-ship storyline.",
        "source": "https://canonn.science/codex/background-lore-index/",
    },
    {
        "name": "Joy Senne ICE Beacon",
        "category": "Listening post",
        "coords": None,
        "location": "Listening Post",
        "description": "Clips from the Joy Senne ICE-Cast discussing the Thargoid Advocacy Project.",
        "source": "https://canonn.science/codex/background-lore-index/",
    },
]


import math

# Galaxy-wide Raxxla search anchors: fixed points a candidate's *proximity* to is
# itself a breadcrumb, so scoring isn't purely Sol-centric. Coordinates are the
# game's canonical galactic XYZ (verified once via EDSM, then baked in so runtime
# needs no network). `weight` = points a system right on the anchor earns, tapered
# by distance band (see `nearest_anchor`).
RAXXLA_ANCHORS = [
    {"key": "core_siren", "name": "Galactic Core / Siren Song", "weight": 30,
     "coords": [14.971, -25.043, 25894.964],
     "note": "The Landscape Signal points here (near Sgr A*) — theorised to depict the Raxxla story."},
    {"key": "pleiades", "name": "Pleiades (Merope)", "weight": 15,
     "coords": [-78.59375, -149.625, -340.53125],
     "note": "Thargoid/Guardian nexus — barnacles, structures, and non-human activity."},
    {"key": "old_worlds", "name": "Old Worlds (Lave)", "weight": 12,
     "coords": [75.75, 48.75, 70.75],
     "note": "Heart of the 1984 Old Worlds Cluster; Dark Wheel founding region."},
    {"key": "witch_head", "name": "Witch Head Nebula", "weight": 12,
     "coords": [372.125, -425.65625, -730.0],
     "note": "Long-standing exploration & lore target near the Witch Head Nebula."},
    {"key": "founders", "name": "Shinrarta Dezhra", "weight": 10,
     "coords": [55.71875, 17.59375, 27.15625],
     "note": "Founders World / Pilots Federation HQ — permit-locked, Raxxla-adjacent lore."},
    {"key": "far_god", "name": "HIP 22460 (Far God)", "weight": 10,
     "coords": [-41.3125, -58.96875, -354.78125],
     "note": "Codex-anomaly research site tied to Far God / non-human lore."},
]


def _euclidean(a, b) -> float:
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def nearest_anchor(star_pos) -> dict | None:
    """Best-scoring Raxxla anchor a position is close to (or None). Points taper
    by distance band: within 50 LY = full weight, 150 = 60%, 500 = 30%, else 0.
    Returns the single strongest hit so scores don't inflate near clustered
    anchors: {key, name, dist, points, note}."""
    if not star_pos or len(star_pos) != 3:
        return None
    best = None
    for anc in RAXXLA_ANCHORS:
        d = _euclidean(star_pos, anc["coords"])
        if d <= 50:
            pts = anc["weight"]
        elif d <= 150:
            pts = round(anc["weight"] * 0.6)
        elif d <= 500:
            pts = round(anc["weight"] * 0.3)
        else:
            pts = 0
        if pts > 0 and (best is None or pts > best["points"]
                        or (pts == best["points"] and d < best["dist"])):
            best = {"key": anc["key"], "name": anc["name"],
                    "dist": round(d, 1), "points": pts, "note": anc["note"]}
    return best


def is_old_worlds(system_name: str) -> bool:
    return any(s[0].lower() == system_name.lower() for s in OLD_WORLDS_CLUSTER)


def lore_note(system_name: str) -> str | None:
    for name, note in OLD_WORLDS_CLUSTER + OTHER_LORE_SYSTEMS:
        if name.lower() == system_name.lower():
            return note
    return None
