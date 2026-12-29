"""bio_values.py — authoritative Vista Genomics exobiology sale values.

Per-SPECIES base credit values (current game data, ~2025-2026), replacing the
old per-genus estimate that made valuable species read wildly wrong (Frutexa
*Acus* is 7.77M, not the ~1.6M a per-genus table assumed). Cross-checked exact
against the commander's EDCoPilot readout and his real in-game payout:
Frutexa Acus first-footfall = 7,774,700 x 5 = 38,873,500. ✓

The **FIRST-LOGGED discovery bonus** is a flat **x5** of the base value (base +
x4 bonus). IMPORTANT: it's awarded to whoever is first to *sell* each species
at Vista Genomics — NOT to whoever first-footfell the body. A commander can land
on a planet first yet never log its biology, so the x5 stays open for you
(confirmed in-game: full bonus collected on a body already first-footfell by
another CMDR). So treat x5 as a *ceiling that's usually reachable*, not a
guarantee, and never rule it out just because someone else discovered the body.

Core table sourced from the community-maintained StratumFinder
`exobiology_prices.json` (verified against EDCoPilot); Fungoida and the
system/planet-scannable specials (Amphora, Anemone, Bark Mound, Brain Tree,
Sinuous Tubers) added from stable Vista Genomics values. Any species not listed
falls back to the cheapest known value for its genus, then a 1M floor — so an
unknown never over- or wildly under-states.
"""
from __future__ import annotations

FIRST_FOOTFALL_MULT = 5

# species name -> base Vista Genomics value (Cr)
SPECIES_VALUE: dict[str, int] = {
    # Stratum
    "Stratum Tectonicas": 19010800, "Stratum Cucumisis": 16202800,
    "Stratum Frigus": 2637500, "Stratum Laminamus": 2788300,
    "Stratum Excutitus": 2448900, "Stratum Araneamus": 2448900,
    "Stratum Paleas": 1362000, "Stratum Limaxus": 1362000,
    # Clypeus
    "Clypeus Speculumi": 16202800, "Clypeus Margaritus": 11873200,
    "Clypeus Lacrimam": 8418000,
    # Osseus
    "Osseus Discus": 12934900, "Osseus Pellebantus": 9739000,
    "Osseus Fractus": 4027800, "Osseus Pumice": 3156300,
    "Osseus Spiralis": 2404700, "Osseus Cornibus": 1483000,
    # Tussock
    "Tussock Stigmasis": 19010800, "Tussock Virgam": 14313700,
    "Tussock Triticum": 7774700, "Tussock Capillum": 7025800,
    "Tussock Pennata": 5853800, "Tussock Serrati": 4447100,
    "Tussock Caputus": 3472400, "Tussock Albata": 3252500,
    "Tussock Ventusa": 3227700, "Tussock Ignis": 1849000,
    "Tussock Cultro": 1766600, "Tussock Catena": 1766600,
    "Tussock Divisa": 1766600, "Tussock Propagito": 1000000,
    "Tussock Pennatis": 1000000,
    # Concha
    "Concha Biconcavis": 19010800, "Concha Aureolas": 7774700,
    "Concha Renibus": 4572400, "Concha Labiata": 2352400,
    # Bacterium
    "Bacterium Informem": 8418000, "Bacterium Volu": 7774700,
    "Bacterium Nebulus": 5289900, "Bacterium Scopulum": 4934500,
    "Bacterium Omentum": 4638900, "Bacterium Verrata": 3897000,
    "Bacterium Tela": 1949000, "Bacterium Cerbrus": 1689800,
    "Bacterium Alcyoneum": 1658500, "Bacterium Bullaris": 1152500,
    "Bacterium Aurasus": 1000000, "Bacterium Vesicula": 1000000,
    "Bacterium Acies": 1000000,
    # Cactoida
    "Cactoida Vermis": 16202800, "Cactoida Cortexum": 3667600,
    "Cactoida Pullulanta": 3667600, "Cactoida Lapis": 2483600,
    "Cactoida Peperatis": 2483600,
    # Fonticulua
    "Fonticulua Fluctus": 20000000, "Fonticulua Segmentatus": 19010800,
    "Fonticulua Upupam": 5727600, "Fonticulua Lapida": 3111000,
    "Fonticulua Digitos": 1804100, "Fonticulua Campestris": 1000000,
    # Frutexa
    "Frutexa Flammasis": 10326000, "Frutexa Acus": 7774700,
    "Frutexa Sponsae": 5988000, "Frutexa Flabellum": 1808900,
    "Frutexa Collum": 1639800, "Frutexa Metallicum": 1632500,
    "Frutexa Fera": 1632500,
    # Tubus
    "Tubus Cavas": 11873200, "Tubus Compagibus": 7774700,
    "Tubus Sororibus": 5727600, "Tubus Rosarium": 2637500,
    "Tubus Conifer": 2415500,
    # Aleoida
    "Aleoida Gravis": 12934900, "Aleoida Spica": 12934900,
    "Aleoida Arcus": 7252500, "Aleoida Coronamus": 6284600,
    "Aleoida Laminiae": 3385200,
    # Fumerola
    "Fumerola Extremus": 16202800, "Fumerola Nitris": 7500900,
    "Fumerola Carbosis": 6284600, "Fumerola Aquatis": 6284600,
    # Recepta
    "Recepta Deltahedronix": 16202800, "Recepta Conditivus": 14313700,
    "Recepta Umbrux": 12934900,
    # Electricae
    "Electricae Pluma": 6284600, "Electricae Radialem": 6284600,
    # Fungoida (stable Vista Genomics values)
    "Fungoida Bullarum": 3703200, "Fungoida Gelata": 3330300,
    "Fungoida Stabitis": 2680300, "Fungoida Setisis": 1670100,
    # System/planet-scannable specials (single-sample)
    "Crystalline Shards": 1628800,
    "Amphora Plant": 3626400,
    "Bark Mound": 1471900, "Bark Mounds": 1471900,
    "Sinuous Tubers": 1514500,
    "Anemone": 1499900,
    "Brain Tree": 1593700, "Brain Trees": 1593700,
}


def _genus_fallbacks() -> dict[str, int]:
    """Cheapest known value per genus — a safe estimate for an unlisted species."""
    out: dict[str, int] = {}
    for name, val in SPECIES_VALUE.items():
        g = name.split(" ")[0]
        out[g] = min(val, out.get(g, val))
    # genera whose only representative is the genus word itself keep that value
    return out


GENUS_FALLBACK = _genus_fallbacks()
DEFAULT_VALUE = 1_000_000


def species_value(name: str | None, first_footfall: bool = False) -> int:
    """Base (or x5 first-footfall) value for a species or genus name.

    Accepts a full species ("Frutexa Acus"), a localised genus ("Frutexa"), or
    a bare genus. Unknown species fall back to the cheapest value for their
    genus, then a 1M floor."""
    if not name:
        v = DEFAULT_VALUE
    else:
        n = name.strip()
        v = SPECIES_VALUE.get(n)
        if v is None:
            v = GENUS_FALLBACK.get(n.split(" ")[0], DEFAULT_VALUE)
    return v * FIRST_FOOTFALL_MULT if first_footfall else v


def table() -> dict:
    """Serialisable view for the frontend (one source of truth, no JS copy)."""
    return {
        "species": SPECIES_VALUE,
        "genusFallback": GENUS_FALLBACK,
        "default": DEFAULT_VALUE,
        "firstFootfallMult": FIRST_FOOTFALL_MULT,
    }


if __name__ == "__main__":
    # ground-truth checks from the commander's own screenshots / payout
    assert species_value("Frutexa Acus") == 7774700
    assert species_value("Frutexa Acus", first_footfall=True) == 38873500  # his real payout
    assert species_value("Tussock Caputus") == 3472400          # EDCoPilot
    assert species_value("Osseus Fractus") == 4027800           # EDCoPilot
    assert species_value("Bacterium Aurasus") == 1000000        # EDCoPilot
    assert species_value("Frutexa") == 1632500                  # genus fallback = cheapest Frutexa
    assert species_value("Nonexistent Thing") == DEFAULT_VALUE
    assert species_value("Stratum Tectonicas", True) == 19010800 * 5
    print(f"[bio_values] self-test OK — {len(SPECIES_VALUE)} species, "
          f"first-footfall x{FIRST_FOOTFALL_MULT}; Frutexa Acus FF = "
          f"{species_value('Frutexa Acus', True):,}")
