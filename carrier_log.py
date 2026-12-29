"""carrier_log.py — where your fleet carrier has actually been.

The carrier moves whether or not you're aboard, and the journal reflects that
unevenly:

* ``CarrierJump`` fires only when you're **docked aboard** as it jumps. It's the
  richest record — a full arrival including ``StarPos`` — but it misses every
  jump you sat out. Over one real commander's history it catches roughly a
  quarter of them (176 of 672 position reports).
* ``CarrierLocation`` is a bare position report (system + address, no
  coordinates) emitted far more often and, crucially, *regardless of where you
  are*. This is the only thing that makes the off-board jumps visible at all.
* ``CarrierJumpRequest`` announces an intended departure with a ``DepartureTime``.
  That's an intent, not an arrival: ``CarrierJumpCancelled`` retracts it, and a
  request can also simply lapse. Requests are therefore never counted as
  movement — they only annotate the arrival that followed.

So the log is built from *positions*, not jumps: collapse consecutive reports of
the same system, and every change of system is one hop. That way a hop counts
once no matter how many times it was reported, and counts at all even when you
were 20,000 ly away flying something else.

Coordinates come from ``CarrierJump`` when you were aboard, and are otherwise
decoded offline from the system's id64 (see ``id64.decode_coords``). The decode
resolves to the system's **boxel origin**, not its exact position, so an
off-board hop's distance is good to roughly the boxel size rather than exact —
each hop carries ``coords_exact`` so the UI can say which it is rather than
implying a precision that isn't there.

One filter matters: position events are emitted for every carrier you can *see*,
notably your squadron's. ``CarrierID`` identifies yours once ``CarrierStats`` has
named it — but that can appear later in the journal than the first position
report, so filtering is deferred to ``build``, where the owned ID is known for
the whole history rather than only from its first mention onward.

Two functions, in the order parser.py and app.py use them:

``collect(ev)``   raw journal event -> a small normalised record, or None.
``build(records, owned_id)``  records -> the ordered hop log plus totals.
"""
from __future__ import annotations

import math

import id64

RELEVANT_EVENTS = {"CarrierJump", "CarrierLocation",
                   "CarrierJumpRequest", "CarrierJumpCancelled"}


def collect(ev: dict) -> dict | None:
    """Normalise one journal event into a log record, or None to ignore it.

    Kept deliberately small — these records live in the parsed model
    permanently, and the raw events (``CarrierJump`` in particular, with its
    full station-services block) are large and almost entirely irrelevant here.
    """
    event = ev.get("event")
    if event not in RELEVANT_EVENTS:
        return None
    ts = ev.get("timestamp")
    if not ts:
        return None
    carrier_id = ev.get("CarrierID") or ev.get("MarketID")
    base = {"ts": ts, "carrier_id": carrier_id,
            # SquadronCarrier is never yours; recorded so build() can rule it
            # out even before any CarrierStats has named the owned carrier.
            "carrier_type": ev.get("CarrierType")}

    if event == "CarrierJump":
        pos = ev.get("StarPos")
        return {**base, "kind": "position", "aboard": True,
                "system": ev.get("StarSystem"), "address": ev.get("SystemAddress"),
                "star_pos": list(pos) if pos else None}

    if event == "CarrierLocation":
        return {**base, "kind": "position", "aboard": False,
                "system": ev.get("StarSystem"), "address": ev.get("SystemAddress"),
                "star_pos": None}

    if event == "CarrierJumpRequest":
        return {**base, "kind": "request",
                "system": ev.get("SystemName"), "address": ev.get("SystemAddress"),
                "departure": ev.get("DepartureTime")}

    return {**base, "kind": "cancel"}


def append(records: list[dict], ev: dict) -> None:
    """``collect`` into ``records``, dropping a position report that repeats the
    one before it for the same carrier.

    Position reports are by far the bulk of the traffic and overwhelmingly
    restate a system the carrier hasn't left, so this keeps the parsed model
    compact. It only ever collapses *adjacent* reports, so it can't hide a
    genuine there-and-back — that has a different system in between.
    """
    rec = collect(ev)
    if rec is None:
        return
    if rec["kind"] == "position":
        for prev in reversed(records):
            if prev["kind"] != "position":
                continue
            if prev.get("carrier_id") != rec.get("carrier_id"):
                continue
            if prev.get("system") == rec.get("system"):
                # Same place — but an aboard report is strictly better than a
                # bare CarrierLocation, since it carries exact coordinates.
                if rec.get("aboard") and not prev.get("aboard"):
                    prev.update(aboard=True, star_pos=rec.get("star_pos"))
                return
            break
    records.append(rec)


def _is_own(rec: dict, owned_id: int | None) -> bool:
    """Same two-signal test as parser._is_own_carrier, applied after the fact —
    with one extra rule that matters more here than anywhere else.

    ``CarrierJump`` fires whenever you're docked aboard **any** carrier as it
    jumps, not just your own, and it identifies the carrier by ``MarketID`` /
    ``StationName`` rather than ``CarrierID``. Riding someone else's carrier
    therefore writes jumps into your journal that are not your carrier's
    movement at all. Worse, some of those events carry **no identity fields at
    all** — one such record put a 36,000 ly hop in a real log, and then skewed
    the next genuine hop's distance too, since that was measured from it.

    So: once ``CarrierStats`` has told us which carrier is ours, an unidentifiable
    record is *not* ours — we have a positive test available and it failed. The
    permissive fallback only applies when the owned ID is unknown, which is the
    case it exists for (a commander whose journals contain no ``CarrierStats``
    still gets a log rather than an empty page).
    """
    if rec.get("carrier_type") == "SquadronCarrier":
        return False
    cid = rec.get("carrier_id")
    if owned_id is None:
        return True
    return cid == owned_id


def _coords(rec: dict, known: dict | None = None) -> tuple[list | None, bool]:
    """(position, exact?) for one arrival, in descending order of trust:

    1. The ``CarrierJump`` ``StarPos`` — you were aboard, so the game stated it.
    2. The system's exact position from your own travels. The commander very
       often flies the same systems the carrier does, and a ``FSDJump`` there
       states the position exactly, so an off-board hop is usually still exact.
    3. An offline id64 decode, which resolves to the **boxel origin** rather than
       the system. Measured against real journal positions that's 8–45 ly out,
       which is enough to push a legitimate 499 ly hop over a carrier's 500 ly
       maximum — hence ``coords_exact`` and the UI's ``≈``.
    """
    if rec.get("star_pos"):
        return list(rec["star_pos"]), True
    pos = (known or {}).get(rec.get("system"))
    if pos:
        return list(pos), True
    addr = rec.get("address")
    if addr:
        try:
            return list(id64.decode_coords(int(addr))), False
        except Exception:
            pass
    return None, False


def build(records: list[dict], owned_id: int | None = None,
          known_positions: dict | None = None) -> dict:
    """Fold records into the carrier's ordered hop log.

    ``known_positions`` maps system name -> exact ``[x, y, z]`` (the commander's
    own travels); see ``_coords`` for why that matters more than it sounds.

    **When a hop happened vs when we heard about it.** ``CarrierLocation`` fires
    when the game feels like it — typically when you next open the carrier panel
    — so its timestamp can trail the actual arrival by hours. One real example:
    the carrier reached Blaa Phoe XW-F b27-15 at 07:03, and the position report
    confirming it didn't arrive until 17:40. The jump *request* carries a
    ``DepartureTime``, which is when the carrier actually goes, so an arrival is
    dated by the request that named that system whenever one exists. (This is
    what EDDiscovery shows, and it agrees to the second.)

    A request only counts if it was never cancelled and its departure isn't in
    the future relative to the report that confirmed the arrival — so a cancelled
    plot can never date, or invent, a hop.

    ``distance`` is to the previous hop and is None when either end's coordinates
    couldn't be resolved — never silently zero. ``distance_exact`` is true only
    when *both* ends are exact, since one decoded endpoint is enough to skew it.
    """
    mine = [r for r in records if _is_own(r, owned_id)]
    mine.sort(key=lambda r: r["ts"])

    # Requests are intent, not movement. They're kept only to date the arrivals
    # they named; a cancel retires the most recent outstanding one, which is the
    # one the game cancels.
    requests: list[dict] = []
    cancelled = 0
    for rec in mine:
        if rec["kind"] == "request":
            requests.append({**rec, "cancelled": False})
        elif rec["kind"] == "cancel":
            cancelled += 1
            for req in reversed(requests):
                if not req["cancelled"]:
                    req["cancelled"] = True
                    break

    def departure_for(system, reported_at):
        """The latest live request that named this system and had already
        departed by the time the arrival was reported."""
        best = None
        for req in requests:
            if req["cancelled"] or req.get("system") != system:
                continue
            dep = req.get("departure")
            if not dep or dep > reported_at:
                continue
            if best is None or dep > best:
                best = dep
        return best

    hops: list[dict] = []
    prev = None

    for rec in mine:
        if rec["kind"] != "position":
            continue
        if hops and hops[-1]["system"] == rec.get("system"):
            continue

        pos, exact = _coords(rec, known_positions)
        dist = None
        if pos and prev and prev["star_pos"]:
            dist = math.dist(pos, prev["star_pos"])

        departure = departure_for(rec.get("system"), rec["ts"])
        # Never let a departure time reorder the log behind the previous arrival.
        if departure and hops and departure < hops[-1]["arrived_at"]:
            departure = None

        hops.append({
            "arrived_at": departure or rec["ts"],
            "reported_at": rec["ts"],
            "arrival_from_departure": bool(departure),
            "system": rec.get("system"),
            "id64": rec.get("address"),
            "star_pos": pos,
            "coords_exact": exact,
            "distance": dist,
            "distance_exact": bool(exact and prev and prev["coords_exact"]),
            "aboard": bool(rec.get("aboard")),
            "departure_at": departure,
        })
        if pos:
            prev = hops[-1]

    measured = [h["distance"] for h in hops if h["distance"] is not None]
    return {
        "hops": hops,
        "cancelled_requests": cancelled,
        "totals": {
            "hops": max(len(hops) - 1, 0),   # the first entry is where we found it, not a jump
            "distance": sum(measured),
            "measured_hops": len(measured),
            "exact_hops": sum(1 for h in hops[1:] if h["distance_exact"]),
            "aboard": sum(1 for h in hops[1:] if h["aboard"]),
            "off_board": sum(1 for h in hops[1:] if not h["aboard"]),
            "systems": len({h["system"] for h in hops if h["system"]}),
        },
    }
