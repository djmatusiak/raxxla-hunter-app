"""Age-aware disk cache for external-API responses.

Replaces the six hand-written ``if exists and time.time() - mtime < TTL`` blocks
that were spread across app.py and sweep.py.

**The central rule: age never gates a read.** A cached document is always
returned, however old, together with how old it is. Callers fetch when there is
*nothing* cached, or when a user explicitly asked to refresh — never merely
because a timer expired. Age is reported to the UI so the commander decides.

Why this matters concretely: before this change, 84 of 91 cached spheres were
older than the 24h TTL and therefore invisible to the app. On a live/SSE refresh
(which is forbidden from making network calls) that meant the sweep simply gave
up — "no cached sweep, build it first" — while complete, perfectly usable data
sat on disk unread.

Timestamps live *inside* the document rather than relying on mtime, because a
backup restore, a file copy or an rsync silently rewrites mtime and would
otherwise reclassify every cached system as freshly fetched. Files written by
the older code have no envelope, so their mtime is used as a fallback.

This is the ``DocumentStore`` of the data-access RFC (issue #1) in embryo, kept
deliberately small so it can be adopted without the full gateway refactor.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

# Marks a cache file written by this module. Chosen to be something no upstream
# API would ever return as a top-level key.
_ENVELOPE_KEY = "_raxxla_cache_v1"


@dataclass(frozen=True)
class CachedDoc:
    """A cached payload plus its provenance. Returned regardless of age."""

    value: Any
    fetched_at: float          # epoch seconds
    legacy: bool = False       # True => age inferred from mtime, not recorded

    @property
    def age_seconds(self) -> float:
        return max(0.0, time.time() - self.fetched_at)

    @property
    def age_days(self) -> float:
        return self.age_seconds / 86400.0

    def is_older_than(self, seconds: float) -> bool:
        """Advisory only — for *display*. Never gate a fetch on this."""
        return self.age_seconds > seconds

    def as_meta(self) -> dict:
        """Provenance block for splicing into a JSON response."""
        return {
            "fetched_at": self.fetched_at,
            "age_seconds": round(self.age_seconds, 1),
            "age_days": round(self.age_days, 1),
            "approximate": self.legacy,
        }


def safe_key(name: str) -> str:
    """Filesystem-safe cache key. Single home for what was duplicated verbatim
    as ``_safe_cache_key`` in both app.py and sweep.py.

    A readable slug alone isn't collision-safe: punctuation collapses to
    ``_`` and names past 100 chars truncate, so two distinct system names
    (e.g. differing only in a colon vs. a slash) could map to the same file
    and silently serve one system's cached EDSM/Spansh data under another's
    name. The digest is what actually disambiguates; the slug just keeps the
    filename readable for anyone poking around the cache directory."""
    slug = re.sub(r"[^A-Za-z0-9_-]", "_", name)[:60]
    digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:12]
    return f"{slug}-{digest}"


def legacy_safe_key(name: str) -> str:
    """The pre-digest key ``safe_key()`` used to produce, kept only so a
    cache-only read can still find a document written before the digest
    suffix existed. Two distinct names can collide under this — that's
    exactly the bug ``safe_key()`` was fixed to close — so this exists
    purely as a read fallback via ``read_migrating()``, never to construct a
    *new* cache path."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)[:100]


def read(path: Path) -> CachedDoc | None:
    """Return the cached document, at ANY age, or None if absent/unreadable.

    None means "we have nothing" — never "we have something stale". That
    distinction is the whole point of this module.
    """
    try:
        if not path.exists():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None

    if isinstance(raw, dict) and isinstance(raw.get(_ENVELOPE_KEY), dict):
        env = raw[_ENVELOPE_KEY]
        try:
            fetched_at = float(env.get("fetched_at", 0.0))
        except (TypeError, ValueError):
            fetched_at = 0.0
        return CachedDoc(value=raw.get("value"), fetched_at=fetched_at)

    # Written by the pre-inversion code: no envelope. Fall back to mtime, and
    # flag the age as approximate so callers can say so.
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = 0.0
    return CachedDoc(value=raw, fetched_at=mtime, legacy=True)


def read_migrating(path: Path, legacy_path: Path, *,
                    verify: Callable[[Any], bool] | None = None) -> CachedDoc | None:
    """Read `path`; if nothing's there, check `legacy_path` (the pre-digest
    filename `safe_key()` used to produce) and migrate it forward on a hit.

    Without this, changing `safe_key()`'s output format orphans every cache
    file written before the change — a cache-only refresh would see nothing
    cached where real data sits on disk, either failing closed or making a
    network call the frugality rule forbids.

    `verify`, when given, is called with the legacy document's value before
    it's trusted. The whole reason `safe_key()` gained a digest is that the
    old slug-only key could collide between two distinct names — so a
    legacy file is not proof it belongs to *this* request, only that
    *something* was cached under that collapsed slug. If `verify` rejects
    it (or isn't given a definite answer either way), this reports the
    identity as unconfirmed rather than risk serving one system's data under
    another's name — same as a real cache miss, so the caller's existing
    "unchecked, needs an explicit fetch" path handles it.

    Migration is atomic (`write()` writes via temp-file + replace) and
    one-shot: once migrated, the legacy file is simply never read again, not
    deleted (harmless leftover, not worth a second failure mode to clean
    up). `write()` is itself best-effort and can silently no-op (read-only
    filesystem, full disk) — the legacy document is still returned in that
    case, since a failed migration must not turn a genuine cache hit into a
    reported miss."""
    doc = read(path)
    if doc is not None or legacy_path == path:
        return doc
    legacy_doc = read(legacy_path)
    if legacy_doc is None:
        return None
    if verify is not None and not verify(legacy_doc.value):
        return None
    write(path, legacy_doc.value, fetched_at=legacy_doc.fetched_at)
    return read(path) or legacy_doc


def write(path: Path, value: Any, *, fetched_at: float | None = None) -> None:
    """Store a payload with its fetch time. Best-effort; never raises."""
    doc = {
        _ENVELOPE_KEY: {"fetched_at": fetched_at if fetched_at is not None else time.time()},
        "value": value,
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(doc), encoding="utf-8")
        tmp.replace(path)          # atomic: a crash mid-write can't corrupt the cache
    except OSError:
        pass
