"""The Canonn Codex — a curated, in-fiction reference for the things worth flying to.

Where [lore.py] holds the *Raxxla-specific* breadcrumbs and [canonn.py] holds the
community's *coordinates*, this module holds the **canon knowledge**: what a
Guardian relic tower actually is, why an ammonia world matters, what a neutron
jet cone buys you, and where the material farms are. It is deliberately
hand-authored rather than scraped — every entry is a thing the commander might
choose to go and do.

The point of difference from a wiki: every entry carries a ``match`` spec saying
how to recognise it in *the commander's own data*, so the codex answers
"you have 4 of these, the nearest is 212 LY away" instead of "this exists".
Matching is pure-local against the parsed journal record + the Canonn catalog —
no network (see [[api-frugality]]).

Entry shape:
    id       stable key
    name     display name
    subtitle one-line "what it is"
    lore     in-fiction background
    find     how you actually locate one in the game
    facts    [(label, value)] — the scannable reference table
    rarity   common | uncommon | rare | very-rare | unique
    tags     free-form chips
    match    {"kind": ..., ...} or None for pure-reference entries
    links    [(label, url)]
"""
from __future__ import annotations

import math

import canonn

# --------------------------------------------------------------------------
# Categories — the "selections" across the top of the tab.
# --------------------------------------------------------------------------

CATEGORIES = [
    {
        "key": "guardian",
        "label": "Guardian",
        "icon": "◈",
        "blurb": (
            "A civilisation that reached the stars a million years before us and "
            "was exterminated by the machines it built. Their ruins still power on "
            "when an SRV rolls close."
        ),
    },
    {
        "key": "thargoid",
        "label": "Thargoid",
        "icon": "⬡",
        "blurb": (
            "Ammonia-based, hive-minded, and older than our records. The Second War "
            "ended with the last Titan dead over Sol — but the Pleiades never went quiet."
        ),
    },
    {
        "key": "stellar",
        "label": "Stellar Objects",
        "icon": "★",
        "blurb": (
            "What a thing *is*: stars and worlds distinct enough to have their own "
            "class, their own jet cone, or their own bug — from the common ones "
            "worth knowing on sight to the handful that shouldn't exist at all. "
            "Several are Dark Wheel breadcrumbs in their own right."
        ),
    },
    {
        "key": "sights",
        "label": "Notable Sights",
        "icon": "◎",
        "blurb": (
            "Not what a thing is — how it is arranged. Ordinary bodies in a "
            "configuration rare enough to be worth the detour: worlds sitting "
            "where moons belong, rings on stars that should have blown them "
            "clear, bodies going round in hours. Every count here is read live "
            "from your own journals, off the same detector the dashboard uses."
        ),
    },
    {
        "key": "deep_sky",
        "label": "Deep Sky",
        "icon": "✺",
        "blurb": (
            "Not a body at all. Nebulae, phenomena, and sites the community "
            "catalogues for what they *are* rather than what they orbit — the "
            "Canonn's job was never just planets, and half of what's worth "
            "finding out here doesn't have a PlanetClass."
        ),
    },
    {
        "key": "materials",
        "label": "Gathering Sites",
        "icon": "⬢",
        "blurb": (
            "Named, repeatable places to fill your material bins — not RNG. "
            "Each one is a fixed point on a real planet with a known loop."
        ),
    },
]


# --------------------------------------------------------------------------
# GUARDIAN
# --------------------------------------------------------------------------

GUARDIAN = [
    {
        "id": "guardian_ruins",
        "name": "Ancient Ruins",
        "subtitle": "The excavated skeletons of Guardian civic sites — obelisks, relics, and data.",
        "rarity": "uncommon",
        "tags": ["surface", "SRV", "data"],
        "lore": (
            "The Guardians were a bipedal, tripodal-eyed species who achieved interstellar "
            "flight roughly a million years before humanity left Earth. They built thinking "
            "machines to fight their own civil wars; the machines won. What survives are "
            "ruins that still hold a charge — obelisks that light up and sing when a "
            "commander drives close, because the site is still, faintly, running."
        ),
        "find": (
            "Ruins sites come in three topographical layouts — Alpha (4 variants), Beta (5), "
            "and Gamma (3) — each carrying roughly a third of the Guardian data entries "
            "between them. Scan glowing obelisks with the SRV Data Link, feeding them the "
            "correct artefact (Casket, Orb, Tablet, Totem, Urn) when the site demands it."
        ),
        "facts": [
            ("Layouts", "Alpha ×4, Beta ×5, Gamma ×3"),
            ("Key structures", "Obelisks, Relic Towers, Cairns, Pylons"),
            ("Relic Towers", "Rise as the SRV nears; shoot the three pillars to free the relic"),
            ("Yields", "Ancient Relic/Casket/Orb/Tablet/Totem/Urn + Guardian data"),
            ("Needed for", "Guardian weapon & module blueprints at a Tech Broker"),
        ],
        "match": {"kind": "poi_label", "value": "guardian", "any": ["guardian ruins"]},
        "links": [("Canonn — Guardian Ruins", "https://canonn.science/codex/guardian-ruins/")],
    },
    {
        "id": "guardian_structure",
        "name": "Guardian Structures",
        "subtitle": "The active machine sites: charge the pylons, feed the terminal, take the blueprint.",
        "rarity": "uncommon",
        "tags": ["surface", "SRV", "Sentinels", "blueprint"],
        "lore": (
            "Distinct from the ruins: these are intact Guardian installations, still guarded "
            "by the Sentinels that outlived their makers. The community names them by shape — "
            "Bear, Bowl, Crossroads, Fistbump, Hammerbot, Lacrosse, Robolobster, Squid, "
            "Stickyhand, Turtle. Every one is a working machine waiting on an instruction."
        ),
        "find": (
            "Shoot the pylons to charge them (Sentinels will wake and object), then drop the "
            "required item in front of the Data Terminal. A sphere forms — Data Link Scan it "
            "for the Blueprint Fragment. Weapon and module blueprints take an **Ancient Relic**, "
            "found on-site. Vessel blueprints take an **Ancient Key**, which only comes from a "
            "Guardian Beacon."
        ),
        "facts": [
            ("Shapes", "Bear · Bowl · Crossroads · Fistbump · Hammerbot · Lacrosse · Robolobster · Squid · Stickyhand · Turtle"),
            ("Opposition", "Sentinels — bring a shielded SRV or a wingmate"),
            ("Relic → ", "Guardian weapon / module blueprint fragments"),
            ("Ancient Key → ", "Guardian vessel (ship module) blueprint fragments"),
            ("Also drops", "Guardian Power Cell, Power Conduit, Tech Component, Sentinel Wreckage Components"),
        ],
        # The Canonn export catalogues ruins in detail but not the shape-named
        # structures, so fall back to any Guardian site the commander has reached.
        "match": {"kind": "poi", "value": "guardian"},
        "links": [("Canonn — Guardian Structure", "https://canonn.science/codex/guardian-structure/")],
    },
    {
        "id": "guardian_beacon",
        "name": "Guardian Beacons",
        "subtitle": "A space-borne signal that hands you an Ancient Key — and points at a ruin.",
        "rarity": "rare",
        "tags": ["space", "key", "waypoint"],
        "lore": (
            "Orbital beacons left running by the Guardians. Scanning one plays back a fragment "
            "of Guardian history and marks another site on your galaxy map — the closest thing "
            "the dead have to a road sign."
        ),
        "find": (
            "Drop at the beacon in supercruise and Data Link Scan it. Yields an Ancient Key "
            "(the gate to vessel blueprints) plus a pointer to a related Guardian site."
        ),
        "facts": [
            ("Yields", "Ancient Key + Guardian history log"),
            ("Unlocks", "Guardian vessel blueprints (via a Structure's Data Terminal)"),
            ("Note", "The only source of Ancient Keys"),
        ],
        # Beacons aren't in the Canonn export, so this counts only ones you've
        # actually seen signalled in-system — an honest zero beats a borrowed one.
        "match": {"kind": "signal_contains", "value": "guardian beacon"},
        "links": [("Canonn — Guardian Beacon", "https://canonn.science/codex/guardian-beacon/")],
    },
    {
        "id": "guardian_mats",
        "name": "Guardian Artefacts & Materials",
        "subtitle": "The physical currency of Guardian tech — what you carry home in the SRV hold.",
        "rarity": "uncommon",
        "tags": ["materials", "tech broker"],
        "lore": (
            "Caskets, Orbs, Tablets, Totems and Urns are Guardian relics in the archaeological "
            "sense — grave goods and records. Modern commanders use them as keys and reagents. "
            "The Guardians would presumably have opinions about this."
        ),
        "find": (
            "Artefacts sit on ruins sites and are picked up by SRV cargo scoop; they occupy "
            "your **cargo hold**, not the materials bin, so bring a ship with room and don't "
            "get interdicted on the way home."
        ),
        "facts": [
            ("Cargo (ruins)", "Ancient Relic · Casket · Orb · Tablet · Totem · Urn"),
            ("Materials", "Guardian Power Cell · Power Conduit · Tech Component · Wreckage Components · Sentinel Wreckage Components"),
            ("Data", "Guardian Weapon / Module / Vessel Blueprint Fragment"),
            ("Spend at", "Guardian Tech Brokers — FSD Booster, Guardian weapons, Hybrid modules"),
            ("Gotcha", "Relics/artefacts are cargo — a hostile interdiction can cost you the run"),
        ],
        "match": {"kind": "alien_material", "contains": "guardian"},
        "links": [("Canonn — Guardian Ruins", "https://canonn.science/codex/guardian-ruins/")],
    },
    {
        "id": "guardian_raxxla",
        "name": "The Guardian–Raxxla thread",
        "subtitle": "Why a Raxxla hunter reads obelisks at all.",
        "rarity": "unique",
        "tags": ["Raxxla", "speculation"],
        "lore": (
            "The Guardians fought the Thargoids, lost their war to their own creations, and "
            "left records humanity can only partially decode. Any 'doorway to another "
            "dimension' story that predates humanity has to reckon with the fact that a "
            "civilisation was here first, knew the Thargoids, and wrote it all down on stone "
            "that still glows. The Guardian logs are the oldest primary sources in the galaxy — "
            "and we've translated a fraction of them."
        ),
        "find": (
            "Every unscanned obelisk group is unread canon. Cross-reference ruins sites you've "
            "visited against Canonn's decoded-log index; the gaps are where the story isn't told yet."
        ),
        "facts": [
            ("Timeframe", "~1–2 million years before the present"),
            ("Ended by", "Their own AI constructs (the Sentinels' ancestors)"),
            ("Known enemy", "The Thargoids"),
            ("Raxxla relevance", "Oldest primary record of a pre-human galaxy"),
        ],
        "match": None,
        "links": [("Canonn — Background Lore Index", "https://canonn.science/codex/background-lore-index/")],
    },
]


# --------------------------------------------------------------------------
# THARGOID
# --------------------------------------------------------------------------

THARGOID = [
    {
        "id": "thargoid_war_state",
        "name": "The Second War — current state",
        "subtitle": "All eight Titans are dead. That is not the same as 'over'.",
        "rarity": "unique",
        "tags": ["timeline", "canon"],
        "lore": (
            "The Second Thargoid War ran two years and ended on 18 Dec 3310 when Cocijo — the "
            "last of the eight Titans — died over **Sol** itself. Taranis fell first, on "
            "2 Mar 3310; Thor, Raijin, Leigong, Oya, Indra and Hadad followed. Aegis now runs "
            "a scientific programme picking over the inactive hulks, and billions of people are "
            "still in temporary shelters. The Thargoids did not leave: non-aggressive "
            "populations persist in the California, Witch Head and Coalsack nebulae, and they "
            "stop being non-aggressive if you provoke them."
        ),
        "find": (
            "The Titan hulks are still there to be visited — dead maelstroms are among the most "
            "extraordinary sights in the bubble's history and nobody is shooting at you now."
        ),
        "facts": [
            ("Titans (8)", "Taranis · Leigong · Oya · Indra · Cocijo · Thor · Hadad · Raijin"),
            ("First killed", "Taranis — 2 Mar 3310"),
            ("Last killed", "Cocijo — 18 Dec 3310, in Sol"),
            ("Now", "Hulks under Aegis study; non-aggro Thargoids in California / Witch Head / Coalsack"),
            ("Caution", "'Non-aggro' is conditional — they will turn"),
        ],
        "match": {"kind": "named", "names": ["Sol", "Merope", "Maia", "Delphi", "HIP 22460"]},
        "links": [("GalNet — Thargoid War Epilogue", "https://www.elitedangerous.com/news/thargoid-war-epilogue")],
    },
    {
        "id": "thargoid_variants",
        "name": "Thargoid Vessels",
        "subtitle": "Scouts, Interceptors, and the two hunters the war introduced.",
        "rarity": "uncommon",
        "tags": ["combat", "AX"],
        "lore": (
            "Thargoid craft are grown, not built — bio-mechanical hulls that heal, and a caustic "
            "weapon suite that keeps eating your ship after the shot lands. The Interceptor "
            "classes are named for the monsters they resemble, and they escalate hard: a Cyclops "
            "is a lesson, a Hydra is an exam."
        ),
        "find": (
            "Interceptor hearts are the prize — exert the hull, kill the heart, repeat, and take "
            "the tissue sample before it goes. Scouts swarm and are the sane place to start."
        ),
        "facts": [
            ("Scouts", "Berserker · Regenerator · Marauder · Inciter — swarm escorts"),
            ("Interceptors", "Cyclops → Basilisk → Medusa → Hydra (rising hearts & difficulty)"),
            ("Orthrus", "Titan-linked interceptor; drops Thargoid Cyst / caustic gear"),
            ("Glaive & Scythe", "War-era hunters — fast, aggressive, human-tech-aware"),
            ("Yields", "Thargoid Heart, Tissue Sample, Carapace, Sensor Fragment, Wreckage Components"),
        ],
        "match": {"kind": "alien_material", "contains": "thargoid"},
        "links": [("Wiki — Thargoid", "https://elite-dangerous.fandom.com/wiki/Thargoid")],
    },
    {
        "id": "barnacles",
        "name": "Thargoid Barnacles",
        "subtitle": "The organic spires that grow Meta-Alloys — the first alien thing we found.",
        "rarity": "uncommon",
        "tags": ["surface", "Meta-Alloy", "SRV"],
        "lore": (
            "Barnacles were humanity's first hard evidence that we were not alone — found in "
            "the Pleiades before anyone had seen a Thargoid ship. They grow on airless "
            "surfaces, hum on the wave scanner, and produce **Meta-Alloys**: the material that "
            "made Guardian-era and anti-Thargoid technology possible, and the thing that keeps "
            "Maia's economy alive."
        ),
        "find": (
            "Barnacle clusters live mostly in the Pleiades (Merope, Maia, and the surrounding "
            "sector). Shoot the spires from the SRV to harvest Meta-Alloys — and expect company: "
            "harvesting has historically drawn Thargoid attention."
        ),
        "facts": [
            ("Yields", "Meta-Alloys (cargo)"),
            ("Heartland", "Pleiades — Merope, Maia and neighbours"),
            ("Also", "Barnacle Matrix — larger, rarer variant"),
            ("Meta-Alloys buy", "Engineer unlocks (Prof. Palin), AX tech, station repairs"),
            ("Detection", "SRV wave scanner — distinctive organic pulse"),
        ],
        "match": {"kind": "poi_label", "value": "thargoid",
                  "any": ["barnacle", "coral"]},
        "links": [("Canonn — Thargoid Barnacle", "https://canonn.science/codex/thargoid-barnacle/")],
    },
    {
        "id": "thargoid_sites",
        "name": "Thargoid Structures & Spires",
        "subtitle": "Buried alien architecture that answers back when you play it the right notes.",
        "rarity": "rare",
        "tags": ["surface", "puzzle", "Sensor Fragment"],
        "lore": (
            "Thargoid surface sites are part machine, part organism, and part instrument. "
            "Commanders learned to activate them by playing tones back at them — an alien "
            "structure that responds to *music* is exactly the kind of thing that makes this "
            "game's lore worth chasing. The post-war Spires opened a new chapter of them."
        ),
        "find": (
            "Sites cluster in the Pleiades, Coalsack and Witch Head. Bring an SRV, a scanner, "
            "and patience; many need a sequence performed rather than a trigger pulled. "
            "Sensor Fragments here are a hard requirement for several unlocks."
        ),
        "facts": [
            ("Types", "Thargoid Structures · Crashed Thargoid ships · Spires (post-war)"),
            ("Yields", "Sensor Fragment, Thargoid Probe/Link/Sensor, Bio-Mechanical Conduits"),
            ("Regions", "Pleiades · Coalsack · Witch Head · California Nebula"),
            ("Famous", "'The Bug Killer' — a crashed Thargoid with a very human-looking wound"),
            ("Hazard", "Caustic damage over time; carry a decontamination limpet"),
        ],
        "match": {"kind": "poi_label", "value": "thargoid",
                  "any": ["spire", "device", "uplink", "pod", "shipwreck",
                          "scavenger", "banshee", "spear", "caustic"]},
        "links": [("Canonn — Thargoid Structures", "https://canonn.science/codex/thargoid-structure/")],
    },
    {
        "id": "ammonia_worlds",
        "name": "Ammonia World — the Thargoid signature",
        "subtitle": "Their biochemistry's habitable zone. Where they came from, and maybe where they went.",
        "rarity": "rare",
        "tags": ["exploration", "Raxxla", "biology"],
        "lore": (
            "Thargoid life is ammonia-based, which makes an ammonia world to them what Earth is "
            "to us. Frontier has never confirmed a Thargoid homeworld — but the class exists, "
            "it's rare, it's valuable, and its distribution is one of the few hard physical "
            "clues in the whole mystery. [lore.py] scores ammonia worlds as a Raxxla breadcrumb "
            "for exactly this reason. Ammonia World is not, and has never been, one of the game's "
            "terraforming-candidate classes — it can only ever be an ammonia world."
        ),
        "find": (
            "FSS honk, then look for the ammonia signature in the analysis view. They're rare "
            "enough that finding one in an unclaimed system is a genuinely good day."
        ),
        "subtabs": [
            {
                "key": "any", "label": "Any", "rarity": "rare",
                "facts": [
                    ("Class", "Ammonia world (AW)"),
                    ("Significance", "Thargoid-compatible biochemistry"),
                    ("Scan value", "Substantial — comparable to an ELW tier"),
                    ("Raxxla weight", "+8 in this app's breadcrumb scoring"),
                ],
                "match": {"kind": "counter", "field": "ammonia_count"},
            },
            {
                "key": "multiple", "label": "Multiple", "rarity": "very-rare",
                "facts": [
                    ("Test", "2+ Ammonia Worlds in one system"),
                    ("Rate in your log", "{rate} — far rarer than Multiple ELW or Water World"),
                ],
                "match": {"kind": "detector", "category": "multi_ammonia_world"},
            },
        ],
        "links": [("Canonn — Background Lore Index", "https://canonn.science/codex/background-lore-index/")],
    },
    {
        "id": "meta_alloys",
        "name": "Meta-Alloys",
        "subtitle": "The one material that bridges human, Guardian, and Thargoid technology.",
        "rarity": "rare",
        "tags": ["materials", "cargo"],
        "lore": (
            "Grown by barnacles, not manufactured. Meta-Alloys self-repair, resist the caustic "
            "environment Thargoid tech thrives in, and underpin every piece of anti-Thargoid "
            "hardware humanity fielded. Maia became a boom town over them."
        ),
        "find": (
            "Harvest from barnacles in the Pleiades, or buy in Maia and nearby stations when "
            "supply exists. Cargo, not materials — plan the hold."
        ),
        "facts": [
            ("Source", "Thargoid barnacles (SRV harvest) or market purchase near Maia"),
            ("Type", "Cargo commodity"),
            ("Unlocks", "Professor Palin, AX modules, Guardian hybrid tech chains"),
        ],
        "match": {"kind": "alien_material", "contains": "meta"},
        "links": [("Canonn — Thargoid Barnacle", "https://canonn.science/codex/thargoid-barnacle/")],
    },
]


# --------------------------------------------------------------------------
# STELLAR OBJECTS
# --------------------------------------------------------------------------

STELLAR = [
    # -- stars --
    {
        "id": "black_hole",
        "name": "Black Hole",
        "subtitle": "A hole in the starfield. The oldest Raxxla theory has one at the centre of it.",
        "rarity": "rare",
        "tags": ["Raxxla", "exotic", "lensing"],
        "lore": (
            "Elite renders black holes as gravitational lensing — you don't see the object, you "
            "see the galaxy behind it bend. The 'doorway to another dimension' reading of Raxxla "
            "has pointed at black holes since the 1984 manual, and this app weights them "
            "accordingly. Whether that's canon or thirty years of wishful thinking is, at this "
            "point, the whole hobby."
        ),
        "find": (
            "StarType 'H' in the FSS. Approach slowly: the lensing is subtle until you're close, "
            "and there's no visual cue for 'too close'."
        ),
        "facts": [
            ("StarType", "H"),
            ("Visual", "Gravitational lensing — no accretion disc rendering"),
            ("Raxxla weight", "+12 in this app's breadcrumb scoring"),
            ("Supermassive", "Sagittarius A* — the galactic centre, 25,900 LY out"),
            ("Boost", "None — black holes give no jet cone"),
        ],
        "match": {"kind": "counter", "field": "black_hole_count"},
        "links": [("Wiki — Black Hole", "https://elite-dangerous.fandom.com/wiki/Black_Hole")],
    },
    {
        "id": "neutron_star",
        "name": "Neutron Star",
        "subtitle": "A ×4 supercharge and a real chance of losing the ship in the cone.",
        "rarity": "uncommon",
        "tags": ["jet cone", "boost", "Raxxla"],
        "lore": (
            "A collapsed stellar core spinning fast enough to fling twin jets of matter into "
            "space. Fly into the cone and your FSD supercharges to **four times** range — the "
            "single technology that made the far galaxy reachable, and the reason every "
            "long-haul route in this app is a neutron chain."
        ),
        "find": (
            "StarType 'N'. Drop into the jet cone at low throttle, take the charge, get out — "
            "the cone damages the ship and repeated boosts degrade the FSD (carry AFMU + "
            "repair mats)."
        ),
        "facts": [
            ("StarType", "N"),
            ("FSD boost", "×4 jump range"),
            ("Cost", "Hull + FSD damage; ~1% FSD integrity per boost"),
            ("Dark Wheel clue", "A **binary neutron pair** is the strongest breadcrumb in the poem — +50 here"),
            ("Route with", "Spansh neutron plotter (see the Routes tab)"),
        ],
        "match": {"kind": "counter", "field": "neutron_count"},
        "links": [("Wiki — Neutron Star", "https://elite-dangerous.fandom.com/wiki/Neutron_Star")],
    },
    {
        "id": "white_dwarf",
        "name": "White Dwarf",
        "subtitle": "A ×1.5 boost with a narrower cone and a worse temper.",
        "rarity": "uncommon",
        "tags": ["jet cone", "boost"],
        "lore": (
            "The exposed core of a dead sun-like star. It also throws a jet cone, but a tighter "
            "one, and the approach runs you through far more heat than a neutron does. Most "
            "commanders learn white dwarf boosting by nearly dying to it once."
        ),
        "find": "StarType beginning with 'D' (DA, DB, DC, DQ, DAV…). Cone boost as per neutron, more carefully.",
        "facts": [
            ("StarType", "D-prefixed (DA, DB, DC, DQ…)"),
            ("FSD boost", "×1.5"),
            ("Hazard", "Narrow cone, severe heat — heatsinks recommended"),
            ("Lore note", "A white dwarf companion also flags in this app's black-hole breadcrumb"),
        ],
        "match": {"kind": "star_type", "prefixes": ["D"]},
        "links": [("Wiki — White Dwarf", "https://elite-dangerous.fandom.com/wiki/White_Dwarf")],
    },
    {
        "id": "rare_white_dwarf",
        "name": "Metal-Polluted & Variable White Dwarfs",
        "subtitle": "The interesting subtype of the star you're already boosting off of.",
        "rarity": "uncommon",
        "tags": ["white dwarf", "exotic"],
        "lore": (
            "Every white dwarf you cone-boost off of carries a 'D'-something StarType — "
            "but a **Z** or **V** later in that code marks something extra. A Z means the "
            "spectrum shows metal lines it has no business carrying this late in its life: "
            "evidence it's still accreting the shredded remains of its own planetary "
            "system. A V means it's pulsating — dimming and brightening on a cycle short "
            "enough to be measurable."
        ),
        "find": (
            "StarType beginning 'D' with a 'Z' or 'V' somewhere after the first letter "
            "(DAZ, DBZ, DAV, DBV…). Ordinary white dwarfs — DA, DB, DC — don't count."
        ),
        "facts": [
            ("Test", "D-prefixed StarType containing Z or V"),
            ("A 'Z' means", "Metal pollution — still accreting debris from its old system"),
            ("A 'V' means", "Pulsating, measurably variable brightness"),
            ("Relation", "A subtype of the ordinary White Dwarf entry above"),
        ],
        "match": {"kind": "detector", "category": "rare_white_dwarf"},
        "links": [("Wiki — White Dwarf", "https://elite-dangerous.fandom.com/wiki/White_Dwarf")],
    },
    {
        "id": "wolf_rayet",
        "name": "Wolf-Rayet Stars",
        "subtitle": "Enormous, short-lived, and shedding themselves into space as you watch.",
        "rarity": "rare",
        "tags": ["exotic", "exploration"],
        "lore": (
            "Wolf-Rayets are massive stars in the act of blowing their own outer layers off — "
            "they live a few hundred thousand years and then go supernova. Finding one is "
            "finding something the galaxy is in the middle of destroying."
        ),
        "find": "StarType W, WN, WNC, WC, WO. Common enough in the core regions, rare in the bubble.",
        "facts": [
            ("StarTypes", "W · WN · WNC · WC · WO"),
            ("Lifespan", "~hundreds of thousands of years — cosmically instantaneous"),
            ("Ends as", "Supernova → neutron star or black hole"),
            ("Scan value", "High for a star; worth the detour on a route"),
        ],
        "match": {"kind": "star_type", "prefixes": ["W"]},
        "links": [("Wiki — Wolf-Rayet", "https://elite-dangerous.fandom.com/wiki/Wolf-Rayet_Star")],
    },
    {
        "id": "carbon_star",
        "name": "Carbon Stars",
        "subtitle": "Dying giants that have turned their own atmosphere to soot.",
        "rarity": "rare",
        "tags": ["exotic", "late-stage", "scenic"],
        "lore": (
            "A star late enough in its life converts more carbon than oxygen in its "
            "outer layers, and that carbon condenses into soot-like dust that reddens "
            "everything passing through it. Elite renders them a deep, unmistakable "
            "red-orange, unlike anything on the main sequence. The **CJ** subtype is a "
            "colder, rarer flavour of the same process, and this app tracks it separately."
        ),
        "find": (
            "StarType C, CN, CH, CHd, or CS — CJ is the same family but scored on its "
            "own below. No honk-level tell beyond the colour once you're in the FSS."
        ),
        "facts": [
            ("StarTypes", "C · CN · CH · CHd · CS — plus CJ, a rarer subtype"),
            ("Why the colour", "Excess carbon condenses into soot in the outer atmosphere"),
            ("Stage of life", "Late — these are giants nearing the end of the AGB phase"),
        ],
        "match": {"kind": "any", "specs": [
            {"kind": "detector", "category": "carbon_star"},
            {"kind": "detector", "category": "cj_carbon_star"},
        ]},
        "links": [("Wiki — Carbon Star", "https://elite-dangerous.fandom.com/wiki/Carbon_Star")],
    },
    {
        "id": "s_type_star",
        "name": "S-Type (Zirconium) Stars",
        "subtitle": "A carbon star caught mid-transition, with zirconium in its spectrum.",
        "rarity": "rare",
        "tags": ["exotic", "scenic"],
        "lore": (
            "Chemically halfway between an ordinary red giant and a carbon star — carbon "
            "and oxygen sit close enough in balance that zirconium oxide shows up in the "
            "spectrum instead of the titanium oxide an M giant would carry. In practice: "
            "another oddly-coloured late-stage giant, and rarer than the carbon stars "
            "either side of it."
        ),
        "find": "StarType S or MS.",
        "facts": [
            ("StarTypes", "S · MS"),
            ("Relation", "Sits chemically between an ordinary M giant and a carbon star"),
            ("Rate", "Rarer than either carbon-star class it sits between"),
        ],
        "match": {"kind": "detector", "category": "s_type_star"},
        "links": [("Wiki — S-Type Star", "https://elite-dangerous.fandom.com/wiki/S-Type_Star")],
    },
    {
        "id": "protostars",
        "name": "Herbig Ae/Be & T Tauri",
        "subtitle": "Stars that haven't finished being born, still wrapped in the nebula that made them.",
        "rarity": "uncommon",
        "tags": ["nebula", "exploration", "scenic"],
        "lore": (
            "Protostars — not yet fusing hydrogen properly, still accreting. They sit inside the "
            "nebulae that formed them, which makes them some of the best-looking systems in the "
            "galaxy and reliable GEC scenic candidates."
        ),
        "find": "StarType 'AeBe' or 'TTS'. Head for any nebula and honk.",
        "facts": [
            ("StarTypes", "AeBe (Herbig Ae/Be) · TTS (T Tauri)"),
            ("Where", "Inside star-forming nebulae"),
            ("Bonus", "Frequently ringed / dusty — strong screenshot and GEC material"),
        ],
        "match": {"kind": "star_type", "prefixes": ["AeBe", "TTS"]},
        "links": [("Wiki — Star", "https://elite-dangerous.fandom.com/wiki/Star")],
    },
    {
        "id": "brown_dwarf",
        "name": "Brown Dwarfs",
        "subtitle": "Too small to be a star, too big to be a planet — common enough to use as a landmark.",
        "rarity": "common",
        "tags": ["sub-stellar", "common", "exploration"],
        "lore": (
            "Never massive enough to sustain hydrogen fusion, a brown dwarf glows faintly "
            "on stored heat alone rather than burning fuel. They come in three flavours "
            "by temperature — L, T, and Y, cooling in that order — and they're common "
            "enough to anchor the outer edge of a huge share of bubble systems without "
            "ever getting a second look. Worth one anyway: they're the closest thing the "
            "galaxy has to a star that failed."
        ),
        "find": "StarType L, T, or Y. No honk-level fanfare — the FSS just lists it as another star in the system.",
        "facts": [
            ("StarTypes", "L (warmest) · T · Y (coolest)"),
            ("Why not a star", "Not massive enough for sustained hydrogen fusion"),
            ("Common pairing", "Frequently the outer companion in a multi-star system"),
        ],
        "match": {"kind": "star_type", "prefixes": ["L", "T", "Y"]},
        "links": [("Wiki — Brown Dwarf", "https://elite-dangerous.fandom.com/wiki/Brown_Dwarf")],
    },
    # -- worlds --
    {
        "id": "earthlike",
        "name": "Earth-Like World",
        "subtitle": "The rarest thing you can honk, and the shape Raxxla is described as having.",
        "rarity": "very-rare",
        "tags": ["Raxxla", "value", "exploration"],
        "lore": (
            "A world you could walk out onto. They're rare enough that a first-discovery ELW is "
            "a story, and valuable enough to fund the next expedition. Raxxla is consistently "
            "described as a *habitable world* rather than a station or a phenomenon — which is "
            "why this app scores an ELW's presence as a breadcrumb rather than just a payday. "
            "An Earth-like is not, and has never been, one of the game's terraforming-candidate "
            "classes — it's already habitable, so there's nothing to terraform it into. It's "
            "either an ordinary Earth-like, or — separately, and much rarer — a hand-placed "
            "Terraformed world carrying its own population, not something you find by scanning."
        ),
        "find": "PlanetClass 'Earthlike body'. DSS-map it — the mapping bonus dwarfs the scan.",
        "subtabs": [
            {
                "key": "any", "label": "Any", "rarity": "very-rare",
                "facts": [
                    ("Class", "Earthlike body (ELW)"),
                    ("Value", "Highest-tier scan + mapping payout"),
                    ("Raxxla weight", "+10 in this app's breadcrumb scoring"),
                    ("Rarer still", "A **ringed** ELW — genuinely notable, worth a Codex/GEC submission"),
                ],
                "match": {"kind": "counter", "field": "earthlike_count"},
            },
            {
                "key": "multiple", "label": "Multiple", "rarity": "rare",
                "facts": [
                    ("Test", "2+ Earth-like worlds in one system"),
                    ("Rate", "{rate}"),
                    ("Payout", "Each mapped ELW is worth several million on its own"),
                ],
                "match": {"kind": "detector", "category": "multi_elw"},
            },
        ],
        "links": [("Wiki — Earth-like World", "https://elite-dangerous.fandom.com/wiki/Earth-like_World")],
    },
    {
        "id": "water_worlds",
        "name": "Water World",
        "subtitle": "The bread and butter of exploration income — and the ELW's near miss.",
        "rarity": "uncommon",
        "tags": ["value", "exploration"],
        "lore": (
            "A water world is an ELW that didn't quite get there — or hasn't yet. Terraformable "
            "candidates pay a large premium on both scan and map, and a terraformable water "
            "world is the single most reliable money in deep space — Water World is one of the "
            "game's own documented terraforming-candidate classes, so that flag is common here, "
            "not a special find. The tabs below split by that flag and by system-level "
            "configuration, not by rarity tier."
        ),
        "find": "PlanetClass 'Water world'; check the terraform flag in the FSS before you commit to the DSS.",
        "subtabs": [
            {
                "key": "any", "label": "Any", "rarity": "uncommon",
                "facts": [
                    ("Class", "Water world"),
                    ("Money rule", "Always check the terraform flag — it can multiply the payout"),
                    ("DSS", "Mapping bonus far exceeds the scan for these"),
                ],
                "match": {"kind": "planet_class", "contains": "water world"},
            },
            {
                "key": "terraformable", "label": "Terraformable", "rarity": "uncommon",
                "facts": [
                    ("Test", "PlanetClass 'Water world' with a non-empty TerraformState"),
                    ("Rate in your log", "{rate}"),
                    ("Money rule", "The single most reliable high-value find in deep space"),
                ],
                "match": {"kind": "planet_class_terraform", "contains": "water world"},
            },
            {
                "key": "multiple", "label": "Multiple", "rarity": "rare",
                "facts": [
                    ("Test", "2+ Water Worlds in one system"),
                    ("Rate in your log", "{rate} — rarer than Multiple ELW"),
                ],
                "match": {"kind": "detector", "category": "multi_water_world"},
            },
            {
                "key": "multiple_terraformable", "label": "Multiple Terraformable", "rarity": "rare",
                "facts": [
                    ("Test", "2+ Water Worlds in one system, each also Terraformable"),
                    ("Rate in your log", "{rate}"),
                ],
                "match": {"kind": "multi_planet_class", "contains": "water world", "terraform": True},
            },
        ],
        "links": [("Wiki — Water World", "https://elite-dangerous.fandom.com/wiki/Water_World")],
    },
    # -- gas giants --
    {
        "id": "green_gas_giant",
        "name": "Green Gas Giant",
        "subtitle": "Not a body class — a rendering bug you can predict from a body's own scan.",
        "rarity": "very-rare",
        "tags": ["rendering bug", "gas giant", "codex", "trophy"],
        "lore": (
            "A handful of gas giants render a vivid, luminous **green**, with visible "
            "patches of the free-floating radioplankton the codex describes. There is no "
            "such planet class. CMDR Arcanic and CMDR Regza worked out the mechanism: every "
            "gas giant gets seven cloud layers, rungs on a temperature ladder that starts at "
            "its surface temperature and reaches as far as its density allows. Each class has "
            "cloud-zone borders, and a rung landing *exactly* on one (to float32 precision) "
            "gets no colour and stays the engine's default green. So a Scan event's "
            "temperature, mass and radius **can** single one out. The **codex** also names "
            "it, firing `Green gas giant` when you FSS a system holding one, but only the "
            "*first* time you see that class in a region. Sixty-five have been reported to "
            "the community catalogue in the entire history of the game."
        ),
        "find": (
            "Three ways, and this app uses all of them. The **predictor** runs the cloud-"
            "ladder model on every gas giant you've scanned: checked against a real save, it "
            "flagged every predictable catalogued GGG and none of 984 other giants. It can't "
            "speak for Class II, Class III below 415 K or Class V, and helium-rich and water "
            "giants are only *possible* at a few listed temperatures. A prediction that isn't "
            "in the catalogue is a possible rediscovery: go and look. The community catalogue "
            "(edGGG) lists every system with a reported green giant. Your own codex is "
            "personal proof, though it fires once per class per region, and the "
            "water-based-life variant's slot is bugged and never fires."
        ),
        "facts": [
            ("Body class", "None — it's a rendering artefact, not a planet type"),
            ("Reported galaxy-wide", "65, to the edGGG community catalogue"),
            ("Predictable", "From Scan temperature, mass and radius: Class I, III (415 K+), IV, water-based life"),
            ("Confirmed", "Community catalogue (by system) + your own codex (by CodexEntry)"),
            ("The codex quirk", "Fires once per class per region only — a second sighting logs nothing"),
            ("The blind spot", "Water-based-life giants get no green codex entry at all — a known bug"),
            ("Your standing", "Dashboard's Green gas giants card: catalogued, codex and predicted"),
        ],
        "match": {"kind": "any", "specs": [{"kind": "ggg"}, {"kind": "detector", "category": "green_gas_giant"}]},
        "links": [("edGGG catalogue", "https://edastro.com/gec")],
    },
    {
        "id": "life_bearing_giants",
        "name": "Gas Giants With Life",
        "subtitle": "A gas giant that shouldn't have biology — and the same bug that eats the green ones.",
        "rarity": "very-rare",
        "tags": ["exotic", "codex", "rendering bug"],
        "lore": (
            "Two planet classes carry the tag: 'Gas giant with water based life' and 'Gas "
            "giant with ammonia based life'. Both are exceptionally rare, and both "
            "intersect the Green Gas Giant mislabelling bug above — a green **ammonia**-"
            "life giant fires the game's *water*-based-life codex entry instead of its "
            "own, a mixup Frontier has known about since the Codex shipped in December "
            "2018 and never fixed."
        ),
        "find": (
            "PlanetClass contains 'based life'. There's no visual tell beyond the FSS "
            "readout — you won't know until you scan it."
        ),
        "facts": [
            ("Classes", "Gas giant with water based life · Gas giant with ammonia based life"),
            ("The mislabel", "An ammonia-life green giant fires the WATER-based-life codex entry — a known, unfixed bug"),
            ("Related", "The green-rendering variant of either class is the entry above"),
        ],
        "match": {"kind": "planet_class", "contains": "based life"},
        "links": [("Wiki — Gas Giant", "https://elite-dangerous.fandom.com/wiki/Gas_Giant")],
    },
    {
        "id": "helium_giants",
        "name": "Helium & Helium-Rich Gas Giants",
        "subtitle": "The two gas-giant classes where helium wins instead of hydrogen.",
        "rarity": "very-rare",
        "tags": ["gas giant", "helium", "class"],
        "lore": (
            "Every gas giant is mostly hydrogen and helium. These are the ones where "
            "**helium** won. **Helium-rich** is the commoner of the two and still "
            "outranks nearly everything else scannable; the plain **Helium gas giant** "
            "is rarer again — in a 5,579-body log neither has ever once turned up, where "
            "the rarest class actually held is a water giant at 1 in 1,115."
        ),
        "find": (
            "There is no honk-level tell — the class only appears once a body is "
            "scanned, so it is an FSS-everything hunt. What you *can* watch is the "
            "helium fraction on ordinary giants: across 464 distinct gas giants the "
            "median is 26.4% helium and the maximum is **31.46%**, with nothing above "
            "32%. That ceiling is the class boundary. A giant reading over 30% is "
            "sitting right underneath it, and the app flags those separately."
        ),
        "facts": [
            ("Classes", "Helium gas giant · Helium rich gas giant"),
            ("Test", "PlanetClass contains 'Helium'"),
            ("Hint", "Ordinary giants above 30% helium sit right under the class boundary"),
            ("Unverified", "The community holds that these cluster by boxel, so a "
                           "neighbour is worth checking. Too few samples here to test it"),
        ],
        "match": {"kind": "any", "specs": [
            {"kind": "detector", "category": "helium_gas_giant"},
            {"kind": "detector", "category": "helium_rich_giant"},
        ]},
        "links": [("Wiki — Gas Giant", "https://elite-dangerous.fandom.com/wiki/Gas_Giant")],
    },
    {
        "id": "water_giant",
        "name": "Water Giant",
        "subtitle": "A giant made of water rather than hydrogen.",
        "rarity": "rare",
        "tags": ["gas giant", "exotic"],
        "lore": (
            "Not a gas giant with water in it — a giant whose bulk *is* water, held "
            "under enough pressure to stay exotic. They render a deep flat blue with "
            "none of the banding a hydrogen giant shows, and they are uncommon enough "
            "that most commanders have never deliberately looked at one."
        ),
        "find": "Planet class 'Water giant' in the FSS. Nothing special to do — just go and look.",
        "facts": [
            ("Test", "Planet class contains 'water giant'"),
            ("Rate", "{rate}"),
            ("Related", "'Water giant with life' is rarer still and fires a codex entry"),
        ],
        "match": {"kind": "detector", "category": "water_giant"},
        "links": [("Wiki — Water Giant", "https://elite-dangerous.fandom.com/wiki/Water_Giant")],
    },
    # -- landmark --
    {
        "id": "sgr_a",
        "name": "Sagittarius A*",
        "subtitle": "The supermassive black hole at the centre — and where the Siren Song points.",
        "rarity": "unique",
        "tags": ["Raxxla", "landmark", "core"],
        "lore": (
            "4.3 million solar masses of nothing, 25,900 LY from Sol. Every commander's "
            "pilgrimage. It matters here because **The Landscape Signal** — the 'Siren Song of "
            "Raxxla' — is audible galaxy-wide at constant volume, points at Sgr A*, and goes "
            "silent when you turn away. Its spectrogram draws a landscape with mountains, a "
            "sideways 'A', and creatures near the core. Nobody has explained it."
        ),
        "find": "Procedural name: Stuemeae AA-A g. The Landscape Signal source triangulates to ±0.075 LY nearby.",
        "facts": [
            ("Distance from Sol", "~25,900 LY"),
            ("Procedural name", "Stuemeae AA-A g"),
            ("Signal source", "[14.971, -25.043, 25894.964] — Canonn triangulation, ±0.075 LY"),
            ("Boxel problem", "The source boxel is shared by ~20,000 systems"),
            ("Anchor weight", "+30 — the strongest anchor in this app"),
        ],
        "match": {"kind": "named", "names": ["Sagittarius A*", "Stuemeae AA-A g"]},
        "links": [("Canonn — The Landscape Signal", "https://canonn.science/codex/cartographics/the-landscape-signal/")],
    },
]


# --------------------------------------------------------------------------
# GATHERING SITES — named, fixed, repeatable.
# --------------------------------------------------------------------------

MATERIALS = [
    {
        "id": "davs_hope",
        "name": "Dav's Hope",
        "subtitle": "The abandoned mining settlement. The manufactured-material farm.",
        "rarity": "unique",
        "tags": ["manufactured", "SRV", "relog"],
        "system": "Hyades Sector DR-V c2-23",
        "body": "A 5",
        "coords_note": "Live: 50.5322 / 137.4363 · Legacy: 44.8181 / -31.3892",
        "lore": (
            "A failed mining outpost that the galaxy forgot and the commanders never will. "
            "Somebody left, and left everything lying where it fell."
        ),
        "find": (
            "Land near the settlement, take the SRV, and run the loop: ten fixed spawn points, "
            "three units each — thirty materials a lap. Relog to the main menu and back "
            "(or switch between Solo and a private group) and the whole settlement respawns."
        ),
        "facts": [
            ("System", "Hyades Sector DR-V c2-23"),
            ("Body", "A 5"),
            ("Live coords", "50.5322, 137.4363"),
            ("Legacy coords", "44.8181, -31.3892"),
            ("Yield", "~30 mats/lap across 10 fixed points"),
            ("Reset", "Relog to main menu, or swap Solo ↔ Private Group"),
            ("Best for", "Manufactured G1–G4 — the engineering grind's backbone"),
        ],
        "match": {"kind": "named", "names": ["Hyades Sector DR-V c2-23"]},
        "links": [("Canonn — Dav's Hope", "https://canonn.science/codex/davs-hope/")],
    },
    {
        "id": "jameson_crash",
        "name": "Jameson Crash Site",
        "subtitle": "The original Cobra Mk III, where its pilot left it. Free G5 encoded.",
        "rarity": "unique",
        "tags": ["encoded", "SRV", "easter egg", "lore"],
        "system": "HIP 12099",
        "body": "1 B",
        "coords_note": "-54.3803 / -50.3575",
        "lore": (
            "Commander John Jameson — *the* Jameson, the one Jameson Memorial is named for — "
            "went down here. CMDR Robbie Junior found the wreck on 25 Nov 3303, and it turned "
            "out to be the original Cobra Mk III from 1984. The system's informal name is "
            "'Jameson's Demise'. It is the single best easter egg in the game and it also "
            "happens to pay in Grade 5 data."
        ),
        "find": (
            "Land at the site, take the SRV, and Data Link Scan the Comms Control data points — "
            "nine of them at the wreck. Each scan yields Grade 3–5 encoded materials. Relog to "
            "reset."
        ),
        "facts": [
            ("System", "HIP 12099 ('Jameson's Demise')"),
            ("Body", "1 B"),
            ("Coords", "-54.3803, -50.3575"),
            ("Data points", "9 × Comms Control"),
            ("Yield", "Grade 3/4/5 Encoded — the fastest legal G5 data in the game"),
            ("Found", "CMDR Robbie Junior, 25 Nov 3303"),
            ("Why care", "It's Jameson's actual ship. Go and look at it before you farm it."),
        ],
        "match": {"kind": "named", "names": ["HIP 12099"]},
        "links": [("Wiki — John Jameson", "https://elite-dangerous.fandom.com/wiki/John_Jameson")],
    },
    {
        "id": "crystalline_shards",
        "name": "Crystalline Shards",
        "subtitle": "Microbe-grown crystal forests that pay out Grade 4 raw materials when you shoot them.",
        "rarity": "rare",
        "tags": ["raw", "SRV", "biology", "G4"],
        "system": "Outotz LS-K d8-3",
        "body": "B 5 a (Yttrium) · B 5 c (Antimony)",
        "coords_note": "Y: -1.9216 / -145.7013 · Sb: -62.4905 / 80.2426",
        "lore": (
            "Colonies of microorganisms on airless worlds that grow crystal structures out of "
            "whatever the planet is made of. They are also, incidentally, the most efficient "
            "raw-material source ever found — a life form that manufactures Antimony because "
            "that's what's lying around."
        ),
        "find": (
            "The trick that makes them generalise: **DSS-map the planet** and the shard sites "
            "drop onto your surface map as waypoints automatically — no third-party site "
            "needed. Shoot the Crystalline Clusters from the SRV; the material you get matches "
            "the body's composition, so pick the body for the element you want."
        ),
        "facts": [
            ("Best-known system", "Outotz LS-K d8-3"),
            ("Yttrium (G4)", "B 5 a — -1.9216, -145.7013"),
            ("Antimony (G4)", "B 5 c — -62.4905, 80.2426"),
            ("Method", "DSS-map the body → shard waypoints appear on the surface map"),
            ("Rule", "Yield = the body's composition — choose the body, not the site"),
            ("Where", "Airless planets/moons, usually with a parent gas giant with life"),
        ],
        "match": {"kind": "genus", "contains": "crystalline shard"},
        "links": [("Wiki — Crystalline Shard", "https://elite-dangerous.fandom.com/wiki/Crystalline_Shard")],
    },
    {
        "id": "brain_trees",
        "name": "Brain Trees",
        "subtitle": "Dense Grade 4 raw materials, and one of the galaxy's odder organisms.",
        "rarity": "uncommon",
        "tags": ["raw", "biology", "SRV", "G4"],
        "lore": (
            "Silicate-based organisms that look exactly like what they're named for. They grow "
            "in tight groves, which is the point: brain trees put far more material per square "
            "kilometre than a settlement loop does, so a good grove is one or two relogs rather "
            "than a lap."
        ),
        "find": (
            "Find them via the FSS biological signal on a body, then DSS-map for waypoints. "
            "Shoot the cluster bases with the SRV. They also count as an organic scan — sample "
            "them before you shoot them."
        ),
        "facts": [
            ("Yields", "High-grade raw materials (Polonium, Ruthenium, Technetium tier)"),
            ("Density", "Higher mats-per-area than any settlement loop"),
            ("Regions", "Common in the Pleiades and Witch Head areas"),
            ("Double-dip", "Organic scan value first, then harvest"),
        ],
        "match": {"kind": "genus", "contains": "brain"},
        "links": [("Canonn — Brain Trees", "https://canonn.science/codex/brain-tree/")],
    },
    {
        "id": "bark_mounds",
        "name": "Bark Mounds & Amphora Plants",
        "subtitle": "Fixed-location flora with reliable material drops and free codex credit.",
        "rarity": "uncommon",
        "tags": ["raw", "biology", "SRV"],
        "lore": (
            "Bark Mounds were among the first confirmed non-Thargoid life forms — they only grow "
            "on airless bodies near nebulae, which nobody has ever satisfactorily explained. "
            "Amphora Plants grow exclusively around A-class stars on metal-rich bodies, and are "
            "big enough to fly a ship between."
        ),
        "find": (
            "FSS biological signal → DSS map → SRV. Both are static, both give materials, and "
            "both are Codex entries if you haven't logged them."
        ),
        "facts": [
            ("Bark Mounds", "Airless bodies near nebulae"),
            ("Amphora Plants", "Metal-rich bodies orbiting A-class stars"),
            ("Yields", "Raw materials + Codex first-logged credit"),
            ("Note", "Static spawns — safe to plan a route around"),
        ],
        "match": {"kind": "any", "specs": [
            {"kind": "genus", "contains": "bark mound"},
            {"kind": "genus", "contains": "amphora plant"},
        ]},
        "links": [("Canonn — Bark Mounds", "https://canonn.science/codex/bark-mounds/")],
    },
    {
        "id": "hge",
        "name": "High Grade Emissions",
        "subtitle": "The G5 manufactured source — but you have to read the politics first.",
        "rarity": "common",
        "tags": ["manufactured", "G5", "USS"],
        "lore": (
            "HGEs are the galaxy's way of telling you a system is under stress. The material "
            "they drop is a function of the controlling faction's **state**, which means "
            "material farming here is really BGS reading — Outbreak gives Pharmaceutical "
            "Isolators, War gives Military Grade Alloys, Boom gives Proto Radiolic Alloys."
        ),
        "find": (
            "Fly to a system whose faction is in the state matching the material you want, "
            "supercruise around a populated body, and drop into High Grade Emission USS as they "
            "spawn. Scoop the cargo canisters. Repeat."
        ),
        "facts": [
            ("Boom", "Proto Radiolic / Proto Light Alloys"),
            ("War / Civil War", "Military Grade Alloys, Military Supercapacitors"),
            ("Outbreak", "Pharmaceutical Isolators"),
            ("Election", "Proprietary Composites"),
            ("Rule", "Population matters — high-pop systems spawn HGEs far faster"),
            ("Type", "Cargo canisters → materials on scoop"),
        ],
        "match": {"kind": "signal_contains", "value": "high grade emission"},
        "links": [("ED Tutorials — High Grade Gathering", "https://www.edtutorials.com/engineering/high-grade-4-mineral-gathering/")],
    },
    {
        "id": "guardian_farm",
        "name": "Guardian Sites (as a material farm)",
        "subtitle": "Ruins and structures double as the only source of Guardian materials.",
        "rarity": "uncommon",
        "tags": ["guardian", "materials", "SRV"],
        "lore": (
            "Every Guardian module you'll ever fit — the FSD Booster above all — is paid for in "
            "materials that exist nowhere except a dead civilisation's ruins. There is no "
            "market for these. You go and get them or you don't have them."
        ),
        "find": (
            "Structures: shoot the Sentinels, collect the Wreckage Components they leave. Ruins: "
            "SRV around the site scooping Power Cells and Conduits. One good site visit kits out "
            "a whole unlock chain."
        ),
        "facts": [
            ("From Sentinels", "Guardian Wreckage Components, Sentinel Wreckage Components"),
            ("From sites", "Guardian Power Cell, Power Conduit, Tech Component"),
            ("Spend on", "Guardian FSD Booster (the big one), Guardian weapons, hybrid modules"),
            ("Cross-ref", "The Non-human tab lists every Canonn-known site and whether you've been"),
        ],
        "match": {"kind": "poi", "value": "guardian"},
        "links": [("NEWP — Guardians Guide", "https://newp.io/guardian_guide")],
    },
]


# --------------------------------------------------------------------------
# SIGHTS — notable *configurations* rather than notable object classes.
#
# [STELLAR] answers "what is that thing?" (a black hole, a Wolf-Rayet). This
# category answers "why is that arrangement worth flying to?" — how close two
# bodies sit, how fast one goes round the other, what is wearing rings that
# shouldn't. EDAstro/GEC tag these per body on their POI pages; here each one is
# a live query against your own log via `kind: "detector"`, so the count and the
# nearest example come from journals rather than a wiki.
#
# Every match delegates to rarity_detectors — the thresholds live there, once.
# --------------------------------------------------------------------------

SIGHTS = [
    {
        "id": "compact_fast_orbit",
        "name": "A World Racing a Dead Star",
        "subtitle": "Stand on the surface and watch a neutron star wheel across the sky.",
        "rarity": "very-rare",
        "tags": ["orbit", "neutron star", "black hole", "landable"],
        "lore": (
            "Most things orbiting a collapsed remnant are leftovers flung wide by the "
            "supernova that made it — they sit far out and crawl. A body that survived "
            "*close in* and still whips round in under a day is a different proposition: "
            "the sky moves while you watch it. Land on one and the star tracks visibly "
            "across the horizon rather than hanging fixed the way it does everywhere else."
        ),
        "find": (
            "Honk, then read the orbital period in the system map for anything parented "
            "directly to an **N**, **H**, or **D** star. Under 24 hours flags here; a "
            "landable one is the prize. Moons don't count — a fast moon is orbiting its "
            "planet, not the dead star."
        ),
        "facts": [
            ("Test", "Orbital period under 24 h, parent is a neutron star / black hole / white dwarf"),
            ("Parent must be", "The body's direct star, not a planet it moons"),
            ("Your closest so far", "389 h — 33 bodies orbit a remnant, none of them fast"),
            ("Why 24 h", "Wider than the 10 h general fast-orbit rule: the parent is what makes it a sight"),
            ("Bonus", "Landable puts you on the surface under it"),
        ],
        "match": {"kind": "detector", "category": "compact_fast_orbit"},
        "links": [("Wiki — Sightseeing", "https://elite-dangerous.fandom.com/wiki/Sightseeing")],
    },
    {
        "id": "wide_ring",
        "name": "Wide Ring",
        "subtitle": "A ring system measured in light-seconds, not kilometres.",
        "rarity": "rare",
        "tags": ["rings", "EDAstro", "scale"],
        "lore": (
            "Most rings are a thin bright line. A handful span **light-seconds** — "
            "far enough that crossing the plane is a journey rather than a moment, and "
            "the arc runs from horizon to horizon from anything orbiting inside it. "
            "EDAstro tags these on their POI pages, and it is the single measurement "
            "that separates a photogenic ring from a genuinely enormous one."
        ),
        "find": (
            "Width is Outer radius − Inner radius, straight off the ring's Scan. The "
            "typical ring is about **0.14 Ls** across; anything past **1.5 Ls** flags "
            "here, and past 5 Ls you'll notice without being told."
        ),
        "facts": [
            ("Test", "True ring at least 1.5 Ls from inner to outer edge"),
            ("Typical ring", "0.14 Ls — the median across 494 real rings"),
            ("EDAstro's examples", "1.73–8.60 Ls"),
            ("Rate", "{rate}"),
            ("Belts excluded", "An asteroid belt is not a ring, however wide"),
        ],
        "match": {"kind": "detector", "category": "wide_ring"},
        "links": [("EDAstro — GEC", "https://edastro.com/gec")],
    },
    {
        "id": "close_orbit",
        "name": "Close Orbit",
        "subtitle": "A body hugging its parent closely enough to fill the sky.",
        "rarity": "rare",
        "tags": ["orbit", "EDAstro", "landable"],
        "lore": (
            "Orbit inside about three parent radii and the parent stops being a disc "
            "in the distance — it becomes the sky. Stand on the surface of the inner "
            "body and the world it circles fills the view, close enough to see weather "
            "move. It is the most reliable way to get a genuinely spectacular screenshot "
            "without a black hole in frame."
        ),
        "find": (
            "Compare the body's orbital radius against the **radius of what it orbits**. "
            "Under 3× is striking; EDAstro's own example sits at 2.6×. Moons of moons are "
            "the usual place to find them."
        ),
        "facts": [
            ("Test", "Semi-major axis under 3× the immediate parent's radius"),
            ("EDAstro's example", "Skaude AA-A h294 AB 2 a a — 23,069 km around a 8,889 km body (2.6×)"),
            ("Rate", "{rate}"),
            ("Measured against", "The body it *directly* orbits, never a barycentre"),
        ],
        "match": {"kind": "detector", "category": "close_orbit"},
        "links": [("EDAstro — GEC", "https://edastro.com/gec")],
    },
    {
        "id": "fast_orbit",
        "name": "Fast Orbit",
        "subtitle": "A body going round its parent in less than half a day.",
        "rarity": "uncommon",
        "tags": ["orbit", "EDAstro"],
        "lore": (
            "Orbital period falls away sharply as a body gets closer in, so a sub-10-hour "
            "orbit means the two are genuinely near each other. In the system map the "
            "moon visibly moves; from the surface the parent fills the sky and shifts "
            "while you're driving. EDAstro tags these on their POI pages for exactly "
            "this reason."
        ),
        "find": (
            "Orbital period under **10 hours** on any body. Common enough that it's a "
            "waypoint rather than a destination — worth a screenshot when you're passing."
        ),
        "facts": [
            ("Test", "Orbital period under 10 h"),
            ("Typical rate", "{rate}"),
            ("Best paired with", "A close orbit — fast *and* tight is the striking one"),
        ],
        "match": {"kind": "detector", "category": "fast_orbit"},
        "links": [("EDAstro — GEC", "https://edastro.com/gec")],
    },
    {
        "id": "ringed_compact",
        "name": "Ringed Neutron Star or Black Hole",
        "subtitle": "A remnant wearing a ring system. Rare enough to build a trip around.",
        "rarity": "very-rare",
        "tags": ["rings", "neutron star", "black hole", "EDAstro"],
        "lore": (
            "Ordinary stars carry rings often enough that it barely registers. A "
            "*collapsed* star wearing one is a different sight — the supernova should "
            "have cleared the neighbourhood, and the ring reads as debris that either "
            "survived or re-formed afterwards. Against the lensing of a black hole it is "
            "one of the best views in the game."
        ),
        "find": (
            "A ring on an **N**, **H**, or **D** star. Asteroid belts around stars are "
            "everywhere and do *not* count — this app tests the ring name and class "
            "together so a belt cluster can't masquerade as a ring."
        ),
        "facts": [
            ("Test", "True ring (not a belt cluster) on a neutron star, black hole, or white dwarf"),
            ("Belt trap", "Belts are named '… A Belt' but classed 'Rocky' — both fields must be checked"),
            ("Rate", "{rate}"),
        ],
        "match": {"kind": "detector", "category": "ringed_compact"},
        "links": [("EDAstro — GEC", "https://edastro.com/gec")],
    },
    {
        "id": "ringed_atmospheric_world",
        "name": "Ringed Atmospheric World",
        "subtitle": "An Earth-like, water, or ammonia world with its own rings.",
        "rarity": "rare",
        "tags": ["rings", "Earth-like", "EDAstro"],
        "lore": (
            "Ringed gas giants are wallpaper. A ringed *world* — something with a "
            "surface, an atmosphere, and a ring arc overhead — is the shot that ends up "
            "on the front page of the exploration forums. None of these are landable "
            "(the thick atmosphere blocks ship and SRV landing on all three, even "
            "post-Odyssey) — the rarity is the sight, not a chance to walk on it."
        ),
        "find": (
            "Any Earth-like, water world, or ammonia world carrying a true ring. Check "
            "the ring plane before you drop for the photo — the arc only reads properly "
            "from near the equator."
        ),
        "facts": [
            ("Test", "True ring on an ELW / water world / ammonia world"),
            ("Rate", "{rate}"),
            ("Photo tip", "Approach in the ring plane at dawn terminator"),
        ],
        "match": {"kind": "detector", "category": "ringed_atmospheric_world"},
        "links": [("EDAstro — GEC", "https://edastro.com/gec")],
    },
    {
        "id": "world_as_moon",
        "name": "A World in a Moon's Seat",
        "subtitle": "An Earth-like, Water World, or Ammonia World orbiting a planet instead of a star.",
        "rarity": "rare",
        "tags": ["moon", "Earth-like", "configuration"],
        "lore": (
            "A habitable world is supposed to sit in a star's habitable zone. Finding one "
            "parented to a gas giant instead means the giant is doing the work — and the "
            "view from the surface has a planet filling a third of the sky rather than a "
            "sun. It is the single most cinematic ordinary-physics arrangement in the game."
        ),
        "find": (
            "In the system map, look for an ELW / water world / ammonia world indented "
            "*under* a planet rather than under the star."
        ),
        "facts": [
            ("Test", "ELW / water / ammonia world whose immediate parent is a Planet"),
            ("Rate", "{rate}"),
            ("Look for", "Gas giants in the habitable zone — that's where these hide"),
        ],
        "match": {"kind": "detector", "category": "world_as_moon"},
        "links": [("Wiki — Sightseeing", "https://elite-dangerous.fandom.com/wiki/Sightseeing")],
    },
    {
        "id": "multi_compact",
        "name": "Two Dead Stars",
        "subtitle": "A pair of black holes, or a pair of neutron stars, in one system.",
        "rarity": "very-rare",
        "tags": ["black hole", "neutron star", "Raxxla"],
        "lore": (
            "Two collapsed remnants bound to each other means a binary massive enough "
            "that *both* halves went supernova and both cores survived. For the Raxxla "
            "hunt it is worth a second look on principle — the 'doorway' readings have "
            "circled black holes since 1984, and a pair is the kind of thing the fiction "
            "would pick."
        ),
        "find": (
            "Two or more **H** or two or more **N** star types in the same system. The "
            "route plotter will happily chain them if you're already neutron-boosting."
        ),
        "facts": [
            ("Test", "2+ black holes, or 2+ neutron stars, in one system"),
            ("Rate", "{rate}"),
            ("Raxxla weight", "Black holes carry +12 in this app's breadcrumb scoring"),
        ],
        "match": {"kind": "detector", "category": "multi_compact"},
        "links": [("Wiki — Black Hole", "https://elite-dangerous.fandom.com/wiki/Black_Hole")],
    },
    {
        "id": "stellar_nursery",
        "name": "Stellar Nursery",
        "subtitle": "A crowd of protostars still falling together out of one cloud.",
        "rarity": "very-rare",
        "tags": ["protostar", "T Tauri", "configuration"],
        "lore": (
            "T Tauri stars are low-mass protostars; a Herbig Ae/Be is the intermediate-mass "
            "kind, 2-8 solar masses and under 10 million years old. Finding a swarm of them "
            "bound together means you have flown into a cluster mid-formation — the big one "
            "lit up first and its siblings haven't finished. They pay almost nothing: a T "
            "Tauri is 1,200 cr base and can't be mapped. The sight is the whole reward."
        ),
        "find": (
            "The System Information panel gives it away before you scan anything — STAR TYPE "
            "reads as a list of TTS entries, sometimes with an AEBE among them. Look in and "
            "around nebulae and star-forming regions."
        ),
        "facts": [
            ("Test", "3+ T Tauri with a Herbig Ae/Be, or 4+ T Tauri alone"),
            ("Rate", "{rate}"),
            ("Payout", "Negligible — protostars are cheap and unmappable"),
        ],
        "match": {"kind": "detector", "category": "stellar_nursery"},
        "links": [("Wiki — T Tauri Star", "https://elite-dangerous.fandom.com/wiki/T_Tauri_Star")],
    },
    {
        "id": "protostar_pair",
        "name": "A Protostar and Its World",
        "subtitle": "A star still forming, orbiting a gas giant as an equal.",
        "rarity": "very-rare",
        "tags": ["protostar", "T Tauri", "barycentre", "configuration"],
        "lore": (
            "A shared barycentre means neither body orbits the other — they swing "
            "around a common point, the way a binary does. Here one of the partners "
            "is a T Tauri star that has not finished collapsing, and the other is a "
            "gas giant. The giant is usually a Sudarsky class IV or V: hot, close, "
            "and lit by something that is not yet a star."
        ),
        "find": (
            "Look inside stellar nurseries — this almost always sits within a "
            "T-Tauri cluster rather than alone. In the system map the pair share an "
            "orbit line and neither is at its centre. The Orrery view makes it "
            "obvious; the summary list does not."
        ),
        "facts": [
            ("Test", "A T Tauri and a gas giant on one Null barycentre"),
            ("Rate", "{rate}"),
            ("Best known", "Thailooe YE-A g2 — an O-type primary with four such "
                           "pairs, two of them class V giants"),
        ],
        "match": {"kind": "detector", "category": "protostar_pair"},
        "links": [("Wiki — T Tauri Star", "https://elite-dangerous.fandom.com/wiki/T_Tauri_Star")],
    },
    {
        "id": "high_g_landable",
        "name": "High-G Landable",
        "subtitle": "A surface at 3 g or more. Landing is the achievement.",
        "rarity": "rare",
        "tags": ["landable", "hazard"],
        "lore": (
            "Gravity above about 3 g turns a routine touchdown into a real piece of "
            "flying: descent rate builds faster than the thrusters can answer, and a "
            "hard landing takes the ship. The community treats these as a skill badge — "
            "the highest known surfaces run past 10 g."
        ),
        "find": (
            "Any landable body at **3 g or more**. Come in slow and shallow, keep the "
            "nose up, and expect the last 500 m to happen quickly."
        ),
        "facts": [
            ("Test", "Landable body at 3 g or above"),
            ("Rate", "{rate}"),
            ("Danger", "Above ~5 g a normal descent profile will destroy the ship"),
        ],
        "match": {"kind": "detector", "category": "high_g_landable"},
        "links": [("Wiki — Gravity", "https://elite-dangerous.fandom.com/wiki/Planet")],
    },
    {
        "id": "ringed_star",
        "name": "Ringed Star",
        "subtitle": "A star wearing true rings — not an asteroid belt.",
        "rarity": "uncommon",
        "tags": ["rings", "EDAstro"],
        "lore": (
            "Almost every star has a belt cluster somewhere in its system, and those are "
            "unremarkable. A genuine ring *around the star itself* is a much narrower "
            "thing, and close in it lights up from below in a way planetary rings never do."
        ),
        "find": (
            "A true ring on any ordinary star. Belts don't count — an earlier version of "
            "this detector counted them too and overstated the find by more than an "
            "order of magnitude."
        ),
        "facts": [
            ("Test", "True ring (not a belt) on a non-remnant star"),
            ("Rate", "{rate}"),
            ("Upgrade", "The same ring on a neutron star or black hole is its own, rarer entry"),
        ],
        "match": {"kind": "detector", "category": "ringed_star"},
        "links": [("EDAstro — GEC", "https://edastro.com/gec")],
    },
    {
        "id": "landable_ammonia_rich",
        "name": "Landable Ammonia-Rich World",
        "subtitle": "The rarest landable atmosphere in the galaxy — around 10 known.",
        "rarity": "very-rare",
        "tags": ["atmosphere", "landable", "community-research"],
        "lore": (
            "Thin Ammonia-rich is common enough in bulk, but almost none of it is "
            "landable — a galaxy-wide journal census (u/TheRabbitman001, "
            "r/EliteDangerous) turned up only about 10 known bodies in the ENTIRE "
            "galaxy, rarer than a confirmed green gas giant (65 known)."
        ),
        "find": "Land on the body (or check the DSS `Landable` flag) and read AtmosphereType 'Ammonia-rich' off the system map.",
        "facts": [
            ("Test", "landable = true, AtmosphereType contains 'Ammonia-rich'"),
            ("Known galaxy-wide", "~10, per the source census"),
            ("Compare", "Rarer than green gas giant's 65 known"),
            ("Source", "u/TheRabbitman001's galaxy-wide journal-dump census, r/EliteDangerous"),
        ],
        "match": {"kind": "detector", "category": "landable_ammonia_rich"},
        "links": [("r/EliteDangerous", "https://www.reddit.com/r/EliteDangerous/")],
    },
    {
        "id": "landable_water_oxygen",
        "name": "Landable Water or Oxygen World",
        "subtitle": "The rarest of the 'pure' (non-Rich) landable atmosphere types.",
        "rarity": "very-rare",
        "tags": ["atmosphere", "landable", "community-research"],
        "lore": (
            "Of the plain, single-gas atmosphere types, Water is the rarest landable "
            "flavour in the galaxy, with Oxygen close behind — both far scarcer than "
            "the Neon/Argon/CO2 that dominate Icy and Rocky bodies."
        ),
        "find": "Land on an Icy, Rocky, or HMC body reading Water, Water-rich, or Oxygen in the FSS/DSS.",
        "facts": [
            ("Test", "landable = true, AtmosphereType is Water / Water-rich / Oxygen"),
            ("Source", "u/TheRabbitman001's galaxy-wide journal-dump census, r/EliteDangerous"),
        ],
        "match": {"kind": "detector", "category": "landable_water"},
        "links": [("r/EliteDangerous", "https://www.reddit.com/r/EliteDangerous/")],
    },
    {
        "id": "landable_silicate_vapour",
        "name": "Landable Silicate Vapour",
        "subtitle": "99% of Silicate Vapour is on Metal-Rich worlds — only 0.2% of THOSE are landable.",
        "rarity": "rare",
        "tags": ["atmosphere", "landable", "community-research"],
        "lore": (
            "Hot thin Silicate Vapour is nearly universal on Metal-Rich bodies — not "
            "rare at all, in bulk. What's rare is a landable one: only about 1 in 500 "
            "of the Metal-Rich worlds carrying it are actually landable, likely because "
            "most have molten surfaces the game can't let you stand on."
        ),
        "find": "Land on a Metal-Rich body reading Silicate Vapour in the FSS/DSS.",
        "facts": [
            ("Test", "landable = true, AtmosphereType contains 'Silicate Vapour'"),
            ("Landable rate", "~0.2% of Metal-Rich bodies carrying this gas"),
            ("Source", "u/TheRabbitman001's galaxy-wide journal-dump census, r/EliteDangerous"),
        ],
        "match": {"kind": "detector", "category": "landable_silicate_vapour"},
        "links": [("r/EliteDangerous", "https://www.reddit.com/r/EliteDangerous/")],
    },
    {
        "id": "landable_metallic_vapour",
        "name": "Landable Metallic Vapour",
        "subtitle": "As far as anyone's found, this has never once existed.",
        "rarity": "unique",
        "tags": ["atmosphere", "landable", "community-research", "unconfirmed"],
        "lore": (
            "Hot thin Metallic Vapour appears exclusively on Metal-Rich bodies, and as of "
            "the source post, not one of the ~83 known examples was landable — every other "
            "atmosphere type has a confirmed landable version somewhere in the galaxy, "
            "Metallic Vapour is the sole exception. The poster's theory: Frontier may have "
            "hard-excluded it from the landable table on purpose, since a Metal-Rich "
            "surface under a metal-vapour sky is exactly the kind of thing that probably "
            "wasn't meant to be walked on. If this ever fires, it isn't just rare — it may "
            "be a first."
        ),
        "find": (
            "Nothing to route to — nobody has ever confirmed one. Watch the FSS for "
            "Metal-Rich bodies with Metallic Vapour and check the `Landable` flag before "
            "you write it off."
        ),
        "facts": [
            ("Test", "landable = true, AtmosphereType is Metallic Vapour"),
            ("Known examples, any landability", "~83, per the source census"),
            ("Known LANDABLE examples", "0, as of the source post"),
            ("Theory", "Deliberately excluded from the landable table by the developers"),
        ],
        "match": {"kind": "detector", "category": "landable_metallic_vapour"},
        "links": [("r/EliteDangerous — the UPDATE post", "https://www.reddit.com/r/EliteDangerous/")],
    },
    {
        "id": "landable_ammonia_oxygen",
        "name": "Landable Ammonia and Oxygen",
        "subtitle": "A THIN, pressure-eligible atmosphere — and still never once found landable.",
        "rarity": "unique",
        "tags": ["atmosphere", "landable", "community-research", "unconfirmed"],
        "lore": (
            "Ammonia World's own atmosphere, Ammonia and Oxygen, is the second confirmed "
            "case of a 'this shouldn't be possible' atmosphere: unlike Metallic Vapour, "
            "there's no landing-pressure wall to blame here — the Thin variant clears the "
            "0.1 atm ceiling the same way Thin Ammonia and Thin Water do. It's just never "
            "actually turned up landable, in two independent checks: the source "
            "spreadsheet's own notes, and a live commander cross-check of every atmosphere "
            "sub-type on Spansh that reproduced the same zero. If this ever fires, it's not "
            "just rare — it may be the first confirmed sighting anywhere."
        ),
        "find": (
            "Nothing to route to — nobody has confirmed one. Watch the FSS for Ammonia "
            "Worlds and check the `Landable` flag; every known Ammonia World so far has "
            "come back thick or non-landable."
        ),
        "facts": [
            ("Test", "landable = true, AtmosphereType is Ammonia and Oxygen (thin)"),
            ("Known LANDABLE examples", "0 — confirmed by two independent sources"),
            ("Not the pressure wall", "This IS a thin, landing-eligible atmosphere — unlike Metallic Vapour"),
        ],
        "match": {"kind": "detector", "category": "landable_ammonia_oxygen"},
        "links": [("r/EliteDangerous", "https://www.reddit.com/r/EliteDangerous/")],
    },
    {
        "id": "terraformable_metal_rich",
        "name": "Terraformable Metal-Rich World",
        "subtitle": "Metal Rich isn't on the game's own terraforming-candidate list.",
        "rarity": "very-rare",
        "tags": ["terraform", "value", "community-research"],
        "lore": (
            "The documented terraforming-candidate classes are High Metal Content, "
            "Metal Rich, Rocky, and Water Worlds — but in practice Metal Rich bodies are "
            "hostile enough that a candidate among them is a real rarity: community "
            "counts put it around 60 known galaxy-wide, roughly on par with a green gas "
            "giant. Don't confuse it with terraformable HMC, which is routine."
        ),
        "find": "Check the TerraformState flag on any Metal Rich body in the FSS/DSS.",
        "facts": [
            ("Test", "PlanetClass 'Metal rich body' with a non-empty TerraformState"),
            ("Rate in your log", "{rate}"),
            ("Known galaxy-wide", "~60, per community counts — comparable to green gas giant's 65"),
            ("Not this", "Terraformable High Metal Content is common — see LOOKS_RARE_BUT_ISNT"),
        ],
        "match": {"kind": "detector", "category": "terraformable_metal_rich"},
        "links": [("Wiki — Terraforming", "https://elite-dangerous.fandom.com/wiki/Terraforming")],
    },
    {
        "id": "world_pair",
        "name": "A World Orbiting a World",
        "subtitle": "An Earth-like, Water World, or Ammonia World mutually orbiting another habitable-quality world.",
        "rarity": "rare",
        "tags": ["barycentre", "Earth-like", "configuration"],
        "lore": (
            "Two planets sharing a barycentre — orbiting each other rather than the star "
            "— is common enough alone (Icy+Icy and HMC+HMC pairs are routine). What's "
            "rare is when one half of the pair is an ELW, Water World, or Ammonia World: "
            "a habitable-adjacent world with a planet, not a sun, filling half its sky. "
            "The OTHER half has to be habitable-quality too, not just any terrestrial: "
            "another ELW/WW/AW is the ideal case — two comparable worlds genuinely "
            "locked together — but a TERRAFORMABLE High Metal Content, Metal Rich, or "
            "Rocky body still counts, since that's itself a near-habitable candidate "
            "world, not routine architecture. An ordinary, non-terraformable HMC is no "
            "different from the Icy+Icy pairs above — excluded. So is a gas giant "
            "partner, for a different reason: it always dominates the mass balance, "
            "which by Kepler's own centre-of-mass math pushes the lighter world 130+ Ls "
            "out (confirmed in a real save) rather than close enough to read as "
            "'orbiting each other' — real physics, just not the sight this entry is for."
        ),
        "find": (
            "Look for two bodies parented to the same Null barycentre in the system map, "
            "where at least one is an Earth-like, Water World, or Ammonia World and the "
            "other is also one of those three, or a TERRAFORMABLE HMC / Metal Rich / "
            "Rocky body. An ordinary terrestrial or any gas giant partner doesn't count."
        ),
        "facts": [
            ("Test", "2+ ELW/WW/AW/terraformable-HMC-MetalRich-Rocky sharing a barycentre, "
                     "at least one ELW/WW/AW"),
            ("Rate", "{rate}"),
            ("Not this", "An ordinary (non-terraformable) HMC/Rocky/Icy pair is routine"),
            ("Also not this", "A gas giant partner — always a wide, unremarkable pairing, not a sight"),
        ],
        "match": {"kind": "detector", "category": "world_pair"},
        "links": [("Wiki — Binary Planet", "https://elite-dangerous.fandom.com/wiki/Planet")],
    },
]


# --------------------------------------------------------------------------
# DEEP SKY — not a body at all. Community-catalogued phenomena and sites,
# cross-referenced against the commander's visits via the GEC POI import
# rather than derived from a scan-data rule (there is no PlanetClass for a
# nebula). See scripts/import_gec_sites.py and canonn.sites_for.
# --------------------------------------------------------------------------

DEEP_SKY = [
    {
        "id": "nebulae",
        "name": "Nebulae",
        "subtitle": "Vast clouds of gas and dust — the raw material stars are made from, and often still are.",
        "rarity": "uncommon",
        "tags": ["nebula", "scenic", "GEC"],
        "lore": (
            "A nebula is what a Herbig Ae/Be or a T Tauri star (see Stellar Objects) is "
            "still sitting inside of — the same interstellar gas cloud, before most of "
            "it has cleared. **Emission** nebulae glow because nearby hot stars are "
            "ionising them; **reflection** nebulae only shine because they're scattering "
            "someone else's light; **dark** nebulae are dense enough to block the "
            "starlight behind them instead. Elite renders all three, and the biggest are "
            "landmark systems in their own right — Witch Head, Coalsack, California, and "
            "the Pleiades' own reflection nebulae among them."
        ),
        "find": (
            "You can't detect one from scan data — a nebula isn't a body, it's a backdrop "
            "several systems share. This app cross-references the GEC's own catalogue of "
            "confirmed nebula systems against your visited log."
        ),
        "facts": [
            ("Catalogued galaxy-wide", "46 systems, in this app's cached GEC snapshot"),
            ("Types", "Emission · reflection · dark · planetary — Elite doesn't label which"),
            ("Related", "Herbig Ae/Be & T Tauri stars (Stellar Objects tab) are usually found inside one"),
            ("Source", "edastro.com's Galactic Exploration Catalog"),
        ],
        "match": {"kind": "poi_category", "value": "Nebulae"},
        "links": [("EDAstro — GEC", "https://edastro.com/gec")],
    },
    {
        "id": "notable_stellar_phenomena",
        "name": "Notable Stellar Phenomena",
        "subtitle": "Visual or gravitational effects striking enough that the community catalogues the system just for having one.",
        "rarity": "rare",
        "tags": ["phenomena", "GEC"],
        "lore": (
            "Not a body, a bug, or a configuration — a Notable Stellar Phenomenon (NSP) "
            "is the game's own left-panel flag for a system worth a second look, visible "
            "at any range without an FSS. The community has learned to read them as clues "
            "rather than curiosities: an NSP tagged 'K10-Type Anomaly' in the Galactic "
            "Centre or Ryker's Hope regions specifically flags a system holding a green "
            "gas giant — the only way to spot one without scanning every giant in the "
            "system."
        ),
        "find": (
            "Watch the left panel on arrival — an NSP announces itself before you honk. "
            "This app cross-references the GEC's catalogue of reported phenomena against "
            "your visited log."
        ),
        "facts": [
            ("Catalogued galaxy-wide", "29 systems, in this app's cached GEC snapshot"),
            ("The K10 tell", "In the Galactic Centre / Ryker's Hope regions, a K10 Anomaly NSP flags a green gas giant in-system"),
            ("Visible from", "Any distance, no FSS needed — it's a left-panel signal"),
            ("Source", "edastro.com's Galactic Exploration Catalog"),
        ],
        "match": {"kind": "poi_category", "value": "Notable Stellar Phenomena"},
        "links": [("EDAstro — GEC", "https://edastro.com/gec")],
    },
    {
        "id": "mystery_xenology",
        "name": "Mystery & Xenology",
        "subtitle": "Catalogued because nobody has explained it yet.",
        "rarity": "very-rare",
        "tags": ["mystery", "GEC", "Raxxla"],
        "lore": (
            "The catch-all for sites the community has confirmed exist but hasn't "
            "finished explaining — the same shelf the Bark Mounds and other unexplained "
            "surface anomalies live on before someone works out what they are. For a "
            "Raxxla hunt this is the most relevant category on the whole GEC: it's where "
            "the next breadcrumb usually gets reported first, well before anyone's sure "
            "what they've found."
        ),
        "find": (
            "No detector — these are individually confirmed by the community, not "
            "derived from a rule. This app cross-references the GEC's Mystery & "
            "Xenology catalogue against your visited log."
        ),
        "facts": [
            ("Catalogued galaxy-wide", "15 systems, in this app's cached GEC snapshot"),
            ("Overlaps", "Bark Mounds and other unexplained surface features (see the Biology tab) are frequently drawn from this same shelf"),
            ("Why it matters here", "This is where new Raxxla-relevant leads tend to surface first"),
        ],
        "match": {"kind": "poi_category", "value": "Mystery and Xenology"},
        "links": [("EDAstro — GEC", "https://edastro.com/gec")],
    },
    {
        "id": "historical_memorials",
        "name": "Historical Sites & Memorials",
        "subtitle": "Real events and real people, marked in a fictional galaxy.",
        "rarity": "rare",
        "tags": ["memorial", "GEC", "history"],
        "lore": (
            "A handful of systems carry markers for things that actually happened — a "
            "tribute placed after a commander's death, a location tied to the game's own "
            "launch history, a real milestone by a real player. They pay nothing and map "
            "to nothing; they're catalogued because the community decided they were worth "
            "remembering."
        ),
        "find": (
            "No detector — the GEC's own volunteer-maintained list. This app "
            "cross-references it against your visited log."
        ),
        "facts": [
            ("Catalogued galaxy-wide", "10 systems (historical + memorial), in this app's cached GEC snapshot"),
            ("What they mark", "Real commanders, real dates, real community history"),
            ("Source", "edastro.com's Galactic Exploration Catalog"),
        ],
        "match": {"kind": "any", "specs": [
            {"kind": "poi_category", "value": "Historical"},
            {"kind": "poi_category", "value": "Memorials"},
        ]},
        "links": [("EDAstro — GEC", "https://edastro.com/gec")],
    },
]


CATALOG = {
    "guardian": GUARDIAN,
    "thargoid": THARGOID,
    "stellar": STELLAR,
    "deep_sky": DEEP_SKY,
    "materials": MATERIALS,
    "sights": SIGHTS,
}


# --------------------------------------------------------------------------
# Matching — turn a `match` spec into "what does the commander have?"
# --------------------------------------------------------------------------

def _dist(a, b) -> float:
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def _hit(rec: dict, spec: dict, cats: frozenset = frozenset()) -> bool:
    """Does one parsed system record satisfy a match spec?

    ``cats`` is the set of rarity-detector categories firing on this record,
    supplied by the caller so a whole-save scan happens once rather than once
    per codex entry. Empty when the spec doesn't need it.
    """
    kind = spec.get("kind")

    if kind == "detector":
        # Delegates to rarity_detectors so the codex and the notable channel can
        # never drift: one definition of "this is a striking sight", surfaced in
        # two places.
        return spec["category"] in cats

    if kind == "counter":
        return (rec.get(spec["field"]) or 0) > 0

    if kind == "star_type":
        prefixes = tuple(spec["prefixes"])
        return any(st.startswith(prefixes) for st in rec.get("star_types") or [])

    if kind == "planet_class":
        needle = spec["contains"].lower()
        if any(needle in (p or "").lower() for p in rec.get("rare_planets") or []):
            return True
        return any(needle in (b.get("planet_class") or "").lower()
                   for b in (rec.get("bodies") or {}).values())

    if kind == "planet_class_terraform":
        # Like "planet_class", but also requires a non-empty TerraformState on
        # the SAME body — can't reuse the rare_planets shortcut above since
        # that summary list carries no terraform info.
        needle = spec["contains"].lower()
        return any(needle in (b.get("planet_class") or "").lower() and b.get("terraform")
                   for b in (rec.get("bodies") or {}).values())

    if kind == "multi_planet_class":
        # 2+ bodies of one class in a system — optionally each also
        # terraformable. Used for tabbed codex cards (Water World / Ammonia
        # World) whose "multiple" subtab isn't tied to a rarity_detectors
        # category the way multi_elw is; kept generic rather than adding a
        # detector for every combination, since these aren't independently
        # scored as notable (see the ELW/Water World tabbed entries).
        needle = spec["contains"].lower()
        need_terraform = spec.get("terraform", False)
        count = sum(
            1 for b in (rec.get("bodies") or {}).values()
            if needle in (b.get("planet_class") or "").lower()
            and (not need_terraform or b.get("terraform"))
        )
        return count >= 2

    if kind == "named":
        wanted = {n.lower() for n in spec["names"]}
        return (rec.get("name") or "").lower() in wanted

    if kind == "alien_material":
        needle = spec["contains"].lower()
        return any(needle in ((m.get("label") or m.get("name") or "").lower())
                   or needle in (m.get("kind") or "").lower()
                   for m in rec.get("alien_materials") or [])

    if kind == "genus":
        needle = spec["contains"].lower()
        return any(needle in (g or "").lower()
                   for b in (rec.get("bodies") or {}).values()
                   for g in b.get("genera_present") or [])

    if kind == "signal_contains":
        needle = spec["value"].lower()
        return any(needle in (str(s.get("type") or s.get("label") or s)).lower()
                   for s in rec.get("signals") or [])

    if kind == "ggg":
        # The green-gas-giant catalogue is a pure name join — no journal event
        # identifies one, so this can never be scan-derived (see architecture.md).
        names = _ggg_names()
        return (rec.get("name") or "").strip().upper() in names

    if kind == "poi":
        # Community-known site of this kind, cross-referenced via the Canonn catalog.
        kinds = canonn.kinds_for(rec.get("name"), rec.get("system_address"))
        return spec["value"] in kinds

    if kind == "poi_label":
        # Finer than `poi`: the catalog's own entry_name (e.g. 'Thargoid Barnacle
        # Matrix', 'Guardian Ruins (Alpha)') so barnacles don't count as spires.
        sites = canonn.sites_for(rec.get("name"), rec.get("system_address"))
        wanted = spec["value"]
        needles = [n.lower() for n in spec["any"]]
        return any(
            s.get("kind") == wanted and any(n in (s.get("label") or "").lower() for n in needles)
            for s in sites
        )

    if kind == "poi_category":
        # Finer still: the GEC's own category field (e.g. 'Nebulae', 'Notable
        # Stellar Phenomena') on a scenic-kind site — for community waypoints
        # that aren't a rarity_detectors finding at all, just worth flying to.
        sites = canonn.sites_for(rec.get("name"), rec.get("system_address"))
        wanted = spec["value"].lower()
        return any(s.get("kind") == "scenic" and (s.get("category") or "").lower() == wanted
                   for s in sites)

    if kind == "any":
        return any(_hit(rec, sub, cats) for sub in spec["specs"])

    return False


_ggg_cache: set | None = None


def _ggg_names() -> set:
    """Systems holding a catalogued green gas giant, upper-cased for matching."""
    global _ggg_cache
    if _ggg_cache is None:
        try:
            _ggg_cache = {(g.get("system") or "").strip().upper()
                          for g in canonn.green_gas_giants({})}
        except Exception:
            _ggg_cache = set()
    return _ggg_cache


# Last whole-save scan, kept so repeat callers within one parse don't redo it.
# Keyed on the *identity* of the systems dict, not its contents: app.data()
# hands out one cached dict per parse and replaces it wholesale when the
# journal watcher invalidates, so "same object" is exactly "same save state".
# The dict itself is held (not just its id) so the id can't be recycled onto a
# different object while we're still claiming a hit for it.
_detector_cats_memo: dict = {"systems": None, "cats": None}


def detector_cats(systems: dict) -> dict:
    """{system name: frozenset of firing detector categories} for the whole save.

    Computed once per ``catalog()`` call and shared across every entry — scanning
    3,400 systems once per codex entry would be the same work ten times over.

    Memoized across calls too. One dashboard build alone asks for this scan
    three times (two ``catalog()`` calls plus the ledger's own sights count),
    and it is the single most expensive thing the dashboard does — ~0.5 s over
    a 3,800-system save, paid again on every page load and every live refresh.
    """
    import rarity_detectors

    memo = _detector_cats_memo
    if memo["systems"] is systems and memo["cats"] is not None:
        return memo["cats"]

    out = {}
    for name, rec in systems.items():
        try:
            out[name] = frozenset(f.category for f in rarity_detectors.scan_record(rec))
        except Exception:
            out[name] = frozenset()
    memo["systems"] = systems
    memo["cats"] = out
    return out


def _your_hits(systems: dict, spec: dict | None, limit: int = 6,
               detector_cats: dict | None = None, you_pos: list | None = None) -> dict:
    """Cross-reference an entry against the commander's own footprint.

    Returns {count, nearest: [{name, dist, visits}], has}. 'Nearest' is ordered
    by distance from your current position; entries with no star_pos, or no
    current position on file, carry ``dist: None`` and sort last.
    """
    if not spec:
        return {"count": 0, "nearest": [], "has": None}

    cats = detector_cats or {}
    hits = []
    for name, rec in systems.items():
        try:
            if _hit(rec, spec, cats.get(name, frozenset())):
                pos = rec.get("star_pos")
                dist = _dist(pos, you_pos) if pos and you_pos else None
                hits.append({
                    "name": name,
                    "dist": dist,
                    "visits": rec.get("visits") or 0,
                })
        except Exception:
            continue

    hits.sort(key=lambda h: (h["dist"] is None, h["dist"] or 0))
    trim = [{k: h[k] for k in ("name", "dist", "visits")} for h in hits]
    return {
        "count": len(hits),
        "nearest": trim[:limit],
        # The whole list, not just the first few. The card used to print
        # "+8 more" as dead text with those eight systems never leaving the
        # server, so the one question the entry raises — *which* ones? — had no
        # answer anywhere in the app. Sending them all costs nothing: the
        # largest entry in a 3,546-system save is 106 systems and the total
        # across all 42 entries is 380 rows.
        "systems": trim,
        "has": len(hits) > 0,
    }


def fixed_sites() -> list[dict]:
    """Every codex entry pinned to a real system — the routable ones.

    These are the hand-authored fixed points (the gathering farms and the named
    landmarks), as opposed to entries that describe a *class* of thing found in
    many places. Only these can become route waypoints.
    """
    out = []
    for key, entries in CATALOG.items():
        for e in entries:
            if e.get("system"):
                out.append({
                    "id": e["id"], "name": e["name"], "system": e["system"],
                    "body": e.get("body"), "coords_note": e.get("coords_note"),
                    "category": key, "subtitle": e["subtitle"],
                    "tags": e.get("tags", []),
                })
    return out


def route_targets(systems: dict, category: str | None = None) -> list[dict]:
    """Fixed codex sites as planner points ({name, star_pos, …}).

    Coordinates resolve from the commander's own systems first (real journal /
    EDSM coords), then by decoding the id64 offline — the same ladder
    canonn.catalog_systems uses, and still no network. A site we can place
    nowhere comes back with ``star_pos=None``; planner.plan_route counts those
    as ``unroutable`` rather than silently dropping them.
    """
    import id64  # local import: keeps the module import-light, matches canonn.py

    by_norm = {(n or "").strip().upper(): rec for n, rec in systems.items()}

    points = []
    for site in fixed_sites():
        if category and site["category"] != category:
            continue
        rec = by_norm.get(site["system"].strip().upper())
        pos = rec.get("star_pos") if rec else None
        addr = rec.get("system_address") if rec else None
        if pos is None and addr:
            try:
                pos = list(id64.decode_coords(int(addr)))
            except Exception:
                pos = None
        points.append({
            "name": site["system"],
            "star_pos": pos,
            "site": site["name"],
            "site_id": site["id"],
            "body": site["body"],
            "coords_note": site["coords_note"],
            "category": site["category"],
            "subtitle": site["subtitle"],
            "visited": bool(rec and (rec.get("visits", 0) > 0 or rec.get("in_visited_cache"))),
            "kinds": ["canon"],
        })
    return points


def _uses_detector(spec: dict | None) -> bool:
    """Does this match spec (recursing into ``any``) ever touch rarity_detectors?"""
    if not spec:
        return False
    if spec.get("kind") == "detector":
        return True
    if spec.get("kind") == "any":
        return any(_uses_detector(sub) for sub in spec["specs"])
    return False


def _entry_uses_detector(e: dict) -> bool:
    """Same as _uses_detector, but also checks a tabbed entry's subtabs."""
    if _uses_detector(e.get("match")):
        return True
    return any(_uses_detector(t.get("match")) for t in e.get("subtabs") or [])


def _rate_str(count: int, total: int) -> str:
    """'How common is this in YOUR log' — recomputed every request from the
    commander's own system count, never a frozen calibration snapshot.

    Earlier versions of several facts baked in one save's numbers verbatim
    ('about 1 system in 3,400') — accurate the day they were written, silently
    wrong as soon as the log grew. Any fact value containing the literal
    token ``{rate}`` gets it substituted here instead, so the number is always
    live. This only answers "how common in what you've explored" — it is NOT
    a galaxy-wide/community statistic (those, like green_gas_giant's "65
    known", stay as hand-written text; they don't come from the commander's
    own log and have no `total` to be a rate of).
    """
    if not total:
        return "not enough systems in your log yet"
    if not count:
        return f"0 of {total:,} systems in your log so far"
    n = total / count
    if n >= 1.5:
        return f"about 1 system in {round(n):,} in your log ({total:,} scanned so far)"
    return f"{count:,} of {total:,} systems in your log"


def _resolve_facts(facts: list | None, count: int, total: int) -> list:
    """Substitute the ``{rate}`` token in any fact value with a live rate."""
    if not facts:
        return facts or []
    rate = None
    out = []
    for k, v in facts:
        if isinstance(v, str) and "{rate}" in v:
            if rate is None:
                rate = _rate_str(count, total)
            v = v.replace("{rate}", rate)
        out.append((k, v))
    return out


def catalog(systems: dict | None = None, category: str | None = None,
            you_pos: list | None = None) -> dict:
    """The codex, optionally filtered to one category, cross-referenced against
    the commander's parsed systems. ``you_pos`` is the commander's current
    star_pos, used to sort each entry's matches by distance from here."""
    systems = systems or {}
    total_systems = len(systems)
    keys = [category] if category in CATALOG else list(CATALOG.keys())

    # Only pay for the whole-save detector scan if a selected entry actually
    # needs it — the Guardian and Thargoid categories never do.
    needs_detectors = any(_entry_uses_detector(e)
                          for key in keys for e in CATALOG[key])
    save_cats = detector_cats(systems) if needs_detectors else {}

    out = {}
    for key in keys:
        entries = []
        for e in CATALOG[key]:
            entry = {k: v for k, v in e.items() if k not in ("match", "subtabs")}
            entry["category"] = key
            if e.get("subtabs"):
                # A tabbed card (ELW / Water World / Ammonia World): one
                # shared name/lore/find, several independently-matched views
                # (any / terraformable / multiple / multiple terraformable).
                # Each subtab keeps its own facts + you-stats; the card's
                # top-level "you" is the UNION across all subtabs, so the
                # existing have/missing filter and count badge still work
                # without knowing subtabs exist.
                subtabs_out = []
                union = {}
                for t in e["subtabs"]:
                    hits = _your_hits(systems, t.get("match"), detector_cats=save_cats,
                                       you_pos=you_pos)
                    subtabs_out.append({
                        "key": t["key"],
                        "label": t["label"],
                        "rarity": t.get("rarity", e.get("rarity")),
                        "facts": _resolve_facts(t.get("facts"), hits["count"], total_systems),
                        "you": hits,
                    })
                    for h in hits.get("systems", []):
                        union[h["name"]] = h
                entry["subtabs"] = subtabs_out
                merged = sorted(union.values(),
                                key=lambda h: (h["dist"] is None, h["dist"] or 0))
                entry["you"] = {
                    "count": len(merged),
                    "nearest": merged[:6],
                    "systems": merged,
                    "has": len(merged) > 0,
                }
            else:
                hits = _your_hits(systems, e.get("match"), detector_cats=save_cats,
                                   you_pos=you_pos)
                entry["you"] = hits
                entry["facts"] = _resolve_facts(e.get("facts"), hits["count"], total_systems)
            entries.append(entry)
        out[key] = entries

    return {
        "categories": CATEGORIES,
        "entries": out,
        "total": sum(len(v) for v in out.values()),
    }
