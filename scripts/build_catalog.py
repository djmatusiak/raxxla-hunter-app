#!/usr/bin/env python3
"""
Build / update data/catalog.db by running every import_*.py in order.

catalog.db is not tracked in git — it's a local SQLite catalog, not a
network cache, but every import script's own sync() is additive (ON
CONFLICT DO NOTHING / DO UPDATE, never touching `visited`), so there are
two honest ways to run it:

    update()  — non-destructive. Keeps the existing file (and everything on
                it) and re-fetches each source live, merging in anything new.
                Safe to run any time; nothing existing is ever reset.
    rebuild() — clean-slate. Deletes catalog.db first, then does the same
                fetch-and-merge into nothing. Runs automatically on server
                start when the file is missing (see app.py's __main__), or
                on demand from Settings > Canonn/GEC catalog > Rebuild.

A source that fails is named in catalog.db.building, and finish() tries just that
one again at the next start.

Usage:
    python3 scripts/build_catalog.py            # rebuild (clean slate)
    python3 scripts/build_catalog.py --update    # update (keep existing)
"""

import sys
import threading
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from config import CFG, plain_output  # noqa: E402

CATALOG_DB = CFG.catalog_db
_building = threading.Lock()

# Order matters: import_canonn_beacons seeds community-known tourist beacons
# before extract_beacons reconciles them against (and adds to them from)
# your own journals.
_STEPS = [
    "import_guardian_ruins",
    "import_thargoid_sites",
    "import_canonn_beacons",
    "import_gec_sites",
    "import_ggg_catalog",
    "extract_beacons",
]


class SourcesFailed(RuntimeError):
    def __init__(self, steps: list[str]):
        super().__init__(f"these sources failed: {', '.join(steps)}. The rest were "
                         "imported; use Update in Settings to try again.")
        self.steps = steps


def unfinished() -> bool:
    """No catalogue yet, the app was closed halfway through building one, or a source failed."""
    return not CATALOG_DB.exists() or _flag().exists()


def _flag() -> Path:
    return CATALOG_DB.with_name(CATALOG_DB.name + ".building")


def _run_steps(refresh: bool, steps: list[str] | None = None) -> None:
    """Run every importer in order. `refresh` forces each one past its own
    JSON/CSV cache to re-download from its live source — otherwise a script
    would silently reuse whatever raw dump is already sitting in data/.

    One source being down doesn't stop the rest: importers sys.exit() on a
    failed download, which would otherwise take the whole server down at first
    start. Whatever failed is named in the RuntimeError raised at the end."""
    if not _building.acquire(blocking=False):
        raise RuntimeError("the catalogue is already being built; try again in a minute")
    saved_argv = sys.argv
    failed = []
    try:
        for name in _STEPS if steps is None else steps:
            print(f"\n--- {name} ---")
            sys.argv = [name, "--refresh"] if refresh else [name]
            try:
                if __import__(name).main():
                    failed.append(name)
            except (Exception, SystemExit) as e:
                print(f"{name} failed: {e!r}")
                failed.append(name)
    finally:
        sys.argv = saved_argv
        _building.release()
    if failed:
        raise SourcesFailed(failed)


def _require_network() -> None:
    """Checked before anything is deleted, so an offline rebuild loses nothing."""
    if not CFG.network_enabled:
        raise RuntimeError("the network is switched off in your config (network_enabled = false)")


def rebuild() -> int:
    _require_network()
    if _building.locked():
        raise RuntimeError("the catalogue is already being built; try again in a minute")
    if CATALOG_DB.exists():
        print(f"Removing existing {CATALOG_DB}")
        CATALOG_DB.unlink()
    CATALOG_DB.parent.mkdir(parents=True, exist_ok=True)
    _flag().touch()
    _import()
    print(f"\ncatalog.db rebuilt at {CATALOG_DB}")
    return 0


def _import(steps: list[str] | None = None) -> None:
    try:
        _run_steps(refresh=True, steps=steps)
    except SourcesFailed as e:
        _flag().write_text("\n".join(e.steps), encoding="utf-8")
        raise
    _flag().unlink(missing_ok=True)


def finish() -> None:
    """At a start: build the catalogue, or fetch what failed last time."""
    left = _flag().read_text(encoding="utf-8").split() if CATALOG_DB.exists() and _flag().exists() else []
    left = [s for s in _STEPS if s in left]
    if not left:
        rebuild()
        return
    _require_network()
    _import(left)


def update() -> int:
    _require_network()
    _import()
    print(f"\ncatalog.db updated at {CATALOG_DB}")
    return 0


if __name__ == "__main__":
    plain_output()
    raise SystemExit(update() if "--update" in sys.argv else rebuild())
