# Raxxla Hunter — Documentation

A local Flask dashboard that mines your Elite Dangerous journals for **Raxxla / Dark Wheel**
candidates and turns exploration into a deterministic search: it scores visited systems against
in-fiction breadcrumbs, plans shell-by-shell sweeps, tracks saved Spansh routes, flags notable
bodies (ELW / water / ammonia / terraformable / bio / notable stars), cross-references EDSM &
Spansh, flags your own first-discoveries, and audits whether your data actually reached the
community databases. It updates **live as you fly** — the sweep and routes re-cross-reference your
journals on every jump without any new network call.

Runs entirely on `localhost`, reads journals straight from the Steam/Proton prefix.

```
http://127.0.0.1:8765
```

## Doc index

| Doc | What's in it |
|---|---|
| [features.md](features.md) | Every tab and what it does — the user-facing guide |
| [data-sources.md](data-sources.md) | Journals, EDSM, Spansh, EDDN — where each number comes from, caching, and the upload story |
| [architecture.md](architecture.md) | Modules, data flow, the live-update pipeline |
| [api.md](api.md) | HTTP endpoint reference |
| [export-format.md](export-format.md) | What's inside a resource export .zip, for programs that read one |
| [lighthouse.md](lighthouse.md) | The link to your squad's list on Lighthouse: what is sent, when, and the messages |

## The core idea

Three data sources, layered by cost:

1. **Your journals** — local, free, always live. The ground truth for what *you* did.
2. **EDSM** — per-system + per-body facts, incl. who first-discovered each body. Backfills from
   your journal history, so it's usually complete.
3. **Spansh** — freshness (`updated_at`), body coverage, biology & signals, scan values. Live-EDDN
   only, so it has gaps for anything you explored offline.

External calls are **deliberate and cached indefinitely** — the app leans on your journals and only reaches
out to EDSM/Spansh when you ask it to (building a sweep, opening a system, pulling online data).

## Quickstart

Requirements: Python 3.11+, Flask. `./run.sh` (or `run.bat` on Windows) checks both before starting
and offers to `pip install -r requirements.txt` for you if anything's missing — see
[check_deps.py](../check_deps.py). Running `python3 app.py` directly skips that check, since `app.py`
itself imports Flask at the top of the file. The journal directory and `VisitedStarsCache.dat` are
auto-detected by scanning your Steam libraries ([config.py](../config.py)). If detection misses, copy
`config.example.toml` to `config.toml` and set the paths; `GET /api/config` shows what was resolved.

```bash
./run.sh          # checks Python/Flask, offers to install if missing, then starts
```

Then open <http://127.0.0.1:8765>.

For a one-click Linux shortcut, run `./install-desktop-shortcut.sh` once. It generates
`raxxla-hunter.desktop` (absolute `Exec`/`Path`/`Icon` for *this* checkout, so re-run it if you move
the folder) into `~/.local/share/applications/` and onto your Desktop, marking the desktop copy
trusted so GNOME/Cinnamon will launch it. The entry runs `raxxla-launcher.sh`, not `run.sh` — see
[features.md](features.md) for why that lands on the launch page rather than booting the app.
`--uninstall` removes both copies.

The dashboard updates live as you fly (Server-Sent Events on journal change) — Lighthouse, Collection, Anomalies,
Candidates, Biology, Spiral Sweep, Routes, Carrier, and System Info all re-render on each new journal event.
Sweep/Routes/System Info do so **without any new network call** (they re-cross-reference cached +
local data); only explicit actions (Build sweep, Pull EDSM & Spansh, Run coverage audit) reach out.

Drop Spansh plotter or **fleet-carrier** `.json` exports into the library's `routes/` (or use **Import** on the
tab) and they appear under the **Routes** tab.
After editing Python, restart the process; after editing frontend assets, hard-refresh the browser
(Ctrl+Shift+R).
