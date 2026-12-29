"""wing_scoring.py — groups a parsed wing_events log into sessions.

Pure function over already-structured records (from wing_events.py), not raw
journal dicts — testable independently of parsing, same split as
mining_scoring.py/combat_scoring.py.
"""
from __future__ import annotations

import bisect
from datetime import datetime


def sessions(log: list[dict], shutdown_times: list[str] | None = None,
             commander: str | None = None) -> list[dict]:
    """Group the raw wing-event log into sessions: from a 'joined' (or the
    first 'member_added', for the case where you formed the wing yourself
    and never got a 'joined' event of your own) through the next 'left',
    collecting every wingmate name seen along the way.

    A wing session normally ends one of three ways, and each gets its own
    `end_reason`:
      "left"        — an explicit WingLeave (you or the wing disbanded)
      "superseded"  — no Leave was logged, but a later Join/Add proves the
                       session was over by then (e.g. a disconnect)
      "logged_off"  — no Leave and no later wing activity at all, but the
                       journal shows a Shutdown after the session started —
                       by far the most common real ending, since quitting
                       the game (not choosing "leave wing") is how a wing
                       session normally ends
      None           — genuinely still open: no Leave, no later wing
                       activity, and no Shutdown after it either (the live
                       tail of the journal).

    `commander` is left out of the members: since Aug 2026 an Operations
    squad logs a WingAdd naming you yourself, which otherwise makes you
    your own most frequent wingmate."""
    shutdown_times = sorted(shutdown_times or [])
    out: list[dict] = []
    current: dict | None = None

    def _open(ts: str | None) -> dict:
        return {"start": ts, "end": None, "end_reason": None, "members": set()}

    def _close_orphan(at_ts: str | None) -> None:
        nonlocal current
        if current is not None:
            current["end"] = at_ts
            current["end_reason"] = "superseded"
            out.append(current)
            current = None

    for r in log:
        kind = r["kind"]

        if kind == "joined":
            _close_orphan(r["timestamp"])  # a new join proves any prior session is over
            current = _open(r["timestamp"])
            current["members"].update(r.get("others") or [])

        elif kind == "member_added":
            if current is None:
                current = _open(r["timestamp"])
            if r.get("name"):
                current["members"].add(r["name"])

        elif kind == "left":
            if current is not None:
                current["end"] = r["timestamp"]
                current["end_reason"] = "left"
                out.append(current)
                current = None
            # a 'left' with no open session is a no-op — nothing to close

        # 'invited' doesn't change session state on its own.

    if current is not None:
        # No Leave and no later wing activity — the mundane case is you
        # just logged off. The earliest Shutdown after the session started
        # is the honest close time; if none exists, this really is the
        # still-open live tail.
        idx = bisect.bisect_right(shutdown_times, current["start"] or "")
        if idx < len(shutdown_times):
            current["end"] = shutdown_times[idx]
            current["end_reason"] = "logged_off"
        out.append(current)

    me = (commander or "").strip().lower()
    for s in out:
        s["members"] = sorted(m for m in s["members"] if m.strip().lower() != me)
    return out


def _minutes(s: dict) -> float:
    try:
        a = datetime.fromisoformat((s["start"] or "").replace("Z", "+00:00"))
        b = datetime.fromisoformat((s["end"] or "").replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    return max(0.0, (b - a).total_seconds() / 60)


def wingmates(sess: list[dict]) -> list[dict]:
    """Per wingmate: sessions flown together, time together, first and last
    seen. Most sessions first."""
    by: dict[str, dict] = {}
    for s in sess:
        mins = _minutes(s)
        start = s["start"] or ""
        for m in s["members"]:
            w = by.setdefault(m, {"name": m, "sessions": 0, "minutes": 0.0, "first": start, "last": start})
            w["sessions"] += 1
            w["minutes"] += mins
            w["first"] = min(w["first"], start)
            w["last"] = max(w["last"], start)
    out = sorted(by.values(), key=lambda w: (-w["sessions"], -w["minutes"], w["name"].lower()))
    for w in out:
        w["minutes"] = round(w["minutes"])
    return out


def summary(log: list[dict], shutdown_times: list[str] | None = None,
            commander: str | None = None) -> dict:
    sess = sessions(log, shutdown_times, commander)
    mates = wingmates(sess)
    return {
        "session_count": len(sess),
        "unique_wingmates": len(mates),
        "minutes": round(sum(_minutes(s) for s in sess)),
        "wingmates": mates,
        "sessions": sess,
    }
