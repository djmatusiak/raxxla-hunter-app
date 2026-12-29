"""Saved Spansh route reader/writer.

Reads Spansh plotter job exports dropped into ``spanshRoutes/`` and turns each
into an ordered waypoint list the dashboard can render. Every waypoint is
cross-referenced against local journal data (via :mod:`sweep`) so you can see
which legs you've already flown. Reading is pure file access — no network
calls, in keeping with the "don't hit Spansh unless asked" rule. Importing a
route is also a pure file write; it's the browser (or you, pasting from
Spansh's own site) doing the actual fetch, not this app.

A Spansh plotter export is::

    {"job", "parameters", "result": [ {name, id64, x, y, z, jumps, bodies:[…]} ], "state", "status"}

Different plotter types (exobiology, road-to-riches, …) share this envelope;
only the per-body detail varies, which we read defensively. An optional
``"label"`` string, not part of Spansh's own export, overrides the
source→destination display name once imported — set by ``rename_route``.

The **fleet-carrier** plotter is the one export that breaks that shape: its
``result`` is an object, and the stops live in ``result.jumps``::

    {"result": {"jumps": [ {name, id64, x, y, z, distance, fuel_used,
                            must_restock, tritium_in_market, has_icy_ring,
                            is_system_pristine} ], "capacity", …}}

``_stops`` flattens both into one ordered waypoint list so a carrier route
tracks systems through the same journal cross-reference, chips, filters and
map as every other saved route. Carrier-only per-leg detail (tritium burn,
restock stops, icy rings) rides along in each waypoint's ``carrier`` block —
we track where the carrier goes, we don't re-plot the jumps.
"""
import json
import os
import re
import time
from pathlib import Path

from sweep import (_status, _lookup_local, _scan_progress, _mapping_progress,
                   _primary_star_from_journal, is_fully_mapped)
from body_features import features_from_spansh_bodies, features_from_journal, ordered
from scoring import score_system

try:
    import system_channels
except ImportError:
    system_channels = None

from carrier_fuel import TANK_CAPACITY
from config import CFG

ROUTES_DIR = CFG.routes_dir


def _list_files() -> list[Path]:
    if not ROUTES_DIR.is_dir():
        return []
    return sorted(ROUTES_DIR.glob("*.json"))


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_atomic(path: Path, doc: dict) -> None:
    """Temp file + atomic rename so a crash mid-write can't corrupt a saved
    route or leave a partially-written import behind."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc), encoding="utf-8")
    os.replace(tmp, path)


def _safe_stem(name: str) -> str:
    """A filesystem-safe basename stem: letters/digits/space/hyphen/underscore
    only, collapsed and capped — readable (unlike a hash) since this becomes
    the file the commander sees and renames in the UI."""
    stem = re.sub(r"[^A-Za-z0-9 _-]", "_", name).strip(" _-")
    return (stem or "route")[:80]


def _unique_path(stem: str) -> Path:
    """``stem.json`` in ROUTES_DIR, or ``stem-2.json``/``stem-3.json``... if taken."""
    path = ROUTES_DIR / f"{stem}.json"
    n = 2
    while path.exists():
        path = ROUTES_DIR / f"{stem}-{n}.json"
        n += 1
    return path


def _resolve(filename: str) -> Path:
    """``filename`` matched against the basename only — no path traversal."""
    match = next((p for p in _list_files() if p.name == filename), None)
    if match is None:
        raise LookupError(f"no saved route named '{filename}'")
    return match


def is_carrier_route(doc: dict) -> bool:
    """True for a fleet-carrier plotter export (``result.jumps``, not ``result``)."""
    result = doc.get("result")
    return isinstance(result, dict) and isinstance(result.get("jumps"), list)


def _stops(doc: dict) -> list[dict]:
    """The ordered stop list, whichever plotter shape the export came from.

    Ship plotters put waypoints in ``result``; the carrier plotter puts them in
    ``result.jumps``. Everything downstream reads one list.
    """
    result = doc.get("result")
    if isinstance(result, list):
        return result
    if isinstance(result, dict) and isinstance(result.get("jumps"), list):
        return result["jumps"]
    return []


def _endpoints(doc: dict) -> tuple[str | None, str | None]:
    """(source, destination) system names.

    Ship exports carry both as names in ``parameters``. The carrier export only
    stores id64s there, so its endpoints come from the first and last stop —
    which is also what you actually want to read on the route card.
    """
    params = doc.get("parameters") or {}
    src, dst = params.get("source"), params.get("destination")
    if src and dst:
        return src, dst
    stops = _stops(doc)
    if not stops:
        return src, dst
    return src or stops[0].get("name"), dst or stops[-1].get("name")


def import_route(payload: dict, name: str | None = None) -> dict:
    """Save a Spansh plotter export (already-parsed JSON) into ROUTES_DIR.

    Accepts both the ship plotters' ``result`` list and the fleet-carrier
    plotter's ``result.jumps``. Raises ``ValueError`` if ``payload`` is neither
    — everything else is read defensively elsewhere, so this is the one shape
    check that matters.
    """
    if not isinstance(payload, dict) or not (
        isinstance(payload.get("result"), list) or is_carrier_route(payload)
    ):
        raise ValueError(
            "not a Spansh plotter export — expected a 'result' list, "
            "or a fleet-carrier export with 'result.jumps'"
        )
    src, dst = _endpoints(payload)
    stem = _safe_stem(
        name or f"{'Carrier ' if is_carrier_route(payload) else ''}"
        f"{src or 'route'} to {dst or ''}"
        f" {time.strftime('%Y-%m-%d %H%M%S')}"
    )
    path = _unique_path(stem)
    ROUTES_DIR.mkdir(parents=True, exist_ok=True)
    _write_atomic(path, payload)
    return _summarise(path, payload)


def rename_route(filename: str, new_label: str) -> dict:
    """Set the display label shown in place of source→destination.

    This is a label rewrite inside the file, not a filesystem rename — the
    underlying ``file`` id (used by every other endpoint) never changes, so a
    rename can't orphan a route the UI already has selected.
    """
    path = _resolve(filename)
    doc = _load(path)
    doc["label"] = new_label.strip()
    _write_atomic(path, doc)
    return _summarise(path, doc)


def delete_route(filename: str) -> None:
    path = _resolve(filename)
    path.unlink()


def _body_value(body: dict) -> int:
    """Best value for a body: landmark (bio/geo) value if present, else scan+map."""
    lv = body.get("landmark_value")
    if lv:
        return int(lv)
    return int((body.get("estimated_scan_value") or 0) + (body.get("estimated_mapping_value") or 0))


def _landmark_summary(bodies: list[dict]) -> list[dict]:
    """Flatten each body's landmarks into ``{body, subtype, count, value}`` rows."""
    out = []
    for b in bodies or []:
        for lm in b.get("landmarks") or []:
            out.append({
                "body": b.get("name"),
                "subtype": lm.get("subtype") or lm.get("type"),
                "count": lm.get("count") or 1,
                "value": lm.get("value") or 0,
            })
    return out


def _summarise(path: Path, doc: dict) -> dict:
    params = doc.get("parameters") or {}
    result = _stops(doc)
    carrier = is_carrier_route(doc)
    # A carrier stop *is* one jump, so its leg count is the stop count minus the
    # start; ship exports count the FSD jumps each waypoint costs.
    total_jumps = (max(len(result) - 1, 0) if carrier
                   else sum(int(wp.get("jumps") or 0) for wp in result))
    total_value = sum(_body_value(b) for wp in result for b in (wp.get("bodies") or []))
    has_bio = any(
        (lm.get("type") not in (None, "Geology"))
        for wp in result for b in (wp.get("bodies") or []) for lm in (b.get("landmarks") or [])
    )
    src, dst = _endpoints(doc)
    summary = {
        "file": path.name,
        "label": doc.get("label"),
        "job": doc.get("job"),
        "state": doc.get("state"),
        "status": doc.get("status"),
        "source": src,
        "destination": dst,
        "loop": str(params.get("loop") or "0") in ("1", "true", "True"),
        "jump_range": params.get("range"),
        "radius": params.get("radius"),
        "min_value": params.get("min_value"),
        "avoid_thargoids": bool(params.get("avoid_thargoids")),
        "waypoints": len(result),
        "total_jumps": total_jumps,
        "total_value": total_value,
        "kind": "Fleet Carrier" if carrier else ("Exobiology" if has_bio else "Route"),
        "carrier": carrier,
    }
    if carrier:
        summary.update(_carrier_summary(doc, result))
    return summary


def _carrier_summary(doc: dict, stops: list[dict]) -> dict:
    """Carrier-only totals: distance flown, tritium burnt, restocks, mining stops.

    Read from the export alone — the plotter already did the fuel maths, and
    re-deriving it here would only invent a second answer to the same question.

    ``pristine_stops`` deliberately counts icy-ring-**and**-pristine stops, not
    every pristine system. Pristine reserves are a better yield on the same
    rings; a pristine system with no icy ring is no tritium to you at all, so
    counting it would inflate the only number here you'd fly out of your way for.
    """
    result = doc.get("result") or {}
    params = doc.get("parameters") or {}
    restocks = [s for s in stops if s.get("must_restock")]
    return {
        "total_ly": sum(float(s.get("distance") or 0) for s in stops),
        "tritium_used": sum(int(s.get("fuel_used") or 0) for s in stops),
        "restock_stops": len(restocks),
        "restock_total": sum(int(s.get("restock_amount") or 0) for s in restocks),
        "icy_ring_stops": sum(1 for s in stops if s.get("has_icy_ring")),
        "pristine_stops": sum(1 for s in stops
                              if s.get("has_icy_ring") and s.get("is_system_pristine")),
        "capacity": result.get("capacity") or params.get("capacity"),
        "capacity_used": result.get("capacity_used") or params.get("capacity_used"),
        # What the carrier was *told* to be holding when the plot was made — with
        # calculate_starting_fuel set this is usually 0, and the first stop's
        # restock_amount is the whole load the route needs.
        "tritium_stored": result.get("tritium_stored") or params.get("tritium_amount"),
    }


def _carrier_leg(wp: dict, projected: dict | None = None) -> dict:
    """Per-stop carrier detail: the leg in, what it cost, and what's left aboard.

    ``tritium_in_market`` is Spansh's name for the tritium sitting in **your own
    carrier's** market — its reserve, not stock some station is selling. It's the
    number that actually drains: it falls by exactly ``fuel_used`` each jump
    while the tank stays topped up from it, and only once it hits 0 does
    ``fuel_in_tank`` start falling. Surfaced as ``tritium_onboard`` so nothing
    downstream can re-read it as a market listing.

    ``projected`` is this stop's row from :func:`project_carrier` — the same two
    numbers recomputed from what the carrier really holds. Kept beside Spansh's
    rather than replacing them, so the plot's own answer stays inspectable.
    """
    return {
        **({"projected_tank": projected["tank"],
            "projected_reserve": projected["reserve"],
            "projected_short": projected["short"]} if projected else {}),
        "distance": round(float(wp.get("distance") or 0), 1),
        "distance_to_destination": round(float(wp.get("distance_to_destination") or 0), 1),
        "fuel_used": int(wp.get("fuel_used") or 0),
        "fuel_in_tank": int(wp.get("fuel_in_tank") or 0),
        "restock": bool(wp.get("must_restock")),
        "restock_amount": int(wp.get("restock_amount") or 0),
        "tritium_onboard": int(wp.get("tritium_in_market") or 0),
        # Somewhere to mine more tritium, rather than somewhere to buy it.
        "icy_ring": bool(wp.get("has_icy_ring")),
        "pristine": bool(wp.get("is_system_pristine")),
        "is_destination": bool(wp.get("is_desired_destination")),
    }


def project_carrier(stops: list[dict], tank: int, reserve: int,
                    from_index: int = 0) -> dict:
    """Re-run the fuel projection from what the carrier is *actually* holding.

    Spansh's own columns are calculated from whatever you told its form — for a
    plot made with "calculate starting fuel" that's an empty carrier, so it
    demands you load the entire trip's tritium even when it's already aboard.
    Same per-leg burn, real starting numbers.

    Burn-then-top-up, matching how the plotter reports it: the tank shows full
    while the reserve drains, and only starts falling once the reserve is gone.
    ``from_index`` is the stop you're parked at — its leg is behind you.

    Returns route-level totals plus ``per_stop`` (indexed by stop) so each row
    can show the tank/reserve you'll actually arrive with.
    """
    ahead = stops[from_index + 1:]
    needed = sum(int(s.get("fuel_used") or 0) for s in ahead)
    per_stop = {from_index: {"tank": tank, "reserve": reserve, "short": False}}
    dry_index = strands_at = None

    for offset, stop in enumerate(ahead):
        i = from_index + 1 + offset
        tank -= int(stop.get("fuel_used") or 0)
        short = tank < 0
        if short and strands_at is None:
            strands_at = i
        tank = max(tank, 0)
        moved = min(reserve, TANK_CAPACITY - tank)
        tank, reserve = tank + moved, reserve - moved
        if reserve == 0 and dry_index is None:
            dry_index = i
        per_stop[i] = {"tank": tank, "reserve": reserve, "short": short}

    aboard = per_stop[from_index]["tank"] + per_stop[from_index]["reserve"]
    return {
        "from_index": from_index,
        "from_system": stops[from_index].get("name") if stops else None,
        "stops_ahead": len(ahead),
        "ly_ahead": sum(float(s.get("distance") or 0) for s in ahead),
        "aboard": aboard,
        "needed": needed,
        # Positive: tritium to spare. Negative: what you must find en route.
        "spare": aboard - needed,
        "reachable": strands_at is None,
        "strands_at": strands_at,
        "strands_system": stops[strands_at].get("name") if strands_at is not None else None,
        "dry_index": dry_index,
        "dry_system": stops[dry_index].get("name") if dry_index is not None else None,
        "arrive_tank": per_stop[len(stops) - 1]["tank"] if stops else 0,
        "arrive_reserve": per_stop[len(stops) - 1]["reserve"] if stops else 0,
        "minable_ahead": sum(1 for s in ahead if s.get("has_icy_ring")),
        "per_stop": per_stop,
    }


def list_routes() -> list[dict]:
    """Summaries for every saved route file (skips anything unparseable)."""
    out = []
    for p in _list_files():
        try:
            out.append(_summarise(p, _load(p)))
        except (json.JSONDecodeError, OSError, KeyError, TypeError, ValueError):
            continue
    return out


def _current_stop_index(stops: list[dict], current_system: str | None) -> int:
    """Which stop you're parked at, or 0 if you're not on the route.

    Searched from the end: a route that revisits a system (or loops) should
    anchor to the *latest* time you pass through it, not the first.
    """
    if not current_system:
        return 0
    want = current_system.lower()
    for i in range(len(stops) - 1, -1, -1):
        if (stops[i].get("name") or "").lower() == want:
            return i
    return 0


def get_route(filename: str, local_systems: dict, fuel: dict | None = None,
              current_system: str | None = None) -> dict:
    """Full waypoint list for one file, cross-referenced against journal data.

    ``filename`` is matched against the basename only — no path traversal.
    Raises ``LookupError`` if no such file, ``ValueError`` if it won't parse.

    ``fuel`` is a ``carrier_fuel.fold`` ledger. Given one with a known reserve,
    a carrier route is re-projected from what the carrier is really holding,
    anchored at ``current_system`` — Spansh's own fuel columns are only ever an
    assumption about a carrier it never saw.
    """
    match = _resolve(filename)
    try:
        doc = _load(match)
    except (json.JSONDecodeError, OSError) as e:
        raise ValueError(f"could not read '{filename}': {e}") from e

    summary = _summarise(match, doc)
    carrier = summary["carrier"]
    lower_index = {k.lower(): v for k, v in local_systems.items()}

    # Re-project the fuel before building rows, so each stop can carry the tank
    # and reserve you'll really arrive with rather than Spansh's assumption.
    projection = None
    if carrier and fuel and fuel.get("reserve_known") and fuel.get("tank") is not None:
        stops = _stops(doc)
        anchor = _current_stop_index(stops, current_system)
        projection = project_carrier(stops, int(fuel["tank"]), int(fuel["reserve"]), anchor)
        projection["anchored"] = bool(current_system) and anchor > 0
    summary["projection"] = projection

    waypoints = []
    for i, wp in enumerate(_stops(doc)):
        name = wp.get("name")
        if not name:
            continue
        local = lower_index.get(name.lower()) or _lookup_local(name, local_systems)
        bodies = wp.get("bodies") or []
        # Notable-body tags from the route export's own bodies unioned with your
        # journal scans of this system (if you've been there).
        features = ordered(features_from_spansh_bodies(bodies) | features_from_journal(local))

        # The rest of this mirrors sweep._enrich's journal-derived fields, so a
        # route waypoint renders with the identical chip set as a Spiral Sweep
        # row (mapped/notable/anomaly/codex/...) wherever you've actually flown
        # it — no network call, same as everywhere else that reads `local`.
        # Waypoints you haven't visited simply come back at zero, exactly like
        # an unvisited sweep row; click through for an on-demand EDSM/Spansh pull.
        status = _status(local)
        mapped_n, planets_n = _mapping_progress(local)
        scanned_n, scannable_n = _scan_progress(local)
        manual_mapped = bool(local and local.get("manually_resolved")
                            and (local.get("resolution") or {}).get("fully_mapped"))
        notable_score = anomaly_score = 0
        notable_finds: list = []
        anomaly_flags: list = []
        hits: list = []
        if local and system_channels is not None:
            try:
                rep = system_channels.scan(name, local)
                notable_score, notable_finds = rep.notable_score, rep.notable_findings
                anomaly_score, anomaly_flags = rep.anomaly_score, rep.anomaly_flags
            except Exception:
                pass
            hits = score_system(local).get("hits") or []

        waypoints.append({
            "index": i,
            "name": name,
            "id64": wp.get("id64"),
            "coords": [wp.get("x"), wp.get("y"), wp.get("z")],
            "jumps": wp.get("jumps") or 0,
            "value": sum(_body_value(b) for b in bodies),
            "body_count": len(bodies),
            "landmarks": _landmark_summary(bodies),
            "features": features,
            "status": status,
            "bio_total": local.get("bio_total", 0) if local else 0,
            "bio_analysed": local.get("bio_analysed", 0) if local else 0,
            "first_discovery": bool(local and local.get("first_discovery")),
            # Every waypoint came out of Spansh's own search results, so unlike
            # a sweep row it can never be "uncharted" — the community already
            # has it by construction.
            "community": "known",
            "bodies_mapped": mapped_n,
            "bodies_mappable": planets_n,
            "your_bodies": scanned_n,
            "scannable_bodies": scannable_n,
            "fully_mapped": is_fully_mapped(status, mapped_n, planets_n, manual_mapped),
            "notable_score": notable_score, "notable_finds": notable_finds,
            "anomaly_score": anomaly_score, "anomaly_flags": anomaly_flags,
            "codex_count": len(local.get("codex", [])) if local else 0,
            "primary_star": _primary_star_from_journal(local),
            "hits": hits,
            **({"carrier": _carrier_leg(wp, (projection or {}).get("per_stop", {}).get(i))}
               if carrier else {}),
        })

    summary["waypoints_list"] = waypoints
    return summary
