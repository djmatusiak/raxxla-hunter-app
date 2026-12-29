"""colonisation_markets.py — what your own colony's stations really sell.

The planner's market forecast is an estimate from the economy model; this is
the ground truth to hold it against. Two sources, newest wins per station:

  * Market.json — the game rewrites it every time you open a commodities
    market. Only one station at a time, so each snapshot is kept here
    (userdata/colonisation_markets.json) for systems you have a plan for.
  * Spansh's system dump — every station's market as last uploaded to EDDN by
    anyone (you included, a minute after docking, if a tool like EDMC runs).
    Read from the app's dump cache; refreshed only from a button.

Market age matters: a market changes daily, and nothing updates it here but a
visit. Up to FRESH_DAYS old is fresh, past STALE_DAYS it needs a refly.

Trade dividends are your cut of trade at your system's markets, paid out by
the Local Administrative Contact as a RedeemVoucher with Type "trade" (real
journals, 2026-10-24 on). The event names no faction or system, so they're
counted from your first claim on.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from colonisation_events import commodity_key
from config import CFG

STORE = CFG.userdata_dir / "colonisation_markets.json"

# Store key for commodity key -> market category (Metals, Minerals, ...),
# learned from every Market.json; never a system name.
CATEGORIES = "_categories"
MEAN_PRICES = "_mean_prices"

# Mined goods whose price a station pays is worth showing: Boom lifts
# platinum ~4.5x (data/market_model.json, real colony ports).
SELL_WATCH = ("platinum", "painite", "lowtemperaturediamond", "monazite", "tritium",
              "musgravite", "grandidierite", "alexandrite", "benitoite", "serendibite",
              "rhodplumsite", "opal", "bromellite", "osmium", "palladium", "gold", "silver",
              # Added by the Rhino / surface mining update (4.4.1.0).
              "bastnasite", "deuterium", "diamond", "helium", "helium3", "iridium", "magnesite",
              "olivine", "periclasedunite", "quartzpyroxenite", "ruby", "sapphire", "thortveitite",
              # Older goods that planetary mining signals now carry.
              "haematite", "thorium", "uraninite")

# A price this many times its usual median is a state's doing (normal
# spread is ~0.9-1.06x; Boom puts platinum ~4.5x).
HOT_X = 2.0

FRESH_DAYS = 3
STALE_DAYS = 7

# Stations whose market isn't a colony market: depots, carriers, the
# colonisation ship (Spansh lists it as a "Planetary Outpost").
_SKIP_TYPES = {"SpaceConstructionDepot", "PlanetaryConstructionDepot", "FleetCarrier",
               "Space Construction Depot", "Planetary Construction Depot",
               "Drake-Class Carrier", "MegaShip"}


# The journal's internal station types, as the game (and Spansh) name them.
_TYPE_NAMES = {"Bernal": "Ocellus Starport", "Ocellus": "Ocellus Starport", "Orbis": "Orbis Starport",
               "Coriolis": "Coriolis Starport", "Dodec": "Dodec Starport", "Outpost": "Outpost",
               "AsteroidBase": "Asteroid base", "CraterPort": "Planetary Port",
               "CraterOutpost": "Planetary Outpost", "SurfaceStation": "Planetary Port",
               "OnFootSettlement": "Settlement", "MegaShip": "Mega ship"}


def _skip(name: str | None, station_type: str | None) -> bool:
    n = name or ""
    return (station_type or "") in _SKIP_TYPES or "Construction Site:" in n \
        or n.startswith("$EXT_PANEL_ColonisationShip") or n == "System Colonisation Ship"


def load() -> dict:
    try:
        return json.loads(STORE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _save(doc: dict) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    os.replace(tmp, STORE)


def from_market_json(doc: dict) -> dict | None:
    """A Market.json snapshot as a station record (goods on sale, plus what it
    pays for the SELL_WATCH mined goods)."""
    if not doc or doc.get("event") != "Market" or _skip(doc.get("StationName"), doc.get("StationType")):
        return None
    goods, buys = {}, {}
    for it in doc.get("Items") or []:
        stock = int(it.get("Stock") or 0)
        k = commodity_key(it.get("Name"))
        if k in SELL_WATCH and int(it.get("Demand") or 0) > 0:
            buys[k] = {"name": it.get("Name_Localised") or k, "demand": int(it["Demand"]),
                       "price": it.get("SellPrice")}
        if stock > 0:
            goods[commodity_key(it.get("Name"))] = {
                "name": it.get("Name_Localised") or commodity_key(it.get("Name")),
                "supply": stock, "buy": it.get("BuyPrice")}
    return {"station": doc.get("StationName"), "market_id": doc.get("MarketID"), "type": doc.get("StationType"),
            "updated": doc.get("timestamp"), "source": "journal", "goods": goods, "buys": buys}


def _category(name: str | None) -> str | None:
    """'Industrial Materials' (Spansh) and 'Industrial materials' (journal)
    are the same shelf."""
    return name.strip().capitalize() if name and name.strip() else None


def categories_from_market_json(doc: dict) -> dict[str, str]:
    """commodity key -> market category, for every line on the board (the
    game lists ~120 goods, stocked or not)."""
    out = {}
    for it in (doc or {}).get("Items") or []:
        cat = _category(it.get("Category_Localised"))
        if it.get("Name") and cat:
            out[commodity_key(it["Name"])] = cat
    return out


def mean_prices() -> dict[str, dict]:
    """commodity key -> {name, price, at}: the game's galactic average for every
    good seen on a market board, kept because a carrier's board overwrites
    Market.json with only what it trades."""
    return load().get(MEAN_PRICES) or {}


def _mean_prices_from(doc: dict, known: dict) -> dict:
    """The averages on this board that are newer than the ones `known`."""
    at, out = doc.get("timestamp") or "", {}
    for it in doc.get("Items") or []:
        key, price = commodity_key(it.get("Name")), it.get("MeanPrice")
        old = known.get(key) or {}
        if key and isinstance(price, int) and price > 0 and price != old.get("price") and at > (old.get("at") or ""):
            out[key] = {"name": it.get("Name_Localised") or key, "price": price, "at": at}
    return out


def categories_from_spansh(dump_system: dict | None) -> dict[str, str]:
    out = {}
    stations = list((dump_system or {}).get("stations") or [])
    for b in (dump_system or {}).get("bodies") or []:
        stations += b.get("stations") or []
    for s in stations:
        for c in (s.get("market") or {}).get("commodities") or []:
            cat = _category(c.get("category"))
            if c.get("symbol") and cat:
                out[c["symbol"].lower()] = cat
    return out


def capture(journal_dir: Path, systems: set[str]) -> bool:
    """Keep the game's current Market.json if it's for one of `systems` and
    newer than what's stored for that station. True when something changed.
    Any market, anywhere, also teaches the commodity categories and averages."""
    try:
        doc = json.loads((journal_dir / "Market.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return False
    store = load()
    cats = categories_from_market_json(doc)
    known = store.get(CATEGORIES) or {}
    if any(known.get(k) != v for k, v in cats.items()):
        store[CATEGORIES] = known | cats
        _save(store)
    prices = store.get(MEAN_PRICES) or {}
    fresh = _mean_prices_from(doc, prices)
    if fresh:
        store[MEAN_PRICES] = prices | fresh
        _save(store)
    system = doc.get("StarSystem")
    if system not in systems:
        return False
    rec = from_market_json(doc)
    if rec is None:
        return False
    mine = store.setdefault(system, {})
    # A renamed station keeps its MarketID: its old-name snapshot is the same market.
    same = [n for n, r in mine.items() if n == rec["station"]
            or (rec["market_id"] is not None and r.get("market_id") == rec["market_id"])]
    if any((mine[n].get("updated") or "") >= (rec["updated"] or "") for n in same):
        return False
    for n in same:
        del mine[n]
    mine[rec["station"]] = rec
    _save(store)
    return True


def from_spansh(dump_system: dict | None) -> dict[str, dict]:
    """station name -> station record, from a Spansh system dump."""
    if not dump_system:
        return {}
    stations = list(dump_system.get("stations") or [])
    for b in dump_system.get("bodies") or []:
        stations += b.get("stations") or []
    out = {}
    for s in stations:
        m = s.get("market") or {}
        if _skip(s.get("name"), s.get("type")) or not m.get("commodities"):
            continue
        lp = s.get("landingPads")
        out[s["name"]] = {
            "station": s["name"], "market_id": s.get("id"), "type": s.get("type"), "updated": m.get("updateTime") or s.get("updateTime"),
            "source": "spansh", "economies": s.get("economies") or {},
            "pads": {k[0].upper(): int(lp.get(k) or 0) for k in ("large", "medium", "small")} if lp else None,
            "faction": s.get("controllingFaction"), "state": s.get("controllingFactionState") or "None",
            "state_at": s.get("updateTime") or m.get("updateTime"),
            "buys": {(c.get("symbol") or "").lower(): {"name": c.get("name"), "demand": int(c["demand"]),
                                                      "price": c.get("sellPrice")}
                     for c in m["commodities"]
                     if (c.get("symbol") or "").lower() in SELL_WATCH and (c.get("demand") or 0) > 0},
            "goods": {(c.get("symbol") or "").lower(): {"name": c.get("name"), "supply": int(c.get("supply") or 0),
                                                       "buy": c.get("buyPrice")}
                      for c in m["commodities"] if (c.get("supply") or 0) > 0},
        }
    return out


def _age_days(ts: str | None, now: datetime) -> float | None:
    if not ts:
        return None
    try:
        t = datetime.fromisoformat(ts.replace("Z", "+00:00").replace(" ", "T"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return max(0.0, (now - t).total_seconds() / 86400)


def freshness(age: float | None) -> str:
    if age is None:
        return "unknown"
    return "fresh" if age <= FRESH_DAYS else "aging" if age <= STALE_DAYS else "stale"


def largest_pad(pads: dict | None) -> str | None:
    """"L" / "M" / "S" — the biggest ship class that can land; None if unknown."""
    return next((k for k in ("L", "M", "S") if (pads or {}).get(k)), None)


def _ts(t: str | None) -> str:
    """Journal "2026-11-02T13:19:38Z" and Spansh "2026-11-02 13:19:38+00"
    compare as text once they share a separator."""
    return (t or "").replace(" ", "T")


def local(system: str, dump_system: dict | None, stored: dict | None, catalogue: dict,
          buy_list: list[dict] | None = None, now: datetime | None = None,
          docks: list[dict] | None = None, medians: dict[str, int] | None = None) -> dict:
    """Your system's markets against the construction commodities: who sells
    each, how much, how old that word is, the largest pad and the faction
    state (Boom lifts mined-goods prices). `docks` are colonisation_events
    dock records: your own Docked events, newer than Spansh's word.
    `medians` (good name -> usual price, market_model.json buyers) mark a
    price at HOT_X or more as hot; hot platinum means a Boom, even one the
    game hides behind another state (Docked names only one)."""
    now = now or datetime.now(timezone.utc)
    # One market per MarketID: a renamed station (Brittany Nicole -> Hunt
    # Prospect) is the same market, and the newest word carries its name.
    # Snapshots stored before MarketID was kept get theirs from your docks.
    spansh = from_spansh(dump_system)
    mine = (stored or {}).get(system) or {}
    ids = {}
    for d in docks or []:
        if d.get("system") == system and d.get("market_id") is not None and d.get("station"):
            ids[d["station"]] = d["market_id"]
    for r in (*spansh.values(), *mine.values()):
        if r.get("market_id") is not None:
            ids[r["station"]] = r["market_id"]

    def key(name, mid):
        mid = mid if mid is not None else ids.get(name)
        return mid if mid is not None else f"name:{name}"

    merged = {key(r["station"], r.get("market_id")): r for r in spansh.values()}
    for name, rec in mine.items():
        k = key(name, rec.get("market_id"))
        cur = merged.get(k)
        if cur is None or _ts(rec.get("updated")) > _ts(cur.get("updated")):
            # A journal snapshot carries no economies, pads or state; keep Spansh's.
            keep = {f: (cur or {}).get(f) for f in ("economies", "pads", "faction", "state", "state_at")}
            merged[k] = {**rec, **keep, "economies": keep["economies"] or {},
                         "type": (cur or {}).get("type") or _TYPE_NAMES.get(rec.get("type"), rec.get("type")),
                         "buys": rec.get("buys") if "buys" in rec else (cur or {}).get("buys")}
    for d in docks or []:
        rec = merged.get(key(d.get("station"), d.get("market_id")))
        if d.get("system") != system or rec is None:
            continue
        if d.get("pads"):
            rec["pads"] = d["pads"]
        if d.get("faction") and _ts(d.get("timestamp")) >= _ts(rec.get("state_at")):
            rec.update(faction=d["faction"], state=d.get("faction_state") or "None",
                       state_at=d.get("timestamp"), state_source="journal")

    keys = sorted((catalogue.get("commodity_economies") or {}).keys())
    stations = []
    for rec in sorted(merged.values(), key=lambda r: r["station"]):
        age = _age_days(rec.get("updated"), now)
        buys = {}
        for k, b in (rec.get("buys") or {}).items():
            med = (medians or {}).get(b.get("name"))
            x = round(b["price"] / med, 1) if med and b.get("price") else None
            buys[k] = {**b, "x": x, "hot": bool(x and x >= HOT_X)}
        boom_price = (buys.get("platinum") or {}).get("hot", False)
        stations.append({"station": rec["station"], "type": rec.get("type"), "updated": rec.get("updated"),
                         "source": rec["source"], "age_days": None if age is None else round(age, 1),
                         "freshness": freshness(age), "economies": rec.get("economies") or {},
                         "pads": rec.get("pads"), "pad": largest_pad(rec.get("pads")),
                         "faction": rec.get("faction"), "state": rec.get("state"),
                         "state_at": rec.get("state_at"), "state_source": rec.get("state_source") or "spansh",
                         "boom": rec.get("state") == "Boom" or boom_price, "boom_price": boom_price,
                         "buys": buys,
                         "construction": sorted(k for k in rec["goods"] if k in keys),
                         "goods": len(rec["goods"])})
    fresh_of = {s["station"]: s["freshness"] for s in stations}
    pad_of = {s["station"]: s["pad"] for s in stations}

    sellers: dict[str, list[dict]] = {}
    for rec in merged.values():
        for k, g in rec["goods"].items():
            if k in keys:
                sellers.setdefault(k, []).append({"station": rec["station"], "supply": g["supply"],
                                                  "buy": g["buy"], "freshness": fresh_of[rec["station"]],
                                                  "pad": pad_of[rec["station"]]})
    for v in sellers.values():
        v.sort(key=lambda s: -s["supply"])

    # Everything else on the shelves — the trade side of the colony (an
    # Extraction economy's metals and minerals, say).
    cats = ((stored or {}).get(CATEGORIES) or {}) | categories_from_spansh(dump_system)
    other: dict[str, dict] = {}
    for rec in merged.values():
        for k, g in rec["goods"].items():
            if k in keys:
                continue
            o = other.setdefault(k, {"name": g.get("name") or k, "category": cats.get(k) or "Other",
                                     "sellers": []})
            o["sellers"].append({"station": rec["station"], "supply": g["supply"], "buy": g["buy"],
                                 "freshness": fresh_of[rec["station"]], "pad": pad_of[rec["station"]]})
    for o in other.values():
        o["sellers"].sort(key=lambda s: -s["supply"])

    need = {b["key"]: b["amount"] for b in buy_list or []}
    return {
        "stations": stations,
        "sellers": sellers,
        "other": other,
        "covered": len(sellers), "of": len(keys),
        "missing": [k for k in keys if k not in sellers],
        "haul_local_t": sum(n for k, n in need.items() if k in sellers),
        "haul_t": sum(need.values()),
        "fresh_days": FRESH_DAYS, "stale_days": STALE_DAYS,
    }


def sell_prices(markets: dict[str, dict]) -> dict:
    """What your colonies' stations pay for mined goods: system -> local()
    result in, one entry per good out, best price first, each station with
    its pad and state (the Trading tab's Colony prices)."""
    goods: dict[str, dict] = {}
    for system, lm in markets.items():
        for st in lm.get("stations") or []:
            for k, b in (st.get("buys") or {}).items():
                g = goods.setdefault(k, {"key": k, "name": b.get("name") or k, "stations": []})
                g["stations"].append({"system": system, "station": st["station"], "type": st.get("type"),
                                      "pad": st.get("pad"), "state": st.get("state"), "boom": st.get("boom"),
                                      "state_at": st.get("state_at"), "price": b.get("price") or 0,
                                      "demand": b.get("demand") or 0, "x": b.get("x"), "hot": b.get("hot"),
                                      "freshness": st.get("freshness"), "age_days": st.get("age_days"),
                                      "updated": st.get("updated")})
    for g in goods.values():
        g["stations"].sort(key=lambda r: -r["price"])
        g["best"] = g["stations"][0]["price"]
        g["hot"] = any(r["hot"] for r in g["stations"])
    return {"systems": sorted(markets), "goods": sorted(goods.values(), key=lambda g: -g["best"])}


def dividends(voucher_log: list[dict], colonisation_log: list[dict]) -> dict:
    """Trade dividends cashed since your first claim."""
    claims = [r["timestamp"] for r in colonisation_log if r.get("kind") == "claim" and r.get("timestamp")]
    if not claims:
        return {"total": 0, "count": 0, "since": None, "payouts": []}
    since = min(claims)
    pays = [{"timestamp": v["timestamp"], "amount": int(v.get("amount") or 0),
             "system": v.get("system"), "station": v.get("station")}
            for v in voucher_log if v.get("type") == "trade" and (v.get("timestamp") or "") >= since]
    return {"total": sum(p["amount"] for p in pays), "count": len(pays), "since": since,
            "payouts": sorted(pays, key=lambda p: p["timestamp"], reverse=True)}
