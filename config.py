"""Per-install configuration — everything that differs between machines.

Until now every path was hard-coded to one Linux/Proton install, so handing the
app to anyone else meant editing source. This module is the single place those
values come from.

Resolution order, lowest precedence first:

    1. bundled defaults        (paths relative to this file)
    2. platform auto-detect    (finds your Elite install; see `detect_journal_dir`)
    3. config.toml             (app dir, then $XDG_CONFIG_HOME/raxxla-hunter/)
    4. the game folder picked in the app
    5. RAXXLA_* env vars

Nothing here reads the network or the journals; importing it is free. Failure to
locate the game is **not** an error — `journal_dir` simply won't exist, and the
UI reports that rather than crashing, so a new user sees a diagnostic instead of
a traceback.
"""

from __future__ import annotations

import json
import os
import sys
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent

# Elite Dangerous' Steam app id — used to find the Proton prefix.
ELITE_STEAM_APPID = "359320"

_SAVED_GAMES_TAIL = Path("Saved Games/Frontier Developments/Elite Dangerous")
_APPDATA_TAIL = Path("AppData/Local/Frontier Developments/Elite Dangerous")
_PROTON_TAIL = Path(f"steamapps/compatdata/{ELITE_STEAM_APPID}/pfx/drive_c/users/steamuser")


# --------------------------------------------------------------------------
# Platform detection
# --------------------------------------------------------------------------

def _steam_libraries() -> list[Path]:
    """Every Steam library root on this machine.

    Reads ``libraryfolders.vdf`` rather than assuming the default location —
    Elite is frequently installed to a secondary drive.
    """
    roots: list[Path] = []
    candidates = [
        Path.home() / ".steam/steam",
        Path.home() / ".local/share/Steam",
        Path.home() / ".var/app/com.valvesoftware.Steam/data/Steam",  # flatpak
        Path("C:/Program Files (x86)/Steam"),
    ]
    for base in candidates:
        vdf = base / "steamapps/libraryfolders.vdf"
        if not vdf.exists():
            continue
        roots.append(base)
        try:
            text = vdf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # Minimal VDF scrape: every quoted "path" value. Avoids a vdf dependency.
        for line in text.splitlines():
            if '"path"' in line:
                parts = line.split('"')
                if len(parts) >= 4:
                    roots.append(Path(parts[3]))
    seen, out = set(), []
    for r in roots:
        if str(r) not in seen:
            seen.add(str(r))
            out.append(r)
    return out


def _moved_saved_games() -> Path | None:
    """Saved Games when it has been moved to another drive; Windows keeps the place here."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
            value = winreg.QueryValueEx(key, "{4C5C32FF-BB9D-43B0-B5B4-2D72E54EAAA4}")[0]
    except (ImportError, OSError):
        return None
    return Path(os.path.expandvars(value))


def detect_journal_dir() -> Path | None:
    """Locate the Elite journal directory for this platform, or None."""
    if sys.platform.startswith("win"):
        moved = _moved_saved_games()
        found = [moved / _SAVED_GAMES_TAIL.relative_to("Saved Games")] if moved else []
        found.append(Path(os.environ.get("USERPROFILE", Path.home())) / _SAVED_GAMES_TAIL)
        return next((p for p in found if p.exists()), None)
    # Linux / Steam Deck / macOS-via-Proton: search every Steam library.
    for lib in _steam_libraries():
        p = lib / _PROTON_TAIL / _SAVED_GAMES_TAIL
        if p.exists():
            return p
    return None


def detect_visited_cache_dir() -> Path | None:
    """Locate VisitedStarsCache.dat's parent tree.

    A *different* subtree from the journals — Local AppData, not Saved Games —
    so it is resolved independently and may legitimately be absent while the
    journals are present.
    """
    if sys.platform.startswith("win"):
        p = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Frontier Developments/Elite Dangerous"
        return p if p.exists() else None
    for lib in _steam_libraries():
        p = lib / _PROTON_TAIL / _APPDATA_TAIL
        if p.exists():
            return p
    return None


def detect_screenshots_dir() -> Path | None:
    """Where F10 writes its pictures. Steam's own F12 shots go elsewhere."""
    tail = Path("Pictures/Frontier Developments/Elite Dangerous")
    if sys.platform.startswith("win"):
        home = Path(os.environ.get("USERPROFILE", Path.home()))
        roots = [home, home / "OneDrive"]
        if os.environ.get("OneDrive"):
            roots.append(Path(os.environ["OneDrive"]))
    else:
        roots = [lib / _PROTON_TAIL for lib in _steam_libraries()]
    return next((r / tail for r in roots if (r / tail).is_dir()), None)


def _user_config_dir() -> Path:
    if sys.platform.startswith("win"):
        return Path(os.environ.get("APPDATA", Path.home())) / "raxxla-hunter"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else Path.home() / ".config") / "raxxla-hunter"


def _user_cache_dir() -> Path:
    """Downloads that can be fetched again. Local, so Windows never syncs them."""
    if sys.platform.startswith("win"):
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "raxxla-hunter" / "cache"
    xdg = os.environ.get("XDG_CACHE_HOME")
    return (Path(xdg) if xdg else Path.home() / ".cache") / "raxxla-hunter" / "cache"


def places(library: Path) -> dict[str, Path]:
    """Where your own files go inside the library, unless the config says otherwise."""
    return {"state_dir": library / "state", "routes_dir": library / "routes",
            "visited_csv": library / "visited_cache.csv", "catalog_db": library / "catalog.db"}


# --------------------------------------------------------------------------
# The game folder you picked in the app
# --------------------------------------------------------------------------

def _picked_file() -> Path:
    return _user_config_dir() / "journal_folder.json"


def picked_journal_dir() -> Path | None:
    try:
        return Path(json.loads(_picked_file().read_text(encoding="utf-8"))["journal_dir"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def pick_journal_dir(path: Path | None) -> None:
    """Remember a folder, or None to go back to finding it."""
    f = _picked_file()
    if path is None:
        f.unlink(missing_ok=True)
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"journal_dir": str(path)}), encoding="utf-8")
    os.replace(tmp, f)


def journals_in(folder: Path) -> Path | None:
    """The folder with the journals: this one, or the game's own folder somewhere under it."""
    for tail in ("", "Elite Dangerous", "Frontier Developments/Elite Dangerous", _SAVED_GAMES_TAIL):
        try:
            if next((folder / tail).glob("Journal.*.log"), None):
                return folder / tail
        except OSError:
            continue
    return None


def plain_output() -> None:
    """Never let a print stop the app. Sent to a log on Windows, output uses an old
    code page, and the first arrow or accented name in it raised and ended the start."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class ProviderConfig:
    """One external data source. Selection is configuration, not code."""
    name: str
    enabled: bool = True
    api_key: str | None = None


@dataclass(frozen=True)
class Config:
    # --- game data (machine-specific) ---
    journal_dir: Path | None = None
    visited_cache_dir: Path | None = None
    screenshots_dir: Path | None = None        # F10 shots; None => auto-detect

    # --- app data ---
    data_dir: Path = APP_DIR / "data"          # ships with the app, never written
    vendor_dir: Path = APP_DIR / "vendor"
    cache_dir: Path = field(default_factory=lambda: _user_cache_dir() / "edsm")
    library_dir: Path = field(default_factory=_user_config_dir)  # yours; outlives the app
    state_dir: Path | None = None              # notes, contacts; these four sit in the
    routes_dir: Path | None = None             # library unless set, see places()
    visited_csv: Path | None = None
    catalog_db: Path | None = None

    # --- identity ---
    commander: str | None = None               # None => infer from journals

    # --- behaviour ---
    host: str = "127.0.0.1"
    port: int = 8765
    network_enabled: bool = True               # global kill switch
    stale_after_days: float = 1.0              # DISPLAY ONLY — never triggers a fetch
    auto_stop_idle_minutes: float = 2.0        # 0 disables; see app.py's idle watchdog
    providers: tuple[ProviderConfig, ...] = (
        ProviderConfig("edsm"), ProviderConfig("spansh"),
    )

    # --- provenance, for the diagnostic view ---
    source: str = "defaults"                   # where the config came from

    @property
    def userdata_dir(self) -> Path:
        """What you typed in: plans, notes, marked pictures."""
        return self.library_dir / "userdata"

    def provider(self, name: str) -> ProviderConfig | None:
        for p in self.providers:
            if p.name == name:
                return p
        return None

    def provider_enabled(self, name: str) -> bool:
        """A provider must be both configured-enabled and globally permitted."""
        p = self.provider(name)
        return bool(self.network_enabled and p and p.enabled)

    def describe(self) -> dict:
        """Serialisable summary for a first-run diagnostic."""
        def s(p): return str(p) if p is not None else None
        return {
            "source": self.source,
            "journal_dir": s(self.journal_dir),
            "journal_dir_exists": bool(self.journal_dir and self.journal_dir.exists()),
            "visited_cache_dir": s(self.visited_cache_dir),
            "visited_cache_dir_exists": bool(
                self.visited_cache_dir and self.visited_cache_dir.exists()),
            "screenshots_dir": s(self.screenshots_dir),
            "data_dir": s(self.data_dir),
            "cache_dir": s(self.cache_dir),
            "library_dir": s(self.library_dir),
            "commander": self.commander,
            "network_enabled": self.network_enabled,
            "stale_after_days": self.stale_after_days,
            "providers": [
                {"name": p.name, "enabled": p.enabled, "has_key": bool(p.api_key)}
                for p in self.providers
            ],
        }


def check_assets(cfg: Config | None = None) -> list[dict]:
    """Report which bundled assets and game paths are present.

    Every one of these already degrades gracefully when missing — procgen falls
    back to no name generation, the Canonn lookups return empty. That silence is
    the problem: a user with a partial clone sees features quietly do nothing and
    has no idea why. This turns each into a named, reportable state.

    `required` means the app is not useful without it; the rest reduce features.
    """
    cfg = cfg or CFG
    checks = [
        ("journal_dir", cfg.journal_dir, True, True,
         "Elite journal directory — the app's primary input"),
        ("visited_cache_dir", cfg.visited_cache_dir, True, False,
         "VisitedStarsCache.dat tree — recovers systems your journals never saw"),
        ("catalog_db", cfg.catalog_db, False, False,
         "Canonn/GEC POI catalogue — without it, POI badges and POI routing are empty"),
        ("id64_names", cfg.data_dir / "id64_names.json", False, False,
         "id64 → name map — without it, journal-less systems fall back to generated names"),
        ("vendor_edts", cfg.vendor_dir / "edtslib", False, False,
         "Vendored EDTS — without it, procedural name generation is disabled"),
        ("routes_dir", cfg.routes_dir, True, False,
         "Drop Spansh plotter exports here for the Routes tab"),
    ]
    out = []
    for name, path, is_dir, required, why in checks:
        present = bool(path and (path.is_dir() if is_dir else path.exists()))
        out.append({
            "name": name,
            "path": str(path) if path else None,
            "present": present,
            "required": required,
            "why": why,
        })
    return out


def config_paths() -> list[Path]:
    """Candidate config.toml locations, highest precedence last."""
    return [APP_DIR / "config.toml", _user_config_dir() / "config.toml"]


def _apply_toml(cfg: Config, path: Path) -> Config:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return cfg

    over: dict = {}
    paths = raw.get("paths", {})
    for key in ("journal_dir", "visited_cache_dir", "screenshots_dir", "data_dir", "cache_dir",
                "state_dir", "routes_dir", "vendor_dir", "visited_csv", "library_dir", "catalog_db"):
        if key in paths:
            over[key] = Path(paths[key]).expanduser()

    for key in ("commander", "host"):
        if key in raw:
            over[key] = raw[key]
    if "port" in raw:
        over["port"] = int(raw["port"])
    if "network_enabled" in raw:
        over["network_enabled"] = bool(raw["network_enabled"])
    if "stale_after_days" in raw:
        over["stale_after_days"] = float(raw["stale_after_days"])
    if "auto_stop_idle_minutes" in raw:
        over["auto_stop_idle_minutes"] = float(raw["auto_stop_idle_minutes"])

    provs = raw.get("providers")
    if isinstance(provs, dict):
        built = []
        for name, body in provs.items():
            body = body if isinstance(body, dict) else {}
            key = body.get("api_key")
            # Allow "$ENVVAR" so keys can live outside the config file.
            if isinstance(key, str) and key.startswith("$"):
                key = os.environ.get(key[1:])
            built.append(ProviderConfig(
                name=name, enabled=bool(body.get("enabled", True)), api_key=key))
        if built:       # the ones the file doesn't name stay as they were
            named = {p.name for p in built}
            over["providers"] = (*(p for p in cfg.providers if p.name not in named), *built)

    over["source"] = str(path)
    return replace(cfg, **over)


def _apply_env(cfg: Config, env: dict) -> Config:
    """RAXXLA_* overrides — highest precedence, handy for tests and one-offs."""
    over: dict = {}
    mapping = {
        "RAXXLA_JOURNAL_DIR": "journal_dir",
        "RAXXLA_VISITED_CACHE_DIR": "visited_cache_dir",
        "RAXXLA_SCREENSHOTS_DIR": "screenshots_dir",
        "RAXXLA_DATA_DIR": "data_dir",
        "RAXXLA_CACHE_DIR": "cache_dir",
        "RAXXLA_STATE_DIR": "state_dir",
        "RAXXLA_ROUTES_DIR": "routes_dir",
        "RAXXLA_VENDOR_DIR": "vendor_dir",
        "RAXXLA_VISITED_CSV": "visited_csv",
        "RAXXLA_LIBRARY_DIR": "library_dir",
        "RAXXLA_CATALOG_DB": "catalog_db",
    }
    for var, key in mapping.items():
        if env.get(var):
            over[key] = Path(env[var]).expanduser()
    if env.get("RAXXLA_COMMANDER"):
        over["commander"] = env["RAXXLA_COMMANDER"]
    if env.get("RAXXLA_PORT"):
        try:
            over["port"] = int(env["RAXXLA_PORT"])
        except ValueError:
            pass
    if env.get("RAXXLA_OFFLINE"):
        over["network_enabled"] = env["RAXXLA_OFFLINE"] not in ("1", "true", "True")
    if over:
        over["source"] = cfg.source + " + env"
    return replace(cfg, **over) if over else cfg


def load(env: dict | None = None, config_file: Path | None = None) -> Config:
    """Build the effective config. Never raises; a missing game install just
    leaves `journal_dir` unset so the UI can say so."""
    env = os.environ if env is None else env

    cfg = Config()
    detected_j = detect_journal_dir()
    detected_v = detect_visited_cache_dir()
    if detected_j or detected_v:
        cfg = replace(cfg, journal_dir=detected_j, visited_cache_dir=detected_v,
                      source="auto-detected")

    for path in ([config_file] if config_file else config_paths()):
        if path and path.exists():
            cfg = _apply_toml(cfg, path)

    # What you picked in the app beats a file, or the button would seem to do nothing.
    if config_file is None and (picked := picked_journal_dir()):
        cfg = replace(cfg, journal_dir=picked, source=cfg.source + " + picked in the app")

    cfg = _apply_env(cfg, env)
    return replace(cfg, **{k: v for k, v in places(cfg.library_dir).items() if getattr(cfg, k) is None})


# The process-wide effective config. Modules read their paths from this at
# import time; tests override the individual module constants instead.
CFG = load()
