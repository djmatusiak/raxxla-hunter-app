#!/usr/bin/env python3
"""
Build data/market_model.json — what a station's economy mix and its system's
population put on its market, learned from real stations.

The planner's market forecast used to be a guess: an economy sells its goods
once it reaches a fixed weight (1.0). Real markets say otherwise — Brittany
Nicole sells High Tech goods at High Tech 0.15, Kabbah Territory piles up
millions of Industrial goods at Industrial 0.90 — and how *much* a market
stocks depends on population. Spansh's station search carries, for every
station, its economy mix, its system's population, its pads and its whole
market (supply, demand, prices), so the relationship can be measured.

Dev-time only, like the facility catalogue: the app reads the JSON this
writes and never calls the station search itself.

Usage:
    python scripts/build_market_model.py fetch [pages]   # ~8 MB/page of 100, cached
    python scripts/build_market_model.py fit             # writes data/market_model.json
"""
import gzip
import math
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "cache" / "market_calib"
RAW = CACHE / "stations.jsonl.gz"
OUT = ROOT / "data" / "market_model.json"

URL = "https://spansh.co.uk/api/stations/search"
PORT_TYPES = ["Coriolis Starport", "Orbis Starport", "Ocellus Starport", "Dodec Starport", "Asteroid base",
              "Outpost", "Planetary Outpost", "Planetary Port"]


def _trim(r: dict) -> dict:
    return {
        "id": r.get("market_id"), "system": r.get("system_name"), "station": r.get("name"),
        "type": r.get("type"), "planetary": bool(r.get("is_planetary")), "large_pads": r.get("large_pads") or 0,
        "population": r.get("system_population") or 0, "colonised": bool(r.get("system_is_colonised")),
        "state": r.get("controlling_minor_faction_state"), "updated": r.get("market_updated_at"),
        "economies": {e["name"]: e["share"] for e in r.get("economies") or []},
        "market": [[c["commodity"], c.get("supply") or 0, c.get("demand") or 0, c.get("buy_price") or 0,
                    c.get("sell_price") or 0] for c in r.get("market") or []],
    }


def fetch(pages: int) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    seen = set()
    if RAW.exists():
        with gzip.open(RAW, "rt", encoding="utf-8") as f:
            seen = {json.loads(line)["id"] for line in f}
    added = 0
    with gzip.open(RAW, "at", encoding="utf-8") as out:
        for page in range(pages):
            body = {"filters": {"has_market": {"value": True}, "system_is_colonised": {"value": True},
                                "type": {"value": PORT_TYPES}},
                    "sort": [{"market_updated_at": {"direction": "desc"}}], "size": 100, "page": page}
            req = urllib.request.Request(URL, data=json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json",
                                                  "User-Agent": "raxxla-hunter market calibration (one-off)"})
            with urllib.request.urlopen(req, timeout=120) as r:
                results = json.loads(r.read())["results"]
            for s in results:
                t = _trim(s)
                if t["id"] in seen or not t["market"] or not t["economies"]:
                    continue
                seen.add(t["id"])
                out.write(json.dumps(t) + "\n")
                added += 1
            print(f"page {page + 1}/{pages}: {len(results)} stations, {added} new kept", flush=True)
            if len(results) < 100:
                break
            time.sleep(2)   # one page at a time, gently — Spansh is a free community service
    print(f"{len(seen)} stations in {RAW}")


def load() -> list[dict]:
    with gzip.open(RAW, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


# What the fit found on 1,858 colony ports (2026-11-02): below a producing
# weight of 1.0 a good is on sale at 15-30% of stations, in trickles; at 1.0
# and above at nearly all of them, ~30x deeper. Stock grows ~pop^0.34 and
# ~weight^0.7. Mined goods: nearly every economy buys them (Military about
# half the time); the top prices are almost all Expansion or Boom.
BULK_WEIGHT = 1.0
MINED = ["Platinum", "Painite", "Low Temperature Diamonds", "Monazite", "Musgravite", "Grandidierite",
         "Alexandrite", "Benitoite", "Serendibite", "Rhodplumsite", "Void Opal", "Bromellite", "Tritium",
         "Osmium", "Palladium", "Gold", "Silver", "Bertrandite", "Indite", "Gallite", "Coltan"]


def _lstsq(rows: list[tuple[float, ...]], ys: list[float]) -> list[float]:
    """Ordinary least squares, intercept first (normal equations; tiny k)."""
    xs = [(1.0, *r) for r in rows]
    k = len(xs[0])
    a = [[sum(x[i] * x[j] for x in xs) for j in range(k)] for i in range(k)]
    b = [sum(x[i] * y for x, y in zip(xs, ys)) for i in range(k)]
    for c in range(k):                       # Gauss-Jordan, partial pivot
        p = max(range(c, k), key=lambda r: abs(a[r][c]))
        a[c], a[p], b[c], b[p] = a[p], a[c], b[p], b[c]
        for r in range(k):
            if r != c and a[c][c]:
                f = a[r][c] / a[c][c]
                a[r] = [x - f * y for x, y in zip(a[r], a[c])]
                b[r] -= f * b[c]
    return [b[i] / a[i][i] for i in range(k)]


def _median(v):
    v = sorted(v)
    return v[len(v) // 2] if v else None


def fit() -> dict:
    sys.path.insert(0, str(ROOT))
    import colonisation_data
    stations = load()
    cat = colonisation_data.load()
    ce = cat["commodity_economies"]
    out = {}
    for key, spec in sorted(ce.items()):
        name = colonisation_data.commodity_name(key).lower()
        prods = spec["produced"]
        bulk_n = bulk_y = trick_n = trick_y = 0
        xs, ys, trickle_ratio = [], [], []
        orb, plan = [], []
        for s in stations:
            loc = "surface" if s["planetary"] else "orbital"
            w = sum(s["economies"].get(p["economy"], 0) for p in prods if p["only"] in (None, loc)) / 100
            if w <= 0 or s["population"] <= 0:
                continue
            row = next((c for c in s["market"] if c[0].lower() == name), None)
            sup = row[1] if row else 0
            if w >= BULK_WEIGHT:
                bulk_n += 1
                if sup > 0:
                    bulk_y += 1
                    xs.append((math.log(s["population"]), math.log(w)))
                    ys.append(math.log(sup))
                    (plan if s["planetary"] else orb).append(sup)
            else:
                trick_n += 1
                if sup > 0:
                    trick_y += 1
                    trickle_ratio.append((sup, s["population"], w))
        model = {"name": colonisation_data.commodity_name(key), "n": bulk_y,
                 "bulk_rate": round(bulk_y / bulk_n, 3) if bulk_n else None,
                 "trickle_rate": round(trick_y / trick_n, 3) if trick_n else None,
                 "only": sorted({p["only"] for p in prods if p["only"]}) or None}
        if len(ys) >= 12:
            a, b, g = _lstsq(xs, ys)
            # Keep the shape physical even where data is thin or noisy.
            b, g = min(max(b, 0.15), 0.6), min(max(g, 0.2), 1.5)
            a = _median([y - b * x[0] - g * x[1] for x, y in zip(xs, ys)])
            model.update(a=round(a, 3), b=round(b, 3), g=round(g, 3))
            if trickle_ratio:
                model["trickle_frac"] = round(_median(
                    [sup / math.exp(a + b * math.log(p)) for sup, p, _ in trickle_ratio]), 4)
        out[key] = model

    buyers = {}
    for nm in MINED:
        rows = [(c[4], c[2], s) for s in stations for c in s["market"] if c[0] == nm and c[2] > 0]
        if len(rows) < 30:
            continue
        med = _median([r[0] for r in rows])
        # How high a state can push the price: its 90th-percentile price over
        # the overall median (medians hide it — Expansion's median is the
        # overall one, yet nearly all the top prices are Expansion or Boom).
        by_state = {}
        for st in {str(r[2]["state"]) for r in rows}:
            v = sorted(r[0] for r in rows if str(r[2]["state"]) == st)
            if len(v) >= 10:
                by_state[st] = round(v[int(len(v) * 0.9)] / med, 2)
        top = {}
        for e in {e for s in stations for e in s["economies"]}:
            with_e = [s for s in stations if s["economies"].get(e, 0) >= 100]
            if len(with_e) >= 30:
                top[e] = round(sum(1 for s in with_e if any(c[0] == nm and c[2] > 0 for c in s["market"])) / len(with_e), 2)
        buyers[nm] = {"median_price": med, "max_price": max(r[0] for r in rows),
                      "state_mult": dict(sorted(by_state.items(), key=lambda kv: -kv[1])), "buy_rate": top}
    stamps = sorted(s["updated"] for s in stations if s.get("updated"))
    return {"_source": f"{len(stations)} colony ports from Spansh's station search, markets "
                       f"{stamps[0][:10]} to {stamps[-1][:10]} (scripts/build_market_model.py)",
            "bulk_weight": BULK_WEIGHT, "commodities": out, "buyers": buyers}


if __name__ == "__main__":
    import math
    cmd = sys.argv[1] if len(sys.argv) > 1 else "fit"
    if cmd == "fetch":
        fetch(int(sys.argv[2]) if len(sys.argv) > 2 else 20)
    else:
        model = fit()
        OUT.write_text(json.dumps(model, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {OUT}: {len(model['commodities'])} commodities, {len(model['buyers'])} mined goods")
