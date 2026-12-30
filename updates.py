"""Newer versions of the installed app (desktop.py).

raxxla.app/hunter-version.json names the newest version, what changed, and the size and
SHA-256 of its two downloads. The app reads that once when it opens and when you press
Check for Updates. Only an ordinary page request leaves this computer: nothing about you
or your journals.

Nothing installs until you press Update. The download must then match the size and
SHA-256 that raxxla.app gave, or it is deleted unopened. Normally it is Hunter's code, a
small zip that goes in a folder of its own before Hunter restarts (versions.py). Only when
the code needs a newer shell is it the whole installer, which starts as Hunter closes.
scripts/announce.py writes the file, and raxxla.app hands out the one in the newest release.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import threading
import zipfile
from pathlib import Path

import net_gateway
import server_control
import versions
from config import _user_cache_dir
from version import VERSION

SITE = "https://raxxla.app/hunter-version.json"
FOLDER = _user_cache_dir().parent / "updates"
AFTER = FOLDER / "installing.json"      # what was being installed when Hunter closed
MAX_BYTES = 300_000_000
MAX_NOTES = 20
MAX_NOTE = 300          # characters of each. Hunters out there cut at this, so it can't grow.
KEEP = 3        # versions to keep for going back, besides the one the installer brought

_lock = threading.Lock()
_state: dict = {"status": "idle", "found": None, "done": 0, "error": None, "updated": None}


class UpdateError(Exception):
    """Something to show the commander, in plain words."""


def _url() -> str:
    """RAXXLA_UPDATE_URL is for trying an update out, so only an address on this computer counts."""
    test = os.environ.get("RAXXLA_UPDATE_URL", "")
    return test if test and net_gateway.on_this_computer(test) else SITE


def number(version: str) -> tuple[int, ...]:
    if not isinstance(version, str) or not re.fullmatch(r"\d{1,5}(\.\d{1,5}){1,3}", version, re.ASCII):
        raise ValueError(f"not a version: {version!r}")
    return tuple(map(int, (version + ".0.0.0").split(".")[:4]))


def read(raw: bytes) -> dict:
    """The version file, checked. ValueError if it isn't one: the site answers every
    unknown address with its front page, so a web page is what a missing file looks like."""
    d = json.loads(raw)
    if not isinstance(d, dict):
        raise ValueError("not a version file")
    number(d.get("version"))
    notes = d.get("notes") or []
    if not isinstance(notes, list):
        raise ValueError("notes")
    out = {"version": d["version"], "notes": [str(n)[:MAX_NOTE] for n in notes[:MAX_NOTES]], "url": None}
    if d.get("url") is not None:        # without one there is nothing to install yet
        out.update(_file(d), kind="installer")
    code = d.get("code")
    if code is not None:
        if not isinstance(code, dict) or type(code.get("shell")) is not int:
            raise ValueError("code")
        if code["shell"] <= versions.SHELL:
            out.update(_file(code), kind="code")
    return out


def _file(d: dict) -> dict:
    url, size, sha = d.get("url"), d.get("size"), d.get("sha256")
    if not isinstance(url, str) or not (url.startswith("https://") or (_url() != SITE and net_gateway.on_this_computer(url))):
        raise ValueError("url")
    if type(size) is not int or not 0 < size <= MAX_BYTES:
        raise ValueError("size")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError("sha256")
    return {"url": url, "size": size, "sha256": sha}


def _app() -> bool:
    return bool(server_control.DESKTOP and versions.RUNNING)


def state() -> dict:
    with _lock:
        s = dict(_state)
    found = s["found"]
    return {"version": VERSION, "app": _app(), "status": s["status"], "error": s["error"],
            "updated": s["updated"], "failed": versions.state().get("failed") if _app() else None,
            "others": sorted((v for v in versions.available() if v != VERSION), key=number, reverse=True) if _app() else [],
            "percent": int(100 * s["done"] / found["size"]) if found and s["done"] else 0,
            "newer": {k: found[k] for k in ("version", "notes", "size")} if found else None}


def check() -> None:
    """Ask raxxla.app. The answer is in state()."""
    with _lock:
        if _state["status"] in ("checking", "downloading", "installing"):
            return
        _state.update(status="checking", error=None)
    found, error = None, None
    try:
        found = read(net_gateway.fetch("updates", _url(), timeout=15))
        if not found["url"] or number(found["version"]) <= number(VERSION) or found["version"] in versions.state().get("bad", []):
            found = None
    except (OSError, ValueError, http.client.HTTPException) as e:
        print(f"  [updates] check failed: {e!r}", flush=True)
        error = "Couldn't check for a newer version. Try again in a while."
    with _lock:
        _state.update(status="failed" if error else "available" if found else "newest", found=found, done=0, error=error)


def install() -> None:
    """Fetch the version check() found, make sure it is the right file, and hand over to it."""
    with _lock:
        found = _state["found"]
        if not _app():
            raise UpdateError("Only the installed app can update itself.")
        if not found or _state["status"] in ("checking", "downloading", "installing"):
            raise UpdateError("There is nothing to install right now.")
        _state.update(status="downloading", done=0, error=None)
    threading.Thread(target=_install, args=(found,), daemon=True, name="update").start()


def _install(found: dict) -> None:
    code = found["kind"] == "code"
    setup = FOLDER / (f"raxxla-hunter-{found['version']}.zip" if code else f"RaxxlaHunter-Setup-{found['version']}.exe")
    try:
        FOLDER.mkdir(parents=True, exist_ok=True)
        size, sha = net_gateway.download("updates", found["url"], setup, limit=found["size"], progress=_progress)
        if (size, sha) != (found["size"], found["sha256"]):
            raise UpdateError("The download isn't the file raxxla.app described, so it was deleted. Try again in a while.")
        AFTER.write_text(json.dumps({"version": found["version"], "notes": found["notes"]}), encoding="utf-8")
        with _lock:
            _state["status"] = "installing"
        if code:
            _unpack(setup, found["version"])
            versions.use(found["version"])
            server_control.DESKTOP.restart()
        else:
            server_control.DESKTOP.install(setup)
    except (OSError, ValueError, zipfile.BadZipFile, http.client.HTTPException, UpdateError) as e:
        print(f"  [updates] install failed: {e!r}", flush=True)
        for f in (setup, AFTER):
            _delete(f)
        with _lock:
            _state.update(status="available", done=0,
                          error=str(e) if isinstance(e, UpdateError) else "The update didn't finish. Try again.")


def _unpack(file: Path, version: str) -> None:
    """Into a folder of its own, which gets its real name only once everything is in it."""
    new, place = versions.FOLDER / f"{version}.new", versions.FOLDER / version
    shutil.rmtree(new, ignore_errors=True)
    with zipfile.ZipFile(file) as z:
        z.extractall(new)
    if versions.about(new)[0] != version:
        raise UpdateError("The download isn't the version it says it is, so nothing was changed.")
    if place.exists():
        shutil.rmtree(place)
    new.rename(place)


def use(version: str) -> None:
    """Go to another version that is still here."""
    if not _app() or version not in versions.available():
        raise UpdateError("That version isn't on this computer any more.")
    with _lock:
        if _state["status"] in ("checking", "downloading", "installing"):
            raise UpdateError("Wait for the update to finish first.")
    versions.use(version)
    server_control.DESKTOP.restart()


def _progress(done: int) -> None:
    with _lock:
        _state["done"] = done


def _delete(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass        # still open; the next start gets it


def start() -> None:
    """When the app opens: say what changed if it was just updated, tidy up, and check."""
    try:
        was = json.loads(AFTER.read_text(encoding="utf-8"))
        if was["version"] == VERSION:
            with _lock:
                _state["updated"] = {"version": VERSION, "notes": [str(n) for n in was["notes"]]}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    _delete(AFTER)
    for old in (*FOLDER.glob("RaxxlaHunter-Setup-*.exe"), *FOLDER.glob("raxxla-hunter-*.zip")):
        _delete(old)
    if _app():
        s = versions.state()
        here = [v for v in versions.available() if v != VERSION and (versions.FOLDER / v).is_dir()]
        for v in [*sorted(here, key=number, reverse=True)[KEEP - 1:], *s.get("bad", [])]:
            if v not in (VERSION, s.get("back")):
                shutil.rmtree(versions.FOLDER / v, ignore_errors=True)
    threading.Thread(target=check, daemon=True, name="update-check").start()


def seen() -> None:
    with _lock:
        _state["updated"] = None
    versions.seen()
