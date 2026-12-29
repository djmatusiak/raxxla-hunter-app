"""trading_events.py — parses MarketBuy/MarketSell journal events into a
structured trading log.

Pure function over a list of raw event dicts, same shape as mining_events.py
and combat_events.py — no journal I/O, no dependency on parser.py's
internals, directly unit-testable with synthetic event dicts.

Neither event carries a station or system name directly — a trade is only
meaningful in-game while docked, so parser.py enriches each raw event with
a `_system` key (its already-tracked `last_jumped_system`), same pattern
CodexEntry/Died use. The station comes from `_station`, resolved by
parser.py from the trade's MarketID against a Market-event lookup built
during its single pass (MarketBuy/MarketSell only ever carry MarketID, not
a name). Tests can set `_system`/`_station` directly without touching
parser.py at all.
"""
from __future__ import annotations

RELEVANT_EVENTS = {"MarketBuy", "MarketSell"}


def parse_events(events: list[dict]) -> list[dict]:
    """Turn raw MarketBuy/MarketSell events (already in journal order, each
    carrying an injected `_system`) into a chronological trading log."""
    log: list[dict] = []
    for ev in events:
        event = ev.get("event")
        ts = ev.get("timestamp")
        system = ev.get("_system")
        station = ev.get("_station")
        commodity = ev.get("Type_Localised") or ev.get("Type")

        if event == "MarketBuy":
            log.append({
                "timestamp": ts,
                "kind": "buy",
                "system": system,
                "station": station,
                "commodity": commodity,
                "count": ev.get("Count"),
                "unit_price": ev.get("BuyPrice"),
                "total": ev.get("TotalCost"),
            })

        elif event == "MarketSell":
            log.append({
                "timestamp": ts,
                "kind": "sell",
                "system": system,
                "station": station,
                "commodity": commodity,
                "count": ev.get("Count"),
                "unit_price": ev.get("SellPrice"),
                "total": ev.get("TotalSale"),
                "avg_price_paid": ev.get("AvgPricePaid"),
                "illegal": bool(ev.get("IllegalGoods")),
                "stolen": bool(ev.get("StolenGoods")),
                "black_market": bool(ev.get("BlackMarket")),
            })

    return log
