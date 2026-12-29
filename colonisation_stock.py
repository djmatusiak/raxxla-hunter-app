"""colonisation_stock.py — construction commodities you're holding right now.

Three places, known to very different degrees:

**Ship hold** — exact. The latest ``Cargo`` (Vessel "Ship") inventory, or the
game's own Cargo.json beside the journals when that's newer.

**Your fleet carrier / your squadron carrier** — only *your own* movements
are in your journal: ``CargoTransfer`` while docked there (tocarrier adds,
toship removes) and ``MarketSell``/``MarketBuy`` at its market. Another
commander buying from or selling into a carrier writes nothing in yours, and
C3C-D4D is a squadron hauling carrier: rebuilt over its whole history its
ledger says 18,868 t aboard while ``CarrierStats`` reports 3,908 t.

So carriers are counted the way carrier_fuel.py counts tritium: from a
starting point you choose. **Start counting** (a timestamp) treats every
commodity as 0 aboard at that moment and applies your movements after it;
**setting a count** for one commodity on one carrier (what the game shows)
replaces that with your number at that moment. ``CarrierStats`` totals are
reported alongside for reference only: SpaceUsage.Cargo is one lump with no
breakdown (tritium, other goods and anything else stored aboard count too),
so it's an upper bound on these counts, never a check. CargoTransfer also covers SRV <-> ship
moves (no dock); only transfers while docked at a carrier count here.

``collect(ev, dock_market)`` -> compact record or None (parser, per event)
``fold(records, store, ship_override)`` -> current holdings
"""
from __future__ import annotations

import json
import os
import time

from config import CFG

# Your typed-in carrier counts are user state like plans: kept beside them in
# userdata/, copied once from where they started (cache/).
STORE = CFG.userdata_dir / "colonisation_stock.json"
LEGACY = CFG.state_dir / "colonisation_stock.json"

RELEVANT_EVENTS = {"CargoTransfer", "MarketBuy", "MarketSell", "Cargo", "CarrierStats"}
CARRIER_TYPES = {"FleetCarrier": "own", "SquadronCarrier": "squadron"}


def _key(name: str | None) -> str:
    k = (name or "").strip().lower()
    if k.startswith("$") and k.endswith("_name;"):
        k = k[1:-len("_name;")]
    return k


def collect(ev: dict, dock_market) -> dict | None:
    e = ev.get("event")
    ts = ev.get("timestamp")
    if e == "CargoTransfer":
        if dock_market is None:
            return None          # SRV <-> ship, or not at a carrier
        moves = {}
        for t in ev.get("Transfers") or []:
            sign = 1 if t.get("Direction") == "tocarrier" else -1 if t.get("Direction") == "toship" else 0
            if sign:
                k = _key(t.get("Type"))
                moves[k] = moves.get(k, 0) + sign * int(t.get("Count") or 0)
        return {"k": "move", "ts": ts, "at": dock_market, "moves": moves} if moves else None
    if e in ("MarketSell", "MarketBuy") and ev.get("MarketID") is not None:
        n = int(ev.get("Count") or 0)
        return {"k": "move", "ts": ts, "at": ev["MarketID"],
                "moves": {_key(ev.get("Type")): n if e == "MarketSell" else -n}}
    if e == "Cargo" and ev.get("Vessel") == "Ship":
        inv = ev.get("Inventory")
        if inv is None and ev.get("Count"):
            return None          # contents only in Cargo.json this time
        return {"k": "ship", "ts": ts,
                "hold": {_key(i.get("Name")): int(i.get("Count") or 0) for i in inv or []}}
    if e == "CarrierStats" and ev.get("CarrierID") is not None:
        return {"k": "carrier", "ts": ts, "id": ev["CarrierID"],
                "kind": CARRIER_TYPES.get(ev.get("CarrierType"), "own"),
                "callsign": ev.get("Callsign"), "name": ev.get("Name"),
                "cargo": (ev.get("SpaceUsage") or {}).get("Cargo")}
    return None


class StockLog(list):
    """The parser's record list, remembering where the single ship record
    and each carrier's record sit so a newer one replaces it in place."""

    def __init__(self, *a):
        super().__init__(*a)
        self.slot: dict = {}


def append(records: list[dict], ev: dict, dock_market) -> None:
    """Keep only the newest ship hold and carrier stats — Cargo fires
    thousands of times and only the last one matters."""
    r = collect(ev, dock_market)
    if r is None:
        return
    if r["k"] == "move":
        records.append(r)
        return
    key = "ship" if r["k"] == "ship" else ("carrier", r["id"])
    slots = getattr(records, "slot", None)
    if slots is None:                       # a plain list (tests): find it
        for i, x in enumerate(records):
            if (x["k"] == "ship" and key == "ship") or (x["k"] == "carrier" and key == ("carrier", x.get("id"))):
                records[i] = r
                return
        records.append(r)
        return
    if key in slots:
        records[slots[key]] = r
    else:
        slots[key] = len(records)
        records.append(r)


# --- store ------------------------------------------------------------------

def load() -> dict:
    src = STORE if STORE.exists() or LEGACY == STORE or not LEGACY.exists() else LEGACY
    try:
        return json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _save(data: dict) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, STORE)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def start_counting(at: str | None = None) -> dict:
    data = load()
    data["since"] = at or _now()
    data["counts"] = {}          # a fresh start supersedes old per-commodity counts
    _save(data)
    return data


def set_count(carrier_id, key: str, count: int, at: str | None = None) -> dict:
    data = load()
    data.setdefault("counts", {}).setdefault(str(carrier_id), {})[_key(key)] = {
        "count": max(0, int(count)), "at": at or _now()}
    data.setdefault("since", at or _now())
    _save(data)
    return data


def stop_counting() -> None:
    _save({})


# --- fold -------------------------------------------------------------------

def read_cargo_json(journal_dir) -> dict | None:
    """The game's live Cargo.json, as a ship record, if readable."""
    try:
        ev = json.loads((journal_dir / "Cargo.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return None
    if ev.get("Vessel") != "Ship" or ev.get("Inventory") is None:
        return None
    return {"k": "ship", "ts": ev.get("timestamp"),
            "hold": {_key(i.get("Name")): int(i.get("Count") or 0) for i in ev["Inventory"]}}


def fold(records: list[dict], store: dict | None = None, ship_override: dict | None = None) -> dict:
    store = store or {}
    since = store.get("since")
    counts = store.get("counts") or {}
    ship = next((r for r in records if r["k"] == "ship"), None)
    if ship_override and (not ship or (ship_override.get("ts") or "") >= (ship["ts"] or "")):
        ship = ship_override
    carriers = {r["id"]: r for r in records if r["k"] == "carrier"}

    out = []
    for cid, c in carriers.items():
        base = counts.get(str(cid)) or {}
        ledger: dict[str, int] = {k: v["count"] for k, v in base.items()}
        if since or base:
            for r in records:
                if r["k"] != "move" or r["at"] != cid:
                    continue
                for k, n in r["moves"].items():
                    start = base[k]["at"] if k in base else since
                    if start and r["ts"] > start:
                        ledger[k] = ledger.get(k, 0) + n
        ledger = {k: max(0, v) for k, v in ledger.items() if v > 0}
        out.append({"id": cid, "callsign": c["callsign"], "name": c["name"], "kind": c["kind"],
                    "reported_total": c["cargo"], "reported_at": c["ts"],
                    "tracked_total": sum(ledger.values()), "hold": ledger,
                    "set": sorted(base)})
    out.sort(key=lambda c: (c["kind"] != "own", c["callsign"] or ""))
    return {"counting_since": since,
            "ship": (ship or {}).get("hold") or {}, "ship_at": (ship or {}).get("ts"),
            "carriers": out}


def holdings_by_commodity(stock: dict) -> dict[str, dict]:
    """{commodity: {"total": n, "by": [{"where", "count"}]}}"""
    out: dict[str, dict] = {}

    def add(k, where, n):
        if n <= 0:
            return
        e = out.setdefault(k, {"total": 0, "by": []})
        e["total"] += n
        e["by"].append({"where": where, "count": n})
    for k, n in stock["ship"].items():
        add(k, "Ship", n)
    for c in stock["carriers"]:
        for k, n in c["hold"].items():
            add(k, c["callsign"] or str(c["id"]), n)
    return out
