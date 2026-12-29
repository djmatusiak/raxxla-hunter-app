"""rarity_detectors.py — offline detectors for community-documented rare finds.

Pure functions over PARSED body/system records (the parser already folded the
Scan events; no journal re-parse needed). Each detector yields a Finding
``(category, detail, weight)``. Weight is the NOTABLE channel's currency — and
NOTABLE is deliberately kept separate from exploration *value* and from the
Raxxla *anomaly* signal (see system_channels): a system can be valuable without
being notable, and notable without being Raxxla-relevant. That separation is
the whole point; don't blend these into one number.

The zero-weight ``LOOKS_RARE_BUT_ISNT`` set documents finds that FEEL rare but
are common enough on an explorer's route that scoring them would only add noise.
It's kept visible (not deleted) so the reasoning stays auditable.

Weights are intentionally conservative. Change them deliberately, not casually —
they encode "how much should this nudge a system up the notable list".
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional


@dataclass
class Finding:
    category: str
    detail: str
    weight: int
    # Optional grouping label for UI/codex display — lets mutually-exclusive
    # categories (e.g. carbon_star / cj_carbon_star) share a browsing shelf
    # without being merged for scoring. None means "no family, stands alone."
    family: Optional[str] = None


# Finds that read as rare but aren't, on a typical exploration route. Detected
# and nameable, but scored zero so they never inflate the notable list.
LOOKS_RARE_BUT_ISNT = {
    "neutron_star":        "Neutron stars are common on plotted routes.",
    "black_hole":          "Black holes are uncommon but heavily catalogued — not a find.",
    "ringed_gas_giant":    "Ringed gas giants are everywhere.",
    "terraformable_hmc":   "Terraformable high-metal-content worlds are routine.",
    "single_elw":          "One Earth-like is valuable, not rare — see the exploration channel.",
    "main_sequence_ofgkm": "O/B/A/F/G/K/M main-sequence stars are the bulk of the galaxy.",
}

# ---- weights (the notable channel's currency) --------------------------------
W = {
    # Helium giants, split: the plain "Helium gas giant" is the rarer of the two.
    # Neither appears once in 5,579 scanned bodies, where the rarest class held is
    # a water giant at 1 in 1,115 — so both outrank everything in that save.
    "helium_gas_giant":     11,   # "Helium gas giant"
    "helium_rich_giant":     8,   # "Helium rich gas giant"
    "water_giant_life":     10,   # "Water giant with life" — rarer than a plain one
    "helium_hint":           2,   # an ordinary giant sitting just under the cutoff
    "water_giant":           4,
    "world_as_moon":         8,   # ELW/WW/AW sitting in a moon slot — striking config
    "ringed_atmospheric_world": 7,  # ringed ELW/WW/AW — genuinely rare. NOT landable in-game
                                     # (thick atmospheres block both ship and SRV landing);
                                     # named for what makes it rare, not for landability.
    "rare_white_dwarf":      5,   # DAZ/DBZ/D..Z/D..V metal-polluted or variable
    "carbon_star":           4,   # C/CN/CH/CS
    "cj_carbon_star":        7,   # CJ specifically — uncommon
    "wolf_rayet":            8,   # W/WN/WC/WO
    "s_type_star":           5,   # S / MS zirconium stars
    "herbig_aebe":           7,   # AeBe protostars
    "ringed_star":           6,   # a star with its own ring system
    "high_g_landable":       5,   # landable body >= 3 g
    "multi_elw":             9,   # 2+ Earth-likes in one system
    # Mirror multi_elw for the other two atmospheric-world classes — same
    # "notable configuration, not just a notable body" idea. Calibrated
    # against a real 3,573-system save: Water World pairs are slightly more
    # common than ELW pairs (7 vs 6 systems), Ammonia World pairs are
    # unseen there (0 systems) — consistent with plain Ammonia World being
    # rarer than Water World or ELW individually (11 vs 65 vs 34 bodies).
    "multi_water_world":     8,
    "multi_ammonia_world":  13,   # no known instance locally; scaled off the base
                                  # class rarity the way landable_ammonia_rich was
    "multi_compact":        10,   # 2+ black holes or 2+ neutron stars in a system
    "stellar_nursery":      10,   # a swarm of protostars — see thresholds below
    "protostar_pair":       12,   # a protostar and a gas giant on one barycentre
    # EDAstro/GEC per-body notable criteria (see the "Collection of Wonders"
    # POI page, which lists these exact tags). "Uncommon Secondary Star" is the
    # one still missing: it needs a trustworthy "which star is the primary" test,
    # and the obvious `body_id == 0` assumption returned zero, so it stays out
    # rather than being approximated.
    "ringed_compact":        8,   # a neutron star / black hole / white dwarf with a true ring
    "fast_orbit":            5,   # orbital period under ~10 hours
    "compact_fast_orbit":   12,   # a body racing around a dead star — the rarest sight here
    "wide_ring":             7,   # a ring system spanning light-seconds
    "close_orbit":           7,   # a body hugging its parent — EDAstro's "Close Orbit"
    "green_gas_giant":      15,   # was the rarest thing in the catalogue until the landable
                                  # rare-atmosphere detectors below — 65 known still outranks
                                  # everything except those two, see the comment down there
    "ggg_phenomena_hint":   11,   # NSP in a K10 region = a green giant is here
    "g4_organism":           6,   # Brain Tree / Crystalline Shards — guaranteed Grade 4 mats (raw caps at G4)
    "harvestable_organism":  3,   # Bark Mound / Amphora Plant — Thargoid-associated fixed sites; the author reports
                                  # most Bark Mounds are no longer gatherable post-war (still worth tracking
                                  # as a location marker even where the harvest itself is dead)

    # The codex's ACTUAL Helium Gas Giant rule, computed directly from
    # composition rather than trusting PlanetClass: He% > H%. Weighted near
    # the named helium_gas_giant finding because it IS that finding — this is
    # confirmation from the primary source (atmosphere data), not a proxy.
    # It will usually co-occur with helium_gas_giant on a body the game named
    # correctly; that overlap is expected, not double-counting (same reasoning
    # as ringed_compact stacking with multi_compact).
    "he_exceeds_h":          9,
    "rare_atmosphere":       6,   # Silicate or Metallic vapour ANYWHERE — rare in absolute terms,
                                  # but common conditional on body type (see below)
    "extreme_temperature":   5,   # a terrestrial body running far hotter than its class implies
    "extreme_pressure":      9,   # gas-giant-density atmosphere on a body the game still calls terrestrial

    # A "thin" atmosphere on a LANDABLE body is a structurally different find
    # from the same gas in bulk — see the long comment at _LANDABLE_RARE_ATMOSPHERES.
    # Weights follow u/TheRabbitman001's galaxy-wide journal-dump census
    # (r/EliteDangerous, "The rarest thing in the entire game hasn't even
    # been discovered once. YET..." + its UPDATE post), which counts actual
    # confirmed systems rather than a self-reported catalogue — the same
    # source class as green_gas_giant's edGGG count, just a different survey.
    "landable_ammonia_rich": 16,  # ~10 known galaxy-wide — rarer than green_gas_giant's 65
    "landable_metallic_vapour": 19,  # NEVER confirmed landable as of the source post — the
                                      # single rarest thing this app can flag, if it ever fires
    "landable_water":         9,  # "the most rare of the 'pure' atmosphere types"
    "landable_oxygen":        9,  # "followed somewhat closely by" landable water
    "landable_silicate_vapour": 10,  # ~99% of Silicate Vapour is on Metal-Rich bodies and only
                                      # ~0.2% of THOSE are landable — the landable one is the find
    # Confirmed by TWO independent sources: the same spreadsheet notes "Thin
    # Ammonia and Oxygen ... not on any landable body types", and a live
    # commander cross-check of every atmosphere sub-type on Spansh (2026-07)
    # reproduced the same zero. Unlike landable_metallic_vapour, this ISN'T
    # explained by the 0.1 atm landing-pressure wall — it's a THIN (pressure-
    # eligible) atmosphere that still has never once been found landable, no
    # mechanical reason required. Weighted alongside metallic vapour as the
    # app's other "this may not exist" trophy.
    "landable_ammonia_oxygen": 18,

    # Metal Rich is a genuinely rare and mostly hostile class; terraformable
    # Metal Rich is community-reported at only ~60 known galaxy-wide —
    # roughly on par with green_gas_giant's 65. NOT the same thing as
    # terraformable HMC, which is routine (see LOOKS_RARE_BUT_ISNT above).
    # Confirmed in a real 5,890-planet save: 64 Metal Rich bodies total,
    # ZERO of them terraformable.
    "terraformable_metal_rich": 15,
    # Two ordinary planets sharing a barycentre (orbiting each other, not the
    # star) are common enough alone — 285 of 3,573 systems in a real save,
    # mostly boring Icy+Icy or HMC+HMC pairs. What's rare is when one of the
    # pair is an ELW / Water World / Ammonia World: 15 of those 285 (0.42% of
    # all systems, after filtering out same-Null-id groups that DON'T
    # actually share an orbital period — see the long comment at the
    # detector itself) — in line with close_orbit (0.55%) and wide_ring (0.4%).
    "world_pair":             8,

    # --- Estimated weights (2026) — no census/percentage source exists for
    # these combinations yet, unlike everything above. Judged by analogy to
    # the nearest comparable category rather than measured; revisit once
    # there's real rarity data to calibrate against instead of a guess.
    "giant_moon":             9,   # a moon that outsizes its own planet — rarer-reading than
                                    # world_as_moon (an atmospheric world merely IN a moon slot)
    "compact_remnant_world":  6,   # a planet orbiting a dead star, any period — compact_fast_orbit
                                    # is the rarer fast-orbit subset of this same configuration
    "exotic_star_notable_world": 9,  # ELW/WW/AW/terraformable candidate around a Wolf-Rayet/
                                       # carbon/S-type/Herbig-AeBe star — near multi_elw's tier
    "multi_ring_system":      7,   # 4+ distinct (non-belt) ringed bodies in one system —
                                    # below ringed_star/ringed_compact since it needs no rare star
}

# Reactive Fungal Life — scanned like any exobiology genus AND shoot-harvested
# with the SRV for raw materials. Brain Tree / Crystalline Shards additionally
# guarantee a Grade 4 material (canon.py tags both "G4" — raw materials cap
# at Grade 4, G5 only exists for encoded/manufactured); Bark Mound / Amphora
# Plant yield follows the body's composition like any other raw harvest.
_HARVESTABLE_GENUS_HINTS = ("brain tree", "crystalline shard", "bark mound", "amphora plant")
_G4_GENUS_HINTS = ("brain tree", "crystalline shard")

# Green gas giants, by the codex EntryID the game fires when you FSS one.
# A green giant is a RENDERING artefact, not a body class, so nothing in a Scan
# distinguishes one — but the codex names it, and the EntryID says which kind.
# (Confirmed live 2026-07-21 at Blu Thua IS-B c13-6: EntryID 1200602,
# "$Codex_Ent_Green_Sudarsky_Class_II_Name;".)
#
# Note ``BodyID`` on that event is 0 — the ARRIVAL STAR, not the giant (which
# was body 2). The codex names the *system* and never which body is green, so
# this is deliberately a system-level find with no body attached.
# ⚠ The life-bearing pair is MISLABELLED BY THE GAME and has been since the Codex
# shipped in Dec 2018. An **ammonia**-based-life green giant registers under the
# **water**-based-life entry, and an actual water-based-life one registers
# nothing at all. So receiving 1200402 means you almost certainly found an
# AMMONIA-life giant, and 1200302 is not expected to fire at all. Frontier are
# aware; unfixed as of Jan 2025. Reporting 1200402 as "water-based life" would
# repeat the game's own error, so the label says what it actually means.
_GREEN_GIANT_ENTRY_IDS = {
    1200102: "Green water giant",
    1200302: "Green gas giant with ammonia-based life",
    1200402: "Green gas giant with ammonia-based life "
             "(the game files these under water-based life — a known bug)",
    1200502: "Green Class I gas giant",
    1200602: "Green Class II gas giant",
    1200702: "Green Class III gas giant",
    1200802: "Green Class IV gas giant",
    1200902: "Green Class V gas giant",
}

# Marx's guide: in these two regions a Notable Stellar Phenomenon containing a
# K10-Type Anomaly spawns in systems that hold a green gas giant. It shows on the
# left panel at any distance — no FSS needed — which is the only way to spot one
# without scanning every giant in the system. It does NOT make green giants more
# common there, only easier to notice.
_K10_REGIONS = {"galactic centre", "ryker's hope"}

# Light-second in metres — journal radii and axes are metres.
LS = 299_792_458.0

# EDAstro tags "Wide Ring" on their POI pages, with examples running 1.73-8.60 Ls.
# Calibrated against 494 true rings in a real save: median width 0.14 Ls, p90
# 0.85, p99 3.05. 1.5 Ls brackets their smallest example and still flags only
# 14 systems (0.4%).
_WIDE_RING_METRES = 1.5 * LS

# A stellar nursery: pre-main-sequence stars in a crowd. T Tauri (TTS) are the
# low-mass protostars, Herbig Ae/Be the intermediate-mass ones (2-8 M☉), and a
# real star-forming cluster produces both from the same collapsing cloud.
#
# One or two T Tauri is ordinary — 14 of the 21 T-Tauri systems in a 3,546-system
# save hold only one or two, which is why `detect_body` scores TTS at zero and
# only the CONFIGURATION is notable. Two thresholds, because the AeBe changes
# what the group means: with an intermediate-mass sibling present the cluster is
# unambiguous, so 3 T Tauri suffice; without one, ask for 4.
#
# The alone-threshold was 5, and it missed Bleae Thua DA-A e4 by a single star —
# a B primary, four T Tauri and a Sudarsky class III gas giant, which is exactly
# the sight this detector exists to find. The counts across that save argue for
# 4 as well: 10 systems hold one T Tauri, 4 hold two, 2 hold three, 3 hold four,
# and then nothing at all until 9 and 10. Four is where the crowd starts.
#
#   alone >= 5   2 systems   1 in 1,773
#   alone >= 4   5 systems   1 in 709     <- here
#   alone >= 3   7 systems   1 in 506
_NURSERY_TTS_WITH_AEBE = 3
_NURSERY_TTS_ALONE = 4

# A body orbiting inside ~3 parent radii visually fills its parent's sky.
# EDAstro's own example (Skaude AA-A h294 AB 2 a a — orbital radius 23,069 km,
# parent radius 8,889 km) is 2.6x. Real save: 20 bodies in 19 systems (0.55%).
_CLOSE_ORBIT_RADII = 3.0

# An orbit this short is a striking sight (bodies whipping around a close
# parent). EDAstro tags these "Fast Orbit"; 10h is comfortably inside what reads
# as fast without flagging ordinary close moons.
_FAST_ORBIT_SECONDS = 10 * 3600

# A body orbiting a *compact remnant* quickly is a different sight from a fast
# moon: you are watching a world race around a neutron star or black hole, and
# if it is landable you can stand on it and look up at one. The context is what
# makes it notable, so the window is wider than _FAST_ORBIT_SECONDS — a day-long
# orbit around a dead star still reads as fast for that setting, while an
# ordinary planet around an ordinary star at the same period does not.
#
# Calibration: across a 3,468-system save, 33 bodies orbit a compact remnant and
# the *fastest* is 389 h. Nothing in real data trips this yet, which is the
# point — it is a hunting target, not a trophy count.
_COMPACT_FAST_ORBIT_SECONDS = 24 * 3600

# Collapsed stellar remnants: neutron star, black hole, and the white dwarf
# classes (all journal StarType codes beginning 'D').
_COMPACT_STARS = ("N", "H", "SUPERMASSIVEBLACKHOLE")

# star_type sets (journal StarType codes)
_RARE_WD_EXTRA = ("Z", "V")                 # metal-polluted / variable white dwarfs
_CARBON = {"C", "CN", "CH", "CHd", "CS"}
_WOLF_RAYET_PREFIX = ("W",)                 # W, WN, WNC, WC, WO
_S_TYPE = {"S", "MS"}
# Substrings of planet_class for ELW / Water World / Ammonia World. These are
# NEVER landable in-game — thick atmospheres block ship and SRV landing on all
# three, even post-Odyssey. They're notable here for rarity of configuration
# (moon slot, rings), not for being landable. Don't let this list's contents
# leak the word "landable" anywhere in a category name or UI string.
_ATMOSPHERIC_WORLDS = ("earth", "water world", "ammonia world")
_MOON_PARENT_KEY = "Planet"

# The game's own documented terraforming-candidate classes, minus Water World
# (already in _ATMOSPHERIC_WORLDS). "rocky body" (not "rocky ice body") is
# deliberate — Rocky Ice isn't on the documented candidate list, and the
# substring doesn't accidentally match it ("rocky ice body" never contains
# the contiguous text "rocky body"). Used by world_pair: a TERRAFORMABLE one
# of these is itself a near-habitable "candidate" world, so pairing with an
# ELW/WW/AW is still a real find — an ordinary, non-terraformable one is not,
# same as the routine HMC+HMC / Icy+Icy pairs that detector already excludes.
_TERRAFORM_CANDIDATE_CLASSES = ("high metal content", "metal rich", "rocky body")


def _pc(body: dict) -> str:
    return (body.get("planet_class") or "").lower()


def _is_moon(body: dict) -> bool:
    """Immediate parent is a Planet -> this body sits in a moon slot."""
    parents = body.get("parents")
    if not parents or not isinstance(parents, list):
        return False
    return _MOON_PARENT_KEY in (parents[0] or {})


# A giant this close to the ceiling is worth a pointer, not a prize. See the
# note at the call site for where the number comes from.
#
# GAS GIANTS ONLY. Without that gate this fired 431 times on icy and rocky
# bodies, which routinely carry helium atmospheres at 85-98% — the number means
# something completely different there, and it drowned the five giants that
# actually matter.
_HELIUM_HINT = 30.0


def _helium_fraction(body: dict) -> float:
    """Helium percentage from the journal's AtmosphereComposition, 0 if absent."""
    for part in body.get("atmosphere_composition") or []:
        if str(part.get("Name") or part.get("name") or "").lower() == "helium":
            try:
                return float(part.get("Percent") or part.get("percent") or 0.0)
            except (TypeError, ValueError):
                return 0.0
    return 0.0


def _hydrogen_fraction(body: dict) -> float:
    """Hydrogen percentage from AtmosphereComposition, 0 if absent.

    Paired with _helium_fraction to compute the codex's ACTUAL Helium Gas
    Giant rule (He% > H%), per the forum community's reverse-engineering of
    the class: the codex text says only "more Helium than Hydrogen", nothing
    about a percentage floor. A blunt >30%-of-atmosphere threshold on ordinary
    giants is a DIFFERENT, unrelated statistic (see _HELIUM_HINT below) — it
    describes how helium-rich ordinary giants get, not what triggers HGG.
    """
    for part in body.get("atmosphere_composition") or []:
        if str(part.get("Name") or part.get("name") or "").lower() == "hydrogen":
            try:
                return float(part.get("Percent") or part.get("percent") or 0.0)
            except (TypeError, ValueError):
                return 0.0
    return 0.0


# Calibrated against 5,890 planets in a real save. The journal's Atmosphere
# field is free text ("hot thick sulfur dioxide atmosphere") but falls back to
# the raw AtmosphereType enum ("SulphurDioxide", no spaces, British spelling)
# whenever Atmosphere itself came back empty — both forms show up in real
# data, so matching must normalise both away rather than pick one spelling.
#
# The original guess here (neon/argon/sulphur dioxide as "sought after") was
# WRONG: those are 6-8% of all planets with an atmosphere in a real save —
# more common than water or ammonia in this log. Dropped. Two types cleared a
# bar comparable to this file's other detectors (close_orbit 0.55%, wide_ring
# 0.4%):
#   silicate vapour   19 / 5,890  0.32%
#   metallic vapour    1 / 5,890  0.02%  (a single body, in this save)
#
# "Ammonia and oxygen" was a THIRD candidate (6 / 5,890, 0.10% of ALL planets)
# but that number is rare unconditionally, not rare conditional on what
# actually carries it: it NEVER appears on any body except an Ammonia World
# (confirmed: 0 hits elsewhere in a real save), and it's the MAJORITY reading
# among Ammonia Worlds specifically (6 of 11 in that save; the rest show a
# blank/None atmosphere string rather than something different). Flagging it
# is redundant with "found an Ammonia World" — this app already tracks that
# separately (ammonia_worlds counter) — and repeats the exact mistake the
# bare "ammonia" substring bug made earlier in
# this file: a statistic that's rare in the galaxy but not rare given the
# class it's conditioned on. Dropped for the same reason.
def _normalize_atmosphere(raw: str) -> str:
    # "and" only shows up in "ammonia and oxygen" — the descriptive-text form
    # of the class. Without stripping it, that form normalises to
    # "ammoniaandoxygen" while the raw AtmosphereType fallback ("AmmoniaOxygen")
    # normalises to "ammoniaoxygen" — two different strings for the same gas,
    # so a keyword match written against one form silently misses the other.
    a = (raw or "").lower().replace(" atmosphere", "").replace(" and ", " ").strip()
    return a.replace("sulfur", "sulphur").replace(" ", "")


_RARE_ATMOSPHERES = {"silicatevapour", "metallicvapour"}
_RARE_ATMOSPHERE_LABEL = {
    "silicatevapour": "Silicate vapour",
    "metallicvapour": "Metallic vapour",
}

# LANDABLE variants of a "thin" atmosphere are a DIFFERENT find from the same
# gas in bulk, and the general _RARE_ATMOSPHERES check above misses this
# entirely — landability isn't about which gas, it's the journal's own
# ``landable`` flag, and a galaxy-wide community census (u/TheRabbitman001,
# r/EliteDangerous, cross-checked against a live spreadsheet at
# https://docs.google.com/spreadsheets/d/1eFev2Gh182FUporBzgrHGlls1rXVgrEirXbhhqXxrpI)
# shows landability is wildly uneven across gas types:
#   - Thin Ammonia-rich: ~10 known in the ENTIRE galaxy, 8 of them landable —
#     the rarest confirmed landable atmosphere there is.
#   - Thin Water / Water-rich and Thin Oxygen: the rarest of the "pure"
#     (non-Rich) landable types — confirmed in THIS save at 3 bodies each out
#     of 3,567 landable bodies (0.08%), matching the community's ranking.
#   - Hot thin Silicate Vapour makes up ~99% of Metal-Rich atmospheres, but
#     only ~0.2% of THOSE are landable — the landable one is the actual find,
#     not the gas itself (confirmed here: 0 of this save's 3,567 landable
#     bodies carry it).
#   - Hot thin Metallic Vapour had NEVER been confirmed landable as of the
#     source post (Metal-Rich only, every known example is thick/non-landable)
#     — the poster's theory is Frontier hard-excluded it from the landable
#     table. If this ever fires, it is a candidate for an actual game-first,
#     not just a rare find (confirmed here: 0 of 3,567).
#   - Thin Ammonia and Oxygen (Ammonia World's own atmosphere) is the SAME
#     situation, confirmed independently twice: the source spreadsheet notes
#     it explicitly ("not on any landable body types"), and a commander's own
#     live Spansh sweep of every atmosphere sub-type (2026-07) found zero
#     landable results too. Unlike Metallic Vapour, there's no 0.1 atm
#     landing-pressure wall to blame — this one IS thin, IS pressure-eligible,
#     and has still never been found landable.
# All five of the above are 0-count in this save; the community numbers are
# the only calibration available for something this rare (same situation as
# green_gas_giant's edGGG count — local frequency is meaningless at n=10).
_LANDABLE_RARE_ATMOSPHERES = [
    # (normalized substring, category, label) — checked in this order so more
    # specific substrings match before the shorter ones they contain
    # ("waterrich" before "water", "ammoniaoxygen" before the bare "oxygen"
    # it also contains).
    ("ammoniarich", "landable_ammonia_rich", "Ammonia-rich"),
    ("ammoniaoxygen", "landable_ammonia_oxygen", "Ammonia and oxygen"),
    ("metallicvapour", "landable_metallic_vapour", "Metallic vapour"),
    ("silicatevapour", "landable_silicate_vapour", "Silicate vapour"),
    ("waterrich", "landable_water", "Water-rich"),
    ("water", "landable_water", "Water"),
    ("oxygen", "landable_oxygen", "Oxygen"),
]

# A terrestrial body running this hot is a genuine oddity worth a second
# look (tidal heating from a close/eccentric orbit, usually). Calibrated
# against 5,409 non-giant planets in a real save: median 109K, p95 825K,
# p99 1,660K, max 8,711K. 2000K sits just past p99 and flags 40 bodies
# (0.74%) — in line with close_orbit (0.55%) and wide_ring (0.4%).
_EXTREME_TEMP_K = 2000.0

# Straight from the forum thread: real examples exist of "icy" bodies with
# atmospheres in the TENS OF MILLIONS of atmospheres — denser than Jupiter's
# core (~100M atm) — that Stellar Forge still classifies as terrestrial
# because atmosphere gets layered on AFTER the planet type is locked in. That
# is precisely the "should have been a gas giant" signal. Calibrated against
# 5,409 non-giant planets in a real save: 12 bodies (0.22%) clear 1,000,000
# atm, topping out at 27.4 million atm — confirms both the threshold and
# that the forum's "tens of millions" claim shows up in real data.
_EXTREME_PRESSURE_ATM = 1_000_000.0
_ATM_PER_PASCAL = 1.0 / 101_325.0


def _grav_g(body: dict) -> Optional[float]:
    g = body.get("gravity")
    return g / 9.80665 if g is not None else None


def _is_compact(star_type: Optional[str]) -> bool:
    """Neutron star, black hole, or any white dwarf class ('D...')."""
    s = (star_type or "").upper()
    return s in _COMPACT_STARS or s.startswith("D")


def _exotic_star_label(star_type: Optional[str]) -> Optional[str]:
    """Human label if this is a Wolf-Rayet/carbon/S-type/Herbig-AeBe star,
    else None. Mirrors detect_body's own star-type classification (lines
    ~552-570) so a planet's parent star is judged by the exact same rules as
    the star would be judged on its own — kept as a separate small helper
    rather than imported logic since detect_body works one body at a time and
    has no notion of "this star, looked up for a different body"."""
    s = (star_type or "").upper()
    if s.startswith(_WOLF_RAYET_PREFIX) and s not in ("W",) or s in ("W", "WN", "WC", "WO", "WNC"):
        return "Wolf-Rayet"
    if s == "CJ" or s in _CARBON:
        return "carbon"
    if s in _S_TYPE:
        return "S-type"
    if s == "AEBE" or s.startswith("AEBE"):
        return "Herbig Ae/Be"
    return None


def _bodies_by_id(rec: dict) -> dict:
    """Bodies keyed by integer body id, for joining a body to its parent.

    The parser keys ``rec['bodies']`` by body id and each record repeats it in
    an ``id`` field — but NOT in ``body_id``, which is ``None`` on every body.
    Joining on ``body_id`` silently matches nothing and any detector built on it
    quietly reports zero. Join on the key. (Keys are ints from the parser and
    strings in hand-written fixtures, so normalise both.)
    """
    out = {}
    for key, body in (rec.get("bodies") or {}).items():
        try:
            out[int(key)] = body
        except (TypeError, ValueError):
            continue
    return out


def _parent_star(by_id: dict, body: dict) -> Optional[dict]:
    """The star this body directly orbits, or None if it orbits a planet.

    ``parents`` runs innermost-first and frequently opens with a ``Null``
    barycentre or a ``Ring`` rather than the physical parent, so skip past those.
    A ``Planet`` entry ends the search: this body is a moon, and a moon whipping
    round its planet is an ordinary fast orbit, not a body racing a dead star.
    """
    for entry in body.get("parents") or []:
        if not isinstance(entry, dict):
            continue
        if "Star" in entry:
            return by_id.get(entry["Star"])
        if "Planet" in entry:
            return None
    return None


def _direct_parent(by_id: dict, body: dict) -> Optional[dict]:
    """The body this one *directly* orbits, or None.

    ``SemiMajorAxis`` is measured about the **immediate** parent, so this must
    not walk up the chain the way `_parent_star` does. Pluto is the cautionary
    case: its parents are ``[{Null: 31}, {Star: 0}]`` and its semi-major axis is
    2,034 km — its orbit about the Pluto–Charon **barycentre**, not about Sol.
    Skipping the Null and dividing by Sol's radius gives 0.003 parent radii and
    declares Pluto to be hugging the Sun.

    A ``Null`` barycentre has no radius and nothing to compare against, so those
    bodies (1,614 of 5,522 in a real save) simply aren't answerable here.
    """
    parents = body.get("parents")
    if not parents or not isinstance(parents, list) or not isinstance(parents[0], dict):
        return None
    first = parents[0]
    if "Null" in first or "Ring" in first:
        return None
    pid = first.get("Planet", first.get("Star"))
    return by_id.get(pid) if pid is not None else None


def detect_body(body: dict) -> List[Finding]:
    """Rare finds on one body. Stars and planets both flow through here."""
    out: List[Finding] = []
    # Ring/belt SAASignalsFound pseudo-bodies ("X 3 A Ring") aren't real
    # orbiting objects — the parser stores them as their own body entry
    # (hotspot data lives in THEIR other_signals, not the planet's), and they
    # inherit the planet's own orbital_period/semi_major. That made them fire
    # findings like fast_orbit ("Orbits in 9.8h") describing the ring's
    # numbers as if a body were racing around something. Every real body has
    # a star_type or a planet_class; a ring pseudo-body has neither.
    name = (body.get("name") or "").strip().lower()
    if body.get("star_type") is None and body.get("planet_class") is None and name.endswith(" ring"):
        return out
    star = body.get("star_type")
    pc = _pc(body)
    rings = body.get("rings") or []
    # True planetary rings only, not asteroid belts. A belt's name ends in
    # "... A Belt" while its class is an ordinary composition ("Rocky", "Metal
    # Rich"), so testing `class or name` short-circuited on the class and never
    # saw the name — every star with an asteroid belt (very common) was counted
    # as ringed. Test BOTH fields together.
    true_rings = [r for r in rings
                  if "belt" not in f"{r.get('class') or ''} {r.get('name') or ''}".lower()]

    # Width is notable whatever the ring is around, so this must sit BEFORE the
    # star early-return below — putting it in the planet section silently skipped
    # every ringed star and reported 4 systems where the real answer is 13.
    for r in true_rings:
        w = r.get("width")
        if w and w >= _WIDE_RING_METRES:
            out.append(Finding("wide_ring",
                               f"{r.get('name') or 'A ring'} spans {w / LS:.2f} Ls",
                               W["wide_ring"]))

    if star:
        s = star.upper()
        if s.startswith(_WOLF_RAYET_PREFIX) and s not in ("W",) or s in ("W", "WN", "WC", "WO", "WNC"):
            out.append(Finding("wolf_rayet", f"Wolf-Rayet star ({star})", W["wolf_rayet"]))
        elif s == "CJ":
            # Mutually exclusive with carbon_star below so a CJ body is never
            # scored twice for the same star — but both share family=
            # "carbon_star" so your codex UI can list them on one shelf
            # ("Carbon stars: C, CN, CH, CHd, CS, CJ") without merging their
            # distinct weights.
            out.append(Finding("cj_carbon_star", f"CJ carbon star ({star})", W["cj_carbon_star"],
                               family="carbon_star"))
        elif s in _CARBON:
            out.append(Finding("carbon_star", f"Carbon star ({star})", W["carbon_star"],
                               family="carbon_star"))
        elif s in _S_TYPE:
            out.append(Finding("s_type_star", f"S-type (zirconium) star ({star})", W["s_type_star"]))
        elif s == "AEBE" or s.startswith("AEBE"):
            out.append(Finding("herbig_aebe", f"Herbig Ae/Be protostar ({star})", W["herbig_aebe"]))
        elif s.startswith("D") and any(c in s[1:] for c in _RARE_WD_EXTRA):
            out.append(Finding("rare_white_dwarf", f"Metal-polluted/variable white dwarf ({star})", W["rare_white_dwarf"]))
        # A ringed compact remnant (neutron star, black hole, or white dwarf) is
        # markedly rarer and more striking than an ordinary ringed star — EDAstro
        # tags "Ringed Neutron Star" etc. as their own notable. Rank it above a
        # plain ringed star and don't double-count.
        if true_rings:
            if s in ("N", "H") or s.startswith("D"):
                kind = {"N": "neutron star", "H": "black hole"}.get(s, "white dwarf")
                out.append(Finding("ringed_compact", f"Ringed {kind} ({star})",
                                   W["ringed_compact"]))
            else:
                out.append(Finding("ringed_star", f"Ringed {star} star", W["ringed_star"]))
        return out

    # planets ----------------------------------------------------------------
    if "helium" in pc:
        rich = "rich" in pc
        cat = "helium_rich_giant" if rich else "helium_gas_giant"
        out.append(Finding(cat, body.get("planet_class") or "Helium gas giant", W[cat],
                           family="helium_giant"))
    elif "giant" in pc and _helium_fraction(body) > _HELIUM_HINT:
        # NOT a predictor of HGG — see he_exceeds_h below for the actual rule.
        # This is a separate, unrelated statistic: every ordinary gas giant is
        # mostly hydrogen and helium, and across 464 distinct giants in a real
        # save the helium fraction runs a median of 26.4% and tops out at
        # 31.46%, with nothing above 32%. That ceiling is just descriptive of
        # how helium-rich ordinary giants get — the forum community's own
        # research (proc-gen "HGGs" sharing exact atmosphere compositions with
        # unrelated icy bodies, e.g. Ooch Chrea at 0.1% He) argues against any
        # causal link between this ceiling and reclassification. Kept as a
        # low-weight curiosity, not a "getting close" flag.
        out.append(Finding("helium_hint",
                           f"{_helium_fraction(body):.1f}% helium (median ~26%)",
                           W["helium_hint"], family="helium_giant"))

    # The codex's literal rule, computed from composition rather than trusted
    # off PlanetClass: Helium% > Hydrogen%. Runs on ANY gas giant, independent
    # of the branch above, so it (a) confirms a correctly-named helium giant
    # from source data, and (b) would catch a body that meets the rule under a
    # different or buggy PlanetClass string, which is exactly the scenario the
    # forum thread's proc-gen HGG analysis raises.
    if "giant" in pc:
        he = _helium_fraction(body)
        h = _hydrogen_fraction(body)
        if he > h and (he > 0 or h > 0):
            out.append(Finding("he_exceeds_h",
                               f"Helium {he:.1f}% > Hydrogen {h:.1f}%",
                               W["he_exceeds_h"], family="helium_giant"))

    atmo_norm = _normalize_atmosphere(body.get("atmosphere"))
    for kw in _RARE_ATMOSPHERES:
        if kw in atmo_norm:
            out.append(Finding("rare_atmosphere",
                               f"{_RARE_ATMOSPHERE_LABEL[kw]} atmosphere",
                               W["rare_atmosphere"]))
            break

    # LANDABLE rare atmospheres — a structurally different (and rarer) find
    # than the bulk check above. See _LANDABLE_RARE_ATMOSPHERES for the
    # community census this is calibrated against.
    if body.get("landable"):
        for kw, cat, label in _LANDABLE_RARE_ATMOSPHERES:
            if kw in atmo_norm:
                out.append(Finding(cat, f"Landable {label} atmosphere",
                                   W[cat], family="landable_rare_atmosphere"))
                break

    temp = body.get("temperature")
    if temp is not None and temp >= _EXTREME_TEMP_K and "giant" not in pc:
        out.append(Finding("extreme_temperature", f"{temp:.0f} K surface",
                           W["extreme_temperature"]))

    pressure_pa = body.get("surface_pressure")
    if pressure_pa is not None:
        atm = pressure_pa * _ATM_PER_PASCAL
        if atm >= _EXTREME_PRESSURE_ATM and "giant" not in pc:
            out.append(Finding("extreme_pressure", f"{atm:,.0f} atm surface pressure",
                               W["extreme_pressure"]))

    if "water giant" in pc:
        cat = "water_giant_life" if "life" in pc else "water_giant"
        out.append(Finding(cat, body.get("planet_class") or "Water giant", W[cat]))

    if pc == "metal rich body" and body.get("terraform"):
        out.append(Finding("terraformable_metal_rich",
                           f"Metal rich body, {body.get('terraform')}",
                           W["terraformable_metal_rich"]))

    atmospheric_world = any(k in pc for k in _ATMOSPHERIC_WORLDS)
    if atmospheric_world and _is_moon(body):
        out.append(Finding("world_as_moon", f"{body.get('planet_class')} in a moon slot", W["world_as_moon"]))
    if atmospheric_world and true_rings:
        out.append(Finding("ringed_atmospheric_world", f"Ringed {body.get('planet_class')}",
                           W["ringed_atmospheric_world"]))

    g = _grav_g(body)
    if body.get("landable") and g is not None and g >= 3.0:
        out.append(Finding("high_g_landable", f"Landable at {g:.1f} g", W["high_g_landable"]))

    period = body.get("orbital_period")   # seconds
    if period is not None and 0 < period < _FAST_ORBIT_SECONDS:
        out.append(Finding("fast_orbit", f"Orbits in {period / 3600:.1f} h",
                           W["fast_orbit"]))

    # Brain Tree / Crystalline Shards / Bark Mound / Amphora Plant are
    # BIOLOGICAL genera (Fungal Life) you both scan and shoot with the SRV for
    # raw materials — read off genera_present (Genus_Localised from
    # SAASignalsFound/FSSBodySignals), not geological_signals. Mirrors
    # parser._HARVESTABLE_GENUS_HINTS / _G4_GENUS_HINTS; kept local so this
    # module stays a pure, dependency-free reader of parsed records.
    for genus in body.get("genera_present") or []:
        low = (genus or "").lower()
        if any(h in low for h in _HARVESTABLE_GENUS_HINTS):
            g4 = any(h in low for h in _G4_GENUS_HINTS)
            cat = "g4_organism" if g4 else "harvestable_organism"
            label = f"{genus} (Grade 4 material source)" if g4 else f"{genus} (raw material farm)"
            out.append(Finding(cat, label, W[cat]))

    return out


def detect_system(rec: dict) -> List[Finding]:
    """System-wide rare configurations (need more than one body to see)."""
    out: List[Finding] = []
    bodies = list((rec.get("bodies") or {}).values())

    elw = sum(1 for b in bodies if "earth" in _pc(b))
    if elw >= 2:
        out.append(Finding("multi_elw", f"{elw} Earth-like worlds in one system", W["multi_elw"]))

    ww = sum(1 for b in bodies if "water world" in _pc(b))
    if ww >= 2:
        out.append(Finding("multi_water_world", f"{ww} Water Worlds in one system", W["multi_water_world"]))

    aw = sum(1 for b in bodies if _pc(b) == "ammonia world")
    if aw >= 2:
        out.append(Finding("multi_ammonia_world", f"{aw} Ammonia Worlds in one system", W["multi_ammonia_world"]))

    # Multiple compact remnants — genuinely rare and a real sightseeing draw.
    # A black hole is 'H', a neutron star 'N'.
    #
    # (This replaces a 'shared_barycentre' detector that fired on any 3+ bodies
    # sharing a Null barycentre. That is just ordinary multi-star architecture —
    # of 51 such groups in a real save, 44 were stars orbiting >500 Ls apart. It
    # flagged "a system with three suns" as notable, which it is not. A close
    # orbit is notable because bodies are *near each other*; the barycentre count
    # alone says nothing about that, and the community "close orbit" thresholds
    # need the sightseeing catalogue to pin down, so it is left out rather than
    # guessed.)
    black_holes = sum(1 for b in bodies if b.get("star_type") == "H")
    neutron = sum(1 for b in bodies if b.get("star_type") == "N")
    if black_holes >= 2 or neutron >= 2:
        parts = []
        if black_holes >= 2:
            parts.append(f"{black_holes} black holes")
        if neutron >= 2:
            parts.append(f"{neutron} neutron stars")
        out.append(Finding("multi_compact", " + ".join(parts) + " in one system",
                           W["multi_compact"]))

    # A star-forming cluster caught mid-collapse. Note this deliberately does
    # NOT suppress the per-body herbig_aebe find: the protostar is a rare body
    # and the swarm around it is a rare configuration, and they're separate
    # facts (ringed_compact stacks with multi_compact for the same reason).
    tts = sum(1 for b in bodies if "TTS" in str(b.get("star_type") or "").upper())
    aebe = sum(1 for b in bodies
               if str(b.get("star_type") or "").upper().startswith("AEBE"))
    floor = _NURSERY_TTS_WITH_AEBE if aebe else _NURSERY_TTS_ALONE
    if tts >= floor:
        detail = f"{tts} T Tauri protostars"
        if aebe:
            detail += (f" around {'a' if aebe == 1 else str(aebe)} "
                       f"Herbig Ae/Be{'' if aebe == 1 else 's'}")
        out.append(Finding("stellar_nursery",
                           detail + " — a star-forming cluster", W["stellar_nursery"]))

    # A protostar locked to a gas giant: the two share a barycentre, which means
    # they orbit each other rather than the giant orbiting the star. A body still
    # falling together out of its cloud, partnered with a world.
    #
    # Rarer than the nursery it usually sits inside — 5 pairs across 2 systems in
    # a 3,546-system save (1 in 1,773), and four of those five are in Thailooe
    # YE-A g2 alone: an O-type primary with T Tauri paired to Sudarsky class V,
    # class V and class IV giants in turn. Fires per system, not per pair, but
    # names the count, because three pairs in one system is the sight.
    groups = {}
    for b in bodies:
        first = (b.get("parents") or [{}])[0]
        if isinstance(first, dict) and "Null" in first:
            groups.setdefault(first["Null"], []).append(b)
    pairs = []
    for members in groups.values():
        protos = [m for m in members if "TTS" in str(m.get("star_type") or "").upper()]
        giants = [m for m in members
                  if "giant" in str(m.get("planet_class") or "").lower()]
        if protos and giants:
            pairs.append(str(giants[0].get("planet_class") or "gas giant"))
    if pairs:
        what = pairs[0].replace("Sudarsky ", "")
        detail = (f"{len(pairs)} protostars each paired with a gas giant"
                  if len(pairs) > 1 else f"a protostar paired with a {what}")
        out.append(Finding("protostar_pair",
                           detail + " on a shared barycentre", W["protostar_pair"]))

    # Two ordinary planets sharing a barycentre is common by itself (Icy+Icy,
    # HMC+HMC — see W["world_pair"]) and not worth flagging alone. It's rare
    # only when one of the pair is an ELW / Water World / Ammonia World —
    # reuses the same _ATMOSPHERIC_WORLDS list as world_as_moon, since it's
    # the same "notable body in an unusual orbital slot" idea, just a
    # binary-planet slot instead of a moon slot.
    #
    # SAME immediate Null parent is NOT enough on its own — this file already
    # learned that lesson for stars (see the removed 'shared_barycentre'
    # detector below: 44 of 51 groups were stars >500 Ls apart, ordinary
    # bookkeeping, not a sight). Planets repeat the mistake identically: a
    # real save has a Null group of 5 planets (2x HMC, 2x Rocky Ice, 1x Water
    # World) spanning 47-285 Ls apart with FIVE DIFFERENT orbital periods —
    # each independently orbiting a common virtual point, not each other.
    # Two bodies actually orbiting EACH OTHER share the same orbital period
    # (that's what mutual orbit around a barycentre physically means) — the
    # same system also holds two genuine tight pairs this way, 0.17-0.28 Ls
    # apart with identical periods within each pair. Group on period, not
    # just barycentre id.
    #
    # The PARTNER matters too, not just the notable body. A gas giant partner
    # is always the dominant mass, which by Kepler's a*m balance ALWAYS pushes
    # the terrestrial world far out (confirmed in a real save: every
    # world+giant pairing measured 27.7-130.7 Ls apart, vs under 7 Ls for
    # every world+world pairing) — not a rarer version of this sight, a
    # structurally different, unremarkable one. An ordinary non-terraformable
    # HMC/Rocky/Metal Rich partner is the same story for a different reason:
    # it's just routine multi-planet architecture, no different from the
    # Icy+Icy/HMC+HMC pairs this detector already excludes. What DOES count
    # as a partner: another ELW/WW/AW (the ideal case — two habitable-quality
    # worlds locked together), or a TERRAFORMABLE High Metal Content / Metal
    # Rich / Rocky body — itself a near-habitable "candidate" world, so a
    # water world mutually orbiting one is still a real find, just a step
    # down from two atmospheric worlds together.
    for members in groups.values():
        planets = [m for m in members if m.get("planet_class") and not m.get("star_type")]
        if len(planets) < 2:
            continue
        by_period: dict = {}
        for p in planets:
            period = p.get("orbital_period")
            if period:
                by_period.setdefault(round(period, 1), []).append(p)
        for mutual in by_period.values():
            qualifying = [p for p in mutual
                         if any(k in _pc(p) for k in _ATMOSPHERIC_WORLDS)
                         or (p.get("terraform") and any(k in _pc(p) for k in _TERRAFORM_CANDIDATE_CLASSES))]
            if len(qualifying) < 2:
                continue
            notable = [p for p in qualifying if any(k in _pc(p) for k in _ATMOSPHERIC_WORLDS)]
            if notable:
                classes = " + ".join(p.get("planet_class") for p in qualifying)
                # Matching periods confirms a REAL mutual orbit, but says nothing
                # about how far apart the bodies actually are — a heavily
                # mass-imbalanced pair (a gas giant paired with a much lighter
                # world) sits almost at the barycentre on one side and swings
                # far out on the other, which is real physics (Kepler's a*m
                # balance) but doesn't read as "orbiting each other" visually
                # the way two comparable-mass worlds a couple of Ls apart do.
                # Report the actual separation so the two cases don't look
                # identical: Thailooe PG-Q c20-8's Ammonia World + Class III
                # giant are ~131 Ls apart despite sharing a period; Thailooe
                # FZ-T c18-9's two Water Worlds are ~1.4 Ls apart.
                smas = [p.get("semi_major") for p in qualifying if p.get("semi_major")]
                span = f" — {sum(smas) / LS:.2f} Ls apart" if len(smas) == len(qualifying) else ""
                out.append(Finding("world_pair", f"{classes} sharing a barycentre{span}",
                                   W["world_pair"]))

    # A green gas giant — the only find in this app that comes from the codex
    # rather than from body data, and for a long time the rarest thing here.
    # 65 have been reported to the community in the game's whole history — now
    # outranked only by landable_ammonia_rich (~10 known) and
    # landable_metallic_vapour (0 confirmed), both scored in detect_body.
    #
    # ABSENCE IS NOT EVIDENCE, for two documented reasons — and neither is the
    # one first guessed here (that unreported locations might not fire; they do):
    #   1. The codex fires only the FIRST time you see a green giant of a given
    #      class in a given REGION. A second Class II in the same region produces
    #      no alert and no journal event; it appears in-game only under that
    #      class's "Record Highest/Lowest in region" table.
    #   2. The water-based-life variant's green codex slot is bugged and never
    #      fires at all.
    # So this confirms, and never rules out.
    for e in (rec.get("codex") or []):
        label = _GREEN_GIANT_ENTRY_IDS.get(e.get("entry_id"))
        if label:
            out.append(Finding("green_gas_giant",
                               f"{label} confirmed here by your codex",
                               W["green_gas_giant"]))

    # A Notable Stellar Phenomenon in the Galactic Centre or Ryker's Hope is a
    # green-gas-giant tell: a K10-Type Anomaly spawns there when the system holds
    # one. Visible on the left panel at any distance, so it beats scanning every
    # giant — but only in those two regions, and it does not make green giants
    # any more common there.
    region = (rec.get("region") or "").strip().lower()
    if region in _K10_REGIONS:
        if any("phenomen" in str(s.get("signal_name") or "").lower()
               for s in (rec.get("signals") or [])):
            out.append(Finding(
                "ggg_phenomena_hint",
                "Notable Stellar Phenomena here, in a region where a K10-Type "
                "Anomaly means a green gas giant — scan the giants",
                W["ggg_phenomena_hint"]))

    # Bodies hugging their parent. Needs the parent join, so it lives here.
    #
    # The orbiting body's OWN radius counts too, not just the parent's — a
    # sizeable moon eats into the gap between the two surfaces the same way
    # the parent's bulk does. Star-orbiting-planet cases are unaffected in
    # practice (the star's radius dwarfs the planet's), but moon-orbiting-
    # planet cases with comparable body sizes can be genuinely surface-close
    # while still clearing 3 *parent* radii alone (Thailooe MA-B b57-0 B 3 a,
    # 2026-07-26: a rocky moon orbiting its HMC primary at 4.8h — from the
    # moon's surface the primary fills most of the sky).
    by_id_close = _bodies_by_id(rec)
    for b in bodies:
        sma = b.get("semi_major")
        if not sma or sma <= 0:
            continue
        name = b.get("name") or ""
        if " Ring" in name:            # ring pseudo-bodies are not close orbits
            continue
        parent = _direct_parent(by_id_close, b)
        radius = (parent or {}).get("radius")
        if not radius or radius <= 0:
            continue
        own_radius = b.get("radius") or 0
        denom = radius + own_radius
        ratio = sma / denom
        label = "combined radii" if own_radius > 0 else "parent radii"
        if ratio < _CLOSE_ORBIT_RADII:
            out.append(Finding(
                "close_orbit",
                f"{name or 'A body'} orbits {(parent.get('name') or 'its parent')} at "
                f"{ratio:.1f} {label} — close enough to fill the sky",
                W["close_orbit"]))

    # A world racing around a collapsed star. Needs the parent join, so it lives
    # here rather than in detect_body (which sees one body with no siblings).
    by_id = _bodies_by_id(rec)
    for b in bodies:
        period = b.get("orbital_period")
        if period is None or not 0 < abs(period) < _COMPACT_FAST_ORBIT_SECONDS:
            continue
        parent = _parent_star(by_id, b)
        if parent is None or not _is_compact(parent.get("star_type")):
            continue
        st = (parent.get("star_type") or "").upper()
        kind = ("neutron star" if st == "N"
                else "black hole" if st in ("H", "SUPERMASSIVEBLACKHOLE")
                else "white dwarf")
        detail = f"{b.get('name') or 'A body'} orbits a {kind} in {abs(period) / 3600:.1f} h"
        if b.get("landable"):
            detail += " — and it's landable"
        out.append(Finding("compact_fast_orbit", detail, W["compact_fast_orbit"]))

    # A moon that outsizes the planet it orbits — the hierarchy reads backwards.
    # Radius only (not mass): a moon's own composition can out-radius a denser,
    # more massive parent without that being the striking part of the sight.
    for b in bodies:
        if not _is_moon(b):
            continue
        own_radius = b.get("radius")
        if not own_radius or own_radius <= 0:
            continue
        parent = _direct_parent(by_id, b)
        parent_radius = (parent or {}).get("radius")
        if not parent_radius or parent_radius <= 0:
            continue
        if own_radius > parent_radius:
            out.append(Finding(
                "giant_moon",
                f"{b.get('name') or 'A moon'} is bigger than {(parent.get('name') or 'the planet')} it orbits "
                f"({own_radius / parent_radius:.1f}x the radius)",
                W["giant_moon"]))

    # A planet orbiting a collapsed star, any period — the general case
    # compact_fast_orbit's fast-orbit guard carves the rarer subset out of.
    # Deliberately allowed to stack with compact_fast_orbit on the same body
    # (see ringed_compact/multi_compact for the same "not double-counting"
    # reasoning) — a body can be both "orbits a dead star" and "orbits it
    # fast," and both are true facts worth surfacing.
    for b in bodies:
        pc = _pc(b)
        if not pc:
            continue
        parent = _parent_star(by_id, b)
        if parent is None or not _is_compact(parent.get("star_type")):
            continue
        st = (parent.get("star_type") or "").upper()
        kind = ("neutron star" if st == "N"
                else "black hole" if st in ("H", "SUPERMASSIVEBLACKHOLE")
                else "white dwarf")
        detail = f"{b.get('name') or 'A planet'} orbits a {kind}"
        if b.get("rings"):
            detail += " — with its own rings"
        out.append(Finding("compact_remnant_world", detail, W["compact_remnant_world"]))

    # An ELW/WW/AW/terraformable-candidate planet around a star that's
    # already rare on its own — the combination, not just the planet or the
    # star alone. Same "is this planet notable" test world_pair uses above.
    for b in bodies:
        pc = _pc(b)
        notable_world = any(k in pc for k in _ATMOSPHERIC_WORLDS) or (
            b.get("terraform") and any(k in pc for k in _TERRAFORM_CANDIDATE_CLASSES))
        if not notable_world:
            continue
        parent = _parent_star(by_id, b)
        if parent is None:
            continue
        label = _exotic_star_label(parent.get("star_type"))
        if not label:
            continue
        out.append(Finding(
            "exotic_star_notable_world",
            f"{b.get('name') or 'A world'} ({b.get('planet_class') or 'notable world'}) "
            f"orbits a {label} star",
            W["exotic_star_notable_world"]))

    # Multiple genuinely-ringed bodies (not asteroid belts) in one system —
    # reuses detect_body's own true-rings filter, applied per body here so
    # the count is system-wide rather than per-body. Threshold checked against
    # a real save (3,604 visited systems): 2+ hit 109 systems (~3%) — common
    # enough in metal-rich/HMC-heavy systems to not read as rare — while 4+
    # hits 43 (~1.2%), a bar closer to the other estimated categories here.
    ringed_count = sum(
        1 for b in bodies
        if any("belt" not in f"{r.get('class') or ''} {r.get('name') or ''}".lower()
               for r in (b.get("rings") or [])))
    if ringed_count >= 4:
        out.append(Finding(
            "multi_ring_system",
            f"{ringed_count} ringed bodies in one system",
            W["multi_ring_system"]))

    return out


def scan_record(rec: dict) -> List[Finding]:
    """All rare finds in a parsed system record (body + system level)."""
    out: List[Finding] = []
    for b in (rec.get("bodies") or {}).values():
        out.extend(detect_body(b))
    out.extend(detect_system(rec))
    return out


def notable_score(findings: Iterable[Finding]) -> int:
    return sum(f.weight for f in findings)


if __name__ == "__main__":
    # a body with a Wolf-Rayet star
    wr = {"star_type": "WC"}
    assert any(f.category == "wolf_rayet" for f in detect_body(wr)), detect_body(wr)
    # CJ carbon star scores higher than a plain carbon star
    assert detect_body({"star_type": "CJ"})[0].weight > detect_body({"star_type": "CN"})[0].weight
    # a ring/belt SAASignalsFound pseudo-body (no star_type, no planet_class,
    # name ends "... Ring") must never fire findings — it inherits its host
    # planet's orbital_period, which made it show a bogus fast_orbit
    ring_pseudo = {"name": "HIP 98182 A 3 A Ring", "star_type": None, "planet_class": None,
                   "orbital_period": 35280, "semi_major": 150101551.4}
    assert detect_body(ring_pseudo) == [], detect_body(ring_pseudo)
    # a REAL fast-orbiting body (has a planet_class) still fires normally
    real_fast = {"planet_class": "Rocky body", "orbital_period": 35280}
    assert any(f.category == "fast_orbit" for f in detect_body(real_fast))
    # a water world in a moon slot
    moon = {"planet_class": "Water world", "parents": [{"Planet": 3}, {"Star": 0}]}
    cats = [f.category for f in detect_body(moon)]
    assert "world_as_moon" in cats, cats
    # a plain DA white dwarf is NOT flagged (only Z/V variants)
    assert detect_body({"star_type": "DA"}) == []
    assert any(f.category == "rare_white_dwarf" for f in detect_body({"star_type": "DAZ"}))
    # ringed Earth-like — rare, but NOT landable (ELWs never are)
    rw = {"planet_class": "Earthlike body", "rings": [{"name": "A Ring", "class": "Rocky"}]}
    assert any(f.category == "ringed_atmospheric_world" for f in detect_body(rw))
    # ringed gas giant is common -> NOT flagged as ringed_atmospheric_world
    gg = {"planet_class": "Class I gas giant", "rings": [{"name": "A Ring", "class": "Icy"}]}
    assert not any(f.category == "ringed_atmospheric_world" for f in detect_body(gg))
    # a ringed gas giant with ammonia-based life is ALSO common -> the bare
    # substring "ammonia" must not match this; only "ammonia world" should.
    # Reported live: this fired as a false "rare" ringed_atmospheric_world find.
    life_gg = {"planet_class": "Gas giant with ammonia-based life",
              "rings": [{"name": "A Ring", "class": "Icy"}]}
    assert not any(f.category == "ringed_atmospheric_world" for f in detect_body(life_gg)), \
        detect_body(life_gg)
    # belt clusters are not "rings"
    belt = {"star_type": "M", "rings": [{"name": "A Belt", "class": "Belt Cluster"}]}
    assert not any(f.category == "ringed_star" for f in detect_body(belt)), detect_body(belt)
    # system with 2 ELW
    sysrec = {"bodies": {"1": {"planet_class": "Earthlike body"}, "2": {"planet_class": "Earthlike body"}}}
    assert any(f.category == "multi_elw" for f in detect_system(sysrec))
    # mirrored for Water World and Ammonia World
    sysrec_ww = {"bodies": {"1": {"planet_class": "Water world"}, "2": {"planet_class": "Water world"}}}
    assert any(f.category == "multi_water_world" for f in detect_system(sysrec_ww))
    sysrec_aw = {"bodies": {"1": {"planet_class": "Ammonia world"}, "2": {"planet_class": "Ammonia world"}}}
    assert any(f.category == "multi_ammonia_world" for f in detect_system(sysrec_aw))
    # a single Water World does NOT fire either multiple-world category
    single_ww = {"bodies": {"1": {"planet_class": "Water world"}}}
    assert not [f for f in detect_system(single_ww)
                if f.category in ("multi_water_world", "multi_ammonia_world")]

    # terraformable Metal Rich — genuinely rare, unlike terraformable HMC
    tf_metal_rich = {"planet_class": "Metal rich body", "terraform": "Terraformable"}
    assert any(f.category == "terraformable_metal_rich" for f in detect_body(tf_metal_rich))
    # an ordinary (non-terraformable) Metal Rich body does not fire
    plain_metal_rich = {"planet_class": "Metal rich body"}
    assert not any(f.category == "terraformable_metal_rich" for f in detect_body(plain_metal_rich))
    # terraformable HMC is common and must NOT fire this category — it's the
    # exact thing LOOKS_RARE_BUT_ISNT["terraformable_hmc"] already documents
    tf_hmc = {"planet_class": "High metal content body", "terraform": "Terraformable"}
    assert not any(f.category == "terraformable_metal_rich" for f in detect_body(tf_hmc))

    # a Water World + TERRAFORMABLE HMC pair sharing a barycentre — the exact
    # shape of a real find (Kyloopua XD-K d8-9): the HMC partner is a
    # near-habitable candidate world, not just any terrestrial, so this
    # still counts
    world_pair_rec = {"bodies": {
        "4": {"name": "X 4", "planet_class": "High metal content body", "terraform": "Terraformable",
              "parents": [{"Null": 1}, {"Star": 0}], "orbital_period": 5167814.79},
        "5": {"name": "X 5", "planet_class": "Water world",
              "parents": [{"Null": 1}, {"Star": 0}], "orbital_period": 5167814.79},
    }}
    wp = [f for f in detect_system(world_pair_rec) if f.category == "world_pair"]
    assert wp, detect_system(world_pair_rec)
    # the SAME shape but the HMC is NOT terraformable — the exact real shape
    # of Thailooe ZQ-L d8-12, which does NOT count: an ordinary HMC partner
    # is no different from the routine HMC+HMC pairs already excluded above
    plain_hmc_pair_rec = {"bodies": {
        "4": {"name": "X4 4", "planet_class": "High metal content body",
              "parents": [{"Null": 1}, {"Star": 0}], "orbital_period": 5167814.79},
        "5": {"name": "X4 5", "planet_class": "Water world",
              "parents": [{"Null": 1}, {"Star": 0}], "orbital_period": 5167814.79},
    }}
    assert not [f for f in detect_system(plain_hmc_pair_rec) if f.category == "world_pair"], \
        detect_system(plain_hmc_pair_rec)
    # an ordinary Icy+Icy pair (the common case — 195 of 484 real pairs) is
    # NOT flagged; only a pair including an ELW/WW/AW is notable
    icy_pair_rec = {"bodies": {
        "4": {"name": "Y 4", "planet_class": "Icy body",
              "parents": [{"Null": 1}, {"Star": 0}], "orbital_period": 100.0},
        "5": {"name": "Y 5", "planet_class": "Icy body",
              "parents": [{"Null": 1}, {"Star": 0}], "orbital_period": 100.0},
    }}
    assert not [f for f in detect_system(icy_pair_rec) if f.category == "world_pair"]
    # M7 Sector HS-S c4-32, the exact real-data false positive this fix
    # guards against: 5 bodies (incl. a Water World) nominally share one
    # Null barycentre but span 47-285 Ls apart with FIVE DIFFERENT orbital
    # periods — ordinary multi-planet folding, not bodies orbiting each
    # other. Must NOT fire, even though a naive "same Null id" grouping
    # would (and, before this fix, did).
    loose_fold_rec = {"bodies": {
        "1": {"name": "Z 1", "planet_class": "High metal content body",
              "parents": [{"Null": 2}, {"Star": 0}], "orbital_period": 3203870.77},
        "2": {"name": "Z 2", "planet_class": "High metal content body",
              "parents": [{"Null": 2}, {"Star": 0}], "orbital_period": 1238786.82},
        "3": {"name": "Z 3", "planet_class": "Rocky ice body",
              "parents": [{"Null": 2}, {"Star": 0}], "orbital_period": 18224551.68},
        "4": {"name": "Z 4", "planet_class": "Rocky ice body",
              "parents": [{"Null": 2}, {"Star": 0}], "orbital_period": 7063203.45},
        "5": {"name": "Z 5", "planet_class": "Water world",
              "parents": [{"Null": 2}, {"Star": 0}], "orbital_period": 10015762.45},
    }}
    assert not [f for f in detect_system(loose_fold_rec) if f.category == "world_pair"], \
        detect_system(loose_fold_rec)
    # a notable world genuinely mutually orbiting a gas giant (matching
    # periods, real physics) is STILL excluded — the giant's mass always
    # dominates, so the pairing is necessarily wide (~131 Ls in the real
    # example, Thailooe PG-Q c20-8) rather than the tight, striking
    # configuration this detector exists to find
    giant_partner_rec = {"bodies": {
        "1": {"name": "W 1", "planet_class": "Ammonia world",
              "parents": [{"Null": 1}, {"Star": 0}], "orbital_period": 500.0,
              "semi_major": 130.3 * LS},
        "2": {"name": "W 2", "planet_class": "Sudarsky class III gas giant",
              "parents": [{"Null": 1}, {"Star": 0}], "orbital_period": 500.0,
              "semi_major": 0.365 * LS},
    }}
    assert not [f for f in detect_system(giant_partner_rec) if f.category == "world_pair"], \
        detect_system(giant_partner_rec)
    # multiple compact remnants
    mc = {"bodies": {"1": {"star_type": "H"}, "2": {"star_type": "H"}, "3": {"star_type": "N"}}}
    assert any(f.category == "multi_compact" for f in detect_system(mc))
    # ordinary multi-star architecture is NOT flagged (no bare barycentre count)
    tri = {"bodies": {str(i): {"star_type": "M", "parents": [{"Null": 0}]} for i in range(3)}}
    assert detect_system(tri) == [], detect_system(tri)
    # a world racing a neutron star — the join must skip the Null barycentre
    cfo = {"bodies": {
        "0": {"star_type": "N"},
        "5": {"planet_class": "High metal content body", "landable": True,
              "orbital_period": 6 * 3600, "parents": [{"Null": 1}, {"Star": 0}]},
    }}
    f = [x for x in detect_system(cfo) if x.category == "compact_fast_orbit"]
    assert f and "landable" in f[0].detail, detect_system(cfo)
    # same orbit around an ordinary star is NOT a compact fast orbit
    ord_star = {"bodies": {
        "0": {"star_type": "G"},
        "5": {"orbital_period": 6 * 3600, "parents": [{"Star": 0}]},
    }}
    assert not [x for x in detect_system(ord_star) if x.category == "compact_fast_orbit"]
    # a fast MOON of a planet that orbits a neutron star is an ordinary fast
    # orbit — the search stops at the Planet and never reaches the star
    moon_of = {"bodies": {
        "0": {"star_type": "N"},
        "3": {"planet_class": "Icy body", "parents": [{"Star": 0}]},
        "4": {"orbital_period": 2 * 3600, "parents": [{"Planet": 3}, {"Star": 0}]},
    }}
    assert not [x for x in detect_system(moon_of) if x.category == "compact_fast_orbit"]
    # joining on `body_id` (always None) instead of the dict key finds nothing —
    # guard the exact mistake that made this detector report zero
    assert all(b.get("body_id") is None for b in cfo["bodies"].values())
    tot = notable_score(scan_record({"bodies": {"1": {"star_type": "CJ"}, "2": moon}}))

    # he_exceeds_h fires on the literal chemistry even without "helium" in the
    # PlanetClass string — the scenario the forum thread's misclassification
    # theory raises
    mystery_giant = {"planet_class": "Water giant",
                     "atmosphere_composition": [{"Name": "Helium", "Percent": 0.2},
                                                 {"Name": "Hydrogen", "Percent": 0.1}]}
    cats = [f.category for f in detect_body(mystery_giant)]
    assert "he_exceeds_h" in cats, cats
    # and it correctly does NOT fire when hydrogen wins, even on a real giant
    ordinary_giant = {"planet_class": "Class I gas giant",
                      "atmosphere_composition": [{"Name": "Helium", "Percent": 26.0},
                                                  {"Name": "Hydrogen", "Percent": 74.0}]}
    assert "he_exceeds_h" not in [f.category for f in detect_body(ordinary_giant)]
    # a correctly-named HGG confirms via BOTH the name check and the chemistry
    # check — expected overlap, not double-counting the same fact twice
    named_hgg = {"planet_class": "Helium gas giant",
                "atmosphere_composition": [{"Name": "Helium", "Percent": 60.0},
                                            {"Name": "Hydrogen", "Percent": 40.0}]}
    hgg_cats = [f.category for f in detect_body(named_hgg)]
    assert "helium_gas_giant" in hgg_cats and "he_exceeds_h" in hgg_cats, hgg_cats

    # rare atmosphere type — reads the real field ("atmosphere"), matches the
    # descriptive journal string ("hot thick silicate vapour atmosphere")
    silicate_world = {"planet_class": "Icy body", "atmosphere": "hot thick silicate vapour atmosphere"}
    assert any(f.category == "rare_atmosphere" for f in detect_body(silicate_world))
    # ...and the CamelCase AtmosphereType fallback the parser also emits
    # when the descriptive Atmosphere field came back empty
    metallic_world = {"planet_class": "Icy body", "atmosphere": "MetallicVapour"}
    assert any(f.category == "rare_atmosphere" for f in detect_body(metallic_world))
    # Ammonia+oxygen is NOT flagged, even though it looked rare unconditionally
    # (6/5,890 planets) — it's the majority atmosphere among Ammonia Worlds
    # specifically and never appears on anything else, so flagging it is just
    # redundant with "found an Ammonia World", already tracked separately
    ammonia_oxygen_world = {"planet_class": "Ammonia world", "atmosphere": "AmmoniaOxygen"}
    assert not any(f.category == "rare_atmosphere" for f in detect_body(ammonia_oxygen_world))
    # neon/argon/sulphur dioxide were the ORIGINAL guess at "rare" and turned
    # out to be 6-8% of planets in a real save — more common than water or
    # ammonia. They must NOT be flagged.
    neon_world = {"planet_class": "Icy body", "atmosphere": "thin neon rich atmosphere"}
    assert not any(f.category == "rare_atmosphere" for f in detect_body(neon_world))
    argon_world = {"planet_class": "Icy body", "atmosphere": "thick argon rich atmosphere"}
    assert not any(f.category == "rare_atmosphere" for f in detect_body(argon_world))
    so2_world = {"planet_class": "Icy body", "atmosphere": "hot thick sulfur dioxide atmosphere"}
    assert not any(f.category == "rare_atmosphere" for f in detect_body(so2_world))
    # ordinary common atmosphere types are NOT flagged
    co2_world = {"planet_class": "Icy body", "atmosphere": "carbon dioxide atmosphere"}
    assert not any(f.category == "rare_atmosphere" for f in detect_body(co2_world))

    # LANDABLE rare atmospheres — a structurally different find from the bulk
    # check above. Gated on the journal's own `landable` flag, not on "thin"
    # vs "thick" text (thin usually means landable, but the flag is ground truth).
    landable_ammonia_rich = {"planet_class": "Rocky body", "landable": True,
                             "atmosphere": "thin ammonia rich atmosphere"}
    cats = [f.category for f in detect_body(landable_ammonia_rich)]
    assert "landable_ammonia_rich" in cats, cats
    # the SAME atmosphere, NOT landable, does not fire the landable category —
    # it's common enough (55 in a real save) to be noise there
    thick_ammonia_rich = {"planet_class": "Rocky body", "landable": False,
                          "atmosphere": "thin ammonia rich atmosphere"}
    assert "landable_ammonia_rich" not in [f.category for f in detect_body(thick_ammonia_rich)]
    # never-confirmed-landable Metallic Vapour — the rarest thing this app can
    # flag, if it ever fires at all
    landable_metallic = {"planet_class": "Metal rich body", "landable": True,
                         "atmosphere": "hot thin metallic vapour atmosphere"}
    assert "landable_metallic_vapour" in [f.category for f in detect_body(landable_metallic)]
    # never-confirmed-landable Ammonia and Oxygen — thin/pressure-eligible but
    # still zero known, confirmed by both the source spreadsheet and a live
    # commander Spansh sweep. Must resolve to its OWN category, not the bare
    # "oxygen" substring it contains ("ammoniaoxygen" checked first)
    landable_ammonia_oxygen = {"planet_class": "Ammonia world", "landable": True,
                               "atmosphere": "thin ammonia and oxygen atmosphere"}
    cats = [f.category for f in detect_body(landable_ammonia_oxygen)]
    assert "landable_ammonia_oxygen" in cats and "landable_oxygen" not in cats, cats
    # landable water and water-rich both resolve to the same category —
    # "waterrich" must be checked before the bare "water" it contains
    landable_water_rich = {"planet_class": "Rocky ice body", "landable": True,
                           "atmosphere": "thin water rich atmosphere"}
    assert "landable_water" in [f.category for f in detect_body(landable_water_rich)]
    landable_oxygen = {"planet_class": "Icy body", "landable": True,
                       "atmosphere": "thin oxygen atmosphere"}
    assert "landable_oxygen" in [f.category for f in detect_body(landable_oxygen)]
    # ordinary landable atmospheres (neon, argon, CO2 etc.) are NOT flagged
    landable_neon = {"planet_class": "Icy body", "landable": True,
                     "atmosphere": "thin neon atmosphere"}
    assert not [f.category for f in detect_body(landable_neon) if f.category.startswith("landable_")]

    # extreme surface pressure — the "should've been a gas giant" signal.
    # Field is "surface_pressure" in Pascals (journal's SurfacePressure).
    crushed = {"planet_class": "Icy body", "surface_pressure": 2_000_000 * 101_325}
    assert any(f.category == "extreme_pressure" for f in detect_body(crushed))
    # an ordinary gas giant is exempt (its own high pressure is expected, not notable)
    gg_pressure = {"planet_class": "Class I gas giant", "surface_pressure": 2_000_000 * 101_325}
    assert not any(f.category == "extreme_pressure" for f in detect_body(gg_pressure))

    # extreme temperature on a terrestrial body. Field is "temperature" in K
    # (journal's SurfaceTemperature) — NOT "surface_temperature", which
    # doesn't exist anywhere in the parser's body record.
    scorched = {"planet_class": "Rocky body", "temperature": 2500.0}
    assert any(f.category == "extreme_temperature" for f in detect_body(scorched))
    # a body just under the recalibrated 2000K floor is NOT flagged
    warm = {"planet_class": "Rocky body", "temperature": 1500.0}
    assert not any(f.category == "extreme_temperature" for f in detect_body(warm))

    # carbon_star and cj_carbon_star share a family tag for UI grouping but
    # remain mutually exclusive categories (no double score on one star)
    cj_findings = detect_body({"star_type": "CJ"})
    assert len(cj_findings) == 1 and cj_findings[0].family == "carbon_star", cj_findings

    print(f"[rarity_detectors] self-test OK — {len(W)} detectors; sample CJ+moon score = {tot}")
