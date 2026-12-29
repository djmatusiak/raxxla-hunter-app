"""Single source of truth for external-API transport constants.

These were previously declared independently in both app.py and sweep.py and had
drifted: EDSM_TIMEOUT was 6 in app.py, 10 in sweep.py, and the batch lookup used
``EDSM_TIMEOUT + 14`` — which silently meant 20 or 24 depending on which module
you read it from. Anything that opens a socket imports its timings from here.

This is a stepping stone toward the per-install ``Config`` in the data-access RFC
(issue #1); when that lands these become config fields rather than constants.
"""

from __future__ import annotations

# Shared by every outbound request.
EDSM_USER_AGENT = "raxxla-hunter/0.1 (local research dashboard)"

# Age at which cached data is *labelled* stale in the UI. Advisory only — it does
# NOT trigger a refetch. See diskcache.py; refreshing is an explicit user action.
STALE_AFTER_SECONDS = 24 * 3600

# Single-system / sphere EDSM calls.
EDSM_TIMEOUT = 10

# Multi-system EDSM lookup (up to 50 systems per request) — a bigger response
# that legitimately needs longer than a single-system call. Previously spelled
# ``EDSM_TIMEOUT + 14``; named explicitly so the value is readable where it's used.
EDSM_BATCH_TIMEOUT = 20

# Spansh is consistently slower to respond than EDSM.
SPANSH_TIMEOUT = 12
SPANSH_SEARCH_URL = "https://spansh.co.uk/api/systems/search"
