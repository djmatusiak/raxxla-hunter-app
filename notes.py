"""Free-text system notes — the author's own annotations, kept out of band from
anything the parser derives from journals. Survives a re-parse untouched;
nothing here is ever inferred, only written by hand.

One note per system, tagged with a quick triage category (cool / useful /
raxxla) so a note left mid-flight doesn't need to explain itself later — the
category is the explanation. Image attachments are a deliberately deferred
follow-up, not part of this shape yet.
"""
import json
import os
import time
from pathlib import Path

from config import CFG

_STORE = CFG.state_dir / "notes.json"

CATEGORIES = ("cool", "useful", "raxxla")
CATEGORY_LABELS = {"cool": "Looks cool", "useful": "Useful", "raxxla": "Might be Raxxla"}


def _load() -> dict:
    if not _STORE.exists():
        return {}
    try:
        return json.loads(_STORE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _save(data: dict) -> None:
    """Write via a temp file + atomic rename so a crash mid-write can never
    leave notes.json truncated or half-written."""
    _STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, _STORE)


def all_notes() -> dict:
    """Return the full {system_name: entry} map."""
    return _load()


def get(name: str) -> dict | None:
    return _load().get(name)


def set_note(name: str, text: str, category: str = "cool") -> dict:
    if category not in CATEGORIES:
        category = "cool"
    data = _load()
    existing = data.get(name) or {}
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    entry = {
        "text": text or "",
        "category": category,
        "created_at": existing.get("created_at") or now,
        "updated_at": now,
    }
    data[name] = entry
    _save(data)
    return entry


def clear(name: str) -> bool:
    data = _load()
    if name in data:
        del data[name]
        _save(data)
        return True
    return False
