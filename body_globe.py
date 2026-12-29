"""body_globe.py — what to pin on each planet of a system, for the 3D view.

Only things with real coordinates: saved deposits, their rigs, and where you
landed. A planet scan counts mining locations without saying where they are, so
one only shows up once a landing named it as the nearest thing.
"""
from __future__ import annotations

import math
import re

import deposit_shape
import surface_position
import system_export

HIDE_M = 3000           # a landing this near a deposit you left out would give it away
SAME_SPOT_M = 500       # landings this close, near the same thing, are one pin
_MINING = re.compile(r"PlanetaryMiningLocation.*#index=(\d+)")


def near(raw: str | None, label: str | None) -> str | None:
    """'Mining location 20' from what the journal calls it."""
    m = _MINING.search(raw or "")
    return f"Mining location {m[1]}" if m else label or None


def landings(found: list[dict], radius: float) -> list[dict]:
    """One pin per spot you landed at, the latest first."""
    pins: list[dict] = []
    for x in sorted(found, key=lambda x: x["at"] or "", reverse=True):
        place = near(x.get("raw"), x.get("label"))
        for p in pins:
            if p["near"] == place and math.hypot(
                    *deposit_shape.to_local(x["lat"], x["lon"], p["lat"], p["lon"], radius)) <= SAME_SPOT_M:
                p["times"] += 1
                p["first"] = x["at"]
                p["bio"] += [s for s in x.get("bio") or [] if s not in p["bio"]]
                break
        else:
            pins.append({"lat": x["lat"], "lon": x["lon"], "near": place, "times": 1, "first": x["at"], "last": x["at"],
                         "bio": list(x.get("bio") or [])})
    return pins


def _deposit(d: dict, ore: dict) -> dict:
    shape = d.get("shape") or {}
    planned = (shape.get("layout") or {}).get("at")
    # Without an outline there's no plan, so show where the rigs were marked.
    rigs = [{"name": "ABCDEF"[i], "lat": lat, "lon": lon} for i, (lat, lon) in enumerate(planned)] if planned else [
        dict(zip(("name", "lat", "lon"), (str(slot), *surface_position.rig_spot(m, d["radius"]))))
        for slot, m in sorted(d["rigs"].items())]
    return {"uid": d["uid"], "name": d["name"], "location_no": d.get("location_no"), "lat": d["lat"], "lon": d["lon"],
            "verdict": d.get("verdict"), "span_m": shape.get("longest_m"), "area_m2": shape.get("area_m2"),
            "outline": system_export._outline(shape), "rigs": rigs, "planned": bool(planned),
            "tons": {system_export.mineral(k): v for k, v in (ore.get(d["uid"], {}).get("tons_by_commodity") or {}).items()}}


def build(name: str, rec: dict, landed: list[dict], deposits: list[dict], ore: dict) -> list[dict]:
    """Every planet with something to pin: most deposits first, then most landings."""
    out = []
    for b in (rec.get("bodies") or {}).values():
        if not b.get("name") or not b.get("radius") or b.get("star_type"):
            continue
        saved = [_deposit(d, ore) for d in deposits if d["body"] == b["name"]]
        pins = landings([x for x in landed if x["body_id"] == b["id"]], b["radius"])
        if saved or pins:
            out.append({"id": b["id"], "body": b["name"], "name": system_export._short(name, b["name"]),
                        "type": b.get("planet_class"), "radius_m": b["radius"],
                        "atmosphere": b.get("atmosphere") or None, "volcanism": b.get("volcanism") or None,
                        "gravity_g": round(b["gravity"] / 9.80665, 2) if b.get("gravity") is not None else None,
                        "temperature_k": round(b["temperature"]) if b.get("temperature") is not None else None,
                        "locations": b.get("mining_location_count") or 0, "deposits": saved, "landings": pins})
    return sorted(out, key=lambda b: (-len(b["deposits"]), -sum(p["times"] for p in b["landings"]), b["body"]))


def pins(rec: dict, landed: list[dict], left_out: list[dict]) -> list[dict]:
    """Every spot with coordinates in one system, for a client's 3D view, without
    when you were there. Saved deposits travel on their own. `left_out` are the
    ones the client isn't getting: landings beside those stay out too."""
    out = []
    for b in (rec.get("bodies") or {}).values():
        if not b.get("name") or not b.get("radius") or b.get("star_type"):
            continue

        def far(lat, lon):
            return all(math.hypot(*deposit_shape.to_local(lat, lon, d["lat"], d["lon"], b["radius"])) > HIDE_M
                       for d in left_out if d["body"] == b["name"])
        out += [{"body": b["name"], "kind": p["kind"], "name": p["name"], "lat": p["lat"], "lon": p["lon"]}
                for p in rec.get("places") or [] if p["body_id"] == b["id"]]
        for p in landings([x for x in landed if x["body_id"] == b["id"]], b["radius"]):
            if far(p["lat"], p["lon"]):
                out.append({"body": b["name"], "kind": "biology" if p["bio"] else "landing",
                            "name": ", ".join(p["bio"]) or p["near"] or "Landing", "lat": p["lat"], "lon": p["lon"],
                            "ship": True})
    return out
