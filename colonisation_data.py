"""colonisation_data.py — the facility catalogue (data/colonisation_facilities.json).

Loaded once and shared read-only. Also answers "what is this build?" from a
construction depot's total tonnage: every facility class has a fixed bill of
materials, so ResourcesRequired summed is a fingerprint — verified exact for a
primary Orbis/Ocellus (242,742 t), a Large Planetary Port (216,030 t), a T1
installation (6,721 t) and a large settlement (8,538 t). It only narrows to a
class (all T1 installations weigh the same), never to one facility.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parent / "data" / "colonisation_facilities.json"

TONCLASS_LABELS = {
    "outpost": "Outpost",
    "t2orb": "Coriolis / Asteroid base",
    "t3orb": "Orbis / Ocellus",
    "dodec": "Dodec",
    "pout": "Planetary outpost",
    "lpp": "Large Planetary Port",
    "inst1": "Tier 1 installation",
    "inst2": "Tier 2 installation",
    "hub": "Surface hub",
    "setS": "Small settlement",
    "setM": "Medium settlement",
    "setL": "Large settlement",
}

# How far off a depot's total may be and still name a class — catalogue
# figures for the rarer classes are community numbers, not yet seen in a
# journal here.
_GUESS_TOLERANCE = 0.03


@lru_cache(maxsize=1)
def load() -> dict:
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


MARKET_MODEL_PATH = DATA_PATH.parent / "market_model.json"


@lru_cache(maxsize=1)
def market_model() -> dict:
    """What economy weight and population put on a market, learned from real
    colony ports (scripts/build_market_model.py). Empty if not built."""
    try:
        return json.loads(MARKET_MODEL_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def facilities() -> list[dict]:
    return load()["facilities"]


@lru_cache(maxsize=1)
def by_id() -> dict[str, dict]:
    return {f["id"]: f for f in facilities()}


# Journal StationType of a finished port -> the catalogue facilities it can be.
STATION_TYPE_FACILITIES = {
    "Ocellus": {"ocellus"}, "Bernal": {"ocellus"}, "Orbis": {"orbis"}, "Coriolis": {"coriolis"},
    "AsteroidBase": {"asteroid"}, "Dodec": {"dodec"}, "CraterPort": {"lpp"},
    "CraterOutpost": {"pout_civilian", "pout_industrial", "pout_scientific"},
    "Outpost": {"outpost_civilian", "outpost_commercial", "outpost_industrial",
                "outpost_military", "outpost_scientific", "outpost_pirate"},
}


def bill(fac: dict, primary: bool = False) -> dict[str, int]:
    """Commodity -> tonnes for one build. A primary port's own (heavier) bill
    is used when the catalogue has it; otherwise the later-build bill is
    scaled up to the primary total."""
    if primary and fac.get("bill_primary"):
        return dict(fac["bill_primary"])
    base = fac.get("bill") or {}
    if not primary or not fac["tonnage"].get("primary"):
        return dict(base)
    later = sum(base.values()) or 1
    k = fac["tonnage"]["primary"] / later
    return {c: round(t * k) for c, t in base.items()}


def commodity_name(key: str) -> str:
    return load().get("commodities", {}).get(key, key)


def guess_class(total_required: int, site_kind: str) -> dict | None:
    """{tonclass, label, exact, facilities[]} for the facility (or class) whose
    bill of materials matches `total_required`, or None. `site_kind` is the
    depot's primary / orbital / surface (colonisation_events.site_identity).
    `facilities` lists every catalogue id with that exact total."""
    if not total_required:
        return None
    best = None
    exact: list[dict] = []
    for f in facilities():
        if site_kind == "primary":
            if not f["primary_ok"]:
                continue
            tons = f["tonnage"]["primary"]
        else:
            if site_kind in ("orbital", "surface") and f["location"] != site_kind:
                continue
            tons = f["tonnage"]["later"]
        if not tons:
            continue
        off = abs(tons - total_required) / tons
        if off == 0:
            exact.append(f)
        if best is None or off < best[0]:
            best = (off, f)
    if best is None or best[0] > _GUESS_TOLERANCE:
        return None
    matches = exact or [best[1]]
    tonclass = best[1]["tonnage"]["tonclass"]
    label = matches[0]["name"] if len(matches) == 1 else TONCLASS_LABELS.get(tonclass, tonclass)
    return {"tonclass": tonclass, "label": label, "exact": bool(exact),
            "facilities": [f["id"] for f in matches]}


def refine(guess: dict | None, station_type: str | None) -> dict | None:
    """Narrow a guess with the finished station's journal StationType."""
    allowed = STATION_TYPE_FACILITIES.get(station_type or "")
    if not allowed:
        return guess
    if guess is None:
        ids = sorted(allowed)
        return {"tonclass": by_id()[ids[0]]["tonnage"]["tonclass"],
                "label": by_id()[ids[0]]["name"] if len(ids) == 1 else station_type,
                "exact": False, "facilities": ids}
    ids = [i for i in guess["facilities"] if i in allowed] or guess["facilities"]
    if len(ids) == 1:
        return {**guess, "label": by_id()[ids[0]]["name"], "facilities": ids}
    return {**guess, "facilities": ids}
