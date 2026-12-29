"""Commanders you've chosen to track, and what you know that the journal
can't: which fleet carrier is theirs, their Inara page, free notes. Kept out
of band like notes.py, so a re-parse never touches it.

Keyed by contacts.key() (lower-case, no CMDR prefix).
"""
import json
import os
import time

from config import CFG
import contacts

_STORE = CFG.state_dir / "contacts.json"


def _load() -> dict:
    if not _STORE.exists():
        return {}
    try:
        return json.loads(_STORE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _save(data: dict) -> None:
    _STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, _STORE)


def all_info() -> dict:
    """Everyone you've saved anything about, tracked or not."""
    data = _load()
    for e in data.values():
        e.setdefault("tracked", True)  # entries from before the flag existed were tracked
    return data


def all_tracked() -> dict:
    """Only the commanders you're actively tracking."""
    return {k: e for k, e in all_info().items() if e.get("tracked")}


def save(name: str, *, carrier=None, inara=None, note=None, tracked=None) -> dict:
    """Update what you know about a commander. Anything passed as None keeps
    its saved value, so saving info never changes tracking and untracking
    never loses info."""
    k = contacts.key(name)
    if not k:
        raise ValueError("name is required")
    data = all_info()
    prev = data.get(k) or {}
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    entry = {**prev, "name": prev.get("name") or name.strip(), "updated_at": now}
    entry.setdefault("created_at", now)
    entry.setdefault("tracked", False)
    if carrier is not None:
        entry["carrier"] = contacts.callsign(str(carrier).strip().upper()) or ""
    if inara is not None:
        u = str(inara).strip()
        entry["inara"] = u if u.startswith("https://inara.cz/") else ""
    if note is not None:
        entry["note"] = str(note).strip()
    if tracked is not None:
        entry["tracked"] = bool(tracked)
        if tracked and not prev.get("tracked"):
            entry["tracked_at"] = now
    for f in ("carrier", "inara", "note"):
        entry.setdefault(f, "")
    data[k] = entry
    _save(data)
    return entry


# --- locations you logged by hand --------------------------------------------
# The in-game friends panel shows a friend's system while they're in Open, but
# that never reaches the journal. You read it there and log it here.
MAX_LOGGED = 100


def log_location(name: str, system: str, at: str | None = None) -> dict:
    """Add a system you saw them in (friends panel, word of mouth...). Saves
    the commander if they weren't saved yet, without tracking them."""
    system = " ".join(str(system or "").split())
    if not system or len(system) > 80:
        raise ValueError("system name is required")
    k = contacts.key(name)
    if not k:
        raise ValueError("name is required")
    save(name)  # make sure an entry exists; changes nothing else
    data = all_info()
    entry = data[k]
    at = at or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    entry["seen"] = (entry.get("seen") or []) + [{"system": system, "at": at}]
    entry["seen"] = entry["seen"][-MAX_LOGGED:]
    data[k] = entry
    _save(data)
    return entry


def remove_location(name: str, at: str) -> dict:
    """Remove one logged location, by its timestamp (a typo, a wrong system)."""
    k = contacts.key(name)
    data = all_info()
    entry = data.get(k)
    if not entry:
        raise ValueError("no such commander")
    entry["seen"] = [s for s in entry.get("seen") or [] if s.get("at") != at]
    data[k] = entry
    _save(data)
    return entry


def logged_sightings(entry: dict | None) -> list[dict]:
    """Logged locations in the same shape as contacts.py's sightings."""
    return [{"system": s["system"], "first": s["at"], "last": s["at"], "how": "logged",
             "count": 1, "logged": True}
            for s in (entry or {}).get("seen") or []]


# --- squadron roster ---------------------------------------------------------
# The journal can only guess who's in your squadron (contacts.my_squadron_tag).
# A roster pasted from Inara is the real list, and it drops anyone who left.
_ROSTER = CFG.state_dir / "squadron_roster.json"


def parse_roster(text: str) -> list[str]:
    """One commander per line. Also takes rows copied straight from Inara's
    roster table: the name is the first tab-separated column. Inara can show
    a second name in brackets, "Fennel (Ferris Eastman)"; it's kept, and
    either name matches (roster_keys)."""
    names, seen = [], set()
    for line in (text or "").splitlines():
        name = " ".join(line.split("\t")[0].split())
        k = contacts.key(name)
        if k and k not in seen:
            seen.add(k)
            names.append(name)
    return names


def roster_keys(names: list[str]) -> set[str]:
    """Every contacts.key a roster line can match: "Fennel (Ferris Eastman)"
    matches either name."""
    keys = set()
    for n in names:
        main, _, alias = n.partition("(")
        for part in (main, alias.rstrip(")")):
            k = contacts.key(part)
            if k:
                keys.add(k)
    return keys


def get_roster() -> list[str]:
    if not _ROSTER.exists():
        return []
    try:
        return list(json.loads(_ROSTER.read_text(encoding="utf-8")).get("names") or [])
    except (json.JSONDecodeError, OSError):
        return []


def set_roster(text: str) -> list[str]:
    names = parse_roster(text)
    _ROSTER.parent.mkdir(parents=True, exist_ok=True)
    tmp = _ROSTER.with_suffix(".tmp")
    tmp.write_text(json.dumps({"names": names, "updated_at": time.strftime(
        "%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, indent=2), encoding="utf-8")
    os.replace(tmp, _ROSTER)
    return names
