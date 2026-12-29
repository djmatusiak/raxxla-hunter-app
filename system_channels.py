"""system_channels.py — three INDEPENDENT scoring channels for a system.

The whole design intent (do not collapse these into one blended number):

  * EXPLORATION — routine but real worth: ELW/WW/AW/terraformable credit value,
    biology value, first-discovery bonuses. "Is this a good payday?"
  * NOTABLE     — community-documented rare finds (rarity_detectors): a CJ star,
    a water world in a moon slot, a ringed Earth-like. "Is this weird/collectible?"
  * ANOMALY     — the Raxxla-relevant channel: hand-placed (non-procedural) names
    deep in proc-gen space, Notable Stellar Phenomena, non-human presence. "Is
    this a breadcrumb?"

A system can be VALUABLE without being NOTABLE, and NOTABLE without being
ANOMALOUS. Keeping the channels apart is how the app stays honest that Raxxla
may not exist — it never lets a fat payday masquerade as a lead. Wraps
rarity_detectors (the notable channel) and reuses bio_values / naming / signals.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

import bio_values
import orbits
import rarity_detectors

try:
    import naming
except Exception:      # pragma: no cover - naming pulls optional pgnames
    naming = None
try:
    import signals
except Exception:      # pragma: no cover
    signals = None

# coarse first-discovered+mapped body value for the exploration channel (Cr).
# Mirrors the frontend estimate; real values come from EDSM/Spansh elsewhere.
_BODY_EXPLO = {
    "earthlike body": 1_800_000, "earth-like world": 1_800_000,
    "ammonia world": 1_400_000, "water giant": 700_000,
    "water world": 360_000,     # terraformable handled below
    "class ii gas giant": 1_900_000, "sudarsky class ii gas giant": 1_900_000,
    "metal rich body": 500_000,
}
_TERRA_EXPLO = {"water world": 1_700_000, "high metal content world": 1_300_000,
                "high metal content body": 1_300_000, "rocky body": 280_000}

# anomaly weights
_A = {"hand_placed": 10, "phenomena": 8,
      "nonhuman": 12, "listening_post": 6,
      # A body whose orbit carries it outside everything else in its
      # system, and back. Weighted below a hand-placed name (the strongest
      # signal we have) because it is suggestive, not evidence — see
      # orbits.py for why companion stars are excluded.
      "wanderer": 9, "eccentric_orbit": 6,
      # $FIXED_EVENT_PROBE; — an unexplained precursor object, rare by
      # construction (3 hits across a save with hundreds of thousands of
      # signals). Kept as its own category rather than folded into
      # "nonhuman" — its origin isn't confirmed Thargoid/Guardian, and
      # blending confirmed non-human presence with an unexplained find
      # would be exactly the kind of dishonest score-inflation this whole
      # module exists to prevent.
      "ancient_probe": 10,
      # $USS_Type_Ceremonial; — rare enough (1 in a save with hundreds of
      # thousands of signals) to be worth a second look rather than filed
      # with Convoy/Salvage/WeaponsFire as background noise.
      "ceremonial": 8}


@dataclass
class ChannelReport:
    system_name: str
    exploration_value: int = 0
    exploration_notes: List[str] = field(default_factory=list)
    notable_score: int = 0
    notable_findings: List[dict] = field(default_factory=list)   # {category, detail, weight}
    anomaly_score: int = 0
    anomaly_flags: List[str] = field(default_factory=list)
    anomaly_findings: List[dict] = field(default_factory=list)   # {category, detail}

    def to_dict(self) -> dict:
        return {
            "system": self.system_name,
            "exploration": {"value": self.exploration_value, "notes": self.exploration_notes},
            "notable": {"score": self.notable_score, "findings": self.notable_findings},
            "anomaly": {"score": self.anomaly_score, "flags": self.anomaly_flags,
                        "findings": self.anomaly_findings},
        }

    def finds(self) -> List[dict]:
        """Boxel-viewer / sweep 'finds' shape — notable + anomaly, never the
        exploration value (that is a payday, not a find)."""
        out = [{"cat": f["category"], "detail": f["detail"]} for f in self.notable_findings]
        out += [{"cat": "ANOMALY", "detail": a} for a in self.anomaly_flags]
        return out


def _bio_value(rec: dict) -> int:
    total = 0
    for b in (rec.get("bodies") or {}).values():
        organic = b.get("organic") or {}
        for g in set(list(organic.keys()) + (b.get("genera_present") or [])):
            spp = (organic.get(g) or {}).get("species") or []
            total += (max(bio_values.species_value(sp) for sp in spp)
                      if spp else bio_values.species_value(g))
    return total


def _exploration(rec: dict) -> tuple[int, List[str]]:
    value = _bio_value(rec)
    notes: List[str] = []
    elw = ww = aw = terra = 0
    for b in (rec.get("bodies") or {}).values():
        pc = (b.get("planet_class") or "").lower()
        if not pc:
            continue
        is_terra = bool(b.get("terraform")) and not str(b.get("terraform")).lower().startswith("not")
        base = _BODY_EXPLO.get(pc, 0)
        if is_terra and pc in _TERRA_EXPLO:
            base = max(base, _TERRA_EXPLO[pc])
            terra += 1
        value += base
        if "earth" in pc:
            elw += 1
        elif "water world" in pc:
            ww += 1
        elif "ammonia" in pc:
            aw += 1
    for n, label in ((elw, "ELW"), (ww, "WW"), (aw, "AW"), (terra, "terraformable")):
        if n:
            notes.append(f"{n} {label}")
    bio_bodies = sum(1 for b in (rec.get("bodies") or {}).values()
                     if b.get("biological_count") or b.get("organic"))
    if bio_bodies:
        notes.append(f"{bio_bodies} bio bodies")
    return value, notes


def _anomaly(name: str, rec: dict) -> tuple[int, List[str], List[dict]]:
    score = 0
    flags: List[str] = []
    findings: List[dict] = []

    def add(category: str, weight_key: str, detail: str) -> None:
        nonlocal score
        score += _A[weight_key]
        flags.append(detail)
        findings.append({"category": category, "detail": detail})

    # A hand-placed (non-procedural, non-catalogue) name — the core Raxxla
    # signal: Frontier hand-wrote this name instead of letting the stellar
    # forge generate one, either for real-world accuracy or for lore. Used to
    # split into hand_placed/hand_placed_deep by distance from Sol, but that
    # distinction stopped earning its keep once every view already sorts by
    # distance from wherever the commander actually is — one category now.
    if naming is not None:
        try:
            kind = naming.classify(name)
        except Exception:
            kind = None
        if kind == "curated":
            add("hand_placed", "hand_placed", "Hand-placed (non-procedural) name")

    if signals is not None:
        try:
            notab = signals.system_notables(rec)
        except Exception:
            notab = {}
        if notab.get("phenomena"):
            add("phenomena", "phenomena", "Notable Stellar Phenomena present")
        if notab.get("thargoid") or notab.get("guardian"):
            kinds = [k for k in ("thargoid", "guardian") if notab.get(k)]
            add("nonhuman", "nonhuman", "Non-human presence: " + ", ".join(kinds))
        if notab.get("ceremonial"):
            add("ceremonial", "ceremonial", "Ceremonial comms USS investigated")

    # Orbits that leave the neighbourhood and come back — "a place that's not
    # a place". Rare by construction: 11 bodies across a 3,468-system save.
    try:
        odd = orbits.odd_orbits(rec)
    except Exception:
        odd = []
    for o in odd:
        cat = "wanderer" if o.kind == "wanderer" else "eccentric_orbit"
        add(cat, cat, o.detail)

    # Listening posts: a landed visit (surface_pois) or a supercruise drop-in
    # that never led to a Touchdown (visited_landmarks) both count — a
    # Listening Post's "$ListeningPost:…" scene id has no classify_surface_poi
    # rule, so the drop-in path is often the only trace of the visit at all.
    has_listening_post = (
        any((p.get("kind") or "").lower() == "listening_post" for p in (rec.get("surface_pois") or []))
        or any(lm.get("category") == "listening_post" for lm in (rec.get("visited_landmarks") or []))
    )
    if has_listening_post:
        add("listening_post", "listening_post", "Listening post")

    if any(lm.get("category") == "ancient_probe" for lm in (rec.get("visited_landmarks") or [])):
        add("ancient_probe", "ancient_probe", "Ancient probe encountered")

    return score, flags, findings


def scan(name: str, rec: dict) -> ChannelReport:
    """Score one parsed system across all three independent channels."""
    rep = ChannelReport(system_name=name)
    rep.exploration_value, rep.exploration_notes = _exploration(rec)
    findings = rarity_detectors.scan_record(rec)
    rep.notable_findings = [{"category": f.category, "detail": f.detail, "weight": f.weight}
                            for f in findings]
    rep.notable_score = rarity_detectors.notable_score(findings)
    rep.anomaly_score, rep.anomaly_flags, rep.anomaly_findings = _anomaly(name, rec)
    return rep


def finds_for(rec: dict, name: str = "") -> List[dict]:
    """Convenience for callers that only want the notable+anomaly 'finds' list
    (boxel survey, sweep rows)."""
    return scan(name, rec).finds()


if __name__ == "__main__":
    rec = {
        "dist_from_sol": 4200.0,
        "bodies": {
            "1": {"star_type": "CJ"},
            "2": {"planet_class": "Water world", "parents": [{"Planet": 1}, {"Star": 0}]},
            "3": {"planet_class": "Earthlike body", "organic": {}, "terraform": None},
            "4": {"planet_class": "Earthlike body"},
            "5": {"planet_class": "Ammonia world"},
        },
    }
    rep = scan("Hand Placed Test", rec)
    d = rep.to_dict()
    # exploration: 2 ELW + 1 AW valued; notable: CJ + water-world-moon + multi-ELW;
    # anomaly: curated deep name. All three independent and non-zero.
    assert d["exploration"]["value"] > 0 and "2 ELW" in d["exploration"]["notes"], d["exploration"]
    ncats = {f["category"] for f in d["notable"]["findings"]}
    assert {"cj_carbon_star", "world_as_moon", "multi_elw"} <= ncats, ncats
    assert d["anomaly"]["score"] >= _A["hand_placed"], d["anomaly"]
    # a plain procedural system with a rocky body: valuable? no. notable? no. anomalous? no.
    plain = scan("Byeia Eurk AA-A h0", {"dist_from_sol": 500, "bodies": {"1": {"planet_class": "Icy body"}}})
    assert plain.notable_score == 0 and plain.anomaly_score == 0, plain
    print("[system_channels] self-test OK — exploration",
          f"{d['exploration']['value']:,} Cr · notable {d['notable']['score']} · anomaly {d['anomaly']['score']}",
          "· channels stay separate")
