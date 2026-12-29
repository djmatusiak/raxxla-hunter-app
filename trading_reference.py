"""trading_reference.py — the high-value commodity catalog.

HIGH_VALUE_COMMODITIES is the catalog behind the Trading tab's Ores ledger.
It exists because the journal names a commodity two different ways and neither
is stable enough to match on directly: `Type` is an internal symbol
("lowtemperaturediamond", "opal") and `Type_Localised` is the display name
("Low Temp. Diamonds", "Void Opals") — and Type_Localised is *absent* entirely
for commodities whose symbol already reads as English, which is why real
journals show a lowercase "tritium" next to a title-case "Power Generators".
Every alias below therefore covers both spellings, matched on a
punctuation-and-case-stripped key so "Low Temp. Diamonds" and
"lowtemperaturediamond" land on the same row.
"""
from __future__ import annotations

# Canonical display name -> category + every journal spelling that means it.
# Ordered within each category by rough per-tonne value, which is also the
# order the ledger falls back to when two commodities tie on turnover.
HIGH_VALUE_COMMODITIES: dict[str, dict] = {
    "Tritium": {"category": "Fuel", "aliases": ["tritium"]},

    "Platinum": {"category": "Precious metals", "aliases": ["platinum"]},
    "Palladium": {"category": "Precious metals", "aliases": ["palladium"]},
    "Osmium": {"category": "Precious metals", "aliases": ["osmium"]},
    "Gold": {"category": "Precious metals", "aliases": ["gold"]},
    "Silver": {"category": "Precious metals", "aliases": ["silver"]},

    "Void Opals": {"category": "Core minerals", "aliases": ["opal", "voidopal", "voidopals"]},
    "Low Temp. Diamonds": {"category": "Core minerals",
                           "aliases": ["lowtemperaturediamond", "lowtempdiamonds",
                                       "lowtemperaturediamonds"]},
    "Painite": {"category": "Core minerals", "aliases": ["painite"]},
    "Musgravite": {"category": "Core minerals", "aliases": ["musgravite"]},
    "Serendibite": {"category": "Core minerals", "aliases": ["serendibite"]},
    "Rhodplumsite": {"category": "Core minerals", "aliases": ["rhodplumsite"]},
    "Monazite": {"category": "Core minerals", "aliases": ["monazite"]},
    "Benitoite": {"category": "Core minerals", "aliases": ["benitoite"]},
    "Grandidierite": {"category": "Core minerals", "aliases": ["grandidierite"]},
    "Alexandrite": {"category": "Core minerals", "aliases": ["alexandrite"]},
    "Bromellite": {"category": "Core minerals", "aliases": ["bromellite"]},
    "Moissanite": {"category": "Core minerals", "aliases": ["moissanite"]},

    "Praseodymium": {"category": "Industrial ores", "aliases": ["praseodymium"]},
    "Samarium": {"category": "Industrial ores", "aliases": ["samarium"]},
    "Bertrandite": {"category": "Industrial ores", "aliases": ["bertrandite"]},
    "Indite": {"category": "Industrial ores", "aliases": ["indite"]},
    "Gallite": {"category": "Industrial ores", "aliases": ["gallite"]},
    "Uraninite": {"category": "Industrial ores", "aliases": ["uraninite"]},
    "Coltan": {"category": "Industrial ores", "aliases": ["coltan"]},
    "Rutile": {"category": "Industrial ores", "aliases": ["rutile"]},
    "Lithium Hydroxide": {"category": "Industrial ores",
                          "aliases": ["lithiumhydroxide", "lithium"]},
    "Cobalt": {"category": "Industrial ores", "aliases": ["cobalt"]},
}

# Group order for the ledger — declaration order of the dict above isn't
# enough on its own once rows are sorted by turnover across categories.
CATEGORY_ORDER: list[str] = ["Fuel", "Precious metals", "Core minerals", "Industrial ores"]

_ALIAS_TO_CANONICAL: dict[str, str] = {
    alias: name
    for name, info in HIGH_VALUE_COMMODITIES.items()
    for alias in info["aliases"]
}


def commodity_key(name: str | None) -> str:
    """Case- and punctuation-free matching key. 'Low Temp. Diamonds' and
    'lowtemperaturediamond' are the same commodity to the journal, but not to
    a naive string compare — see the module docstring."""
    if not name:
        return ""
    return "".join(ch for ch in str(name).lower() if ch.isalnum())


def canonical_commodity(name: str | None) -> str | None:
    """The catalog's display name for a journal commodity, or None if it isn't
    a high-value ore. None is a real answer here (Power Generators, Diso Ma
    Corn), not a lookup failure."""
    return _ALIAS_TO_CANONICAL.get(commodity_key(name))


def category_of(canonical_name: str | None) -> str | None:
    info = HIGH_VALUE_COMMODITIES.get(canonical_name or "")
    return info["category"] if info else None

