"""Flask app — Raxxla Hunter dashboard."""
import collections
import hashlib
import functools
import json
import math
import os
import re
import sqlite3
import subprocess
import sys
import threading
from datetime import datetime, timezone
from collections import defaultdict
import time
import urllib.error
import urllib.parse
from flask import Flask, jsonify, send_from_directory, request, Response
from pathlib import Path

from parser import parse_all, JOURNAL_DIR, journal_files
from scoring import rank_systems, score_system
from lore import (OLD_WORLDS_CLUSTER, OTHER_LORE_SYSTEMS, GUARDIAN_BEACONS,
                   BREADCRUMBS, LORE_SIGNALS, RAXXLA_ANCHORS)
import sweep
import unrecorded
import routes as saved_routes
import carrier_finance
import carrier_fuel
import carrier_log
import bio_conditions
import resolved
import notes
import contacts
import contact_store
import carrier_watch
import signals
import canonn
import canonn_codex
import contact_watch
import lighthouse
import map_places
import local_superlatives
import superlative_records
import regions
import canon
import stellar
import claims
import saves
import server_control
import updates
import versions
import planner
import powerplay
import naming
import boxel
import boxel_survey
import bio_values
import body_globe
import body_notes
import system_channels
import system_export
import body_features
import rarity_detectors
import orbits
import procgen
import id64
import parser as parser_module
import diskcache
import net_gateway
import cache_status
import dashboard
import deposit_layout
import deposit_ore
import deposit_shape
import deposit_store
import marked_pictures
import mining_bodies
import mining_scoring
import surface_position
import mining_sessions
import mining_finder
import combat_scoring
import combat_sessions
import combat_contacts
import crime_scoring
import avatar
import raxxla_story
import colonisation_scoring
import colonisation_architect
import colonisation_data
import colonisation_finder
import colonisation_model
import colonisation_layout
import colonisation_markets
import colonisation_plans
import colonisation_raven
import colonisation_stock
import suit_events
import trading_scoring
import wing_scoring
import mission_scoring
import operations_scoring
import conflict_zones
import community_goal_scoring
from config import CFG
from version import VERSION
import config as config_module

from http_config import (
    EDSM_BATCH_TIMEOUT,
    EDSM_TIMEOUT,
    SPANSH_SEARCH_URL,
    SPANSH_TIMEOUT,
)

CACHE_DIR = CFG.cache_dir
CACHE_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(__name__, static_folder="static", static_url_path="")
server_control.install_guards(app, CFG.host, csp=server_control.APP_CSP)

_cache = {"data": None}
_state_lock = threading.Lock()
_state_changed = threading.Condition(_state_lock)
# Signals "a parse finished" to callers waiting to share it (see data()). A
# second condition on the same lock rather than reusing `_state_changed`, whose
# waiters are the SSE streams — those should wake for a journal change, not for
# every parse that happens to complete.
_parse_done = threading.Condition(_state_lock)
_parsing = False
_state_version = 0
# The last parse that finished, even if a journal write has since superseded
# it. While you fly the game writes every couple of seconds and a full parse
# of a long history takes ~30 s (2026-10, a laptop), so a fresh parse is stale
# before it's done: waiting for one on every request left every data route
# hanging past a minute. Serve this instead and re-parse in the background.
_stale = None
# Bumped when a background parse lands, so SSE clients refetch and see it.
_data_gen = 0
_known_files: dict = {}  # path -> (mtime, size)
_watcher_started = False

# --- idle watchdog: drop to standby once every browser tab is gone ---
# `_sse_clients` is the number of open /api/events connections, i.e. open tabs
# — the same stream the live-status dot already rides on, so there is no
# separate heartbeat to add. `_last_active` is when that count last hit zero;
# initialised to boot time so a server started (e.g. via the launch page's
# Start button) and never visited still gets the same grace period before
# it stops itself.
_activity_lock = threading.Lock()
_sse_clients = 0
_last_active = time.time()
_idle_watchdog_started = False


def data():
    """Parse-and-cache with a version check so a slow parse started before a
    journal change can never clobber the invalidation the watcher issued
    while it was running (that would silently serve stale data until the
    *next* journal event happened to come along).

    Concurrent callers share one parse. A page load fires ~8 requests at once
    and the server is threaded, so on a cold cache every one of them used to
    start its own full walk of every journal — eight parses, eight times the
    work, for one answer they all wanted equally. Whoever gets there first
    parses; the rest wait on `_parse_done` and take the result.

    Once any parse has finished, an invalidated cache no longer blocks
    anyone: the last finished parse (`_stale`) is served at once and a single
    background parse refreshes it, announced to SSE clients when it lands.
    While you fly that keeps every page answering instantly, at most one
    parse behind, instead of each request waiting out a ~30 s parse that a
    journal write had already made stale.
    """
    global _parsing, _stale
    while True:
        with _state_lock:
            cached = _cache["data"]
            if cached is not None:
                return cached
            if _stale is not None:
                if not _parsing:
                    _parsing = True
                    threading.Thread(target=_background_parse, args=(_state_version,),
                                     daemon=True).start()
                return _stale
            version = _state_version
            if _parsing:
                # Someone is already doing exactly this work. Wait for it and
                # re-check rather than duplicating it. The timeout is a
                # liveness guard, not a schedule: a spurious wake just re-loops.
                _parse_done.wait(timeout=60)
                continue
            _parsing = True
            break

    try:
        parsed = parse_all()
    except BaseException:
        with _state_lock:
            _parsing = False
            _parse_done.notify_all()
        raise
    with _state_lock:
        _parsing = False
        _stale = parsed
        if _state_version == version:
            _cache["data"] = parsed
        _parse_done.notify_all()
        return _cache["data"] if _cache["data"] is not None else parsed


def _background_parse(version: int) -> None:
    """Refresh `_stale` (and the cache, if no journal changed meanwhile)."""
    global _parsing, _stale, _data_gen
    try:
        parsed = parse_all()
    except Exception:
        with _state_lock:
            _parsing = False
            _parse_done.notify_all()
        return
    with _state_lock:
        _parsing = False
        _stale = parsed
        if _state_version == version:
            _cache["data"] = parsed
        _data_gen += 1
        _parse_done.notify_all()
        _state_changed.notify_all()


def _change_seq() -> int:
    """What SSE clients watch: journal changes, background parses landing, and
    outside news that needs no re-parse (a tracked carrier seen on EDDN)."""
    return _state_version + _data_gen + _ext_gen


_ext_gen = 0
_ext_last = 0.0


def _notify_external(force: bool = False) -> None:
    """Tell open tabs to refetch without invalidating the parse. A carrier
    sitting still can be re-reported every few seconds (someone browsing its
    market), so repeats are held to one refresh a minute; a move always goes."""
    global _ext_gen, _ext_last
    if not force and time.time() - _ext_last < 60:
        return
    with _state_lock:
        _ext_gen += 1
        _ext_last = time.time()
        _state_changed.notify_all()


# Payloads that are pure, expensive functions of one parse. `data()` hands out
# a single cached dict per parse and swaps it wholesale when the watcher
# invalidates, so keying on that dict's *identity* is exactly "same save
# state" — a stale entry is unreachable the moment a journal changes, with no
# separate invalidation to keep in step. The dict itself is held (not just its
# id) so an id can't be recycled onto a different object under a live key.
#
# Worth it because the live refresh re-fetches the active tab on every journal
# event: without this, sitting in the Jump Log while flying rebuilt the same
# 3,800-system index every couple of seconds.
_derived_lock = threading.Lock()
_derived_cache: dict = {}
_derived_for = None


def derived(key: str, build):
    """Return ``build()``'s result for the current parse, computing it once."""
    global _derived_for
    d = data()
    with _derived_lock:
        if _derived_for is not d:
            _derived_cache.clear()
            _derived_for = d
        if key in _derived_cache:
            return _derived_cache[key]
    # Built outside the lock: these take hundreds of milliseconds, and holding
    # the lock would serialise the parallel tab fetches a page load fires off.
    # A racing duplicate build is wasted work, never a wrong answer.
    value = build()
    with _derived_lock:
        if _derived_for is d:
            _derived_cache[key] = value
    return value


def derived_json(key: str, build):
    """`derived`, but caching the serialized body for a big, read-only payload.

    The system index is 3.5 MB of JSON that nothing on this side ever reads
    back. Holding the response text costs half what holding the Python objects
    does (3.5 MB against 7.3), and re-encoding it per request — ~60 ms — was
    all that was left of the endpoint once the build itself was cached.
    """
    body = derived(key, lambda: json.dumps(build()))
    return app.response_class(body, mimetype="application/json")


def _snapshot_journal_dir():
    """Cheap fingerprint of (path -> (mtime, size)) for every journal."""
    snap = {}
    for p in journal_files():
        try:
            st = p.stat()
            snap[str(p)] = (st.st_mtime, st.st_size)
        except OSError:
            continue
    return snap


def _watcher_loop():
    """Poll the journal dir every 2s; on any change, bump version and wake SSE clients."""
    global _state_version, _known_files
    while True:
        try:
            snap = _snapshot_journal_dir()
            changed = False
            with _state_lock:
                if snap != _known_files:
                    _known_files = snap
                    _state_version += 1
                    _cache["data"] = None
                    _state_changed.notify_all()
                    changed = True
            # Market.json is rewritten with each market visit (alongside the
            # journal's Market event); keep your own colonies' snapshots
            # before the next dock overwrites it.
            if changed:
                _col_capture_market()
        except Exception:
            pass
        time.sleep(2)


def _start_watcher_once():
    global _watcher_started
    if not _watcher_started:
        _watcher_started = True
        t = threading.Thread(target=_watcher_loop, daemon=True, name="journal-watcher")
        t.start()


def _idle_watchdog_loop():
    """Every 5s, drop to standby if no tab has had a live connection open for
    `CFG.auto_stop_idle_minutes`. Closing the last tab is what starts the
    clock — `_sse_clients` hitting zero — not a fixed schedule, so a tab left
    open overnight never triggers this and a reload's brief connect/reconnect
    gap (well under the default 2 minutes) never does either."""
    idle_limit = CFG.auto_stop_idle_minutes * 60
    if idle_limit <= 0:
        return
    while True:
        time.sleep(5)
        with _activity_lock:
            clients, idle_for = _sse_clients, time.time() - _last_active
        if clients == 0 and idle_for >= idle_limit:
            if server_control.DESKTOP:
                return server_control.DESKTOP.quit()
            print(f"  [idle watchdog] no browser tab for {idle_for:.0f}s — "
                  f"dropping to standby", flush=True)
            server_control.exec_after_response(server_control.python_cmd("standby.py"))
            return  # about to become a different process image


def _start_idle_watchdog_once():
    global _idle_watchdog_started
    if not _idle_watchdog_started:
        _idle_watchdog_started = True
        t = threading.Thread(target=_idle_watchdog_loop, daemon=True, name="idle-watchdog")
        t.start()


@app.route("/")
def index():
    return send_from_directory("static", "index.html")


@app.route("/avatar.png")
def api_avatar_picture():
    """The commander's picture (avatar.py). A 404 is the page's cue to show an initial."""
    found = avatar.load()
    if not found:
        return jsonify({"error": "no picture"}), 404
    return Response(found[0], mimetype=found[1], headers={"Cache-Control": "no-cache"})


@app.route("/api/avatar", methods=["POST", "DELETE"])
def api_avatar():
    """POST the bytes of a picture to use it, or DELETE to go back to an initial."""
    if denial := _control_denial():
        return jsonify({"error": denial}), 403
    if request.method == "DELETE":
        avatar.remove()
        return jsonify({"ok": True})
    if (request.content_length or 0) > avatar.MAX_BYTES:
        return jsonify({"error": "That picture is too big."}), 413
    try:
        avatar.save(request.get_data())
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True})


def _bump_state():
    """Invalidate the parsed cache and signal SSE clients to refetch."""
    global _state_version
    with _state_lock:
        _cache["data"] = None
        _state_version += 1
        _state_changed.notify_all()


@app.route("/api/refresh", methods=["POST"])
def refresh():
    _cache["data"] = None
    return jsonify({"ok": True, "data": _summary()})


def _summary():
    d = data()
    visits = sum(s.get("visits", 0) for s in d["systems"].values())
    # Visited = journal-confirmed (visits>0) OR present in the recovered
    # VisitedStarsCache export. Resolved-stub records (visits=0, not in cache)
    # stay excluded so marking a never-visited lore system doesn't inflate it.
    visited_systems = sum(
        1 for s in d["systems"].values()
        if s.get("visits", 0) > 0 or s.get("in_visited_cache")
    )
    cache_only = sum(1 for s in d["systems"].values() if s.get("cache_only"))
    honked = sum(1 for s in d["systems"].values() if s.get("honked"))
    fully_fss = sum(1 for s in d["systems"].values() if s.get("fully_fss"))
    cur = d.get("current_system")
    cur_rec = d["systems"].get(cur) if cur else None
    you = None
    if cur_rec:
        pos = cur_rec.get("star_pos")
        if not pos and cur_rec.get("system_address"):
            pos = list(id64.decode_coords(int(cur_rec["system_address"])))
        you = {"name": cur, "star_pos": pos,
               "dist_from_sol": cur_rec.get("dist_from_sol")}
    return {
        "commander": d["commander"],
        "credits": d.get("credits"),
        # Personal wallet + carrier bank — a carrier balance is just as
        # spendable as personal credits (transfer it back any time), so "liquid"
        # means both, not just what's on your ship. Carrier-only if personal
        # credits were never seen (no LoadGame yet), never silently 0.
        "credits_liquid_total": (
            (d.get("credits") or 0) + ((d.get("carrier") or {}).get("balance") or 0)
            if d.get("credits") is not None or (d.get("carrier") or {}).get("balance") is not None
            else None
        ),
        "ship": d.get("ship"),               # current ship — see parser.py's Loadout handling
        "current_system": d.get("current_system"),
        "you": you,                         # your ship's current position (galaxy map)
        "carrier": d.get("carrier"),        # your fleet carrier's position + name
        "journal_dir": str(JOURNAL_DIR),
        "journal_dir_exists": JOURNAL_DIR.exists(),
        "journal_files": len(d["journal_files"]),
        "sessions": len(d["sessions"]),
        "systems_visited": visited_systems,
        "systems_from_cache": cache_only,
        "total_jumps": visits,
        "systems_honked": honked,
        "systems_fully_fss": fully_fss,
        "codex_entry_count": len(d["codex_entries"]),
        "event_counts": d["event_counts"],
    }


@app.route("/api/dashboard")
def api_dashboard():
    """Collection ledger: what you have, what's missing, what's nearest.

    Replaces the old Overview. The organising idea is that the to-do list is
    the *gap* in the collection rather than a separate list, so found and
    unfound live in one place and cannot drift apart.

    Pure-local — every figure is a journal read or a catalog join, so it is
    cached per parse (see `derived`). This is the first fetch of every page
    load and it re-runs on every live refresh, but the ledger cannot move until
    the journals do.
    """
    return jsonify(derived("dashboard",
                           lambda: dashboard.build(data(), bio_log=_cached_biology_log())))


@app.route("/api/dashboard/<key>")
def api_dashboard_rows(key):
    """Every item in one ledger category, collected or not.

    A card claiming "0 of 65" must be able to show the 65. Green gas giants and
    first discoveries have no tab of their own, so the card expands in place
    rather than navigating somewhere that shows different data.
    """
    d = data()
    rows = dashboard.rows(key, d, bio_log=_cached_biology_log() if key == "biology" else None)
    out = {"key": key, "rows": rows, "count": len(rows),
           "have": sum(1 for r in rows if r["have"]),
           # What a distance on these rows measures — it is not the same thing
           # in every category, and an unexplained column invites wrong reads.
           "dist_means": dashboard.DIST_MEANS.get(key)}
    if key == "codex":
        # The game shows one region at a time; show every region at once.
        out["matrix"] = dashboard.codex_matrix(d)
    if key == "poi":
        # The Catalogued POI tab is the good table now; the card answers what it
        # doesn't — best-rated, unvisited, near you.
        out["brief"] = dashboard.poi_brief(d)
    if key == "biology":
        # The tab does full breakdowns; the card answers "what's left where I am"
        # and "what did I just sell" without dumping 100 species rows.
        out["brief"] = dashboard.biology_brief(d, _cached_biology_log())
    if key == "green_giants":
        # Temperature is a confirmed contributor and found 2 GGGs in the game's
        # history. Reported as a delta, never as a match — see the docstring.
        out["temperature_neighbours"] = dashboard.green_temperature_neighbours(d)
        # Which (class, region) pairs are spent — i.e. where a future find would
        # arrive silent and need tracking by hand.
        out["silent_zones"] = dashboard.green_silent_zones(d)
        # Classes where a green example would be the first ever reported.
        out["frontier"] = dashboard.green_class_frontier(d)
        # Bodies your own journals cannot rule out (the codex is silent for them).
        out["blind_spot"] = dashboard.green_blind_spot(d)
        # Your own giants the cloud-ladder model says render green.
        out["predicted"] = dashboard.green_predicted(d)
    return jsonify(out)


@app.route("/api/summary")
def summary():
    return jsonify(_summary())


@app.route("/api/jumps")
def jumps():
    d = data()
    return jsonify(d["jumps"])


@app.route("/api/systems")
def systems():
    limit = int(request.args.get("limit", 200))
    return jsonify(rank_systems(data()["systems"], limit=limit))


@app.route("/api/galaxy")
def galaxy():
    """Every visited system with coordinates — for the galaxy map.

    Unlike /api/systems (top-N ranked candidates, far null-score systems
    filtered out), this returns the full visited footprint: journal systems
    plus the recovered VisitedStarsCache export. Includes deep-space systems
    thousands of LY out that never score on Sol-proximity breadcrumbs.

    Pure local computation, so cached per parse (see `derived`) — it is 1.1 MB
    rebuilt from scratch every time the galaxy map redraws.
    """
    return derived_json("galaxy", _build_galaxy)


def _build_galaxy():
    out = []
    held = getattr(data().get("powerplay"), "systems", {})
    for name, rec in data()["systems"].items():
        pos = rec.get("star_pos")
        if not pos:
            continue  # can't plot without coordinates
        visited = rec.get("visits", 0) > 0 or rec.get("in_visited_cache")
        if not visited:
            continue  # skip resolved-but-never-visited lore stubs
        s = score_system(rec)
        out.append({
            "name": name,
            "star_pos": pos,
            "dist_from_sol": rec.get("dist_from_sol"),
            "score": s["score"],
            "hits": s["hits"],
            "visits": rec.get("visits", 0),
            "honked": rec.get("honked", False),
            "fully_fss": rec.get("fully_fss", False),
            "first_discovery": bool(rec.get("first_discovery")),
            "in_journals": rec.get("in_journals", False),
            "cache_only": rec.get("cache_only", False),
            "generated_name": rec.get("generated_name", False),
            "in_dump": rec.get("in_dump"),
            # Community catalogued POIs at this system (Guardian/Thargoid/beacon/…)
            "poi_kinds": canonn.kinds_for(name, rec.get("system_address")),
            "region": regions.region_for_id64(rec.get("system_address")) or regions.region_for_pos(pos),
            "powerplay": held.get(name),
        })
    return out


def _map_places() -> dict:
    d = data()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    link, locate = lighthouse.load(), _mission_locate(d)
    out = map_places.gather(link, mission_scoring.board(d.get("mission_log", []), now)["active"], locate, CACHE_DIR / "map_places.json")
    for p in out["places"]:
        p["region"] = regions.region_for_pos(p["star_pos"])
    return {**out, "connected": bool(link), "site": lighthouse.SITE, "power": getattr(d.get("powerplay"), "power", None)}


@app.route("/api/map-places")
def map_places_view():
    """The systems your squad, your jobs and your missions are about, and which of them
    nobody here knows the position of. No network."""
    return jsonify(_map_places())


@app.route("/api/map-places/find", methods=["POST"])
def map_places_find():
    """Ask EDSM where the missing ones are: one press, one request for every 50."""
    if denial := _control_denial():
        return jsonify({"error": denial}), 403
    try:
        map_places.look_up(_map_places()["missing"], CACHE_DIR / "map_places.json", EDSM_BATCH_TIMEOUT)
    except net_gateway.NetworkRefused as e:
        return jsonify({"error": f"Nothing was sent: {e}."}), 400
    except (OSError, ValueError):
        return jsonify({"error": "EDSM could not answer. Try again later."}), 400
    return jsonify(_map_places())


@app.route("/api/system-index")
def system_index():
    """Every visited system, enriched with the SAME local-only fields Spiral
    Sweep and Routes already compute per row (sweep._enrich / routes.get_route)
    — scan/map progress, notable/anomaly score, feature tags, unclaimed credit
    — so any view (Jump Log, and formerly Anomalies/Leftovers) can render the
    identical chip set from one bulk fetch instead of reinventing a narrower
    slice of the same facts per tab.

    Deliberately excludes anything that needs a network call or a per-system
    disk-cache read (EDSM/Spansh merge, `_cached_arrival_discoverer`) — those
    only make sense for the bounded system sets Sweep/Routes work with, not a
    bulk dump of a whole journal history. Pure local computation, same as
    /api/galaxy and /api/system/<name>.

    Being pure local computation is also why it's cached per parse (see
    `derived`): the detector/signal scan behind these rows runs over every
    visited system, and the answer cannot change until the journals do.
    """
    return derived_json("system_index", _build_system_index)


def _build_system_index():
    out = []
    for name, rec in data()["systems"].items():
        pos = rec.get("star_pos")
        if not pos:
            continue
        visited = rec.get("visits", 0) > 0 or rec.get("in_visited_cache")
        if not visited:
            continue

        status = sweep._status(rec)
        mapped_n, planets_n = sweep._mapping_progress(rec)
        scanned_n, scannable_n = sweep._scan_progress(rec)
        manual_mapped = bool(
            rec.get("manually_resolved") and (rec.get("resolution") or {}).get("fully_mapped"))
        fully_mapped = sweep.is_fully_mapped(status, mapped_n, planets_n, manual_mapped)

        notable_score = anomaly_score = 0
        notable_finds: list = []
        anomaly_flags: list = []
        anomaly_findings: list = []
        try:
            rep = system_channels.scan(name, rec)
            notable_score, notable_finds = rep.notable_score, rep.notable_findings
            anomaly_score, anomaly_flags = rep.anomaly_score, rep.anomaly_flags
            # `anomaly_findings` carries the structured {category, detail} pairs
            # (hand_placed / phenomena / nonhuman / wanderer / …) — anomaly_flags
            # is display strings, not filterable by category.
            anomaly_findings = rep.anomaly_findings
        except Exception:
            pass

        s = score_system(rec)
        c = claims.system_claims(rec)
        features = body_features.ordered(body_features.features_from_journal(rec))

        out.append({
            "name": name,
            "star_pos": pos,
            "dist_from_sol": rec.get("dist_from_sol"),
            "score": s["score"],
            "hits": s["hits"],
            "visits": rec.get("visits", 0),
            "status": status,
            "honked": rec.get("honked", False),
            "fully_fss": rec.get("fully_fss", False),
            "honk_progress": rec.get("honk_progress", 0.0),
            "fully_mapped": fully_mapped,
            "bodies_mapped": mapped_n,
            "bodies_mappable": planets_n,
            "your_bodies": scanned_n,
            "scannable_bodies": scannable_n,
            "captured": bool(rec.get("honked") and rec.get("bodies")),
            "pre_log_survey": bool(
                (rec.get("honk_progress") or 0) >= 1.0
                and not rec.get("fully_fss")
                and scanned_n < scannable_n),
            "unresolved_uss": rec.get("unresolved_uss", 0),
            # From the journal's own FSDJump.Population, not an EDSM lookup —
            # used to exclude inhabited systems from the "unhonked" facet the
            # same way parser.unhonked_anomalies does (honking a station system
            # earns no first-discovery credit, so it's not a real gap).
            "population": rec.get("population", 0),
            "first_discovery": bool(rec.get("first_discovery")),
            "first_disc_bodies": rec.get("first_disc_bodies", 0),
            "ha_likely": rec.get("ha_likely", False),
            "in_journals": rec.get("in_journals", False),
            "cache_only": rec.get("cache_only", False),
            "generated_name": rec.get("generated_name", False),
            "in_dump": rec.get("in_dump"),
            "bio_total": rec.get("bio_total", 0),
            "bio_analysed": rec.get("bio_analysed", 0),
            "codex_count": len(rec.get("codex") or []),
            "features": features,
            "primary_star": sweep._primary_star_from_journal(rec),
            "notable_score": notable_score,
            "notable_finds": notable_finds,
            "anomaly_score": anomaly_score,
            "anomaly_flags": anomaly_flags,
            "anomaly_categories": sorted({f["category"] for f in anomaly_findings}),
            "poi_kinds": canonn.kinds_for(name, rec.get("system_address")),
            "unmapped_bodies": c["unmapped"],
            "unmapped_value": c["unmapped_value"],
            "bio_unprobed": c["bio_unprobed"],
            "bio_signals": c["bio_signals"],
        })
    return out


def _mark_known_carriers(rows: list[dict]) -> None:
    """Flag your own carrier (`my_carrier`), ones you've linked to a commander in
    Contacts (`carrier_of`, plus `carrier_tracked` if you track them), and ones
    flying your squadron's tag (`my_squadron`)."""
    carriers = [r for r in rows if r.get("category") == "carrier"]
    if not carriers:
        return
    owners = {t["carrier"]: t for t in contact_store.all_info().values() if t.get("carrier")}
    d = data()
    mine = (d.get("carrier") or {}).get("callsign")
    tag = contacts.my_squadron_tag(_contacts_snapshot(d)["people"])
    for r in carriers:
        name = (r.get("signal_name") or "").strip().upper()
        callsign = contacts.callsign(name)
        owner = owners.get(callsign) or {}
        r["my_carrier"] = bool(mine) and callsign == mine
        r["carrier_of"] = owner.get("name")
        r["carrier_tracked"] = bool(owner.get("tracked"))
        r["my_squadron"] = bool(tag) and (
            name.startswith(f"[{tag}]")
            or (r.get("signal_type") == "SquadronCarrier"
                and name.rsplit("|", 1)[-1].strip() == tag))


@app.route("/api/system/<name>")
def system_detail(name):
    rec = data()["systems"].get(name)
    if not rec:
        return jsonify({"error": "not found"}), 404
    # One classified row per distinct signal, with first/last sighting. These
    # are copies: the cached record's own signal dicts are left untouched.
    out = dict(rec)
    classified = signals.collapse(rec.get("signals") or [])
    _mark_known_carriers(classified)
    out["signals"] = classified
    out["signal_summary"] = signals.summarize(classified)
    out["notables"] = signals.system_notables(rec)
    # Three independent channels: exploration value / notable rarities / Raxxla
    # anomaly — kept separate on purpose (see system_channels).
    out["channels"] = system_channels.scan(name, rec).to_dict()
    # Community-catalogued points of interest for this system (Canonn / GEC).
    out["canonn_sites"] = canonn.sites_for(name, rec.get("system_address"))
    out["note"] = notes.get(name)
    # Per-body rarity (notable-channel detectors, scoped to one body) and
    # wanderer/eccentric-orbit anomaly flags (orbits.odd_orbits) — surfaced on
    # the body row itself so a rare find doesn't only show up in the system
    # roll-up. Copy bodies (and each body) before annotating: `rec` is the
    # shared cached record, not ours to mutate.
    odd_by_body = {o.body: o for o in orbits.odd_orbits(rec)}
    bodies_out = {}
    for bid, b in (rec.get("bodies") or {}).items():
        nb = dict(b)
        findings = rarity_detectors.detect_body(b)
        if findings:
            nb["rarity"] = sorted(
                ({"category": f.category, "detail": f.detail, "weight": f.weight}
                 for f in findings),
                key=lambda f: -f["weight"],
            )
        odd = odd_by_body.get(b.get("name"))
        if odd:
            nb["anomaly"] = {"kind": odd.kind, "detail": odd.detail, "weight": odd.weight}
        bodies_out[bid] = nb
    out["bodies"] = bodies_out
    return jsonify(out)


@app.route("/api/system/<name>/globe")
def api_system_globe(name):
    """Planets with something to pin on them, for the 3D view. Local, no network."""
    d = data()
    rec = d["systems"].get(name)
    if not rec:
        return jsonify({"error": "not found"}), 404
    deposits = [x for x in _deposit_payload()["deposits"] if x["system"] == name]
    ore = _deposit_ore(d)[0] if deposits else {}
    return jsonify({"bodies": body_globe.build(name, rec, (d.get("landings") or {}).get(name, []), deposits, ore)})


_lighthouse_auto = lighthouse.Auto()
_lighthouse_spotter = lighthouse.Spotter()
_lighthouse_asking = lighthouse.Asking()
_lighthouse_placer = lighthouse.Placer()
_lighthouse_keeper = lighthouse.Keeper()


def _lighthouse_auto_loop():
    """Does nothing unless you switched on sending for your squad's faction, systems or contacts, or for your own distances, or asked to join a
    squad and wait for its answer. It waits for a parse someone else asked for, and never starts one."""
    while True:
        time.sleep(10)
        try:
            d = _cache["data"] or _stale
            if d and lighthouse.asking() and not _lighthouse_blocked(d):
                _lighthouse_asking.turn((d.get("login") or {}).get("squadron"))
            link = lighthouse.load() if d else {}
            if not (link.get("auto") or link.get("spot") or link.get("place") or link.get("keep")) or _lighthouse_blocked(d):
                continue
            commander = CFG.commander or d.get("commander")
            _lighthouse_auto.turn(commander, d.get("faction_watch"))
            _lighthouse_spotter.turn(commander, _contact_book(d))
            _lighthouse_placer.turn(commander, _whereabouts(d))
            _lighthouse_keeper.turn(commander, (d.get("login") or {}).get("squadron"), d,
                                    lambda link: [o for o in _lighthouse_orders(d, link) if o["have"] and (o["newer"] or not o["sent_at"])],
                                    lambda o: _lighthouse_send(d, o, commander, o["extras"]))
        except Exception as e:
            print(f"  [lighthouse] {type(e).__name__}: {e}", flush=True)


def _start_lighthouse_auto():
    threading.Thread(target=_lighthouse_auto_loop, daemon=True, name="lighthouse-auto").start()


def _lighthouse_orders(d, link) -> list[dict]:
    """The systems your squad keeps, beside what you have on each."""
    orders = []
    for o in link.get("orders", []):
        rec = lighthouse.record(d["systems"], o["system"])
        seen = (rec or {}).get("last_seen")
        have, was = lighthouse.have(rec, d.get("mining_hotspots", [])), link.get("sent", {}).get(o["id"])
        # Sent by a version that kept no fingerprint: having been back is all there is to go by.
        newer = (was != lighthouse.print_of(_lighthouse_survey(d, o, False, False)) if have and was
                 else bool(seen and o["sent_at"] and seen[:19] > o["sent_at"][:19]))
        extras = link.get("extras", {}).get(o["id"], {})
        if have and o["sent_at"] and not newer and extras.get("deposits"):
            newer = link.get("sent_deposits", {}).get(o["id"]) != lighthouse.deposits_print(_lighthouse_survey(d, o, False, True))
        orders.append({**o, "extras": extras, "have": have, "last_seen": seen, "newer": bool(o["sent_at"]) and newer})
    return orders


def _lighthouse_send(d, order, commander, ticked: dict) -> None:
    extras = {k: ticked.get(k) is True for k in ("notes", "deposits")}
    lighthouse.send(order, commander, _lighthouse_survey(d, order, **extras), extras, _lighthouse_survey(d, order, False, False))


def _whereabouts(d) -> dict | None:
    """The system you are in and where in the galaxy that is."""
    name = d.get("current_system")
    rec = d["systems"].get(name) if name else None
    pos = (rec or {}).get("star_pos") or (list(id64.decode_coords(int(rec["system_address"]))) if rec and rec.get("system_address") else None)
    return {"system": name, "position": list(pos)} if pos else None


def _lighthouse_faction(d, link) -> dict | None:
    if not link.get("faction"):
        return None
    f = link["faction"]
    return {"name": f["name"], "squad": f["squad"], "power": f["power"], "systems": len(f["seen"]), "auto": bool(link.get("auto")),
            "news": [{"system": s["system"], "seen_at": s["seen_at"]} for s in lighthouse.faction_news(link, d.get("faction_watch"))],
            "sent_at": link.get("faction_at"), "problem": _lighthouse_auto.problem if link.get("auto") else None}


def _contact_book(d) -> dict:
    """Everyone from the journals, with the places you logged by hand beside them."""
    book = d.get("contacts") or {}
    return {**book, "people": contact_watch.with_logged(book.get("people", []), contact_store.all_info(), d.get("systems") or {})}


def _lighthouse_contacts(d, link) -> dict | None:
    """Your squad's contact list, and beside each name when you last came across them. That part stays here."""
    if not link.get("contacts"):
        return None
    book = _contact_book(d)
    known = {contact_watch.slug(p["name"]): p for p in book.get("people", [])}
    met = {c["name"]: contact_watch.encounters(known[k])[-1:] for c in link["contacts"]["list"] if (k := contact_watch.slug(c["name"])) in known}
    return {"squad": link["contacts"]["squad"], "on": bool(link.get("spot")), "news": len(lighthouse.sightings(link, book)),
            "list": [{**c, "met": (met.get(c["name"]) or [None])[0]} for c in link["contacts"]["list"]],
            "sent_at": link.get("contacts_at"), "problem": _lighthouse_spotter.problem if link.get("spot") else None}


def _lighthouse_blocked(d) -> str | None:
    """Why this install won't talk to Lighthouse, or None. An install other computers
    can open would let them send in your name."""
    if CFG.host not in server_control.LOOPBACK:
        return "This Hunter can be opened from other computers, so it will not connect. Set host back to 127.0.0.1."
    if not (CFG.commander or d.get("commander")):
        return "There is no commander in your journals yet."
    return None


@app.route("/api/lighthouse")
def lighthouse_state():
    """The link to Lighthouse and the systems asked for when you last checked, beside
    what you have on each. Reads nothing from the network, and never shows the key."""
    d = data()
    link = lighthouse.load()
    now = derived("lighthouse_profile", lambda: lighthouse.profile(d, location=True, carrier_location=True))
    ask = lighthouse.asking() if not link else {}
    return jsonify({"connected": bool(link), "commander": CFG.commander or d.get("commander"), "squadron": (d.get("login") or {}).get("squadron"),
                    "ask": {k: ask.get(k) for k in ("squad", "commander", "squadron", "status", "asked_at")} if ask else None,
                    "blocked": _lighthouse_blocked(d), "checked_at": link.get("checked_at"), "orders": _lighthouse_orders(d, link),
                    "visits": {"news": [{"system": s["system"], "seen_at": s["seen_at"]} for s in lighthouse.visits(link, d)], "sent_at": link.get("visits_at"),
                               "on": bool(link.get("keep")), "problem": _lighthouse_keeper.problem if link.get("keep") else None},
                    "place": {"on": bool(link.get("place")), "problem": _lighthouse_placer.problem if link.get("place") else None},
                    "profile_at": link.get("profile_at"),
                    "profile": {"now": now, "changed": lighthouse.profile_changes(link.get("profile"), now),
                                "shown": lighthouse.profile_shown(link.get("profile"))}, "faction": _lighthouse_faction(d, link), "contacts": _lighthouse_contacts(d, link),
                    "squadron_faction": getattr(d.get("faction_watch"), "squadron_faction", None),
                    "jobs": [{**j, "war_sent": link.get("war_sent", {}).get(j["id"]), **lighthouse.job_bonds(j, d.get("bond_ledger"))} for j in link.get("jobs", [])],
                    "pushes": [lighthouse.push_ready(p, d) for p in link.get("pushes", [])], "chat": link.get("chat"), "site": lighthouse.SITE, "too_old": lighthouse.too_old})


def _lighthouse_survey(d, order, notes: bool, deposits: bool) -> dict:
    rec = lighthouse.record(d["systems"], order["system"])
    if not lighthouse.have(rec, d.get("mining_hotspots", [])):
        raise lighthouse.LighthouseError("You have no scans there yet.")
    name = rec["name"]
    here = (d.get("landings") or {}).get(name, [])
    saved = [x for x in deposit_store.all_deposits() if x["system"] == name] if deposits or here else []
    doc = lighthouse.survey(
        name, rec, d.get("mining_hotspots", []),
        notes=body_notes.for_system(name) if notes else None,
        deposits=[system_export.for_squad(_with_layout(x)) for x in saved] if deposits else None)
    # A landing beside a deposit you keep to yourself would give it away, so it stays out too.
    return {**doc, "pins": body_globe.pins(rec, here, [] if deposits else [x for x in saved if x.get("verdict") != "dud"])[:lighthouse.MAX_PINS]}


@app.route("/api/lighthouse/survey/<order_id>")
def lighthouse_survey(order_id):
    """Exactly what Send would send, before it goes. ?notes=1 and ?deposits=1 add those."""
    try:
        return jsonify(_lighthouse_survey(data(), lighthouse.find(order_id),
                                          request.args.get("notes") == "1", request.args.get("deposits") == "1"))
    except lighthouse.LighthouseError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/lighthouse/bonds/<job_id>")
def lighthouse_bonds(job_id):
    """Exactly what Send would send for a job. ?at= names each cash-in, once for each."""
    try:
        return jsonify(lighthouse.bonds(lighthouse.find_job(job_id), data().get("bond_ledger"), request.args.getlist("at")))
    except lighthouse.LighthouseError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/lighthouse/merits/<push_id>")
def lighthouse_merits(push_id):
    """Exactly what Send would send to a push for a power."""
    try:
        return jsonify(lighthouse.merits(lighthouse.find_push(push_id), data().get("powerplay")))
    except lighthouse.LighthouseError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/lighthouse/work/<push_id>")
def lighthouse_work(push_id):
    """Exactly what Send would send to a push for a faction."""
    try:
        return jsonify(lighthouse.work(lighthouse.find_push(push_id), data()))
    except lighthouse.LighthouseError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/lighthouse/faction")
def lighthouse_faction():
    """Exactly what Send would send to your squad's faction page."""
    try:
        return jsonify(lighthouse.faction_doc(lighthouse.load(), data().get("faction_watch")))
    except lighthouse.LighthouseError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/lighthouse/sightings")
def lighthouse_sightings():
    """Exactly what Send would tell your squad about the commanders on its list."""
    try:
        return jsonify(lighthouse.sightings_doc(lighthouse.load(), _contact_book(data())))
    except lighthouse.LighthouseError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/lighthouse/profile")
def lighthouse_profile():
    """Exactly what Update profile would send. ?location=1 and ?carrier_location=1 add those."""
    return jsonify(lighthouse.profile(data(), location=request.args.get("location") == "1",
                                      carrier_location=request.args.get("carrier_location") == "1"))


@app.route("/api/lighthouse/visits")
def lighthouse_visits():
    """What Send would tell your squad about the systems it watches."""
    try:
        return jsonify(lighthouse.visits_doc(lighthouse.load(), data()))
    except lighthouse.LighthouseError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/lighthouse/<action>", methods=["POST"])
def lighthouse_action(action):
    """connect {code}, squad {code} (which squad that is), ask {code} (to join it), asked (has it answered), welcome (where to
    make your login), take_back, disconnect, check, send {order, notes, deposits}, bonds {job, cash_ins},
    faction, join {push, in}, merits {push}, work {push}, visits, keep {on}, place {on}, auto {on}, sightings, spot {on}, picture (takes yours from your profile there), or profile {location, carrier_location}. Each is one press of a button on the Lighthouse page and at most one request to the site."""
    if denial := _control_denial():
        return jsonify({"error": denial}), 403
    d = data()
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    commander, squadron_now = CFG.commander or d.get("commander"), (d.get("login") or {}).get("squadron")
    try:
        if action == "disconnect":                 # always possible, whatever else is wrong
            return jsonify({"told": lighthouse.disconnect()})
        if blocked := _lighthouse_blocked(d):
            raise lighthouse.LighthouseError(blocked)
        if action == "connect":
            lighthouse.connect(str(body.get("code") or ""), commander)
        elif action == "squad":
            name, squadron = lighthouse.who(d.get("login"), CFG.commander)
            return jsonify({**lighthouse.find_squad(str(body.get("code") or "")), "commander": name, "squadron": squadron})
        elif action == "ask":
            lighthouse.ask_to_join(str(body.get("code") or ""), *lighthouse.who(d.get("login"), CFG.commander))
            _lighthouse_asking.again()
        elif action == "asked":
            if lighthouse.look_asked() == "connected":
                lighthouse.check(commander, squadron_now)
        elif action == "welcome":
            url = lighthouse.welcome()
            _lighthouse_asking.again()
            return jsonify({"url": url})
        elif action == "take_back":
            lighthouse.take_back()
        elif action == "check":
            lighthouse.check(commander, squadron_now)
        elif action == "send":
            order = lighthouse.find(str(body.get("order") or ""))
            _lighthouse_send(d, order, commander, body)
        elif action == "bonds":
            job = lighthouse.find_job(str(body.get("job") or ""))
            chosen = body.get("cash_ins") if isinstance(body.get("cash_ins"), list) else []
            lighthouse.send_bonds(job, commander, lighthouse.bonds(job, d.get("bond_ledger"), chosen))
        elif action == "join":
            lighthouse.join(str(body.get("push") or ""), commander, body.get("in") is True)
        elif action == "merits":
            push = lighthouse.find_push(str(body.get("push") or ""))
            lighthouse.send_merits(push, commander, lighthouse.merits(push, d.get("powerplay")))
        elif action == "work":
            push = lighthouse.find_push(str(body.get("push") or ""))
            lighthouse.send_work(push, commander, lighthouse.work(push, d))
        elif action == "faction":
            lighthouse.send_faction(commander, d.get("faction_watch"))
        elif action == "visits":
            lighthouse.send_visits(commander, d)
        elif action == "keep":
            lighthouse.set_keep(body.get("on") is True)
            _lighthouse_keeper.again()
        elif action == "place":
            lighthouse.set_place(body.get("on") is True, commander, _whereabouts(d))
            _lighthouse_placer.problem = None
        elif action == "auto":
            lighthouse.set_auto(body.get("on") is True)
            _lighthouse_auto.rest_until = 0.0
        elif action == "sightings":
            lighthouse.send_sightings(commander, _contact_book(d))
        elif action == "spot":
            lighthouse.set_spot(body.get("on") is True)
            _lighthouse_spotter.again()
        elif action == "picture":
            avatar.save(lighthouse.picture(commander))
        elif action == "profile":
            lighthouse.send_profile(commander, lighthouse.profile(
                d, location=body.get("location") is True, carrier_location=body.get("carrier_location") is True))
        else:
            return jsonify({"error": "no such action"}), 404
    except lighthouse.LighthouseError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True})


@app.route("/api/system/<name>/resolve", methods=["POST"])
def system_resolve(name):
    """Mark a system as manually complete. Body: {fully_fss?, fully_mapped?, note?}."""
    body = request.get_json(silent=True) or {}
    entry = resolved.set_resolved(
        name,
        fully_fss=bool(body.get("fully_fss", True)),
        fully_mapped=bool(body.get("fully_mapped", True)),
        note=str(body.get("note", "")),
    )
    _bump_state()
    return jsonify({"ok": True, "system": name, "resolution": entry})


@app.route("/api/system/<name>/resolve", methods=["DELETE"])
def system_unresolve(name):
    removed = resolved.clear(name)
    _bump_state()
    return jsonify({"ok": True, "system": name, "removed": removed})


@app.route("/api/resolved")
def api_resolved():
    return jsonify(resolved.all_resolved())


@app.route("/api/system/<name>/note")
def system_note_get(name):
    """A note can exist for a system with zero journal data (a pre-log lead,
    or one you haven't flown to yet) — this never 404s the way /api/system/
    does, so the modal can show it either way."""
    return jsonify({"system": name, "note": notes.get(name)})


@app.route("/api/system/<name>/note", methods=["POST"])
def system_note_set(name):
    """Set (or overwrite) the free-text note on one system. Body: {text, category}.
    category is one of notes.CATEGORIES; unrecognised values fall back to 'cool'."""
    body = request.get_json(silent=True) or {}
    text = str(body.get("text", "")).strip()
    if not text:
        return jsonify({"error": "text is required"}), 400
    entry = notes.set_note(name, text, str(body.get("category", "cool")))
    _bump_state()
    return jsonify({"ok": True, "system": name, "note": entry})


@app.route("/api/system/<name>/note", methods=["DELETE"])
def system_note_clear(name):
    removed = notes.clear(name)
    _bump_state()
    return jsonify({"ok": True, "system": name, "removed": removed})


@app.route("/api/notes")
def api_notes():
    """Every system note you've left, position-enriched so the Notes page can
    sort like every other list in the app. Pure-local — notes.json + your
    own journals, no network."""
    d = data()
    systems = d["systems"]
    cur = d.get("current_system")
    origin = (systems.get(cur) or {}).get("star_pos") if cur else None
    rows = []
    for name, entry in notes.all_notes().items():
        rec = systems.get(name) or {}
        pos = rec.get("star_pos")
        dist_here = _dist(pos, origin)
        rows.append({
            "system": name,
            **entry,
            "star_pos": pos,
            "region": rec.get("region"),
            "dist_from_sol": rec.get("dist_from_sol"),
            "dist_from_here": round(dist_here, 1) if dist_here is not None else None,
        })
    rows.sort(key=lambda r: r["updated_at"], reverse=True)
    return jsonify({
        "origin": cur if origin else None,
        "categories": {k: notes.CATEGORY_LABELS[k] for k in notes.CATEGORIES},
        "notes": rows,
    })


@app.route("/api/survey-gaps")
def api_survey_gaps():
    """Your own unfinished business — unhonked systems, genuinely partial FSS
    surveys (vs. ones already complete before your journals began), and
    unresolved USS. The Leftovers tab's "mine" lens, next to claims.py's
    "someone else's unclaimed credit" lens."""
    items = data()["survey_gaps"]
    type_filter = request.args.get("type")
    if type_filter:
        items = [a for a in items if a["type"] == type_filter]
    return jsonify(items[:500])


@app.route("/api/anomaly-log")
def api_anomaly_log():
    """Every journaled system the ◈ anomaly channel (system_channels.py)
    flags as Raxxla-relevant, grouped by category. Pure-local — a re-read of
    your own journals, no network."""
    d = data()
    systems = d["systems"]
    cur = d.get("current_system")
    origin = (systems.get(cur) or {}).get("star_pos") if cur else None
    result = dashboard.anomaly_log(d, origin)
    result["origin"] = cur if origin else None
    return jsonify(result)


@app.route("/api/codex")
def codex():
    """The in-game Codex as a searchable lore archive: your discoveries deduped
    (they re-log on revisits), grouped by category, distance-from-Sol enriched,
    with the Xenological/Guardian lore entries flagged. Tourist beacons live on
    the Catalogued POI tab (canonn.catalog_pois) — that catalogue already
    carries beacon name/body/rating for every system the community knows, not
    just the ones you personally detected the signal in, so this route doesn't
    duplicate it."""
    d = data()
    systems = d["systems"]

    def _dist(sys_name):
        rec = systems.get(sys_name or "")
        return rec.get("dist_from_sol") if rec else None

    def _pos(sys_name):
        """Position, so the tab can measure from YOU and not only from Sol.
        rowDistance() reads star_pos; a Sol-distance alone leaves the header's
        Sol/you toggle showing nothing on this tab."""
        rec = systems.get(sys_name or "")
        return rec.get("star_pos") if rec else None

    # Dedupe by (entry_id or name, system); a NEW flag on any occurrence sticks.
    seen = {}
    for e in d["codex_entries"]:
        key = (e.get("entry_id") or e.get("name"), e.get("system"))
        cur = seen.get(key)
        if cur is None:
            row = dict(e)
            row["dist_from_sol"] = _dist(e.get("system"))
            row["star_pos"] = _pos(e.get("system"))
            row["guardian"] = "guardian" in (e.get("category", "") + e.get("subcategory", "")).lower() \
                or (e.get("category") == "Xenological")
            seen[key] = row
        else:
            cur["is_new"] = cur["is_new"] or e.get("is_new", False)
    entries = list(seen.values())
    # NEW first, then Xenological/Guardian, then nearest-Sol.
    entries.sort(key=lambda r: (not r["is_new"], not r["guardian"],
                                r["dist_from_sol"] if r["dist_from_sol"] is not None else 9e18))

    by_category = {}
    regions = set()
    for r in entries:
        by_category[r["category"]] = by_category.get(r["category"], 0) + 1
        if r.get("region"):
            regions.add(r["region"])

    # Frontier's own lifetime counters, straight off the journal `Statistics`
    # dump. This tab is built from journals and is therefore a floor — the
    # pre-journal era is missing — so rather than caveat that in prose, report
    # the real total beside what the archive can actually show and let the gap
    # speak. Nothing here is estimated or scaled; these are the game's numbers.
    _stats = d.get("statistics") or {}
    _expl, _exo = _stats.get("Exploration") or {}, _stats.get("Exobiology") or {}
    lifetime = {
        "systems_visited": _expl.get("Systems_Visited"),
        "first_footfalls": _expl.get("First_Footfalls"),
        "planet_footfalls": _expl.get("Planet_Footfalls"),
        "exploration_profits": _expl.get("Exploration_Profits"),
        "organic_data": _exo.get("Organic_Data"),
        "first_logged": _exo.get("First_Logged"),
        "first_logged_profits": _exo.get("First_Logged_Profits"),
        "organic_profits": _exo.get("Organic_Data_Profits"),
        "organic_systems": _exo.get("Organic_Systems"),
        "organic_planets": _exo.get("Organic_Planets"),
    }

    return jsonify({
        "lifetime": lifetime,
        "totals": {
            "entries": len(entries),
            "new": sum(1 for r in entries if r["is_new"]),
            "guardian": sum(1 for r in entries if r["guardian"]),
            "systems": len({r["system"] for r in entries if r["system"]}),
            "regions": len(regions),
            "by_category": by_category,
        },
        "entries": entries,
        # The game shows one region at a time. Showing every region at once is
        # the thing it refuses to do, so the tab leads with it.
        "matrix": dashboard.codex_matrix(d),
        # Your first discoveries live here rather than in a card of their own:
        # this tab is the record of what you found, and the codex is only half
        # of that. rows() already joins bodies/mapped/unsold per system.
        "firsts": dashboard.rows("firsts", d),
    })


@app.route("/api/stats")
def stats():
    """Commander lifetime totals: liquid credits + net worth + exploration and
    exobiology profits (from the journal's `Statistics` dump), cross-checked with
    what this app has actually parsed.

    Cached per parse (see `derived`): the header reads it on every page load,
    and the non-human count alone re-scans the signals of every system.
    """
    # Powerplay is worked out here, not cached: its week turns over whether you play or not.
    return jsonify({**derived("stats", _build_stats), "powerplay": powerplay.summary(data().get("powerplay"))})


def _build_stats():
    d = data()
    st = d.get("statistics") or {}
    st_ts = st.get("timestamp")
    systems = d["systems"]
    first_disc = sum(1 for s in systems.values() if s.get("first_discovery") is True)
    bio_analysed = sum(s.get("bio_analysed", 0) for s in systems.values())
    nonhuman = sum(1 for r in systems.values()
                   if any(signals.system_notables(r).get(k) for k in ("thargoid", "guardian")))
    # Earnings turned in AFTER the Statistics snapshot — the app is live, the dump
    # is only rewritten on game load, so this closes the gap the user sees.
    since = {"exploration": 0, "organic": 0}
    for s in d.get("sales") or []:
        if st_ts and s.get("timestamp") and s["timestamp"] > st_ts:
            since[s["kind"]] = since.get(s["kind"], 0) + (s.get("earnings") or 0)

    records = _stats_records(systems)
    cgs = d.get("community_goals") or {}
    bio_totals = community_goal_scoring.organic_sale_totals(d.get("sales") or [], cgs)
    trade_totals = community_goal_scoring.trade_totals(d.get("trading_log") or [], cgs)
    voucher_totals = community_goal_scoring.voucher_totals(d.get("voucher_log") or [], cgs)
    mission_totals = community_goal_scoring.mission_totals(d.get("mission_log") or [], cgs)
    cg_list = []
    for cg in sorted(cgs.values(), key=lambda c: c.get("joined_at") or c.get("last_seen") or "", reverse=True):
        row = dict(cg)
        row["bio_match"] = bio_totals.get(cg.get("cgid"))
        row["trade_match"] = trade_totals.get(cg.get("cgid"))
        row["voucher_match"] = voucher_totals.get(cg.get("cgid"))
        row["mission_match"] = mission_totals.get(cg.get("cgid"))
        cg_list.append(row)
    return {
        "commander": d.get("commander"),
        "credits": d.get("credits"),
        "wealth": (st.get("Bank_Account") or {}).get("Current_Wealth"),
        "exploration": st.get("Exploration") or {},
        "exobiology": st.get("Exobiology") or {},
        "bank": st.get("Bank_Account") or {},
        "combat": st.get("Combat") or {},
        "trading": st.get("Trading") or {},
        "mining": st.get("Mining") or {},
        "carrier_balance": (d.get("carrier") or {}).get("balance"),
        "ranks": d.get("ranks") or {},
        "rank_progress": d.get("rank_progress") or {},
        # Newest-joined first. CommunityGoalJoin/CommunityGoal/CommunityGoalReward
        # merged per CGID in parser.py — see its CommunityGoal handling for why
        # PlayerContribution has no assumed unit.
        #
        # Each row also carries what your own log says you turned in at that
        # CG's system+station inside its active window (see
        # community_goal_scoring.py): `bio_match` for exobiology sales,
        # `trade_match` for MarketSell deliveries, `voucher_match` for bounty /
        # combat-bond cash-ins, `mission_match` for missions accepted there.
        # The journal never marks any of them as "for this CG" — all are
        # location+time matches, and none can see a CG this journal history
        # never recorded.
        "community_goals": cg_list,
        "statistics_at": st_ts,
        "since_snapshot": since,
        "has_statistics": bool(st),
        "ship_modules": d.get("ship_modules") or [],
        # Keyed by ShipID (JSON stringifies the int keys) so the frontend can
        # look up full Gear detail for any fleet ship that's ever produced a
        # Loadout event, not just the current one — see parser.py's Loadout
        # handling for the most-recent-per-ShipID tracking.
        "ship_loadouts": d.get("ship_loadouts") or {},
        "srv": d.get("srv"),
        "fighter": d.get("fighter"),
        # ShipID -> {"planetary"|"fighter": vehicle last seen in that ship's
        # hangar}, voided by a refit of that hangar (parser.finish_ship_vehicles).
        "ship_vehicles": d.get("ship_vehicles") or {},
        "fleet": d.get("fleet") or [],
        "death_records": sorted(d.get("death_records") or [],
                                key=lambda r: r.get("timestamp") or "", reverse=True),
        # App-derived (from what we've parsed), for a journal vs. game cross-check.
        "parsed": {
            "systems_in_journal": sum(1 for s in systems.values() if s.get("in_journals")),
            "first_discoveries": first_disc,
            "bio_genera_analysed": bio_analysed,
            "nonhuman_systems": nonhuman,
            "codex_entries": len(d["codex_entries"]),
        },
        "records": records,
    }


def _stats_records(systems: dict) -> dict:
    """Journal-derived leaderboards for the Biology tab: highest-payout bio
    systems (accurate Vista Genomics value), most-variety systems, and
    most-found genera. Trimmed to a top 5 each — a leaderboard past that
    length stops being a quick read. First-discovery/codex hotspot sectors
    used to live here too; cut as noise (the Codex tab is the exhaustive view
    of that same data, and neither answers a biology question)."""
    sys_bio = []
    genus_bodies: dict[str, int] = defaultdict(int)
    for name, rec in systems.items():
        val = 0
        genera: set[str] = set()
        bodies_with_bio = 0
        for b in (rec.get("bodies") or {}).values():
            organic = b.get("organic") or {}
            allg = set(list(organic.keys()) + (b.get("genera_present") or []))
            if not allg and not b.get("biological_count"):
                continue
            bodies_with_bio += 1
            for g in allg:
                genera.add(g)
                genus_bodies[g] += 1
                spp = (organic.get(g) or {}).get("species") or []
                val += max((bio_values.species_value(sp) for sp in spp),
                           default=bio_values.species_value(g))
        if val:
            sys_bio.append({
                "system": name, "sector": _sector_of(name),
                "value_base": val, "value_ff": val * bio_values.FIRST_FOOTFALL_MULT,
                "genera": len(genera), "bodies": bodies_with_bio,
                "dist_from_sol": rec.get("dist_from_sol"),
            })

    genus_ranked = sorted(
        ({"genus": g, "bodies": n, "value": bio_values.species_value(g)}
         for g, n in genus_bodies.items()),
        key=lambda x: -x["bodies"])

    return {
        "top_bio_systems": sorted(sys_bio, key=lambda s: -s["value_base"])[:5],
        "most_variety": sorted(sys_bio, key=lambda s: (-s["genera"], -s["value_base"]))[:5],
        "genus_ranked": genus_ranked[:5],
    }


_SECTOR_RE = re.compile(r"^(.+ [A-Z]{2}-[A-Z])")


def _sector_of(name: str) -> str:
    """The named sub-sector of a procedural system ('Col 359 Sector EN-J'),
    used to colour and group biology by region. Hand-authored names sector to
    their first word."""
    m = _SECTOR_RE.match(name or "")
    return m.group(1) if m else ((name or "?").split(" ")[0] or "?")


def _dist(a, b) -> float | None:
    if not a or not b:
        return None
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5


@app.route("/api/biology/log")
def biology_log():
    """Full exobiology catalogue: every body you've recorded biology on, with
    per-genus progress, species, accurate Vista Genomics value (base + x5 first
    footfall), sector, and distance from where you are now — plus species/genus
    roll-ups so the tab plans work, not just lists what's left behind."""
    # Cached per parse (see `derived`) — the dashboard build asks for this same
    # payload, so the two views share one computation instead of each paying.
    return jsonify(_cached_biology_log())


def _cached_biology_log() -> dict:
    """`_biology_log` for the current parse, computed once.

    Three callers want this exact payload — the Biology tab, the dashboard
    build, and the dashboard's biology card — and the ledger asks for it on
    every page load. Factoring it out stopped the double *parse*; caching it
    stops the double *build*.
    """
    return derived("biology_log", lambda: _biology_log(data()))


def _biology_log(d: dict) -> dict:
    """The payload behind /api/biology/log. Factored out so the dashboard can
    reuse it directly rather than paying for a second journal parse."""
    cur = d.get("current_system")
    cur_rec = d["systems"].get(cur) if cur else None
    cur_pos = None
    if cur_rec:
        cur_pos = cur_rec.get("star_pos")
        if not cur_pos and cur_rec.get("system_address"):
            cur_pos = list(id64.decode_coords(int(cur_rec["system_address"])))

    rows = []
    genera_seen: set[str] = set()
    species_seen: set[str] = set()
    # roll-ups keyed by species / genus, aggregating across all bodies
    by_species: dict[str, dict] = {}
    by_genus: dict[str, dict] = {}
    # Elite logs exobiology per galactic REGION — the same species in a new
    # region is a fresh codex entry — so "what's left here" is a real question
    # the galaxy-wide roll-ups cannot answer. See regions.py for how a region is
    # resolved (game-stated first, nearest-neighbour vote otherwise).
    resolver = regions.Resolver(d["systems"], d.get("codex_entries"))
    by_region: dict[str, dict] = {}
    # species -> {region: bodies} so a species row can say where it's been found
    species_regions: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)

    for name, rec in d["systems"].items():
        pos = rec.get("star_pos")
        if not pos and rec.get("system_address"):
            pos = list(id64.decode_coords(int(rec["system_address"])))
        dist_cur = _dist(pos, cur_pos)
        sector = _sector_of(name)
        loc = resolver.region_of(name, pos)
        region = loc["region"]
        for b in (rec.get("bodies") or {}).values():
            organic = b.get("organic") or {}
            genera = b.get("genera_present") or []
            if not organic and not genera and not b.get("biological_count"):
                continue
            genus_rows = []
            body_val = 0
            for g in sorted(set(list(organic.keys()) + genera)):
                p = organic.get(g) or {}
                status = ("analysed" if p.get("analyse", 0) > 0
                          else "partial" if (p.get("sample", 0) or p.get("log", 0))
                          else "detected")
                genera_seen.add(g)
                species = p.get("species") or []
                # best confirmed species value, else the genus fallback
                gval = (max(bio_values.species_value(sp) for sp in species)
                        if species else bio_values.species_value(g))
                body_val += gval
                for sp in species:
                    species_seen.add(sp)
                    sr = by_species.setdefault(sp, {
                        "species": sp, "genus": g, "value": bio_values.species_value(sp),
                        "bodies": 0, "analysed": 0, "nearest": None, "nearest_dist": None})
                    sr["bodies"] += 1
                    if region:
                        species_regions[sp][region] += 1
                    if status == "analysed":
                        sr["analysed"] += 1
                    if dist_cur is not None and (sr["nearest_dist"] is None or dist_cur < sr["nearest_dist"]):
                        sr["nearest_dist"] = dist_cur
                        sr["nearest"] = name
                gr = by_genus.setdefault(g, {
                    "genus": g, "species": set(), "bodies": 0, "analysed": 0,
                    "value_min": bio_values.species_value(g), "value_max": bio_values.species_value(g),
                    "nearest": None, "nearest_dist": None})
                gr["bodies"] += 1
                gr["species"].update(species)
                if status == "analysed":
                    gr["analysed"] += 1
                gr["value_min"] = min(gr["value_min"], gval)
                gr["value_max"] = max(gr["value_max"], gval)
                if status != "analysed" and dist_cur is not None and \
                        (gr["nearest_dist"] is None or dist_cur < gr["nearest_dist"]):
                    gr["nearest_dist"] = dist_cur
                    gr["nearest"] = name
                genus_rows.append({
                    "genus": g, "status": status,
                    "log": p.get("log", 0), "sample": p.get("sample", 0),
                    "analyse": p.get("analyse", 0),
                    "species": species, "value": gval,
                })
            analysed = sum(1 for gr in genus_rows if gr["status"] == "analysed")
            if region:
                rr = by_region.setdefault(region, {
                    "region": region, "species": set(), "genera": set(),
                    "bodies": 0, "systems": set(), "analysed": 0, "left_behind": 0,
                    "value_unclaimed": 0, "stated": False})
                rr["bodies"] += 1
                rr["systems"].add(name)
                rr["analysed"] += analysed
                rr["left_behind"] += len(genus_rows) - analysed
                rr["value_unclaimed"] += sum(gr["value"] for gr in genus_rows
                                             if gr["status"] != "analysed")
                rr["genera"].update(gr["genus"] for gr in genus_rows)
                rr["species"].update(sp for gr in genus_rows for sp in gr["species"])
                # Did the game itself name this region anywhere, or is the whole
                # region an inference? Shown in the UI rather than smoothed over.
                if loc["source"] == "codex":
                    rr["stated"] = True
            rows.append({
                "system": name, "body": b.get("name"),
                "planet_class": b.get("planet_class"),
                "region": region, "region_source": loc["source"],
                "sector": sector, "star_pos": pos,
                "dist_from_sol": rec.get("dist_from_sol"),
                "dist_from_current": round(dist_cur, 1) if dist_cur is not None else None,
                "bio_total": b.get("biological_count", 0),
                "mapped": b.get("mapped", False), "footfall": b.get("footfall", False),
                "genera": genus_rows,
                "value_base": body_val,
                "value_ff": body_val * bio_values.FIRST_FOOTFALL_MULT,
                # Is the x5 first-footfall bonus still on the table here?
                #
                # Measured against 186 attributed sales in this commander's own
                # journals: on bodies NOBODY had probed, Vista paid the bonus
                # **40 times out of 40**. On bodies someone had already mapped,
                # 13 of 117 (11%). So the honest predictor is not "who found the
                # system" but "has a probe ever been fired at this body" —
                # genera are only revealed by a DSS scan, so an unprobed body is
                # one whose biology nobody has seen.
                "first_footfall_open": claims.probe_open(b) or claims.first_discovered_by_you(b),
                "first_footfall_certain": claims.probe_open(b),
                "discovered_by_other": (b.get("was_discovered") is True),
                "analysed": analysed,
                "left_behind": len(genus_rows) - analysed,
            })

    rows.sort(key=lambda r: (-(r["bio_total"] or 0), r["dist_from_sol"] or 1e18))
    species_roll = sorted(by_species.values(), key=lambda s: -s["value"])
    genus_roll = []
    for gr in by_genus.values():
        gr["species"] = sorted(gr["species"])
        gr["species_count"] = len(gr["species"])
        gr["nearest_dist"] = round(gr["nearest_dist"], 1) if gr["nearest_dist"] is not None else None
        genus_roll.append(gr)
    genus_roll.sort(key=lambda g: -g["value_max"])
    # The codex is a SECOND, authoritative record of species-per-region: Elite
    # fires an entry the first time you log a species in a region, naming both.
    # It reaches systems whose scan detail the journals never captured, so fold
    # it in rather than relying on scan rows alone.
    for e in d.get("codex_entries") or []:
        if "Biolog" not in (e.get("category") or "") or not e.get("region"):
            continue
        # Codex names read "Bacterium Alcyoneum - Teal"; the colour is a variant
        # of the same species, so trim it back to the species itself.
        sp = (e.get("name") or "").split(" - ")[0].strip()
        if not sp or sp not in by_species:
            continue
        species_regions[sp].setdefault(e["region"], 0)
        rr = by_region.setdefault(e["region"], {
            "region": e["region"], "species": set(), "genera": set(),
            "bodies": 0, "systems": set(), "analysed": 0, "left_behind": 0,
            "value_unclaimed": 0, "stated": True})
        rr["stated"] = True
        rr["species"].add(sp)
        if by_species[sp].get("genus"):
            rr["genera"].add(by_species[sp]["genus"])

    for sr in species_roll:
        sr["nearest_dist"] = round(sr["nearest_dist"], 1) if sr["nearest_dist"] is not None else None
        counts = species_regions.get(sr["species"]) or {}
        sr["regions"] = [{"region": r, "bodies": n}
                         for r, n in sorted(counts.items(), key=lambda t: (-t[1], t[0]))]
        sr["region_count"] = len(counts)

    # Per-region ledger. There is NO published list of which species occur in
    # which region, so "remaining here" has no honest complete denominator. What
    # IS honest — and is the actionable list — is what you've logged in some
    # The full known "zoo" — every species bio_conditions.py has conditions
    # data for (ed-dsn.net's conditions-of-occurrence table). Species aren't
    # region-locked (atmosphere/gravity/temperature are what gate them, not
    # galactic region), so this same master list is the honest denominator at
    # both scales: galaxy-wide ("never logged, any region", below) and
    # per-region ("known, not logged in THIS region" — a system in a region
    # could always turn out to host any of these). The six system-context
    # "special" genera have no single loggable species string (colour
    # variants, not distinct species), so they're excluded from the checklist
    # rather than counted wrong.
    seen_lower = {sp.lower() for sp in species_seen}
    known_species = sorted({
        sp for gdef in bio_conditions.GENUS.values() if not gdef.get("special")
        for sp in gdef.get("species", {})
    })
    never_found = [sp for sp in known_species if sp.lower() not in seen_lower]

    region_roll = []
    for rr in by_region.values():
        region_seen_lower = {sp.lower() for sp in rr["species"]}
        gap = sorted(sp for sp in known_species if sp.lower() not in region_seen_lower)
        region_roll.append({
            "region": rr["region"],
            "species": sorted(rr["species"]),
            "species_count": len(rr["species"]),
            "genera": sorted(rr["genera"]),
            "genera_count": len(rr["genera"]),
            "bodies": rr["bodies"],
            "systems": len(rr["systems"]),
            "analysed": rr["analysed"],
            "left_behind": rr["left_behind"],
            "value_unclaimed": rr["value_unclaimed"],
            "region_stated": rr["stated"],
            "not_found_here": gap,
            "not_found_here_count": len(gap),
        })
    region_roll.sort(key=lambda r: (-r["species_count"], r["region"]))

    return {
        "current": cur, "has_current_pos": cur_pos is not None,
        "current_region": resolver.region_of(cur, cur_pos) if cur else
                          {"region": None, "source": None},
        "totals": {
            "bodies": len(rows), "genera": len(genera_seen),
            "species": len(species_seen), "systems": len({r["system"] for r in rows}),
            "left_behind": sum(1 for r in rows if r["left_behind"] > 0),
            "value_unclaimed": sum(gr["value"] for r in rows for gr in r["genera"] if gr["status"] != "analysed"),
        },
        "known_zoo": {
            "total": len(known_species), "found": len(known_species) - len(never_found),
            "never_found": never_found,
        },
        "bodies": rows,
        "by_species": species_roll,
        "by_genus": genus_roll,
        "by_region": region_roll,
        # Journal-derived bio leaderboards — moved here from the Profile page
        # (was in /api/stats), since every one of these records is biology
        # data and this is where the author said it actually belongs.
        "records": _stats_records(d["systems"]),
    }


@app.route("/api/nonhuman")
def nonhuman():
    """Galaxy-wide catalogue of every non-human / Guardian trace in your logs:
    dropped-into USS, collected materials, landed surface sites (with body +
    lat/long), and Thargoid/Guardian body signals. Sorted nearest-Sol first."""
    d = data()
    out = []
    for name, rec in d["systems"].items():
        mats = rec.get("alien_materials") or []
        uss = [u for u in (rec.get("investigated_uss") or [])
               if u.get("uss_type") == "$USS_Type_NonHuman;"]
        sites = [p for p in (rec.get("surface_pois") or [])
                 if p.get("kind") in ("thargoid", "guardian")]
        body_sigs = []
        for b in (rec.get("bodies") or {}).values():
            for k, v in (b.get("other_signals") or {}).items():
                if "thargoid" in k.lower() or "guardian" in k.lower():
                    body_sigs.append({"body": b.get("name"), "type": k, "count": v})
        if not (mats or uss or sites or body_sigs):
            continue
        kinds = {m.get("kind") for m in mats if m.get("kind")}
        if uss:
            kinds.add("Thargoid")
        for p in sites:
            kinds.add("Guardian" if p["kind"] == "guardian" else "Thargoid")
        for bs in body_sigs:
            kinds.add("Guardian" if "guardian" in bs["type"].lower() else "Thargoid")
        out.append({
            "system": name,
            "dist_from_sol": rec.get("dist_from_sol"),
            "star_pos": rec.get("star_pos"),
            "kinds": sorted(kinds),
            "materials": mats,
            "material_total": sum(m.get("count", 0) for m in mats),
            "uss": uss,
            "max_threat": max([u.get("threat") for u in uss if u.get("threat") is not None], default=None),
            "surface_pois": sites,
            "body_signals": body_sigs,
        })
    out.sort(key=lambda r: (r["dist_from_sol"] if r["dist_from_sol"] is not None else 1e18))
    return jsonify(out)


_safe_cache_key = diskcache.safe_key
_legacy_cache_key = diskcache.legacy_safe_key


def _network_intent() -> tuple[bool, bool]:
    """How much network this request is permitted to use.

    Returns ``(allow_fetch, force)``. **The default is cache-only** — a route
    that never calls this, or a client that sends nothing, cannot reach EDSM or
    Spansh. Frugality is therefore the accident-proof state: you have to opt in.

      ``?fetch=1``   network permitted; fill in whatever isn't cached
      ``?refresh=1`` network permitted AND bypass the cache (implies fetch)

    Both must trace to a deliberate user action (a button), never to a tab
    opening or the SSE live refresh.
    """
    force = request.args.get("refresh") == "1"
    allow = force or request.args.get("fetch") == "1"
    return allow, force


def edsm_get(path: str, params: dict, cache_key: str, force: bool = False,
             allow_fetch: bool = True, legacy_cache_key: str | None = None):
    cache_file = CACHE_DIR / f"{cache_key}.json"
    legacy_file = CACHE_DIR / f"{legacy_cache_key}.json" if legacy_cache_key else cache_file
    # Every caller here passes systemName, and EDSM's own response echoes it
    # back as a top-level "name" — that's the identity check a legacy-keyed
    # hit must pass before being trusted (two distinct names could have
    # collided under the old pre-digest key; this is how a migration confirms
    # it isn't serving one system's cache under another's name).
    expected_name = params.get("systemName")
    # A cached `None` is itself an assertion — "EDSM was asked about this
    # exact name and had nothing" — not a neutral non-claim. Migrating it in
    # for a different, legacy-key-colliding name would silently promote
    # "unchecked" to "confirmed absent" for that name, which this app must
    # never do. Only a name-matching dict passes; None is rejected same as
    # any other unconfirmed value.
    verify = ((lambda v: isinstance(v, dict) and (v.get("name") or "").casefold() == expected_name.casefold())
              if expected_name else None)
    cached = diskcache.read_migrating(cache_file, legacy_file, verify=verify)
    if cached is not None and not force:
        return cached.value          # served at ANY age; only `force` refetches
    # A disabled provider (or the global kill switch) is honoured here rather
    # than at the call sites, so config can't be silently ignored by a route
    # that forgot to check. Cached data is still served above — turning a
    # provider off stops new calls, it doesn't discard what you already have.
    if not allow_fetch or not CFG.provider_enabled("edsm"):
        return None                  # nothing cached and no permission to look
    url = f"https://www.edsm.net{path}?{urllib.parse.urlencode(params)}"
    try:
        result = net_gateway.fetch_json("edsm", url, timeout=EDSM_TIMEOUT)
        diskcache.write(cache_file, result)
        return result
    except Exception as e:
        if cached is not None:
            return cached.value      # a failed refresh must not lose good data
        return {"error": f"EDSM lookup failed: {e}"}


def _refresh_cached_edsm_system(name: str) -> None:
    """One request: system info only."""
    edsm_get("/api-v1/system", EDSM_SYSTEM_PARAMS | {"systemName": name},
             f"sys__{_safe_cache_key(name)}", force=True)


def _refresh_cached_edsm_bodies(name: str) -> None:
    """One request: body list only."""
    edsm_get("/api-system-v1/bodies", {"systemName": name},
             f"bodies__{_safe_cache_key(name)}", force=True)


def _refresh_cached_spansh(name: str) -> None:
    """The search record, plus the full dump only if you already had it."""
    match = spansh_search_by_name(name, f"spanshsearch__{_safe_cache_key(name)}", force=True)
    sid = match.get("id64") if isinstance(match, dict) else None
    if sid is not None and (CACHE_DIR / f"spanshdump__{sid}.json").exists():
        spansh_get(f"https://spansh.co.uk/api/dump/{sid}", f"spanshdump__{sid}", force=True)


EDSM_SYSTEM_PARAMS = {
    "showInformation": 1,
    "showCoordinates": 1,
    "showPrimaryStar": 1,
    "showId": 1,
    "showPermit": 1,
}


def edsm_system(name: str, force: bool = False, allow_fetch: bool = True):
    key = _safe_cache_key(name)
    legacy_key = _legacy_cache_key(name)
    info = edsm_get("/api-v1/system", {"systemName": name, **EDSM_SYSTEM_PARAMS}, f"sys__{key}", force=force, allow_fetch=allow_fetch, legacy_cache_key=f"sys__{legacy_key}")
    bodies = edsm_get("/api-system-v1/bodies", {"systemName": name},
                      f"bodies__{key}", force=force, allow_fetch=allow_fetch,
                      legacy_cache_key=f"bodies__{legacy_key}")
    # Same identity check as edsm_get above — this is a second, independent
    # read of the same sys__ cache (for its age metadata only), so it needs
    # its own verifier rather than trusting whatever the first read decided.
    cached = diskcache.read_migrating(
        CACHE_DIR / f"sys__{key}.json", CACHE_DIR / f"sys__{legacy_key}.json",
        verify=lambda v: isinstance(v, dict) and (v.get("name") or "").casefold() == name.casefold())
    return {
        "info": info,
        "bodies": bodies,
        "cache": cached.as_meta() if cached else None,
        # Distinguishes "EDSM has nothing" from "we never asked" — the UI must
        # not render an unchecked system as an empty one.
        "unchecked": info is None and not allow_fetch,
    }


@app.route("/api/edsm/system/<path:name>")
def api_edsm_system(name):
    allow, force = _network_intent()
    return jsonify(edsm_system(name, force=force, allow_fetch=allow))


# --- Spansh cross-reference (biology & signal data) ---
_GENUS_RE = re.compile(r"^\$Codex_Ent_(.+?)_(?:Genus_)?Name;?$", re.IGNORECASE)


def _clean_genus(g: str) -> str:
    m = _GENUS_RE.match(g or "")
    return (m.group(1) if m else (g or "")).replace("_", " ").strip("$; ")


def _clean_signal_type(s: str) -> str:
    s = s or ""
    if s.startswith("$SAA_SignalType_"):
        s = s[len("$SAA_SignalType_"):]
    return s.strip("$; ")


def spansh_get(url: str, cache_key: str, force: bool = False, allow_fetch: bool = True):
    """GET a Spansh URL, disk-cached. Cached data is served at any age; only an
    explicit `force` (user refresh) refetches."""
    cache_file = CACHE_DIR / f"{cache_key}.json"
    cached = diskcache.read(cache_file)
    if cached is not None and not force:
        return cached.value
    if not allow_fetch or not CFG.provider_enabled("spansh"):
        return None                  # nothing cached and no permission to look
    try:
        result = net_gateway.fetch_json("spansh", url, timeout=SPANSH_TIMEOUT)
        diskcache.write(cache_file, result)
        return result
    except Exception as e:
        if cached is not None:
            return cached.value      # a failed refresh must not lose good data
        return {"error": f"Spansh lookup failed: {e}"}


def spansh_search_by_name(name: str, cache_key: str, force: bool = False,
                          allow_fetch: bool = True):
    """Resolve a system name to its Spansh search record (carries id64 + summary)."""
    cache_file = CACHE_DIR / f"{cache_key}.json"
    # Every caller passes cache_key as f"spanshsearch__{_safe_cache_key(name)}" —
    # the legacy (pre-digest) equivalent is derivable right here from `name`,
    # so callers don't need to thread a second key through.
    legacy_file = CACHE_DIR / f"spanshsearch__{diskcache.legacy_safe_key(name)}.json"
    # Same identity check as edsm_get: a legacy hit must echo back the name it
    # was requested for before it's trusted, since two distinct names could
    # have collided under the old pre-digest key. A cached `None` is itself
    # an assertion — "Spansh was searched for this exact name and had no
    # match" — so it's rejected too: migrating it in for a different,
    # colliding name would silently promote that name from unchecked to
    # confirmed-absent, which this app must never do.
    verify = lambda v: isinstance(v, dict) and (v.get("name") or "").casefold() == name.casefold()
    cached = diskcache.read_migrating(cache_file, legacy_file, verify=verify)
    if cached is not None and not force:
        return cached.value
    if not allow_fetch or not CFG.provider_enabled("spansh"):
        return None                  # nothing cached and no permission to look
    body = json.dumps({
        "filters": {"name": {"value": name}},
        "size": 5, "page": 0, "reference_system": "Sol",
    }).encode("utf-8")
    try:
        payload = net_gateway.fetch_json(
            "spansh", SPANSH_SEARCH_URL, method="POST", data=body,
            headers={"Content-Type": "application/json"}, timeout=SPANSH_TIMEOUT,
        )
    except Exception as e:
        if cached is not None:
            return cached.value      # a failed refresh must not lose good data
        return {"error": f"Spansh lookup failed: {e}"}
    match = None
    for s in payload.get("results", []):
        if (s.get("name") or "").lower() == name.lower():
            match = s
            break
    diskcache.write(cache_file, match)
    return match


def spansh_system(name: str, force: bool = False, allow_fetch: bool = True) -> dict:
    """Full Spansh cross-reference: system summary + per-body biology/signal data."""
    key = _safe_cache_key(name)
    match = spansh_search_by_name(name, f"spanshsearch__{key}", force=force,
                                  allow_fetch=allow_fetch)
    if isinstance(match, dict) and match.get("error"):
        return {"found": False, "error": match["error"]}
    if match is None and not allow_fetch:
        # Never asked — distinct from "Spansh says no such system".
        return {"found": False, "unchecked": True,
                "error": "not pulled yet — use Pull online data"}
    if not match or match.get("id64") is None:
        return {"found": False, "error": "not found on Spansh"}

    id64 = match["id64"]
    dump = spansh_get(f"https://spansh.co.uk/api/dump/{id64}", f"spanshdump__{id64}",
                      force=force, allow_fetch=allow_fetch)
    if dump is None and not allow_fetch:
        return {"found": False, "unchecked": True,
                "error": "not pulled yet — use Pull online data"}
    system = dump.get("system") if isinstance(dump, dict) else None
    # Exclude barycentres — they're the invisible mass-centre points of multi-star
    # / binary systems, not real bodies. The dump lists them; the game's honk and
    # Spansh's own search do not, so counting them inflates the body total (and can
    # make "recorded" exceed the honk). Match the sweep by dropping them here.
    raw_bodies = [
        b for b in ((system or {}).get("bodies") or [])
        if b.get("type") != "Barycentre"
    ]

    # Per-body scan/mapping values live on the search result, not the dump.
    value_by_name = {}
    for sb in (match.get("bodies") or []):
        if sb.get("name"):
            value_by_name[sb["name"]] = (
                sb.get("estimated_scan_value"), sb.get("estimated_mapping_value"))

    bodies = []
    tot_bio = tot_geo = bio_bodies = 0
    genera: set[str] = set()
    for b in raw_bodies:
        sigwrap = b.get("signals") or {}
        sig = sigwrap.get("signals") or {}
        bio = sig.get("$SAA_SignalType_Biological;", 0) or 0
        geo = sig.get("$SAA_SignalType_Geological;", 0) or 0
        mining_locations = sig.get("$PlanetaryMiningLocation_Name;", 0) or 0
        other = {
            _clean_signal_type(k): v for k, v in sig.items()
            if "Biological" not in k and "Geological" not in k
            and k != "$PlanetaryMiningLocation_Name;"
        }
        gl = [_clean_genus(g) for g in (sigwrap.get("genuses") or [])]
        genera.update(gl)
        if bio:
            bio_bodies += 1
        tot_bio += bio
        tot_geo += geo
        scan_val, map_val = value_by_name.get(b.get("name"), (None, None))
        ring_classes = [
            (r.get("type") or "").strip() for r in (b.get("rings") or [])
            if r.get("type")
        ]
        bodies.append({
            "name": b.get("name"),
            "subtype": b.get("subType") or b.get("type"),
            "landable": b.get("isLandable", False),
            "dist_to_arrival": b.get("distanceToArrival"),
            "terraform": b.get("terraformingState"),
            "atmosphere": b.get("atmosphereType"),
            "volcanism": b.get("volcanismType"),
            "gravity": b.get("gravity"),                 # already in g on Spansh
            "temperature": b.get("surfaceTemperature"),  # K
            "rings": len(b.get("rings") or []),
            "ring_classes": ring_classes,
            "bio": bio, "geo": geo, "mining_locations": mining_locations, "other_signals": other,
            "genuses": gl,
            "scan_value": scan_val,
            "mapping_value": map_val,
        })

    # Join EDSM per-body discovery.commander to flag bodies YOU first-logged.
    # Uses the same cached bodies__<key> file the EDSM panel already fetches, so
    # it's a cache hit (no extra network) once the modal has opened.
    our_cmdr = (data().get("commander") or "").strip().lower()
    edsm_bodies = edsm_get("/api-system-v1/bodies", {"systemName": name},
                           f"bodies__{key}", allow_fetch=allow_fetch,
                           legacy_cache_key=f"bodies__{_legacy_cache_key(name)}")
    discoverer_by_name = {}
    if isinstance(edsm_bodies, dict):
        for eb in edsm_bodies.get("bodies") or []:
            cmdr = (eb.get("discovery") or {}).get("commander")
            if eb.get("name") and cmdr:
                discoverer_by_name[eb["name"]] = cmdr
    # Count from the EDSM map itself (authoritative) — Spansh sometimes knows the
    # system but has no body records, so counting Spansh rows would under-report.
    my_discoveries = sum(
        1 for c in discoverer_by_name.values()
        if our_cmdr and c.strip().lower() == our_cmdr
    )
    for body in bodies:  # per-body flags for whatever bodies Spansh does carry
        cmdr = discoverer_by_name.get(body["name"])
        body["discovered_by"] = cmdr
        body["mine"] = bool(cmdr and our_cmdr and cmdr.strip().lower() == our_cmdr)

    bodies.sort(key=lambda x: (x["dist_to_arrival"] is None, x["dist_to_arrival"] or 0))
    return {
        "found": True,
        "commander": data().get("commander"),
        "my_discoveries": my_discoveries,
        "edsm_discovered": len(discoverer_by_name),
        "id64": id64,
        "name": match.get("name") or name,
        "url": f"https://spansh.co.uk/system/{id64}",
        "updated_at": match.get("updated_at"),
        "body_count": match.get("body_count"),   # FSS honk total
        "recorded": len(raw_bodies),             # bodies with data on Spansh
        "landmark_value": match.get("landmark_value"),
        "est_scan": match.get("estimated_scan_value"),
        "est_map": match.get("estimated_mapping_value"),
        "population": match.get("population"),
        "allegiance": match.get("allegiance"),
        "controlling_faction": match.get("controlling_minor_faction"),
        "totals": {
            "bio_signals": tot_bio,
            "geo_signals": tot_geo,
            "bio_bodies": bio_bodies,
            "genera": sorted(genera),
        },
        "bodies": bodies,
        # Advisory provenance for the UI; age never causes a refetch.
        "cache": (lambda d: d.as_meta() if d else None)(
            diskcache.read(CACHE_DIR / f"spanshdump__{id64}.json")),
    }


@app.route("/api/spansh/system/<path:name>")
def api_spansh_system(name):
    allow, force = _network_intent()
    return jsonify(spansh_system(name, force=force, allow_fetch=allow))


@app.route("/api/biology/where")
def api_biology_where():
    """Where the community has recorded one species — Canonn's codex dumps.

    The one question the journals genuinely cannot answer: is a species you
    haven't logged even *found* around here? Everything else on the Biology tab
    comes from your own log.

    Network only on an explicit `fetch=1`/`refresh=1` (a button), never on a tab
    open or the SSE refresh — see `_network_intent`. With neither, this serves
    whatever is already cached and reports `cached_only`, so the UI can offer the
    button rather than quietly reaching out.
    """
    species = (request.args.get("species") or "").strip()
    if not species:
        return jsonify({"error": "missing species"}), 400
    region = (request.args.get("region") or "").strip() or None
    try:
        limit = int(request.args.get("limit", "40"))
    except ValueError:
        limit = 40

    allow, force = _network_intent()
    online = net_gateway.allowed("canonn")
    if not (allow and online) and not canonn_codex.is_cached(species):
        return jsonify({"species": species, "cached_only": True, "found": False,
                        "total": 0, "by_region": [], "nearest": [],
                        "note": "Not looked up yet — press the button to ask Canonn." if online
                                else "Not looked up yet, and Canonn lookups are off in your config."}), 200

    d = data()
    cur = d.get("current_system")
    origin = None
    if cur:
        rec = d["systems"].get(cur) or {}
        origin = rec.get("star_pos")
        if not origin and rec.get("system_address"):
            try:
                origin = list(id64.decode_coords(int(rec["system_address"])))
            except Exception:
                origin = None
    try:
        out = canonn_codex.where_found(species, origin, region=region,
                                       limit=limit, refresh=force)
    except Exception as e:
        return jsonify({"error": str(e)}), 502
    out["origin"] = cur if origin else None
    out["cached_only"] = False
    return jsonify(out)


@app.route("/api/superlatives")
def api_superlatives():
    """Record-holders in your own logs — largest star, largest black hole,
    most bodies, most distinct body types, most high-value worlds, most stars,
    all in one system.

    Deliberately journal-only, no network. A galaxy-wide version (via Spansh)
    was tried and scrapped: the accurate query for "most bodies"/"most diverse"
    turned out to cost ~79s and ~15MB *per page* against Spansh's systems
    search, and doing that plus separate bodies/search sweeps for star-count and
    high-value-world categories meant leaning on Spansh/EDSM/EDAstro far harder
    than a personal dashboard should for data those sites already publish
    (EDAstro tracks galaxy-wide records directly). Not worth it — see
    `local_superlatives.py`.
    """
    # Ten separate full passes over every system and its bodies, cached per
    # parse (see `derived`) — records only move when the journals do.
    return jsonify(derived("superlatives", _build_superlatives))


def _build_superlatives():
    systems = data()["systems"]
    out = {
        "largest_stars": local_superlatives.largest_stars(systems),
        "largest_black_hole": local_superlatives.largest_black_hole(systems),
        "most_bodies": local_superlatives.most_bodies(systems),
        "most_diverse": local_superlatives.most_diverse(systems),
        "most_valuable": local_superlatives.most_valuable(systems),
        "most_stars": local_superlatives.most_stars(systems),
        "widest_orbit_span": local_superlatives.widest_orbit_span(systems),
        "most_compact_system": local_superlatives.most_compact_system(systems),
        "greatest_temperature_range": local_superlatives.greatest_temperature_range(systems),
        # The same attribute table EDAstro leaderboards galaxy-wide, computed
        # over your journals only, so a personal best is directly quotable
        # against the published record. See superlative_records.py for why the
        # units are defined alongside each attribute rather than at display time.
        "records": superlative_records.records(systems),
    }
    return out


@app.route("/api/superlatives/export")
def api_superlatives_export():
    """The record table as paste-ready chat messages.

    Returns a *list*: Discord caps a message at 2,000 characters and a full
    sheet is several times that, so it's pre-split on group boundaries. See
    superlative_records.to_discord.
    """
    d = data()
    payload = superlative_records.records(d["systems"])
    return jsonify({
        "messages": superlative_records.to_discord(
            payload,
            commander=CFG.commander or d.get("commander"),
            top=request.args.get("top", default=1, type=int),
        ),
    })


@app.route("/api/biology/missed")
def api_biology_missed():
    return jsonify(data().get("missed_biology", []))


@app.route("/api/trading/log")
def api_trading_log():
    """Chronological log of your own buy/sell trades — journal-only, starts
    wherever your journal history starts. System comes from the last jump/
    location before each trade, since MarketBuy/MarketSell carry neither."""
    return jsonify(data().get("trading_log", []))


@app.route("/api/trading/stats")
def api_trading_stats():
    """Total profit and per-trip margins, FIFO-matched per commodity — see
    trading_scoring.py for why this is a round-trip approximation, not a
    perfect ledger. Each round trip also carries a `community_goal` tag when
    its sale matches a CG you joined at that system+station within its
    active window — see trading_scoring.tag_community_goals()."""
    d = data()
    return jsonify(trading_scoring.summary(d.get("trading_log", []), d.get("community_goals")))


@app.route("/api/trading/routes")
def api_trading_routes():
    """Buy/sell system pairs you've profitably round-tripped more than once —
    journal-history-derived only, no live market data. See
    trading_scoring.repeated_routes for the exact bar a pair has to clear."""
    return jsonify(trading_scoring.repeated_routes(data().get("trading_log", [])))


@app.route("/api/trading/ores")
def api_trading_ores():
    """Gross bought/sold totals per high-value ore — tritium, platinum,
    osmium, painite, gold, silver and the rest of trading_reference's catalog.

    Unlike /api/trading/stats this does NOT FIFO-match: an ore you mined and
    sold, or bought and are still hauling, has no counterpart trade and would
    disappear from a round-trip view entirely. See trading_scoring.ore_ledger.

    ?all=1 drops the high-value filter and returns every commodity traded,
    each row tagged `high_value`."""
    include_all = request.args.get("all") in ("1", "true", "yes")
    return jsonify(trading_scoring.ore_ledger(data().get("trading_log", []), include_all))


@app.route("/api/trading/colony-prices")
def api_trading_colony_prices():
    """What the stations in your planned colony systems pay for mined goods,
    with pad size and faction state (Boom lifts platinum ~4.5x). Cached
    Spansh dumps and your own Market.json snapshots only; nothing fetched."""
    systems = data().get("systems") or {}
    markets = {name: _col_local_markets(name, systems.get(name) or {"name": name}, {})
               for name in colonisation_plans.all_plans()}
    return jsonify(colonisation_markets.sell_prices(markets))


@app.route("/api/wings")
def api_wings():
    """Wing (multiplayer group) session history — who you flew with, when,
    for how long. Journal-only; see wing_scoring.py for how the raw
    Invite/Join/Add/Leave event stream gets grouped into sessions, and how
    Shutdown timestamps distinguish "you logged off" from "genuinely
    unresolved"."""
    d = data()
    return jsonify(wing_scoring.summary(d.get("wing_log", []), d.get("shutdown_times"), d.get("commander")))


@app.route("/api/operations")
def api_operations():
    """Operations (the ship-panel "Tactical Takedown" style activity) session
    history and Merc Coins snapshot.

    Start, end, name and reward come from the logins around each run
    (operations_runs.py). A site visit outside every logged run falls back to
    wing_scoring's Join/Add/Leave sessions, and without a wing is grouped by a `?gap=` minute threshold between "$Operations_"-prefixed
    site visits (default 30), padded past the last visit to catch trailing
    kills. `?min_duration=` (default 1 minute) drops aborted joins/instant
    disconnects, not sessions that simply paid no Merc Coins — a bugged or
    failed run is still a real session. See operations_scoring.py for what
    this can and can't claim, especially around Merc Coins (a lifetime
    snapshot only, never attributable to one session) and how a real
    Operations kill is told apart from ordinary ship-build-testing combat."""
    try:
        gap = float(request.args.get("gap", operations_scoring.DEFAULT_GAP_MINUTES))
        min_duration = float(request.args.get(
            "min_duration", operations_scoring.DEFAULT_MIN_DURATION_MINUTES))
    except (TypeError, ValueError):
        return jsonify({"error": "gap/min_duration must be a number of minutes"}), 400
    if not 1 <= gap <= 1440:
        return jsonify({"error": "gap must be between 1 and 1440 minutes"}), 400
    if not 0 <= min_duration <= 60:
        return jsonify({"error": "min_duration must be between 0 and 60 minutes"}), 400

    d = data()
    return jsonify(operations_scoring.summary(
        d.get("operations_log", []), _wing_sessions(d), _merged_combat_log(d),
        d.get("statistics"), gap, min_duration, d.get("operations_runs")))


def _wing_sessions(d: dict) -> list[dict]:
    return wing_scoring.sessions(d.get("wing_log", []), d.get("shutdown_times"), d.get("commander"))


@app.route("/api/missions/log")
def api_missions_log():
    """Chronological log of your own mission accept/complete/fail/abandon
    events, across every mission type (combat, courier, passenger, mining,
    donation, ...) — journal-only, starts wherever your journal history
    starts. See mission_events.py for the category heuristic."""
    return jsonify(data().get("mission_log", []))


@app.route("/api/missions/cards")
def api_missions_cards():
    """One card per mission — accepted details merged with its outcome
    (completed/failed/abandoned) when known. See mission_scoring.cards()."""
    return jsonify(mission_scoring.cards(data().get("mission_log", [])))


@app.route("/api/missions/board")
def api_missions_board():
    """The Missions tab: what's open now (where to go, reward, time left),
    and every finished mission with what it paid. See mission_scoring.board()."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    d = data()
    return jsonify(mission_scoring.board(d.get("mission_log", []), now, _mission_hold(),
                                         {"system": d.get("current_system"), "locate": _mission_locate(d)}))


def _mission_locate(d: dict):
    """System name -> (x, y, z) from what the journals know: the jump's
    StarPos, else the position decoded from its id64. Case-insensitive."""
    systems = d.get("systems") or {}
    folded = {}

    def locate(name):
        if not name:
            return None
        rec = systems.get(name)
        if rec is None:
            if not folded:
                folded.update({k.casefold(): v for k, v in systems.items()})
            rec = folded.get(name.casefold())
        if not rec:
            return None
        if rec.get("star_pos"):
            return tuple(rec["star_pos"])
        if rec.get("system_address"):
            try:
                return id64.decode_coords(int(rec["system_address"]))
            except (ValueError, TypeError):
                return None
        return None
    return locate


def _mission_hold() -> dict:
    """What you're carrying, keyed the way mission_scoring.cargo_progress()
    wants: the ship's loose cargo by commodity, mission-tagged cargo by
    mission (only the game's Cargo.json carries those tags), and carrier
    stock when the Colonisation tab is counting it."""
    key = lambda k: "".join(ch for ch in str(k or "").lower() if ch.isalnum())
    stock = _col_stock()
    ship = {}
    for k, n in (stock.get("ship") or {}).items():
        ship[key(k)] = ship.get(key(k), 0) + n
    tagged = {}
    try:
        inv = json.loads((CARGO_JSON_DIR / "Cargo.json").read_text(encoding="utf-8")).get("Inventory") or []
    except (OSError, ValueError, TypeError, AttributeError):
        inv = []
    for i in inv:
        mid = i.get("MissionID")
        if mid is not None:
            tagged[mid] = tagged.get(mid, 0) + int(i.get("Count") or 0)
            k = key(i.get("Name"))         # mission cargo isn't yours to hand in
            ship[k] = max(0, ship.get(k, 0) - int(i.get("Count") or 0))
    elsewhere = {}
    for k, h in colonisation_stock.holdings_by_commodity(stock).items():
        by = [b for b in h["by"] if b["where"] != "Ship"]
        if by:
            elsewhere[key(k)] = by
    return {"ship": ship if stock.get("ship_at") or ship else None,
            "mission_cargo": tagged, "elsewhere": elsewhere}


@app.route("/api/missions/stats")
def api_missions_stats():
    """Completion rate, reward totals by category, and accept locations —
    see mission_scoring.py for exactly what each figure can claim."""
    return jsonify(mission_scoring.summary(data().get("mission_log", [])))


@app.route("/api/mining/log")
def api_mining_log():
    """Chronological log of your own prospecting/refining/drone activity —
    journal-only, starts wherever your journal history starts."""
    return jsonify(data().get("mining_log", []))


@app.route("/api/mining/stats")
def api_mining_stats():
    """Tonnage by commodity, prospecting hit rate, and sale profit for
    commodities you've refined — see mining_scoring.py for the approximation
    the sale figure relies on."""
    d = data()
    out = mining_scoring.summary(d.get("mining_log", []), d.get("market_sell_log", []))
    return jsonify(out)


def _mining_sessions(d: dict, gap: float = mining_sessions.DEFAULT_GAP_MINUTES, labels=None) -> dict:
    """mining_sessions.build() fed from the parsed model."""
    deposits = [{"timestamp": r.get("t"), "amount": r.get("v")}
                for r in (d.get("carrier_fuel_records") or []) if r.get("k") == "deposit"]
    # An on-foot death costs the ship nothing, so only ship/SRV deaths write ore off.
    deaths = [{"timestamp": r["timestamp"], "aboard": r.get("cargo_aboard")}
              for r in (d.get("death_records") or []) if r.get("timestamp") and not r.get("on_foot")]
    return mining_sessions.build(
        d.get("mining_log", []), d.get("trading_log", []), deposits, gap,
        transfers=d.get("cargo_transfers") or [], deaths=deaths, labels=labels)


@app.route("/api/mining/sessions")
def api_mining_sessions():
    """Your mining log grouped into sessions — contiguous activity in one ring —
    with the ore followed back out to sales and carrier fuel.

    A session splits on a ring change or a mining gap longer than `?gap=`
    minutes (default 45, chosen so unload runs to the carrier stay inside one
    session). Sales are attributed by a per-commodity FIFO inventory over
    mining + purchases, so tritium you *bought* and sold never counts as mining
    income; tritium burned as carrier fuel earns nothing and is valued at
    avoided cost instead. See mining_sessions.py for both models and their
    limits."""
    try:
        gap = float(request.args.get("gap", mining_sessions.DEFAULT_GAP_MINUTES))
    except (TypeError, ValueError):
        return jsonify({"error": "gap must be a number of minutes"}), 400
    if not 1 <= gap <= 1440:
        return jsonify({"error": "gap must be between 1 and 1440 minutes"}), 400

    d = data()
    result = _mining_sessions(d, gap)
    # Tie a Rhino surface session back to what System Info already knows about
    # that body — DSS-probed mining location count, ring reserve level, and
    # elemental composition — so "did the high-count body actually pay off"
    # is visible on the session itself instead of a separate lookup. Session
    # and body record share nothing but names (mining events carry no BodyID —
    # see mining_events.py), so the join is by (system, body name).
    systems = d.get("systems", {})
    for s in result["sessions"]:
        if not s.get("surface") or not s.get("system") or not s.get("body"):
            continue
        rec = systems.get(s["system"])
        body = next(
            (b for b in (rec.get("bodies") or {}).values() if b.get("name") == s["body"]),
            None) if rec else None
        if body:
            s["body_info"] = {
                "mining_location_count": body.get("mining_location_count", 0),
                "reserve_level": body.get("reserve_level"),
                "materials": body.get("materials", []),
            }
    return jsonify(result)


@app.route("/api/mining/bodies")
def api_mining_bodies():
    """Every body with planetary mining locations, or where you've had the Rhino
    out: candidate, surveyed or proven, with your tons and credits. Journal-only,
    no network. See mining_bodies.py for what each status can claim."""
    d = data()
    systems = d.get("systems", {})
    origin = systems.get(d.get("current_system") or "") or {}
    out = mining_bodies.build(systems, _mining_sessions(d)["sessions"],
                              d.get("mining_log", []), origin.get("star_pos"),
                              collections.Counter((s["system"], s["body"]) for s in _saved_deposits()))
    out["from"] = d.get("current_system") if origin.get("star_pos") else None
    return jsonify(out)


# --- planetary deposits (deposit_store.py, surface_position.py) ---

def _saved_deposits() -> list[dict]:
    """Saved deposits for a page that only mentions them: a damaged library
    must not take that page down with it."""
    try:
        return deposit_store.all_deposits()
    except (sqlite3.Error, deposit_store.TooNew):
        return []


@app.errorhandler(sqlite3.Error)
@app.errorhandler(deposit_store.TooNew)
def _library_error(e):
    if not (request.path.startswith(("/api/mining/deposits", "/api/mining/position", "/api/mining/systems"))
            or request.path.endswith("/resources")):
        raise e     # some other database's problem
    return jsonify({"error": f"Couldn't use {deposit_store.db_path()}: {e}"}), 500


def _deposit_payload() -> dict:
    deposits = [_with_layout(dep) for dep in deposit_store.all_deposits()]
    for dep in deposits:
        dep["calibration"] = surface_position.calibration(dep["rigs"], dep["radius"])
    return {"deposits": deposits, "shots": _shots(),
            "path": str(deposit_store.db_path())}


def _with_layout(dep: dict) -> dict:
    if dep.get("shape"):
        dep["shape"]["stale"] = deposit_shape.stale(dep["shape"], dep["rigs"])
        dep["shape"]["layout"] = {**_layout(dep["shape"]), "at": _spots(dep)}
    return dep


@functools.lru_cache(maxsize=64)
def _planned(outline: str) -> dict:
    return deposit_layout.plan(*json.loads(outline))


def _layout(shape: dict) -> dict:
    """Where the rigs go. Saved with the outline; one saved before layouts
    existed is worked out here, once per run."""
    return shape.get("layout") or _planned(json.dumps([shape["outline"], shape["holes"]]))


def _spots(dep: dict) -> list[list[float]]:
    """The planned rig spots as [lat, lon]."""
    return [[round(v, 6) for v in deposit_shape.to_latlon(e, n, *dep["shape"]["anchor"], dep["radius"])]
            for e, n in _layout(dep["shape"])["spots"]]


def _shots() -> list[dict]:
    folder = _screenshots_dir()
    return [{**s, "picture": surface_position.shot_file(folder, s) is not None}
            for s in surface_position.recent_shots(CARGO_JSON_DIR)]


SCREENSHOTS_DIR = CFG.screenshots_dir
SAME_SPOT_M = 5     # a second save this close is the same deposit


def _screenshots_dir() -> Path | None:
    # The folder first appears with your first F10, which may be after startup.
    return SCREENSHOTS_DIR or config_module.detect_screenshots_dir()


def _find_body(name: str, system: str | None) -> tuple[str | None, dict]:
    """(system, body record) for a body name. Status.json names no system, so
    the current one is tried first and is the fallback for an unscanned body."""
    d = data()
    systems = d.get("systems", {})
    here = system or d.get("current_system")
    for sysname in ([here] if here in systems else []) + [s for s in systems if s != here]:
        for b in (systems[sysname].get("bodies") or {}).values():
            if b.get("name") == name:
                return sysname, b
    return here, {}


def _marked_position(body: dict) -> tuple[dict | None, str | None]:
    """The spot a request means: an F10 shot by its time, else where you are now."""
    if body.get("shot"):
        shot = next((s for s in surface_position.recent_shots(CARGO_JSON_DIR)
                     if s["at"] == body["shot"]), None)
        return (({**shot, "source": "f10"}, None) if shot
                else (None, "That screenshot isn't in your recent journals any more"))
    pos = surface_position.live(CARGO_JSON_DIR)
    if not pos or not pos["body"]:
        return None, "The game isn't reporting a surface position"
    return {**pos, "source": "live"}, None


@app.route("/api/mining/position")
def api_mining_position():
    """Where you are on a surface, with range and bearing to each deposit saved
    on that body. Polled every second by the Deposits view, so it reads two
    small local files and never touches the parsed journals."""
    pos = surface_position.live(CARGO_JSON_DIR)
    near = []
    if pos and pos["radius"]:
        here = (pos["lat"], pos["lon"])
        for dep in deposit_store.all_deposits():
            if dep["body"] != pos["body"]:
                continue
            there = (dep["lat"], dep["lon"])
            brg = surface_position.bearing(here, there)
            near.append({"uid": dep["uid"],
                         "distance_m": round(surface_position.distance_m(here, there, pos["radius"]), 1),
                         "bearing": round(brg) % 360,
                         "turn": (round(surface_position.turn(pos["heading"], brg))
                                  if pos["heading"] is not None else None),
                         "spots": ([surface_position.guide(pos, s, pos["radius"]) for s in _spots(dep)]
                                   if dep["shape"] else [])})
        near.sort(key=lambda n: n["distance_m"])
    return jsonify({"position": pos, "near": near})


@app.route("/api/mining/deposits")
def api_mining_deposits():
    """Your saved deposits, the F10 shots you can mark a spot from, and where
    the library file is."""
    return jsonify(_deposit_payload())


@app.route("/api/mining/deposits/ore")
def api_mining_deposit_ore():
    """What each saved deposit has produced: {uid: tons, commodities, sales,
    visits}. Separate from the list because it needs the parsed journals, which
    can take a while after a start. See deposit_ore.py for what gets credited."""
    return jsonify({"ore": _deposit_ore(data())[0]})


def _deposit_ore(d: dict) -> tuple[dict, dict]:
    """({uid: ore}, the mining sessions it was worked out from)."""
    log = d.get("mining_log", [])
    credited = deposit_ore.assign(log, deposit_store.track(), deposit_store.all_deposits())
    built = _mining_sessions(d, labels=credited or None)
    if not credited:
        return {}, built
    trips = deposit_ore.visits(log, credited)
    return {uid: {**t, **trips[uid]} for uid, t in built["by_label"].items()}, built


@app.route("/api/mining/deposits", methods=["POST"])
def api_mining_deposit_add():
    """Save a deposit where you are, or where an F10 shot was taken ({"shot": <time>}).
    A spot already saved is returned as `existing` rather than saved twice."""
    pos, why = _marked_position(request.get_json(silent=True) or {})
    if not pos:
        return jsonify({"error": why}), 409
    system, rec = _find_body(pos["body"], pos.get("system"))
    # A Screenshot event carries no planet radius.
    now = surface_position.live(CARGO_JSON_DIR) or {}
    radius = (pos.get("radius") or rec.get("radius")
              or (now.get("radius") if now.get("body") == pos["body"] else None))
    if not radius:
        return jsonify({"error": "This body's size isn't known yet. Scan it, or save from your live position"}), 409
    for dep in deposit_store.all_deposits():
        if dep["body"] == pos["body"] and surface_position.distance_m(
                (dep["lat"], dep["lon"]), (pos["lat"], pos["lon"]), radius) < SAME_SPOT_M:
            return jsonify({**_deposit_payload(), "existing": dep["uid"]})
    uid = deposit_store.add(system, pos["body"], radius, pos["lat"], pos["lon"])
    return jsonify({**_deposit_payload(), "added": uid}), 201


@app.route("/api/mining/deposits/<uid>", methods=["PUT"])
def api_mining_deposit_update(uid):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "need a JSON object"}), 400
    fields = {}
    if "name" in body:
        name = body["name"].strip() if isinstance(body["name"], str) else ""
        if not 1 <= len(name) <= 80:
            return jsonify({"error": "The name needs 1 to 80 characters"}), 400
        fields["name"] = name
    if "notes" in body:
        if not isinstance(body["notes"], str) or len(body["notes"]) > 4000:
            return jsonify({"error": "Notes can hold 4,000 characters"}), 400
        fields["notes"] = body["notes"]
    if "verdict" in body:
        if body["verdict"] not in deposit_store.VERDICTS:
            return jsonify({"error": "unknown verdict"}), 400
        fields["verdict"] = body["verdict"]
    if "location_no" in body:
        no = body["location_no"]
        if no is not None and (isinstance(no, bool) or not isinstance(no, int) or not 1 <= no <= 999):
            return jsonify({"error": "The location number is 1 to 999, or empty"}), 400
        fields["location_no"] = no
    if "survey" in body:
        try:
            fields["survey"] = deposit_store.check_survey(body["survey"])
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        if fields["survey"].get("mineral"):
            fields["survey"]["mineral"] = system_export.mineral(fields["survey"]["mineral"])
    if not deposit_store.update(uid, fields):
        return jsonify({"error": "no such deposit"}), 404
    return jsonify(_deposit_payload())


@app.route("/api/mining/deposits/<uid>", methods=["DELETE"])
def api_mining_deposit_delete(uid):
    if not deposit_store.delete(uid):
        return jsonify({"error": "no such deposit"}), 404
    return jsonify(_deposit_payload())


@app.route("/api/mining/deposits/<uid>/rig/<int:slot>", methods=["POST", "PUT", "DELETE"])
def api_mining_deposit_rig(uid, slot):
    """POST marks a rig where you are (or at an F10 shot), PUT {"locked"}
    locks or unlocks it, DELETE clears it."""
    dep = deposit_store.get(uid)
    if not dep or slot not in deposit_store.SLOTS:
        return jsonify({"error": "no such deposit or rig"}), 404
    body = request.get_json(silent=True) or {}
    try:
        if request.method == "PUT":
            if not isinstance(body.get("locked"), bool):
                return jsonify({"error": "locked must be true or false"}), 400
            found = deposit_store.lock_rig(uid, slot, body["locked"])
        elif request.method == "DELETE":
            found = deposit_store.clear_rig(uid, slot)
        else:
            pos, why = _marked_position(body)
            if not pos:
                return jsonify({"error": why}), 409
            if pos["body"] != dep["body"]:
                return jsonify({"error": f"That spot is on {pos['body']}, not {dep['body']}"}), 409
            if pos["vehicle"] == "ship":
                return jsonify({"error": "Mark a rig standing on it, or from the Rhino that just dropped it"}), 409
            found = deposit_store.set_rig(uid, slot, pos["lat"], pos["lon"], pos["heading"],
                                          pos["at"], pos["source"], pos["vehicle"])
    except deposit_store.Locked:
        return jsonify({"error": "That rig is locked. Unlock it first"}), 409
    if not found:
        return jsonify({"error": "no such deposit or rig"}), 404
    return jsonify(_deposit_payload())


@app.route("/api/mining/deposits/<uid>/shape", methods=["POST", "DELETE"])
def api_mining_deposit_shape(uid):
    """Put a traced outline to scale from the deposit's rig marks. Returns it as
    `shape` without storing it unless the body says {"save": true}."""
    dep = deposit_store.get(uid)
    if not dep:
        return jsonify({"error": "no such deposit"}), 404
    if request.method == "DELETE":
        deposit_store.set_shape(uid, None)
        return jsonify(_deposit_payload())
    body = request.get_json(silent=True)
    try:
        # Where the Rhino was in this picture, if the picture is an F10 shot from it.
        at = body.get("shot") if isinstance(body, dict) else None
        rhino = next((s for s in surface_position.recent_shots(CARGO_JSON_DIR)
                      if s["at"] == at and s["body"] == dep["body"] and s["vehicle"] == "srv"), None)
        shape = deposit_shape.build(dep["rigs"], dep["radius"], body, rhino)
        moved = deposit_shape.sort_clicks(dep["rigs"], dep["radius"], body["points"], body.get("rhino"), rhino)
        if moved:
            shape = deposit_shape.build(dep["rigs"], dep["radius"], {**body, "points": moved}, rhino)
        shape["layout"] = _planned(json.dumps([shape["outline"], shape["holes"]]))
    except deposit_shape.BadShape as e:
        return jsonify({"error": str(e)}), 400
    if body.get("save") is True and not deposit_store.set_shape(uid, shape):
        return jsonify({"error": "no such deposit"}), 404
    return jsonify({**_deposit_payload(), "shape": shape, "moved": moved})


@app.route("/api/mining/shots")
def api_mining_shots():
    """Just the F10 shots, so the Deposits view can notice a new or deleted one
    every few seconds without redrawing the library."""
    return jsonify({"shots": _shots()})


@app.route("/api/mining/shot")
def api_mining_shot():
    """The picture for one F10 shot, by its event time (`?at=`). Only a file the
    journal names, in the game's own screenshot folder, is ever served."""
    shot = next((s for s in surface_position.recent_shots(CARGO_JSON_DIR, limit=200, anywhere=True)
                 if s["at"] == request.args.get("at")), None)
    path = surface_position.shot_file(_screenshots_dir(), shot) if shot else None
    try:
        picture = path.read_bytes() if path else None
    except OSError:
        picture = None
    if picture is None:
        return jsonify({"error": "That screenshot's file is gone, or its name now belongs to a later shot"}), 404
    return Response(picture, mimetype=surface_position.IMAGE_TYPES[path.suffix.lower()],
                    headers={"Cache-Control": "no-store"})


@app.route("/api/mining/deposits/export")
def api_mining_deposits_export():
    return jsonify(deposit_store.export())


@app.route("/api/mining/deposits/import", methods=["POST"])
def api_mining_deposits_import():
    try:
        done = deposit_store.import_(request.get_json(silent=True))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({**_deposit_payload(), "imported": done})


# Log a point when the SRV has moved this far, or this long after the last one
# while parked. A Status.json untouched for longer than TRACK_STALE is a game
# that crashed or closed, not a parked SRV.
TRACK_STEP_M, TRACK_PARKED_S, TRACK_STALE_S = 5, 60, 300


def _track_point(last: dict | None, pos: dict | None, now: float) -> dict | None:
    """The point to log, or None. `last` is the previous one it returned."""
    if (not pos or pos["vehicle"] != "srv" or not pos["body"] or not pos["radius"]
            or pos["age"] is None or pos["age"] > TRACK_STALE_S):
        return None
    if last and last["body"] == pos["body"] and now - last["logged"] < TRACK_PARKED_S:
        moved = surface_position.distance_m(
            (last["lat"], last["lon"]), (pos["lat"], pos["lon"]), pos["radius"])
        if moved < TRACK_STEP_M:
            return None
    return {**pos, "logged": now}


def _position_tracker_loop():
    last = None
    while True:
        try:
            now = time.time()
            point = _track_point(last, surface_position.live(CARGO_JSON_DIR, now), now)
            if point:
                at = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                deposit_store.log_position(at, point["body"], point["lat"], point["lon"], point["heading"])
                last = point
        except Exception:
            pass
        time.sleep(2)


def _start_position_tracker():
    threading.Thread(target=_position_tracker_loop, daemon=True, name="position-tracker").start()


def _address_to_name(systems: dict) -> dict:
    return {r["system_address"]: name for name, r in systems.items() if r.get("system_address")}


def _resources(d: dict, systems: dict) -> tuple[dict[str, list[dict]], dict, list[dict]]:
    """({system: its places, ranked}, the game's average price by mineral, every mining session)."""
    _col_capture_market()
    average = {system_export.mineral(p["name"]): p for p in colonisation_markets.mean_prices().values()}
    prices = {k: p["price"] for k, p in average.items()}
    ore, built = _deposit_ore(d)
    deposits = _deposit_payload()["deposits"]
    bodies = mining_bodies.build(systems, built["sessions"], d.get("mining_log", []), None,
                                 collections.Counter((x["system"], x["body"]) for x in deposits))["bodies"]

    def by(rows, key):
        out = collections.defaultdict(list)
        for r in rows:
            out[r.get(key)].append(r)
        return out
    bodies, sessions, deposits = by(bodies, "system"), by(built["sessions"], "system"), by(deposits, "system")
    hotspots = by(d.get("mining_hotspots", []), "system_address")
    return {name: system_export.places(name, rec, bodies[name], sessions[name], hotspots[rec.get("system_address")],
                                       deposits[name], ore, prices)
            for name, rec in systems.items()}, average, built["sessions"]


@app.route("/api/mining/systems")
def api_mining_systems():
    """Every system you know something minable in, best first: what the Mining
    tab's Systems list and the resource export are picked from. Local only."""
    d = data()
    systems = d.get("systems", {})
    origin = (systems.get(d.get("current_system") or "") or {}).get("star_pos")
    ranked, _, _ = _resources(d, systems)
    rows = []
    for name, places in ranked.items():
        pos = systems[name].get("star_pos")
        far = round(mining_finder.distance_ly(origin, pos), 1) if origin and pos else None
        if places and (row := system_export.system_row(name, systems[name], places, far)):
            rows.append((system_export.order(next(p for p in places if p["kind"] == "planet" or p["minerals"])), row))
    rows.sort(key=lambda r: r[0])
    return jsonify({"systems": [r for _, r in rows], "from": d.get("current_system") if origin else None})


PICTURE_MAX = 30 * 1024 * 1024


def _whole_survey(d: dict, name: str, rec: dict, picked: set[str], notes: dict | None) -> dict:
    """Every star and planet, as Lighthouse gets a system for a squad, plus what to
    pin on the ground. The time of export stays out: two exports of the same
    survey should be the same file."""
    left_out = [x for x in _deposit_payload()["deposits"]
                if x["system"] == name and x["uid"] not in picked and x.get("verdict") != "dud"]
    doc = lighthouse.survey(name, rec, d.get("mining_hotspots", []), notes=notes)
    del doc["exported_at"]
    return {**doc, "pins": body_globe.pins(rec, (d.get("landings") or {}).get(name, []), left_out)}


@app.route("/api/system/<name>/resources", methods=["GET", "POST"])
def api_system_resources(name):
    """Where to mine in one system, ranked, for someone else to use.
    ?detail=full (default) or preview, which says nothing about where it is;
    each ?deposits=<uid> puts that saved deposit in (coordinates in a full one, a
    count in a preview). Each ?sections= switches on one of system_export.SECTIONS.
    `choices`, `has`, `bodies` and `body_notes` are for the page and never go in
    the file. POST the pictures as form files (`map`, plus one per picked deposit
    named by its uid, and `preview`, the preview's own picture) to get it all back
    as one .zip. A full one holds the preview too, in preview/. docs/export-format.md
    is the guide for whoever reads the file. Local, no network."""
    d = data()
    rec, detail = d["systems"].get(name), request.args.get("detail", "full")
    if not rec:
        return jsonify({"error": "not found"}), 404
    if detail not in ("full", "preview"):
        return jsonify({"error": "detail is full or preview"}), 400
    ranked, average, sessions = _resources(d, {name: rec})
    ranked = ranked[name]
    picked, on = set(request.args.getlist("deposits")), set(request.args.getlist("sections"))
    if on - set(system_export.SECTIONS):
        return jsonify({"error": f"sections are {', '.join(system_export.SECTIONS)}"}), 400
    try:
        notes_here = body_notes.for_system(name)
    except (OSError, ValueError, AttributeError, KeyError, TypeError) as e:
        return jsonify({"error": f"Couldn't read {body_notes.STORE}: {e}"}), 500
    try:
        saved = marked_pictures.for_system(name)
    except PICTURE_ERRORS as e:
        return jsonify({"error": f"Couldn't read {marked_pictures.DIR}: {e}"}), 500
    chosen = [p for p in saved if p["id"] in set(request.args.getlist("pictures"))]
    on |= {"pictures"} if chosen else set()     # these are ticked one by one
    extras = {"deposits": [x for p in ranked for x in p["deposits"] if x["uid"] in picked and x["span_m"]],
              "biology": system_export.biology(name, rec),
              "materials": system_export.materials(name, rec, sessions),
              "notes": system_export.noted(name, rec, notes_here),
              "pictures": system_export.pictured(name, chosen)}
    has = {k: len(v) for k, v in extras.items()} | {"survey": len(lighthouse._bodies(rec))}
    if "survey" in on and has["survey"]:
        extras["survey"] = _whole_survey(d, name, rec, picked, notes_here if "notes" in on else None)
    used = [average[m["name"]]["at"] for p in ranked for m in p["minerals"] if m["name"] in average]
    build = lambda preview: system_export.build(
        name, rec, ranked, preview=preview, picked=picked,
        extras={k: v for k, v in extras.items() if k in on},
        seller=d.get("commander"), today=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        priced_on=min(used)[:10] if used else None)
    doc = build(detail == "preview")
    if request.method == "GET":
        return jsonify(doc if detail == "preview" else {
            **doc, "choices": system_export.choices(ranked), "has": has, "body_notes": notes_here,
            "saved_pictures": saved, "subjects": system_export.subjects(rec, ranked),
            "bodies": [b["name"] for b in system_export._by_distance(rec) if not b.get("star_type")
                       and "Belt Cluster" not in b["name"] and not b["name"].endswith(" Ring")]})
    if (request.content_length or 0) > PICTURE_MAX:
        return jsonify({"error": "those pictures are too big"}), 413
    pictures = {k: f.read() for k, f in request.files.items()}
    if "map" not in pictures or not all(p.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")) for p in pictures.values()):
        return jsonify({"error": "need the pictures as PNG or JPEG, the main one as `map`"}), 400
    if detail == "preview":
        return Response(system_export.package(system_export.contents(doc, pictures["map"])), mimetype="application/zip")
    # A picture only goes in for a deposit that was picked.
    outlined = {x["uid"]: x["name"] for x in extras["deposits"]} if "deposits" in on else {}
    missing = [what for id_, what in [("preview", "the preview"), *outlined.items(),
                                      *((p["id"], p["title"] or p["body"]) for p in chosen)] if id_ not in pictures]
    if missing:
        return jsonify({"error": f"the picture of {missing[0]} didn't arrive"}), 400
    drawn = system_export.add_deposit_pictures(doc, {k: v for k, v in pictures.items() if k in outlined})
    drawn |= {out["file"]: pictures[p["id"]] for p, out in zip(chosen, extras["pictures"])}
    safe = system_export.contents(build(True), pictures["preview"])
    return Response(system_export.package({**system_export.contents(doc, pictures["map"]), **drawn,
                                           **{f"preview/{path}": f for path, f in safe.items()}}), mimetype="application/zip")


PICTURE_ERRORS = (OSError, ValueError, RuntimeError, AttributeError, KeyError, TypeError)


def _picture_error(e: Exception):
    # A plain ValueError says what was wrong with what was sent; the rest is the file.
    return jsonify({"error": str(e) if type(e) is ValueError else f"Couldn't use {marked_pictures.DIR}: {e}"}), \
        400 if type(e) is ValueError else 500


def _picture_details(rec: dict, sent) -> dict:
    if not isinstance(sent, dict) or sent.get("body") not in system_export.subjects(rec, []) + [
            h.get("body") for h in data().get("mining_hotspots", []) if h.get("system_address") == rec.get("system_address")]:
        raise ValueError("pick one of this system's planets or rings")
    return sent


@app.route("/api/system/<name>/pictures", methods=["GET", "POST"])
def api_system_pictures(name):
    """GET: this system's F10 shots, in space or not. POST a new marked picture as
    form files: `picture` (JPEG) and `details` ({body, title, marks[], width, height})."""
    rec = data()["systems"].get(name)
    if not rec:
        return jsonify({"error": "not found"}), 404
    if request.method == "GET":
        folder = _screenshots_dir()
        return jsonify({"shots": [
            {"at": s["at"], "body": s["body"]}
            for s in surface_position.recent_shots(CARGO_JSON_DIR, limit=200, anywhere=True)
            if s["system"] == name and surface_position.shot_file(folder, s)][:40]})
    if (request.content_length or 0) > marked_pictures.MAX_BYTES + 100_000:
        return jsonify({"error": "that picture is too big"}), 413
    try:
        sent = _picture_details(rec, json.loads(request.form.get("details") or "null"))
        picture = request.files.get("picture")
        id_ = marked_pictures.add(name, sent, picture.read() if picture else b"", sent.get("width"), sent.get("height"))
    except PICTURE_ERRORS as e:
        return _picture_error(e)
    return jsonify({"id": id_}), 201


@app.route("/api/system/<name>/pictures/<id_>", methods=["GET", "PUT", "DELETE"])
def api_system_picture(name, id_):
    """GET the unmarked JPEG, PUT {body, title, marks[]}, or DELETE it."""
    rec = data()["systems"].get(name)
    try:
        if request.method == "GET":
            jpeg = marked_pictures.image(name, id_)
            if jpeg:
                return Response(jpeg, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})
        elif request.method == "DELETE":
            if marked_pictures.remove(name, id_):
                return jsonify({"ok": True})
        elif rec and marked_pictures.update(name, id_, _picture_details(rec, request.get_json(silent=True))):
            return jsonify({"id": id_})
    except PICTURE_ERRORS as e:
        return _picture_error(e)
    return jsonify({"error": "not found"}), 404


@app.route("/api/system/<name>/body-notes", methods=["POST"])
def api_body_note(name):
    """Save a shareable note on one body. Body: {body, text}; empty text removes it."""
    rec = data()["systems"].get(name)
    if not rec:
        return jsonify({"error": "not found"}), 404
    sent = request.get_json(silent=True) or {}
    body, text = sent.get("body"), sent.get("text")
    if not isinstance(text, str) or body not in {b.get("name") for b in (rec.get("bodies") or {}).values()}:
        return jsonify({"error": "pick one of this system's bodies"}), 400
    try:
        return jsonify({"body_notes": body_notes.save(name, body, text)})
    except (OSError, ValueError, AttributeError, KeyError, TypeError) as e:
        return jsonify({"error": f"Couldn't save the note: {e}"}), 400 if type(e) is ValueError else 500


@app.route("/api/mining/hotspots")
def api_mining_hotspots():
    """Ring mineral hotspots you've personally DSS-probed — system/ring/
    commodity/count, journal-only, no external hotspot database. Each row is
    enriched with the resolved system name (from SystemAddress) and, when
    your current position is known, a distance — every system here is one
    you've actually visited, so its position is already local data, free to
    compute with no network call at all."""
    d = data()
    systems = d.get("systems", {})
    address_to_name = _address_to_name(systems)
    current_rec = systems.get(d.get("current_system")) if d.get("current_system") else None
    origin_pos = current_rec.get("star_pos") if current_rec else None
    out = []
    for h in d.get("mining_hotspots", []):
        row = dict(h)
        sys_name = address_to_name.get(h.get("system_address")) or "Unknown system"
        row["system"] = sys_name
        srec = systems.get(sys_name)
        pos = srec.get("star_pos") if srec else None
        row["distance_ly"] = round(mining_finder.distance_ly(origin_pos, pos), 1) if origin_pos and pos else None
        out.append(row)
    return jsonify(out)


def _mining_spansh_candidates(origin_pos, radius: float, max_systems: int,
                               commodity: str | None, allow_fetch: bool) -> list[dict]:
    """Nearest `max_systems` systems to origin_pos (a Spansh sphere search,
    same call shape sweep.py already uses), each dumped for ring signal data
    (spansh_get, already cached by id64 — a system dumped anywhere else in
    this app, e.g. via System Info, is already free here).

    `allow_fetch` must trace to an explicit ?fetch=1/?refresh=1 (see
    _network_intent) — this function must never reach the network on its
    own, same rule every other route in this app follows.

    `radius` is an internal safety bound for the Spansh query, not a user
    filter — there's no "nearest N regardless of distance" mode in Spansh's
    API, so this just needs to be generous enough that `max_systems`
    (sorted nearest-first) does the real cutoff.

    When a commodity is given, stops early once enough matching rows are
    found — candidates arrive nearest-first, so later systems can only ever
    be farther away, and there's no honest reason to keep paying for dumps
    once the answer to "nearest N" can no longer change."""
    if not allow_fetch or not CFG.provider_enabled("spansh"):
        return []
    body = json.dumps({
        "filters": {"distance": {"min": "0", "max": str(radius)}},
        "sort": [{"distance": {"direction": "asc"}}],
        "size": max_systems,
        "reference_coords": {"x": origin_pos[0], "y": origin_pos[1], "z": origin_pos[2]},
    }).encode("utf-8")
    try:
        sphere = net_gateway.fetch_json(
            "spansh", SPANSH_SEARCH_URL, method="POST", data=body,
            headers={"Content-Type": "application/json"}, timeout=SPANSH_TIMEOUT,
        )
    except Exception:
        return []  # degrade to journal-only rather than failing the whole search

    out: list[dict] = []
    for s in (sphere.get("results") or [])[:max_systems]:
        id64, name = s.get("id64"), s.get("name")
        if id64 is None or name is None:
            continue
        dump = spansh_get(f"https://spansh.co.uk/api/dump/{id64}", f"spanshdump__{id64}",
                          force=False, allow_fetch=allow_fetch)
        bodies = ((dump or {}).get("system") or {}).get("bodies") or []
        for row in mining_finder.rings_from_dump(bodies):
            hotspots = row["hotspots"]
            if commodity:
                hotspots = [h for h in hotspots if (h.get("commodity") or "").lower() == commodity.lower()]
                if not hotspots:
                    continue
            out.append({
                "system": name, "body": row["body"],
                "star_pos": [s.get("x"), s.get("y"), s.get("z")],
                "hotspots": hotspots, "source": "spansh",
                "updated_at": row["updated_at"],
            })
        if commodity and len(out) >= 25:
            break
    return out


def _resolve_system_pos(name: str, systems: dict, allow_fetch: bool, force: bool = False):
    """Local journal position if known, else a Spansh name lookup — cached
    indefinitely by name (a system's coordinates never change, unlike ring
    signals), so a name resolved once here or by a prior search is free on
    every later call regardless of `allow_fetch`. Returns (resolved_name,
    [x,y,z]) or (name, None) if unresolved."""
    rec = systems.get(name)
    pos = rec.get("star_pos") if rec else None
    if pos:
        return name, pos
    key = _safe_cache_key(name)
    match = spansh_search_by_name(name, f"spanshsearch__{key}", force=force, allow_fetch=allow_fetch)
    if isinstance(match, dict) and match.get("x") is not None:
        return match.get("name") or name, [match["x"], match["y"], match["z"]]
    return name, None


@app.route("/api/mining/finder")
def api_mining_finder():
    """Nearest ring hotspots to a system — your own journal-probed rings
    merged with Spansh's public ring-signal data for rings you've never
    personally flown to. A deliberate opt-in search: nothing here reaches the
    network without ?fetch=1/?refresh=1 (see _network_intent), same rule
    every other route follows — a bare GET is always journal-only."""
    d = data()
    systems = d.get("systems", {})
    allow_fetch, force = _network_intent()
    commodity = mining_finder.normalize_commodity((request.args.get("commodity") or "").strip() or None)
    # No user-facing radius — journal candidates were never bounded by it
    # anyway (a real gap: "100 ly" was silently including 5,000+ ly results
    # from your own hotspot log), so it just misled rather than filtered.
    # A generous fixed bound keeps the Spansh sphere query sane; the actual
    # "nearest" cutoff is `limit` below, applied after sorting by distance.
    radius = 5000
    max_systems = min(max(int(request.args.get("max_systems") or 20), 1), 50)
    limit = min(max(int(request.args.get("limit") or 20), 1), 50)

    origin_name = (request.args.get("system") or "").strip()
    if origin_name:
        origin_name, origin_pos = _resolve_system_pos(origin_name, systems, allow_fetch, force)
        if not origin_pos:
            msg = (f'"{origin_name}" not found' if allow_fetch else
                   f'"{origin_name}" isn\'t in your journals/cache yet — search with a fetch to look it up')
            return jsonify({"error": msg}), 404
    else:
        origin_name = d.get("current_system")
        rec = systems.get(origin_name) if origin_name else None
        origin_pos = rec.get("star_pos") if rec else None
        if not origin_pos:
            return jsonify({"error": "no current system position known yet — fly somewhere, or name a system"}), 404

    address_to_name = _address_to_name(systems)
    journal_candidates = []
    for h in d.get("mining_hotspots", []):
        sys_name = address_to_name.get(h.get("system_address"))
        srec = systems.get(sys_name) if sys_name else None
        journal_candidates.append({
            "system": sys_name or "Unknown system", "body": h.get("body"),
            "star_pos": srec.get("star_pos") if srec else None,
            "hotspots": h.get("hotspots"), "source": "journal", "timestamp": h.get("timestamp"),
        })

    spansh_candidates = _mining_spansh_candidates(origin_pos, radius, max_systems,
                                                  commodity, allow_fetch)

    ranked = mining_finder.rank(journal_candidates + spansh_candidates, origin_pos,
                                 commodity=commodity, limit=limit)
    return jsonify({
        "origin": origin_name, "results": ranked,
        # Distinct from "checked and found nothing" — same "we never asked"
        # vs. "the provider has no such thing" distinction the app makes
        # everywhere else it talks to EDSM/Spansh.
        "spansh_checked": allow_fetch and CFG.provider_enabled("spansh"),
    })


def _merged_combat_log(d: dict) -> list[dict]:
    """combat_events.py's log plus parser.py's existing death_records, as one
    timestamp-sorted timeline. Shared by /api/combat/log and /api/combat/stats
    so the two can never disagree about what counts as combat activity."""
    log = list(d.get("combat_log", []))
    for death in d.get("death_records", []):
        log.append({
            "timestamp": death.get("timestamp"),
            "kind": "died",
            "system": death.get("system"),
            "ship": death.get("ship"),
            "killer": death.get("killer"),
            "on_foot": death.get("on_foot"),
        })
    log.sort(key=lambda r: r.get("timestamp") or "")
    return log


@app.route("/api/combat/log")
def api_combat_log():
    """Chronological log of your own bounties/combat bonds/kills/interdictions,
    merged with the deaths parser.py already tracks (death_records) so the
    whole combat picture is one timeline — journal-only. Crimes have their own
    tab (/api/crime); they stay in _merged_combat_log for Operations' counts."""
    return jsonify([r for r in _merged_combat_log(data()) if r.get("kind") != "crime"])


@app.route("/api/crime")
def api_crime():
    """The Crime dashboard: raids and how each ended, smuggling runs, the
    factions you've crossed and where — see crime_raids.py."""
    d = data()
    return jsonify(derived("crime", lambda: crime_scoring.summary(
        _merged_combat_log(d), d.get("statistics"), d.get("crime_context"),
        d.get("trading_log"), d.get("crime_faction_history"))))


@app.route("/api/colonisation")
def api_colonisation():
    """Every construction depot you've delivered to (progress, what's still
    needed, your share), plus your own claims — see colonisation_scoring.py."""
    def build():
        d = data()
        out = colonisation_scoring.summary(d.get("colonisation_log") or [])
        out["cargo_capacity"] = (d.get("ship") or {}).get("cargo_capacity")
        out["dividends"] = colonisation_markets.dividends(d.get("voucher_log") or [],
                                                         d.get("colonisation_log") or [])
        return out
    return jsonify(derived("colonisation", build))


_col_checks_lock = threading.Lock()


def _col_checks_path():
    return CACHE_DIR / "colonisation_checks.json"


def _col_checks() -> dict:
    doc = diskcache.read(_col_checks_path())
    return doc.value if doc is not None and isinstance(doc.value, dict) else {}


@app.route("/api/colonisation/candidates")
def api_colonisation_candidates():
    """Unpopulated systems you've scanned, ranked for colonisation potential
    (colonisation_finder.py), with the last live check of each. Cache-only."""
    def build():
        d = data()
        systems = d.get("systems") or {}
        origin = (systems.get(d.get("current_system") or "") or {}).get("star_pos")
        return {
            "origin": d.get("current_system"),
            "claim_range_ly": colonisation_finder.CLAIM_RANGE_LY,
            "candidates": colonisation_finder.rank(
                systems, origin, colonisation_data.load()["body_economies"]),
        }
    out = dict(derived("colonisation_candidates", build))
    out["checks"] = _col_checks()
    return jsonify(out)


@app.route("/api/colonisation/check")
def api_colonisation_check():
    """Is this system still claimable? One EDSM 15 ly sphere (populated
    neighbours) plus one Spansh dump (population, stations, construction).
    Cache-only unless ?fetch=1 / ?refresh=1."""
    name = (request.args.get("system") or "").strip()
    rec = (data().get("systems") or {}).get(name)
    if not rec or not rec.get("star_pos"):
        return jsonify({"error": "only systems in your journals can be checked"}), 404
    allow, force = _network_intent()
    x, y, z = rec["star_pos"]
    sphere = sweep.fetch_sphere_by_coords(
        x, y, z, int(colonisation_finder.CLAIM_RANGE_LY), label=f"colcheck {name}",
        cached_only=not allow, force=force)
    dump_system = None
    if rec.get("system_address"):
        dump = spansh_get(f"https://spansh.co.uk/api/dump/{rec['system_address']}",
                          f"spanshdump__{rec['system_address']}", force=force, allow_fetch=allow)
        if isinstance(dump, dict) and not dump.get("error"):
            dump_system = dump.get("system")
    if sphere is None and dump_system is None:
        return jsonify({"system": name, "status": "unchecked"})
    result = colonisation_finder.classify_check(name, rec["star_pos"], sphere, dump_system)
    result["checked_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    with _col_checks_lock:
        checks = _col_checks()
        checks[name] = result
        diskcache.write(_col_checks_path(), checks)
    return jsonify(result)


# Where the game's live Cargo.json and Market.json are read from (tests point
# it elsewhere).
CARGO_JSON_DIR = JOURNAL_DIR


def _col_stock() -> dict:
    """What you're holding: ship hold exact, carriers counted from your
    starting point (colonisation_stock.py)."""
    return colonisation_stock.fold(data().get("colonisation_stock_log") or [],
                                   colonisation_stock.load(),
                                   colonisation_stock.read_cargo_json(CARGO_JSON_DIR))


def _col_attach_stock(fc: dict) -> dict:
    """Merge holdings into the materials tally: each commodity's have / short
    and where it is; plus how much of the next site is already collected."""
    stock = _col_stock()
    held = colonisation_stock.holdings_by_commodity(stock)
    need_next = got_next = 0
    for row in fc["haul"]["buy_list"]:
        h = held.get(row["key"], {"total": 0, "by": []})
        row["have"] = h["total"]
        row["have_by"] = h["by"]
        row["short_next"] = max(0, row["next"] - h["total"])
        need_next += row["next"]
        got_next += min(row["next"], h["total"])
    fc["haul"]["next_collected"] = got_next
    # Per site: share what you hold down the build order — the first unbuilt
    # site claims it first — so no tonne is shown as collected twice.
    pool = {k: h["total"] for k, h in held.items()}
    for site in fc["sites"]:
        for item in site["need"]:
            take = min(pool.get(item["key"], 0), item["amount"])
            item["have"] = take
            if take:
                pool[item["key"]] -= take
        site["collected"] = sum(i["have"] for i in site["need"])
    fc["haul"]["next_needed"] = need_next
    fc["stock"] = {"counting_since": stock["counting_since"], "ship_at": stock["ship_at"],
                   "carriers": [{k: c[k] for k in ("id", "callsign", "name", "kind", "reported_total",
                                                    "reported_at", "tracked_total", "set")}
                                for c in stock["carriers"]]}
    return fc


@app.route("/api/colonisation/stock/start", methods=["POST"])
def api_colonisation_stock_start():
    """Start counting carrier deliveries from now (every commodity 0 aboard)."""
    colonisation_stock.start_counting()
    return jsonify(_col_stock())


@app.route("/api/colonisation/stock/count", methods=["POST"])
def api_colonisation_stock_count():
    """Set what a carrier holds of one commodity right now (from the game)."""
    body = request.get_json(force=True, silent=True) or {}
    try:
        carrier, key, count = int(body["carrier"]), str(body["commodity"]), int(body["count"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "need carrier (id), commodity and count"}), 400
    if count < 0 or count > 100000:
        return jsonify({"error": "count must be 0-100000"}), 400
    colonisation_stock.set_count(carrier, key, count)
    return jsonify(_col_stock())


@app.route("/api/colonisation/stock", methods=["DELETE"])
def api_colonisation_stock_stop():
    colonisation_stock.stop_counting()
    return jsonify(_col_stock())


@app.route("/api/colonisation/facilities")
def api_colonisation_facilities():
    """The facility catalogue (data/colonisation_facilities.json)."""
    return jsonify(colonisation_data.load())


def _col_capture_market() -> bool:
    return colonisation_markets.capture(CARGO_JSON_DIR, set(colonisation_plans.all_plans()))


def _col_local_markets(system: str, rec: dict, haul: dict, force: bool = False) -> dict:
    """Your own stations' real markets — Spansh's dump (cache-only unless
    `force`, a button) and your Market.json snapshots, newest per station."""
    _col_capture_market()
    dump_system = None
    addr = rec.get("system_address")
    if addr:
        dump = spansh_get(f"https://spansh.co.uk/api/dump/{addr}", f"spanshdump__{addr}",
                          force=force, allow_fetch=force)
        if isinstance(dump, dict) and not dump.get("error"):
            dump_system = dump.get("system")
    return colonisation_markets.local(system, dump_system, colonisation_markets.load(),
                                      colonisation_data.load(), haul.get("buy_list"),
                                      docks=[r for r in data().get("colonisation_log") or [] if r.get("kind") == "dock"],
                                      medians={n: b["median_price"] for n, b in
                                               (colonisation_data.market_model().get("buyers") or {}).items()})


def _col_forecast(system: str, plan: dict, refresh_markets: bool = False) -> dict:
    d = data()
    rec = (d.get("systems") or {}).get(system) or {"name": system, "bodies": {}}
    bills = derived("colonisation_bills",
                    lambda: colonisation_model.observed_bills(data().get("colonisation_log") or []))
    projects = [p for p in derived("colonisation_projects", lambda: colonisation_scoring.projects(
                    data().get("colonisation_log") or [])) if p["system"] == system]
    fc = colonisation_model.forecast(plan, rec, colonisation_data.load(), bills,
                                     (d.get("ship") or {}).get("cargo_capacity"), projects)
    # What's standing here that the plan doesn't account for (other
    # commanders' builds, mostly) — from docks and FSS signals.
    fc["existing"] = colonisation_model.existing_facilities(
        rec, d.get("colonisation_log") or [], projects, fc["sites"])
    fc["local_markets"] = _col_local_markets(system, rec, fc["haul"], force=refresh_markets)
    fc["faction_state"] = _col_faction_state(system, d.get("colonisation_log") or [])
    return _col_attach_stock(fc)


def _col_plan_rows(system: str, plan: dict) -> list[dict]:
    """Just the forecast's per-site rows (state, journal match) — no markets."""
    d = data()
    rec = (d.get("systems") or {}).get(system) or {"name": system, "bodies": {}}
    bills = derived("colonisation_bills",
                    lambda: colonisation_model.observed_bills(data().get("colonisation_log") or []))
    projects = [p for p in derived("colonisation_projects", lambda: colonisation_scoring.projects(
                    data().get("colonisation_log") or [])) if p["system"] == system]
    return colonisation_model.forecast(plan, rec, colonisation_data.load(), bills,
                                       (d.get("ship") or {}).get("cargo_capacity"), projects)["sites"]


def _col_architect(system: str) -> dict:
    """The Architect panel for one system. Facility points are learned from
    the readings of *every* system with a plan, so they're solved together."""
    store = colonisation_architect.load()["readings"]
    systems = {}
    for name in set(store) | {system}:
        plan = colonisation_plans.get(name)
        if not plan:
            continue
        rows = _col_plan_rows(name, plan)
        systems[name] = {"readings": colonisation_architect.readings(name), "rows": rows,
                         "facilities": colonisation_architect.built_facilities(rows)}
    learned = colonisation_architect.learn({k: v for k, v in systems.items() if v["readings"]})
    rate = colonisation_architect.pay_rate([r for rs in store.values() for r in rs])
    out = colonisation_architect.summary(system, colonisation_architect.readings(system),
                                         (systems.get(system) or {}).get("rows") or [], learned, rate)
    out["has_plan"] = system in systems
    out["unplanned_readings"] = sorted(k for k in store if k not in systems)
    return out


@app.route("/api/colonisation/architect/<path:system>")
def api_colonisation_architect(system):
    return jsonify(_col_architect(system))


@app.route("/api/colonisation/architect/<path:system>/reading", methods=["POST"])
def api_colonisation_architect_add(system):
    """Body: {"date": "YYYY-MM-DD", "score", "happiness", "payout"} — one
    system's line from the weekly SYSTEM ARCHITECT PAYMENT message."""
    body = request.get_json(silent=True) or {}
    try:
        colonisation_architect.add_reading(system, body.get("date"), body.get("score"),
                                           body.get("happiness"), body.get("payout"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(_col_architect(system))


@app.route("/api/colonisation/architect/<path:system>/reading/<date>", methods=["DELETE"])
def api_colonisation_architect_delete(system, date):
    if not colonisation_architect.delete_reading(system, date):
        return jsonify({"error": f"no reading for {system} on {date}"}), 404
    return jsonify(_col_architect(system))


def _col_faction_state(system: str, log: list[dict]) -> dict | None:
    """The colony's faction and its state at your last dock there, with the
    mined goods that state lifts (Boom: platinum's top prices ~4.5x its
    median; Expansion: monazite ~2x — market_model.json, real stations)."""
    # Ports only: settlements can belong to other factions in the system
    # (Openko Industries in Synuefai HR-T d4-7: Elysia Transport).
    docks = [r for r in log if r["kind"] == "dock" and r.get("system") == system and r.get("faction")
             and r.get("station_type") not in ("OnFootSettlement", "")]
    if not docks:
        return None
    last = docks[-1]
    state = last.get("faction_state") or "None"
    hot = []
    for name, b in (colonisation_data.market_model().get("buyers") or {}).items():
        m = (b.get("state_mult") or {}).get(state)
        if state != "None" and m and m >= 1.5:
            hot.append({"name": name, "mult": m, "price": int(b["median_price"] * m)})
    hot.sort(key=lambda h: -h["price"])
    return {"faction": last["faction"], "state": state, "at": last["timestamp"], "station": last["station"],
            "lifts": hot}


@app.route("/api/colonisation/plans")
def api_colonisation_plans():
    """Your saved colony plans, newest first, each with its progress, big
    ports and how much history it has."""
    rows = []
    for system, plan in colonisation_plans.all_plans().items():
        fc = _col_forecast(system, plan)
        hist = colonisation_plans.history(system)
        rows.append({
            "system": system, "sites": len(plan.get("sites") or []),
            "updated_at": plan.get("updated_at"),
            "built": fc["milestones"]["built"], "next": fc["milestones"]["next"],
            "ports": [r["facility_name"] for r in fc["sites"] if r["tier"] == 3],
            "remaining": fc["haul"]["remaining"],
            "history": len(hist), "snapshots": sum(1 for h in hist if h["label"]),
        })
    rows.sort(key=lambda r: r["updated_at"] or "", reverse=True)
    for system in colonisation_plans.deleted_systems():
        hist = colonisation_plans.history(system)
        rows.append({"system": system, "deleted": True, "deleted_at": hist[0]["at"],
                     "sites": hist[0]["sites"], "history": len(hist),
                     "snapshots": sum(1 for h in hist if h["label"])})
    return jsonify(rows)


@app.route("/api/colonisation/plans/export")
def api_colonisation_plans_export():
    """Every plan and its history as one JSON file to keep or move."""
    body = json.dumps(colonisation_plans.export_all(), indent=1)
    name = f"colonisation-plans-{datetime.now(timezone.utc):%Y-%m-%d}.json"
    return app.response_class(body, mimetype="application/json",
                              headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.route("/api/colonisation/plans/import", methods=["POST"])
def api_colonisation_plans_import():
    """Bring plans in from an export file (all plans, or one), or a system's file from
    Raven Colonial. `unread` names what in that had no facility chosen. Any plan it
    replaces is kept in that system's history first."""
    try:
        doc, known, unread = request.get_json(force=True) or {}, set(colonisation_data.by_id()), []
        if colonisation_raven.is_file(doc):
            system = _col_system_name(doc["name"])
            raw, unread = colonisation_raven.read(doc, colonisation_plans.get(system))
            colonisation_plans.put(system, colonisation_plans.clean(system, raw, known), reason="Raven Colonial import")
            done = [system]
        else:
            done = colonisation_plans.import_plans(doc, known)
    except (ValueError, AttributeError, TypeError) as e:
        return jsonify({"error": str(e) or "not a plan export"}), 400
    return jsonify({"imported": done, "unread": unread})


@app.route("/api/colonisation/plan/<path:system>/raven", methods=["POST"])
def api_colonisation_plan_raven(system):
    """Body: the file Raven Colonial's Download gave for this system. Answers with the same
    file with the plan in it, as text for Raven's Restore, and what changed. Saves nothing."""
    system = _col_system_name(system)
    plan = colonisation_plans.get(system)
    if not plan or not plan.get("sites"):
        return jsonify({"error": "There is nothing in this plan yet."}), 404
    try:
        # From the text itself: a system's id is too big a number for a browser to keep exact.
        doc = json.loads(request.get_data(as_text=True))
        names = {k: f["name"] for k, f in colonisation_data.by_id().items()}
        doc, changes = colonisation_raven.merge(system, plan, doc, names)
    except ValueError as e:
        return jsonify({"error": "That file isn't JSON." if isinstance(e, json.JSONDecodeError) else str(e)}), 400
    return jsonify({**changes, "text": json.dumps(doc, indent=1, ensure_ascii=False)})


@app.route("/api/colonisation/plan/<path:system>/history")
def api_colonisation_plan_history(system):
    """Earlier versions of a plan, newest first (no bodies)."""
    return jsonify(colonisation_plans.history(system))


@app.route("/api/colonisation/plan/<path:system>/snapshot", methods=["POST"])
def api_colonisation_plan_snapshot(system):
    label = str((request.get_json(force=True, silent=True) or {}).get("label") or "").strip()
    if not label:
        return jsonify({"error": "give the snapshot a name"}), 400
    if not colonisation_plans.snapshot(system, label):
        return jsonify({"error": "no saved plan for this system"}), 404
    return jsonify(colonisation_plans.history(system))


@app.route("/api/colonisation/plan/<path:system>/restore", methods=["POST"])
def api_colonisation_plan_restore(system):
    """Make an earlier version current again (the current one goes to history)."""
    try:
        entry = int((request.get_json(force=True, silent=True) or {}).get("id"))
    except (TypeError, ValueError):
        return jsonify({"error": "which version? (id)"}), 400
    plan = colonisation_plans.restore(system, entry)
    if plan is None:
        return jsonify({"error": "no such version"}), 404
    return jsonify({"plan": plan, "saved": True, "forecast": _col_forecast(system, plan)})


@app.route("/api/colonisation/plan/<path:system>", methods=["GET"])
def api_colonisation_plan_get(system):
    """A plan (empty if none saved yet) with its forecast — points, scores,
    economies, haul — over the bodies you've scanned there."""
    system = _col_system_name(system)
    plan = colonisation_plans.get(system) or {"system": system, "sites": []}
    return jsonify({"plan": plan, "saved": colonisation_plans.get(system) is not None,
                    "forecast": _col_forecast(system, plan)})


def _col_system_name(system: str) -> str:
    """The spelling plans and journals file a system under, whatever case it
    was typed in ("hip 14480" -> "HIP 14480"): every lookup downstream is an
    exact dict key, so a lowercase name found no bodies, markets or plan."""
    system = (system or "").strip()
    if colonisation_plans.get(system) is not None:
        return system
    want = system.casefold()
    for name in list(colonisation_plans.all_plans()) + list((data().get("systems") or {})):
        if name.casefold() == want:
            return name
    return system


@app.route("/api/colonisation/plan/<path:system>/markets/refresh", methods=["POST"])
def api_colonisation_markets_refresh(system):
    """Re-download the system's Spansh dump for its stations' markets."""
    plan = colonisation_plans.get(system) or {"system": system, "sites": []}
    return jsonify({"plan": plan, "saved": colonisation_plans.get(system) is not None,
                    "forecast": _col_forecast(system, plan, refresh_markets=True)})


@app.route("/api/colonisation/plan/<path:system>", methods=["PUT"])
def api_colonisation_plan_put(system):
    try:
        plan = colonisation_plans.clean(system, request.get_json(force=True) or {},
                                        set(colonisation_data.by_id()))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    reason = str((request.get_json(force=True, silent=True) or {}).get("_reason") or "edit")[:40]
    colonisation_plans.put(system, plan, reason=reason)
    return jsonify({"plan": plan, "saved": True, "forecast": _col_forecast(system, plan)})


@app.route("/api/colonisation/plan/<path:system>", methods=["DELETE"])
def api_colonisation_plan_delete(system):
    return jsonify({"deleted": colonisation_plans.delete(system)})


@app.route("/api/colonisation/plan/<path:system>/generate", methods=["POST"])
def api_colonisation_plan_generate(system):
    """Propose a whole layout (colonisation_layout.generate) from the bodies
    you've scanned, using the plan's slots if saved. Not saved — the client
    PUTs it if you keep it. Body {options: {goal, primary, extra_t3, max_sites}}."""
    rec = (data().get("systems") or {}).get(system)
    if not rec or not rec.get("bodies"):
        return jsonify({"error": "no scanned bodies for this system in your journals"}), 404
    body = request.get_json(force=True, silent=True) or {}
    saved = colonisation_plans.get(system) or {}
    keep = None
    if body.get("keep_built") and saved.get("sites"):
        # Sites already standing or under way — ticked built, or matched to a
        # build in your journal — stay put, in order; the rest is replanned.
        fc = _col_forecast(system, saved)
        state = {r["uid"]: r["state"] for r in fc["sites"]}
        keep = [s for s in saved["sites"] if state.get(s["uid"]) in ("built", "building")]
        if keep and keep[0]["uid"] != saved["sites"][0]["uid"]:
            keep = [saved["sites"][0]] + [s for s in keep if s["uid"] != saved["sites"][0]["uid"]]
    # Your own unbuilt T2/T3 ports, on their bodies and in order, for the
    # keep_ports option (Dodec on 10 before the next LPP, say).
    facs = colonisation_data.by_id()
    kept = {s["uid"] for s in keep or []}
    ports = [{"facility": s["facility"], "body": s.get("body")} for s in saved.get("sites") or []
             if s["uid"] not in kept and s.get("facility") in facs
             and facs[s["facility"]]["port"] and facs[s["facility"]]["tier"] >= 2]
    gen = colonisation_layout.generate(rec, colonisation_data.load(), body.get("options"),
                                       saved.get("slots"), saved.get("slot_totals"), keep, ports)
    # A kept port you're buying with ARX stays bought with ARX.
    arx = {(s["facility"], s.get("body")) for s in saved.get("sites") or [] if s.get("arx")}
    for s in gen["sites"]:
        if (s["facility"], s.get("body")) in arx:
            s["arx"] = True
    plan = {"system": system, "sites": gen["sites"], "slots": saved.get("slots") or {},
            "slot_totals": saved.get("slot_totals") or {}, "options": gen["options"]}
    return jsonify({"plan": plan, "saved": False, "notes": gen["notes"],
                    "forecast": _col_forecast(system, plan)})


@app.route("/api/colonisation/plan/<path:system>/suggest", methods=["POST"])
def api_colonisation_plan_suggest(system):
    """The posted plan reordered to reach its T3 ports soonest. Not saved."""
    try:
        plan = colonisation_plans.clean(system, request.get_json(force=True) or {},
                                        set(colonisation_data.by_id()))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    plan = colonisation_model.suggest_order(plan, colonisation_data.load())
    return jsonify({"plan": plan, "saved": False, "forecast": _col_forecast(system, plan)})


@app.route("/api/combat/stats")
def api_combat_stats():
    """Bounty/bond totals, kill/death ratio, and interdiction rates — see
    combat_scoring.py for what each figure can and can't claim. Also carries
    a CQC snapshot (rank + lifetime Statistics.CQC block) — the only CQC data
    the journal ever writes; there's no per-match history to show."""
    d = data()
    out = combat_scoring.summary(_merged_combat_log(d))
    out["cqc"] = combat_scoring.cqc_summary(d.get("ranks"), d.get("rank_progress"), d.get("statistics"))
    return jsonify(out)


@app.route("/api/combat/sessions")
def api_combat_sessions():
    """The Combat dashboard: one record per engagement (a hunt at a RES, a
    conflict zone, a ground raid, an Operations site), KPIs, and the rail's
    places/factions/ships ranked by your own Cr/h — see combat_sessions.py."""
    d = data()

    def build():
        log = _merged_combat_log(d)
        # The Operations tab's own runs, so the two can't disagree on what one is.
        runs = operations_scoring.sessions(d.get("operations_log", []), _wing_sessions(d), log,
                                           runs=d.get("operations_runs"))
        out = combat_sessions.summary(log, d.get("voucher_log"),
                                      (d.get("conflict_zones") or {}).get("zones"), runs)
        out["cqc"] = combat_scoring.cqc_summary(d.get("ranks"), d.get("rank_progress"), d.get("statistics"))
        return out
    return jsonify(derived("combat_sessions", build))


@app.route("/api/combat/contacts")
def api_combat_contacts():
    """Per-CMDR encounter log — every interdiction/kill involving a real
    player, grouped by name. Not a live tracker; see combat_contacts.py for
    exactly what's excluded and why."""
    return jsonify(combat_contacts.build_roster(_merged_combat_log(data())))


def _carrier_watch_set() -> dict:
    """{callsign: market_id} for every carrier linked to a tracked commander.
    Runs on the EDDN thread for each candidate message, so it never parses:
    market IDs come from the last finished parse, if there is one, or from
    earlier outside sightings."""
    tracked = contact_store.all_tracked()
    out = {t["carrier"]: None for t in tracked.values() if t.get("carrier")}
    if not out:
        return out
    seen = carrier_watch.all_sightings()
    journal = ((_cache.get("data") or {}).get("contacts") or {}).get("carriers") or {}
    for cs in out:
        out[cs] = (seen.get(cs) or {}).get("market_id") or (journal.get(cs) or {}).get("market_id")
    return out


_carrier_watcher = carrier_watch.Watcher(
    _carrier_watch_set, lambda sighting, moved: _notify_external(force=moved))


def _start_carrier_watch_if_on() -> None:
    if carrier_watch.enabled() and CFG.network_enabled:
        _carrier_watcher.start()


def _contacts_snapshot(d) -> dict:
    return d.get("contacts") or {"people": [], "my_by_hour": [0] * 24, "carriers": {}}


def _system_pos(d, name):
    return ((d.get("systems") or {}).get(name) or {}).get("star_pos") if name else None


@app.route("/api/contacts")
def api_contacts():
    """Other commanders, from your own journals: friends-list online status,
    scans, chat, wings, PvP. scope = tracked | friends (default) | all.
    Pure-local; see contacts.py for what the journal can and can't say."""
    d = data()
    snap = _contacts_snapshot(d)
    running = contacts.game_running(snap)
    tracked = contact_store.all_tracked()
    info = contact_store.all_info()
    scope = request.args.get("scope", "friends")
    by_key = {p["key"]: p for p in snap["people"]}
    squad_tag = contacts.my_squadron_tag(snap["people"])
    roster = contact_store.get_roster()
    roster_keys = contact_store.roster_keys(roster)
    rows = []
    squadmates = 0
    for p in snap["people"]:
        row = contacts.summary_row(p, running)
        # Inara's roster only lists members registered there, so it adds to
        # the journal's evidence rather than replacing it.
        row["on_roster"] = p["key"] in roster_keys
        row["squadmate"] = row["on_roster"] or contacts.is_squadmate(row, squad_tag)
        squadmates += row["squadmate"]
        if scope == "tracked" and p["key"] not in tracked:
            continue
        if scope == "friends" and not (p["friend"] or p["key"] in tracked):
            continue
        if scope == "squadron" and not row["squadmate"]:
            continue
        _apply_logged(row, info.get(p["key"]))
        rows.append({**row, "tracked": p["key"] in tracked})
    for k, t in contact_store.all_info().items():  # saved, but never in a journal
        if k not in by_key and (t.get("tracked") or scope == "all"):
            row = {"key": k, "name": t["name"], "tracked": bool(t.get("tracked")), "friend": False,
                   "squadmate": k in roster_keys, "on_roster": k in roster_keys,
                   "online_now": False, "last_online": None, "last_seen": None, "last_system": None}
            _apply_logged(row, t)
            rows.append(row)
    for n in roster:  # on the roster but never in a journal
        ks = contact_store.roster_keys([n])
        k = contacts.key(n)
        if not ks & (set(by_key) | set(tracked)):
            squadmates += 1
            if scope in ("squadron", "all"):
                rows.append({"key": k, "name": n, "tracked": False, "friend": False,
                             "squadmate": True, "on_roster": True, "online_now": False,
                             "last_online": None, "last_seen": None})
    rows.sort(key=lambda r: r.get("last_seen") or "", reverse=True)
    rows.sort(key=lambda r: (not r.get("tracked"), not r.get("online_now")))
    return jsonify({
        "game_running": running,
        "last_event_at": snap.get("last_event_at"),
        "squadron_tag": squad_tag,
        "roster": roster,
        "counts": {"all": len(snap["people"]),
                   "friends": sum(1 for p in snap["people"] if p["friend"]),
                   "squadron": squadmates,
                   "tracked": len(tracked)},
        "tracked_carriers": _tracked_carrier_positions(snap, tracked),
        "codes": contacts.lighthouse_codes(snap["people"]),
        "rows": rows,
    })


def _apply_logged(row: dict, entry) -> None:
    """A location you logged by hand wins the list's "last placed in" when
    it's newer than the last place the journal has. Coming online is newer
    news of them, but says nothing about where."""
    logged = contact_store.logged_sightings(entry)
    if logged and logged[-1]["last"] > (row.get("last_system_at") or ""):
        row["last_system"], row["last_system_at"] = logged[-1]["system"], logged[-1]["last"]
        row["last_seen"] = max(row.get("last_seen") or "", logged[-1]["last"])


def _tracked_carrier_positions(snap, tracked) -> dict:
    """Latest known system of each tracked commander's carrier, from your
    journals or outside sightings, whichever is newer. The page's alerts
    compare this between refreshes to call out a move."""
    ext = carrier_watch.all_sightings()
    out = {}
    for k, t in tracked.items():
        cs = t.get("carrier")
        if not cs:
            continue
        cands = [{**s, "source": "you"} for s in ((snap.get("carriers") or {}).get(cs) or {}).get("sightings", [])[-1:]]
        cands += [s for s in (ext.get(cs) or {}).get("sightings", [])[-1:]]
        if cands:
            s = max(cands, key=lambda s: s.get("last") or s.get("first") or "")
            out[k] = {"name": t["name"], "callsign": cs, "system": s["system"],
                      "at": s.get("last") or s.get("first"), "source": s.get("source")}
    return out


@app.route("/api/contacts/<name>/carrier/locate", methods=["POST"])
def api_contact_carrier_locate(name):
    """One Spansh request for where this commander's linked carrier was last
    reported by anyone. Only ever on a button press."""
    t = contact_store.all_info().get(contacts.key(name)) or {}
    cs = t.get("carrier")
    if not cs:
        return jsonify({"error": "link their carrier first"}), 400
    try:
        found = carrier_watch.locate(cs)
    except Exception as e:  # offline, Spansh down, or not found
        return jsonify({"error": str(e)}), 502
    _notify_external(force=True)
    return jsonify({"ok": True, **found})


@app.route("/api/carrier-watch", methods=["GET", "POST"])
def api_carrier_watch():
    """The live EDDN carrier watcher: status, and on/off (POST {enabled})."""
    if request.method == "POST":
        on = bool((request.get_json(silent=True) or {}).get("enabled"))
        carrier_watch.set_enabled(on)
        if on and CFG.network_enabled:
            _carrier_watcher.start()
        elif not on:
            _carrier_watcher.stop()
    return jsonify({"enabled": carrier_watch.enabled(), "network_enabled": CFG.network_enabled,
                    "watching": sorted(_carrier_watch_set()), **_carrier_watcher.status})


@app.route("/api/contacts/roster", methods=["POST"])
def api_contacts_roster():
    """Replace the squadron roster: one name per line, or rows copied from
    Inara's roster table. It adds to the journal's squadmates (Inara only
    lists members registered there); an empty body clears it."""
    body = request.get_json(silent=True) or {}
    return jsonify({"ok": True, "roster": contact_store.set_roster(str(body.get("text", "")))})


@app.route("/api/contacts/<name>")
def api_contact(name):
    """One commander in full, plus your tracking notes and their carrier's
    sightings (if you've linked one)."""
    d = data()
    snap = _contacts_snapshot(d)
    k = contacts.key(name)
    p = next((x for x in snap["people"] if x["key"] == k), None)
    t = contact_store.all_info().get(k)  # saved info, tracked or not
    if not p and not t:
        return jsonify({"error": "no such commander in your journals"}), 404
    running = contacts.game_running(snap)
    cur = d.get("current_system")
    here = _system_pos(d, cur)
    out = {"key": k, "name": (p or t)["name"], "info": t,
           "tracked": bool(t and t.get("tracked")), "game_running": running,
           "current_system": cur}
    if p:
        out.update({x: p[x] for x in ("friend", "friend_status", "friend_status_at", "friended_at",
                                       "online_sightings", "first_seen", "last_seen", "last_online",
                                       "online_hours_seen", "sessions", "scans", "messages",
                                       "wing", "pvp", "sightings")})
        state = contacts.online_state(p, running)
        out["online_now"] = state == "online"
        out["online_unconfirmed"] = state == "unconfirmed"
        out["online_since"] = p["online_since"] if state else None
        out["online_ping"] = p.get("online_ping") if state else None
        out["by_hour_rate"] = contacts.hour_rate(p["by_hour_seen"], snap["my_by_hour"])
        out["my_by_hour"] = snap["my_by_hour"]
    # Journal sightings plus the ones you logged by hand, in time order.
    out["sightings"] = sorted((out.get("sightings") or []) + contact_store.logged_sightings(t),
                              key=lambda s: s.get("last") or "")
    if out["sightings"]:
        for s in out["sightings"]:
            dist = _dist(_system_pos(d, s["system"]), here)
            s["dist_from_here"] = round(dist, 1) if dist is not None else None
    cs = (t or {}).get("carrier")
    if cs:
        c = snap["carriers"].get(cs) or {"callsign": cs, "name": None, "sightings": []}
        ext = carrier_watch.all_sightings().get(cs) or {}
        # Your own journal sightings plus Spansh/EDDN ones, in time order.
        merged = [{**s, "source": "you"} for s in c["sightings"]]
        merged += [{**s, "how": s["source"].split(":")[-1], "source": s["source"].split(":")[0]}
                   for s in ext.get("sightings") or []]
        merged.sort(key=lambda s: s.get("last") or s.get("first") or "")
        rows = []
        for s in merged:
            dist = _dist(_system_pos(d, s["system"]) or s.get("star_pos"), here)
            rows.append({**s, "dist_from_here": round(dist, 1) if dist is not None else None})
        out["carrier"] = {**c, "name": c.get("name") or ext.get("name"),
                          "market_id": c.get("market_id") or ext.get("market_id"),
                          "sightings": rows}
    out["carrier_watch"] = {"enabled": carrier_watch.enabled(), **_carrier_watcher.status,
                            "network_enabled": CFG.network_enabled}
    # Carriers flying the same squadron tag as this commander's last scan —
    # a hint for which one to link, never a claim.
    squad = next((s.get("squadron") for s in reversed((p or {}).get("scans") or []) if s.get("squadron")), None)
    if squad and not cs:
        tag = f"[{squad}]".upper()
        out["squadron_carriers"] = [
            {"callsign": c["callsign"], "name": c["name"], "last_system": c["sightings"][-1]["system"],
             "last_seen": c["sightings"][-1]["last"]}
            for c in snap["carriers"].values()
            if (c.get("name") or "").upper().startswith(tag) and c["sightings"]][:20]
    return jsonify(out)


def _contact_save(name, **kw):
    # Contact info lives outside the parse (contact_store), so no re-parse needed.
    try:
        return jsonify({"ok": True, "info": contact_store.save(name, **kw)})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/contacts/<name>/info", methods=["POST"])
def api_contact_info(name):
    """Save carrier / Inara / notes. Leaves tracking as it is."""
    body = request.get_json(silent=True) or {}
    return _contact_save(name, **{f: str(body[f]) for f in ("carrier", "inara", "note") if f in body})


@app.route("/api/contacts/<name>/location", methods=["POST"])
def api_contact_log_location(name):
    """Log a system you saw them in (e.g. the in-game friends panel)."""
    body = request.get_json(silent=True) or {}
    try:
        return jsonify({"ok": True, "info": contact_store.log_location(name, body.get("system"))})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/contacts/<name>/location", methods=["DELETE"])
def api_contact_remove_location(name):
    try:
        return jsonify({"ok": True, "info": contact_store.remove_location(name, request.args.get("at", ""))})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/contacts/<name>/track", methods=["POST"])
def api_contact_track(name):
    return _contact_save(name, tracked=True)


@app.route("/api/contacts/<name>/track", methods=["DELETE"])
def api_contact_untrack(name):
    """Stop tracking. Saved info stays."""
    return _contact_save(name, tracked=False)


@app.route("/api/combat/conflict-zones")
def api_combat_conflict_zones():
    """Conflict zones you fought in, space and on foot — one record per drop-in, with
    kills, bonds, side and duration, plus combat-bond cash-ins. No win/loss:
    the journal has no reliable outcome signal (see conflict_zones.py)."""
    return jsonify(conflict_zones.summary(data().get("conflict_zones")))


@app.route("/api/loadouts/state")
def api_loadouts_state():
    """"What do I currently have" for on-foot gear: loadout profiles, owned
    suits, owned weapons — each folded from the raw journal by suit_events.
    build_state(). Journal-only, so grade/mods reflect whatever the journal
    history on this machine has actually seen."""
    return jsonify(data().get("loadout_state") or {"loadouts": [], "suits": [], "weapons": []})


@app.route("/api/loadouts/log")
def api_loadouts_log():
    """Chronological log of suit/weapon buys, sells, upgrades, and loadout
    (re)saves — straight from the journal, oldest gap first at whatever
    point your journal history starts."""
    return jsonify(data().get("loadout_log") or [])


@app.route("/api/sweep")
def api_sweep():
    center = (request.args.get("center") or "").strip()
    if not center:
        return jsonify({"error": "missing center system"}), 400
    try:
        radius = int(request.args.get("radius", "50"))
    except ValueError:
        return jsonify({"error": "radius must be an integer"}), 400
    # Cache-only unless the client explicitly asked for network. `cached_only=1`
    # is still honoured as a legacy override so an old client can't start fetching.
    allow, force = _network_intent()
    cached_only = not allow or request.args.get("cached_only") == "1"
    force = force and not cached_only
    try:
        plotted = unrecorded.remember_plotted(
            unrecorded.STORE, unrecorded.read_navroute(CARGO_JSON_DIR))
    except OSError:
        plotted = unrecorded.read_navroute(CARGO_JSON_DIR)
    try:
        result = sweep.build_sweep(center, radius, data()["systems"],
                                   cached_only=cached_only,
                                   force=force, known_addrs=set(parser_load_dump_addrs()),
                                   commander=data().get("commander"),
                                   plotted=plotted)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except LookupError as e:
        return jsonify({"error": str(e)}), 404
    except sweep.SphereFetchError as e:
        return jsonify({"error": str(e), "slices_done": e.done, "slices_total": e.total}), 502
    except sweep.NETWORK_ERRORS as e:
        # A timeout mid-read is a bare TimeoutError, not a URLError — it used
        # to escape this handler as an unexplained 500.
        return jsonify({"error": f"EDSM lookup failed: {e}"}), 502
    unrec = result.get("unrecorded")
    if unrec and "error" not in unrec:
        try:
            unrec["ledger"] = unrecorded.settle(unrecorded.STORE, unrec, data()["systems"])
        except OSError as e:
            unrec["ledger"] = {"error": str(e)}
    return jsonify(result)


@app.route("/api/sweep/tiers")
def api_sweep_tiers():
    """Which parts of the 100 ly around a centre are already saved. Cache-only."""
    center = (request.args.get("center") or "").strip()
    if not center:
        return jsonify({"error": "missing center system"}), 400
    return jsonify(sweep.saved_tiers(center, data()["systems"]))


@app.route("/api/sweep/saved")
def api_sweep_saved():
    """Every sweep on disk, nearest to you first. Cache-only."""
    d = data()
    pos = (d["systems"].get(d.get("current_system") or "") or {}).get("star_pos")
    here = dict(zip("xyz", pos)) if pos else None
    return jsonify({"from": d.get("current_system") if here else None,
                    "sweeps": sweep.list_saved(d["systems"], here)})


@app.route("/api/sweep/slice")
def api_sweep_slice():
    """Fetch and save one slice of a sweep. The Build button calls this once per
    missing slice, centre outwards, so each lands on screen as it arrives.
    Does nothing without ?fetch=1 / ?refresh=1."""
    center = (request.args.get("center") or "").strip()
    if not center:
        return jsonify({"error": "missing center system"}), 400
    allow, force = _network_intent()
    if not allow:
        return jsonify({"fetched": False})
    try:
        lo, hi = int(request.args.get("lo", "")), int(request.args.get("hi", ""))
        systems = data()["systems"]
        sweep.fetch_slice(center, lo, hi, sweep._lookup_local(center, systems),
                          force=force, local_systems=systems)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except LookupError as e:
        return jsonify({"error": str(e)}), 404
    except sweep.SphereFetchError as e:
        return jsonify({"error": str(e), "slices_done": e.done, "slices_total": e.total}), 502
    return jsonify({"fetched": True, "lo": lo, "hi": hi})


@app.route("/api/unrecorded/absent", methods=["POST"])
def api_unrecorded_absent():
    """Record that a listed system isn't in the galaxy map. Scores the
    estimated tier; for a proven entry it means the proof was wrong."""
    try:
        addr = int((request.get_json(silent=True) or {}).get("id64"))
    except (TypeError, ValueError):
        return jsonify({"error": "id64 required"}), 400
    if not unrecorded.mark_absent(unrecorded.STORE, addr):
        return jsonify({"error": "not listed, or already settled by a visit"}), 404
    return jsonify({"ok": True})


@app.route("/api/sweep/center-options")
def api_sweep_center_options():
    return jsonify(sweep.center_options(data()["systems"]))


@app.route("/api/routes")
def api_routes():
    """Summaries of every saved Spansh plotter export in the routes folder."""
    return jsonify(saved_routes.list_routes())


def _fuel_ledger():
    """The carrier's tritium position: derived tank + baselined reserve."""
    return carrier_fuel.fold(data().get("carrier_fuel_records") or [],
                             carrier_fuel.load_baseline())


@app.route("/api/carrier/tritium")
def api_carrier_tritium():
    """What the carrier is holding. Local — journal + your own baseline."""
    return jsonify(_fuel_ledger())


@app.route("/api/carrier/tritium", methods=["POST"])
def api_carrier_tritium_set():
    """Set (or clear) the reserve baseline the journal can't derive.

    Body: ``{"reserve": <tonnes>}``, or ``{"reserve": null}`` to forget it and
    go back to reporting the reserve as unknown.
    """
    body = request.get_json(silent=True) or {}
    if "reserve" not in body:
        return jsonify({"error": "missing 'reserve'"}), 400
    if body["reserve"] is None:
        carrier_fuel.clear_baseline()
        return jsonify(_fuel_ledger())
    try:
        reserve = int(body["reserve"])
    except (TypeError, ValueError):
        return jsonify({"error": "'reserve' must be a number of tonnes"}), 400
    if reserve < 0:
        return jsonify({"error": "'reserve' cannot be negative"}), 400
    carrier_fuel.set_baseline(reserve)
    return jsonify(_fuel_ledger())


@app.route("/api/carrier")
def api_carrier():
    """Everything the Carrier page shows: identity, where it's parked, what it's
    holding, and where it's been.

    Deliberately no market/commodity data — the trade side of a carrier is a
    different job, and this page is about the ship itself.

    The hop log is own-carrier filtered here rather than at parse time; see
    carrier_log.py for why the owned ID can only be applied after the fact.
    """
    d = data()
    # The commander very often flies the same systems the carrier does, and their
    # own FSDJump states each position exactly — so feeding those in turns most
    # off-board hops from boxel-decoded approximations into exact distances.
    known = {name: rec["star_pos"] for name, rec in (d.get("systems") or {}).items()
             if rec.get("star_pos")}
    log = carrier_log.build(d.get("carrier_log_records") or [],
                            d.get("owned_carrier_id"), known)
    return jsonify({
        "carrier": d.get("carrier"),
        "tritium": _fuel_ledger(),
        "finance": _finance_ledger(),
        "hops": log["hops"],
        "totals": log["totals"],
        "cancelled_requests": log["cancelled_requests"],
    })


def _finance_ledger():
    """The carrier's windowed balance history. See carrier_finance.py for why
    this is windows rather than transactions."""
    d = data()
    recs = d.get("carrier_finance_records") or []
    owned = d.get("owned_carrier_id")
    # Jumping bills on top of the flat upkeep and isn't logged, so the hop log is
    # fed in to say which windows were busy — see carrier_finance.build.
    hops = [h["arrived_at"] for h in carrier_log.build(
        d.get("carrier_log_records") or [], owned)["hops"]]
    ledger = carrier_finance.build(recs, owned, carrier_finance.load_upkeep(), hops)
    # Offered, never applied on its own — an inferred rate is evidence, not a
    # statement, and the commander can read the real one off the game's panel.
    ledger["suggested_upkeep"] = carrier_finance.suggest_upkeep(recs, owned)
    return ledger


@app.route("/api/carrier/upkeep", methods=["POST"])
def api_carrier_upkeep_set():
    """Set (or clear) the weekly upkeep the journal never states.

    Body: ``{"weekly": <credits>}``, optionally with ``core`` and ``services``
    for display. ``{"weekly": null}`` forgets it.
    """
    body = request.get_json(silent=True) or {}
    if "weekly" not in body:
        return jsonify({"error": "missing 'weekly'"}), 400
    if body["weekly"] is None:
        carrier_finance.clear_upkeep()
        return jsonify(_finance_ledger())
    try:
        weekly = int(body["weekly"])
        core = int(body["core"]) if body.get("core") is not None else None
        services = int(body["services"]) if body.get("services") is not None else None
    except (TypeError, ValueError):
        return jsonify({"error": "'weekly', 'core' and 'services' must be numbers"}), 400
    if weekly < 0:
        return jsonify({"error": "'weekly' cannot be negative"}), 400
    carrier_finance.set_upkeep(weekly, core, services)
    return jsonify(_finance_ledger())


@app.route("/api/routes/<path:filename>")
def api_route(filename):
    """One saved route, expanded to waypoints and cross-referenced with journals.

    Carrier routes are re-projected against the live tritium ledger, anchored at
    the system you're actually parked in.
    """
    try:
        return jsonify(saved_routes.get_route(
            filename, data()["systems"], fuel=_fuel_ledger(),
            current_system=data().get("current_system")))
    except LookupError as e:
        return jsonify({"error": str(e)}), 404
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/routes/import", methods=["POST"])
def api_route_import():
    """Import a Spansh plotter export (pasted or uploaded) into the routes folder,
    replacing the old "drop a file into the folder yourself" workflow.

    Body: ``{"data": <parsed plotter JSON>, "name": <optional display name>}``,
    or the plotter JSON directly as the whole body (name comes from its own
    source/destination + a timestamp).
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "expected a JSON body"}), 400
    payload = body["data"] if "data" in body and "result" not in body else body
    name = body.get("name") if "data" in body else None
    try:
        return jsonify(saved_routes.import_route(payload, name))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/routes/<path:filename>/rename", methods=["POST"])
def api_route_rename(filename):
    """Set the display label shown for a saved route (does not touch the
    underlying filename other endpoints reference)."""
    body = request.get_json(silent=True) or {}
    new_label = (body.get("name") or "").strip()
    if not new_label:
        return jsonify({"error": "missing 'name'"}), 400
    try:
        return jsonify(saved_routes.rename_route(filename, new_label))
    except LookupError as e:
        return jsonify({"error": str(e)}), 404


@app.route("/api/routes/<path:filename>", methods=["DELETE"])
def api_route_delete(filename):
    try:
        saved_routes.delete_route(filename)
        return jsonify({"deleted": filename})
    except LookupError as e:
        return jsonify({"error": str(e)}), 404


def _start_pos(spec):
    """Resolve a route start: 'sol', 'current', or a system name -> XYZ."""
    if not spec or spec.lower() == "sol":
        return planner.SOL
    d = data()
    if spec.lower() == "current":
        cur = d.get("current_system")
        rec = d["systems"].get(cur) if cur else None
        if rec and rec.get("star_pos"):
            return tuple(rec["star_pos"])
        return planner.SOL
    rec = d["systems"].get(spec)
    if rec and rec.get("star_pos"):
        return tuple(rec["star_pos"])
    return planner.SOL


@app.route("/api/plan-route")
def plan_route():
    """Build a flyable route over our own systems (Canonn POIs or candidates).

    Query params:
      source   'canonn' (POI systems) | 'candidates' (top-scored)
               | 'canon' (Canonn Codex fixed sites)                  [canonn]
      category with source=canon, restrict to one codex category
      start    'sol' | 'current' | <system name>                     [sol]
      unvisited '1' to keep only systems you haven't visited yet
      near     focal system name; with radius, restrict to a bubble around it
      radius   ly around `near` to include
      kinds    comma list to filter POI kinds (guardian,thargoid,tourist_beacon,
               listening_post,scenic)
      max      cap the number of stops
      jump_range  ly/jump, to estimate jump count
    """
    d = data()
    source = request.args.get("source", "canonn")
    want_unvisited = request.args.get("unvisited") in ("1", "true", "True")
    kinds = {k for k in (request.args.get("kinds", "").split(",")) if k}
    near = request.args.get("near")
    radius = request.args.get("radius", type=float)
    max_stops = request.args.get("max", type=int)
    jump_range = request.args.get("jump_range", type=float)

    if source == "canon":
        # The codex's hand-authored fixed sites (gathering farms & landmarks).
        points = canon.route_targets(d["systems"], request.args.get("category"))
    elif source == "candidates":
        points = [
            {"name": r["name"], "star_pos": s["star_pos"], "score": r["score"],
             "kinds": canonn.kinds_for(r["name"], s.get("system_address"))}
            for r in rank_systems(d["systems"], limit=500)
            for s in [d["systems"][r["name"]]]
            if s.get("star_pos")
        ]
    else:  # canonn POI systems
        points = [p for p in canonn.catalog_systems(d["systems"]) if p.get("star_pos")]

    if kinds:
        points = [p for p in points if kinds & set(p.get("kinds", []))]
    if want_unvisited:
        points = [p for p in points if not p.get("visited")]

    if near and radius:
        focal = _start_pos(near)
        points = [p for p in points
                  if planner._dist(focal, p["star_pos"]) <= radius]

    result = planner.plan_route(points, start_pos=_start_pos(request.args.get("start")),
                                jump_range=jump_range, max_stops=max_stops)
    result["source"] = source
    return jsonify(result)


@app.route("/api/boxel-scan")
def boxel_radius_scan():
    """Rank the scoreable boxels around a point by how many unvisited systems they hold.

    Params: center=<system|current>, radius=<ly>, mass=<a-h|all>,
    sort=<unvisited|distance>, limit=<n>.

    ``mass`` is effectively a star-class filter — boxel size tracks primary mass,
    so `h` cubes are where the black holes are and `a` cubes are brown dwarfs.
    Only cubes with a record can be scored (a record proves a roster); cubes with
    no record are absent, not empty. Entirely local.
    """
    d = data()
    arg = request.args.get("center", "current")
    if arg.lower() == "current":
        arg = d.get("current_system") or "Sol"
    lower = {k.lower(): k for k in d["systems"]}
    name = lower.get(arg.lower(), arg)
    rec = d["systems"].get(name)
    if not rec:
        return jsonify({"error": f"'{arg}' isn't one of your systems"}), 404
    pos = rec.get("star_pos")
    if not pos and rec.get("system_address"):
        pos = list(id64.decode_coords(int(rec["system_address"])))
    if not pos:
        return jsonify({"error": f"no position known for '{name}'"}), 404

    mass = request.args.get("mass", "all").lower()
    out = boxel.radius_scan(
        tuple(pos), d["systems"], set(parser_load_dump_addrs()),
        radius=max(10.0, min(20000.0, request.args.get("radius", default=500, type=float))),
        mass=None if mass in ("all", "") else mass,
        sort=request.args.get("sort", "unvisited"),
        limit=max(1, min(500, request.args.get("limit", default=200, type=int))),
    )
    out["center"] = name
    out["center_pos"] = {"x": round(pos[0], 1), "y": round(pos[1], 1), "z": round(pos[2], 1)}
    out["mass_notes"] = boxel.MASS_NOTES
    out["mass_profile"] = boxel.mass_profile(d["systems"])
    return jsonify(out)


@app.route("/api/boxel")
def boxel_explore():
    """Enumerate every system in a boxel and score your coverage of it.

    Params: system=<name|current> (defaults to your current system), or
    id64=<n> to explore a boxel by raw address — which is how you hop to a
    neighbouring cube you've never visited, since it's in none of your records.
    limit=<n> highest sequence number to enumerate (default 32).

    Each sibling is classified visited / known / unvisited (proven to exist by
    contiguous numbering, and you've never been — the targets) / beyond (past the
    proven roster; verify in-game). Entirely local.

    NOTE: "unvisited" is not "undiscovered". The dump we check against holds only
    the commander's own visited ids, so it can say nothing about a system he has
    never been to. Claiming otherwise would be inventing significance.
    """
    d = data()
    limit = max(1, min(255, request.args.get("limit", default=32, type=int)))
    raw = request.args.get("id64", type=int)
    by_addr = {int(r["system_address"]): n for n, r in d["systems"].items() if r.get("system_address")}

    if raw:
        # Arbitrary address: no journal record needed, so name it offline.
        addr = raw
        name = (by_addr.get(addr)
                or procgen.generate_name(addr) or procgen.likely_ha_name(addr)
                or f"[id64 {addr}]")
    else:
        arg = request.args.get("system", "current")
        if arg.lower() == "current":
            arg = d.get("current_system") or "Sol"
        lower = {k.lower(): k for k in d["systems"]}
        name = lower.get(arg.lower(), arg)
        rec = d["systems"].get(name)
        if not rec or not rec.get("system_address"):
            return jsonify({"error": f"'{arg}' isn't one of your systems (or has no id64)"}), 404
        addr = int(rec["system_address"])
    dump_addrs = set(parser_load_dump_addrs())
    out = boxel.explore(addr, d["systems"], dump_addrs, limit=limit)
    out["system"] = name
    out["mass_code"] = "abcdefgh"[addr & 7]
    out["boxel_size"] = id64.boxel_size(addr)
    out["here_n2"] = id64.boxel_n2(addr)
    # Minimap: where this cube sits, and how the cubes around it score.
    bx, by, bz = id64.decode_coords(addr)
    out["coords"] = {"x": round(bx, 1), "y": round(by, 1), "z": round(bz, 1)}
    out["neighborhood"] = boxel.neighborhood(
        addr, d["systems"], dump_addrs,
        span=request.args.get("span", default=1, type=int))
    cur = d.get("current_system")
    cur_rec = d["systems"].get(cur) if cur else None
    cur_addr = cur_rec.get("system_address") if cur_rec else None
    if cur_addr:
        cx, cy, cz = id64.decode_coords(int(cur_addr))
        out["you"] = {
            "name": cur, "id64": int(cur_addr),
            "x": round(cx, 1), "y": round(cy, 1), "z": round(cz, 1),
            "same_boxel": id64.boxel_base(int(cur_addr)) == id64.boxel_base(addr),
        }
    else:
        out["you"] = None
    # Canonn POIs for any sibling that has them.
    for r in out["siblings"]:
        r["poi_kinds"] = canonn.kinds_for(r["name"], r["id64"])
    return jsonify(out)


def _edsm_batch_lookup(names, allow_fetch):
    """Classify boxel serial names against EDSM (community coverage).

    Returns name -> EDSM record dict (community HAS it) / False (checked, EDSM
    does NOT have it). A name ABSENT from the returned dict was not checked —
    a cache miss in cache-only mode — so the caller must treat it as unknown,
    never as virgin. Batched (50/req), cached to cache/edsm/. A cached batch is
    reused at any age — staleness never forces a refetch. Fetches only when
    ``allow_fetch`` (an explicit Survey/search) AND nothing is cached; the live
    SSE refresh passes False and stays cache-only.
    """
    out = {}
    for i in range(0, len(names), 50):
        batch = names[i:i + 50]
        key = "boxelsweep__" + hashlib.md5("|".join(batch).encode()).hexdigest()[:20]
        cache_file = CACHE_DIR / f"{key}.json"
        cached = diskcache.read(cache_file)
        data_map = cached.value if cached is not None else None
        if data_map is None and allow_fetch:
            params = [("systemName[]", n) for n in batch]
            params += [("showCoordinates", 1), ("showId", 1)]
            url = "https://www.edsm.net/api-v1/systems?" + urllib.parse.urlencode(params)
            try:
                found = net_gateway.fetch_json("edsm", url, timeout=EDSM_BATCH_TIMEOUT)
                data_map = {rec["name"]: rec for rec in (found or [])}
                diskcache.write(cache_file, data_map)
                time.sleep(0.4)                      # be kind to EDSM
            except Exception:
                data_map = None                      # network hiccup -> unchecked
        if data_map is not None:
            for n in batch:
                out[n] = data_map.get(n, False)      # known rec, or False = checked-absent
        # else: leave batch names absent from `out` = unchecked
    return out


def _edsm_resolve_boxel(name, mass_code, allow_fetch):
    """Resolve a catalogue/hand-authored name (e.g. 'HIP 9221') to the boxel it
    sits in, via EDSM. Returns (boxel_id64, resolved_name) or (None, None).

    Uses EDSM *coordinates* (reliable) rather than EDSM's id64 (which is bad
    data for many hand-named systems — HIP 9221's EDSM id64 decodes hundreds of
    ly from its real position), snapping to the ``mass_code`` cube that contains
    those coordinates. Cached; only fetches when ``allow_fetch``."""
    key = _safe_cache_key(name)
    legacy_key = _legacy_cache_key(name)
    cached = diskcache.read_migrating(
        CACHE_DIR / f"sys__{key}.json", CACHE_DIR / f"sys__{legacy_key}.json",
        verify=lambda v: isinstance(v, dict) and (v.get("name") or "").casefold() == name.casefold())
    info = cached.value if cached is not None else None
    if info is None and allow_fetch:
        info = edsm_get("/api-v1/system", {"systemName": name, "showId": 1,
                                           "showCoordinates": 1}, f"sys__{key}",
                        legacy_cache_key=f"sys__{legacy_key}")
    if not isinstance(info, dict):
        return None, None
    coords = info.get("coords")
    if isinstance(coords, dict) and all(k in coords for k in ("x", "y", "z")):
        m = "abcdefgh".index(mass_code) if mass_code in "abcdefgh" else 3
        return id64.boxel_at_coords((coords["x"], coords["y"], coords["z"]), m), info.get("name") or name
    return None, None


@app.route("/api/boxel-survey")
def boxel_survey_view():
    """Survey one boxel into the 3D viewer's JSON contract.

    Params: system=<name|current> (default) or id64=<n> to survey a cube you've
    never logged. limit=<n> highest serial to enumerate (default 128).
    edsm=<0|1>: when 1 (an explicit Survey/search) the boxel's serials are
    checked against EDSM so community-known systems separate from truly-virgin
    ones, and a catalogue name (HIP 9221) resolves to its cube. When 0/absent
    (tab open, live SSE refresh) it is strictly cache-only — the EDSM disk cache
    is read but never fetched, so a journal write triggers no network call.

    Sources: boxel.explore for the roster, catalog.db scenic sites for GEC POIs,
    parsed records for biology, EDSM for community coverage (cached/throttled).
    """
    d = data()
    limit = max(1, min(255, request.args.get("limit", default=128, type=int)))
    raw = request.args.get("id64", type=int)
    # `edsm=1` is the legacy spelling of the same opt-in; both stay cache-only
    # by default so a tab-open or SSE refresh can never trigger a lookup.
    allow_fetch, _force = _network_intent()
    allow_fetch = allow_fetch or request.args.get("edsm", "0") == "1"
    mass = (request.args.get("mass", "d") or "d").lower()
    by_addr = {int(r["system_address"]): n
               for n, r in d["systems"].items() if r.get("system_address")}
    resolved_note = None

    if raw:
        addr = raw
    else:
        arg = request.args.get("system", "current")
        if arg.lower() == "current":
            arg = d.get("current_system") or "Sol"
        lower = {k.lower(): k for k in d["systems"]}
        name = lower.get(arg.lower(), arg)
        rec = d["systems"].get(name)
        if rec and rec.get("system_address"):
            addr = int(rec["system_address"])
        else:
            # Not in your journals. Resolve the name to the cube containing it
            # via EDSM coordinates (only on an explicit search); else say so.
            addr, resolved = _edsm_resolve_boxel(name, mass, allow_fetch)
            if addr is None:
                if allow_fetch:
                    msg = (f"'{arg}' isn't in your journals, the local catalogue, or EDSM. "
                           f"If you know its id64, enter that to survey its cube.")
                else:
                    msg = (f"'{arg}' isn't in your journals. Hit Survey to look it up on "
                           f"EDSM, or enter its id64.")
                return jsonify({"error": msg}), 404
            resolved_note = (f"{resolved} isn't a procedural system — showing the "
                             f"{mass.upper()} ({int(10 * 2 ** 'abcdefgh'.index(mass))} ly) "
                             f"cube that contains it.")

    edsm_lookup = (lambda names: _edsm_batch_lookup(names, allow_fetch))
    dump_addrs = set(parser_load_dump_addrs())
    payload = boxel_survey.build(addr, d["systems"], dump_addrs,
                                 limit=limit, edsm_lookup=edsm_lookup)
    payload["center"] = by_addr.get(addr) or f"[id64 {addr}]"
    payload["centerId64"] = addr
    payload["edsmChecked"] = allow_fetch
    payload["massChoice"] = mass if mass in "abcdefgh" else "d"
    if resolved_note:
        payload["resolvedNote"] = resolved_note
    # Locator + neighbouring-cubes grid — same fields /api/boxel already
    # computes, folded in here so the consolidated Boxel tab needs one call.
    payload["neighborhood"] = boxel.neighborhood(
        addr, d["systems"], dump_addrs, span=request.args.get("span", default=1, type=int))
    cur = d.get("current_system")
    cur_rec = d["systems"].get(cur) if cur else None
    cur_addr = cur_rec.get("system_address") if cur_rec else None
    if cur_addr:
        cx, cy, cz = id64.decode_coords(int(cur_addr))
        payload["you"] = {
            "name": cur, "id64": int(cur_addr),
            "x": round(cx, 1), "y": round(cy, 1), "z": round(cz, 1),
            "same_boxel": id64.boxel_base(int(cur_addr)) == id64.boxel_base(addr),
        }
    else:
        payload["you"] = None
    return jsonify(payload)


def parser_load_dump_addrs():
    """id64s the community dump knows (cached per-process)."""
    global _DUMP_ADDRS
    if _DUMP_ADDRS is None:
        _DUMP_ADDRS = set(parser_module._load_id64_names())
    return _DUMP_ADDRS


_DUMP_ADDRS = None


@app.route("/api/naming-anomalies")
def naming_anomalies():
    """Hand-placed system names — curated labels that match no procedural or
    catalogue convention (Delphi = the control). Sorted deepest-first; the
    obscure deep ones are the Raxxla-relevant breadcrumbs. Local, no network."""
    sites = naming.hand_placed(data()["systems"])
    return jsonify({
        "systems": sites,
        "total": len(sites),
        "deep": sum(1 for s in sites if s["dist_from_sol"] > 2000),
    })


@app.route("/api/leftovers")
def api_leftovers():
    """Every system still holding unclaimed first-mapped/first-footfall credit
    — whether you found the arrival star or somebody else did.

    Pure-local: a re-read of your own journals through claims.py, no network.
    The whole point is that this needs no community data — `WasMapped` on your
    own scan already told you nobody had probed the body, and nothing has ever
    surfaced it.
    """
    d = data()
    systems = d["systems"]
    cur = d.get("current_system")
    origin = (systems.get(cur) or {}).get("star_pos") if cur else None
    try:
        min_value = int(request.args.get("min_value", "0"))
    except ValueError:
        return jsonify({"error": "min_value must be an integer"}), 400

    rows = claims.leftovers(systems, origin, min_value=min_value)
    return jsonify({
        "origin": cur if origin else None,
        "summary": claims.summary(rows),
        "systems": rows,
    })


@app.route("/api/green-giants")
def api_green_giants():
    """Green Gas Giant collection — 65 known in the galaxy, joined against your
    visited systems. Pure-local: a catalog join, never a network call.

    A GGG is a rendering bug rather than a body class and no Scan field marks
    one, but most can be *predicted* from Scan data (density + temperature,
    see ggg_predict). Your own predicted giants come back under ``predicted``,
    each flagged with whether the catalog already has it.
    """
    d = data()
    return jsonify({
        "summary": canonn.green_gas_giant_summary(d["systems"]),
        "giants": canonn.green_gas_giants(d["systems"]),
        "predicted": dashboard.green_predicted(d),
    })


@app.route("/api/poi")
def api_poi():
    """Every catalogued POI as its own row — the Catalogued POI tab.

    One row per POI rather than per system: type, community rating and
    description belong to the POI, so a system holding a tourist beacon and a
    5-star scenic site cannot honestly report one of each. Local — no network.
    """
    return jsonify(derived("poi", _build_poi))


def _build_poi():
    d = data()
    rows = canonn.catalog_pois(d["systems"])
    return {
        "pois": rows,
        "total": len(rows),
        "systems": len({r["system"] for r in rows}),
        "visited": sum(1 for r in rows if r["visited"]),
        "rated": sum(1 for r in rows if r.get("stars")),
        "unplaced": sum(1 for r in rows if r["dist_from_sol"] is None),
        "kinds": sorted({r["kind_label"] for r in rows}),
    }


@app.route("/api/canonn/xeno")
def canonn_xeno():
    """Community-catalogued Guardian ruins + Thargoid sites (Canonn), cross-
    referenced against your visited systems. Local — no network."""
    d = data()
    cat = canonn.xeno_catalog(d["systems"])
    # Grouped by system, because a system is what you fly to. 2,454 structures
    # across 554 systems: a Guardian system holding three ruins was three rows
    # that read as duplication.
    systems = canonn.xeno_systems(d["systems"])
    visited = sum(1 for s in cat if s["visited"])
    return jsonify({
        "sites": cat,
        "system_rows": systems,
        "total": len(cat),
        "visited": visited,
        "systems": len(systems),
        "systems_visited": sum(1 for s in systems if s["visited"]),
        "unplaced": sum(1 for s in systems if s["dist_from_sol"] is None),
    })


def _visited_points(systems, commander=None):
    """Every visited system with coordinates, enriched with claim/POI status —
    the shared point set for the corridor and the nearby-claim sweep."""
    points = []
    for name, rec in systems.items():
        pos = rec.get("star_pos")
        if not pos:
            continue
        if not (rec.get("visits", 0) > 0 or rec.get("in_visited_cache")):
            continue
        status = sweep._status(rec)
        mapped_n, planets_n = sweep._mapping_progress(rec)
        manual_mapped = bool(rec.get("manually_resolved")
                            and (rec.get("resolution") or {}).get("fully_mapped"))
        points.append({
            "name": name,
            "star_pos": pos,
            "dist_from_sol": rec.get("dist_from_sol"),
            "cache_only": rec.get("cache_only", False),
            "generated_name": rec.get("generated_name", False),
            "ha_likely": rec.get("ha_likely", False),
            "in_dump": rec.get("in_dump"),
            "first_discovery": rec.get("first_discovery"),
            # Same cache-only EDSM lookup sweep._enrich uses for its "1st: you ★"
            # / "1st: <name>" chip — free (no network call here either), and
            # keeps Corridor/Claim-Nearby rows reading identically to a Sweep
            # row for the same system instead of falling back to a bare "known".
            "community_first": sweep._community_first(name, commander),
            "honked": rec.get("honked", False),
            # Does the journal actually HOLD scan data (not just a honk flag)?
            # Mirrors sweep._enrich's `captured` — "honked" alone isn't proof,
            # a pre-log-surveyed system re-honks at Progress=1.0 with zero
            # recoverable Scan events.
            "captured": bool(rec.get("honked") and rec.get("bodies")),
            "visits": rec.get("visits", 0),
            "poi_kinds": canonn.kinds_for(name, rec.get("system_address")),
            # Status/mapping weren't carried at all before — every corridor and
            # claim-nearby row read as "honked" forever, even a system fully
            # FSS'd and (for a star-only system, vacuously) fully mapped. Same
            # status vocabulary and is_fully_mapped() sweep rows/routes use.
            "status": status,
            "fully_mapped": sweep.is_fully_mapped(status, mapped_n, planets_n, manual_mapped),
        })
    return points


@app.route("/api/claim-nearby")
def claim_nearby():
    """All YOUR visited systems within a radius of a focal system — a local
    claim-sweep (distinct from the corridor's point-to-point route). Surfaces
    every claimable near you, not just what's on a through-route.

    Params: center=<system> (default 'current'), radius=<ly, default 150>.
    """
    d = data()
    center_arg = request.args.get("center", "current")
    radius = request.args.get("radius", default=150.0, type=float)
    lower = {k.lower(): k for k in d["systems"]}
    if center_arg.lower() == "current":
        center_arg = d.get("current_system") or "Sol"
    center_name = lower.get(center_arg.lower(), center_arg)
    crec = d["systems"].get(center_name)
    if not crec or not crec.get("star_pos"):
        return jsonify({"error": f"'{center_arg}' isn't one of your located systems"}), 404
    cx, cy, cz = crec["star_pos"]

    near = []
    for p in _visited_points(d["systems"], commander=d.get("commander")):
        x, y, z = p["star_pos"]
        dc = math.sqrt((x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2)
        if dc <= radius:
            near.append({**p, "dist_from_center": round(dc, 1)})
    # A flat distance-from-centre sort reads fine as a list but flies badly —
    # #2 and #3 can be on opposite sides of the centre, so working the list in
    # order means crossing the sphere back and forth every other stop. A
    # nearest-neighbour tour from the centre (same greedy planner as
    # /api/plan-route) turns it into a single efficient sweep instead.
    out = planner.nearest_neighbour(near, start_pos=(cx, cy, cz))
    claimable = [s for s in out if s["in_dump"] is False]
    # None = no id64_names.json here, so what's left to claim isn't known.
    checked = not out or any(s["in_dump"] is not None for s in out)
    return jsonify({
        "center": center_name,
        "radius": radius,
        "systems": out,
        "total": len(out),
        "to_claim": len(claimable) if checked else None,
        "re_fly": sum(1 for s in claimable if not s["honked"]) if checked else None,
    })


@app.route("/api/corridor")
def corridor():
    """Point-to-point route from one of your systems to another, through your
    systems only — reconstructs a corridor you actually flew.

    Params: to=<system> (required), from=<system> (default Sol),
            jump_cap=<ly> (max hop considered, default 2000).
    Each waypoint is enriched with re-scan flags (cache_only / never honked)
    and Canonn POI kinds.
    """
    target = request.args.get("to")
    if not target:
        return jsonify({"error": "missing 'to' system"}), 400
    start = request.args.get("from", "Sol")
    jump_cap = request.args.get("jump_cap", default=2000.0, type=float)

    d = data()
    lower = {k.lower(): k for k in d["systems"]}
    start = lower.get(start.lower(), start)
    target = lower.get(target.lower(), target)
    points = _visited_points(d["systems"], commander=d.get("commander"))

    result = planner.corridor_path(points, start, target, jump_cap=jump_cap)
    if "error" in result:
        return jsonify(result), 404
    # A stop is worth re-scanning if you never uploaded it or never honked it.
    result["rescan_targets"] = sum(
        1 for w in result["waypoints"]
        if w.get("cache_only") or not w.get("honked"))
    result["from"], result["to"] = start, target
    return jsonify(result)


def _nearest_visited(coords):
    """Closest visited system (with coords) to a galactic XYZ point, or None."""
    best = None
    for name, rec in data()["systems"].items():
        p = rec.get("star_pos")
        if not p:
            continue
        d = math.sqrt((p[0] - coords[0]) ** 2 + (p[1] - coords[1]) ** 2 + (p[2] - coords[2]) ** 2)
        if best is None or d < best[1]:
            best = (name, d)
    if best is None:
        return None
    return {"system": best[0], "dist_ly": round(best[1], 1)}


def _resolve_lore_system(name: str, systems: dict, allow_fetch: bool, force: bool) -> dict:
    """Resolve one lore/breadcrumb system's position the exact same way any
    other system in this app resolves: your own journals/visited-cache
    first, then a cached (or, with ``fetch``/``refresh``, live) EDSM lookup.
    No hand-typed distance ever substitutes for this — a name that resolves
    to nothing on either is not a real, flyable ED system (several Dark
    Wheel novella names never made it into the game), and this says so
    rather than guessing.
    """
    rec = systems.get(name)
    if rec and rec.get("star_pos"):
        return {"star_pos": rec["star_pos"], "id64": rec.get("system_address"),
                "source": "journal", "checked": True}
    info = edsm_system(name, force=force, allow_fetch=allow_fetch).get("info")
    if isinstance(info, dict) and info.get("coords"):
        c = info["coords"]
        return {"star_pos": [c["x"], c["y"], c["z"]], "id64": info.get("id64"),
                "source": "edsm", "checked": True}
    # `info is None` means we were never allowed to ask (cache-only and
    # nothing cached yet) — distinct from EDSM actively returning "no such
    # system" (`[]`), which is a confirmed absence, not an unknown.
    return {"star_pos": None, "id64": None, "source": None, "checked": info is not None}


@app.route("/api/raxxla-story")
def raxxla_story_places():
    return jsonify(raxxla_story.build(data()["systems"]))


@app.route("/api/lore")
def lore():
    allow, force = _network_intent()
    systems = data()["systems"]

    def lore_row(name, note):
        r = _resolve_lore_system(name, systems, allow, force)
        dist = round(math.sqrt(sum(c * c for c in r["star_pos"])), 1) if r["star_pos"] else None
        return {"name": name, "note": note, "dist": dist, "star_pos": r["star_pos"],
                "id64": r["id64"], "source": r["source"], "checked": r["checked"]}

    # Cross-reference located signals against the visited footprint; unlocated
    # ones ride along as a reference checklist.
    lore_signals = []
    for sig in LORE_SIGNALS:
        entry = dict(sig)
        entry["nearest_visited"] = _nearest_visited(sig["coords"]) if sig.get("coords") else None
        lore_signals.append(entry)
    # Anchors, each with the nearest system you've actually visited to it.
    anchors = []
    for anc in RAXXLA_ANCHORS:
        entry = {k: anc[k] for k in ("key", "name", "weight", "coords", "note")}
        entry["nearest_visited"] = _nearest_visited(anc["coords"])
        anchors.append(entry)
    return jsonify({
        "old_worlds": [lore_row(n, note) for (n, note) in OLD_WORLDS_CLUSTER],
        "other_lore_systems": [lore_row(n, note) for (n, note) in OTHER_LORE_SYSTEMS],
        "guardian_beacons": [lore_row(n, note) for (n, note) in GUARDIAN_BEACONS],
        "breadcrumbs": BREADCRUMBS,
        "anchors": anchors,
        "lore_signals": lore_signals,
    })


@app.route("/api/canon")
def api_canon():
    """The Canonn Codex — curated in-fiction reference, cross-referenced against
    the commander's own footprint. Pure-local: no EDSM/Spansh calls."""
    category = request.args.get("category") or None

    def build():
        d = data()
        cur = d.get("current_system")
        cur_rec = d["systems"].get(cur) if cur else None
        you_pos = cur_rec.get("star_pos") if cur_rec else None
        return canon.catalog(d["systems"], category, you_pos=you_pos)

    # Cached per parse *per category* — the category is the only input that
    # isn't derived from the parse itself (`you_pos` comes from the same
    # journals), and cross-referencing every codex entry against every system
    # is the most expensive read left in the app.
    return jsonify(derived(f"canon:{category}", build))


@app.route("/api/stellar")
def api_stellar():
    """The stellar glossary — every StarType the journal can emit, with the
    commander's own census of each laid over it and broken down per galactic
    region. Pure-local: reference table plus parsed journals, no network."""
    d = data()
    resolver = regions.Resolver(d["systems"], d.get("codex_entries"))
    return jsonify(stellar.catalog(d["systems"], resolver))


@app.route("/api/bio-values")
def api_bio_values():
    """Authoritative Vista Genomics exobiology sale values (per species, with the
    x5 first-footfall multiplier) — the single source of truth the frontend uses
    so value estimates match the game. Static reference, no network."""
    return jsonify(bio_values.table())


@app.route("/api/version")
def version():
    with _state_lock:
        return jsonify({"version": _state_version})


# --- process control -------------------------------------------------------
#
# ↻ Refresh re-reads the journals; it cannot pick up a change to the *Python*,
# because that was loaded when the process started. Editing app.py or any module
# means going to a terminal, and the browser then also needs a hard reload for
# the new static files — a two-step dance nobody remembers, so people run stale
# code and think a feature is broken. Restart closes that loop from the header.
#
# Stop hands the port to standby.py — the launch page — rather than exiting. A
# page cannot start a server that is not running, so the process stays up in a
# minimal image with a Start button on it, and the browser tab lives through the
# whole cycle. See server_control.py; quitting for real is Ctrl-C.
_START_TIME = time.time()


def _control_denial() -> str | None:
    return server_control.control_denial(request, CFG.host)


@app.route("/api/server")
def api_server():
    """Which image is running, since when, and whether this browser may drive it.

    `mode` is what the front end switches on — this route answers in both images
    (standby.py serves the same shape), so one poller covers start, stop and
    restart. `started_at` is the restart witness: two wrong ones were tried
    first, since "does it answer" is satisfied by the old process still serving
    and **`pid` never changes at all**, because `execv` replaces the image inside
    the same process.
    """
    return jsonify({
        "mode": "running",
        "pid": os.getpid(),
        "started_at": _START_TIME,
        "uptime": round(time.time() - _START_TIME, 1),
        "host": CFG.host,
        "port": CFG.port,
        # `controls` answers a GET, which carries no custom header, so it reports
        # only the environmental half of the gate — enough to decide whether to
        # render the buttons at all.
        "controls": CFG.host in server_control.LOOPBACK
                    and request.remote_addr in server_control.LOOPBACK,
        "python": sys.executable,
        "argv": sys.argv,
        "desktop": bool(server_control.DESKTOP),
        "version": VERSION,
    })


@app.route("/api/server/restart", methods=["POST"])
def api_server_restart():
    """Re-exec this process, picking up every Python change on disk.

    `os.execv` rather than spawn-and-die: the replacement inherits the terminal
    and the working directory, so a server started with `./run.sh` keeps printing
    to the same console. The listening socket has to be sealed off first — see
    `server_control.seal_inherited_fds`.

    If the code on disk does not import, this exits and nothing comes back — the
    honest failure, and the reason the UI reports a restart it cannot confirm
    instead of claiming one.
    """
    denial = _control_denial()
    if denial:
        return jsonify({"error": denial}), 403
    server_control.restart()
    return jsonify({"restarting": True, "pid": os.getpid()})


@app.route("/api/server/stop", methods=["POST"])
def api_server_stop():
    """Unload the app, leaving the launch page holding the port.

    Not `os._exit`: that was the first version, and it stranded the tab on a
    dead socket with no way back except a terminal — which defeats the button.
    Becoming standby.py frees everything the app had parsed (the process image
    is discarded wholesale) while keeping something alive to press Start on.
    """
    denial = _control_denial()
    if denial:
        return jsonify({"error": denial}), 403
    if server_control.DESKTOP:
        return jsonify({"error": "Close the window to quit."}), 409
    server_control.exec_after_response(server_control.python_cmd("standby.py"))
    return jsonify({"stopping": True, "pid": os.getpid()})


@app.route("/api/config")
def api_config():
    """What this install resolved to, and where each value came from.

    The first thing to look at when the app finds no journals on someone else's
    machine: it reports the detected paths, whether they exist, and which
    config.toml (if any) was read. Pure-local; never contains an API key.
    """
    info = CFG.describe()
    info["config_paths_searched"] = [str(p) for p in config_module.config_paths()]
    info["journal_files"] = len(journal_files())
    info["deposits_path"] = str(deposit_store.db_path())
    assets = config_module.check_assets(CFG)
    info["assets"] = assets
    info["missing_required"] = [a["name"] for a in assets
                                if a["required"] and not a["present"]]
    info["missing_optional"] = [a["name"] for a in assets
                                if not a["required"] and not a["present"]]
    return jsonify(info)


def _journal_folder_denial():
    if denial := _control_denial():
        return jsonify({"error": denial}), 403
    if os.environ.get("RAXXLA_JOURNAL_DIR"):
        return jsonify({"error": "The folder is set by RAXXLA_JOURNAL_DIR on this computer, which beats a pick here."}), 409
    return None


@app.route("/api/journal-folder", methods=["GET", "POST"])
def api_journal_folder():
    """Which game folder is read, and picking another. POST {"path": "..."}, or null to
    go back to finding it. Takes effect on the next start: everything reads it once."""
    if request.method == "POST":
        if refused := _journal_folder_denial():
            return refused
        path = (request.get_json(silent=True) or {}).get("path")
        if path is None:
            config_module.pick_journal_dir(None)
            return jsonify({"saved": True, "path": None})
        text = str(path).strip().strip('"')
        found = config_module.journals_in(Path(text).expanduser()) if text else None
        if not found:
            return jsonify({"error": "No Elite journals in that folder. Look for files named Journal.<date>.log."}), 400
        config_module.pick_journal_dir(found.resolve())
        return jsonify({"saved": True, "path": str(found.resolve())})
    picked = config_module.picked_journal_dir()
    return jsonify({"path": str(CFG.journal_dir) if CFG.journal_dir else None,
                    "exists": bool(CFG.journal_dir and CFG.journal_dir.is_dir()),
                    "files": len(journal_files()), "picked": bool(picked), "version": VERSION})


_folder_dialog = threading.Lock()


@app.route("/api/journal-folder/browse", methods=["POST"])
def api_journal_folder_browse():
    """Open the computer's own folder window. In a process of its own: a window toolkit
    started on a server thread can take the whole app down with it."""
    if refused := _journal_folder_denial():
        return refused
    if not _folder_dialog.acquire(blocking=False):
        return jsonify({"error": "The folder window is already open. Look behind this one."}), 409
    try:
        if server_control.DESKTOP:
            return jsonify({"path": server_control.DESKTOP.pick_folder()})
        done = subprocess.run(server_control.python_cmd("folder_dialog.py"), capture_output=True, timeout=600,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        done = None
    finally:
        _folder_dialog.release()
    if not done or done.returncode:
        return jsonify({"error": "The folder window could not open. Paste the folder instead."}), 500
    return jsonify({"path": done.stdout.decode("utf-8").strip() or None})


@app.route("/api/update")
def api_update():
    """This version, and the newer one if there is one. Touches no network; see updates.py.
    The page asks for this when it has loaded, which is what shows a new version works."""
    versions.proven()
    return jsonify(updates.state())


@app.route("/api/update/use/<version>", methods=["POST"])
def api_update_use(version):
    if denial := _control_denial():
        return jsonify({"error": denial}), 403
    try:
        updates.use(version)
    except updates.UpdateError as e:
        return jsonify({"error": str(e)}), 409
    return jsonify({"restarting": True})


@app.route("/api/update/<what>", methods=["POST"])
def api_update_do(what):
    if denial := _control_denial():
        return jsonify({"error": denial}), 403
    act = {"check": updates.check, "install": updates.install, "seen": updates.seen}.get(what)
    if not act:
        return jsonify({"error": "unknown"}), 404
    try:
        act()
    except updates.UpdateError as e:
        return jsonify({"error": str(e)}), 409
    return jsonify(updates.state())


@app.route("/api/cache-status")
def api_cache_status():
    """Per-category age summary of every on-disk cache — the Settings tab's
    data source. Pure read; touches no network. See cache_status.py."""
    return jsonify(cache_status.summarize(data()["systems"]))


@app.route("/api/net-audit")
def api_net_audit():
    """The last 200 live network calls this server process has made (EDSM,
    Spansh, Canonn) — every one routed through net_gateway.py, the single
    choke point for outbound requests. Pure read of an in-memory log; taking
    this call never itself hits the network."""
    return jsonify(net_gateway.audit_log())


@app.route("/api/cache-refresh", methods=["POST"])
def api_cache_refresh():
    """Batch-refresh one cache category's name-bearing entries.

    Body: {"category": "<key>", "scope": "stale"|"all"}. Only reachable by an
    explicit POST from the Settings tab's Refresh button — never by a tab open
    or the SSE loop, matching every other refresh path in this app.
    """
    payload = request.get_json(silent=True) or {}
    category = payload.get("category")
    scope = payload.get("scope", "stale")

    summary = cache_status.summarize(data()["systems"])
    group = next((g for g in summary["groups"] if g["key"] == category), None)
    if not group:
        return jsonify({"error": f"unknown category '{category}'"}), 404
    if not group["refreshable"]:
        return jsonify({
            "error": f"'{category}' has no per-item refresh here — "
                     f"use that tab's own Refresh button instead",
        }), 400

    fetcher = {
        "edsm_system": _refresh_cached_edsm_system,
        "edsm_bodies": _refresh_cached_edsm_bodies,
        "spansh_search": _refresh_cached_spansh,
    }.get(category)
    names = [it["name"] for it in group["items"]
             if it.get("name") and (scope == "all" or it["stale"])]

    refreshed, errors = [], []
    for name in names:
        try:
            fetcher(name)
            refreshed.append(name)
            time.sleep(0.4)  # be kind to the upstream API — same courtesy as _edsm_batch_lookup
        except Exception as e:
            errors.append({"name": name, "error": str(e)})
    return jsonify({"category": category, "refreshed": len(refreshed),
                    "names": refreshed, "errors": errors})


@app.route("/api/cache-clear", methods=["POST"])
def api_cache_clear():
    """Delete every on-disk file for one cache category. Body: {"category": "<key>"}.
    catalog.db isn't a network cache — deleting it here just removes the file;
    it rebuilds automatically the next time the server starts (see __main__),
    or immediately via /api/catalog-rebuild."""
    payload = request.get_json(silent=True) or {}
    category = payload.get("category")

    if category == "catalog_db":
        catalog_db = CFG.catalog_db
        existed = catalog_db.exists()
        if existed:
            catalog_db.unlink()
        canonn.invalidate()
        return jsonify({"category": category, "cleared": 1 if existed else 0})

    try:
        cleared = cache_status.clear_category(category)
    except KeyError:
        return jsonify({"error": f"unknown category '{category}'"}), 404
    return jsonify({"category": category, "cleared": cleared})


@app.route("/api/catalog-update", methods=["POST"])
def api_catalog_update():
    """Non-destructive: re-fetch every Canonn/GEC source live and merge in
    anything new, without touching the existing file or any visited state
    already on it (see scripts/build_catalog.py — every importer's sync()
    is additive). The safe, everyday action; Rebuild is the clean-slate one."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
        import build_catalog
        build_catalog.update()
        canonn.invalidate()
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    return jsonify(cache_status.summarize(data()["systems"]))


@app.route("/api/catalog-rebuild", methods=["POST"])
def api_catalog_rebuild():
    """Rebuild catalog.db from scratch, right now — deletes the file
    first, same clean-slate build that runs automatically on server start
    when it's missing (see scripts/build_catalog.py), but on demand from
    the Settings tab's danger zone."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
        import build_catalog
        build_catalog.rebuild()
        canonn.invalidate()
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    return jsonify(cache_status.summarize(data()["systems"]))


@app.route("/api/events")
def events():
    """SSE stream: emit a 'change' event whenever journals change, heartbeat every 15s."""

    def stream():
        global _sse_clients, _last_active
        with _activity_lock:
            _sse_clients += 1
        try:
            last_seen = -1
            # Send initial hello so clients can show the connection state.
            yield f"event: hello\ndata: {_change_seq()}\n\n"
            while True:
                with _state_lock:
                    if _change_seq() > last_seen:
                        last_seen = _change_seq()
                        payload = last_seen
                        yield_event = True
                    else:
                        _state_changed.wait(timeout=15)
                        if _change_seq() > last_seen:
                            last_seen = _change_seq()
                            payload = last_seen
                            yield_event = True
                        else:
                            payload = None
                            yield_event = False
                if yield_event:
                    yield f"event: change\ndata: {payload}\n\n"
                else:
                    yield ": heartbeat\n\n"
        finally:
            # Reached on disconnect (GeneratorExit) as much as on a real error —
            # this is the only place a tab closing becomes visible server-side.
            with _activity_lock:
                _sse_clients -= 1
                if _sse_clients == 0:
                    _last_active = time.time()

    headers = {
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
        "Connection": "keep-alive",
    }
    return Response(stream(), mimetype="text/event-stream", headers=headers)


def _finish_catalog():
    """Build what the catalogue lacks after the page is up, so a first start isn't blank."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
        import build_catalog
        if not build_catalog.unfinished():
            return
        print(f"\n  Building {CFG.catalog_db} from community sources ...", flush=True)
        build_catalog.finish()
    except Exception as e:
        print(f"  Catalog build failed: {e}")
        print("  The app runs without it: POI badges and routes lose Canonn/GEC coverage. "
              "Try Update in Settings.", flush=True)
    canonn.invalidate()
    _bump_state()


def prepare():
    """Everything a start does before serving. Raises SystemExit if your saves can't be copied."""
    config_module.plain_output()
    try:
        if _brought := saves.bring_over(CFG):
            print(f"\n  Copied {_brought} saved files to {CFG.library_dir}. The old ones are still where they were.")
    except OSError as e:
        print(f"\n  Could not copy your saves to {CFG.library_dir}: {e}")
        print("  Nothing was changed. Fix that and start again.", flush=True)
        raise SystemExit(1)
    _start_watcher_once()
    _start_carrier_watch_if_on()
    _start_position_tracker()
    _start_lighthouse_auto()
    print(f"\n  Raxxla Hunter — http://{CFG.host}:{CFG.port}")
    print(f"  Config: {CFG.source}")
    print(f"  Journal dir: {JOURNAL_DIR}")
    print(f"  Exists: {JOURNAL_DIR.exists()}")
    if CFG.auto_stop_idle_minutes > 0:
        print(f"  Auto-stop: drops to standby {CFG.auto_stop_idle_minutes:g} min after the last tab closes")
    else:
        print("  Auto-stop: disabled (auto_stop_idle_minutes = 0)")

    threading.Thread(target=_finish_catalog, daemon=True, name="catalogue").start()

    # First-run diagnostic. Every one of these degrades gracefully, so without
    # this a partial clone just quietly does less and the user never learns why.
    _assets = config_module.check_assets(CFG)
    _missing = [a for a in _assets if not a["present"]]
    if _missing:
        print("\n  Missing:")
        for a in _missing:
            tag = "REQUIRED" if a["required"] else "optional"
            print(f"    [{tag}] {a['name']}: {a['why']}")
            print(f"               looked in {a['path']}")
        if any(a["required"] for a in _missing):
            print("\n  Set paths in config.toml (see config.example.toml),"
                  " or check /api/config.")
    print(f"\n  Watcher: polling every 2s\n", flush=True)


if __name__ == "__main__":
    prepare()
    _start_idle_watchdog_once()
    app.run(host=CFG.host, port=CFG.port, debug=False, threaded=True)
