"""Spiral-shell sweep planner.

Given a focal system, fetches EDSM's known systems within a sphere, organises
them into concentric shells by distance from the centre, and cross-references
each with local journal data so the dashboard can show what is visited,
partial, fully scanned, or untouched.
"""
import http.client
import json
import math
import re
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

from lore import OLD_WORLDS_CLUSTER, OTHER_LORE_SYSTEMS
from scoring import score_system
from body_features import features_from_spansh_bodies, features_from_journal, ordered

try:
    import system_channels                 # native notable/anomaly channels
except Exception:
    system_channels = None
import id64
import unrecorded
import diskcache
import net_gateway
from config import CFG

from http_config import (
    EDSM_TIMEOUT,
    SPANSH_SEARCH_URL,
    SPANSH_TIMEOUT,
)

CACHE_DIR = CFG.cache_dir
CACHE_DIR.mkdir(parents=True, exist_ok=True)
EDSM_SPHERE_MAX = 100  # EDSM hard-caps sphere-systems radius at 100 LY

# The sweep's radii add up: each is the last one plus a further ring, so going
# from 20 to 50 ly only fetches what lies between. Shells are always 10 ly.
SWEEP_TIERS = (10, 20, 50, 70, 100)
SHELL_WIDTH = 10

# What is fetched and saved, one file per slice per provider. Slices line up
# with the tiers, and the big outer ones are cut finer: volume grows with the
# cube of the distance (70-100 ly is two thirds of the whole 100 ly sphere), and
# one call for all of it near the bubble timed out more often than not. No slice
# holds much more space than a 50 ly sphere.
_SLICE_CUTS = (0, 10, 20, 50, 60, 70, 75, 80, 85, 90, 95, 100)
SLICES = tuple(zip(_SLICE_CUTS, _SLICE_CUTS[1:]))

SLICE_TIMEOUT = 30      # seconds per EDSM call
SLICE_RETRY_WAIT = 3    # seconds before the one retry of a failed call

# Everything a flaky or slow EDSM response can raise: URLError/HTTPError and a
# bare TimeoutError mid-read (all OSError), a truncated body (IncompleteRead),
# or a cut-off JSON document.
NETWORK_ERRORS = (OSError, http.client.HTTPException, json.JSONDecodeError, UnicodeDecodeError)


class SphereFetchError(Exception):
    """EDSM failed on one slice of a sweep. Slices already fetched are saved,
    so building again resumes from the failed one."""

    def __init__(self, message: str, done: int, total: int):
        super().__init__(message)
        self.done, self.total = done, total


CANDIDATE_SCORE_THRESHOLD = 20

# Spansh systems search — used purely for the "last updated" timestamp, i.e. the
# last time anyone submitted data for a system to EDDN (last visit + upload).
# EDSM's sphere-systems endpoint carries no such timestamp, so we fetch it here
# and join on id64. Best-effort: any failure just yields no freshness data.
SPANSH_PAGE_SIZE = 500  # Spansh caps a page at 500; larger sizes silently break
SPANSH_MAX_PAGES = 20   # safety cap → at most 10k systems per slice


_safe_cache_key = diskcache.safe_key
_legacy_cache_key = diskcache.legacy_safe_key


def _cache_path(label: str, radius: int) -> Path:
    return CACHE_DIR / f"sphere__{_safe_cache_key(label)}__{radius}.json"


def _legacy_cache_path(label: str, radius: int) -> Path:
    return CACHE_DIR / f"sphere__{_legacy_cache_key(label)}__{radius}.json"


def _sphere_contains(rows, *, name: str | None = None, coords: tuple | None = None,
                     eps: float = 0.6) -> bool:
    """Best-effort proof that a cached sphere's rows really were built around
    this center — checked only for a legacy-keyed hit (a fresh fetch never
    needs this). Two distinct centers could have collided under the old
    pre-digest key, so a legacy file is not proof it belongs to *this*
    request. An empty list is itself an assertion — "nothing known within
    this radius of this exact center" — not a neutral non-claim, so it's
    rejected same as a non-matching row: migrating it in for a different,
    colliding center would silently promote that center from unchecked to
    confirmed-empty."""
    if not isinstance(rows, list) or not rows:
        return False
    for r in rows:
        if name is not None and (r.get("name") or "").casefold() == name.casefold():
            return True
        if coords is not None:
            c = r.get("coords") or {}
            if all(k in c for k in ("x", "y", "z")):
                if (abs(c["x"] - coords[0]) < eps and abs(c["y"] - coords[1]) < eps
                        and abs(c["z"] - coords[2]) < eps):
                    return True
    return False


def _edsm_get(url: str, timeout: float = EDSM_TIMEOUT):
    return net_gateway.fetch_json("edsm", url, timeout=timeout) or []


def _edsm_get_retrying(url: str):
    """One retry after a short pause: most EDSM failures here are a slow or
    dropped response, not a hard error."""
    try:
        return _edsm_get(url, timeout=SLICE_TIMEOUT)
    except NETWORK_ERRORS:
        time.sleep(SLICE_RETRY_WAIT)
        return _edsm_get(url, timeout=SLICE_TIMEOUT)


def _describe(exc: BaseException) -> str:
    if isinstance(exc, TimeoutError) or "timed out" in str(exc):
        return "timed out"
    return str(exc) or type(exc).__name__


def _edsm_sphere(query: dict, lo: int, hi: int) -> list[dict]:
    """One sphere-systems call for everything lo..hi ly out.

    Starts 1 ly inside `lo`: EDSM rounds distances, so slices that merely
    touched could both miss a system on the boundary. Readers merge by id.
    """
    params = {**query, "radius": hi, "showCoordinates": 1, "showId": 1,
              "showInformation": 1, "showPrimaryStar": 1, "showPermit": 1}
    if lo > 0:
        params["minRadius"] = lo - 1
    url = f"https://www.edsm.net/api-v1/sphere-systems?{urllib.parse.urlencode(params)}"
    rows = _edsm_get_retrying(url)
    return rows if isinstance(rows, list) else []   # {} = a centre EDSM doesn't know


def _edsm_has_ids(ids: list[int]) -> set[int]:
    """The subset of ``ids`` EDSM knows (one request, up to ~50 ids)."""
    params = [("systemId64[]", i) for i in ids] + [("showId", 1)]
    url = "https://www.edsm.net/api-v1/systems?" + urllib.parse.urlencode(params)
    found = _edsm_get_retrying(url)
    time.sleep(0.4)                  # be kind to EDSM: a sweep can ask 20 of these
    return {int(r["id64"]) for r in found if isinstance(r, dict) and r.get("id64")} \
        if isinstance(found, list) else set()


def _spansh_has_ids(ids: list[int]) -> set[int]:
    """The subset of ``ids`` Spansh knows (one request)."""
    body = json.dumps({"filters": {"id64": {"value": [int(i) for i in ids]}},
                       "size": len(ids)}).encode("utf-8")
    payload = net_gateway.fetch_json("spansh", SPANSH_SEARCH_URL, method="POST", data=body,
                                     headers={"Content-Type": "application/json"},
                                     timeout=SPANSH_TIMEOUT)
    if not isinstance(payload, dict):
        raise ValueError("unexpected Spansh answer")
    return {int(r["id64"]) for r in payload.get("results") or [] if r.get("id64") is not None}


def fetch_sphere_by_coords(x: float, y: float, z: float, radius: int, label: str,
                           cached_only: bool = False, force: bool = False) -> list[dict] | None:
    """One small sphere at any radius, cached whole. For the colonisation claim
    check; the sweep itself is built from slices (below)."""
    path = _cache_path(label, radius)
    cached = diskcache.read_migrating(path, _legacy_cache_path(label, radius),
                                      verify=lambda v: _sphere_contains(v, coords=(x, y, z)))
    if cached is not None and not force:
        return cached.value          # served at ANY age; only `force` refetches
    if cached_only or not CFG.provider_enabled("edsm"):
        return None  # live refresh / disabled provider must not hit the network
    try:
        rows = _edsm_sphere({"x": x, "y": y, "z": z}, 0, radius)
    except NETWORK_ERRORS as e:
        raise SphereFetchError(f"EDSM didn't answer ({_describe(e)}).", done=0, total=1) from e
    diskcache.write(path, rows)
    return rows


def _spansh_cache_path(label: str, radius: int) -> Path:
    return CACHE_DIR / f"spansh_fresh__{_safe_cache_key(label)}__{radius}.json"


# Bumped whenever features_from_spansh_bodies changes what it derives. The
# cache stores only the *digest* (a feature list), not the bodies, so a stale
# entry can't be recomputed offline — but it can be pruned back to the tags
# the old code got right. See _migrate_features.
FEATURE_SCHEMA_VERSION = 2
# Tags v1 could get wrong. v1 added "bio" for ANY landmark — a fumarole, a
# surface station, a tourist beacon — so its bio flag is noise, not evidence.
# Everything else v1 derived (elw/water/ammonia/terraform/star types) came from
# body subtypes and is still correct, so only bio is dropped.
_V1_UNTRUSTED_FEATURES = {"bio"}


def _migrate_features(value: dict) -> dict:
    """Strip feature tags an older schema derived unreliably.

    Dropping a tag means a system that really does have biology shows no BIO
    chip until the user hits "Refresh from network" — the honest failure
    direction. Showing it would send them flying to a fumarole.
    """
    if value.get("feat_v", 1) >= FEATURE_SCHEMA_VERSION:
        return value
    systems = value.get("systems") or {}
    for facts in systems.values():
        if isinstance(facts, dict) and facts.get("features"):
            facts["features"] = [f for f in facts["features"]
                                 if f not in _V1_UNTRUSTED_FEATURES]
    return {**value, "systems": systems, "feat_v": FEATURE_SCHEMA_VERSION,
            "features_stale": True}


def _fetch_spansh_range(coords: dict, lo: int, hi: int) -> dict:
    """``{"systems": {id64: facts}, "state": str, ...}`` for lo..hi ly out.
    Each system's facts are ``{"updated_at", "honk", "recorded", "features"}``:
      * ``updated_at`` — last EDDN submission (last visit + upload).
      * ``honk``     — bodies the FSS honk reports the system has (total).
      * ``recorded`` — bodies actually catalogued on Spansh.
    When ``honk > recorded`` the system has bodies with *no data* — discovered
    but never scanned/uploaded, i.e. prime first-tag territory.

    ``state`` is ``complete`` or ``partial`` (stopped early: a failure or the
    page cap). ``failed`` marks the failure case, which the next Build retries;
    asking again can't get past the page cap. Never raises: Spansh is an extra
    and the sweep still renders without it.
    """
    out: dict[str, dict] = {}
    page = 0
    state, failed = "complete", False
    while page < SPANSH_MAX_PAGES:
        body = json.dumps({
            "filters": {"distance": {"min": str(max(0, lo - 1)), "max": str(hi)}},
            "sort": [{"distance": {"direction": "asc"}}],
            "size": SPANSH_PAGE_SIZE,
            "page": page,
            "reference_coords": {k: coords[k] for k in ("x", "y", "z")},
        }).encode("utf-8")
        try:
            payload = net_gateway.fetch_json(
                "spansh", SPANSH_SEARCH_URL, method="POST", data=body,
                headers={"Content-Type": "application/json"}, timeout=SPANSH_TIMEOUT,
            )
        except Exception:
            state, failed = "partial", True
            break  # keep whatever we have; sweep degrades gracefully
        if not isinstance(payload, dict):
            state, failed = "partial", True
            break  # unexpected shape (API change / error body) — degrade, don't crash
        results = payload.get("results") or []
        for s in results:
            sid = s.get("id64")
            if sid is None:
                continue
            out[str(sid)] = {
                "updated_at": s.get("updated_at"),
                "honk": s.get("body_count"),  # None if no honk on record
                "recorded": len(s.get("bodies") or []),
                # Notable-body tags from the bodies already in this response —
                # no extra network cost. Lets unvisited systems show ELW/water/
                # ammonia/terraform/notable-star badges in the sweep.
                "features": sorted(features_from_spansh_bodies(s.get("bodies"))),
            }
        count = payload.get("count") or 0
        if not results or (page + 1) * SPANSH_PAGE_SIZE >= count:
            break
        page += 1
    else:
        state = "partial"  # hit SPANSH_MAX_PAGES without reaching the reported count
    return {"systems": out, "state": state, "failed": failed,
            "feat_v": FEATURE_SCHEMA_VERSION}


# --- the additive sweep: saved slices -------------------------------------
# Every slice is kept for good and served at any age, like every other cache
# here. A sweep of any radius is just the slices inside it, put together.

def slices_within(radius: int) -> list[tuple[int, int]]:
    return [(lo, hi) for lo, hi in SLICES if hi <= radius]


def _slice_path(center: str, lo: int, hi: int) -> Path:
    return CACHE_DIR / f"sphere_slice__{_safe_cache_key(center.casefold())}__{lo}-{hi}.json"


def _spansh_slice_path(center: str, lo: int, hi: int) -> Path:
    return CACHE_DIR / f"spansh_fresh_slice__{_safe_cache_key(center.casefold())}__{lo}-{hi}.json"


def _read_slice(center: str, lo: int, hi: int):
    """The saved EDSM slice, ``{"center": {name, coords}, "rows": [...]}``."""
    doc = diskcache.read(_slice_path(center, lo, hi))
    v = doc.value if doc else None
    return doc if isinstance(v, dict) and v.get("center") and isinstance(v.get("rows"), list) else None


def _read_spansh_slice(center: str, lo: int, hi: int):
    doc = diskcache.read(_spansh_slice_path(center, lo, hi))
    return doc if doc and isinstance(doc.value, dict) and "systems" in doc.value else None


def _slice_saved(center: str, lo: int, hi: int) -> bool:
    """Whether a Build can skip this slice. A provider that is switched off is
    not waited for; a Spansh answer that broke off is worth another try."""
    if CFG.provider_enabled("edsm") and _read_slice(center, lo, hi) is None:
        return False
    if CFG.provider_enabled("spansh"):
        sp = _read_spansh_slice(center, lo, hi)
        return sp is not None and not sp.value.get("failed")
    return True


def _find_center(center: str, rows: list, local: dict | None) -> dict | None:
    """The centre's proper name and position: EDSM's row for it, else your
    journal's (EDSM may never have heard of it)."""
    for s in rows:
        if (s.get("name") or "").casefold() == center.casefold() and s.get("coords"):
            return {"name": s["name"], "coords": s["coords"]}
    if local and local.get("star_pos"):
        x, y, z = local["star_pos"]
        return {"name": local.get("name") or center, "coords": {"x": x, "y": y, "z": z}}
    return None


def _row_dist(row: dict, c: dict) -> float | None:
    if row.get("distance") is not None:
        return row["distance"]
    p = row.get("coords")
    return math.dist((p["x"], p["y"], p["z"]), (c["x"], c["y"], c["z"])) if p else None


def _carry_over(center: str, local: dict | None) -> None:
    """Cut spheres saved before slices existed (one file per radius) into the
    slices they cover, keeping their age. Offline, and once per slice: the
    slice file then exists and the old file isn't opened again."""
    missing = [s for s in SLICES if not _slice_path(center, *s).exists()]
    if not missing:
        return
    old = []
    for name in dict.fromkeys(n for n in (center, (local or {}).get("name"), center.casefold()) if n):
        for radius in (10, 25, 50, 100):
            if radius < missing[0][1]:
                continue                       # covers nothing still needed
            doc = diskcache.read_migrating(
                _cache_path(name, radius), _legacy_cache_path(name, radius),
                verify=lambda v, name=name: _sphere_contains(v, name=name))
            if doc is None or not isinstance(doc.value, list) or not doc.value:
                continue
            found = _find_center(center, doc.value, local)
            if found:
                old.append((doc, radius, found, diskcache.read(_spansh_cache_path(name, radius))))
    old.sort(key=lambda o: -o[0].fetched_at)
    for lo, hi in missing:
        pick = next((o for o in old if o[1] >= hi), None)
        if pick is None:
            continue
        doc, _, found, sp = pick
        dists = [(r, _row_dist(r, found["coords"])) for r in doc.value]
        rows = [r for r, d in dists if d is not None and lo - 1 <= d <= hi]
        diskcache.write(_slice_path(center, lo, hi), {"center": found, "rows": rows},
                        fetched_at=doc.fetched_at)
        if sp is None or _read_spansh_slice(center, lo, hi) is not None:
            continue
        v = sp.value if isinstance(sp.value, dict) else {}
        if "systems" not in v:                 # shape from before the state field
            v = {"systems": v, "state": "complete"}
        state = v.get("state") or ("partial" if v.get("partial") else "complete")
        # The old index has no distances. Drop only what EDSM places in another
        # slice; what EDSM doesn't know goes in every one, so nothing Spansh has
        # is ever reported as missing.
        elsewhere = {str(r.get("id64")) for r, _ in dists} - {str(r.get("id64")) for r in rows}
        diskcache.write(_spansh_slice_path(center, lo, hi), {
            "systems": {k: f for k, f in v["systems"].items() if k not in elsewhere},
            "state": state, "feat_v": v.get("feat_v", 1)}, fetched_at=sp.fetched_at)


# What each slice file holds, kept in memory until the file changes: reading
# them all back means parsing tens of MB. {path: ((mtime, size), info)}
_slice_info: dict[str, tuple] = {}
_old_spheres_seen: set[tuple] = set()


def _saved_sweeps(local_systems: dict) -> dict[str, dict]:
    """Every centre with saved slices: ``{key: {"name", "coords", "slices"}}``.
    ``slices`` maps (lo, hi) to its age and contents summary. Offline."""
    # Sweeps saved one file per radius, not opened since: cut them up first.
    by_key = None
    for path in CACHE_DIR.glob("sphere__*.json"):
        _, key, radius = path.stem.rsplit("__", 2) if path.stem.count("__") >= 2 else (0, 0, "")
        if radius not in ("10", "25", "50", "100"):      # 15 = colonisation claim check
            continue
        try:
            mark = (str(path), path.stat().st_mtime_ns)
        except OSError:
            continue
        if mark in _old_spheres_seen:
            continue
        _old_spheres_seen.add(mark)
        doc = diskcache.read(path)
        rows = doc.value if doc and isinstance(doc.value, list) else []
        name = next((r.get("name") for r in rows if r.get("distance") == 0 and r.get("name")), None)
        if name is None:                 # EDSM didn't know it; your journal may
            if by_key is None:
                by_key = {_safe_cache_key(n): n for n in local_systems}
            name = by_key.get(key)
        if name:
            _carry_over(name, _lookup_local(name, local_systems))

    out: dict[str, dict] = {}
    for path in CACHE_DIR.glob("sphere_slice__*.json"):
        try:
            st = path.stat()
            lo, hi = map(int, path.stem.rsplit("__", 1)[1].split("-"))
        except (OSError, ValueError):
            continue
        if (lo, hi) not in SLICES:
            continue
        mark = (st.st_mtime_ns, st.st_size)
        held = _slice_info.get(str(path))
        if held is None or held[0] != mark:
            doc = diskcache.read(path)
            v = doc.value if doc else None
            if not (isinstance(v, dict) and v.get("center") and isinstance(v.get("rows"), list)):
                continue
            c = v["center"]["coords"]
            info = {
                "center": v["center"], "fetched_at": doc.fetched_at,
                # The first ly is the overlap with the slice inside it.
                "systems": sum(1 for row in v["rows"]
                               if (d := _row_dist(row, c)) is not None and (d > lo or lo == 0)),
                "names": {row["name"].casefold(): {"name": row["name"], "coords": row["coords"]}
                          for row in v["rows"] if row.get("name") and row.get("coords")},
            }
            held = _slice_info[str(path)] = (mark, info)
        info = held[1]
        # The key a lookup by this centre's name would use: the file's own.
        key = path.stem.split("__", 1)[1].rsplit("__", 1)[0]
        sweep_ = out.setdefault(key, {**info["center"], "slices": {}})
        sweep_["slices"][(lo, hi)] = info
    return out


def _locate(center: str, local: dict | None, saved: dict) -> dict | None:
    """A centre's proper name and position from what is on disk: its own sweep,
    a row in anyone else's, or your journal. None = we'd have to ask EDSM."""
    first = _read_slice(center, *SLICES[0])
    if first:
        return first.value["center"]
    for sw in saved.values():
        for info in sw["slices"].values():
            hit = info["names"].get(center.casefold())
            if hit:
                return hit
    return _find_center(center, [], local)


def _nearby_source(place: dict, lo: int, hi: int, saved: dict) -> tuple[dict, list] | None:
    """A saved sweep that wholly contains the ring lo..hi around ``place``, and
    which of its slices hold it. Newest data first.

    The far side of the ring is ``apart + hi`` from the other centre, so every
    slice from its near side out to there has to be saved. Anything less would
    leave a gap that looks like empty space.
    """
    p, best = place["coords"], None
    inner = max(0, lo - 1)                   # slices overlap by 1 ly
    for sw in saved.values():
        q = sw["coords"]
        apart = math.dist((p["x"], p["y"], p["z"]), (q["x"], q["y"], q["z"]))
        near, far = max(0.0, inner - apart, apart - hi), apart + hi
        if far > EDSM_SPHERE_MAX:
            continue
        need = [s for s in SLICES if s[1] >= near and s[0] < far]
        if not all(s in sw["slices"] for s in need):
            continue
        at = min(sw["slices"][s]["fetched_at"] for s in need)
        if best is None or at > best[0]:
            best = (at, sw, need)
    return (best[1], best[2]) if best else None


def _borrow(center: str, lo: int, hi: int, local: dict | None, local_systems: dict) -> bool:
    """Fill one slice from a nearby saved sweep. Offline. The copy keeps the
    age of the oldest data in it, so it never passes for fresh."""
    saved = _saved_sweeps(local_systems)
    place = _locate(center, local, saved)
    src = _nearby_source(place, lo, hi, saved) if place else None
    if src is None:
        return False
    sw, need = src
    docs = [_read_slice(sw["name"], *s) for s in need]
    if not all(docs):
        return False
    c, rows, placed = place["coords"], [], set()
    here = set()
    for row in _rows_by_id(docs):
        placed.add(str(row.get("id64")))
        if not row.get("coords"):
            continue
        d = round(_row_dist({"coords": row["coords"]}, c), 2)
        if max(0, lo - 1) <= d <= hi:
            rows.append({**row, "distance": d})
            here.add(str(row.get("id64")))
    diskcache.write(_slice_path(center, lo, hi), {"center": place, "rows": rows},
                    fetched_at=min(d.fetched_at for d in docs))
    # Spansh only if it answered in full there; otherwise it is asked afresh.
    sp = [_read_spansh_slice(sw["name"], *s) for s in need]
    if all(d and d.value.get("state") == "complete" for d in sp):
        # As in _carry_over: an id EDSM can't place is kept, never dropped.
        diskcache.write(_spansh_slice_path(center, lo, hi), {
            "systems": {k: f for d in sp for k, f in d.value["systems"].items()
                        if k in here or k not in placed},
            "state": "complete", "feat_v": min(d.value.get("feat_v", 1) for d in sp),
        }, fetched_at=min(d.fetched_at for d in sp))
    return True


def list_saved(local_systems: dict, here: dict | None) -> list[dict]:
    """Every saved sweep, for the Saved sweeps list. Never fetches."""
    out = []
    for sw in _saved_sweeps(local_systems).values():
        reach = 0
        for lo, hi in SLICES:
            if (lo, hi) not in sw["slices"]:
                break
            reach = hi
        radius = max((t for t in SWEEP_TIERS if t <= reach), default=None)
        if radius is None:
            continue
        inside = [sw["slices"][s] for s in slices_within(radius)]
        oldest = min(i["fetched_at"] for i in inside)
        c = sw["coords"]
        out.append({
            "name": sw["name"], "radius": radius,
            "systems": sum(i["systems"] for i in inside),
            "age_days": round(max(0.0, time.time() - oldest) / 86400, 1),
            "distance": round(math.dist((c["x"], c["y"], c["z"]), (here["x"], here["y"], here["z"])), 1)
            if here else None,
        })
    return sorted(out, key=lambda s: (s["distance"] or 0, s["name"]))


def fetch_slice(center: str, lo: int, hi: int, local: dict | None = None,
                force: bool = False, local_systems: dict | None = None) -> None:
    """Fetch and save one slice, from whichever providers it is missing. A
    nearby saved sweep that already holds it is copied instead.
    ``force`` refetches both. Network: only ever on an explicit Build/Refresh."""
    if (lo, hi) not in SLICES:
        raise ValueError(f"no such sweep slice: {lo}-{hi}")
    saved = _read_slice(center, lo, hi)
    if saved is None and not force and _borrow(center, lo, hi, local, local_systems or {}):
        saved = _read_slice(center, lo, hi)
    first = _read_slice(center, *SLICES[0])
    found = first.value["center"] if first else None
    if CFG.provider_enabled("edsm") and (force or saved is None):
        n = SLICES.index((lo, hi))
        try:
            if lo == 0:
                rows = _edsm_sphere({"systemName": center}, lo, hi)
                by_name = _find_center(center, rows, None)
                found = by_name or _find_center(center, [], local)
                if found and not by_name:       # EDSM doesn't know it, your journal does
                    rows = _edsm_sphere(found["coords"], lo, hi)
            else:
                found = found or _find_center(center, [], local)
                rows = _edsm_sphere(found["coords"], lo, hi) if found else []
        except NETWORK_ERRORS as e:
            raise SphereFetchError(
                f"EDSM didn't answer for systems {lo}–{hi} ly out ({_describe(e)}). "
                + ("Everything closer in is saved. Build again to pick up from here."
                   if n else "Try building again."), done=n, total=len(SLICES)) from e
        if found:
            diskcache.write(_slice_path(center, lo, hi), {"center": found, "rows": rows})
    found = found or _find_center(center, [], local)
    if not found:
        raise LookupError(f"center system '{center}' not found in EDSM or local journals")
    if CFG.provider_enabled("spansh"):
        old = _read_spansh_slice(center, lo, hi)
        good = old is not None and not old.value.get("failed")
        if force or not good:
            fresh = _fetch_spansh_range(found["coords"], lo, hi)
            if not (fresh["failed"] and good):  # a failed refresh never replaces a good answer
                diskcache.write(_spansh_slice_path(center, lo, hi), fresh)


def _rows_by_id(docs: list) -> list[dict]:
    """Slices overlap by 1 ly; each system once."""
    merged: dict = {}
    for doc in docs:
        for row in doc.value["rows"]:
            merged.setdefault(row.get("id64") or row.get("id") or row.get("name"), row)
    return list(merged.values())


def read_spansh_index(center: str, slices: list) -> dict:
    """The saved Spansh facts for ``slices``, merged. Never fetches.

    ``state``: ``complete`` / ``partial`` (some slice stopped early) /
    ``unchecked`` (some slice was never asked for) / ``unavailable`` (same, with
    Spansh switched off in config). An empty ``systems`` must never be read as
    "Spansh confirms nothing here" unless the state is ``complete``.
    """
    systems: dict = {}
    states, stale = set(), False
    for lo, hi in slices:
        doc = _read_spansh_slice(center, lo, hi)
        if doc is None:
            states.add("unchecked" if CFG.provider_enabled("spansh") else "unavailable")
            continue
        value = _migrate_features(doc.value)
        states.add(value.get("state") or "complete")
        stale = stale or bool(value.get("features_stale"))
        systems.update(value["systems"])
    state = next((x for x in ("unavailable", "unchecked", "partial") if x in states), "complete")
    return {"systems": systems, "state": state, "features_stale": stale}


def _saved_slices(center: str, radius: int) -> tuple[list, int]:
    """Saved EDSM slices from the centre outwards, stopping at the first hole,
    and how far out they reach."""
    docs, reach = [], 0
    for lo, hi in slices_within(radius):
        doc = _read_slice(center, lo, hi)
        if doc is None and CFG.provider_enabled("edsm"):
            break
        if doc is not None:
            docs.append(doc)
        reach = hi
    return docs, reach


def _tier_ages(center: str, radius: int) -> list[dict]:
    """Age of each tier's own ring: its oldest slice."""
    out, inner = [], 0
    for tier in SWEEP_TIERS:
        if tier > radius:
            break
        docs = [d for lo, hi in SLICES if inner <= lo and hi <= tier
                for d in (_read_slice(center, lo, hi),) if d]
        if docs:
            out.append({"inner": inner, "outer": tier,
                        **min(docs, key=lambda d: d.fetched_at).as_meta()})
        inner = tier
    return out


def saved_tiers(center: str, local_systems: dict) -> dict:
    """What is already saved around ``center``, and a rough size for what isn't.
    Never fetches. Drives the radius buttons and the order a Build works in."""
    local = _lookup_local(center, local_systems)
    _carry_over(center, local)
    docs, reach = _saved_slices(center, EDSM_SPHERE_MAX)
    dists = []
    if docs:
        c = docs[0].value["center"]["coords"]
        dists = [d for d in (_row_dist(r, c) for r in _rows_by_id(docs)) if d is not None]
    slices = [{"lo": lo, "hi": hi, "saved": _slice_saved(center, lo, hi)} for lo, hi in SLICES]
    # Rings a nearby sweep already holds. Only named here: looking at a centre
    # saves nothing, a Build copies them.
    index = _saved_sweeps(local_systems)
    place = _locate(center, local, index)
    for s in slices:
        src = None if s["saved"] or not place or _read_slice(center, s["lo"], s["hi"]) \
            else _nearby_source(place, s["lo"], s["hi"], index)
        s["nearby"] = src[0]["name"] if src else None
    tiers = []
    for tier in SWEEP_TIERS:
        known = tier <= reach
        # Same density further out. Only from 20 ly up: a 10 ly sphere holds a
        # handful of systems, and scaling that up a thousandfold means nothing.
        guess = round(len(dists) * (tier / reach) ** 3) if dists and reach >= 20 else None
        tiers.append({
            "radius": tier,
            "saved": all(s["saved"] for s in slices if s["hi"] <= tier),
            # Nothing to download: saved, or copyable from a nearby sweep.
            "on_disk": all(s["saved"] or s["nearby"] for s in slices if s["hi"] <= tier),
            "systems": sum(1 for d in dists if d <= tier) if known else None,
            "estimate": None if known else guess,
        })
    for age in _tier_ages(center, EDSM_SPHERE_MAX):
        next(t for t in tiers if t["radius"] == age["outer"])["age_days"] = age["age_days"]
    return {"center": center, "slices": slices, "tiers": tiers}


def _days_since(iso: str | None) -> int | None:
    """Whole days between now (UTC) and a Spansh ``updated_at`` string.

    Spansh emits e.g. ``'2025-10-14 08:53:38+00'`` — normalise the space and the
    truncated ``+00`` offset so ``datetime.fromisoformat`` accepts it.
    """
    if not iso:
        return None
    s = iso.strip().replace(" ", "T", 1)
    if s.endswith("+00"):
        s = s[:-3] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0, (datetime.now(timezone.utc) - dt).days)


def _dist_from_sol(coords: dict | None) -> float | None:
    if not coords:
        return None
    return math.sqrt(coords.get("x", 0) ** 2 + coords.get("y", 0) ** 2 + coords.get("z", 0) ** 2)


def _status(rec: dict | None) -> str:
    """Map a local record to: unvisited / visited / honked / partial_fss / fully_fss.

    'visited' = present in the recovered VisitedStarsCache but with no journal
    scan detail — you've been here, but we don't know how thoroughly."""
    if not rec or rec.get("visits", 0) == 0:
        # Resolved-but-never-visited stub: still show as complete since the user
        # asserted they cleared it on a prior commander.
        if rec and rec.get("manually_resolved") and (rec.get("resolution") or {}).get("fully_fss", True):
            return "fully_fss"
        # Visited per the recovered cache, but no journal coverage.
        if rec and rec.get("in_visited_cache"):
            return "visited"
        return "unvisited"
    if rec.get("fully_fss"):
        return "fully_fss"
    if rec.get("manually_resolved") and (rec.get("resolution") or {}).get("fully_fss", True):
        return "fully_fss"
    # The honk's own Progress is the GAME's per-commander record of your FSS
    # completion, and it survives across sessions. On a revisit it reports 1.0
    # while emitting no Scan events at all (the game won't re-journal work you've
    # already done), and FSSAllBodiesFound can't fire because nothing new is
    # found — so without this, a system you fully surveyed years ago reads back
    # as 'partial' forever. Progress is the truth; Scan events are just evidence.
    # `or 0`, not a get() default: the key can be present and None, and the
    # default only fires when it is absent. Matches parser.py:860 and the
    # sibling check in _community_first below.
    if (rec.get("honk_progress") or 0) >= 1.0:
        return "fully_fss"
    if rec.get("honked"):
        scanned = len(rec.get("scanned_bodies", []))
        return "partial_fss" if scanned > 0 else "honked"
    # Visited but never honked — treat as honked for status-badge purposes.
    return "honked"


def _scan_progress(rec: dict | None) -> tuple[int, int]:
    """Your FSS progress in *planets and moons* — the only bodies you actually work.

    Counted this way on purpose:

    * The honk's ``BodyCount`` is **stars + planets** and excludes rings/belts
      (verified: a system reporting BodyCount=27 holds exactly 5 stars + 22
      planets, while its journal record carries 33 entries once rings are added).
    * **Stars are never a player action.** The honk reveals every star in the
      system instantly and proximity auto-scans them (`ScanType=AutoScan`), so a
      star can never be an outstanding job. Counting them only manufactures a
      phantom gap: a star auto-scanned on a visit older than these journals
      leaves no Scan record, and the game will never re-emit one — so the row
      would nag forever about work that cannot be done.

    Every system has at least one star, so the star allowance is
    ``max(len(star_types), 1)`` — which recovers the right denominator even when
    the arrival star's own scan predates our journals.
    """
    if not rec:
        return 0, 0
    planets = sum(
        1 for b in (rec.get("bodies") or {}).values() if b.get("planet_class")
    )
    body_count = rec.get("body_count") or 0
    if not body_count:
        # Never honked here, so there is no known total — report 0 and let the
        # caller show a bare count rather than invent a denominator.
        return planets, 0
    stars = max(len(rec.get("star_types") or []), 1)
    # Never claim fewer scannable bodies than you've actually scanned: the star
    # allowance is an estimate, and the honk's BodyCount can lag a body you
    # resolved after it.
    return planets, max(body_count - stars, planets)


def _mapping_progress(rec: dict | None) -> tuple[int, int]:
    """DSS mapping progress: (mapped planets, planets you've scanned here).

    Only planets are DSS-mappable — stars never are — so a system's mapping is
    measured against the planets in your own scan record, not the honk's body
    count (which includes stars and bodies nobody has resolved)."""
    if not rec:
        return 0, 0
    planets = [b for b in (rec.get("bodies") or {}).values() if b.get("planet_class")]
    return sum(1 for b in planets if b.get("mapped")), len(planets)


def is_fully_mapped(status: str, mapped_n: int, planets_n: int,
                    manual_mapped: bool = False) -> bool:
    """Every mappable planet mapped, with nothing left uncovered.

    ``planets_n == 0`` (a system of nothing but stars) is genuine completion,
    not "0 done" — stars can't be probed at all (DSS fired at a star just
    destroys the probe), so a fully-FSS'd star-only system has no outstanding
    work whatsoever and should read as 100%, the same as any other cleared
    system. A prior version of this check required ``planets_n > 0``, which
    left every star-only system stuck one tier below complete forever.
    """
    return manual_mapped or (status == "fully_fss" and mapped_n == planets_n)


def _lookup_local(center: str, local_systems: dict) -> dict | None:
    if center in local_systems:
        return local_systems[center]
    for k, v in local_systems.items():
        if k.lower() == center.lower():
            return v
    return None


def _primary_star_from_journal(rec: dict | None) -> str | None:
    """Arrival star class from your own scans — the body at 0 ls / body id 0."""
    for b in ((rec or {}).get("bodies") or {}).values():
        if b.get("star_type") and (b.get("distance_ls") == 0 or b.get("id") == 0):
            return b["star_type"]
    return None


def _cached_arrival_discoverer(name: str) -> str | None:
    """Who EDSM credits as the arrival star's discoverer — CACHE ONLY.

    Reads the same ``bodies__<key>.json`` file app.py's system-modal EDSM
    panel already writes (same ``CACHE_DIR``, same ``safe_key``), so this
    costs nothing extra: no network call happens here, ever — a sweep of a
    few hundred systems must not turn into a few hundred live EDSM lookups.
    The tradeoff is honest: a system whose modal you've never opened (and
    that a prior 'Uncharted gaps' pass never populated) simply has no
    discoverer on file yet, and this returns None — the row falls back to
    the plain "known" chip until you look it up.

    The arrival star is the body EDSM reports at ``distanceToArrival == 0``
    — the same convention ``_primary_star_from_journal`` uses for your own
    journal data, kept consistent here for the community-side lookup.
    """
    path = CACHE_DIR / f"bodies__{_safe_cache_key(name)}.json"
    legacy_path = CACHE_DIR / f"bodies__{_legacy_cache_key(name)}.json"
    # A cached `None` is a real assertion ("EDSM had nothing for this exact
    # name"), not a neutral non-claim — rejected same as a mismatched dict,
    # so a legacy-key collision can never promote a different name from
    # unchecked to confirmed-absent.
    doc = diskcache.read_migrating(
        path, legacy_path,
        verify=lambda v: isinstance(v, dict) and (v.get("name") or "").casefold() == name.casefold())
    if doc is None:
        return None
    bodies = (doc.value or {}).get("bodies") or []
    for b in bodies:
        if b.get("distanceToArrival") == 0:
            return (b.get("discovery") or {}).get("commander")
    return None


def _community_first(name: str, commander: str | None) -> str | None:
    """'you', a commander name, or None (no discoverer on file yet).

    Distinct from ``first_discovery`` below: that one is YOUR journal's own
    WasDiscovered flag on arrival — always correct the moment you jump in,
    whoever else does or doesn't have a record of the place. This is what
    the *community* database credits, which may be you, may be someone else,
    or may simply not be cached here yet.
    """
    who = _cached_arrival_discoverer(name)
    if not who:
        return None
    if commander and who.strip().lower() == commander.strip().lower():
        return "you"
    return who


def _enrich(name: str, coords: dict | None, dist: float, local: dict | None,
            sp: dict, sys_entry: dict, commander: str | None = None) -> dict:
    """Build one sweep row from an EDSM entry + Spansh facts + your journal.

    Split out of the main loop so an *uncharted* system you have since flown to
    can be rendered by exactly the same code path: it has no EDSM entry and no
    Spansh record, but everything the row shows about YOUR progress comes from
    the journal half, and that half must not behave differently just because
    the community has no record of the place.
    """
    status = _status(local)

    if local:
        scored = score_system(local)
    else:
        synth = {
            "name": name,
            "dist_from_sol": _dist_from_sol(coords),
            # Carry coords so galaxy-wide anchor proximity still scores for
            # unvisited EDSM-known systems (Pleiades, Witch Head, the core, …).
            "star_pos": [coords["x"], coords["y"], coords["z"]] if coords else None,
            "neutron_count": 0, "black_hole_count": 0,
            "earthlike_count": 0, "ammonia_count": 0,
            "codex": [], "unresolved_uss": 0,
            "barycentres": [],
            "honked": False, "fully_fss": False,
        }
        scored = score_system(synth)

    primary_star = sys_entry.get("primaryStar") or {}
    info = sys_entry.get("information") or {}

    updated_at = sp.get("updated_at")
    # Honk total: prefer Spansh, fall back to EDSM's own bodyCount.
    honk = sp.get("honk")
    if honk is None:
        honk = sys_entry.get("bodyCount")
    recorded = sp.get("recorded")
    # Bodies the honk says exist but nobody has scanned/uploaded yet.
    no_data = None
    if honk is not None and recorded is not None:
        no_data = max(0, honk - recorded)

    # Notable-body tags: your own journal scans (authoritative) unioned with
    # what Spansh holds — covers both visited and never-touched systems.
    features = ordered(features_from_journal(local) | set(sp.get("features") or []))

    mapped_n, planets_n = _mapping_progress(local)
    scanned_n, scannable_n = _scan_progress(local)
    manual_mapped = bool(
        local and local.get("manually_resolved")
        and (local.get("resolution") or {}).get("fully_mapped")
    )
    fully_mapped = is_fully_mapped(status, mapped_n, planets_n, manual_mapped)

    # Notable rarities + Raxxla anomaly, kept SEPARATE from the breadcrumb
    # score above (which is the candidate-ranking blend). Only for systems
    # you've visited — a Spansh-only entry has no body detail to scan.
    notable_score = anomaly_score = 0
    notable_finds: list = []
    anomaly_flags: list = []
    if local and system_channels is not None:
        try:
            _rep = system_channels.scan(name, local)
            notable_score, notable_finds = _rep.notable_score, _rep.notable_findings
            anomaly_score, anomaly_flags = _rep.anomaly_score, _rep.anomaly_flags
        except Exception:
            pass

    return {
        "name": name,
        "dist_from_center": round(dist, 3),
        "dist_from_sol": _dist_from_sol(coords),
        "coords": coords,
        "status": status,
        "score": scored["score"],
        "hits": scored["hits"],
        "anchor": scored.get("anchor"),
        "notable_score": notable_score,
        "notable_finds": notable_finds,
        "anomaly_score": anomaly_score,
        "anomaly_flags": anomaly_flags,
        "codex_count": len(local.get("codex", [])) if local else 0,
        "edsm_id": sys_entry.get("id"),
        "community_first": _community_first(name, commander),
        "in_journals": bool(local and local.get("in_journals")),
        "first_discovery": bool(local and local.get("first_discovery")),
        "first_disc_bodies": local.get("first_disc_bodies", 0) if local else 0,
        "bio_total": local.get("bio_total", 0) if local else 0,
        "bio_analysed": local.get("bio_analysed", 0) if local else 0,
        "features": features,
        "primary_star": primary_star.get("type") or _primary_star_from_journal(local),
        "scoopable": primary_star.get("isScoopable"),
        "permit": sys_entry.get("requirePermit", False),
        "population": info.get("population") or 0,
        "updated_at": updated_at,
        "days_since_update": _days_since(updated_at),
        "bodies_honk": honk,
        "bodies_recorded": recorded,
        "bodies_no_data": no_data,
        "bodies_mapped": mapped_n,
        "bodies_mappable": planets_n,
        # YOUR OWN scan progress — distinct from bodies_recorded, which is
        # what the *community* has uploaded to Spansh. This is the number the
        # game (and EDDiscovery) calls "you scanned N of M bodies", and it's
        # the one that moves live as you fly.
        # Planets/moons you've scanned, of the planets/moons here (stars
        # excluded from both sides — see _scan_progress).
        "your_bodies": scanned_n,
        "scannable_bodies": scannable_n,
        # Survey work these journals can't see. All three must hold:
        #   honk_progress == 1.0  the game already had you down as having
        #                         surveyed every body when you honked,
        #   not fully_fss         no FSSAllBodiesFound of ours explains that
        #                         (i.e. you didn't finish it on our watch),
        #   fewer planets recorded than the system holds.
        # The game will not re-emit the missing scans — a revisit reports
        # Progress=1.0 and zero Scan events — so it's unrecoverable locally.
        "pre_log_survey": bool(
            local
            and (local.get("honk_progress") or 0) >= 1.0
            and not local.get("fully_fss")
            and scanned_n < scannable_n
        ),
        # Top of the effort ladder: every body resolved AND every planet
        # surface-mapped. Manual overrides assert it outright.
        "fully_mapped": fully_mapped,
        # Does your journal actually HOLD scan data your uploader can sync, or
        # only a bare "you were here"? `status != unvisited` is not enough —
        # "visited" is explicitly no-scan-data (VisitedStarsCache only), and
        # even "honked" can be evidence-free: a system you'd already
        # pre-log-surveyed re-honks at Progress=1.0 with zero Scan events, so
        # there's nothing for the uploader to find. Require an actual body
        # record, same test the system-modal chip uses.
        "captured": bool(local and local.get("honked") and local.get("bodies")),
    }


def build_sweep(center: str, radius: int, local_systems: dict,
                cached_only: bool = False,
                force: bool = False, known_addrs: set | None = None,
                commander: str | None = None,
                plotted: list | None = None) -> dict:
    """Build a shell sweep around ``center``.

    When ``cached_only`` is set (live refresh while flying), the EDSM/Spansh
    sphere is read only from the on-disk cache — never fetched. This lets the
    journal watcher re-cross-reference your scanning progress against an
    already-built sweep on every jump without making a single network call.
    A cache miss raises ``LookupError`` so the caller can skip silently. If only
    part of the radius is saved, the sweep covers the whole shells it reaches:
    ``radius`` says how far that is, ``requested_radius`` what was asked for.

    A cached sphere is served at **any age** — staleness never triggers a fetch.
    The returned ``cache`` block reports how old the data is so the UI can offer
    a refresh; ``force`` (an explicit user action) is the only way to refetch.
    """
    if radius not in SWEEP_TIERS:
        raise ValueError(f"radius must be one of {', '.join(map(str, SWEEP_TIERS))}, got {radius}")
    requested = radius
    shell_width = SHELL_WIDTH

    local = _lookup_local(center, local_systems)
    _carry_over(center, local)
    if not cached_only:
        for lo, hi in slices_within(radius):
            fetch_slice(center, lo, hi, local, force=force, local_systems=local_systems)
    docs, reach = _saved_slices(center, radius)
    # Whole shells only: 70-75 ly on its own would show as a half-empty shell.
    radius = reach // SHELL_WIDTH * SHELL_WIDTH
    if not radius:
        raise LookupError(f"no cached sweep for '{center}' — build it first")
    raw = _rows_by_id(docs)
    found = docs[0].value["center"] if docs else _find_center(center, [], local)
    if not found:
        raise LookupError(f"center system '{center}' not found in EDSM or local journals")
    resolved_name, center_coords = found["name"], found["coords"]

    # Spansh per-system facts (freshness + body coverage), joined on id64 below.
    spansh_result = read_spansh_index(center, slices_within(reach))
    spansh_index = spansh_result["systems"]
    spansh_state = spansh_result["state"]
    ages = _tier_ages(center, radius)

    lower_index = {k.lower(): v for k, v in local_systems.items()}

    enriched = []
    for sys_entry in raw or []:
        name = sys_entry.get("name")
        if not name:
            continue
        dist = sys_entry.get("distance")
        coords = sys_entry.get("coords")
        if dist is None and coords:
            dist = math.sqrt(
                (coords["x"] - center_coords["x"]) ** 2
                + (coords["y"] - center_coords["y"]) ** 2
                + (coords["z"] - center_coords["z"]) ** 2
            )
        if dist is None or dist > radius + 1e-6:
            continue

        sys_id64 = sys_entry.get("id64")
        sp = spansh_index.get(str(sys_id64)) if sys_id64 is not None else None
        enriched.append(_enrich(
            name, coords, dist, lower_index.get(name.lower()), sp or {}, sys_entry,
            commander=commander,
        ))

    # Systems your journals hold that no community database has — real, not
    # inferred. EDSM's coordinate-indexed sphere drives the known list above, so
    # a system you visited but never uploaded (and that isn't in the local Spansh
    # dump either) is absent from it and would vanish from the sweep entirely. We
    # add it back straight from the journal: a ground-truth name, exact StarPos
    # distance, and live scan/map progress that moves as you work it.
    #
    # This is NOT the old boxel-inference guessing — that placed *never-visited*
    # systems at approximate boxel centres to fill empty shells. Those are gone:
    # an empty shell now simply means EDSM has no coverage of the area, which is
    # the honest signal on its own. Only places you have actually flown to are
    # surfaced here, all from data already in hand (works in cached_only too).
    known_addrs = known_addrs or set()
    enriched_names = {e["name"].lower() for e in enriched}
    charted_addrs = set()
    for rec in local_systems.values():
        # Journal coverage AND a real arrival position — a visited-cache-only
        # row has neither scans to show nor exact coords, so it's not surfaced.
        if not (rec.get("in_journals") and rec.get("star_pos")):
            continue
        name = rec.get("name")
        if not name or name.lower() in enriched_names:
            continue  # already rendered as an EDSM row above
        addr = rec.get("system_address")
        if addr is not None and int(addr) in known_addrs:
            continue  # in the community Spansh dump — known, not uncharted
        if addr is not None and str(addr) in spansh_index:
            continue  # Spansh has it even though EDSM's sphere doesn't
        x, y, z = rec["star_pos"]
        dist = math.sqrt((x - center_coords["x"]) ** 2 + (y - center_coords["y"]) ** 2
                         + (z - center_coords["z"]) ** 2)
        if dist > radius + 1e-6:
            continue
        row = _enrich(name, {"x": x, "y": y, "z": z}, dist, rec, {}, {},
                      commander=commander)
        # Absent from every community database, but charted by you.
        row["uncharted"] = True
        if addr is not None:
            row["id64"] = int(addr)
            row["mass_code"] = "abcdefgh"[int(addr) & 7]
            row["boxel_size"] = id64.boxel_size(int(addr))
            charted_addrs.add(int(addr))
        enriched_names.add(name.lower())
        enriched.append(row)

    shells = []
    num_shells = radius // shell_width
    for i in range(num_shells):
        inner = i * shell_width
        outer = (i + 1) * shell_width
        last = i == num_shells - 1

        def _in(dist):
            return inner <= dist <= outer + 1e-6 if last else inner <= dist < outer

        in_shell = [e for e in enriched if _in(e["dist_from_center"])]
        in_shell.sort(key=lambda e: e["dist_from_center"])
        shells.append({
            "index": i,
            "inner": inner,
            "outer": outer,
            "total": len(in_shell),
            "visited": sum(1 for e in in_shell if e["status"] != "unvisited"),
            "fully_fss": sum(1 for e in in_shell if e["status"] == "fully_fss"),
            "candidates": sum(1 for e in in_shell if e["score"] >= CANDIDATE_SCORE_THRESHOLD),
            "incomplete": sum(1 for e in in_shell if (e["bodies_no_data"] or 0) > 0),
            # Uncharted systems in this shell that YOU have charted — real journal
            # rows sitting in `systems` with full progress, absent from every
            # community database.
            "charted": sum(1 for e in in_shell if e.get("uncharted")),
            "systems": in_shell,
        })

    # Proven-unrecorded systems for the dialog, never the shell rows: a gap in
    # a boxel's numbering or a plotted NavRoute hop nobody has on record.
    # Off unless the caller passes `plotted` (the route store, possibly []).
    unrec = None
    if plotted is not None:
        try:
            unrec = unrecorded.find(center_coords, radius, raw or [], set(spansh_index),
                                    spansh_state, local_systems, known_addrs, plotted)
            providers = [p for p in ("edsm", "spansh") if CFG.provider_enabled(p)]
            fetchers = None if cached_only else {
                p: {"edsm": _edsm_has_ids, "spansh": _spansh_has_ids}[p] for p in providers}
            unrec = unrecorded.check_by_id64(
                unrec, CACHE_DIR / "unrecorded_id64_checks.json", providers, fetchers)
        except Exception as e:      # an extra must never cost you the sweep
            unrec = {"error": str(e), "systems": [], "total": 0}

    return {
        "center": {"name": resolved_name, "coords": center_coords},
        "unrecorded": unrec,
        "radius": radius,
        "requested_radius": requested,
        "shell_width": shell_width,
        "total_systems": len(enriched),
        # Uncharted systems you've flown to and surveyed yourself — real journal
        # rows in the shell lists, absent from every community database.
        "gaps_charted": len(charted_addrs),
        # State of the Spansh sweep enrichment (freshness/body-coverage), so a row
        # lacking that data can be told apart from "Spansh genuinely has nothing":
        # complete (real answer) / partial (stopped early — network hiccup or page
        # cap) / unchecked (some of it was never asked for) / unavailable
        # (provider disabled). See read_spansh_index.
        "spansh_state": spansh_state,
        # This sweep's cached Spansh index predates the current feature-tag
        # schema, so unreliable tags were pruned (see _migrate_features): some
        # unvisited systems will be missing a chip they'd earn on a refetch.
        # Journal-derived tags are unaffected.
        "features_stale": bool(spansh_result.get("features_stale")),
        "shells": shells,
        # Provenance so the UI can say "EDSM data, 14 days old — refresh?".
        # Advisory only: age never causes a refetch, `force` does.
        # The oldest tier in view speaks for the sweep; `tiers` has each one.
        "cache": {**max(ages, key=lambda a: a["age_seconds"]), "tiers": ages} if ages else None,
    }


def center_options(local_systems: dict) -> list[dict]:
    """Combined autocomplete pool: every visited system plus all lore systems.

    Lore systems are included even when never visited so the user can pick
    Lave / Sol / Achenar etc. as a centre without having flown there.
    """
    seen: set[str] = set()
    out: list[dict] = []
    # Visited first (sorted by distance from Sol when known)
    visited = sorted(
        local_systems.values(),
        key=lambda r: (r.get("dist_from_sol") or 9e9, r.get("name") or ""),
    )
    for rec in visited:
        name = rec.get("name")
        if not name or name.lower() in seen:
            continue
        out.append({
            "name": name,
            "dist_from_sol": rec.get("dist_from_sol"),
            "visited": True,
            "source": "journal" if rec.get("in_journals") else "cache",
        })
        seen.add(name.lower())
    for (name, note) in list(OLD_WORLDS_CLUSTER) + list(OTHER_LORE_SYSTEMS):
        if name.lower() in seen:
            continue
        out.append({
            "name": name,
            # Not journal/EDSM-resolved here — center_options() is a plain,
            # offline autocomplete list, not a place to fabricate a distance
            # for a lore-only name. /api/lore resolves these properly.
            "dist_from_sol": None,
            "visited": False,
            "source": "lore",
            "note": note,
        })
        seen.add(name.lower())
    return out
