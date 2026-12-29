"""crime_raids.py — the Crime dashboard's model: raids, how each one ended,
smuggling runs, and the factions you've crossed.

A **raid** is one visit's worth of crimes: it opens at the first crime and
closes when you leave — supercruise, a jump, a death, a hand-in, docking
somewhere else, or the session ending. The 30-minute gap the old sprees used
is only a fallback now: two raids on the same settlement nine minutes apart
(one clean, one busted, 2026-12-13) are two raids, not one.

How a raid ended comes from the lifecycle events crime_events.CONTEXT_EVENTS
collects. Since 4.5 each crime is unconfirmed until a CrimeConfirm against
its faction confirms everything pending at once; unconfirmed crimes clear
when you enter supercruise or jump, and the game writes no event for that
clear (HUD only), so "got away with" is inferred: unconfirmed at the moment
you left. A crime that logs Confirmed already (you were still wanted by that
faction) never needed a CrimeConfirm. Pre-4.5 crimes have no confirmation at
all; their raids are labelled by how the bill was settled instead, and are
never called clean.

Settlement (CrimeBountyPayoff, Resurrect "handin", PayBounties, PayFines) is
per faction and often covers several raids at once, so it's kept as its own
events and each settled raid points at the event that settled it rather than
claiming a share of the money.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime

RAID_GAP_MINUTES = 30
# A pre-4.5 hand-in or PayBounties says nothing about which bounties it
# cleared; old ones may have long expired. Only raids this recent are
# credited to it.
LEGACY_SETTLE_DAYS = 7
SMUGGLE_LOT_DAYS = 30

_KILLS = {"murder", "onFoot_murder"}
_ASSAULTS = {"assault", "onFoot_assault"}
_EXITS = {"supercruise", "jump", "died", "resurrect", "session"}


def _ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def _secs(a: str | None, b: str | None) -> float | None:
    ta, tb = _ts(a), _ts(b)
    return (tb - ta).total_seconds() if ta and tb else None


def _cost(c: dict) -> int:
    return (c.get("bounty") or 0) + (c.get("fine") or 0)


def _juris(c: dict) -> list[dict]:
    """A crime's per-faction parts, for either journal shape."""
    if c.get("jurisdictions"):
        return c["jurisdictions"]
    if c.get("faction"):
        return [{"faction": c["faction"], "bounty": c.get("bounty") or 0,
                 "fine": c.get("fine") or 0, "confirmed": None}]
    return []


def build_raids(crimes: list[dict], context: list[dict]) -> tuple[list[dict], dict]:
    """Raids newest first, plus the ledger: what's still owed per faction
    (4.5 crimes only — older bounties expired without any journal event) and
    every settlement event."""
    # Same-second events keep journal order (`seq`, stamped by parser.py);
    # without it, crimes sort before context at equal timestamps.
    def order(item, rank):
        seq = item.get("seq")
        return (item.get("timestamp") or "", seq if seq is not None else -1, rank)
    timeline = sorted([(order(c, 0), "crime", c) for c in crimes]
                      + [(order(e, 1), "ctx", e) for e in context],
                      key=lambda t: t[0])
    raids: list[dict] = []
    cur: dict | None = None
    dock: dict | None = None
    pending: dict[str, list[dict]] = defaultdict(list)     # faction -> unconfirmed parts
    owed: dict[str, dict] = defaultdict(lambda: {"bounty": 0, "fine": 0})  # 4.5 only
    unsettled: dict[str, list[dict]] = defaultdict(list)   # faction -> raids awaiting settlement
    settlements: list[dict] = []
    haul: list[dict] = []          # loot taken before any crime was logged
    place: dict | None = None      # last settlement approached or docked at
    seen_45 = False                # a 4.5-shape crime has been seen

    def new_raid(ts, system, settlement=None, body=None, owner=None):
        r = {"id": f"raid-{ts}", "start": ts, "end": ts, "system": system,
             "settlement": settlement, "body": body, "owner": owner,
             "station": (dock or {}).get("station"), "crimes": [], "confirmed_at": None,
             "confirm_after": None, "already_wanted": False, "on_the_spot": False, "settled": None,
             "_owed_kind": {}, "_legacy": False, "_settled_by": {}, "_loot": []}
        raids.append(r)
        return r

    def close(exit_kind: str, ts: str | None, station: str | None = None):
        nonlocal cur
        if cur is None and haul and seen_45:
            # Stolen goods carried out with nothing logged: an unseen heist.
            # Only since 4.5, when staying unseen became the whole game;
            # before it, years of routine on-foot looting would flood the list.
            here = place if place and place.get("system") == haul[0].get("system") else {}
            cur = new_raid(haul[0]["timestamp"], haul[0].get("system"), here.get("settlement"),
                           here.get("body"), here.get("faction"))
            cur["end"] = haul[-1]["timestamp"]
            cur["_loot"] = list(haul)
            cur["_era"] = "4.5" if seen_45 else "legacy"
        haul.clear()
        if cur is not None:
            cur["exit"] = {"kind": exit_kind, "timestamp": ts, "station": station}
            cur = None

    def resolve_pending(status: str):
        for parts in pending.values():
            for p in parts:
                p["status"] = status
        pending.clear()

    def settle(factions: list[str] | None, how: str, amount: int, ev: dict, fines_only: bool = False):
        rec = {"timestamp": ev.get("timestamp"), "how": how, "amount": amount,
               # A hand-in happens at the detention centre, not where you docked.
               "station": None if how == "handed in" else (dock or {}).get("station"), "system": ev.get("system"), "raids": 0}
        names = list(unsettled) if factions is None else factions
        for f in names:
            keep = []
            for r in unsettled.get(f, []):
                if fines_only and r["_owed_kind"].get(f) != "fine":
                    keep.append(r)
                    continue
                age = _secs(r["start"], ev.get("timestamp"))
                if r["_legacy"] and age is not None and age > LEGACY_SETTLE_DAYS * 86400:
                    continue
                # A raid you died in stays "died" unless you handed yourself in.
                if (r.get("exit") or {}).get("kind") in ("died", "resurrect") and how != "handed in":
                    continue
                if f not in r["_settled_by"]:
                    r["_settled_by"][f] = rec
                    rec["raids"] += 1
                # Settled once every faction that confirmed something is paid.
                owing = {p["faction"] for c in r["crimes"] for p in c["parts"]
                         if p["status"] in ("confirmed", "legacy")}
                if owing <= set(r["_settled_by"]):
                    r["settled"] = rec
            unsettled[f] = keep
            if not fines_only:
                owed.pop(f, None)
            elif f in owed:
                owed[f]["fine"] = 0
        settlements.append(rec)

    for (ts, _, _), kind, item in timeline:
        if kind == "crime":
            c = {k: v for k, v in item.items() if k != "jurisdictions"}   # parts replaces it
            gap = _secs(cur["end"], ts) if cur else None
            if cur and (c.get("system") != cur["system"] or (gap is not None and gap > RAID_GAP_MINUTES * 60)):
                close("gap", cur["end"])
            if cur is None:
                owner = place.get("faction") if place and place.get("system") == c.get("system") else None
                cur = new_raid(ts, c.get("system"), c.get("settlement"), c.get("body"), owner)
                # Loot taken here before the first crime belongs to this raid.
                cur["_loot"] = [x for x in haul if x.get("system") == cur["system"]]
                if cur["_loot"]:
                    cur["start"] = cur["_loot"][0]["timestamp"]
                haul.clear()
            cur["end"] = ts
            cur["settlement"] = cur["settlement"] or c.get("settlement")
            cur["body"] = cur["body"] or c.get("body")
            c["parts"] = []
            for j in _juris(item):
                part = {"faction": j["faction"], "amount": (j.get("bounty") or 0) + (j.get("fine") or 0),
                        "bounty": j.get("bounty") or 0, "fine": j.get("fine") or 0}
                f = j["faction"]
                if j.get("confirmed") is not None:
                    seen_45 = True
                if j.get("confirmed") is None:          # pre-4.5: no confirmation exists
                    part["status"] = "legacy"
                    cur["_legacy"] = True
                elif j["confirmed"]:
                    # Confirmed at the moment of the crime. Either the faction
                    # already had an unpaid bounty on you, or the crime was
                    # witnessed outright (ship attacks in space log this way).
                    part["status"] = "confirmed"
                    if cur["confirmed_at"] is None:
                        if owed[f]["bounty"] or owed[f]["fine"]:
                            cur["already_wanted"] = True
                        else:
                            cur["on_the_spot"] = True
                        cur["confirmed_at"] = ts
                        cur["confirm_after"] = len(cur["crimes"])
                    owed[f]["bounty"] += part["bounty"]
                    owed[f]["fine"] += part["fine"]
                else:
                    part["status"] = "pending"
                    pending[f].append(part)
                c["parts"].append(part)
                if part["status"] != "pending" and all(r is not cur for r in unsettled[f]):
                    unsettled[f].append(cur)
                kinds = cur["_owed_kind"]
                kinds[f] = "fine" if part["bounty"] == 0 and kinds.get(f, "fine") == "fine" else "bounty"
            cur["crimes"].append(c)
            continue

        e = item
        k = e.get("kind")
        if k == "docked":
            here = cur and (cur.get("station") or cur.get("settlement"))
            if cur and here and e.get("station") != here:
                close("docked", ts, e.get("station"))
            elif not here and e.get("station_type") != "OnFootSettlement" and (cur or haul):
                close("docked", ts, e.get("station"))
            dock = e
            if e.get("station_type") == "OnFootSettlement":
                place = {"system": e.get("system"), "settlement": e.get("station"),
                         "faction": e.get("faction"), "body": (place or {}).get("body")}
        elif k == "settlement":
            place = {"system": e.get("system"), "settlement": e.get("settlement"),
                     "faction": e.get("faction"), "body": e.get("body")}
        elif k == "loot":
            gap = _secs(cur["end"], ts) if cur else None
            if cur and e.get("system") == cur["system"] and (gap is None or gap <= RAID_GAP_MINUTES * 60):
                cur["_loot"].append(e)
                cur["end"] = ts
            else:
                haul.append(e)
        elif k == "undocked":
            dock = None
        elif k == "confirm":
            for j in e.get("factions") or []:
                f = j["faction"]
                parts = pending.pop(f, [])
                ids = {id(p) for p in parts}
                for p in parts:
                    p["status"] = "confirmed"
                    owed[f]["bounty"] += p["bounty"]
                    owed[f]["fine"] += p["fine"]
                # Usually the open raid, but a raid closed by a quiet spell
                # still has pending crimes until you leave the area.
                owners = [r for r in raids
                          if any(id(p) in ids for c in r["crimes"] for p in c["parts"])]
                for r in owners:
                    if r["confirmed_at"] is None:
                        r["confirmed_at"] = ts
                        r["confirm_after"] = sum(1 for c in r["crimes"] if (c.get("timestamp") or "") <= ts)
                    if all(x is not r for x in unsettled[f]):
                        unsettled[f].append(r)
        elif k in _EXITS:
            if k in ("supercruise", "jump"):
                resolve_pending("cleared")
            elif k in ("died", "resurrect"):
                resolve_pending("lost")
            elif k == "session":
                resolve_pending("unknown")
            if k == "resurrect" and e.get("option") == "handin":
                settle(None, "handed in", e.get("cost") or 0, e)
            close(k, ts)
            if k in ("jump", "session"):
                place = None
        elif k == "payoff":
            names = [j["faction"] for j in e.get("factions") or []]
            settle(names, "paid off", sum(j["bounty"] + j["fine"] for j in e.get("factions") or []), e)
        elif k == "pay_bounties":
            settle([e["faction"]] if e.get("faction") else None, "paid bounties", e.get("amount") or 0, e)
        elif k == "pay_fines":
            settle([e["faction"]] if e.get("faction") else None, "paid fines", e.get("amount") or 0, e,
                   fines_only=True)
        elif k == "scanned" and cur is not None:
            cur.setdefault("scans", []).append({"timestamp": ts, "type": e.get("scan_type")})

    for r in raids:
        _finish(r)
    # Pre-4.5 debt never shows as owed: those bounties expired without a trace.
    ledger = {"owed": {f: v for f, v in owed.items() if v["bounty"] or v["fine"]},
              "settlements": settlements}
    return raids[::-1], ledger


def _finish(r: dict) -> None:
    crimes = r["crimes"]
    parts = [p for c in crimes for p in c["parts"]]
    statuses = {p["status"] for p in parts}
    r["era"] = r.pop("_era", None) or ("legacy" if statuses and statuses <= {"legacy"} else "4.5")
    r["murders"] = sum(1 for c in crimes if c.get("crime_type") in _KILLS)
    r["assaults"] = sum(1 for c in crimes if c.get("crime_type") in _ASSAULTS)
    r["other"] = len(crimes) - r["murders"] - r["assaults"]
    r["count"] = len(crimes)
    r["bounty_total"] = sum(c.get("bounty") or 0 for c in crimes)
    r["fine_total"] = sum(c.get("fine") or 0 for c in crimes)
    r["escaped"] = sum(p["amount"] for p in parts if p["status"] == "cleared")
    r["escaped_count"] = sum(1 for c in crimes if c["parts"] and all(p["status"] == "cleared" for p in c["parts"]))
    r["confirmed_total"] = sum(p["amount"] for p in parts if p["status"] in ("confirmed", "legacy"))
    by_f: dict[str, int] = defaultdict(int)
    for p in parts:
        by_f[p["faction"]] += 1
    r["factions"] = [f for f, _ in sorted(by_f.items(), key=lambda kv: -kv[1])]
    exit_kind = (r.get("exit") or {}).get("kind")
    s = r.get("settled")
    if r["era"] == "legacy":
        if s:
            r["outcome"] = "handed_in" if s["how"] == "handed in" else "paid"
        else:
            r["outcome"] = "died" if exit_kind in ("died", "resurrect") else "legacy"
    elif not crimes:
        # An unseen heist: only the loot shows you were there.
        r["outcome"] = {"died": "died", "resurrect": "died", "session": "unverified",
                        None: "open"}.get(exit_kind, "clean")
    elif "confirmed" in statuses:
        if s:
            r["outcome"] = "handed_in" if s["how"] == "handed in" else "paid"
        else:
            r["outcome"] = "died" if exit_kind in ("died", "resurrect") else "busted"
    elif "cleared" in statuses:
        r["outcome"] = "clean"
    elif "lost" in statuses:
        r["outcome"] = "died"
    elif "unknown" in statuses:
        r["outcome"] = "unverified"
    else:
        r["outcome"] = "open"
    if r["confirmed_at"]:
        r["confirm_s"] = _secs(r["start"], r["confirmed_at"])
    if r.get("exit"):
        r["exit_s"] = _secs(r["start"], r["exit"]["timestamp"])
    r.pop("_owed_kind", None)
    r.pop("_legacy", None)
    r.pop("_settled_by", None)
    r["loot"] = _loot_summary(r.pop("_loot", []))


def _loot_summary(loot: list[dict]) -> dict | None:
    counts: dict[tuple, int] = defaultdict(int)
    for rec in loot:
        for it in rec.get("items") or []:
            counts[(it["name"], it.get("type") == "Data")] += it.get("count") or 1
    if not counts:
        return None
    top = sorted(((n, c, d) for (n, d), c in counts.items()), key=lambda t: (-t[1], t[0]))
    return {"items": sum(c for (_, d), c in counts.items() if not d),
            "data": sum(c for (_, d), c in counts.items() if d),
            "kinds": len(counts),
            "top": [{"name": n, "count": c, "data": d} for n, c, d in top]}


# --- smuggling ----------------------------------------------------------------

def smuggling_runs(trading_log: list[dict], context: list[dict]) -> list[dict]:
    """One run per illegal / stolen / black-market sale, newest first. Cost is
    the journal's own AvgPricePaid × count; where it was bought comes from the
    buys of that commodity since its previous sale. Cargo scans in between are
    the moments you could have been caught."""
    trades = sorted(trading_log or [], key=lambda t: t.get("timestamp") or "")
    scans = [e for e in context or [] if e.get("kind") == "scanned" and e.get("scan_type") == "Cargo"]
    runs = []
    lots: dict[str, list[dict]] = defaultdict(list)   # commodity -> unsold buy lots
    last_sale = ""                                     # any commodity: the hold was emptied
    for t in trades:
        key = (t.get("commodity") or "").lower()
        if t.get("kind") == "buy":
            lots[key].append({**t, "left": t.get("count") or 0})
            continue
        if t.get("kind") != "sell":
            continue
        # The sale comes out of the newest lots first (the cargo you just
        # loaded), and never out of lots older than SMUGGLE_LOT_DAYS: an old
        # buy with no sale since was carried off or sold somewhere unlogged.
        count = t.get("count") or 0
        bought, need = [], count
        for lot in reversed(lots.get(key, [])):
            age = _secs(lot.get("timestamp"), t.get("timestamp"))
            if need <= 0 or (age is not None and age > SMUGGLE_LOT_DAYS * 86400):
                break
            take = min(lot["left"], need)
            if take > 0:
                lot["left"] -= take
                need -= take
                bought.append(lot)
        lots[key] = [lot for lot in lots.get(key, []) if lot["left"] > 0]
        if t.get("illegal") or t.get("stolen") or t.get("black_market"):
            start = min((b["timestamp"] for b in bought), default=None)
            cost = (t.get("avg_price_paid") or 0) * count
            # A scan searches the hold you're carrying, so it belongs to the
            # next sale only — not to every load bought before it.
            since = max(start or "", last_sale)
            in_window = [s for s in scans if start and since < (s.get("timestamp") or "") <= (t.get("timestamp") or "")]
            runs.append({
                "id": f"smuggle-{t.get('timestamp')}",
                "kind": "smuggling",
                "start": start or t.get("timestamp"),
                "end": t.get("timestamp"),
                "commodity": t.get("commodity"),
                "count": count,
                "revenue": t.get("total") or 0,
                "cost": cost,
                "net": (t.get("total") or 0) - cost,
                "illegal": bool(t.get("illegal")),
                "stolen": bool(t.get("stolen")),
                "black_market": bool(t.get("black_market")),
                "sold_at": t.get("station"),
                "sold_system": t.get("system"),
                "bought_at": sorted({b.get("station") for b in bought if b.get("station")}),
                "scans": len(in_window) if start else None,
            })
        last_sale = t.get("timestamp") or last_sale
    return runs[::-1]


# --- factions and places ---------------------------------------------------------

def faction_cards(raids: list[dict], ledger: dict, history: dict) -> list[dict]:
    """Every faction you've wronged, most raided first, with its reputation
    and influence history (sampled only on your visits)."""
    out = {}
    for r in raids:
        for f in r["factions"] or ([r["owner"]] if r.get("owner") else []):
            card = out.setdefault(f, {"faction": f, "raids": 0, "clean": 0, "busted": 0,
                                      "escaped": 0, "systems": set(), "last": None})
            card["raids"] += 1
            card["clean"] += r["outcome"] == "clean"
            card["busted"] += r["outcome"] in ("busted", "paid", "handed_in") and r["era"] == "4.5"
            card["escaped"] += sum(p["amount"] for c in r["crimes"] for p in c["parts"]
                                   if p["faction"] == f and p["status"] == "cleared")
            if r.get("system"):
                card["systems"].add(r["system"])
            card["last"] = max(card["last"] or "", r["start"] or "") or None
    owed = ledger.get("owed", {})
    cards = []
    for f, card in out.items():
        h = history.get(f) or {}
        rep = h.get("reputation") or []
        raided = card.pop("systems")
        systems = h.get("systems") or {}
        # Influence only where you raided: that's the BGS you were pushing.
        influence = [{"system": s, "points": pts} for s, pts in sorted(systems.items()) if s in raided]
        o = owed.get(f) or {}
        cards.append({**card,
                      "owed": (o.get("bounty") or 0) + (o.get("fine") or 0),
                      "government": h.get("government"),
                      "reputation": rep[-1]["value"] if rep else None,
                      "reputation_as_of": rep[-1]["last_seen"] if rep else None,
                      "reputation_history": rep,
                      "influence": influence,
                      "raided_systems": sorted(raided)})
    cards.sort(key=lambda c: (-c["raids"], c["faction"]))
    return cards


def places(raids: list[dict], factions: list[dict], runs: list[dict]) -> list[dict]:
    """Where it happened: one row per settlement (or body, or system for
    crimes in space), newest first, with the owner's latest standing."""
    by_name = {f["faction"]: f for f in factions}
    rows: dict[tuple, dict] = {}
    for r in raids:
        name = r.get("settlement") or r.get("station") or r.get("body") or "In space"
        row = rows.setdefault((r.get("system"), name, "raid"), {
            "system": r.get("system"), "place": name, "kind": "raid", "raids": 0, "clean": 0,
            "busted": 0, "bounty_total": 0, "last": None,
            "faction": r["factions"][0] if r["factions"] else r.get("owner")})
        row["raids"] += 1
        row["clean"] += r["outcome"] == "clean"
        row["busted"] += r["era"] == "4.5" and r["outcome"] in ("busted", "paid", "handed_in")
        row["bounty_total"] += r["bounty_total"] + r["fine_total"]
        row["last"] = max(row["last"] or "", r["start"] or "") or None
    for run in runs:
        row = rows.setdefault((run.get("sold_system"), run.get("sold_at"), "market"), {
            "system": run.get("sold_system"), "place": run.get("sold_at"), "kind": "market",
            "sales": 0, "net": 0, "last": None})
        row["sales"] = row.get("sales", 0) + 1
        row["net"] = row.get("net", 0) + run["net"]
        row["last"] = max(row["last"] or "", run["end"] or "") or None
    out = []
    for row in rows.values():
        f = by_name.get(row.get("faction")) if row.get("faction") else None
        if f:
            row["reputation"] = f["reputation"]
            row["owed"] = f["owed"]
            sysinf = next((i for i in f["influence"] if i["system"] == row["system"]), None)
            latest = sysinf["points"][-1] if sysinf and sysinf["points"] else None
            row["states"] = (latest or {}).get("active") or []
            row["pending"] = (latest or {}).get("pending") or []
        out.append(row)
    out.sort(key=lambda r: r["last"] or "", reverse=True)
    return out


def dashboard(crimes: list[dict], context: list[dict], trading_log: list[dict] | None,
              history: dict | None) -> dict:
    raids, ledger = build_raids(crimes, context)
    runs = smuggling_runs(trading_log or [], context)
    factions = faction_cards(raids, ledger, history or {})
    new = [r for r in raids if r["era"] == "4.5"]
    era_start = min((r["start"] for r in new), default=None)
    paid = [s for s in ledger["settlements"] if era_start and (s["timestamp"] or "") >= era_start]
    kpis = {
        "era_start": era_start,
        "owed": sum(v["bounty"] + v["fine"] for v in ledger["owed"].values()),
        "owed_by_faction": ledger["owed"],
        "escaped": sum(r["escaped"] for r in new),
        "escaped_count": sum(r["escaped_count"] for r in new),
        "clean_raids": sum(1 for r in new if r["outcome"] == "clean"),
        "busted_raids": sum(1 for r in new if r["outcome"] in ("busted", "paid", "handed_in")),
        "raids_45": len(new),
        "paid": sum(s["amount"] for s in paid),
        "paid_count": len(paid),
        "smuggling_net": sum(r["net"] for r in runs),
        "smuggling_runs": len(runs),
        "smuggling_scanned": sum(1 for r in runs if r["scans"]),
    }
    return {"kpis": kpis, "raids": raids, "smuggling": runs, "factions": factions,
            "places": places(raids, factions, runs), "settlements": ledger["settlements"][::-1]}
