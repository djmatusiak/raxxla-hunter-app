"""Single choke point for every live network call this app makes (EDSM,
Spansh, Canonn, Lighthouse). Every call site already decides correctly *whether* a
request is allowed — cache-first, explicit-fetch-only, [[api-frugality]] — and
that logic stays exactly where it is, per provider, because it differs by
endpoint. What was duplicated at every call site instead was the raw
``urlopen`` mechanics (headers, timeout, error handling), and two things no
call site did on its own: per-provider throttling, and a record of what
actually hit the network and when. New provider code that calls
``urllib.request`` directly bypasses both — route it through here instead.

Deliberately does not do in-flight request coalescing: this app is a local,
single-commander server, two simultaneous identical requests are a rare
accident rather than a real load problem, and de-duplication logic is a
concurrency-bug risk out of proportion to the benefit here.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque

from config import CFG
from http_config import EDSM_USER_AGENT

# Minimum seconds between two calls to the same provider — a floor, not a
# target; callers that already space out their own requests just see this
# rarely bind.
_MIN_INTERVAL = {
    "edsm": 0.3,
    "spansh": 0.3,
    "canonn": 0.0,
    "lighthouse": 0.3,
    "updates": 0.3,
}

_LOOPBACK = {"127.0.0.1", "::1", "localhost"}

_last_call: dict[str, float] = {}
_provider_locks: dict[str, threading.Lock] = {}
_locks_lock = threading.Lock()

# When a provider says "too many requests", every call to it is refused locally
# until this time, so a long loop (coverage audit, sweep) can't keep hammering.
_COOLDOWN_DEFAULT = 60
_COOLDOWN_MAX = 3600
_cooldown_until: dict[str, float] = {}

_AUDIT_MAX = 200
_audit: deque = deque(maxlen=_AUDIT_MAX)
_audit_lock = threading.Lock()


class NetworkRefused(OSError):
    """This app declined to make the request; nothing was sent. An OSError so
    callers' existing network-failure handling covers it."""


def allowed(provider: str) -> bool:
    """Do this install's settings permit calls to `provider`? The global kill
    switch covers every provider. EDSM and Spansh must also be enabled; any
    other (Canonn, Lighthouse) is on unless config lists it with enabled = false."""
    if not CFG.network_enabled:
        return False
    if provider in ("edsm", "spansh"):
        return CFG.provider_enabled(provider)
    p = CFG.provider(provider)
    return p is None or p.enabled


def on_this_computer(url: str) -> bool:
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and parts.hostname in _LOOPBACK


def _refuse_if_not_ok(provider: str, url: str) -> None:
    # A test copy of Lighthouse or of an update on this computer has no https.
    if not url.lower().startswith("https://") and not (provider in ("lighthouse", "updates") and on_this_computer(url)):
        # Some URLs (Canonn's dump links) come from a provider's own reply;
        # urlopen would otherwise follow file:// or plain http.
        raise NetworkRefused("refused: not an https address")
    if not allowed(provider):
        raise NetworkRefused(f"{provider} is switched off in your config")
    wait = _cooldown_until.get(provider, 0.0) - time.time()
    if wait > 0:
        raise NetworkRefused(f"{provider} asked us to slow down; try again in {int(wait) + 1} s")


def _note_rate_limit(provider: str, err: urllib.error.HTTPError) -> None:
    """Start a cooldown on 429, or on a 503 that says when to come back."""
    retry = (err.headers.get("Retry-After") if err.headers else None) or ""
    if err.code != 429 and not (err.code == 503 and retry):
        return
    secs = int(retry) if retry.strip().isdigit() else _COOLDOWN_DEFAULT
    _cooldown_until[provider] = time.time() + max(1, min(secs, _COOLDOWN_MAX))


def _provider_lock(provider: str) -> threading.Lock:
    with _locks_lock:
        lock = _provider_locks.get(provider)
        if lock is None:
            lock = _provider_locks[provider] = threading.Lock()
        return lock


def _throttle(provider: str) -> None:
    lock = _provider_lock(provider)
    with lock:
        floor = _MIN_INTERVAL.get(provider, 0.0)
        wait = floor - (time.time() - _last_call.get(provider, 0.0))
        if wait > 0:
            time.sleep(wait)
        _last_call[provider] = time.time()


def _log(provider: str, url: str, ok: bool, elapsed: float, error: str | None) -> None:
    entry = {
        "provider": provider,
        "url": url,
        "ok": ok,
        "elapsed_ms": round(elapsed * 1000, 1),
        "error": error,
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    with _audit_lock:
        _audit.append(entry)


def audit_log() -> list[dict]:
    """The last `_AUDIT_MAX` network calls this process has made, oldest first.
    Every entry is a real network attempt — cache hits never reach here."""
    with _audit_lock:
        return list(_audit)


def fetch(provider: str, url: str, *, method: str = "GET", data: bytes | None = None,
          headers: dict | None = None, timeout: float = 30) -> bytes:
    """The only function in this app that calls ``urllib.request.urlopen`` for
    a live provider. Throttles per provider and records every attempt —
    success or failure — to the audit log. Raises on failure; every caller
    already knows how to fall back to its own stale cache.

    Refuses (NetworkRefused, nothing sent, nothing logged) when config has the
    provider or the network off, during a rate-limit cooldown, or for a URL
    that isn't https."""
    _refuse_if_not_ok(provider, url)
    started = time.time()
    _throttle(provider)
    req_headers = {"User-Agent": EDSM_USER_AGENT}
    req_headers.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = r.read()
    except Exception as e:
        if isinstance(e, urllib.error.HTTPError):
            _note_rate_limit(provider, e)
        _log(provider, url, False, time.time() - started, str(e))
        raise
    _log(provider, url, True, time.time() - started, None)
    return payload


def download(provider: str, url: str, dest, *, limit: int, progress=None, timeout: float = 30) -> tuple[int, str]:
    """`fetch` for a big file: straight to disk, with the same refusals and log. Returns its
    size and SHA-256. Stops one byte past `limit`, so a wrong file can't fill the disk."""
    _refuse_if_not_ok(provider, url)
    started = time.time()
    _throttle(provider)
    size, sha = 0, hashlib.sha256()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": EDSM_USER_AGENT}), timeout=timeout) as r, \
                open(dest, "wb") as out:
            while size <= limit and (part := r.read(min(1 << 18, limit + 1 - size))):
                out.write(part)
                sha.update(part)
                size += len(part)
                if progress:
                    progress(size)
    except Exception as e:
        if isinstance(e, urllib.error.HTTPError):
            _note_rate_limit(provider, e)
        _log(provider, url, False, time.time() - started, str(e))
        raise
    _log(provider, url, True, time.time() - started, None)
    return size, sha.hexdigest()


def fetch_json(provider: str, url: str, **kwargs):
    """`fetch` + JSON decode. An empty body decodes to None (some EDSM
    endpoints return a blank 200 for "nothing here" rather than `null`)."""
    text = fetch(provider, url, **kwargs).decode("utf-8")
    return json.loads(text) if text.strip() else None
