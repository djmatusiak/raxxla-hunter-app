"""colonisation_architect.py — the weekly System Architect payment, learned from your own systems.

The game pays each architect weekly per colony: the "SYSTEM ARCHITECT PAYMENT"
inbox message lists every system's Score, Happiness and credits. None of it
reaches the journal — the payment isn't a voucher and no event carries the
score — so it's entered by hand from that message (or My Colonies, which shows
the same Score) as a **reading**.

What a reading tells us
-----------------------
The score only changes at the weekly tick, not when a facility finishes
(Synuefai HR-T d4-7: 99 at the 19 Nov 2026 tick and still 99 on 23 Nov, with
four settlements finished on the 22nd). So a reading is an equation over the
facilities that were finished *before that tick*:

    score = Σ points(facility type)   over those facilities

The journal says when each of your builds finished, so every reading is one
exact linear equation. `learn()` solves all of them together — exactly, in
fractions — and reports a type's points only when the readings determine it
uniquely. Everything else stays unknown, with the combinations that *are*
known ("Medium settlement + Small settlement = 7") reported as such, rather
than splitting a total by guesswork. Every week that adds a new mix of
facilities pins more of it.

A primary port is its own type ("ocellus (primary)"): the game boosts the
first station's other scores, so its points needn't match a later Ocellus.

Pay rate
--------
Credits per point, from the readings themselves (Σ payout / Σ score):
991,817 Cr for score 99 in the 19 Nov 2026 message is 10,018 Cr/point.
Happiness is recorded with every reading but every reading so far says 0%,
so its effect on pay can't be measured yet; the rate is labelled with that.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from fractions import Fraction

from config import CFG

# User-entered, like plans: beside them in userdata/.
STORE = CFG.userdata_dir / "colonisation_architect.json"

# Frontier's weekly tick is Thursday morning UTC; a build finished before this
# hour that day counts in it. A reading is filed under its tick, not the
# message's own date: the message is dated when you first log in after the
# tick (the author's 26 Nov 2026 payment arrived dated Sunday 29 Nov).
TICK_HOUR_UTC = 7
# Builds finished this close to a tick are flagged: we can't be sure which
# side of it they fell.
NEAR_TICK = timedelta(hours=6)

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --- store ------------------------------------------------------------------

def load() -> dict:
    try:
        data = json.loads(STORE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"readings": {}}
    data.setdefault("readings", {})
    return data


def _save(data: dict) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, STORE)


def readings(system: str) -> list[dict]:
    return sorted(load()["readings"].get(system, []), key=lambda r: r["date"])


def add_reading(system: str, date: str, score, happiness=None, payout=None) -> dict:
    """Add (or replace) the reading for one system's payment on `date`."""
    system = (system or "").strip()
    if not system:
        raise ValueError("missing system")
    if not _DATE.match(str(date or "")):
        raise ValueError("date must be YYYY-MM-DD (the Thursday tick the payment is for, in Earth years)")
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"not a real date: {date}") from None
    try:
        score = float(score)
    except (TypeError, ValueError):
        raise ValueError("score must be a number") from None
    if score < 0:
        raise ValueError("score can't be negative")
    happiness = None if happiness in (None, "") else float(happiness)
    if happiness is not None and not 0 <= happiness <= 100:
        raise ValueError("happiness is a percentage, 0-100")
    payout = None if payout in (None, "") else int(float(str(payout).replace(",", "")))
    if payout is not None and payout < 0:
        raise ValueError("payout can't be negative")
    rec = {"date": date, "score": score, "happiness": happiness, "payout": payout,
           "entered_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    data = load()
    rows = [r for r in data["readings"].get(system, []) if r["date"] != date]
    data["readings"][system] = sorted(rows + [rec], key=lambda r: r["date"])
    _save(data)
    return rec


def delete_reading(system: str, date: str) -> bool:
    data = load()
    rows = data["readings"].get(system, [])
    keep = [r for r in rows if r["date"] != date]
    if len(keep) == len(rows):
        return False
    if keep:
        data["readings"][system] = keep
    else:
        data["readings"].pop(system, None)
    _save(data)
    return True


# --- facilities and ticks ----------------------------------------------------

def tick_of(date: str) -> datetime:
    d = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return d + timedelta(hours=TICK_HOUR_UTC)


def _ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def type_key(row: dict) -> str:
    return f'{row["facility"]} (primary)' if row.get("primary") else row["facility"]


def type_label(row: dict) -> str:
    return f'{row["facility_name"]} (primary)' if row.get("primary") else row["facility_name"]


def built_facilities(rows: list[dict]) -> list[dict]:
    """The plan's built sites as {key, label, name, completed_at}. A site
    ticked "built" with no matching journal build has no completion time;
    it's assumed finished before every reading."""
    out = []
    for r in rows:
        if r.get("state") != "built":
            continue
        j = r.get("journal") or {}
        out.append({"key": type_key(r), "label": type_label(r),
                    "name": (j.get("became") or {}).get("name") or j.get("name") or r.get("name") or "",
                    "completed_at": j.get("completed_at")})
    return out


def counted_at(facilities: list[dict], date: str) -> tuple[list[dict], list[dict]]:
    """(facilities counted in the tick on `date`, those finished near it)."""
    tick = tick_of(date)
    counted, near = [], []
    for f in facilities:
        t = _ts(f["completed_at"])
        if t is None or t < tick:
            counted.append(f)
        if t is not None and abs(t - tick) < NEAR_TICK:
            near.append(f)
    return counted, near


# --- learning ------------------------------------------------------------------

def _frac(x) -> Fraction:
    return Fraction(str(x))


def _num(f: Fraction) -> float | int:
    return int(f) if f.denominator == 1 else round(float(f), 2)


def learn(systems: dict[str, dict]) -> dict:
    """Solve every reading of every system together.

    `systems`: {name: {"readings": [...], "facilities": built_facilities(...)}}.
    Returns {"types": {key: {"label", "points" | None, "seen_in"}},
             "combos": [{"keys", "labels", "points"}], "conflicts": [...],
             "equations": n}.
    """
    eqs = []          # (counts {key: n}, score Fraction, where)
    labels: dict[str, str] = {}
    for name, s in systems.items():
        for rd in s["readings"]:
            counted, _ = counted_at(s["facilities"], rd["date"])
            counts: dict[str, int] = {}
            for f in counted:
                counts[f["key"]] = counts.get(f["key"], 0) + 1
                labels[f["key"]] = f["label"]
            eqs.append((counts, _frac(rd["score"]), f'{name} {rd["date"]}'))
    keys = sorted(labels)
    col = {k: i for i, k in enumerate(keys)}
    n = len(keys)
    rows = []
    for counts, score, _ in eqs:
        row = [Fraction(0)] * (n + 1)
        for k, c in counts.items():
            row[col[k]] = Fraction(c)
        row[n] = score
        rows.append(row)

    # Reduced row echelon form, exactly.
    pivots, r = [], 0
    for c in range(n):
        p = next((i for i in range(r, len(rows)) if rows[i][c] != 0), None)
        if p is None:
            continue
        rows[r], rows[p] = rows[p], rows[r]
        pv = rows[r][c]
        rows[r] = [x / pv for x in rows[r]]
        for i in range(len(rows)):
            if i != r and rows[i][c] != 0:
                f = rows[i][c]
                rows[i] = [a - f * b for a, b in zip(rows[i], rows[r])]
        pivots.append(c)
        r += 1
        if r == len(rows):
            break

    conflicts = [f"readings disagree by {_num(abs(row[n]))} points"
                 for row in rows[r:] if row[n] != 0]
    types = {k: {"label": labels[k], "points": None,
                 "seen_in": sum(1 for counts, _, _ in eqs if k in counts)} for k in keys}
    combos = []
    for i, c in enumerate(pivots):
        others = [j for j in range(n) if j != c and rows[i][j] != 0]
        if not others:
            types[keys[c]]["points"] = _num(rows[i][n])
        else:
            terms = [(keys[j], rows[i][j]) for j in [c, *others]]
            # Only plain sums are shown as combos ("A + B = 7"); anything with
            # other coefficients is still used, just not worth a sentence.
            if all(coef == 1 for _, coef in terms):
                combos.append({"keys": [k for k, _ in terms],
                               "labels": [labels[k] for k, _ in terms],
                               "points": _num(rows[i][n])})
    return {"types": types, "combos": combos, "conflicts": conflicts, "equations": len(eqs)}


def pay_rate(all_readings: list[dict]) -> dict | None:
    """Credits per point across every reading that has both numbers."""
    paid = [r for r in all_readings if r.get("payout") is not None and r.get("score")]
    if not paid:
        return None
    pts = sum(r["score"] for r in paid)
    happy = sorted({r.get("happiness") for r in paid if r.get("happiness") is not None})
    return {"cr_per_point": round(sum(r["payout"] for r in paid) / pts, 2),
            "readings": len(paid), "happiness_seen": happy}


# --- one system ------------------------------------------------------------------

def summary(system: str, sys_readings: list[dict], rows: list[dict], learned: dict,
            rate: dict | None, now: datetime | None = None) -> dict:
    """Everything the Planner's Architect panel shows for one system."""
    now = now or datetime.now(timezone.utc)
    facilities = built_facilities(rows)
    latest = sys_readings[-1] if sys_readings else None
    cr = rate["cr_per_point"] if rate else None
    types = learned["types"]

    pending, near = [], []
    if latest:
        counted, near = counted_at(facilities, latest["date"])
        pending = [f for f in facilities if f not in counted]

    def priced(keys):
        known = [types[k]["points"] for k in keys if k in types and types[k]["points"] is not None]
        unknown = sorted({k for k in keys if k not in types or types[k]["points"] is None})
        return sum(known), unknown

    planned = [{"key": type_key(r), "label": type_label(r)} for r in rows if r.get("state") != "built"]
    out = {
        "system": system,
        "readings": sys_readings,
        "latest": latest,
        "rate": rate,
        # The real figure when the message gave one; the rate otherwise.
        "weekly_cr": (latest["payout"] if latest and latest.get("payout") is not None
                      else round(latest["score"] * cr) if latest and cr else None),
        "paid_to_date": sum(r["payout"] for r in sys_readings if r.get("payout") is not None),
        "pending": [{"label": f["label"], "name": f["name"], "completed_at": f["completed_at"]}
                    for f in pending],
        "near_tick": [{"label": f["label"], "name": f["name"], "completed_at": f["completed_at"]}
                      for f in near],
        "next_tick": _next_tick(now).strftime("%Y-%m-%d"),
        "learned": learned,
    }
    if latest:
        # Next tick: the latest score plus what's finished since.
        add, unknown = priced([f["key"] for f in pending])
        out["next"] = {"score": _num(_frac(latest["score"]) + _frac(add)), "unknown": _labels(unknown, types, rows)}
        # The whole plan: plus every site not built yet.
        add2, unknown2 = priced([f["key"] for f in pending] + [p["key"] for p in planned])
        out["plan"] = {"score": _num(_frac(latest["score"]) + _frac(add2)),
                       "unknown": _labels(unknown2, types, rows),
                       "sites_left": len(planned)}
        for k in ("next", "plan"):
            out[k]["weekly_cr"] = round(out[k]["score"] * cr) if cr else None
    return out


def _labels(keys, types, rows) -> list[str]:
    by_key = {type_key(r): type_label(r) for r in rows}
    return [types[k]["label"] if k in types else by_key.get(k, k) for k in keys]


def _next_tick(now: datetime) -> datetime:
    days = (3 - now.weekday()) % 7          # Thursday
    t = (now + timedelta(days=days)).replace(hour=TICK_HOUR_UTC, minute=0, second=0, microsecond=0)
    return t if t > now else t + timedelta(days=7)
