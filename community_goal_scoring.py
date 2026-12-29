"""community_goal_scoring.py — cross-references activity against Community
Goals you joined, by system + station + time window.

Pure functions over already-parsed data (community_goals dict from
parser.py's CommunityGoalJoin/CommunityGoal/CommunityGoalReward handling).
Same system+station+time-window match trading_scoring.tag_community_goals()
already uses for trades — this is the generic form, also used for organic
(exobiology) sales, which the journal ties to a station via MarketID the
same way a trade is (see parser.py's SellOrganicData handling).

A CG your journal never recorded at all (joined on another commander, or
outside this journal's history) simply can't be matched — never guessed.
"""
from __future__ import annotations


def _windows(community_goals: dict) -> list[tuple]:
    out = []
    for cg in community_goals.values():
        if not cg.get("system") or not cg.get("market"):
            continue
        end = cg.get("expiry") or cg.get("reward_at") or "9999"
        out.append((cg.get("system"), cg.get("market"), cg.get("joined_at") or "", end, cg))
    return out


def match(system: str | None, station: str | None, timestamp: str | None,
          community_goals: dict) -> dict | None:
    """The CG (a {"cgid", "name"} dict) whose system+station+active-window
    covers this activity, or None. At most one match — system+station+time
    together are specific enough that two active CGs colliding on all three
    would be exceptional."""
    if not system or not station:
        return None
    ts = timestamp or ""
    for sys_name, market, start, end, cg in _windows(community_goals):
        if system == sys_name and station == market and start <= ts <= end:
            return {"cgid": cg.get("cgid"), "name": cg.get("name")}
    return None


def organic_sale_totals(sales: list[dict], community_goals: dict) -> dict:
    """cgid -> {"name", "sale_count", "total_earnings"} for organic
    (exobiology) sales matching a joined CG's system+station+window."""
    totals: dict = {}
    for s in sales:
        if s.get("kind") != "organic":
            continue
        cg = match(s.get("system"), s.get("station"), s.get("timestamp"), community_goals)
        if not cg:
            continue
        entry = totals.setdefault(cg["cgid"], {"name": cg["name"], "sale_count": 0, "total_earnings": 0})
        entry["sale_count"] += 1
        entry["total_earnings"] += s.get("earnings") or 0
    return totals


def trade_totals(trading_log: list[dict], community_goals: dict) -> dict:
    """cgid -> what you actually hauled in, from MarketSell deliveries matching
    a joined CG's system+station+window.

    Counts **sells only, gross**. A delivery is a sale at the CG's market; the
    purchase that stocked your hold happened somewhere else entirely and is not
    a contribution to anything. Counting gross rather than FIFO-matching also
    means a CG you fed with *mined* cargo still shows its tonnage — there's no
    purchase to pair such a delivery with, so a round-trip view would report
    nothing at all for it.

    `profit`/`profit_units` come from FIFO round trips instead, and are the one
    figure here that can be incomplete: profit is only knowable for units this
    log also saw you buy. When profit_units < units the remainder was mined,
    salvaged, or bought before this journal history starts, and the caller must
    say so rather than presenting `profit` as the whole picture.
    """
    import trading_scoring  # local: trading_scoring has no need of this module

    totals: dict = {}
    for r in trading_log:
        if r.get("kind") != "sell":
            continue
        cg = match(r.get("system"), r.get("station"), r.get("timestamp"), community_goals)
        if not cg:
            continue
        entry = totals.setdefault(cg["cgid"], {
            "name": cg["name"], "delivery_count": 0, "units": 0, "revenue": 0,
            "commodities": [], "first_delivery": None, "last_delivery": None,
            "profit": 0, "profit_units": 0,
        })
        entry["delivery_count"] += 1
        entry["units"] += r.get("count") or 0
        entry["revenue"] += r.get("total") or 0
        commodity = r.get("commodity")
        if commodity and commodity not in entry["commodities"]:
            entry["commodities"].append(commodity)
        ts = r.get("timestamp")
        if ts:
            if entry["first_delivery"] is None or ts < entry["first_delivery"]:
                entry["first_delivery"] = ts
            if entry["last_delivery"] is None or ts > entry["last_delivery"]:
                entry["last_delivery"] = ts

    if totals:
        tagged = trading_scoring.tag_community_goals(
            trading_scoring.round_trips(trading_log), community_goals)
        for t in tagged:
            cg = t.get("community_goal")
            entry = totals.get(cg["cgid"]) if cg else None
            if entry is None:
                continue
            entry["profit"] += t.get("profit") or 0
            entry["profit_units"] += t.get("quantity") or 0

    for entry in totals.values():
        entry["commodities"].sort()
        entry["profit_complete"] = entry["profit_units"] >= entry["units"]

    return totals


# RedeemVoucher Type values (lowercased by parser.py) a combat CG can count.
COMBAT_VOUCHER_TYPES = {"bounty", "combatbond"}


def voucher_totals(voucher_log: list[dict], community_goals: dict) -> dict:
    """cgid -> what you cashed in at a combat CG: RedeemVoucher events (bounty
    vouchers, combat bonds) at its system+station inside its window.

    Split by voucher type, because a CG counts one kind and not the other — a
    "Defeat Criminal Pilots" CG at a war-torn station credited combat bonds
    only, while a bounty claimed at the same counter minutes later added
    nothing. Which type a CG counts is never stated in the journal, so the
    breakdown is kept and the caller checks each against PlayerContribution.

    Combat types only: a codex or trade voucher cashed at a CG's station is
    incidental (an exobiology CG's station is a Vista Genomics counter you'd
    hand codex data in at anyway), never what the CG counts.
    """
    totals: dict = {}
    for v in voucher_log:
        if v.get("type") not in COMBAT_VOUCHER_TYPES:
            continue
        cg = match(v.get("system"), v.get("station"), v.get("timestamp"), community_goals)
        if not cg:
            continue
        entry = totals.setdefault(cg["cgid"], {"name": cg["name"], "by_type": {}})
        t = entry["by_type"].setdefault(v["type"], {"count": 0, "amount": 0})
        t["count"] += 1
        t["amount"] += v.get("amount") or 0
    return totals


def mission_totals(mission_log: list[dict], community_goals: dict) -> dict:
    """cgid -> missions you took at a CG's market and completed inside its
    window (e.g. an evacuation CG's passenger runs).

    The CG credits the larger of the reward offered at acceptance and the one
    MissionCompleted paid: a late-delivery cut lowers the payout but not the
    contribution, while a bonus paid on top raises both. Confirmed against a
    live evacuation CG, whose PlayerContribution stepped by exactly that per
    mission across 27 runs. `credited` is that figure (for the tally);
    `offered` and `paid` are kept alongside it.

    Missions with no credits and no passengers are skipped — the donation
    missions a CG station also hands out pay in reputation, so they could
    never be what a credit- or passenger-counted CG tallies.
    """
    accepted = {m.get("mission_id"): m for m in mission_log
                if m.get("kind") == "accepted" and m.get("mission_id") is not None}
    totals: dict = {}
    for m in mission_log:
        if m.get("kind") != "completed":
            continue
        a = accepted.get(m.get("mission_id"))
        if not a:
            continue
        cg = match(a.get("system"), a.get("station"), m.get("timestamp"), community_goals)
        if not cg:
            continue
        offered = a.get("reward") or 0
        paid = m.get("reward") or 0
        if not offered and not paid and not a.get("passenger_count"):
            continue
        entry = totals.setdefault(cg["cgid"], {
            "name": cg["name"], "mission_count": 0, "credited": 0, "offered": 0,
            "paid": 0, "passengers": 0, "categories": [],
        })
        entry["mission_count"] += 1
        entry["credited"] += max(offered, paid)
        entry["offered"] += offered
        entry["paid"] += paid
        entry["passengers"] += a.get("passenger_count") or 0
        cat = a.get("category")
        if cat and cat not in entry["categories"]:
            entry["categories"].append(cat)
    for entry in totals.values():
        entry["categories"].sort()
    return totals
