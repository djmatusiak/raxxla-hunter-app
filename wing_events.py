"""wing_events.py — parses wing (multiplayer group) journal events into a
structured log.

Pure function over a list of raw event dicts, same shape as mining_events.py
/combat_events.py/trading_events.py — no journal I/O, directly unit-testable.

Real sequence confirmed against a live journal (2026-03-07): WingInvite
(Name = who invited you, or who you invited) fires first, then WingJoin
(Others = wingmates already present when you join), then a WingAdd (Name)
fires for each teammate who joins *after* you're already in, and WingLeave
(no fields) closes it out. wing_scoring.py turns this raw log into sessions.
"""
from __future__ import annotations

RELEVANT_EVENTS = {"WingAdd", "WingInvite", "WingJoin", "WingLeave"}


def parse_events(events: list[dict]) -> list[dict]:
    """Turn raw WingAdd/WingInvite/WingJoin/WingLeave events (already in
    journal order) into a chronological log of structured wing records."""
    log: list[dict] = []
    for ev in events:
        event = ev.get("event")
        ts = ev.get("timestamp")

        if event == "WingInvite":
            log.append({"timestamp": ts, "kind": "invited", "name": ev.get("Name")})

        elif event == "WingJoin":
            log.append({"timestamp": ts, "kind": "joined",
                        "others": list(ev.get("Others") or [])})

        elif event == "WingAdd":
            log.append({"timestamp": ts, "kind": "member_added", "name": ev.get("Name")})

        elif event == "WingLeave":
            log.append({"timestamp": ts, "kind": "left"})

    return log
