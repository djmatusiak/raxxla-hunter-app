"""colonisation_scoring.py — your colonisation work, from colonisation_log.

Pure functions over colonisation_events.parse_events() records; no Flask, no
I/O. A *project* is one construction depot (MarketID). The depot can be
renamed partway through the build — real journals, HIP 17468: the same
MarketID read "Oluwusi Venture" at 27% and "Nightingale Prospect" from 45% to
completion, so names are aliases and the latest wins.

"Remaining" comes from the latest depot snapshot, less anything you delivered
after it (the snapshot is only written when the construction screen opens,
and a final contribution is often the last thing you do before leaving).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import colonisation_data


def _ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def projects(log: list[dict]) -> list[dict]:
    by_market: dict[int, dict] = {}
    for r in log:
        if r["kind"] not in ("depot", "contribution"):
            continue
        p = by_market.setdefault(r["market_id"], {
            "market_id": r["market_id"], "names": [], "system": None, "site_kind": "unknown",
            "first_seen": r["timestamp"], "last_seen": r["timestamp"],
            "depot": None, "contributions": [],
        })
        p["last_seen"] = r["timestamp"]
        if r.get("station"):
            if r["station"] in p["names"]:
                p["names"].remove(r["station"])
            p["names"].append(r["station"])
        if r.get("system"):
            p["system"] = r["system"]
        if r.get("site_kind") not in (None, "unknown"):
            p["site_kind"] = r["site_kind"]
        if r["kind"] == "depot":
            p["depot"] = r
        else:
            p["contributions"].append(r)

    docks = [r for r in log if r["kind"] == "dock" and r.get("market_id") is not None]
    out = []
    for p in by_market.values():
        out.append(_project_view(p, _became(p, docks, set(by_market))))
    out.sort(key=lambda p: (p["status"] != "active", _neg_ts(p["last_seen"])))
    return out


def _became(p: dict, docks: list[dict], project_markets: set) -> dict | None:
    """What the finished build turned into, from docks after it.

    A planetary or orbital site keeps its MarketID and comes back as a real
    station type (Nightingale Prospect: PlanetaryConstructionDepot ->
    CraterPort). A Colonisation Ship doesn't — the port is a new market in
    the same system (Boscovich Territory -> Tamara Elizabeth, Ocellus). Its
    first name can be a placeholder ("Neilson Point"), so the latest dock at
    that market names it.
    """
    since = p["depot"]["timestamp"] if p["depot"] else p["first_seen"]
    same = [d for d in docks if d["market_id"] == p["market_id"] and d["timestamp"] >= since]
    mid = same[-1]["market_id"] if same else None
    how = "same market"
    if mid is None and p["site_kind"] == "primary":
        first_seen_at: dict = {}
        for d in docks:
            first_seen_at.setdefault(d["market_id"], d["timestamp"])
        later = [d for d in docks
                 if d["system"] == p["system"] and d["timestamp"] >= p["last_seen"]
                 and d["market_id"] not in project_markets
                 and first_seen_at[d["market_id"]] >= p["first_seen"]
                 and d["station_type"] != "OnFootSettlement"]
        if later:
            mid, how = later[0]["market_id"], "new port"
    if mid is None:
        return None
    at = [d for d in docks if d["market_id"] == mid]
    return {"name": at[-1]["station"], "station_type": at[-1]["station_type"],
            "market_id": mid, "first_docked": at[0]["timestamp"], "how": how}


def _display_names(p: dict, became: dict | None) -> tuple[str, list[str]]:
    names = list(p["names"])
    if became and became.get("name"):
        names = [n for n in names if n != became["name"]] + [became["name"]]
    if not names:
        return f"Market {p['market_id']}", []
    return names[-1], names[:-1][::-1]


def _neg_ts(s: str | None) -> float:
    t = _ts(s)
    return -t.timestamp() if t else 0.0


def _project_view(p: dict, became: dict | None = None) -> dict:
    depot = p["depot"]
    snap_ts = depot["timestamp"] if depot else None
    mine: dict[str, int] = {}
    after_snap: dict[str, int] = {}
    names: dict[str, str] = {}
    for c in p["contributions"]:
        for it in c["items"]:
            mine[it["key"]] = mine.get(it["key"], 0) + it["amount"]
            names.setdefault(it["key"], it["name"])
            if snap_ts and c["timestamp"] > snap_ts:
                after_snap[it["key"]] = after_snap.get(it["key"], 0) + it["amount"]

    resources = []
    earned = 0
    if depot:
        for r in depot["resources"]:
            left = max(0, r["required"] - r["provided"] - after_snap.get(r["key"], 0))
            resources.append({
                "key": r["key"], "name": r["name"], "required": r["required"],
                "provided": r["required"] - left, "remaining": left,
                "mine": mine.get(r["key"], 0), "payment": r["payment"],
            })
            earned += mine.get(r["key"], 0) * r["payment"]
    else:
        resources = [{"key": k, "name": names[k], "required": None, "provided": None,
                      "remaining": None, "mine": v, "payment": None} for k, v in mine.items()]
    resources.sort(key=lambda r: (-(r["remaining"] or 0), -(r["required"] or 0), r["name"]))

    required = sum(r["required"] or 0 for r in resources) if depot else None
    remaining = sum(r["remaining"] or 0 for r in resources) if depot else None
    mine_total = sum(mine.values())
    if depot and depot["complete"]:
        status = "complete"
    elif depot and depot["failed"]:
        status = "failed"
    else:
        status = "active"
    if became and status == "active":
        status = "complete"
    if status == "complete":
        remaining = 0
        for r in resources:
            r["remaining"] = 0
    provided = (required - remaining) if required is not None else None
    progress = depot["progress"] if depot else None
    if depot and required:
        # A contribution after the last snapshot moves the bar too.
        progress = max(progress, provided / required)
    if status == "complete":
        progress = 1.0

    return {
        "market_id": p["market_id"],
        # A finished build goes by its station's name — the one the game gave
        # it, or yours if you renamed it — and its construction-site name(s)
        # become "was …" (Boscovich Territory -> Tamara Elizabeth).
        "name": _display_names(p, became)[0],
        "aliases": _display_names(p, became)[1],
        "system": p["system"],
        "site_kind": p["site_kind"],
        "guess": colonisation_data.refine(colonisation_data.guess_class(required or 0, p["site_kind"]),
                                          (became or {}).get("station_type")),
        "became": became,
        "status": status,
        "progress": progress,
        "required": required,
        "provided": provided,
        "remaining": remaining,
        "mine": mine_total,
        "share": (mine_total / provided) if provided else None,
        # Everyone else (squad mates, randoms), as of the last depot screen:
        # the depot reports the total, your journal only your own drops.
        "others": max(0, provided - mine_total) if provided is not None else None,
        "earned": earned,
        "deliveries": len(p["contributions"]),
        "first_seen": p["first_seen"],
        "last_seen": p["last_seen"],
        "snapshot_at": snap_ts,
        "resources": resources,
    }


def claims(log: list[dict], now: datetime | None = None) -> list[dict]:
    """Your claims, newest first. Deadline is the primary port's four weeks
    from the claim; a release or a completed primary port ends it."""
    now = now or datetime.now(timezone.utc)
    deadline_days = colonisation_data.load()["primary_deadline_days"]
    out: list[dict] = []
    for r in log:
        if r["kind"] == "claim":
            t = _ts(r["timestamp"])
            out.append({"system": r["system"], "system_address": r.get("system_address"),
                        "claimed_at": r["timestamp"], "beacon_at": None, "released_at": None,
                        "deadline": (t + timedelta(days=deadline_days)).isoformat().replace("+00:00", "Z")
                        if t else None})
        elif r["kind"] == "beacon":
            for c in reversed(out):
                if c["system"] == r.get("system") and not c["beacon_at"]:
                    c["beacon_at"] = r["timestamp"]
                    break
        elif r["kind"] == "release":
            for c in reversed(out):
                if c["system"] == r["system"] and not c["released_at"]:
                    c["released_at"] = r["timestamp"]
                    break
    for c in out:
        if c["released_at"]:
            c["status"] = "released"
        else:
            dl = _ts(c["deadline"])
            c["status"] = "expired" if dl and dl < now else "active"
            c["days_left"] = (dl - now).total_seconds() / 86400 if dl else None
    out.reverse()
    return out


def summary(log: list[dict], now: datetime | None = None) -> dict:
    projs = projects(log)
    cl = claims(log, now)
    # A claim whose primary port is finished is done, not expiring.
    done_systems = {p["system"] for p in projs if p["site_kind"] == "primary" and p["status"] == "complete"}
    for c in cl:
        if c["status"] in ("active", "expired") and c["system"] in done_systems:
            c["status"] = "established"
            c.pop("days_left", None)

    commodities: dict[str, dict] = {}
    systems: dict[str, dict] = {}
    for p in projs:
        for r in p["resources"]:
            if r["mine"]:
                c = commodities.setdefault(r["key"], {"key": r["key"], "name": r["name"], "amount": 0})
                c["amount"] += r["mine"]
        s = systems.setdefault(p["system"] or "?", {"system": p["system"], "projects": 0,
                                                    "completed": 0, "mine": 0})
        s["projects"] += 1
        s["completed"] += p["status"] == "complete"
        s["mine"] += p["mine"]

    return {
        "projects": projs,
        "claims": cl,
        "totals": {
            "delivered": sum(p["mine"] for p in projs),
            "deliveries": sum(p["deliveries"] for p in projs),
            "projects": len(projs),
            "completed": sum(1 for p in projs if p["status"] == "complete"),
            "active": sum(1 for p in projs if p["status"] == "active"),
            "earned": sum(p["earned"] for p in projs),
        },
        "commodities": sorted(commodities.values(), key=lambda c: -c["amount"]),
        "systems": sorted(systems.values(), key=lambda s: -s["mine"]),
    }
