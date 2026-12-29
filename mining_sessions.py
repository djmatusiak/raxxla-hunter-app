"""mining_sessions.py — groups the mining log into sessions and follows the ore
out again: what you refined, what you sold it for, and what you burned as fuel.

Pure functions over already-structured records (mining_log from
mining_events.py, trading_log from trading_events.py, fuel deposits from
carrier_fuel.py), same split as mining_scoring.py — no journal I/O.

WHAT A SESSION IS
-----------------
The journal marks no boundary between one mining trip and the next. There is no
"started mining" event. What it does state is where you are: a
``SupercruiseExit`` with ``BodyType: PlanetaryRing`` is the only journal
statement that you are *in* a ring, and parser.py rides that onto every mining
event as ``ring``.

So a session is **contiguous activity in one ring**, split when the ring changes
or when mining stops for longer than ``gap_minutes``. The gap matters because a
real session is not continuous: you fill the hold, fly to the carrier, unload,
and come back — the author's own logs show 8–12 minute round trips inside what any
player would call one session. A threshold below that shatters one trip into
dozens of fragments; the default of 45 minutes keeps the unload runs together
while still splitting "came back the next evening" into its own session.

FOLLOWING THE ORE OUT
---------------------
Tonnage mined is only half the question — the other half is what became of it.
Ore leaves your hold three ways the journal records:

  ``MarketSell``           sold, with revenue
  ``CarrierDepositFuel``   tritium burned as carrier fuel — no revenue at all
  ``Died``                 lost with the ship (or SRV) it was aboard

Ore that meets none of these gets no fate at all: the journal can't tell ore
still aboard from ore gone some way it doesn't record.

This module runs one **FIFO inventory per commodity** over sources (mining, and
purchases from the trading log) and sinks (sales, fuel deposits), in
chronological order, and attributes each disposal back to the lot it drew from.
A sale that draws on a mined lot credits that session's revenue; a sale that
draws on a *purchased* lot credits nothing to mining, which is what stops a
haul-trader's tritium runs from being counted as mining income.

Each lot also knows *where* it is — aboard (ship or SRV) or in the carrier's
cargo — from ``CargoTransfer``: ``tocarrier`` moves the oldest aboard tonnage
of that commodity to the carrier, ``toship`` moves the oldest carrier tonnage
back. A ``toship`` with nothing of that commodity in the carrier is the Rhino
unloading into the ship (the event doesn't say which), and changes nothing,
since ship and SRV are both "aboard". A death writes off everything aboard and
leaves carrier cargo alone. The author's 2026-12-18 Synuefai session is the case: 206 t
of monazite in the hold, a ``Died`` nine minutes later, and without this the
next session's sale was credited 206 t to the dead session.

The loss is capped at what the hold actually held: parser.py stamps each death
with the ship's last ``Cargo`` count. That cap matters — the model keeps ore it
never saw leave (no recorded fate) "aboard" indefinitely, and 15 of the author's 18
deaths came with an empty hold; uncapped, those phantom lots were written off
as losses. Within the cap the newest aboard lots go first: the hold holds the
latest cargo. A death with no count on record loses nothing.

Sales and fuel draw aboard lots first, then carrier lots (a transfer the log
missed). Where it runs out of lots to draw from it says so (``unattributed_*``)
rather than inventing a source.

VALUING FUEL
------------
Tritium burned as carrier fuel earns nothing, so counting only revenue makes a
tritium session look worthless — which is backwards, since not having to buy the
stuff is the entire point of mining it. It's valued instead at **avoided cost**:
what that tonnage would have cost at the price you actually pay for tritium,
taken as the tonnage-weighted mean of your own purchases.

That basis is reported alongside the number (``fuel_value_basis``) because it
can span a wide range — the author has paid 2,565/t at a carrier and 53,416/t at a
station, a 20× spread — so the valuation is a reasonable midpoint, never a
precise figure, and the caller must show its range. With no purchases on record
there is no basis at all and the value is None, not zero.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime

import trading_reference

DEFAULT_GAP_MINUTES = 45

# One MiningRefined event is one ton into the hold — the journal states no
# quantity because there is never more than one.
TONS_PER_REFINED = 1

# Carrier fuel is always tritium; CarrierDepositFuel names no commodity.
FUEL_COMMODITY = "Tritium"


def _canon(name: str | None) -> str | None:
    """One commodity, one inventory. Essential here rather than cosmetic: a
    MiningRefined states "Tritium" (its Type_Localised) while a MarketBuy of the
    same stuff states "tritium" (a bare Type, no localised name). Left
    unnormalised those are two separate FIFO pools, and every fuel deposit would
    draw only on mined tonnage — charging 20,000 t of bought-and-burned tritium
    to sessions that mined 1,457. See trading_reference.canonical_commodity."""
    if not name:
        return None
    return trading_reference.canonical_commodity(name) or name


def _parse_ts(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None


def _minutes_between(a: str | None, b: str | None) -> float | None:
    ta, tb = _parse_ts(a), _parse_ts(b)
    if ta is None or tb is None:
        return None
    return (tb - ta).total_seconds() / 60.0


def _same_place(a: dict, b: dict) -> bool:
    """A ring change always splits. Rhino surface sessions never have a ring
    at all, so a body change is the same kind of split one level down —
    checked before falling back to system. An *unknown* location never splits
    on its own — a journal that started mid-session, or a drop the log
    didn't catch, would otherwise fragment one real session into pieces on
    missing data alone."""
    ring_a, ring_b = a.get("ring"), b.get("ring")
    if ring_a and ring_b:
        return ring_a == ring_b
    body_a, body_b = a.get("surface_body"), b.get("surface_body")
    if body_a and body_b:
        return body_a == body_b
    sys_a, sys_b = a.get("system"), b.get("system")
    if sys_a and sys_b:
        return sys_a == sys_b
    return True


def sessionize(mining_log: list[dict], gap_minutes: float = DEFAULT_GAP_MINUTES) -> list[list[dict]]:
    """Group a chronological mining log into runs of records belonging to one
    session. Returns groups of records, not summaries — see summarize_session."""
    groups: list[list[dict]] = []
    current: list[dict] = []
    for r in mining_log:
        if not current:
            current = [r]
            continue
        previous = current[-1]
        gap = _minutes_between(previous.get("timestamp"), r.get("timestamp"))
        split = (not _same_place(previous, r)) or (gap is not None and gap > gap_minutes)
        if split:
            groups.append(current)
            current = [r]
        else:
            current.append(r)
    if current:
        groups.append(current)
    return groups


def summarize_session(records: list[dict], index: int = 0) -> dict:
    """Tallies for one group of mining records."""
    prospected = [r for r in records if r.get("kind") == "prospected"]
    # Same definition mining_scoring.prospecting_hit_rate uses: Low-content
    # rocks are the ones a prospector limpet earns its keep by letting you skip.
    # Missing content counts toward the total but never toward hits.
    hits = sum(1 for r in prospected
               if r.get("content") and "low" not in r["content"].lower())

    refined: dict[str, int] = defaultdict(int)
    for r in records:
        if r.get("kind") == "refined" and r.get("commodity"):
            refined[r["commodity"]] += TONS_PER_REFINED

    drones: dict[str, int] = defaultdict(int)
    for r in records:
        if r.get("kind") == "drone_launched" and r.get("drone_type"):
            drones[r["drone_type"]] += 1

    # Rhino surface sessions: raw engineering materials the scanner scooped
    # up alongside the refined ore tallied above. Ring sessions never
    # produce these records at all.
    # A rig hands them over one at a time as it refines. Shooting a rock or a
    # crystal gives three at once. Every pickup in the author's journals fits (1,033
    # singles, each within 5 s of refined ore; the threes were nowhere near any).
    raw_materials: dict[str, int] = defaultdict(int)
    rock_materials: dict[str, int] = defaultdict(int)
    for r in records:
        if r.get("kind") == "material_collected" and r.get("name"):
            raw_materials[r["name"]] += r.get("count") or 0
            if (r.get("count") or 0) > 1:
                rock_materials[r["name"]] += r["count"]

    # What the rocks offered, whether or not you took it — the honest read on a
    # ring's composition, which the refined tally alone can't give (you skip
    # what you don't want).
    seen: dict[str, int] = defaultdict(int)
    for r in prospected:
        for m in r.get("materials") or []:
            if m.get("name"):
                seen[m["name"]] += 1

    started_at = records[0].get("timestamp") if records else None
    ended_at = records[-1].get("timestamp") if records else None
    ring = next((r.get("ring") for r in records if r.get("ring")), None)
    body = next((r.get("surface_body") for r in records if r.get("surface_body")), None)
    system = next((r.get("system") for r in records if r.get("system")), None)
    total_tons = sum(refined.values())
    duration = _minutes_between(started_at, ended_at)

    return {
        "index": index,
        "system": system,
        "ring": ring,
        # None for every ordinary ring session — only set for Rhino surface
        # mining, which has no ring to report instead.
        "body": body,
        "surface": ring is None and body is not None,
        # The Rhino was out. `surface` alone can't say so: limpets collecting
        # salvage near a planet have a body and no ring too.
        "rhino": any(r.get("kind") in ("srv_deployed", "srv_recovered", "material_collected")
                     for r in records),
        "raw_materials": dict(raw_materials),
        "rock_materials": dict(rock_materials),     # the part of raw_materials that no rig dug up
        # Nothing prospected, cracked or refined — only limpets launched. That's
        # collection limpets doing salvage or cargo recovery, not mining, and
        # the author's log has six such groups (144 limpets at Synuefe EU-Q c21-10 with
        # not one asteroid touched). Flagged rather than dropped: they are real
        # journal activity, just not mining, and hiding them silently would make
        # the limpet totals impossible to reconcile.
        "limpet_only": not prospected and not refined
                       and not any(r.get("kind") == "cracked" for r in records),
        "started_at": started_at,
        "ended_at": ended_at,
        "duration_minutes": duration,
        "prospected": len(prospected),
        "prospect_hits": hits,
        "hit_rate": (hits / len(prospected)) if prospected else None,
        "cracked": sum(1 for r in records if r.get("kind") == "cracked"),
        "tons": total_tons,
        "tons_by_commodity": dict(refined),
        "commodities": sorted(refined),
        "tons_per_hour": (total_tons / (duration / 60)) if duration else None,
        "limpets": dict(drones),
        "limpets_total": sum(drones.values()),
        "materials_seen": dict(sorted(seen.items(), key=lambda kv: -kv[1])),
        "event_count": len(records),
        # Filled in by _attribute_disposals.
        "sold_tons": 0, "sold_value": 0, "fuel_tons": 0, "lost_tons": 0, "fuel_value": None,
        "unsold_tons": 0, "sold_by_commodity": {}, "sale_venues": [],
    }


def _purchase_price_basis(trading_log: list[dict], commodity: str) -> dict | None:
    """Tonnage-weighted mean of what you've paid for `commodity`, plus the range
    it spans — see the module docstring on why the range must travel with it."""
    units = cost = 0
    prices: list[int] = []
    for r in trading_log:
        if r.get("kind") != "buy" or _canon(r.get("commodity")) != commodity:
            continue
        count = r.get("count") or 0
        total = r.get("total")
        if total is None:
            total = count * (r.get("unit_price") or 0)
        units += count
        cost += total
        if r.get("unit_price"):
            prices.append(r["unit_price"])
    if not units or not prices:
        return None
    return {
        "commodity": commodity,
        "unit_price": cost / units,
        "min_price": min(prices),
        "max_price": max(prices),
        "purchases": len(prices),
        "units": units,
        "source": "weighted_mean_of_your_own_purchases",
    }


def _move(queue: list[dict], amount: int, src: str, dst: str) -> None:
    """Relocate the oldest `amount` tons at `src` to `dst`, splitting a lot
    where the transfer ends inside it, so queue order (FIFO) is untouched."""
    i = 0
    while amount > 0 and i < len(queue):
        lot = queue[i]
        if lot["loc"] == src and lot["remaining"] > 0:
            take = min(lot["remaining"], amount)
            if take < lot["remaining"]:
                queue.insert(i + 1, {**lot, "remaining": lot["remaining"] - take})
                lot["remaining"] = take
            lot["loc"] = dst
            amount -= take
        i += 1


def _attribute_disposals(sessions: list[dict], mining_log: list[dict],
                         trading_log: list[dict], fuel_deposits: list[dict],
                         session_of: dict, transfers: list[dict] | None = None,
                         deaths: list[dict] | None = None,
                         labels: dict[int, str] | None = None) -> tuple[dict, dict]:
    """Run the per-commodity FIFO inventory described in the module docstring,
    crediting each disposal back to the session that mined the tonnage.

    `labels` ({index in mining_log: any label}) follows chosen tons the same way
    and returns them totalled per label: deposit_ore.py's deposits."""
    labels = labels or {}
    by_label: dict[str, dict] = {}
    for i, label in labels.items():
        t = by_label.setdefault(label, {"tons": 0, "tons_by_commodity": {}, "sold_tons": 0, "sold_value": 0,
                                        "fuel_tons": 0, "lost_tons": 0})
        name = mining_log[i]["commodity"]
        t["tons"] += TONS_PER_REFINED
        t["tons_by_commodity"][name] = t["tons_by_commodity"].get(name, 0) + TONS_PER_REFINED

    # Order within one second: sources, then transfers, then sinks, then a
    # death — a ton refined and sold in the same second was mined first.
    events: list[tuple] = []
    for i, r in enumerate(mining_log):
        if r.get("kind") == "refined" and r.get("commodity") and r.get("timestamp"):
            events.append((r["timestamp"], 0, "mined", _canon(r["commodity"]), TONS_PER_REFINED, r, i))
    for r in trading_log:
        if not r.get("timestamp") or not r.get("commodity"):
            continue
        commodity = _canon(r["commodity"])
        if r.get("kind") == "buy":
            events.append((r["timestamp"], 0, "bought", commodity, r.get("count") or 0, r, -1))
        elif r.get("kind") == "sell":
            events.append((r["timestamp"], 2, "sold", commodity, r.get("count") or 0, r, -1))
    for r in fuel_deposits:
        if r.get("timestamp"):
            events.append((r["timestamp"], 2, "fuel", FUEL_COMMODITY, r.get("amount") or 0, r, -1))
    for r in transfers or []:
        if r.get("timestamp") and r.get("commodity") and r.get("direction") in ("tocarrier", "toship"):
            events.append((r["timestamp"], 1, r["direction"], _canon(r["commodity"]), r.get("count") or 0, r, -1))
    for r in deaths or []:
        if r.get("timestamp") and r.get("aboard"):
            events.append((r["timestamp"], 3, "died", None, r["aboard"], r, -1))
    events.sort(key=lambda e: (e[0], e[1]))

    # Keyed case-free: a commodity outside the catalog arrives as "Thortveitite"
    # from MiningRefined and "thortveitite" from CargoTransfer.
    key = trading_reference.commodity_key
    lots: dict[str, list[dict]] = defaultdict(list)
    totals = {
        "sold_tons": 0, "sold_value": 0, "fuel_tons": 0, "lost_tons": 0,
        "unattributed_sold_tons": 0, "unattributed_fuel_tons": 0,
        "purchased_tons_sold": 0,
    }
    sale_venues: dict[int, dict] = defaultdict(dict)

    for seq, (ts, _order, kind, commodity, amount, rec, log_index) in enumerate(events):
        if amount <= 0:
            continue

        if kind == "mined":
            lots[key(commodity)].append({"remaining": amount, "session": session_of.get(log_index), "loc": "aboard", "seq": seq,
                                         "label": by_label.get(labels.get(log_index))})
            continue
        if kind == "bought":
            lots[key(commodity)].append({"remaining": amount, "session": None, "loc": "aboard", "seq": seq})
            continue
        if kind == "tocarrier":
            _move(lots[key(commodity)], amount, "aboard", "carrier")
            continue
        if kind == "toship":
            _move(lots[key(commodity)], amount, "carrier", "aboard")
            continue
        if kind == "died":
            # `amount` is the hold's last stated tonnage: lose up to that much,
            # newest aboard lots first, across every commodity.
            aboard = [(i, lot) for queue in lots.values() for i, lot in enumerate(queue)
                      if lot["loc"] == "aboard" and lot["remaining"] > 0]
            aboard.sort(key=lambda p: p[1]["seq"], reverse=True)
            for _, lot in aboard:
                if amount <= 0:
                    break
                take = min(lot["remaining"], amount)
                if lot["session"] is not None:
                    lot["session"]["lost_tons"] += take
                    totals["lost_tons"] += take
                if lot.get("label"):
                    lot["label"]["lost_tons"] += take
                lot["remaining"] -= take
                amount -= take
            for queue in lots.values():
                queue[:] = [lot for lot in queue if lot["remaining"] > 0]
            continue

        # A sink: draw FIFO, aboard first, then carrier stock (a transfer the
        # log didn't show).
        remaining = amount
        unit_price = rec.get("unit_price") or 0
        queue = lots[key(commodity)]
        for loc in ("aboard", "carrier"):
            for lot in queue:
                if remaining <= 0:
                    break
                if lot["loc"] != loc or lot["remaining"] <= 0:
                    continue
                take = min(lot["remaining"], remaining)
                session = lot["session"]
                if session is None:
                    if kind == "sold":
                        totals["purchased_tons_sold"] += take
                elif kind == "sold":
                    session["sold_tons"] += take
                    value = take * unit_price
                    session["sold_value"] += value
                    session["sold_by_commodity"][commodity] = (
                        session["sold_by_commodity"].get(commodity, 0) + take)
                    totals["sold_tons"] += take
                    totals["sold_value"] += value
                    venue_key = (rec.get("system"), rec.get("station"))
                    venue = sale_venues[id(session)].setdefault(
                        venue_key, {"system": venue_key[0], "station": venue_key[1], "tons": 0, "value": 0})
                    venue["tons"] += take
                    venue["value"] += value
                else:  # fuel
                    session["fuel_tons"] += take
                    totals["fuel_tons"] += take
                if lot.get("label"):
                    lot["label"]["sold_tons" if kind == "sold" else "fuel_tons"] += take
                    if kind == "sold":
                        lot["label"]["sold_value"] += take * unit_price
                lot["remaining"] -= take
                remaining -= take
        queue[:] = [lot for lot in queue if lot["remaining"] > 0]

        if remaining > 0:
            # Nothing left on hand to draw from: cargo bought before this
            # journal history starts, or moved in a way the log doesn't show.
            # Counted separately, never charged to a session that didn't mine it.
            if kind == "sold":
                totals["unattributed_sold_tons"] += remaining
            else:
                totals["unattributed_fuel_tons"] += remaining

    for session in sessions:
        venues = list(sale_venues.get(id(session), {}).values())
        venues.sort(key=lambda v: v["tons"], reverse=True)
        session["sale_venues"] = venues
        session["unsold_tons"] = max(0, session["tons"] - session["sold_tons"]
                                     - session["fuel_tons"] - session["lost_tons"])

    return totals, by_label


def build(mining_log: list[dict], trading_log: list[dict] | None = None,
          fuel_deposits: list[dict] | None = None,
          gap_minutes: float = DEFAULT_GAP_MINUTES,
          transfers: list[dict] | None = None,
          deaths: list[str] | None = None,
          labels: dict[int, str] | None = None) -> dict:
    """Sessions newest-first, with the ore followed out to sales and fuel.

    `fuel_deposits` are `{timestamp, amount}` records — carrier_fuel.py's
    `deposit` kind, which is the journal's only statement that tritium left
    your hold to become carrier fuel. `transfers` are parser.py's
    ``cargo_transfers`` ({timestamp, commodity, count, direction}); `deaths`
    are ``{timestamp, aboard}`` — a ship/SRV death and the hold's last tonnage. Both are optional: without them every lot is
    simply aboard and nothing is ever lost. `labels` tags single refined records,
    by index in `mining_log`; `by_label` in the result says what came of them.
    """
    trading_log = trading_log or []
    fuel_deposits = fuel_deposits or []

    groups = sessionize(mining_log, gap_minutes)
    sessions = [summarize_session(g, i) for i, g in enumerate(groups)]

    # Which session each refined record belongs to, by its index in mining_log —
    # the link the FIFO pass needs to credit a sale back to the right run.
    session_of: dict[int, dict] = {}
    position = 0
    for group, session in zip(groups, sessions):
        # Sessions are contiguous runs of mining_log, so this half-open range
        # is the exact slice of /api/mining/log behind a session — what the
        # tab shows as raw events when a session card is expanded.
        session["log_range"] = [position, position + len(group)]
        for _ in group:
            session_of[position] = session
            position += 1

    totals, by_label = _attribute_disposals(sessions, mining_log, trading_log, fuel_deposits, session_of,
                                            transfers, deaths, labels)

    basis = _purchase_price_basis(trading_log, FUEL_COMMODITY)
    for session in sessions:
        session["fuel_value"] = (
            round(session["fuel_tons"] * basis["unit_price"]) if basis and session["fuel_tons"]
            else (0 if basis else None))
        session["total_value"] = session["sold_value"] + (session["fuel_value"] or 0)
    for t in by_label.values():
        t["fuel_value"] = round(t["fuel_tons"] * basis["unit_price"]) if basis else 0
        t["total_value"] = t["sold_value"] + t["fuel_value"]
        t["unsold_tons"] = max(0, t["tons"] - t["sold_tons"] - t["fuel_tons"] - t["lost_tons"])

    # Every headline figure counts mining sessions only — a rate per hour that
    # included salvage runs where no asteroid was touched would understate the
    # mining itself.
    mining_sessions_only = [s for s in sessions if not s["limpet_only"]]
    tons_total = sum(s["tons"] for s in mining_sessions_only)
    prospected_total = sum(s["prospected"] for s in mining_sessions_only)
    hits_total = sum(s["prospect_hits"] for s in mining_sessions_only)
    minutes_total = sum(s["duration_minutes"] or 0 for s in mining_sessions_only)

    overview = {
        "sessions": len(mining_sessions_only),
        "limpet_only_sessions": len(sessions) - len(mining_sessions_only),
        "tons": tons_total,
        "minutes": minutes_total,
        "tons_per_hour": (tons_total / (minutes_total / 60)) if minutes_total else None,
        "prospected": prospected_total,
        "prospect_hits": hits_total,
        "hit_rate": (hits_total / prospected_total) if prospected_total else None,
        "cracked": sum(s["cracked"] for s in mining_sessions_only),
        "limpets": sum(s["limpets_total"] for s in mining_sessions_only),
        "limpet_only_limpets": sum(s["limpets_total"] for s in sessions if s["limpet_only"]),
        "rings": len({s["ring"] for s in mining_sessions_only if s["ring"]}),
        "surface_sites": len({s["body"] for s in mining_sessions_only if s["surface"]}),
        "systems": len({s["system"] for s in mining_sessions_only if s["system"]}),
        "sold_tons": totals["sold_tons"],
        "sold_value": totals["sold_value"],
        "fuel_tons": totals["fuel_tons"],
        "lost_tons": totals["lost_tons"],
        "fuel_value": round(totals["fuel_tons"] * basis["unit_price"]) if basis else None,
        "unsold_tons": sum(s["unsold_tons"] for s in mining_sessions_only),
        "unattributed_sold_tons": totals["unattributed_sold_tons"],
        "unattributed_fuel_tons": totals["unattributed_fuel_tons"],
        "purchased_tons_sold": totals["purchased_tons_sold"],
    }
    overview["total_value"] = overview["sold_value"] + (overview["fuel_value"] or 0)
    overview["value_per_hour"] = (
        overview["total_value"] / (minutes_total / 60)) if minutes_total else None

    tons_by_commodity: dict[str, int] = defaultdict(int)
    for s in sessions:
        for commodity, tons in s["tons_by_commodity"].items():
            tons_by_commodity[commodity] += tons
    overview["tons_by_commodity"] = dict(
        sorted(tons_by_commodity.items(), key=lambda kv: -kv[1]))

    sessions.sort(key=lambda s: s["started_at"] or "", reverse=True)
    return {
        "sessions": sessions,
        "overview": overview,
        "by_label": by_label,
        "fuel_value_basis": basis,
        "gap_minutes": gap_minutes,
    }
