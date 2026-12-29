"""Notable-body feature tags for a system, derived without any network call.

Two sources feed the same canonical tag set so Spiral Sweep and Routes can show
identical badges:

  * ``features_from_spansh_bodies`` — reads the ``bodies`` array Spansh already
    returns (sphere search for the sweep, route export for routes). Fields:
    ``type`` (Star/Planet), ``subtype``, ``terraforming_state``, ``landmarks``.
  * ``features_from_journal`` — reads the local journal roll-up (visited systems),
    which is authoritative for anything you've personally scanned.

Callers union the two. Tags (canonical order in ``FEATURE_ORDER``):
  bio · geo · g4 · harvest · elw · water · ammonia · terraform ·
  neutron · blackhole · whitedwarf · thargoid · guardian · phenomena
"""

import bio_conditions
import signals

FEATURE_ORDER = ["bio", "geo", "g4", "harvest", "elw", "water", "ammonia", "terraform",
                 "neutron", "blackhole", "whitedwarf",
                 "thargoid", "guardian", "phenomena", "mining"]

# A body needs at least this many DSS-probed mining locations before the
# system earns the rollup chip — every landable body has *some*, so an
# unfiltered >0 threshold would tag nearly every system and the chip would
# stop meaning anything. Your logged bodies run 15-21 on the ones actually
# worth working; this is a first cut, not a tuned cutoff.
_MINING_LOCATION_NOTABLE = 15

# Reactive Fungal Life genera — scanned like any exobiology AND shoot-harvested
# with the SRV for raw materials. Brain Tree / Crystalline Shards additionally
# guarantee a Grade 4 material (raw materials cap at Grade 4 — G5 only exists
# for encoded/manufactured materials, e.g. Guardian data or High Grade
# Emissions); Bark Mound / Amphora Plant don't (their yield follows the
# body's composition like any other raw harvest) — hence two tags, not one.
# Mirrors rarity_detectors._G4_GENUS_HINTS / _HARVESTABLE_GENUS_HINTS.
_G4_GENUS_HINTS = ("brain tree", "crystalline shard")
_HARVESTABLE_GENUS_HINTS = ("brain tree", "crystalline shard", "bark mound", "amphora plant")


# Spansh's per-body ``landmarks`` array is NOT an exobiology list — it is
# Canonn's whole surface-POI catalogue, keyed by ``type``:
#
#   Bacterium · Tussock · Stratum …   exobiology genera        → bio
#   Fumarole · Gas Vent · Geyser …    geological vents         → geo
#   Guardian · Guardian Structure     Guardian sites           → guardian
#   Thargoid Barnacle · …             Thargoid sites           → thargoid
#   Lagrange Cloud · Metallic Crystals  codex anomalies        → phenomena
#   Surface Station · Tourist Beacon · Wrecked Ship · Planets   (no tag)
#
# Tagging a body "bio" for *any* landmark put a BIO chip on systems whose only
# landmark was a fumarole or a surface station, so classify by type. Unknown
# types get no tag at all: a missing chip is a small loss, a wrong one sends
# you 6 LY for biology that was never there.

def _landmark_forms(t: str) -> set[str]:
    """Lowercased type name, with and without a trailing 's' — Spansh writes
    both 'Crystalline Shard' and 'Crystalline Shards' for the same landmark.
    Keeping both forms avoids mangling genera that legitimately end in 's'
    (Clypeus, Osseus, Tubus)."""
    low = (t or "").strip().lower()
    return {low, low[:-1]} if low.endswith("s") else {low, low + "s"}


def _names(*types: str) -> set[str]:
    return {form for t in types for form in _landmark_forms(t)}


# Every scannable genus, plus the organic structures Canonn names differently
# from bio_conditions' genus keys ("Amphora" there, "Amphora Plant" here).
_BIO_LANDMARKS = _names(*bio_conditions.GENUS) | _names(
    "Amphora Plant", "Mollusc", "Peduncle", "Tuber", "Bark Mound",
    "Brain Tree", "Crystalline Shard", "Sinuous Tuber", "Anemone",
)
# Note "Fumerola" (the genus, bio) vs "Fumarole" (the vent, geo) — one letter apart.
_GEO_LANDMARKS = _names(
    "Fumarole", "Ice Fumarole", "Gas Vent", "Geyser", "Ice Geyser", "Lava Spout",
)
# Codex anomalies and notable stellar phenomena — neither a countable geological
# signal nor biology, so they ride the same tag as journal-side phenomena.
_PHENOMENA_LANDMARKS = _names(
    "Lagrange Cloud", "Metallic Crystal", "Crystalline Cluster",
    "Silicate Crystal", "Storm Cloud",
)


def _landmark_tags(landmarks: list | None) -> set[str]:
    tags: set[str] = set()
    for lm in landmarks or []:
        if not isinstance(lm, dict):
            continue
        low = (lm.get("type") or "").strip().lower()
        if low in _BIO_LANDMARKS:
            tags.add("bio")
            # Same split as the journal path: G4-guaranteeing genera vs the
            # merely shoot-harvestable ones.
            if any(h in low for h in _G4_GENUS_HINTS):
                tags.add("g4")
            if any(h in low for h in _HARVESTABLE_GENUS_HINTS if h not in _G4_GENUS_HINTS):
                tags.add("harvest")
        elif low in _GEO_LANDMARKS:
            tags.add("geo")
        elif low in _PHENOMENA_LANDMARKS:
            tags.add("phenomena")
        elif "thargoid" in low or "barnacle" in low:
            tags.add("thargoid")
        elif "guardian" in low:
            tags.add("guardian")
    return tags


def _star_tag(subtype: str) -> str | None:
    if "Black Hole" in subtype:
        return "blackhole"
    if "Neutron Star" in subtype:
        return "neutron"
    if "White Dwarf" in subtype:
        return "whitedwarf"
    return None


def features_from_spansh_bodies(bodies: list[dict] | None) -> set[str]:
    feats: set[str] = set()
    for b in bodies or []:
        if not isinstance(b, dict):
            continue
        feats |= _landmark_tags(b.get("landmarks"))
        btype = b.get("type")
        sub = b.get("subtype") or ""
        if btype == "Planet":
            if sub == "Earth-like world":
                feats.add("elw")
            elif sub == "Water world":
                feats.add("water")
            elif sub == "Ammonia world":
                feats.add("ammonia")
            # "Terraformable" = an untouched candidate (the valuable one).
            # Earth-like and Ammonia World are never real terraforming
            # candidates — a TerraformState on either is a data artifact, not
            # a find — so they don't contribute this tag even when the flag
            # is technically set.
            if b.get("terraforming_state") == "Terraformable" and sub not in ("Earth-like world", "Ammonia world"):
                feats.add("terraform")
        elif btype == "Star":
            tag = _star_tag(sub)
            if tag:
                feats.add(tag)
    return feats


def features_from_journal(rec: dict | None) -> set[str]:
    feats: set[str] = set()
    if not rec:
        return feats
    if rec.get("bio_total", 0) > 0:
        feats.add("bio")
    if rec.get("earthlike_count", 0) > 0:
        feats.add("elw")
    if rec.get("ammonia_count", 0) > 0:
        feats.add("ammonia")
    for pc in rec.get("rare_planets", []) or []:
        if pc in ("Water world", "Water giant"):
            feats.add("water")
    for b in rec.get("scanned_bodies", []) or []:
        # Same exclusion as features_from_spansh_bodies: Earth-like and
        # Ammonia World are never real terraforming candidates.
        pc = (b.get("planet_class") or "")
        if b.get("terraform") == "Terraformable" and pc not in ("Earthlike body", "Ammonia world"):
            feats.add("terraform")
    for b in (rec.get("bodies") or {}).values():
        if b.get("geological_count", 0) > 0:
            feats.add("geo")
        if b.get("mining_location_count", 0) >= _MINING_LOCATION_NOTABLE:
            feats.add("mining")
        # Brain Tree / Crystalline Shards / Bark Mound / Amphora Plant are
        # BIOLOGICAL genera (Fungal Life), not geological signals — read off
        # genera_present, not geological_signals.
        genera_low = [(g or "").lower() for g in (b.get("genera_present") or [])]
        if any(h in g for g in genera_low for h in _G4_GENUS_HINTS):
            feats.add("g4")
        if any(h in g for g in genera_low for h in _HARVESTABLE_GENUS_HINTS
               if h not in _G4_GENUS_HINTS):
            feats.add("harvest")
    for st in rec.get("star_types", []) or []:
        if st == "N":
            feats.add("neutron")
        elif st.startswith("H"):
            feats.add("blackhole")
        elif st.startswith("D"):  # DA/DB/DC/DCV… white dwarfs
            feats.add("whitedwarf")
    # Non-human / phenomena presence recorded in the journal (Thargoid/Guardian
    # surface signals, non-human USS, notable stellar phenomena).
    notables = signals.system_notables(rec)
    if notables["thargoid"]:
        feats.add("thargoid")
    if notables["guardian"]:
        feats.add("guardian")
    if notables["phenomena"]:
        feats.add("phenomena")
    return feats


def ordered(feats: set[str]) -> list[str]:
    """Canonical, stable ordering for rendering."""
    return [f for f in FEATURE_ORDER if f in feats]
