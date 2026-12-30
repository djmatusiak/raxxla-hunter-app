"""Shared test scaffolding.

Two rules everything here exists to enforce:

1. **No test may touch the network.** `no_network()` replaces `urllib.request.urlopen`
   with something that records the attempt and raises. "This path is frugal" then
   becomes an assertion instead of a code-review convention.
2. **No test may touch the real cache or journals.** `isolated_app()` redirects every
   `CACHE_DIR` to a temp directory and injects a fixture model in place of
   `parse_all()`. A write-path test once clobbered a real cached sphere; that must
   not be possible from here.

Stdlib only — no pytest — so the suite runs anywhere `python3` does, including on a
squadmate's machine with nothing installed.
"""

from __future__ import annotations

import contextlib
import tempfile
import urllib.request
from pathlib import Path


# --------------------------------------------------------------------------
# Network
# --------------------------------------------------------------------------

class NetworkAttempted(AssertionError):
    """Raised when code under test tries to open a socket."""


@contextlib.contextmanager
def no_network():
    """Forbid all network access; yields the list of attempted URLs.

    Assert the list is empty to prove a path stayed offline.
    """
    attempts: list[str] = []
    real = urllib.request.urlopen

    def forbidden(req, *a, **kw):
        url = getattr(req, "full_url", None) or str(req)
        attempts.append(url)
        raise NetworkAttempted(url)

    urllib.request.urlopen = forbidden
    try:
        yield attempts
    finally:
        urllib.request.urlopen = real


@contextlib.contextmanager
def fake_network(payload: bytes = b"[]"):
    """Allow 'network' calls but serve a canned body; yields attempted URLs.

    Used to prove the *positive* direction — that an explicit fetch really does
    reach out — without contacting EDSM or Spansh.
    """
    attempts: list[str] = []
    real = urllib.request.urlopen

    class _Resp:
        def read(self):
            return payload

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def spy(req, *a, **kw):
        attempts.append(getattr(req, "full_url", None) or str(req))
        return _Resp()

    urllib.request.urlopen = spy
    try:
        yield attempts
    finally:
        urllib.request.urlopen = real


# --------------------------------------------------------------------------
# App isolation
# --------------------------------------------------------------------------

def system_record(name: str, **over) -> dict:
    """A system record with every key the app reads, so route handlers don't
    KeyError on a partial fixture."""
    rec = {
        "name": name, "system_address": None, "star_pos": [0.0, 0.0, 0.0],
        "dist_from_sol": 0.0, "visits": 1, "first_seen": None, "last_seen": None,
        "honked": False, "fully_fss": False, "honk_progress": None,
        "fss_progress": None, "body_count": None, "scanned_bodies": [],
        "bodies": {}, "star_types": {}, "rare_planets": {}, "signals": [],
        "codex": [], "barycentres": [], "investigated_uss": [],
        "unresolved_uss": 0, "alien_materials": [], "surface_pois": [],
        "neutron_count": 0, "black_hole_count": 0, "earthlike_count": 0,
        "ammonia_count": 0, "bio_total": 0, "bio_analysed": 0,
        "missed_biology_count": 0, "first_discovery": None,
        "first_disc_bodies": 0, "first_mapped_bodies": 0,
        "in_journals": True, "in_visited_cache": False, "in_dump": False,
        "cache_only": False, "generated_name": False, "ha_likely": False,
        "manually_resolved": False, "resolution": None,
    }
    rec.update(over)
    return rec


def fixture_model(systems: dict | None = None) -> dict:
    """A minimal but complete parsed-journal model."""
    systems = systems if systems is not None else {"Sol": system_record("Sol")}
    return {
        "systems": systems, "jumps": [], "survey_gaps": [], "codex_entries": [],
        "sessions": [], "sales": [], "statistics": {}, "ranks": {},
        "rank_progress": {}, "commander": "TESTCMDR", "credits": 0,
        "login": {"commander": "Testcmdr", "squadron": None},
        "current_system": next(iter(systems), None), "carrier": None,
        "missed_biology": [], "event_counts": {}, "journal_files": [],
        "cache_systems_added": 0,
    }


@contextlib.contextmanager
def isolated_app(model: dict | None = None):
    """Yield a Flask test client whose cache dir is a throwaway temp directory
    and whose journal model is a fixture. Never reads or writes real data."""
    import app as app_mod
    import avatar as avatar_mod
    import body_notes as body_notes_mod
    import canonn_codex as canonn_codex_mod
    import colonisation_architect as col_arch_mod
    import colonisation_markets as col_markets_mod
    import colonisation_plans as col_plans_mod
    import colonisation_stock as col_stock_mod
    import contact_store as contact_mod
    import deposit_store as deposit_mod
    import lighthouse as lighthouse_mod
    import marked_pictures as pictures_mod
    import sweep as sweep_mod
    import unrecorded as unrecorded_mod

    # EVERY module that owns a cache directory must be redirected, not just the
    # ones a given test happens to touch. A write-path test once overwrote a real
    # 469-system cached sphere because stubbing the network was mistaken for
    # isolation; and a read-path test went non-deterministic the moment the
    # commander's own clicks populated cache/canonn. If you add a module with a
    # CACHE_DIR, add it here.
    tmp = Path(tempfile.mkdtemp(prefix="rh-test-"))
    saved = (app_mod.CACHE_DIR, sweep_mod.CACHE_DIR,
             canonn_codex_mod.CACHE_DIR, app_mod._cache["data"])
    # User-authored state and the game's live Cargo.json too.
    saved_state = (col_plans_mod.STORE, col_stock_mod.STORE, app_mod.CARGO_JSON_DIR, app_mod._stale,
                   col_plans_mod.LEGACY, col_stock_mod.LEGACY, col_markets_mod.STORE, col_arch_mod.STORE, unrecorded_mod.STORE)
    saved_deposit_dir = deposit_mod.DIR
    saved_link, lighthouse_mod.STORE = lighthouse_mod.STORE, tmp / "library" / "lighthouse.json"
    saved_contacts, contact_mod._STORE = contact_mod._STORE, tmp / "state" / "contacts.json"
    saved_avatar, avatar_mod.STORE = avatar_mod.STORE, tmp / "library" / "avatar.png"
    saved_pictures, pictures_mod.DIR = pictures_mod.DIR, tmp / "userdata" / "marked_pictures"
    saved_body_notes, body_notes_mod.STORE = body_notes_mod.STORE, tmp / "userdata" / "body_notes.json"
    deposit_mod.DIR = tmp / "library"
    saved_shots_dir, app_mod.SCREENSHOTS_DIR = app_mod.SCREENSHOTS_DIR, tmp / "shots"
    app_mod._stale = None
    unrecorded_mod.STORE = tmp / "userdata" / "unrecorded_ledger.json"
    col_arch_mod.STORE = tmp / "userdata" / "colonisation_architect.json"
    col_markets_mod.STORE = tmp / "userdata" / "colonisation_markets.json"
    col_plans_mod.STORE = tmp / "userdata" / "colonisation_plans.json"
    col_stock_mod.STORE = tmp / "userdata" / "colonisation_stock.json"
    col_plans_mod.LEGACY = tmp / "legacy_plans.json"
    col_stock_mod.LEGACY = tmp / "legacy_stock.json"
    app_mod.CARGO_JSON_DIR = tmp
    app_mod.CACHE_DIR = tmp
    sweep_mod.CACHE_DIR = tmp
    canonn_codex_mod.CACHE_DIR = tmp / "canonn"
    app_mod._cache["data"] = model if model is not None else fixture_model()
    try:
        yield app_mod.app.test_client(), tmp
    finally:
        (app_mod.CACHE_DIR, sweep_mod.CACHE_DIR,
         canonn_codex_mod.CACHE_DIR, app_mod._cache["data"]) = saved
        (col_plans_mod.STORE, col_stock_mod.STORE, app_mod.CARGO_JSON_DIR, app_mod._stale,
         col_plans_mod.LEGACY, col_stock_mod.LEGACY, col_markets_mod.STORE, col_arch_mod.STORE,
         unrecorded_mod.STORE) = saved_state
        deposit_mod.DIR = saved_deposit_dir
        lighthouse_mod.STORE = saved_link
        contact_mod._STORE = saved_contacts
        avatar_mod.STORE = saved_avatar
        body_notes_mod.STORE = saved_body_notes
        pictures_mod.DIR = saved_pictures
        app_mod.SCREENSHOTS_DIR = saved_shots_dir


def needs(table: str):
    """Skip a test that looks at community data this catalogue doesn't have. A fresh copy of the
    code has no catalogue at all, and the one the app ships with leaves out the edGGG list."""
    import functools, sqlite3, unittest
    import canonn

    def there() -> bool:
        if not canonn.CATALOG_DB.exists():
            return False
        conn = sqlite3.connect(f"file:{canonn.CATALOG_DB}?mode=ro", uri=True)
        try:
            return conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() is not None
        except sqlite3.OperationalError:
            return False
        finally:
            conn.close()

    def wrap(test):
        @functools.wraps(test)
        def run(self, *a, **k):
            if not there():
                raise unittest.SkipTest(f"no {table} in this catalogue")
            return test(self, *a, **k)
        return run
    return wrap
