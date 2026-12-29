"""carrier_finance.py — where the carrier's money went, and how much is knowable.

Read this before assuming a labelled transaction ledger is possible. It mostly
isn't, and the reason is the same shape as the tritium reserve in
[carrier_fuel.py](carrier_fuel.py): **the journal reports a balance, not a
cashflow.**

What the journal actually gives you:

* ``CarrierStats.Finance`` — a *snapshot* of ``CarrierBalance`` /
  ``ReserveBalance`` / ``AvailableBalance``, written only when you open the
  carrier panel. Two snapshots a fortnight apart give you one number: the net
  change across the whole fortnight.
* ``CarrierBankTransfer`` — your own deposits and withdrawals, stated exactly.
  Genuinely attributable, and rare: **one event** across one real commander's
  entire four-month history.
* ``CarrierCrewServices`` — activating or suspending a service. Attributable
  when present; **absent entirely** from that same history.

What it never gives you:

* **Upkeep.** Charged weekly, with no journal event of any kind. Not one.
* **Market income.** When another commander buys from or sells to your carrier,
  your journal records nothing — the same blind spot that makes the tritium
  reserve underivable.

So a delta between two snapshots is a *window*, not a transaction: a fortnight's
upkeep, some market income and a service change all net into a single figure with
no way to separate them. This module is honest about that. Each ledger row is an
observation window carrying:

* ``net`` — the balance change, which is a fact.
* ``attributed`` — the part explained by logged events, with labels.
* ``unexplained`` — net minus attributed. Also a fact. Upkeep lives in here.
* ``expected_upkeep`` — a *range*, not a figure. Upkeep is a weekly lump and its
  phase is unknown, so a window of W weeks holds either floor(W) or floor(W)+1
  charges. One real 0.39-week window absorbed 51.8M, which no per-week proration
  can produce; prorating would invent precision the journal cannot support.
* ``residual`` — the band the carrier's own unlogged earnings must fall in, once
  a plausible upkeep bill is removed. None when no rate has been stated.

**Why the upkeep rate is a baseline, not a table.** The obvious approach is a
cost table keyed on the activated ``Crew`` list. It was tried and rejected: the
published per-service figures reproduce a *plausible* weekly total, but one real
carrier's cleanest observed debit was 28,850,000 against a table-derived
27,950,000 — a 900,000 gap that no combination of its activated services closed.
Shipping a table that's confidently wrong is worse than asking. The rate is
visible on the in-game carrier finance panel, so you state it once and every
window after that is costed exactly — same contract as the tritium baseline.

Three functions, in the order parser.py and app.py use them:

``collect(ev)``  raw journal event -> a small normalised record, or None.
``build(records, upkeep)``  records -> the windowed ledger plus totals.
plus ``load_upkeep`` / ``set_upkeep`` / ``clear_upkeep`` for the stated rate.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone

from config import CFG

_STORE = CFG.state_dir / "carrier_upkeep.json"

RELEVANT_EVENTS = {"CarrierStats", "CarrierBankTransfer", "CarrierCrewServices",
                   "CarrierModulePack", "CarrierShipPack", "CarrierBuy",
                   "CarrierDecommission", "CarrierCancelDecommission",
                   # Docking state, because the events below mostly don't say
                   # where they happened — see ACTIVITY_EVENTS.
                   "Docked", "Undocked", "FSDJump",
                   "MultiSellExplorationData", "SellExplorationData",
                   "SellOrganicData", "RefuelAll", "Repair", "RepairAll",
                   "BuyAmmo", "RestockVehicle", "ShipyardSell"}

# What you did *at* your own carrier. Split by who the money actually moves to:
# selling data pays **you** and the carrier takes no tariff on it (the Finance
# block prices tariffs for shipyard/rearm/refuel/repair/pioneersupplies only),
# whereas service spend is the one that feeds the carrier's own balance.
ACTIVITY_EVENTS = {
    "MultiSellExplorationData": ("earned", "Exploration data"),
    "SellExplorationData": ("earned", "Exploration data"),
    "SellOrganicData": ("earned", "Biology data"),
    "ShipyardSell": ("earned", "Ship sold"),
    "RefuelAll": ("spent", "Refuel"),
    "Repair": ("spent", "Repair"),
    "RepairAll": ("spent", "Repair"),
    "BuyAmmo": ("spent", "Restock ammo"),
    "RestockVehicle": ("spent", "Restock SRV"),
}

# The in-game finance panel states this outright: 2,200,000 CR over 22 jumps.
HULL_MAINTENANCE_PER_JUMP = 100_000

SECONDS_PER_WEEK = 7 * 24 * 3600


# --------------------------------------------------------------------------
# The stated upkeep rate
# --------------------------------------------------------------------------

def load_upkeep() -> dict | None:
    """The commander's last stated weekly upkeep, or None."""
    if not _STORE.exists():
        return None
    try:
        data = json.loads(_STORE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    return data if isinstance(data, dict) and "weekly" in data else None


def set_upkeep(weekly: int, core: int | None = None,
               services: int | None = None) -> dict:
    """Record the weekly upkeep shown on the in-game finance panel.

    ``core`` and ``services`` are optional breakdown figures; they're stored for
    display only and never used to recompute ``weekly``, so a commander who only
    knows the total isn't forced to invent the split.
    """
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    entry = {"weekly": max(int(weekly), 0), "set_at": now}
    if core is not None:
        entry["core"] = max(int(core), 0)
    if services is not None:
        entry["services"] = max(int(services), 0)
    _STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(entry, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, _STORE)
    return entry


def clear_upkeep() -> None:
    if _STORE.exists():
        _STORE.unlink()


# --------------------------------------------------------------------------
# Records
# --------------------------------------------------------------------------

def collect(ev: dict) -> dict | None:
    """Normalise one journal event into a ledger record, or None to ignore it."""
    event = ev.get("event")
    if event not in RELEVANT_EVENTS:
        return None
    ts = ev.get("timestamp")
    if not ts:
        return None
    base = {"ts": ts, "carrier_id": ev.get("CarrierID"),
            "carrier_type": ev.get("CarrierType")}

    if event == "CarrierStats":
        fin = ev.get("Finance") or {}
        if fin.get("CarrierBalance") is None:
            return None
        return {**base, "kind": "balance",
                "balance": fin.get("CarrierBalance"),
                "reserve": fin.get("ReserveBalance"),
                "available": fin.get("AvailableBalance"),
                "reserve_percent": fin.get("ReservePercent"),
                "tax": {k[len("TaxRate_"):]: v for k, v in fin.items()
                        if k.startswith("TaxRate_")},
                # Kept so the UI can show what's actually running without a
                # second pass over the raw events.
                "services": sorted(c.get("CrewRole") for c in (ev.get("Crew") or [])
                                   if c.get("Activated") and c.get("CrewRole")),
                }

    if event == "CarrierBankTransfer":
        # Exactly one of these is populated per event.
        dep = ev.get("Deposit") or 0
        wit = ev.get("Withdraw") or 0
        return {**base, "kind": "transfer", "amount": int(dep) - int(wit),
                "balance": ev.get("CarrierBalance")}

    if event == "CarrierCrewServices":
        return {**base, "kind": "service", "operation": ev.get("Operation"),
                "role": ev.get("CrewRole"), "amount": -abs(int(ev.get("Cost") or 0))}

    if event in ("CarrierModulePack", "CarrierShipPack"):
        cost = int(ev.get("Cost") or 0)
        refund = int(ev.get("Refund") or 0)
        return {**base, "kind": "pack", "operation": ev.get("Operation"),
                "pack": ev.get("PackTheme"), "amount": refund - cost}

    if event == "CarrierBuy":
        return {**base, "kind": "purchase", "amount": -abs(int(ev.get("Price") or 0)),
                "balance": None}

    # Docking state. Most service and data-sale events carry no MarketID at all,
    # so the only way to know they happened at *your* carrier is to track where
    # the ship was docked when they fired.
    if event == "Docked":
        return {"ts": ts, "kind": "dock", "market": ev.get("MarketID")}
    if event in ("Undocked", "FSDJump"):
        return {"ts": ts, "kind": "undock"}

    if event in ACTIVITY_EVENTS:
        direction, label = ACTIVITY_EVENTS[event]
        if event == "SellOrganicData":
            value = sum(int(b.get("Value") or 0) + int(b.get("Bonus") or 0)
                        for b in (ev.get("BioData") or []))
        elif direction == "earned":
            value = int(ev.get("TotalEarnings") or ev.get("ShipPrice") or 0)
        else:
            value = int(ev.get("Cost") or 0)
        return {"ts": ts, "kind": "activity", "direction": direction,
                "label": label, "value": value,
                # Present on a few; None means "ask the docking state".
                "market": ev.get("MarketID")}

    return {**base, "kind": event.replace("Carrier", "").lower(), "amount": 0}


def append(records: list[dict], ev: dict) -> None:
    """``collect`` into ``records``, dropping a balance reading identical to the
    previous one.

    ``CarrierStats`` fires several times per panel visit, so consecutive
    same-balance readings are pure noise — but the *timestamps* still matter for
    dating a window, so the newest reading of an unchanged balance wins rather
    than the oldest.
    """
    rec = collect(ev)
    if rec is None:
        return
    if rec["kind"] == "balance":
        for prev in reversed(records):
            if prev["kind"] != "balance":
                continue
            if prev.get("carrier_id") == rec.get("carrier_id") \
                    and prev.get("balance") == rec.get("balance"):
                prev.update(ts=rec["ts"], reserve=rec.get("reserve"),
                            available=rec.get("available"), tax=rec.get("tax"),
                            services=rec.get("services"))
                return
            break
    records.append(rec)


def _is_own(rec: dict, owned_id: int | None) -> bool:
    """Same test as carrier_log._is_own — see there for why an unidentifiable
    record is rejected once the owned carrier is known."""
    if rec.get("carrier_type") == "SquadronCarrier":
        return False
    if owned_id is None:
        return True
    return rec.get("carrier_id") == owned_id


def _weeks_between(a: str, b: str) -> float | None:
    try:
        ta = datetime.fromisoformat(a.replace("Z", "+00:00"))
        tb = datetime.fromisoformat(b.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (tb - ta).total_seconds() / SECONDS_PER_WEEK


LABELS = {
    "transfer": "Your deposit/withdrawal",
    "service": "Service change",
    "pack": "Ship/module pack",
    "purchase": "Carrier purchase",
}


def _activity_at_carrier(ordered: list[dict], owned_id: int | None) -> dict:
    """What you actually did at your own carrier, grouped by label.

    Answers the question the balance can't: you sell exploration and biology data
    at your own Universal Cartographics and Vista Genomics, and you refuel and
    repair there. None of it shows up as carrier income, and this says why —
    **data sales pay you, not the carrier.** The Finance block prices tariffs for
    shipyard, rearm, refuel, repair and pioneer supplies only, so there is no cut
    on cartographics or genomics; the money lands in your personal account and
    the carrier balance never moves. Service spend is the half that does feed it.

    Most of these events carry no ``MarketID``, so "at your carrier" is resolved
    from docking state — the last ``Docked`` before the event, cleared by
    ``Undocked``/``FSDJump``.
    """
    docked_at = None
    earned: dict[str, dict] = {}
    spent: dict[str, dict] = {}
    for rec in ordered:
        kind = rec["kind"]
        if kind == "dock":
            docked_at = rec.get("market")
        elif kind == "undock":
            docked_at = None
        elif kind == "activity":
            market = rec.get("market") if rec.get("market") is not None else docked_at
            if owned_id is None or market != owned_id:
                continue
            bucket = earned if rec["direction"] == "earned" else spent
            row = bucket.setdefault(rec["label"], {"label": rec["label"], "count": 0, "value": 0})
            row["count"] += 1
            row["value"] += int(rec.get("value") or 0)
    order = lambda rows: sorted(rows.values(), key=lambda r: -r["value"])
    return {
        "earned": order(earned),
        "spent": order(spent),
        "earned_total": sum(r["value"] for r in earned.values()),
        "spent_total": sum(r["value"] for r in spent.values()),
    }


def suggest_upkeep(records: list[dict], owned_id: int | None = None) -> dict | None:
    """Infer the weekly upkeep from the balance history, or None if it can't.

    Upkeep is the only thing that reliably empties a carrier's account while
    nothing else is logged, so a long window containing no attributable event is
    close to a pure measurement of it: one real 4.61-week window came to
    -111,800,076, which is 4 x 27,950,000 to within **76 credits**.

    Method: every quiet window proposes a rate (its net over each plausible
    charge count), and each candidate is then scored against *all* the quiet
    windows — the rate that leaves the least unexplained overall wins. A single
    window that happens to include a big unlogged sale can propose a nonsense
    rate, but it can't win, because it has to explain every other window too.

    Returns ``{weekly, fit, windows_used, explained}`` — ``fit`` being the mean
    absolute credits left unexplained per window, so the UI can show how well the
    number actually holds up rather than presenting it as fact.
    """
    quiet = [w for w in build(records, owned_id)["windows"]
             if not w["entries"] and w["weeks"] and w["weeks"] >= 0.5]
    if not quiet:
        return None

    candidates = set()
    for w in quiet:
        for n in (int(w["weeks"]), int(w["weeks"]) + 1):
            if n >= 1 and w["net"] < 0:
                rate = -w["net"] / n
                if 1_000_000 <= rate <= 200_000_000:
                    candidates.add(round(rate))
    if not candidates:
        return None

    def score(rate):
        total = 0
        explained = 0
        for w in quiet:
            lo = int(w["weeks"])
            best = min(abs(w["net"] + rate * n) for n in (lo, lo + 1))
            total += best
            # "Explained" means the window lands within a jump's worth of noise —
            # generous, because unlogged market income genuinely happened too.
            if best <= rate * 0.05:
                explained += 1
        return total, explained

    best_rate = min(candidates, key=lambda r: score(r)[0])
    total, explained = score(best_rate)
    return {"weekly": int(best_rate), "fit": round(total / len(quiet)),
            "windows_used": len(quiet), "explained": explained}


def build(records: list[dict], owned_id: int | None = None,
          upkeep: dict | None = None, hop_times: list[str] | None = None) -> dict:
    """Fold records into windowed, labelled balance history.

    Each window runs between two consecutive balance snapshots. Events falling
    inside it are labelled and subtracted from the net change; whatever remains
    is the residual the journal cannot explain — overwhelmingly upkeep and market
    income, neither of which is ever logged.
    """
    ordered = sorted(records, key=lambda r: r["ts"])
    # Dock/activity records describe *your ship*, not a carrier, so they carry no
    # CarrierID and must skip the owned-carrier test entirely.
    CARRIER_KINDS = {"balance", "transfer", "service", "pack", "purchase"}
    mine = [r for r in ordered
            if r["kind"] not in CARRIER_KINDS or _is_own(r, owned_id)]

    balances = [r for r in mine if r["kind"] == "balance"]
    events = [r for r in mine if r["kind"] in CARRIER_KINDS and r["kind"] != "balance"]
    weekly = int((upkeep or {}).get("weekly") or 0)
    activity = _activity_at_carrier(ordered, owned_id)

    windows = []
    for prev, cur in zip(balances, balances[1:]):
        net = int(cur["balance"]) - int(prev["balance"])
        inside = [e for e in events if prev["ts"] < e["ts"] <= cur["ts"]]
        attributed = sum(int(e.get("amount") or 0) for e in inside)
        weeks = _weeks_between(prev["ts"], cur["ts"])

        # Upkeep is a weekly *lump*, not a continuous accrual — one real 0.39-week
        # window absorbed 51.8M, which no per-week proration can produce. With the
        # charge's phase unknown, a window of W weeks contains either floor(W) or
        # floor(W)+1 charges, so the cost is a range and so is what's left over.
        # Prorating would invent a precision the journal cannot support.
        # Jumping bills on top of the flat weekly upkeep. Hull maintenance is the
        # one activity cost the game states a rate for, so the count both prices
        # that and marks which windows were simply busy — the difference between
        # "unexplained" and "unexpected".
        hops = (sum(1 for t in hop_times if prev["ts"] < t <= cur["ts"])
                if hop_times is not None else None)

        charges = upkeep_range = None
        hull = None
        if weekly and weeks is not None:
            lo = int(weeks)
            charges = [lo, lo + 1]
            upkeep_range = [-weekly * (lo + 1), -weekly * lo]
            # Hull maintenance is the one activity cost the game states a rate
            # for (the finance panel shows 2,200,000 over 22 jumps), so it comes
            # out of the residual instead of muddying it.
            if hop_times is not None:
                hull = -HULL_MAINTENANCE_PER_JUMP * (hops or 0)
                upkeep_range = [upkeep_range[0] + hull, upkeep_range[1] + hull]

        unexplained = net - attributed
        windows.append({
            "from": prev["ts"],
            "to": cur["ts"],
            "weeks": round(weeks, 2) if weeks is not None else None,
            "hops": hops,
            "opening": prev["balance"],
            "closing": cur["balance"],
            "net": net,
            "attributed": attributed,
            # Fact: everything the journal couldn't explain. Upkeep lives in here.
            "unexplained": unexplained,
            "upkeep_charges": charges,
            "expected_upkeep": upkeep_range,
            "hull_maintenance": hull,
            # What's left once a plausible upkeep bill is taken out — the band the
            # carrier's own earnings must fall in. None when no rate is stated.
            "residual": ([unexplained - upkeep_range[1], unexplained - upkeep_range[0]]
                         if upkeep_range else None),
            # True when money is missing even after assuming the *most* upkeep the
            # calendar allows. A window of W weeks cannot hold more than floor(W)+1
            # weekly charges, so this is spending the journal can't account for at
            # all — worth surfacing, since Frontier's Operations update shipped a
            # spell of double carrier charging and this is its signature.
            "beyond_upkeep": bool(upkeep_range and unexplained - upkeep_range[0] < 0),
            "entries": [{"ts": e["ts"], "kind": e["kind"],
                         "label": LABELS.get(e["kind"], e["kind"].title()),
                         "amount": int(e.get("amount") or 0),
                         "detail": e.get("role") or e.get("pack") or e.get("operation")}
                        for e in inside],
        })

    latest = balances[-1] if balances else None
    deposits = sum(e["amount"] for e in events if e["kind"] == "transfer" and e["amount"] > 0)
    withdrawals = sum(-e["amount"] for e in events if e["kind"] == "transfer" and e["amount"] < 0)
    return {
        "balance": latest["balance"] if latest else None,
        "reserve": latest.get("reserve") if latest else None,
        "available": latest.get("available") if latest else None,
        "reserve_percent": latest.get("reserve_percent") if latest else None,
        "tax": latest.get("tax") if latest else {},
        "services": latest.get("services") if latest else [],
        "as_of": latest["ts"] if latest else None,
        "upkeep": upkeep,
        "upkeep_known": bool(weekly),
        # Runway is the number the rate actually buys you: how long the balance
        # covers upkeep with no further income.
        "weeks_of_runway": (round(int(latest["balance"]) / weekly, 1)
                            if latest and weekly else None),
        "windows": windows,
        "activity": activity,
        "hull_per_jump": HULL_MAINTENANCE_PER_JUMP,
        # The gap between the two balances the journal states is money held in the
        # carrier's own service tills (the game shows it split across Commodity
        # Trading / Concourse Bar / Secure Warehouse). Not spendable until collected.
        "held_in_services": ((int(latest["balance"]) - int(latest["available"]))
                             if latest and latest.get("available") is not None else None),
        "totals": {
            "windows": len(windows),
            "deposited": deposits,
            "withdrawn": withdrawals,
            "attributed_events": len(events),
            "unexplained_in": sum(w["unexplained"] for w in windows if w["unexplained"] > 0),
            "unexplained_out": -sum(w["unexplained"] for w in windows if w["unexplained"] < 0),
        },
    }
