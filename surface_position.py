"""surface_position.py — where you are on a planet, and the distances that follow.

Two sources, both written by the game on this machine, no network:

    Status.json   rewritten about once a second while something changes. Gives
                  latitude, longitude, heading and PlanetRadius near a surface.
                  It never names the system, and it says "SRV", not which SRV.
    Screenshot    a journal event for every F10 shot, with body, latitude,
                  longitude and heading. That makes F10 a way to mark a spot
                  without leaving the game. Steam's F12 writes no event.

The game reports no rig positions. A rig is marked either on foot, standing on
it, or from the Rhino that has just dropped it. The game places the Rhino at
about its nose and the rig lands RIG_BEHIND_M behind that, so `rig_spot` turns
either kind of mark into where the rig is.
"""
from __future__ import annotations

import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

# Status.json Flags bits (Elite journal manual, "Status File").
HAS_LAT_LONG = 1 << 21
IN_SHIP = 1 << 24
IN_SRV = 1 << 26

# How far behind the Rhino's logged position a rig lands. Measured 2026-12-26 by
# standing on two rigs: 7.5 m and 8.3 m, both within 0.3 m of straight behind.
RIG_BEHIND_M = 7.9
# Rhino drops further apart in heading than this have no shared heading to give.
HEADING_TOLERANCE = 10.0
# A check rig nearer the rig 1 - rig 2 line than this share of its length can't
# show a tilted screenshot.
CHECK_MIN_RATIO = 0.1

IMAGE_TYPES = {".bmp": "image/bmp", ".png": "image/png", ".jpg": "image/jpeg"}
# The picture is written as the event is logged. A bigger gap means the game has
# reused the file name for another shot.
SHOT_FILE_GAP_S = 60

_shot_cache: dict[str, tuple] = {}


# --- geometry ---------------------------------------------------------------

def distance_m(a: tuple, b: tuple, radius: float) -> float:
    """Great-circle distance between two (lat, lon) points, in metres."""
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = (math.sin((la2 - la1) / 2) ** 2
         + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2)
    return 2 * radius * math.asin(min(1.0, math.sqrt(h)))


def bearing(a: tuple, b: tuple) -> float:
    """Compass bearing from a to b, 0-360."""
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    y = math.sin(lo2 - lo1) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return math.degrees(math.atan2(y, x)) % 360


def turn(heading: float, target: float) -> float:
    """Degrees to turn from heading to target: negative is left, -180 to 180."""
    return (target - heading + 180) % 360 - 180


def rig_spot(mark: dict, radius: float) -> tuple[float, float]:
    """(lat, lon) of the rig itself, from a mark made on foot or by the Rhino."""
    lat, lon, heading = mark["lat"], mark["lon"], mark.get("heading")
    if mark.get("vehicle") == "foot" or heading is None:
        return lat, lon
    back = math.radians(heading + 180)
    return (lat + math.degrees(RIG_BEHIND_M * math.cos(back) / radius),
            lon + math.degrees(RIG_BEHIND_M * math.sin(back) / (radius * math.cos(math.radians(lat)))))


def guide(pos: dict, spot: tuple, radius: float) -> dict:
    """How to get a rig onto `spot` from where you are. In the Rhino the rig
    lands behind you, so everything is measured from where it would land now:
    `ahead_m` and `right_m` are how far to drive, negative for back and left."""
    here = rig_spot(pos, radius) if pos["vehicle"] == "srv" else (pos["lat"], pos["lon"])
    away, brg = distance_m(here, spot, radius), bearing(here, spot)
    out = {"distance_m": round(away, 1), "bearing": round(brg) % 360, "turn": None, "ahead_m": None, "right_m": None}
    if pos["heading"] is not None:
        side = turn(pos["heading"], brg)
        out.update(turn=round(side), ahead_m=round(away * math.cos(math.radians(side)), 1),
                   right_m=round(away * math.sin(math.radians(side)), 1))
    return out


def calibration(rigs: dict[int, dict], radius: float) -> dict | None:
    """What two or three marked rigs say. None until rigs 1 and 2 both exist.

    `heading` is the middle of the two drop headings, when the Rhino dropped
    both on about the same one. Which way you faced on foot says nothing."""
    one, two = rigs.get(1), rigs.get(2)
    if not one or not two or not radius:
        return None
    a, b = rig_spot(one, radius), rig_spot(two, radius)
    length = distance_m(a, b, radius)
    out = {"distance_m": round(length, 1), "bearing": round(bearing(a, b)),
           "heading": None, "check_offset_m": None, "warnings": []}
    if all(m.get("heading") is not None and m.get("vehicle") != "foot" for m in (one, two)):
        gap = turn(one["heading"], two["heading"])
        if abs(gap) <= HEADING_TOLERANCE:
            out["heading"] = round(one["heading"] + gap / 2) % 360
    if length < 10:
        out["warnings"].append("close")
    three = rigs.get(3)
    if three:
        c = rig_spot(three, radius)
        off = abs(distance_m(a, c, radius)
                  * math.sin(math.radians(turn(bearing(a, b), bearing(a, c)))))
        out["check_offset_m"] = round(off, 1)
        if off < length * CHECK_MIN_RATIO:
            out["warnings"].append("check_in_line")
    return out


# --- live position ----------------------------------------------------------

def _epoch(timestamp: str | None) -> float | None:
    try:
        then = datetime.strptime(timestamp or "", "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None
    return then.replace(tzinfo=timezone.utc).timestamp()


def _age(timestamp: str | None, now: float) -> float | None:
    then = _epoch(timestamp)
    return None if then is None else max(0.0, now - then)


def _compass(heading) -> float | None:
    # On foot the game counts headings from -180 to 180.
    return None if heading is None else heading % 360


def live(directory: Path, now: float | None = None) -> dict | None:
    """Your position on or near a surface, or None when the game gives none.

    `age` is seconds since the game last wrote. Parked, that grows while the
    position is still right; after a crash it grows and the position is not."""
    path = Path(directory) / "Status.json"
    for attempt in range(2):
        try:
            s = json.loads(path.read_text(encoding="utf-8"))
            break
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            # The game rewrites the file in place, so a read can catch it half done.
            if attempt:
                return None
            time.sleep(0.05)
    if not isinstance(s, dict):
        return None
    flags = s.get("Flags") or 0
    if not flags & HAS_LAT_LONG or s.get("Latitude") is None or s.get("Longitude") is None:
        return None
    return {
        "body": s.get("BodyName"), "lat": s["Latitude"], "lon": s["Longitude"],
        "heading": _compass(s.get("Heading")), "altitude": s.get("Altitude"),
        "radius": s.get("PlanetRadius"),
        "vehicle": "srv" if flags & IN_SRV else "ship" if flags & IN_SHIP else "foot",
        "at": s.get("timestamp"),
        "age": _age(s.get("timestamp"), time.time() if now is None else now),
    }


# --- F10 shots --------------------------------------------------------------

# A Screenshot event doesn't say whether you were on foot; these do.
_SHOT_EVENTS = tuple(f'"event":"{e}"' for e in
                     ("Screenshot", "Disembark", "Embark", "Location", "LoadGame", "Died", "Resurrect"))


def _shots_in(path: Path) -> list[dict]:
    st = path.stat()
    stamp = (st.st_mtime, st.st_size)
    hit = _shot_cache.get(str(path))
    if hit and hit[0] == stamp:
        return hit[1]
    out, on_foot = [], False
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if not any(e in line for e in _SHOT_EVENTS):
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("event") != "Screenshot":
                on_foot = ev["event"] == "Disembark" or (ev["event"] == "Location" and bool(ev.get("OnFoot")))
                continue
            out.append({"at": ev.get("timestamp"), "system": ev.get("System"), "body": ev.get("Body"),
                        "lat": ev.get("Latitude"), "lon": ev.get("Longitude"), "heading": _compass(ev.get("Heading")),
                        "vehicle": "foot" if on_foot else "srv",
                        "altitude": ev.get("Altitude"),
                        "file": (ev.get("Filename") or "").replace("\\", "/").rsplit("/", 1)[-1]})
    _shot_cache[str(path)] = (stamp, out)
    return out


def shot_file(directory: Path | None, shot: dict) -> Path | None:
    """The picture belonging to a Screenshot event, or None when it has been
    deleted, moved, or its name reused."""
    if not directory or not shot["file"] or Path(shot["file"]).suffix.lower() not in IMAGE_TYPES:
        return None
    path = Path(directory) / shot["file"]
    try:
        written = path.stat().st_mtime
    except OSError:
        return None
    taken = _epoch(shot["at"])
    return path if taken is not None and abs(written - taken) <= SHOT_FILE_GAP_S else None


def recent_shots(directory: Path, limit: int = 20, files: int = 5, *, anywhere: bool = False) -> list[dict]:
    """F10 shots taken over a surface, newest first, from the latest journals.
    `anywhere` adds the ones taken in space, which have no position.

    `at` identifies a shot. The file name can't: the game reuses a number once
    the earlier file is gone."""
    try:
        logs = sorted(Path(directory).glob("Journal.*.log"),
                      key=lambda p: p.stat().st_mtime, reverse=True)[:files]
    except OSError:
        return []
    for stale in set(_shot_cache) - {str(p) for p in logs}:
        _shot_cache.pop(stale, None)
    shots = []
    for p in logs:
        try:
            shots += _shots_in(p)
        except OSError:
            continue
    if not anywhere:
        shots = [s for s in shots if s["body"] and s["lat"] is not None and s["lon"] is not None]
    shots.sort(key=lambda s: s["at"] or "", reverse=True)
    # Several shots in one second are one spot, and `at` has to stay unique.
    seen, out = set(), []
    for s in shots:
        if s["at"] in seen:
            continue
        seen.add(s["at"])
        out.append(s)
    return out[:limit]
