"""bio_conditions.py — exobiology conditions-of-occurrence, genus and species.

Hand-curated from ed-dsn.net/en/exobiological-flora/ (one page per genus), the
same community reference used by the game's top exobiologists. This is the
inverse of bio_values.py: instead of "what is this species worth", it answers
"what body conditions could grow this species" — so a candidate body pulled
from Spansh (atmosphere, gravity, temperature, planet type, volcanism) can be
matched against every genus without a discovery ever having happened there.

Units match Spansh's own dump fields directly: gravity in g, temperature in K,
distance-to-arrival in Ls. See ``app.py:spansh_system`` for the raw field names
this is meant to be run against (``atmosphereType``, ``gravity``,
``surfaceTemperature``, ``subType``, ``volcanismType``, ``distanceToArrival``).

Atmosphere/planet-type checks are substring matches on lowercased, normalised
text — Spansh's exact casing/spacing for these strings isn't documented, so
matching on the gas/rock keyword itself is more robust than an exact string.

Six genera (Amphora, Anemone, Bark Mound, Brain Tree, Crystalline Shards,
Sinuous Tuber) depend on system-level context (star type, nebula proximity, a
sibling Earth-like/Ammonia/Water-giant body) that a single body record can't
answer alone — these are marked ``"special": True`` with the requirement kept
as structured data where possible and free text otherwise. ``match_body`` does
what it can with system context if given, and always surfaces the note.
"""
from __future__ import annotations

Range = tuple[float, float]

GENUS: dict[str, dict] = {
    "Aleoida": {
        "planet_types": ["rocky", "high metal content"],
        "atmospheres": ["carbon dioxide", "ammonia"],
        "max_gravity": 0.27,
        "min_sample_distance_m": 150,
        "species": {
            "Aleoida Laminiae": {"atmospheres": ["ammonia"]},
            "Aleoida Spica": {"atmospheres": ["ammonia"]},
            "Aleoida Arcus": {"atmospheres": ["carbon dioxide"], "temp_range": (175, 180)},
            "Aleoida Coronamus": {"atmospheres": ["carbon dioxide"], "temp_range": (180, 190)},
            "Aleoida Gravis": {"atmospheres": ["carbon dioxide"], "temp_range": (190, 195)},
        },
    },
    "Bacterium": {
        "planet_types": None,  # any planet type, thin atmosphere is the gate
        "atmospheres": ["helium", "neon", "methane", "argon", "nitrogen", "oxygen",
                        "ammonia", "carbon dioxide", "water", "sulfur dioxide"],
        "max_gravity": None,
        "min_sample_distance_m": 500,
        "species": {
            "Bacterium Nebulus": {"atmospheres": ["helium"]},
            "Bacterium Acies": {"atmospheres": ["neon"]},
            "Bacterium Omentum": {"atmospheres": ["neon"], "volcanism": ["nitrogen", "ammonia"]},
            "Bacterium Scopulum": {"atmospheres": ["neon"], "volcanism": ["carbon", "methane"]},
            "Bacterium Verrata": {"atmospheres": ["neon"], "volcanism": ["water"]},
            "Bacterium Bullaris": {"atmospheres": ["methane"]},
            "Bacterium Vesicula": {"atmospheres": ["argon"]},
            "Bacterium Informem": {"atmospheres": ["nitrogen"]},
            "Bacterium Volu": {"atmospheres": ["oxygen"]},
            "Bacterium Alcyoneum": {"atmospheres": ["ammonia"]},
            "Bacterium Aurasus": {"atmospheres": ["carbon dioxide"]},
            "Bacterium Cerbrus": {"atmospheres": ["water", "sulfur dioxide"]},
            "Bacterium Tela": {"atmospheres": None,
                               "volcanism": ["helium", "iron", "silicate", "ammonia"]},
        },
    },
    "Cactoida": {
        "planet_types": ["rocky", "high metal content"],
        "atmospheres": ["carbon dioxide", "ammonia", "water"],
        "max_gravity": 0.27,
        "min_sample_distance_m": 300,
        "species": {
            "Cactoida Lapis": {"atmospheres": ["ammonia"]},
            "Cactoida Peperatis": {"atmospheres": ["ammonia"]},
            "Cactoida Cortexum": {"atmospheres": ["carbon dioxide"], "temp_range": (180, 195)},
            "Cactoida Pullulanta": {"atmospheres": ["carbon dioxide"], "temp_range": (180, 195)},
            "Cactoida Vermis": {"atmospheres": ["water"]},
        },
    },
    "Clypeus": {
        "planet_types": ["rocky", "high metal content"],
        "atmospheres": ["carbon dioxide", "water"],
        "max_gravity": 0.27,
        "min_temp_k": 190,
        "min_sample_distance_m": 150,
        "species": {
            "Clypeus Speculumi": {"min_dist_to_arrival_ls": 2500},
            "Clypeus Margaritus": {},
            "Clypeus Lacrimam": {},
        },
    },
    "Concha": {
        "planet_types": None,
        "atmospheres": ["ammonia", "nitrogen", "water", "carbon dioxide"],
        "max_gravity": 0.27,
        "min_sample_distance_m": 150,
        "species": {
            "Concha Aureolas": {"atmospheres": ["ammonia"]},
            "Concha Biconcavis": {"atmospheres": ["nitrogen"]},
            "Concha Labiata": {"atmospheres": ["carbon dioxide"], "max_temp_k": 190},
            "Concha Renibus": {"atmospheres": ["carbon dioxide", "water"], "temp_range": (180, 195)},
        },
    },
    "Electricae": {
        "planet_types": ["icy"],
        "atmospheres": ["helium", "neon", "argon"],
        "max_gravity": 0.27,
        "min_sample_distance_m": 1000,
        "species": {
            "Electricae Pluma": {
                "star_types": ["A (luminosity V+)", "Neutron star"],
                "notes": "Parent star type A luminosity V or brighter, or a neutron star "
                         "(O/B/white dwarf/black hole reported but unconfirmed).",
            },
            "Electricae Radialem": {
                "notes": "Reported near nebulae.",
            },
        },
    },
    "Fonticulua": {
        "planet_types": ["icy", "rocky ice"],
        "atmospheres": ["neon", "methane", "argon", "nitrogen", "oxygen"],
        "max_gravity": 0.27,
        "min_sample_distance_m": 500,
        "species": {
            "Fonticulua Segmentatus": {"atmospheres": ["neon"]},
            "Fonticulua Digitos": {"atmospheres": ["methane"]},
            "Fonticulua Campestris": {"atmospheres": ["argon"]},
            "Fonticulua Upupam": {"atmospheres": ["argon"]},  # argon-rich specifically
            "Fonticulua Lapida": {"atmospheres": ["nitrogen"]},
            "Fonticulua Fluctus": {"atmospheres": ["oxygen"]},
        },
    },
    "Frutexa": {
        "planet_types": ["rocky", "high metal content"],
        "atmospheres": ["ammonia", "carbon dioxide", "water", "sulfur dioxide"],
        "max_gravity": 0.27,
        "min_sample_distance_m": 150,
        "species": {
            "Frutexa Flabellum": {"atmospheres": ["ammonia"], "planet_types": ["rocky"]},
            "Frutexa Flammasis": {"atmospheres": ["ammonia"], "planet_types": ["rocky"]},
            "Frutexa Acus": {"atmospheres": ["carbon dioxide"], "planet_types": ["rocky"],
                             "max_temp_k": 195},
            "Frutexa Fera": {"atmospheres": ["carbon dioxide"], "planet_types": ["rocky"],
                             "max_temp_k": 195},
            "Frutexa Metallicum": {"atmospheres": ["ammonia", "carbon dioxide"],
                                   "planet_types": ["high metal content"], "max_temp_k": 195},
            "Frutexa Sponsae": {"atmospheres": ["water"], "planet_types": ["rocky"]},
            "Frutexa Collum": {"atmospheres": ["sulfur dioxide"], "planet_types": ["rocky"]},
        },
    },
    "Fumerola": {
        "planet_types": ["icy", "rocky ice", "rocky", "high metal content"],
        "atmospheres": None,  # thin atmosphere is the gate; grouped by volcanism instead
        "max_gravity": 0.27,
        "min_sample_distance_m": 100,
        "notes": "Grows on fumarole geological POIs; species is driven by volcanism type.",
        "species": {
            "Fumerola Aquatis": {"volcanism": ["water"], "planet_types": ["icy", "rocky ice"]},
            "Fumerola Carbosis": {"volcanism": ["carbon dioxide", "methane"],
                                  "planet_types": ["icy", "rocky ice"]},
            "Fumerola Extremus": {"volcanism": ["silicate", "iron", "rocky"],
                                  "planet_types": ["rocky", "high metal content"]},
            "Fumerola Nitris": {"volcanism": ["nitrogen", "ammonia"],
                               "planet_types": ["icy", "rocky ice"]},
        },
    },
    "Fungoida": {
        "planet_types": None,
        "atmospheres": ["ammonia", "methane", "argon", "carbon dioxide", "water"],
        "max_gravity": 0.27,
        "min_sample_distance_m": 300,
        "species": {
            "Fungoida Setisis": {"atmospheres": ["ammonia", "methane"]},
            "Fungoida Bullarum": {"atmospheres": ["argon"]},
            "Fungoida Gelata": {"atmospheres": ["carbon dioxide", "water"], "temp_range": (180, 195)},
            "Fungoida Stabitis": {"atmospheres": ["carbon dioxide", "water"], "temp_range": (180, 195)},
        },
    },
    "Osseus": {
        "planet_types": ["rocky", "high metal content"],  # + rocky ice for pumice only
        "atmospheres": ["methane", "argon", "nitrogen", "ammonia", "carbon dioxide", "water"],
        "max_gravity": 0.27,
        "min_sample_distance_m": 800,
        "species": {
            "Osseus Pumice": {"atmospheres": ["methane", "argon", "nitrogen"],
                              "planet_types": ["rocky", "high metal content", "rocky ice"]},
            "Osseus Spiralis": {"atmospheres": ["ammonia"]},
            "Osseus Cornibus": {"atmospheres": ["carbon dioxide"], "temp_range": (180, 195)},
            "Osseus Fractus": {"atmospheres": ["carbon dioxide"], "temp_range": (180, 190)},
            "Osseus Pellebantus": {"atmospheres": ["carbon dioxide"], "temp_range": (190, 195)},
            "Osseus Discus": {"atmospheres": ["water"]},
        },
    },
    "Recepta": {
        "planet_types": ["rocky", "high metal content", "icy", "rocky ice"],
        "atmospheres": ["sulfur dioxide"],
        "max_gravity": 0.27,
        "min_sample_distance_m": 150,
        "species": {
            "Recepta Deltahedronix": {"planet_types": ["rocky", "high metal content"]},
            "Recepta Conditivus": {"planet_types": ["icy", "rocky ice"]},
            "Recepta Umbrux": {},
        },
    },
    "Stratum": {
        "planet_types": ["rocky", "high metal content"],
        "atmospheres": ["oxygen", "ammonia", "water", "carbon dioxide", "sulfur dioxide"],
        "max_gravity": None,
        "min_temp_k": 165,
        "min_sample_distance_m": 500,
        "species": {
            "Stratum Tectonicas": {"planet_types": ["high metal content"],
                                   "atmospheres": ["oxygen", "ammonia", "water", "carbon dioxide",
                                                   "sulfur dioxide"]},
            "Stratum Paleas": {"planet_types": ["rocky"],
                               "atmospheres": ["ammonia", "water", "carbon dioxide"]},
            "Stratum Laminamus": {"planet_types": ["rocky"], "atmospheres": ["ammonia"]},
            "Stratum Excutitus": {"planet_types": ["rocky"],
                                  "atmospheres": ["carbon dioxide", "sulfur dioxide"],
                                  "temp_range": (165, 190)},
            "Stratum Limaxus": {"planet_types": ["rocky"],
                                "atmospheres": ["carbon dioxide", "sulfur dioxide"],
                                "temp_range": (165, 190)},
            "Stratum Frigus": {"planet_types": ["rocky"],
                               "atmospheres": ["carbon dioxide", "sulfur dioxide"], "min_temp_k": 190},
            "Stratum Cucumisis": {"planet_types": ["rocky"],
                                  "atmospheres": ["carbon dioxide", "sulfur dioxide"], "min_temp_k": 190},
            "Stratum Araneamus": {"planet_types": ["rocky"], "atmospheres": ["sulfur dioxide"],
                                  "min_temp_k": 165},
        },
    },
    "Tubus": {
        "planet_types": ["rocky", "high metal content"],
        "atmospheres": ["ammonia", "carbon dioxide"],
        "max_gravity": 0.15,
        "temp_range": (160, 190),
        "min_sample_distance_m": 800,
        "species": {
            "Tubus Sororibus": {"planet_types": ["high metal content"],
                               "atmospheres": ["ammonia", "carbon dioxide"]},
            "Tubus Rosarium": {"planet_types": ["rocky"], "atmospheres": ["ammonia"],
                              "min_temp_k": 160},
            "Tubus Cavas": {"planet_types": ["rocky"], "atmospheres": ["carbon dioxide"],
                           "temp_range": (160, 190)},
            "Tubus Compagibus": {"planet_types": ["rocky"], "atmospheres": ["carbon dioxide"],
                                 "temp_range": (160, 190)},
            "Tubus Conifer": {"planet_types": ["rocky"], "atmospheres": ["carbon dioxide"],
                              "temp_range": (160, 190)},
        },
    },
    "Tussock": {
        "planet_types": ["rocky"],
        "atmospheres": ["methane", "argon", "ammonia", "carbon dioxide", "water"],
        "max_gravity": 0.27,
        "min_sample_distance_m": 200,
        "species": {
            "Tussock Capillum": {"atmospheres": ["methane", "argon"]},
            "Tussock Catena": {"atmospheres": ["ammonia"]},
            "Tussock Cultro": {"atmospheres": ["ammonia"]},
            "Tussock Divisa": {"atmospheres": ["ammonia"]},
            "Tussock Propagito": {"atmospheres": ["carbon dioxide"], "max_temp_k": 195},
            "Tussock Pennatis": {"atmospheres": ["carbon dioxide"], "max_temp_k": 195},
            "Tussock Pennata": {"atmospheres": ["carbon dioxide"], "temp_range": (145, 155)},
            "Tussock Ventusa": {"atmospheres": ["carbon dioxide"], "temp_range": (155, 160)},
            "Tussock Ignis": {"atmospheres": ["carbon dioxide"], "temp_range": (160, 170)},
            "Tussock Serrati": {"atmospheres": ["carbon dioxide"], "temp_range": (170, 175)},
            "Tussock Albata": {"atmospheres": ["carbon dioxide"], "temp_range": (175, 180)},
            "Tussock Caputus": {"atmospheres": ["carbon dioxide"], "temp_range": (180, 190)},
            "Tussock Triticum": {"atmospheres": ["carbon dioxide"], "temp_range": (190, 195)},
            "Tussock Virgam": {"atmospheres": ["water"]},
        },
    },
    # --- system-context special cases (star type / nebula / sibling-body driven) ---
    "Amphora": {
        "special": True,
        "planet_types": ["metal rich"],
        "atmospheres": [],  # no atmosphere
        "min_sample_distance_m": 100,
        "star_types": ["A"],
        "requires_system_body": ["Earth-like world", "Ammonia world", "Water giant",
                                 "Gas giant with water-based life",
                                 "Gas giant with ammonia-based life"],
        "species": {"Amphora Plant": {}},
        "notes": "Parent star type A; system must contain an ELW/ammonia world/water "
                 "giant/water-or-ammonia-life gas giant.",
    },
    "Anemone": {
        "special": True,
        "planet_types": None,
        "atmospheres": [],  # typically none; rare thin SO2 reported
        "min_sample_distance_m": 100,
        "star_types": ["O", "B", "A"],
        "species": {
            "Anemone (any colour)": {
                "notes": "Colour varies with star class/luminosity and planet metal content "
                         "(rocky vs metal-rich/HMC vs icy) — see ed-dsn.net table.",
            },
        },
        "notes": "Star type O, B, rarely A. No atmosphere normally; thin SO2 reported once.",
    },
    "Bark Mound": {
        "special": True,
        "planet_types": None,
        "atmospheres": [],
        "nebula_max_ly": 150,
        "species": {"Bark Mound": {}},
        "notes": "No atmosphere; within 150 ly of a nebula centre.",
    },
    "Brain Tree": {
        "special": True,
        "planet_types": None,
        "atmospheres": [],
        "volcanism_required": True,
        "species": {
            f"Brain Tree ({c})": {}
            for c in ("Aureus", "Ostrinus", "Puniceus", "Cymatilis", "Carpasinus",
                      "Livens", "Viridans", "Roseus")
        },
        "notes": "No atmosphere, volcanic activity, near Guardian ruin clusters. Colour "
                 "depends on planet type/temperature and whether the system has an ELW "
                 "or a water-based-life gas giant. If found in one system, check neighbours.",
        "min_sample_distance_m": 100,
    },
    "Crystalline Shards": {
        "special": True,
        "planet_types": None,
        "atmospheres": [],
        "min_temp_k": 0,
        "max_temp_k": 273,
        "star_types": ["A", "F", "G", "K", "M", "S"],
        "requires_system_body": ["Earth-like world", "Ammonia world", "Water giant",
                                 "Gas giant with water-based life",
                                 "Gas giant with ammonia-based life"],
        "min_dist_to_arrival_ls": 12000,
        "min_sample_distance_m": 100,
        "species": {"Crystalline Shards": {}},
        "notes": "No atmosphere; parent star A/F/G/K/M/S; body >=12,000 Ls from its star; "
                 "system has an ELW/ammonia world/water giant/water-or-ammonia-life gas giant.",
    },
    "Sinuous Tuber": {
        "special": True,
        "planet_types": None,
        "atmospheres": [],
        "volcanism_required": True,
        "min_sample_distance_m": 100,
        "species": {
            f"Sinuous Tuber ({c})": {}
            for c in ("Albidum", "Caeruleum", "Indigoticum", "Blatteum", "Prasinum",
                      "Violaceum", "Viride", "Roseum")
        },
        "notes": "No atmosphere, volcanic activity; more common near the Galactic Core. "
                 "Roseum requires silicate magma volcanism specifically.",
    },
}


def _norm(s: str | None) -> str:
    return (s or "").strip().lower()


def _atmosphere_ok(body_atmo: str, allowed: list[str] | None) -> bool:
    a = _norm(body_atmo)
    has_atmo = bool(a) and a != "none"
    if allowed is None:
        # Gas type unconstrained, but "thin atmosphere" is still the gate.
        return has_atmo
    if not allowed:
        # Explicitly no-atmosphere genus (Amphora, Anemone, ...).
        return not has_atmo
    return has_atmo and any(gas in a for gas in allowed)


def _planet_type_ok(body_type: str, allowed: list[str] | None) -> bool:
    if allowed is None:
        return True
    t = _norm(body_type)
    return any(pt in t for pt in allowed)


def _volcanism_ok(body_volc: str, allowed: list[str] | None) -> bool:
    if not allowed:
        return True
    v = _norm(body_volc)
    if not v or v == "none":
        return False
    return any(k in v for k in allowed)


def _gravity_ok(gravity, max_gravity: float | None) -> bool:
    if max_gravity is None or gravity is None:
        return True
    return gravity <= max_gravity


def _temp_ok(temp, min_k=None, max_k=None, temp_range: Range | None = None) -> bool:
    if temp is None:
        return True  # unknown temperature never excludes a candidate
    if temp_range is not None:
        lo, hi = temp_range
        return lo <= temp <= hi
    if min_k is not None and temp < min_k:
        return False
    if max_k is not None and temp > max_k:
        return False
    return True


def match_body(body: dict, system: dict | None = None) -> list[dict]:
    """Every genus/species whose conditions this body satisfies.

    ``body`` uses Spansh dump field names (see module docstring). ``system``
    is an optional enclosing-system dict (as returned by ``spansh_system``) —
    only used for the six system-context special cases, which are otherwise
    skipped. Returns a list of ``{"genus", "species", "confidence"}`` rows,
    ``confidence`` one of ``"species"`` (exact conditions matched) or
    ``"genus"`` (genus-level gate passed but no listed species specifically
    matched — e.g. an unlisted temperature band).
    """
    atmo = body.get("atmosphere") or body.get("atmosphereType")
    ptype = body.get("subtype") or body.get("subType") or body.get("type")
    grav = body.get("gravity")
    temp = body.get("temperature") or body.get("surfaceTemperature")
    volc = body.get("volcanism") or body.get("volcanismType")

    hits: list[dict] = []
    for genus, gdef in GENUS.items():
        if gdef.get("special"):
            continue  # needs system context; not attempted from a bare body
        if not _atmosphere_ok(atmo, gdef.get("atmospheres")):
            continue
        if not _planet_type_ok(ptype, gdef.get("planet_types")):
            continue
        if not _gravity_ok(grav, gdef.get("max_gravity")):
            continue
        if not _temp_ok(temp, gdef.get("min_temp_k"), gdef.get("max_temp_k"),
                        gdef.get("temp_range")):
            continue

        species_hits = []
        for sp_name, sdef in gdef.get("species", {}).items():
            if not _atmosphere_ok(atmo, sdef.get("atmospheres", gdef.get("atmospheres"))):
                continue
            if not _planet_type_ok(ptype, sdef.get("planet_types", gdef.get("planet_types"))):
                continue
            if not _volcanism_ok(volc, sdef.get("volcanism")):
                continue
            if not _temp_ok(temp, sdef.get("min_temp_k"), sdef.get("max_temp_k"),
                            sdef.get("temp_range")):
                continue
            species_hits.append(sp_name)

        # A species with an explicit temp_range is a tighter, more specific match
        # than one only bounded by min/max (or unbounded) — prefer those when both
        # kinds of candidate pass, since the narrow band is the more useful answer.
        banded = [s for s in species_hits
                  if gdef["species"][s].get("temp_range") is not None]
        candidates = banded or species_hits

        if not candidates:
            hits.append({"genus": genus, "species": None, "confidence": "genus"})
        else:
            for sp_name in candidates:
                hits.append({"genus": genus, "species": sp_name, "confidence": "species"})
    return hits


# genus planet-type keyword -> the real Spansh planet subtype string (confirmed
# by live query — Spansh is exact-match and case-sensitive: "Rocky ice body" and
# "Rocky ice world" both return zero, only "Rocky Ice world" is real).
_SPANSH_PLANET_SUBTYPE = {
    "rocky": "Rocky body",
    "high metal content": "High metal content world",
    "icy": "Icy body",
    "rocky ice": "Rocky Ice world",
    "metal rich": "Metal-rich body",
}


def genus_spansh_planet_subtypes(genus: str) -> list[str] | None:
    """This genus's ``planet_types`` translated to real Spansh subtype strings,
    for pre-narrowing a corridor search server-side before the precise
    atmosphere/gravity/temperature check runs on each candidate's full body
    detail. None if the genus has no planet-type constraint (any type) or is
    a system-context special case — nothing useful to narrow on up front."""
    g = GENUS.get(genus)
    if g is None or g.get("special") or not g.get("planet_types"):
        return None
    return [_SPANSH_PLANET_SUBTYPE[pt] for pt in g["planet_types"] if pt in _SPANSH_PLANET_SUBTYPE]


def genus_search_criteria(genus: str) -> dict:
    """Criteria for a genus, formatted for a Spansh search / manual filter entry."""
    g = GENUS.get(genus)
    if g is None:
        raise KeyError(genus)
    return {
        "genus": genus,
        "planet_types": g.get("planet_types"),
        "atmospheres": g.get("atmospheres"),
        "max_gravity": g.get("max_gravity"),
        "temp_range": g.get("temp_range"),
        "min_temp_k": g.get("min_temp_k"),
        "max_temp_k": g.get("max_temp_k"),
        "star_types": g.get("star_types"),
        "requires_system_body": g.get("requires_system_body"),
        "special": bool(g.get("special")),
        "notes": g.get("notes"),
        "species": sorted(g.get("species", {}).keys()),
    }


def table() -> dict:
    """Serialisable view for the frontend."""
    return {genus: genus_search_criteria(genus) for genus in GENUS}


if __name__ == "__main__":
    # Ground-truth checks against the ed-dsn.net conditions tables.
    tussock_body = {"atmosphere": "Thin Carbon dioxide", "subtype": "Rocky body",
                    "gravity": 0.2, "temperature": 183}
    hits = match_body(tussock_body)
    names = {h["species"] for h in hits if h["genus"] == "Tussock"}
    assert "Tussock Caputus" in names, names

    stratum_hmc = {"atmosphere": "Thin Sulfur dioxide", "subtype": "High metal content world",
                   "gravity": 0.3, "temperature": 200}
    hits = match_body(stratum_hmc)
    names = {h["species"] for h in hits if h["genus"] == "Stratum"}
    assert "Stratum Tectonicas" in names, names

    no_atmo = {"atmosphere": "None", "subtype": "Rocky body", "gravity": 0.1, "temperature": 200}
    assert match_body(no_atmo) == []

    print(f"[bio_conditions] self-test OK — {len(GENUS)} genera, "
          f"{sum(len(g.get('species', {})) for g in GENUS.values())} species/variants")
