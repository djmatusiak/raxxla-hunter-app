"""Your saves, kept away from the program.

Plans, notes, contacts, routes and the catalogue used to sit in folders beside the
code, so replacing the app would have taken them with it. They now live in the
library folder (%APPDATA%\\raxxla-hunter or ~/.config/raxxla-hunter), next to the
deposits, and downloads that can be fetched again live in the cache folder.

`bring_over()` copies an older install's files across, once, before the app reads
anything. It copies and never moves or overwrites: the old folders stay exactly as
they were, as a backup. `seed_catalog()` puts the catalogue that ships with a
packaged app in place, so the first start doesn't wait for a download.
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import config

MARKER = "brought_over.json"


def _copy(src: Path, dst: Path) -> bool:
    """Copy one file unless something is already there. Whole or not at all."""
    if dst.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".copying")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)
    return True


def _files(folder: Path, pattern: str) -> list[Path]:
    return sorted(p for p in folder.glob(pattern) if p.is_file() and p.name != ".gitkeep") if folder.is_dir() else []


def bring_over(cfg: config.Config, app_dir: Path = config.APP_DIR) -> int:
    """Copy saves from beside the code into the library. Returns how many files.

    Raises OSError if one of your own files can't be copied: starting anyway would
    show empty plans and then save over the gap. A cached download that can't be
    copied is skipped, since it can be fetched again.
    """
    marker = cfg.library_dir / MARKER
    if marker.exists():
        return 0
    usual = config.places(cfg.library_dir)
    jobs = [(p, cfg.userdata_dir / p.relative_to(app_dir / "userdata")) for p in _files(app_dir / "userdata", "**/*")]
    # A folder you chose yourself in config.toml is already where you want it.
    if cfg.state_dir == usual["state_dir"]:
        jobs += [(p, cfg.state_dir / p.name) for p in _files(app_dir / "cache", "*.json")]
    if cfg.routes_dir == usual["routes_dir"]:
        jobs += [(p, cfg.routes_dir / p.name) for p in _files(app_dir / "spanshRoutes", "*")]
    if cfg.visited_csv == usual["visited_csv"]:
        jobs += [(p, cfg.visited_csv) for p in _files(app_dir, "visited_cache.csv")]
    if cfg.catalog_db == usual["catalog_db"]:
        jobs += [(p, cfg.catalog_db) for p in _files(cfg.data_dir, "catalog.db")]
    jobs += [(p, cfg.library_dir / p.name) for p in _files(app_dir, "avatar.png")]

    copied = sum(_copy(src, dst) for src, dst in jobs)
    if cfg.cache_dir == config.Config().cache_dir:
        for name in ("edsm", "canonn"):
            for src in _files(app_dir / "cache" / name, "**/*"):
                try:
                    copied += _copy(src, cfg.cache_dir.parent / name / src.relative_to(app_dir / "cache" / name))
                except OSError:
                    pass
    if copied:   # a packaged app has nothing beside it, and must not close the door on a later copy
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"from": str(app_dir), "files": copied,
                                      "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}), encoding="utf-8")
    return copied


def seed_catalog(cfg: config.Config) -> bool:
    """Start from the catalogue that ships with a packaged app, if there is one."""
    seed = cfg.data_dir / "catalog_seed.db"
    return seed.is_file() and _copy(seed, cfg.catalog_db)
