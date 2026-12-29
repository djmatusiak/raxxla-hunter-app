"""deposit_store.py — your saved planetary deposits, and where you drove.

One SQLite file, `deposits.db`, in the per-user config folder
(%APPDATA%\\raxxla-hunter or ~/.config/raxxla-hunter) rather than userdata/:
a deposit library is slow to rebuild, and that folder survives deleting or
re-cloning the app. Nothing here is ever uploaded.

    deposits   a named spot on a body, your verdict, your notes and its survey
    rigs       up to three calibration marks per deposit (3 is the check rig)
    shapes     the outline traced from a screenshot, in metres, as JSON
    track      where the SRV was while the app was running. MiningRefined has no
               position, so this is what credits ore to a deposit (deposit_ore.py)

Before the first change of a day the file is copied to backups/, and the last
14 copies are kept. Reading never creates the file.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import deposit_shape
from config import CFG

DIR = CFG.library_dir
KEEP_BACKUPS = 14
SCHEMA_VERSION = 4     # 2 added shapes, 3 whether a mark was made on foot, 4 survey readings
VERDICTS = ("untested", "paid", "dud")
SLOTS = (1, 2, 3)
READINGS = ("High", "Medium", "Low", "Depleted")
# What a scan and a look round tell you: free text, by how much of it fits a report.
SURVEY_TEXT = {"mineral": 60, "landing": 200, "hazards": 300, "evidence": 300}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS deposits (
    uid TEXT PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    system TEXT, body TEXT NOT NULL, radius REAL NOT NULL,
    lat REAL NOT NULL, lon REAL NOT NULL,
    name TEXT NOT NULL, location_no INTEGER, verdict TEXT NOT NULL, notes TEXT NOT NULL,
    survey TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS rigs (
    uid TEXT NOT NULL REFERENCES deposits(uid) ON DELETE CASCADE, slot INTEGER NOT NULL,
    lat REAL NOT NULL, lon REAL NOT NULL, heading REAL, at TEXT, source TEXT NOT NULL,
    locked INTEGER NOT NULL DEFAULT 0, vehicle TEXT NOT NULL DEFAULT 'srv', PRIMARY KEY (uid, slot));
CREATE TABLE IF NOT EXISTS shapes (
    uid TEXT PRIMARY KEY REFERENCES deposits(uid) ON DELETE CASCADE, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS track (
    at TEXT NOT NULL, body TEXT NOT NULL, lat REAL NOT NULL, lon REAL NOT NULL, heading REAL);
CREATE INDEX IF NOT EXISTS track_body ON track(body, at);
"""

_lock = threading.Lock()


class Locked(Exception):
    """The slot holds a locked rig; unlock it before replacing it."""


class TooNew(Exception):
    """The file was written by a newer version of the app."""


def db_path() -> Path:
    return DIR / "deposits.db"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open() -> sqlite3.Connection:
    con = sqlite3.connect(db_path(), timeout=5)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA foreign_keys = ON")
        if con.execute("PRAGMA user_version").fetchone()[0] > SCHEMA_VERSION:
            raise TooNew("it was made by a newer version of this app")
    except Exception:
        con.close()
        raise
    return con


def _backup() -> None:
    """Copy today's starting point, once a day, before anything changes it."""
    if not db_path().exists():
        return
    folder = DIR / "backups"
    target = folder / f"deposits-{_now()[:10]}.db"
    if target.exists():
        return
    folder.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    src, dst = sqlite3.connect(db_path()), sqlite3.connect(tmp)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    tmp.replace(target)
    for old in sorted(folder.glob("deposits-*.db"))[:-KEEP_BACKUPS]:
        old.unlink(missing_ok=True)


@contextmanager
def _write(backup: bool = True):
    with _lock:
        DIR.mkdir(parents=True, exist_ok=True)
        if backup:
            _backup()
        con = _open()
        try:
            con.executescript(_SCHEMA)
            if "vehicle" not in {r["name"] for r in con.execute("PRAGMA table_info(rigs)")}:
                con.execute("ALTER TABLE rigs ADD COLUMN vehicle TEXT NOT NULL DEFAULT 'srv'")
            if "survey" not in {r["name"] for r in con.execute("PRAGMA table_info(deposits)")}:
                con.execute("ALTER TABLE deposits ADD COLUMN survey TEXT NOT NULL DEFAULT '{}'")
            con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            with con:
                yield con
        finally:
            con.close()


def _rows(con, uid: str | None = None) -> list[dict]:
    where, args = ("WHERE uid = ?", (uid,)) if uid else ("", ())
    out = {}
    for r in con.execute(f"SELECT * FROM deposits {where} ORDER BY created_at DESC, uid", args):
        d = {"survey": "{}", **dict(r)}      # older files have none
        out[r["uid"]] = {**d, "survey": json.loads(d["survey"]), "rigs": {}, "shape": None}
    for r in con.execute(f"SELECT * FROM rigs {where}", args):
        if r["uid"] in out:
            rig = {"vehicle": "srv", **dict(r)}     # older files: only the Rhino could mark
            rig.pop("uid")
            rig["locked"] = bool(rig["locked"])
            out[r["uid"]]["rigs"][rig.pop("slot")] = rig
    # A version 1 file has no shapes until something is next saved to it.
    if con.execute("PRAGMA user_version").fetchone()[0] >= 2:
        for r in con.execute(f"SELECT * FROM shapes {where}", args):
            if r["uid"] in out:
                out[r["uid"]]["shape"] = json.loads(r["data"])
    return list(out.values())


def all_deposits() -> list[dict]:
    """Every saved deposit, newest first, each with `rigs` keyed by slot."""
    if not db_path().exists():
        return []
    con = _open()
    try:
        return _rows(con)
    finally:
        con.close()


def get(uid: str) -> dict | None:
    return next((d for d in all_deposits() if d["uid"] == uid), None)


def add(system: str | None, body: str, radius: float, lat: float, lon: float,
        name: str = "") -> str:
    uid, now = uuid.uuid4().hex, _now()
    with _write() as con:
        if not name:
            # The next number, not the count: deleting one must not repeat a name.
            taken = [r["name"][8:] for r in con.execute(
                "SELECT name FROM deposits WHERE body = ? AND name LIKE 'Deposit %'", (body,))]
            name = f"Deposit {max([int(t) for t in taken if t.isdecimal()], default=0) + 1}"
        con.execute("INSERT INTO deposits VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (uid, now, now, system, body, radius, lat, lon, name, None, "untested", "", "{}"))
    return uid


def _touch(con, uid: str) -> bool:
    return con.execute("UPDATE deposits SET updated_at = ? WHERE uid = ?", (_now(), uid)).rowcount > 0


def check_survey(d) -> dict:
    """The survey fields that are filled in, checked. Raises ValueError."""
    if not isinstance(d, dict):
        raise ValueError("The survey can't be read")
    out = {}
    for k in ("density", "amount"):
        if d.get(k):
            if d[k] not in READINGS:
                raise ValueError(f"A reading is one of {', '.join(READINGS)}")
            out[k] = d[k]
    for k, limit in SURVEY_TEXT.items():
        v = d.get(k) or ""
        if not isinstance(v, str) or len(v.strip()) > limit:
            raise ValueError(f"The {k} text can hold {limit} characters")
        if v.strip():
            out[k] = v.strip()
    if d.get("surveyed_on"):
        try:
            out["surveyed_on"] = datetime.strptime(d["surveyed_on"], "%Y-%m-%d").strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            raise ValueError("The survey date isn't a date") from None
    elif "density" in out or "amount" in out:
        out["surveyed_on"] = _now()[:10]
    return out


def update(uid: str, fields: dict) -> bool:
    """Change name, location_no, verdict, notes or survey; the caller validates."""
    keys = [k for k in ("name", "location_no", "verdict", "notes") if k in fields]
    with _write() as con:
        if not _touch(con, uid):
            return False
        for k in keys:
            con.execute(f"UPDATE deposits SET {k} = ? WHERE uid = ?", (fields[k], uid))
        if "survey" in fields:
            con.execute("UPDATE deposits SET survey = ? WHERE uid = ?", (json.dumps(fields["survey"]), uid))
    return True


def delete(uid: str) -> bool:
    with _write() as con:
        return con.execute("DELETE FROM deposits WHERE uid = ?", (uid,)).rowcount > 0


def set_rig(uid: str, slot: int, lat: float, lon: float, heading: float | None,
            at: str | None, source: str, vehicle: str = "srv") -> bool:
    """Put a mark in a slot, replacing an unlocked one. Raises Locked."""
    with _write() as con:
        held = con.execute("SELECT locked FROM rigs WHERE uid = ? AND slot = ?", (uid, slot)).fetchone()
        if held and held["locked"]:
            raise Locked(slot)
        if not _touch(con, uid):
            return False
        con.execute("INSERT OR REPLACE INTO rigs VALUES (?,?,?,?,?,?,?,0,?)",
                    (uid, slot, lat, lon, heading, at, source, vehicle))
    return True


def lock_rig(uid: str, slot: int, locked: bool) -> bool:
    with _write() as con:
        n = con.execute("UPDATE rigs SET locked = ? WHERE uid = ? AND slot = ?",
                        (int(locked), uid, slot)).rowcount
        if n:
            _touch(con, uid)
        return n > 0


def clear_rig(uid: str, slot: int) -> bool:
    with _write() as con:
        held = con.execute("SELECT locked FROM rigs WHERE uid = ? AND slot = ?", (uid, slot)).fetchone()
        if not held:
            return False
        if held["locked"]:
            raise Locked(slot)
        con.execute("DELETE FROM rigs WHERE uid = ? AND slot = ?", (uid, slot))
        _touch(con, uid)
        return True


def set_shape(uid: str, shape: dict | None) -> bool:
    """Save an outline, replacing the last one; None removes it."""
    with _write() as con:
        if not _touch(con, uid):
            return False
        con.execute("DELETE FROM shapes WHERE uid = ?", (uid,))
        if shape:
            con.execute("INSERT INTO shapes VALUES (?,?)", (uid, json.dumps(shape, separators=(",", ":"))))
    return True


def log_position(at: str, body: str, lat: float, lon: float, heading: float | None) -> None:
    # No daily backup for this: it would copy the file before you'd changed anything.
    with _write(backup=False) as con:
        con.execute("INSERT INTO track VALUES (?,?,?,?,?)", (at, body, lat, lon, heading))


def track() -> list[dict]:
    """Everywhere the SRV was logged on a body with a saved deposit, oldest first."""
    if not db_path().exists():
        return []
    con = _open()
    try:
        return [dict(r) for r in con.execute(
            "SELECT at, body, lat, lon FROM track WHERE body IN (SELECT body FROM deposits) ORDER BY at")]
    finally:
        con.close()


# --- moving between machines ------------------------------------------------

def export() -> dict:
    """Deposits, rigs and outlines. The track stays behind: it is long, and local."""
    return {"raxxla_deposits": SCHEMA_VERSION, "exported_at": _now(), "deposits": all_deposits()}


def _number(v, low: float, high: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
        raise ValueError("a position in the file is out of range")
    return float(v)


def _text(v, limit: int, what: str, required: bool = False) -> str:
    v = "" if v is None else v
    if not isinstance(v, str) or len(v) > limit or (required and not v.strip()):
        raise ValueError(f"bad {what} in the file")
    return v


def _check(d) -> tuple[tuple, list[tuple], dict | None]:
    if not isinstance(d, dict):
        raise ValueError("not a deposits export")
    uid = _text(d.get("uid"), 64, "id", True)
    verdict, no = d.get("verdict", "untested"), d.get("location_no")
    if verdict not in VERDICTS:
        raise ValueError("unknown verdict in the file")
    if no is not None and (isinstance(no, bool) or not isinstance(no, int) or not 1 <= no <= 999):
        raise ValueError("bad location number in the file")
    row = (uid, _text(d.get("created_at"), 20, "date", True), _text(d.get("updated_at"), 20, "date", True),
           _text(d.get("system"), 200, "system") or None, _text(d.get("body"), 200, "body", True),
           _number(d.get("radius"), 1, 1e9), _number(d.get("lat"), -90, 90),
           _number(d.get("lon"), -180, 180), _text(d.get("name"), 80, "name", True), no, verdict,
           _text(d.get("notes"), 4000, "notes"), json.dumps(check_survey(d.get("survey") or {})))
    rigs = d.get("rigs") or {}
    if not isinstance(rigs, dict):
        raise ValueError("bad rigs in the file")
    out = []
    for slot, r in rigs.items():
        if str(slot) not in {str(s) for s in SLOTS} or not isinstance(r, dict):
            raise ValueError("bad rigs in the file")
        heading = r.get("heading")
        out.append((uid, int(slot), _number(r.get("lat"), -90, 90), _number(r.get("lon"), -180, 180),
                    None if heading is None else _number(heading, 0, 360),
                    _text(r.get("at"), 20, "date") or None,
                    "f10" if r.get("source") == "f10" else "live", int(bool(r.get("locked"))),
                    "foot" if r.get("vehicle") == "foot" else "srv"))
    shape = d.get("shape")
    return row, out, deposit_shape.check_import(shape) if shape is not None else None


def import_(payload) -> dict:
    """Merge an export. New deposits are added, a newer copy of one you have
    replaces it, an older one is skipped. Nothing is ever deleted. The whole
    file is checked first, so a bad one changes nothing."""
    if (not isinstance(payload, dict) or payload.get("raxxla_deposits") not in range(1, SCHEMA_VERSION + 1)
            or not isinstance(payload.get("deposits"), list)):
        raise ValueError("not a deposits export from this version of the app")
    checked = [_check(d) for d in payload["deposits"]]
    done = {"added": 0, "updated": 0, "skipped": 0}
    with _write() as con:
        for row, rigs, shape in checked:
            have = con.execute("SELECT updated_at FROM deposits WHERE uid = ?", (row[0],)).fetchone()
            if have and have["updated_at"] >= row[2]:
                done["skipped"] += 1
                continue
            con.execute("DELETE FROM deposits WHERE uid = ?", (row[0],))
            con.execute("INSERT INTO deposits VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", row)
            con.executemany("INSERT INTO rigs VALUES (?,?,?,?,?,?,?,?,?)", rigs)
            if shape:
                con.execute("INSERT INTO shapes VALUES (?,?)", (row[0], json.dumps(shape)))
            done["updated" if have else "added"] += 1
    return done
