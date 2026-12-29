"""What's waiting for you out there, system by system, for the Galaxy Map: your squad's
faction, survey requests and pushes, the jobs you're flying or could take, and your open missions.

Lighthouse and the game give a system's name, never where it is. Your journals know the ones
you've been to. For the rest you can ask EDSM, with one press on the map, and the answer is
kept in the cache: stars don't move.
"""
from __future__ import annotations

import urllib.parse
from pathlib import Path

import diskcache
import net_gateway

BATCH = 50


def _known(store: Path) -> dict:
    """{name in small letters: [x, y, z], or None when EDSM didn't have it}"""
    cached = diskcache.read(store)
    return cached.value if cached is not None and isinstance(cached.value, dict) else {}


def gather(link: dict, missions: list[dict], locate, store: Path) -> dict:
    """{"places": [...], "missing": [names], "asked": how many of those EDSM didn't have,
    "hidden_jobs": how many more jobs are open whose system Lighthouse keeps to itself}.
    `locate` gives a position from your journals, or None."""
    places: dict[str, dict] = {}

    def at(name: str) -> dict:
        return places.setdefault(name.casefold(), {"name": name, "pushes": [], "orders": [], "jobs": [], "open": [], "missions": [], "faction": None})

    for m in missions:
        name = (m.get("go") or {}).get("system")
        if name and not m.get("expired"):
            at(name)["missions"].append({k: m.get(k) for k in ("mission_id", "name", "category", "ready", "expiry", "reward", "faction")}
                                        | {"station": m["go"].get("station") or m["go"].get("settlement")})
    board = link.get("board") or {}
    for j in board.get("jobs", []):
        at(j["system"])["jobs" if j["joined"] else "open"].append({k: j.get(k) for k in ("id", "ref", "title", "side", "target", "station", "work", "ends_on")})
    # A Lighthouse without a board only tells of the faction jobs you're on.
    told = {j["id"] for j in board.get("jobs", [])}
    for j in link.get("jobs", []):
        if not j.get("closed_at") and j["id"] not in told:
            at(j["system"])["jobs"].append({k: j.get(k) for k in ("id", "ref", "title", "side", "target", "station", "rates")})
    for p in link.get("pushes", []):
        at(p["system"])["pushes"].append({k: p.get(k) for k in ("id", "title", "note", "ends_on", "pilots", "joined")})
    for o in link.get("orders", []):
        at(o["system"])["orders"].append({k: o.get(k) for k in ("id", "who", "needs", "note", "sent_at")})
    faction = link.get("faction") or {}
    for name, seen in (faction.get("seen") or {}).items():
        at(name)["faction"] = {"name": faction["name"], "seen_at": seen}

    known, out, missing, asked = _known(store), [], [], 0
    for low, place in places.items():
        pos = locate(place["name"]) or known.get(low)
        if pos:
            out.append({**place, "star_pos": list(pos)})
        else:
            missing.append(place["name"])
            asked += low in known
    return {"places": out, "missing": sorted(missing, key=str.casefold), "asked": asked, "hidden_jobs": board.get("hidden", 0)}


def look_up(names: list[str], store: Path, timeout: float) -> None:
    """Ask EDSM where these are. Raises what net_gateway raises; what was found first is kept."""
    for i in range(0, len(names), BATCH):
        batch = names[i:i + BATCH]
        url = "https://www.edsm.net/api-v1/systems?" + urllib.parse.urlencode([("systemName[]", n) for n in batch] + [("showCoordinates", 1)])
        rows = net_gateway.fetch_json("edsm", url, timeout=timeout)
        if not isinstance(rows, (list, dict)):
            raise ValueError("not a list")
        found = {}
        for r in rows if isinstance(rows, list) else []:        # EDSM says {} for none at all
            c = r.get("coords") if isinstance(r, dict) else None
            if isinstance(c, dict) and isinstance(r.get("name"), str) and all(type(c.get(k)) in (int, float) for k in "xyz"):
                found[r["name"].casefold()] = [c["x"], c["y"], c["z"]]
        diskcache.write(store, _known(store) | {n.casefold(): found.get(n.casefold()) for n in batch})
