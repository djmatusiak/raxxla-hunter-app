"""colonisation_plans.py — your colony build plans, one per system.

Stored in state_dir/colonisation_plans.json (user-authored, like notes.json;
never regenerated). A plan is the ordered list of sites you intend to build:

    {"system": "HIP 17966", "updated_at": "...",
     "sites": [{"uid": "a1", "facility": "coriolis", "body": "HIP 17966 3",
                "status": "plan" | "built", "name": "", "arx": false}, ...],
     "slots": {"HIP 17966 A 4": {"orbital": 2, "surface": 0}, ...},
     "slot_totals": {"orbital": 25, "surface": 30},
     "options": {...colonisation_layout.options}}

`slots` are the real build-slot counts you read off the game once claimed;
bodies without an entry fall back to colonisation_model.default_slots.

**Where it lives, and why it's careful.** Plans are hours of your decisions,
so they live in the library's ``userdata/`` folder — not ``cache/``,
which holds disposable downloads (they started there; ``_load`` copies the
old file across once and leaves it in place). Every change keeps the version
it replaces in ``colonisation_plans_history.json`` (the last ``KEEP_AUTO``
per system, plus every named snapshot, which is never pruned), so a generate,
a reorder, a restore or a delete can all be undone. The whole file is also
copied to ``backups/`` once a day (last ``KEEP_DAILY`` days). A file that
won't parse is set aside as ``*.corrupt-<time>`` rather than read as empty —
reading it as empty would let the next save overwrite every plan.

The first site is the primary port. Order matters: it's the build order the
tier points and cost escalation are walked in (colonisation_model.forecast).
"""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

from config import CFG

PLANS_DIR = CFG.userdata_dir
STORE = PLANS_DIR / "colonisation_plans.json"
# Where plans were kept before 2026-10-17 (copied across once, never deleted).
LEGACY = CFG.state_dir / "colonisation_plans.json"

KEEP_AUTO = 40      # automatic history entries kept per system
KEEP_DAILY = 30     # daily backup files kept

STATUSES = ("plan", "built")
MAX_SITES = 120


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _history_path() -> Path:
    return STORE.with_name("colonisation_plans_history.json")


def _backup_dir() -> Path:
    return STORE.parent / "backups"


def _read(path: Path) -> dict:
    """A JSON object from `path`; {} if absent. A file that won't parse is
    renamed aside (never silently treated as empty) and {} returned."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        pass
    aside = path.with_name(f"{path.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}")
    try:
        os.replace(path, aside)
    except OSError:
        pass
    return {}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def _load() -> dict:
    if not STORE.exists() and LEGACY != STORE and LEGACY.exists():
        legacy = _read(LEGACY)
        if legacy:
            _write(STORE, legacy)
    return _read(STORE)


def _daily_backup() -> None:
    if not STORE.exists():
        return
    d = _backup_dir()
    target = d / f"colonisation_plans-{time.strftime('%Y-%m-%d')}.json"
    if target.exists():
        return
    d.mkdir(parents=True, exist_ok=True)
    shutil.copy2(STORE, target)
    for old in sorted(d.glob("colonisation_plans-*.json"))[:-KEEP_DAILY]:
        try:
            old.unlink()
        except OSError:
            pass


def _save(data: dict) -> None:
    _daily_backup()
    _write(STORE, data)


# --- history ---------------------------------------------------------------

def _remember(system: str, plan: dict | None, reason: str, label: str | None = None) -> None:
    """Keep `plan` (the version about to be replaced) in the system's history."""
    if not plan:
        return
    hist = _read(_history_path())
    entries = hist.setdefault(system, [])
    entries.append({"at": _now(), "reason": reason, "label": label or None,
                    "sites": len(plan.get("sites") or []), "plan": plan})
    autos = [e for e in entries if not e.get("label")]
    for e in autos[:-KEEP_AUTO]:
        entries.remove(e)
    _write(_history_path(), hist)


def history(system: str) -> list[dict]:
    """Newest first, without the plan bodies."""
    out = [{k: e[k] for k in ("at", "reason", "label", "sites")} | {"id": i}
           for i, e in enumerate(_read(_history_path()).get(system) or [])]
    return out[::-1]


def history_entry(system: str, entry_id: int) -> dict | None:
    entries = _read(_history_path()).get(system) or []
    return entries[entry_id] if 0 <= entry_id < len(entries) else None


def snapshot(system: str, label: str) -> bool:
    """Pin the current plan under a name (never pruned)."""
    cur = get(system)
    if not cur:
        return False
    _remember(system, cur, "snapshot", label.strip()[:60] or "snapshot")
    return True


def restore(system: str, entry_id: int) -> dict | None:
    e = history_entry(system, entry_id)
    if not e:
        return None
    plan = {**e["plan"], "system": system, "updated_at": _now()}
    put(system, plan, reason=f"restoring {e.get('label') or e['at']}")
    return plan


def all_plans() -> dict:
    return _load()


def deleted_systems() -> list[str]:
    """Systems with history but no current plan — deleted, restorable."""
    current = _load()
    return sorted(k for k, v in _read(_history_path()).items() if v and k not in current)


def get(system: str) -> dict | None:
    return _load().get(system)


def export_all() -> dict:
    return {"kind": "raxxla-hunter colonisation plans", "exported_at": _now(),
            "plans": _load(), "history": _read(_history_path())}


def import_plans(doc: dict, known_facilities: set[str]) -> list[str]:
    """Bring in plans from an export (one plan or a whole file). Any plan it
    replaces is kept in history first. Returns the systems imported."""
    plans = doc.get("plans") if isinstance(doc.get("plans"), dict) else (
        {doc["system"]: doc} if doc.get("system") else None)
    if not plans:
        raise ValueError("not a colonisation plan export")
    done = []
    for system, raw in plans.items():
        plan = clean(str(system)[:120], raw, known_facilities)
        put(plan["system"], plan, reason="import")
        done.append(plan["system"])
    return done


def clean(system: str, raw: dict, known_facilities: set[str]) -> dict:
    """Validate a plan from the browser; raises ValueError on bad input."""
    sites = raw.get("sites")
    if not isinstance(sites, list) or len(sites) > MAX_SITES:
        raise ValueError("sites must be a list of at most %d entries" % MAX_SITES)
    out = []
    for i, s in enumerate(sites):
        if not isinstance(s, dict):
            raise ValueError(f"site {i} is not an object")
        fac = s.get("facility")
        if fac not in known_facilities:
            raise ValueError(f"site {i}: unknown facility {fac!r}")
        status = s.get("status") or "plan"
        if status not in STATUSES:
            raise ValueError(f"site {i}: bad status {status!r}")
        out.append({
            "uid": str(s.get("uid") or f"s{i}")[:24],
            "facility": fac,
            "body": (str(s["body"])[:120] if s.get("body") else None),
            "status": status,
            "name": str(s.get("name") or "")[:80],
            # Bought with ARX instead of hauled (Dodec only).
            "arx": bool(s.get("arx")) and fac == "dodec",
        })
    slots = {}
    for body, sl in (raw.get("slots") or {}).items():
        if not isinstance(sl, dict):
            raise ValueError(f"slots for {body!r} must be an object")
        clean_sl = {}
        for loc in ("orbital", "surface"):
            if sl.get(loc) is not None:
                try:
                    n = int(sl[loc])
                except (TypeError, ValueError):
                    raise ValueError(f"{body}: {loc} slots must be a number") from None
                if not 0 <= n <= 20:
                    raise ValueError(f"{body}: {loc} slots must be 0-20")
                clean_sl[loc] = n
        # Seen in game: this ring or belt has an asteroid site (an Asteroid
        # Base can go nowhere else; a ring alone doesn't promise one).
        if sl.get("asteroid"):
            clean_sl["asteroid"] = True
        if clean_sl:
            slots[str(body)[:120]] = clean_sl
    totals = {}
    for loc in ("orbital", "surface"):
        v = (raw.get("slot_totals") or {}).get(loc)
        if v is None or v == "":
            continue
        try:
            n = int(v)
        except (TypeError, ValueError):
            raise ValueError(f"system {loc} total must be a number") from None
        if not 0 <= n <= 200:
            raise ValueError(f"system {loc} total must be 0-200")
        totals[loc] = n
    plan = {"system": system, "sites": out, "slots": slots, "slot_totals": totals,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if isinstance(raw.get("options"), dict):
        import colonisation_layout
        plan["options"] = colonisation_layout.options(raw["options"])
    return plan


def put(system: str, plan: dict, reason: str = "edit") -> dict:
    """Save `plan`, keeping the version it replaces in history."""
    data = _load()
    _remember(system, data.get(system), reason)
    data[system] = plan
    _save(data)
    return plan


def delete(system: str) -> bool:
    """Remove a plan; it stays in history, so Restore brings it back."""
    data = _load()
    if system in data:
        _remember(system, data[system], "deleted")
        del data[system]
        _save(data)
        return True
    return False
