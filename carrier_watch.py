"""Where a tracked commander's fleet carrier is now, from outside your own
journals. Two sources, both only for carriers you've linked in Contacts:

- **Spansh lookup** (locate): one request, only when you press the button.
  Spansh's station record is the last time *anyone's* uploader reported the
  carrier, so it's as fresh as the last player who passed by.
- **EDDN watcher** (Watcher): listens to the live feed every EDMC /
  EDDiscovery user uploads to, and keeps only messages that name a carrier
  you track. Off by default: while on, it receives the whole feed (EDDN can't
  filter server-side) and throws away everything else locally.

What EDDN can and can't give (EDDN docs/schemas, checked 2026-12-18): uploader
names are obfuscated by the relay and uploads must carry no Cmdr-specific
data, so a *player* can never be followed this way, only their carrier. A
carrier shows up in `fsssignaldiscovered` (its signal name, with the callsign,
whenever anyone arrives in its system), `journal` Docked/CarrierJump
(StationName = callsign, MarketID) and `commodity` (marketId, whenever anyone
opens its market). `fcmaterials` names a carrier but no system, so it's skipped.

Sightings persist in the state dir, so a restart keeps the trail.
"""
from __future__ import annotations

import json
import os
import threading
import time
import zlib

from config import CFG
import contacts
import net_gateway

EDDN_RELAY = "tcp://eddn.edcd.io:9500"
SPANSH_SEARCH = "https://spansh.co.uk/api/search?q={q}"
MAX_SIGHTINGS = 300
MAX_MESSAGE_BYTES = 8 * 1024 * 1024  # far above any real EDDN message

_STORE = CFG.state_dir / "carrier_sightings.json"
_SETTINGS = CFG.state_dir / "carrier_watch.json"
_lock = threading.Lock()


# --------------------------------------------------------------- sightings
def _load() -> dict:
    if not _STORE.exists():
        return {}
    try:
        return json.loads(_STORE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _save(data: dict) -> None:
    _STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, _STORE)


def all_sightings() -> dict:
    with _lock:
        return _load()


def record(callsign: str, system: str, ts: str, source: str, *, market_id=None,
           name=None, star_pos=None) -> bool:
    """Add one sighting. Consecutive reports of the same system fold into one
    stay (first/last). Returns True if it's a new system — a real move."""
    if not callsign or not system:
        return False
    ts = ts or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with _lock:
        data = _load()
        c = data.setdefault(callsign, {"callsign": callsign, "market_id": None,
                                       "name": None, "sightings": []})
        if market_id:
            c["market_id"] = int(market_id)
        if name:
            c["name"] = name
        s = c["sightings"]
        moved = not s or s[-1]["system"] != system
        if s and ts < s[-1]["first"]:
            return False  # an old report arriving late, from before the latest stay
        if moved:
            s.append({"system": system, "first": ts, "last": ts, "source": source,
                      "star_pos": star_pos})
            del s[:-MAX_SIGHTINGS]
        else:
            s[-1]["last"] = max(s[-1]["last"], ts)
            s[-1]["source"] = source
            if star_pos and not s[-1].get("star_pos"):
                s[-1]["star_pos"] = star_pos
        _save(data)
        return moved


# ----------------------------------------------------------- Spansh lookup
def spansh_record(results: list, callsign: str) -> dict | None:
    """Spansh's search returns systems and stations matching the text; the
    carrier is the station whose name *is* the callsign."""
    for r in results or []:
        rec = r.get("record") or {}
        if (rec.get("name") or "").upper() == callsign.upper() and rec.get("system_name"):
            return rec
    return None


def locate(callsign: str) -> dict:
    """One Spansh request. Records the result as a sighting and returns it.
    Raises RuntimeError when Spansh is switched off or doesn't know it."""
    if not CFG.provider_enabled("spansh"):
        raise RuntimeError("Spansh is switched off in your config (or you're offline).")
    data = net_gateway.fetch_json("spansh", SPANSH_SEARCH.format(q=callsign), timeout=20)
    rec = spansh_record((data or {}).get("results"), callsign)
    if not rec:
        raise RuntimeError(f"Spansh has no record of {callsign}.")
    pos = [rec.get("system_x"), rec.get("system_y"), rec.get("system_z")]
    when = (rec.get("updated_at") or "").replace(" ", "T")[:19]
    when = when + "Z" if when else None
    record(callsign, rec["system_name"], when, "spansh", market_id=rec.get("market_id"),
           name=rec.get("carrier_name"), star_pos=pos if None not in pos else None)
    return {"system": rec["system_name"], "seen_at": when, "market_id": rec.get("market_id"),
            "name": rec.get("carrier_name"), "star_pos": pos if None not in pos else None}


# ------------------------------------------------------------ EDDN parsing
def match(msg: dict, watch: dict[str, int | None]) -> list[dict]:
    """Sightings in one decoded EDDN envelope of any carrier in `watch`
    ({callsign: market_id or None}). Pure; unit-tested on real shapes."""
    schema = msg.get("$schemaRef") or ""
    m = msg.get("message") or {}
    by_mid = {mid: cs for cs, mid in watch.items() if mid}
    out = []
    pos = m.get("StarPos")

    def hit(cs, system, ts, how, name=None, mid=None):
        out.append({"callsign": cs, "system": system, "ts": ts, "source": f"eddn:{how}",
                    "name": name, "market_id": mid or watch.get(cs), "star_pos": pos})

    if "/fsssignaldiscovered/" in schema:
        for s in m.get("signals") or []:
            cs = contacts.callsign(s.get("SignalName"))
            if cs in watch and m.get("StarSystem"):
                name = s["SignalName"].strip()[: -len(cs)].strip() or None
                hit(cs, m["StarSystem"], s.get("timestamp") or m.get("timestamp"), "signal", name)
    elif "/journal/" in schema:
        cs = (m.get("StationName") or "").upper()
        cs = cs if cs in watch else by_mid.get(m.get("MarketID"))
        if cs and m.get("StarSystem") and m.get("event") in ("Docked", "CarrierJump", "Location"):
            hit(cs, m["StarSystem"], m.get("timestamp"), m["event"].lower(), mid=m.get("MarketID"))
    elif "/commodity/" in schema:
        cs = (m.get("stationName") or "").upper()
        cs = cs if cs in watch else by_mid.get(m.get("marketId"))
        if cs and m.get("systemName"):
            pos = None  # commodity messages carry no coordinates
            hit(cs, m["systemName"], m.get("timestamp"), "market", mid=m.get("marketId"))
    return out


# ------------------------------------------------------------- the watcher
class Watcher:
    """One background thread on the EDDN relay. `watch_fn` returns the current
    {callsign: market_id} set each time (so tracking someone new needs no
    restart); `on_move` is called after a sighting that's a new system."""

    def __init__(self, watch_fn, on_move=None):
        self._watch_fn = watch_fn
        self._on_move = on_move or (lambda *_: None)
        self._thread = None
        self._stop = threading.Event()
        self.status = {"running": False, "connected": False, "messages": 0, "matches": 0,
                       "last_message_at": None, "last_match": None, "error": None}

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            if not self._stop.is_set():
                return
            self._thread.join(timeout=5)  # switched off a moment ago; let it finish
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="eddn-carrier-watch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        try:
            import zmq
        except ImportError:
            self.status.update(running=False, error="pyzmq isn't installed: pip install pyzmq")
            return
        self.status.update(running=True, error=None)
        backoff = 5
        while not self._stop.is_set():
            if not self._watch_fn():  # nobody to look for: stay off the relay
                self.status.update(connected=False, error=None)
                self._stop.wait(5)
                continue
            ctx = zmq.Context.instance()
            sock = ctx.socket(zmq.SUB)
            sock.setsockopt(zmq.SUBSCRIBE, b"")
            sock.setsockopt(zmq.RCVTIMEO, 2000)
            sock.setsockopt(zmq.LINGER, 0)
            sock.setsockopt(zmq.MAXMSGSIZE, MAX_MESSAGE_BYTES)
            started = time.time()
            try:
                sock.connect(EDDN_RELAY)
                net_gateway._log("eddn", EDDN_RELAY, True, 0.0, None)
                quiet = 0
                while not self._stop.is_set():
                    try:
                        raw = sock.recv()
                    except zmq.Again:
                        quiet += 2
                        if quiet >= 120:  # the feed is never this quiet; reconnect
                            raise ConnectionError("no EDDN messages for 2 minutes")
                        continue
                    quiet = 0
                    self.status.update(connected=True, error=None,
                                       last_message_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
                    self.status["messages"] += 1
                    backoff = 5
                    if not self._handle(raw):
                        break  # the last tracked carrier was removed
            except Exception as e:  # network trouble: note it, back off, retry
                self.status.update(connected=False, error=str(e))
                net_gateway._log("eddn", EDDN_RELAY, False, time.time() - started, str(e))
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 300)
            finally:
                sock.close()
        self.status.update(running=False, connected=False)

    def _handle(self, raw: bytes) -> bool:
        """Record any sightings in one message. False if nothing is watched."""
        watch = self._watch_fn()
        if not watch:
            return False
        try:
            text = zlib.decompressobj().decompress(raw, MAX_MESSAGE_BYTES)
        except zlib.error:
            return True
        # Cheap byte test first: nearly every message mentions none of them.
        needles = [cs.encode() for cs in watch] + [str(m).encode() for m in watch.values() if m]
        if not any(n in text for n in needles):
            return True
        try:
            msg = json.loads(text)
        except ValueError:
            return True
        for s in match(msg, watch):
            moved = record(s["callsign"], s["system"], s["ts"], s["source"],
                           market_id=s["market_id"], name=s["name"], star_pos=s["star_pos"])
            self.status["matches"] += 1
            self.status["last_match"] = {k: s[k] for k in ("callsign", "system", "ts", "source")}
            self._on_move(s, moved)
        return True


# ------------------------------------------------------- on/off persistence
def enabled() -> bool:
    try:
        return bool(json.loads(_SETTINGS.read_text(encoding="utf-8")).get("enabled"))
    except (OSError, ValueError):
        return False


def set_enabled(on: bool) -> None:
    _SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    _SETTINGS.write_text(json.dumps({"enabled": bool(on)}), encoding="utf-8")
