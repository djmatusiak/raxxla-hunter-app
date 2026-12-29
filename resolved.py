"""Manual system-completion overrides.

The journal is missing history for systems explored on lost commanders /
pre-Odyssey playthroughs / other machines, so the parser legitimately can't
prove a system is fully scanned. This module stores the user's manual
"I know I did this — stop flagging it" assertions, keyed by system name.

The override does NOT fabricate scan data. It only:
  - suppresses `partial_fss` (and optionally `missed_biology`) anomalies
  - tells scoring not to award the "needs_revisit" hit
  - tells the sweep planner to badge the system as fully FSS
"""
import json
import os
import time
from pathlib import Path

from config import CFG

_STORE = CFG.state_dir / "manual_resolved.json"


def _load() -> dict:
    if not _STORE.exists():
        return {}
    try:
        return json.loads(_STORE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _save(data: dict) -> None:
    """Write via a temp file + atomic rename so a crash mid-write can never
    leave manual_resolved.json truncated or half-written."""
    _STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, _STORE)


def all_resolved() -> dict:
    """Return the full {system_name: entry} map."""
    return _load()


def get(name: str) -> dict | None:
    return _load().get(name)


def set_resolved(name: str, fully_fss: bool = True, fully_mapped: bool = True, note: str = "") -> dict:
    data = _load()
    entry = {
        "fully_fss": bool(fully_fss),
        "fully_mapped": bool(fully_mapped),
        "note": note or "",
        "set_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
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
