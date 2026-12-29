"""carrier_fuel.py — what tritium your fleet carrier is actually holding.

A fleet carrier keeps tritium in two places, and the journal knows them to very
different degrees:

**The tank** (max 1000 t, the thing jumps burn) is *fully derivable*.
``CarrierStats.FuelLevel`` and ``CarrierDepositFuel.Total`` both state it
outright, so the latest of the two is ground truth — no user input, ever.

**The reserve** (tritium sitting in the carrier's own market/cargo, what you
top the tank up from — Spansh calls this ``tritium_in_market``) is *not*
derivable, and the reason is worth writing down so nobody tries again:

1. ``CarrierDepositFuel`` draws from your **ship's** hold, not carrier cargo.
   Pairing it with the ``toship`` transfer that fed it double-counts every
   top-up.
2. Fatally: when another commander sells into your carrier's buy order, **your
   journal records nothing at all**. Tritium simply appears aboard.

Reconstructing from zero over one real commander's full history lands ~20,000 t
adrift, which is not a bug to fix — it's missing information. So the reserve
takes one **baseline** number from the commander, and every journal movement
after that timestamp is applied to it exactly. Tell it once; it stays right.

Mining is tracked too, with the distinction the game actually makes:
``MiningRefined`` puts tritium in your **ship's hold**, not aboard the carrier.
It only becomes reserve on ``CargoTransfer … tocarrier``. Crediting the refine
would hand you fuel that's still in your cargo rack.

Two pure functions, in the order parser.py and app.py use them:

``collect(ev)``  raw journal event -> a small normalised record, or None.
``fold(records, baseline)``  records -> the carrier's current tritium position.

They're split because the records live in the parsed model permanently (the
baseline can change without re-parsing), so they're kept compact rather than
storing raw ``CarrierStats``/``Cargo`` events, which are large and mostly
irrelevant. The baseline itself is a small JSON store, same shape as notes.py.
"""
from __future__ import annotations

import json
import os
import time

from config import CFG

# A fleet carrier's fuel tank. Everything above this has to sit in the reserve.
TANK_CAPACITY = 1000

_STORE = CFG.state_dir / "carrier_fuel.json"

RELEVANT_EVENTS = {"CarrierStats", "CarrierDepositFuel", "CargoTransfer",
                   "MiningRefined", "Cargo"}


def _is_tritium(name: str | None) -> bool:
    """Tritium under any of the names the journal uses for it.

    Commodity keys arrive bare (``tritium``), symbol-wrapped (``$tritium_name;``)
    or localised (``Tritium``) depending on the event.
    """
    return "tritium" in (name or "").lower()


# --------------------------------------------------------------------------
# Collection (parser side)
# --------------------------------------------------------------------------

def collect(ev: dict) -> dict | None:
    """Normalise one journal event into a ledger record, or None to ignore it.

    Records are ``{"t": timestamp, "k": kind, "v": value}`` where kind is:

    ``tank``      the carrier's fuel level, stated outright (``v`` = tonnes)
    ``transfer``  tritium moved to (+) or from (−) the carrier
    ``deposit``   tritium moved from your ship's hold into the tank
    ``mined``     tonnes refined into your **ship's** hold
    ``hold``      tritium currently in your ship's hold (``v`` = tonnes, 0 valid)

    A ``Cargo`` event with no tritium line is kept as ``hold: 0`` — it's the
    only evidence that a hold you'd filled is now empty, and dropping it leaves
    the last non-zero reading standing forever.
    """
    event, ts = ev.get("event"), ev.get("timestamp")
    if not ts:
        return None

    if event == "CarrierStats":
        level = ev.get("FuelLevel")
        return {"t": ts, "k": "tank", "v": int(level)} if level is not None else None

    if event == "CarrierDepositFuel":
        # `Total` is the tank *after* the deposit; `Amount` came out of the
        # ship's hold, which is why no reserve movement is recorded here.
        rec = {"t": ts, "k": "deposit", "v": int(ev.get("Amount") or 0)}
        if ev.get("Total") is not None:
            rec["tank"] = int(ev["Total"])
        return rec

    if event == "CargoTransfer":
        net = 0
        for t in ev.get("Transfers") or []:
            if _is_tritium(t.get("Type")):
                count = int(t.get("Count") or 0)
                net += count if t.get("Direction") == "tocarrier" else -count
        return {"t": ts, "k": "transfer", "v": net} if net else None

    if event == "MiningRefined":
        return ({"t": ts, "k": "mined", "v": 1}
                if _is_tritium(ev.get("Type_Localised") or ev.get("Type")) else None)

    if event == "Cargo":
        if ev.get("Vessel") != "Ship":
            return None
        held = sum(int(i.get("Count") or 0) for i in ev.get("Inventory") or []
                   if _is_tritium(i.get("Name")))
        return {"t": ts, "k": "hold", "v": held}

    return None


def append(records: list[dict], ev: dict) -> None:
    """``collect`` into ``records``, dropping consecutive no-change readings.

    ``CarrierStats`` and ``Cargo`` fire constantly and mostly repeat themselves
    (hundreds of identical fuel levels while parked). Only transitions carry
    information, and these records live in the model for the whole session.
    """
    rec = collect(ev)
    if rec is None:
        return
    if rec["k"] in ("tank", "hold"):
        last = next((r for r in reversed(records) if r["k"] == rec["k"]), None)
        if last is not None and last["v"] == rec["v"]:
            return
    records.append(rec)


# --------------------------------------------------------------------------
# Baseline store
# --------------------------------------------------------------------------

def load_baseline() -> dict | None:
    """The commander's last "this is what's aboard" statement, or None."""
    if not _STORE.exists():
        return None
    try:
        data = json.loads(_STORE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    return data if isinstance(data, dict) and "reserve" in data else None


def set_baseline(reserve: int, timestamp: str | None = None) -> dict:
    """Record the reserve as of ``timestamp`` (default: now, UTC).

    Movements *after* this timestamp are applied on top, so setting it mid-flight
    is safe — anything you transfer or mine from here on still counts.
    """
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    entry = {"reserve": max(int(reserve), 0), "timestamp": timestamp or now,
             "set_at": now}
    _STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(entry, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, _STORE)
    return entry


def clear_baseline() -> None:
    if _STORE.exists():
        _STORE.unlink()


# --------------------------------------------------------------------------
# Ledger
# --------------------------------------------------------------------------

def fold(records: list[dict], baseline: dict | None = None) -> dict:
    """Fold collected records into the carrier's current tritium position.

    ``records`` must be in journal order. Everything derivable is derived; the
    reserve is ``baseline`` plus the movements recorded after its timestamp, and
    comes back as ``reserve: None`` / ``reserve_known: False`` when no baseline
    has ever been set — an unknown reserve must never render as a confident 0.
    """
    tank = tank_at = None
    hold = hold_at = None
    base_ts = (baseline or {}).get("timestamp") or ""
    reserve = int(baseline["reserve"]) if baseline else 0
    mined = loaded = unloaded = deposited = 0
    movements: list[dict] = []

    for rec in records:
        kind, ts, val = rec.get("k"), rec.get("t") or "", int(rec.get("v") or 0)
        after = bool(baseline) and ts > base_ts

        if kind == "tank":
            if tank_at is None or ts >= tank_at:
                tank, tank_at = val, ts
        elif kind == "deposit":
            if rec.get("tank") is not None and (tank_at is None or ts >= tank_at):
                tank, tank_at = int(rec["tank"]), ts
            if after and val:
                deposited += val
                movements.append({"timestamp": ts, "kind": "deposit",
                                  "amount": val, "reserve": reserve})
        elif kind == "transfer":
            if after and val:
                reserve = max(reserve + val, 0)
                if val > 0:
                    loaded += val
                else:
                    unloaded += -val
                movements.append({"timestamp": ts,
                                  "kind": "loaded" if val > 0 else "unloaded",
                                  "amount": abs(val), "reserve": reserve})
        elif kind == "mined":
            if after:
                mined += val
        elif kind == "hold":
            if hold_at is None or ts >= hold_at:
                hold, hold_at = val, ts

    return {
        "tank": tank,
        "tank_at": tank_at,
        "tank_capacity": TANK_CAPACITY,
        "reserve": reserve if baseline else None,
        "reserve_known": bool(baseline),
        "baseline": baseline,
        # What the carrier can actually burn: only meaningful once the reserve is.
        "aboard": (tank or 0) + reserve if baseline else None,
        "ship_hold": hold or 0,
        "ship_hold_at": hold_at,
        "mined_since": mined,
        "loaded_since": loaded,
        "unloaded_since": unloaded,
        "deposited_since": deposited,
        "movements": movements[-20:],
    }
