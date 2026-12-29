"""trading_scoring.py — derived stats over a parsed trading_log.

Pure functions over already-structured records (from trading_events.py), not
raw journal dicts — same split as mining_scoring.py/combat_scoring.py.

The journal marks no boundary between one "trade run" and the next — there's
no event for "cargo hold emptied" or "run complete". round_trips() gets as
close as a journal-only view can: for each commodity, FIFO-match buys against
later sells (oldest unsold units close first). A buy with no matching sale
yet — still in the hold, or sold to a black market/mission that isn't a plain
MarketSell — is left unmatched and excluded from profit, not guessed at.
"""
from __future__ import annotations

from collections import defaultdict

import trading_reference


def round_trips(log: list[dict]) -> list[dict]:
    """FIFO-pair buys and sells within each commodity. Expects `log` already
    in chronological order, same as parser.py produces it."""
    buys_by_commodity: dict[str, list[dict]] = defaultdict(list)
    trips: list[dict] = []

    for r in log:
        commodity = r.get("commodity")
        if not commodity:
            continue

        if r.get("kind") == "buy":
            buys_by_commodity[commodity].append({
                "remaining": r.get("count") or 0,
                "unit_price": r.get("unit_price") or 0,
                "system": r.get("system"),
                "station": r.get("station"),
                "timestamp": r.get("timestamp"),
            })

        elif r.get("kind") == "sell":
            remaining_to_sell = r.get("count") or 0
            queue = buys_by_commodity[commodity]
            while remaining_to_sell > 0 and queue:
                buy = queue[0]
                matched = min(buy["remaining"], remaining_to_sell)
                if matched <= 0:
                    break
                trips.append({
                    "commodity": commodity,
                    "quantity": matched,
                    "buy_system": buy["system"],
                    "buy_station": buy["station"],
                    "sell_system": r.get("system"),
                    "sell_station": r.get("station"),
                    "buy_unit_price": buy["unit_price"],
                    "sell_unit_price": r.get("unit_price") or 0,
                    "profit": matched * ((r.get("unit_price") or 0) - buy["unit_price"]),
                    "bought_at": buy["timestamp"],
                    "sold_at": r.get("timestamp"),
                })
                buy["remaining"] -= matched
                remaining_to_sell -= matched
                if buy["remaining"] <= 0:
                    queue.pop(0)

    return trips


def tag_community_goals(trips: list[dict], community_goals: dict) -> list[dict]:
    """Tag each round trip with the Community Goal its sale matches, if any —
    same system + station as a CG you joined, and sold within that CG's
    active window (joined_at through expiry, or reward_at if it paid out
    before expiry). A trip can match at most one CG; system+station+time
    together are specific enough that two active CGs colliding on all three
    would be exceptional. No match leaves `community_goal: None`, never a
    guess — a CG your journal never recorded (joined on another commander,
    or before this journal history starts) simply can't be attributed."""
    windows = []
    for cg in community_goals.values():
        if not cg.get("system") or not cg.get("market"):
            continue
        end = cg.get("expiry") or cg.get("reward_at") or "9999"
        windows.append((cg.get("system"), cg.get("market"), cg.get("joined_at") or "", end, cg))

    out = []
    for t in trips:
        t = dict(t)
        t["community_goal"] = None
        sold_at = t.get("sold_at") or ""
        for sys_name, market, start, end, cg in windows:
            if (t.get("sell_system") == sys_name and t.get("sell_station") == market
                    and start <= sold_at <= end):
                t["community_goal"] = {"cgid": cg.get("cgid"), "name": cg.get("name")}
                break
        out.append(t)
    return out


def repeated_routes(log: list[dict], min_repeats: int = 2) -> list[dict]:
    """Buy/sell system pairs this commander has profitably round-tripped more
    than once — the closest a journal-only view gets to 'known-good route'
    without any live market data. A pair traded only once, or one whose
    total profit isn't positive, is not a route worth resurfacing."""
    trips = round_trips(log)
    by_pair: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for t in trips:
        if t["buy_system"] and t["sell_system"]:
            by_pair[(t["buy_system"], t["sell_system"])].append(t)

    routes: list[dict] = []
    for (buy_system, sell_system), pair_trips in by_pair.items():
        if len(pair_trips) < min_repeats:
            continue
        total_profit = sum(t["profit"] for t in pair_trips)
        if total_profit <= 0:
            continue
        total_quantity = sum(t["quantity"] for t in pair_trips)
        routes.append({
            "buy_system": buy_system,
            "sell_system": sell_system,
            "trips": len(pair_trips),
            "total_profit": total_profit,
            "total_quantity": total_quantity,
            "avg_margin_per_unit": (total_profit / total_quantity) if total_quantity else None,
            "commodities": sorted({t["commodity"] for t in pair_trips}),
        })

    routes.sort(key=lambda r: r["total_profit"], reverse=True)
    return routes


def community_goal_totals(tagged_trips: list[dict]) -> dict:
    """Quantity/profit rolled up per CG, from trips already run through
    tag_community_goals()."""
    totals: dict = {}
    for t in tagged_trips:
        cg = t.get("community_goal")
        if not cg:
            continue
        entry = totals.setdefault(cg["cgid"], {"name": cg["name"], "quantity": 0, "profit": 0})
        entry["quantity"] += t["quantity"]
        entry["profit"] += t["profit"]
    return totals


def _venue_rollup(venues: dict) -> list[dict]:
    """(system, station) buckets sorted by units, biggest first."""
    rows = [
        {"system": sys_name, "station": station, "units": v["units"],
         "total": v["total"], "trades": v["trades"],
         "best_price": v["best_price"], "worst_price": v["worst_price"]}
        for (sys_name, station), v in venues.items()
    ]
    rows.sort(key=lambda r: r["units"], reverse=True)
    return rows


def ore_ledger(log: list[dict], include_all: bool = False) -> dict:
    """Per-commodity gross buy/sell totals for high-value ores.

    Deliberately *not* round_trips(): that FIFO-matches buys against sells and
    drops anything unmatched, which is right for "did this run turn a profit"
    and wrong for "how much tritium have I moved". An ore you mined and sold
    has no buy to match and vanishes from round_trips entirely; an ore you
    bought and are still hauling likewise. This counts every MarketBuy and
    every MarketSell at face value, and reports the two imbalances rather than
    hiding them:

      unsold_units  — bought and not (yet) sold back: in the hold, on the
                      carrier, or burnt as fuel. Tritium's normal state.
      unbought_units — sold without ever buying: mined, salvaged, or handed
                      over by a mission. Not free profit, just uncosted here.

    `net_cr` is sale revenue minus purchase spend over the whole history, so
    for a mined ore it reads as pure revenue and for carrier fuel it reads as
    pure spend. Both are the honest number; neither is a margin.

    include_all=False keeps the ledger to trading_reference's catalog. True
    returns every commodity traded, each row tagged `high_value` — so a
    commodity the catalog doesn't know about is still findable rather than
    silently missing.
    """
    acc: dict[str, dict] = {}

    for r in log:
        raw = r.get("commodity")
        if not raw:
            continue
        canonical = trading_reference.canonical_commodity(raw)
        if canonical is None and not include_all:
            continue

        name = canonical or raw
        entry = acc.get(name)
        if entry is None:
            entry = acc[name] = {
                "commodity": name,
                "category": trading_reference.category_of(canonical) or "Other",
                "high_value": canonical is not None,
                "bought_units": 0, "bought_cost": 0,
                "sold_units": 0, "sold_revenue": 0,
                "buy_trades": 0, "sell_trades": 0,
                "first_traded": None, "last_traded": None,
                "_buy_venues": {}, "_sell_venues": {},
            }

        count = r.get("count") or 0
        unit_price = r.get("unit_price") or 0
        # TotalCost/TotalSale is what the game actually charged; fall back to
        # count × unit only when the journal omitted it.
        total = r.get("total")
        if total is None:
            total = count * unit_price

        ts = r.get("timestamp")
        if ts:
            if entry["first_traded"] is None or ts < entry["first_traded"]:
                entry["first_traded"] = ts
            if entry["last_traded"] is None or ts > entry["last_traded"]:
                entry["last_traded"] = ts

        kind = r.get("kind")
        if kind == "buy":
            entry["bought_units"] += count
            entry["bought_cost"] += total
            entry["buy_trades"] += 1
            venues = entry["_buy_venues"]
        elif kind == "sell":
            entry["sold_units"] += count
            entry["sold_revenue"] += total
            entry["sell_trades"] += 1
            venues = entry["_sell_venues"]
        else:
            continue

        key = (r.get("system"), r.get("station"))
        v = venues.get(key)
        if v is None:
            v = venues[key] = {"units": 0, "total": 0, "trades": 0,
                               "best_price": unit_price, "worst_price": unit_price}
        v["units"] += count
        v["total"] += total
        v["trades"] += 1
        # "Best" is cheapest when buying, dearest when selling.
        if kind == "buy":
            v["best_price"] = min(v["best_price"], unit_price)
            v["worst_price"] = max(v["worst_price"], unit_price)
        else:
            v["best_price"] = max(v["best_price"], unit_price)
            v["worst_price"] = min(v["worst_price"], unit_price)

    rows = []
    for entry in acc.values():
        bought_units, sold_units = entry["bought_units"], entry["sold_units"]
        row = {
            **{k: v for k, v in entry.items() if not k.startswith("_")},
            "avg_buy_price": (entry["bought_cost"] / bought_units) if bought_units else None,
            "avg_sell_price": (entry["sold_revenue"] / sold_units) if sold_units else None,
            "net_cr": entry["sold_revenue"] - entry["bought_cost"],
            "unsold_units": max(0, bought_units - sold_units),
            "unbought_units": max(0, sold_units - bought_units),
            "turnover": entry["bought_cost"] + entry["sold_revenue"],
            "buy_venues": _venue_rollup(entry["_buy_venues"]),
            "sell_venues": _venue_rollup(entry["_sell_venues"]),
        }
        rows.append(row)

    catalog_order = list(trading_reference.HIGH_VALUE_COMMODITIES)
    rows.sort(key=lambda r: (
        -r["turnover"],
        catalog_order.index(r["commodity"]) if r["commodity"] in catalog_order else len(catalog_order),
        r["commodity"],
    ))

    totals = {
        "commodities": len(rows),
        "bought_units": sum(r["bought_units"] for r in rows),
        "bought_cost": sum(r["bought_cost"] for r in rows),
        "sold_units": sum(r["sold_units"] for r in rows),
        "sold_revenue": sum(r["sold_revenue"] for r in rows),
        "buy_trades": sum(r["buy_trades"] for r in rows),
        "sell_trades": sum(r["sell_trades"] for r in rows),
    }
    totals["net_cr"] = totals["sold_revenue"] - totals["bought_cost"]

    return {
        "rows": rows,
        "totals": totals,
        "category_order": trading_reference.CATEGORY_ORDER,
        "include_all": include_all,
    }


def summary(log: list[dict], community_goals: dict | None = None) -> dict:
    trips = round_trips(log)
    if community_goals:
        trips = tag_community_goals(trips, community_goals)
    total_profit = sum(t["profit"] for t in trips)
    total_quantity = sum(t["quantity"] for t in trips)
    out = {
        "total_profit": total_profit,
        "trip_count": len(trips),
        "total_quantity": total_quantity,
        "avg_margin_per_unit": (total_profit / total_quantity) if total_quantity else None,
        "round_trips": trips,
    }
    if community_goals:
        out["community_goal_totals"] = community_goal_totals(trips)
    return out
