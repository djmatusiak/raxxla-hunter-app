"""mining_scoring.py — derived stats over a parsed mining_log / market_sell_log.

Pure functions over already-structured records (from mining_events.py), not
raw journal dicts — testable independently of parsing, same split as
scoring.py/body_value.py are from parser.py's event handling.
"""
from __future__ import annotations

from collections import defaultdict


def tonnage_by_commodity(log: list[dict]) -> dict[str, int]:
    """One MiningRefined event = one ton added to cargo."""
    counts: dict[str, int] = defaultdict(int)
    for r in log:
        if r.get("kind") == "refined" and r.get("commodity"):
            counts[r["commodity"]] += 1
    return dict(counts)


def prospecting_hit_rate(log: list[dict]) -> dict:
    """A 'hit' is a prospected asteroid whose content reads Medium/High —
    Low-content rocks are the ones a prospector limpet earns its keep by
    letting you skip. Missing content data counts toward the total but never
    toward hits, so an unknown never inflates the rate."""
    prospected = [r for r in log if r.get("kind") == "prospected"]
    total = len(prospected)
    hits = sum(1 for r in prospected
               if r.get("content") and "low" not in r["content"].lower())
    return {
        "total": total,
        "hits": hits,
        "rate": (hits / total) if total else None,
    }


def mining_sale_profit(log: list[dict], market_sells: list[dict]) -> dict:
    """Sales of any commodity this commander has personally refined at least
    once, cross-referenced by name. This is an approximation, not a ledger:
    a sale of the same commodity bought elsewhere (or via trading, once that
    tab exists) would also match — there's no journal field that marks a
    unit of cargo as mining- vs. purchase-sourced. Labelled as such wherever
    it's shown."""
    mined_commodities = {r["commodity"] for r in log
                          if r.get("kind") == "refined" and r.get("commodity")}
    total = 0
    by_commodity: dict[str, int] = defaultdict(int)
    for ev in market_sells:
        name = ev.get("commodity")
        if name in mined_commodities:
            by_commodity[name] += ev.get("total_sale") or 0
            total += ev.get("total_sale") or 0
    return {
        "total": total,
        "by_commodity": dict(by_commodity),
        "commodities_considered": sorted(mined_commodities),
    }


def summary(log: list[dict], market_sells: list[dict]) -> dict:
    return {
        "tonnage_by_commodity": tonnage_by_commodity(log),
        "prospecting": prospecting_hit_rate(log),
        "sales": mining_sale_profit(log, market_sells),
    }
