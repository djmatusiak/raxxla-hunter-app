"""Which copy of Hunter's code the installed app runs, and the way back.

The installed app is two things. The shell (shell.py, this file, Python and the
libraries) comes with the installer and rarely changes. Hunter's own code is a folder:
the one the installer brought, or a newer one in %LOCALAPPDATA%\\raxxla-hunter\\versions.
Updating adds a folder and starts again (updates.py), so Windows sees no new program.

A new version is on trial until its page has opened once. If it can't start, or never
gets that far twice, the version before it comes back and this one isn't offered again.

This file belongs to the shell: an update can't change it. Keep it small, and keep the
functions working for every version of the code still in use.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

SHELL = 1       # raise it when Python, a library or this file changes; version.py says which one the code needs
TRIES = 2


def _local() -> Path:
    if sys.platform.startswith("win"):
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "raxxla-hunter"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "raxxla-hunter"


FOLDER = _local() / "versions"
STATE = FOLDER / "versions.json"
BUILTIN = Path(sys._MEIPASS) / "hunter" if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
RUNNING: Path | None = None     # set by shell.py; None means started some other way, so there is nothing to switch


def about(folder: Path) -> tuple[str | None, int]:
    """The version in this folder and the shell it needs, read without running it."""
    try:
        text = (folder / "version.py").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None, 0
    version = re.search(r'^VERSION = "([\d.]+)"', text, re.M)
    shell = re.search(r"^NEEDS_SHELL = (\d+)", text, re.M)
    return version and version[1], int(shell[1]) if shell else 1


def folder(version: str) -> Path | None:
    """Where this version is, if this shell can run it."""
    for f in (BUILTIN, FOLDER / version):
        if about(f)[0] == version and about(f)[1] <= SHELL and (f / "desktop.py").is_file():
            return f
    return None


def state() -> dict:
    """What was chosen. A newer installer brings its own code, so it wins over older choices."""
    try:
        s = json.loads(STATE.read_text(encoding="utf-8"))
        if isinstance(s, dict) and s.get("builtin") == about(BUILTIN)[0]:
            return s
    except (OSError, ValueError):
        pass
    return {"use": None, "proven": True, "bad": []}


def _save(s: dict) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    new = STATE.with_suffix(".new")
    new.write_text(json.dumps({**s, "builtin": about(BUILTIN)[0]}), encoding="utf-8")
    os.replace(new, STATE)


def available() -> list[str]:
    """Versions to choose from. Not the ones that wouldn't start."""
    try:
        found = {f.name for f in FOLDER.iterdir() if f.is_dir()}
    except OSError:
        found = set()
    bad = state().get("bad", [])
    return [v for v in {about(BUILTIN)[0], *found} if v and v not in bad and folder(v)]


def use(version: str) -> None:
    """Run this version from the next start, on trial."""
    if not folder(version):
        raise ValueError(f"{version} isn't here")
    s = state()
    _save({"use": version, "back": about(RUNNING)[0] if RUNNING else None, "proven": False, "tries": 0,
           "bad": [v for v in s.get("bad", []) if v != version]})


def _go_back(s: dict) -> None:
    _save({"use": s.get("back"), "proven": True, "bad": [*s.get("bad", []), s["use"]], "failed": s["use"]})


def choose() -> Path:
    s = state()
    if s.get("use") and not s.get("proven") and s.get("tries", 0) >= TRIES:
        _go_back(s)
        s = state()
    return (folder(s["use"]) if s.get("use") else None) or BUILTIN


def trying() -> None:
    """This start counts, if the version is on trial."""
    s = state()
    if RUNNING and s.get("use") and not s.get("proven"):
        _save({**s, "tries": s.get("tries", 0) + 1})


def proven() -> None:
    """Its page opened: this version works."""
    if RUNNING and not state().get("proven"):
        _save({**state(), "proven": True})


def failed() -> bool:
    """This version couldn't start. True if there is another to go back to."""
    s = state()
    if not RUNNING or not s.get("use") or s.get("proven"):
        return False
    _go_back(s)
    return True


def seen() -> None:
    """The commander knows a version didn't start."""
    s = state()
    if s.pop("failed", None):
        _save(s)


def relaunch() -> None:
    me = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(sys.argv[0])]
    # Without this a packed app takes itself for a helper of the one that started it.
    subprocess.Popen([*me, "--restarted"], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}, close_fds=True)
