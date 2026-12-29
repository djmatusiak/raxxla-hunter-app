"""colonisation_layout.py — propose a whole colony layout for a system.

Pure functions. Builds a plan (colonisation_plans shape) from the bodies
you've scanned, aiming at an "advanced" system: a primary port, extra Tier 3
ports, and the supporting facilities that both pay for them in points and
lift the scores you care about.

How it decides, in build order:

  1. Hub — the body most worth clustering around: key worlds (ELW > water /
     ammonia > gas giant), landable moons with surface slots, bio/geo, rich
     rings, close to arrival. The primary port orbits it, so facilities on
     the hub and its moons link strongly to the port.
  2. Target T3 ports — a Large Planetary Port on the best landable (the
     biggest population of anything) and/or an Orbis/Ocellus at the next
     best body, as many as asked for.
  3. Greedy fill — each step places the most valuable (facility, body) that
     the points, slots and prerequisites allow. Value = the goal-weighted
     score effects + strong-link synergy with a port on that body (×1.5 when
     the body boosts that economy) + what its points are worth while a T3
     port is still waiting to be afforded, less a penalty for repeating a
     facility. A T3 port goes in the moment it's affordable.
  4. Markets goal only: a T1 outpost may go on a body with no port. It costs
     no points and doesn't escalate later ports, and it turns the body's
     facilities from weak links (~5%) into strong ones: valued by the slots
     it anchors, the facilities already there, and the goods it adds.

Options beyond the goal: `large_pads` keeps every port large-pad (planetary
outposts, never the medium-pad orbital ones); `asteroid` adds an Asteroid
Base on a ringed body (icy rings first) and saves T2 points for it;
`keep_ports` makes the plan's own unbuilt T2/T3 ports the targets, on their
bodies and in their order, instead of picking new ones.

It inherits the planner's caveats: slot counts are guesses unless set on the
plan, escalation is community-derived, economies are estimated. Treat the
result as a strong first draft to edit, not the answer.
"""
from __future__ import annotations

from collections import Counter

import colonisation_model as cm

GOALS = {
    "balanced": {"sec": 1.0, "tech": 1.0, "wealth": 1.0, "sol": 1.0, "dev": 1.0, "pop": 0.6},
    "population": {"sec": 0.6, "tech": 0.6, "wealth": 0.8, "sol": 1.2, "dev": 1.0, "pop": 1.5},
    "wealth": {"sec": 0.5, "tech": 0.5, "wealth": 2.0, "sol": 1.0, "dev": 1.0, "pop": 0.6},
    "tech": {"sec": 0.5, "tech": 2.0, "wealth": 0.5, "sol": 0.5, "dev": 1.2, "pop": 0.6},
    "security": {"sec": 2.0, "tech": 0.5, "wealth": 0.5, "sol": 1.0, "dev": 1.0, "pop": 0.6},
    # Most construction commodities on sale in-system (and the tonnage they
    # cover): scores still count, at half weight; see _market_gain.
    "markets": {"sec": 0.5, "tech": 0.5, "wealth": 0.5, "sol": 0.5, "dev": 0.5, "pop": 0.5},
    # Max the system: what's known to matter in game — population (it fills
    # the markets), bulk construction goods (orbital large-pad best) and
    # services — with security kept above a floor; see cm.goal_score.
    "max": {"sec": 0.6, "tech": 0.3, "wealth": 0.3, "sol": 0.4, "dev": 0.4, "pop": 2.0},
}
MARKET_GOALS = ("markets", "max")
PRIMARY = {"t3": "ocellus", "t2": "coriolis"}
OUTPOST_FOR_GOAL = {"tech": "outpost_scientific", "security": "outpost_military"}
EXCLUDED = {"inst_pirate", "outpost_pirate"}   # contraband + security hit; never a goal here
DEFAULTS = {"goal": "balanced", "primary": "t3", "extra_t3": 2, "max_sites": 30, "dodec": False,
            "asteroid": False, "large_pads": False, "keep_ports": False}

_KIND_HUB = {"elw": 10, "water": 7, "ammonia": 7, "gas_giant": 4, "exotic_star": 3,
             "hmc": 2, "metal_rich": 2, "rocky": 2, "rocky_ice": 2, "icy": 1, "star": 1}


def options(raw: dict | None) -> dict:
    o = {**DEFAULTS, **{k: v for k, v in (raw or {}).items() if k in DEFAULTS}}
    if o["goal"] not in GOALS:
        o["goal"] = DEFAULTS["goal"]
    if o["primary"] not in ("t3", "t2", "outpost"):
        o["primary"] = DEFAULTS["primary"]
    o["extra_t3"] = max(0, min(4, int(o["extra_t3"])))
    o["max_sites"] = max(3, min(80, int(o["max_sites"])))
    for k in ("dodec", "asteroid", "large_pads", "keep_ports"):
        o[k] = bool(o[k])
    return o


def _hub_score(v, children) -> float:
    s = _KIND_HUB.get(v["kind"], 0)
    # Every planet is a star's "child"; only moons cluster around a planet.
    if v["kind"] in ("star", "exotic_star"):
        children = []
    for c in children:
        if c["landable"]:
            s += 1.5 * c["slots"]["surface"] + c["bio"] * 0.5 + c["geo"] * 0.3
            s += 1 if c["terraformable"] else 0
    s += 2 if v["reserve"] in ("PristineResources", "MajorResources") else 0
    # The body's own traits boost what links to a port on it: terraformable
    # (Agriculture), volcanism (Extraction), bio/geo (Agriculture, High Tech,
    # Tourism) — colonisation_facilities.json link_modifiers.
    s += 3 if v["terraformable"] else 0
    s += 0.5 if v["volcanism"] else 0
    s += 0.5 * min(v["bio"], 4) + 0.3 * min(v["geo"], 4)
    s += v["slots"]["surface"] * 1.0
    # Spare orbital slots are room for installations that link to a port here.
    s += 1.0 * max(0, v["slots"]["orbital"] - 1)
    s -= (v["dist_ls"] or 0) / 20000
    return s


def generate(rec: dict, catalogue: dict, opts: dict | None = None,
             slots: dict | None = None, totals: dict | None = None,
             keep: list[dict] | None = None, ports: list[dict] | None = None) -> dict:
    """Markets: a greedy build can't see that some goods only come from where a
    port stands (Insulating Membrane: an orbital Refinery port) while others
    can be linked in later, so several candidate layouts are built — how hard
    to favour location-bound goods, plus the balanced layout — and the one
    whose forecast sells the most (then the most tonnage, then the best
    scores) wins. Other goals: one pass."""
    o = options(opts)
    if o["goal"] not in MARKET_GOALS:
        return _generate(rec, catalogue, o, slots, totals, keep, scarce=5, ports=ports)
    best = None
    goal = o["goal"]
    for variant, g_goal, scarce in ((goal, goal, 1), (goal, goal, 5), (goal, goal, 20), ("balanced", "balanced", 5)):
        g = _generate(rec, catalogue, {**o, "goal": g_goal}, slots, totals, keep, scarce=scarce, ports=ports)
        fc = cm.forecast({"system": rec.get("name"), "sites": g["sites"], "slots": slots or {},
                          "slot_totals": totals or {}}, rec, catalogue)
        mk = fc["markets"]
        if goal == "max":
            rank = (fc["goal_score"]["total"], -len(fc["warnings"]))
        else:
            rank = (mk["count"], mk["haul_covered"] or 0, strong_links(fc),
                    sum(fc["scores"][k] for k in cm.SCORE_KEYS), -len(fc["warnings"]))
        if best is None or rank > best[0]:
            best = (rank, g, variant)
    g = {**best[1], "options": o}
    if best[2] == "balanced":
        g["notes"] = g["notes"] + [("Max the system" if goal == "max" else "Markets")
                                   + ": the balanced layout scored best here, so it's used."]
    return g


def strong_links(fc: dict) -> int:
    """Facilities with an economy that link strongly to a port on their own
    body. The rest reach every market at ~5% — on paper they still put goods
    on sale, but in game such goods come in trickles."""
    return sum(1 for r in fc["sites"] if r["strong_linked"] and r["economy"] not in (None, "colony"))


def _generate(rec: dict, catalogue: dict, o: dict, slots: dict | None, totals: dict | None,
              keep: list[dict] | None, scarce: float, ports: list[dict] | None = None) -> dict:
    """One greedy pass: {sites[], options, notes[]} — a plan's sites in build order.

    `keep`: sites that already exist (or are already under way), in build
    order, the first being the primary port. They stay as they are, at the
    front; everything else is planned around them — their slots, points,
    ports and economies all count. For a system someone started building
    before having a plan (HIP 17465: an outpost and two relays in)."""
    weights = GOALS[o["goal"]]
    facs = {f["id"]: f for f in catalogue["facilities"]}
    esc = catalogue["escalation"]
    mult = catalogue["score_multipliers"]
    mods = catalogue["link_modifiers"]
    views = cm.body_views(rec, slots, totals)
    notes: list[str] = []
    if not views:
        return {"sites": [], "options": o, "notes": ["No scanned bodies in this system."]}
    exotic = any(v["kind"] == "exotic_star" for v in views)
    feats = {v["name"]: cm.body_features(v, exotic) for v in views}
    kids: dict[str, list] = {}
    for v in views:
        if v["parent"]:
            kids.setdefault(v["parent"], []).append(v)

    free = {(v["name"], loc): v["slots"][loc] for v in views for loc in ("orbital", "surface")}
    sites: list[dict] = []
    port_bodies: set[str] = set()
    count = Counter()

    def place(fid, body):
        f = facs[fid]
        free[(body["name"], f["location"])] -= 1
        if f["port"]:
            port_bodies.add(body["name"])
        count[fid] += 1
        sites.append({"uid": f"g{len(sites)}", "facility": fid, "body": body["name"],
                      "status": "plan", "name": ""})

    vby = {v["name"]: v for v in views}
    keep = [k for k in (keep or []) if k.get("facility") in facs]
    kept_ports: list[tuple[str, dict]] = []
    for k in keep:
        f = facs[k["facility"]]
        b = vby.get(k.get("body"))
        if b:
            free[(b["name"], f["location"])] -= 1
            if f["port"]:
                port_bodies.add(b["name"])
                kept_ports.append((f["id"], b))
        count[f["id"]] += 1
        sites.append({**k, "uid": k.get("uid") or f"k{len(sites)}"})

    # 1. Hub + primary port.
    if keep:
        primary = keep[0]["facility"]
        hub = vby.get(keep[0].get("body"))
        if hub is None:
            orbitable = [v for v in views if v["slots"]["orbital"] > 0] or views
            hub = max(orbitable, key=lambda v: _hub_score(v, kids.get(v["name"], [])))
        notes.append(f"Kept the {len(keep)} site{'s' if len(keep) != 1 else ''} already there "
                     f"(primary {facs[primary]['name']}{' on ' + hub['short'] if keep[0].get('body') else ''}); "
                     "planned the rest around them.")
    else:
        orbitable = [v for v in views if free[(v["name"], "orbital")] > 0]
        if not orbitable:
            return {"sites": [], "options": o,
                    "notes": ["No body has an orbital slot — set slots on the bodies first."]}
        hub = max(orbitable, key=lambda v: _hub_score(v, kids.get(v["name"], [])))
        primary = PRIMARY.get(o["primary"]) or OUTPOST_FOR_GOAL.get(o["goal"], "outpost_commercial")
        place(primary, hub)
        kept_ports.append((primary, hub))
        notes.append(f"Hub: {hub['short']} ({hub['class']}) — primary {facs[primary]['name']} here.")
        if o["primary"] == "t3":
            notes.append("A T3 primary costs no points but is ~243,000 t inside the 4-week deadline — "
                         "a squad job. Choose a Coriolis primary (~70,500 t) to go solo.")

    # 2. Target T3 ports, best first — each on its own body. Facilities link
    # strongly only to the highest-tier port on their body, so a second big
    # port beside the first gains little; it goes on the next best body and
    # only doubles up when nothing else has a free slot.
    hub_family = {hub["name"], hub["parent"]} | {c["name"] for c in kids.get(hub["name"], [])}
    targets = []

    markets = o["goal"] in MARKET_GOALS
    maxing = o["goal"] == "max"
    # Goods already on sale (each port's own economies are at base weight,
    # which clears the market floor) — counted by location, because some only
    # sell at orbital or at surface markets (Insulating Membrane: orbital
    # Refinery only).
    def port_goods(fid, v):
        return cm.produces(cm.port_base(facs[fid], v, catalogue), facs[fid]["location"], catalogue)

    have_goods: set[str] = set()
    for fid, b in kept_ports:
        have_goods |= port_goods(fid, b)

    ce = catalogue.get("commodity_economies") or {}

    def location_bound(k, loc):
        # Every producer of k is restricted to this location: only a port
        # built here, on the right body, can ever sell it (supporting
        # facilities can't add it later).
        prods = ce.get(k, {}).get("produced") or []
        return bool(prods) and all(pr["only"] == loc for pr in prods)

    def new_econ(v, fid):
        if not markets:
            return 0
        loc = facs[fid]["location"]
        return sum(scarce if location_bound(k, loc) else 1 for k in port_goods(fid, v) - have_goods)

    def next_lpp():
        land = [v for v in views if v["landable"] and free[(v["name"], "surface")] > 0]
        land.sort(key=lambda v: (v["name"] in port_bodies, -new_econ(v, "lpp"), -(v["name"] in hub_family),
                                 -v["slots"]["surface"], -(v["bio"] + v["geo"]), v["dist_ls"] or 0))
        return land[0] if land else None

    def next_orbital():
        orb = [v for v in views if free[(v["name"], "orbital")] > 0]
        orb.sort(key=lambda v: (v["name"] in port_bodies, -new_econ(v, "orbis"),
                                -_hub_score(v, kids.get(v["name"], []))))
        return orb[0] if orb else None

    fixed = [(p["facility"], vby[p["body"]]) for p in (ports or [])
             if o["keep_ports"] and p.get("facility") in facs and p.get("body") in vby]
    for fid, b in fixed:
        targets.append((fid, b))
        free[(b["name"], facs[fid]["location"])] -= 1
        port_bodies.add(b["name"])
        have_goods.update(port_goods(fid, b))
    if fixed:
        notes.append(f"Kept your {len(fixed)} planned port{'s' if len(fixed) != 1 else ''} where and in the order you put them.")
    for n in range(0 if fixed else o["extra_t3"]):
        picks = [("lpp", next_lpp), ("orbis", next_orbital)]
        if n % 2:
            picks.reverse()
        for fid, pick in picks:
            b = pick()
            if b:
                targets.append((fid, b))
                free[(b["name"], facs[fid]["location"])] -= 1   # reserve the slot
                port_bodies.add(b["name"])                       # facilities may link to it already
                have_goods.update(port_goods(fid, b))
                break
    # A tech broker means a Dodec: it takes the first orbital T3 target, or
    # the primary if there isn't one (same tier and points, a bit heavier).
    if o["dodec"] and not fixed:
        i = next((n for n, (fid, _) in enumerate(targets) if fid == "orbis"), None)
        if i is not None:
            targets[i] = ("dodec", targets[i][1])
        elif primary == "ocellus":
            primary = sites[0]["facility"] = "dodec"
            count["dodec"] += 1
            notes.append("Dodec as the primary port for its tech broker (~270,000 t).")
        else:
            notes.append("No orbital T3 port to make a Dodec — add an extra T3 port or use a T3 primary.")
    # An Asteroid Base needs an asteroid site. Only rings and belts have them,
    # but not every ring does (Synuefai HR-T d4-7 13: an icy ring, and its
    # one site an ordinary orbital), so only bodies whose site you've ticked
    # in the slots table count. Icy rings first (the author's pick, for the look).
    if o["asteroid"] and not any(fid == "asteroid" for fid, _ in targets + kept_ports):
        ringed = [v for v in views if v["asteroid_site"] and free[(v["name"], "orbital")] > 0 and v["name"] not in port_bodies]
        ringed.sort(key=lambda v: ("Icy" not in v.get("ring_classes", []), v["dist_ls"] or 0))
        if ringed:
            b = ringed[0]
            targets.append(("asteroid", b))
            free[(b["name"], "orbital")] -= 1
            port_bodies.add(b["name"])
            have_goods.update(port_goods("asteroid", b))
        else:
            notes.append("Asteroid Base: no asteroid site ticked in the slots table. Find a ring or belt with an "
                         "asteroid construction site in game and tick it there.")
    for fid, b in targets:
        rings = "/".join(b.get("ring_classes") or []).lower()
        notes.append(f"{facs[fid]['name']} target: {b['short']} ({b['class']}"
                     f"{', ' + rings + ' rings' if fid == 'asteroid' and rings else ''}).")

    # Port economy mixes, kept up to date as facilities go in, so the markets
    # goal can price what each placement adds to the system's markets.
    exotic_sys = exotic
    port_list = list(kept_ports) + [(fid, b) for fid, b in targets]
    anchor: dict[str, int] = {}
    for i, (fid, b) in enumerate(port_list):
        cur = anchor.get(b["name"])
        if cur is None or facs[fid]["tier"] > facs[port_list[cur][0]]["tier"]:
            anchor[b["name"]] = i
    mixes = [cm.base_mix(cm.port_base(facs[fid], b, catalogue), feats[b["name"]], catalogue, b["kind"])
             for fid, b in port_list]
    weights_k = cm.commodity_weights(catalogue)

    def market_now(mx):
        made = set()
        for (fid, b), m in zip(port_list, mx):
            made |= cm.produces(cm.market_economies(m, catalogue), facs[fid]["location"], catalogue)
        return made

    def orbital_now(mx):
        # Goods in bulk at an orbital large-pad port — where you'd rather buy.
        made = set()
        for (fid, b), m in zip(port_list, mx):
            if facs[fid]["location"] == "orbital" and facs[fid]["pad"] == "L":
                made |= cm.produces(cm.market_economies(m, catalogue), "orbital", catalogue)
        return made

    def mixes_with(f, b):
        out = []
        for i, (pfid, pb) in enumerate(port_list):
            m = Counter(mixes[i])
            m[f["economy"]] += cm.link_weight(f, anchor.get(b["name"]) == i, catalogue)
            out.append(m)
        return out

    # What's already standing feeds the port mixes too.
    for k in keep:
        f = facs[k["facility"]]
        if not f["port"] and f["economy"] and f["economy"] != "colony" and vby.get(k.get("body")):
            mixes[:] = mixes_with(f, vby[k["body"]])
    made_now = market_now(mixes)
    orbital_made = orbital_now(mixes)

    def _market_gain(f, b) -> float:
        if not markets or not f["economy"] or f["economy"] == "colony":
            return 0.0
        mx = mixes_with(f, b)
        after = market_now(mx)
        gained, lost = after - made_now, made_now - after
        v = (6.0 * (len(gained) - len(lost))
             + 60.0 * (sum(weights_k.get(k, 0) for k in gained) - sum(weights_k.get(k, 0) for k in lost)))
        if maxing:
            v += 3.0 * len(orbital_now(mx) - orbital_made)
        return v

    # 3. Greedy fill — from the points the existing sites leave.
    t2 = facs[primary]["gives"]["t2"]
    t3 = facs[primary]["gives"]["t3"]
    prior_ports = 0
    built = [primary]
    for k in keep[1:]:
        f = facs[k["facility"]]
        c, _ = cm.escalated_cost(f, prior_ports, esc)
        if f["port"] and f["tier"] >= 2:
            prior_ports += 1
        t2 += f["gives"]["t2"] - c["t2"]
        t3 += f["gives"]["t3"] - c["t3"]
        built.append(f["id"])

    def value(f, b) -> float:
        eff = cm.site_effects(f, False, mult)
        v = sum(weights.get(k, 0) * eff.get(k, 0) for k in cm.SCORE_KEYS)
        if maxing and sec_now[0] < cm.SECURITY_FLOOR:
            v += 0.8 * eff.get("sec", 0)          # under the floor: security counts extra
        v += weights["pop"] * (f["effects"]["pop"] + f["effects"]["mpop"]) * 0.5
        if f["economy"] and f["economy"] != "colony" and b["name"] in port_bodies:
            m = mods.get(f["economy"], {})
            syn = 1.5
            if feats[b["name"]] & set(m.get("boost", [])):
                syn *= 1.5
            if feats[b["name"]] & set(m.get("reduce", [])):
                syn *= 0.3
            v += syn
        if pending:
            nxt = cm.escalated_cost(facs[pending[0][0]], prior_ports, esc)[0]
            short3 = nxt["t3"] - t3
            if nxt["t2"] - t2 > 0:
                # A T2 port (Coriolis, Asteroid Base) is waiting on T2:
                # earn it with T1 builds, don't spend it.
                v += 3.0 * f["gives"]["t2"] - 3.0 * f["needs"]["t2"]
            elif short3 > 0:
                v += 3.0 * f["gives"]["t3"]
                # T1 builds earn the T2 that T2 builds spend.
                if t2 < 1:
                    v += 3.0 * f["gives"]["t2"]
                else:
                    v += 0.8 * f["gives"]["t2"]
        else:
            v += 0.3 * f["gives"]["t2"]
        # Strong-link services (a Satellite's UC & VG, a Pirate Base's black
        # market…) only reach a port on the same body (DaftMav v3).
        if f.get("strong_unlocks") and b["name"] in port_bodies:
            v += 2.0 * len(f["strong_unlocks"])
        v += _market_gain(f, b)
        v -= 2.0 * count[f["id"]]
        v -= (b["dist_ls"] or 0) / 100000
        return v

    def port_mix(f, b):
        # A new port's mix: its own economies, everything already on its body
        # strongly, the rest weakly.
        m = cm.base_mix(cm.port_base(f, b, catalogue), feats[b["name"]], catalogue, b["kind"])
        for s in sites:
            sf = facs[s["facility"]]
            if not sf["port"] and sf["economy"] and sf["economy"] != "colony":
                m[sf["economy"]] += cm.link_weight(sf, s.get("body") == b["name"], catalogue)
        return m

    def outpost_value(f, b) -> float:
        eff = cm.site_effects(f, False, mult)
        v = sum(weights.get(k, 0) * eff.get(k, 0) for k in cm.SCORE_KEYS)
        v += 0.8 * f["gives"]["t2"]
        room = free[(b["name"], "orbital")] + free[(b["name"], "surface")] - 1
        v += 1.2 * min(max(room, 0), 8)
        v += 1.5 * sum(1 for s in sites if s.get("body") == b["name"] and not facs[s["facility"]]["port"]
                       and facs[s["facility"]]["economy"] not in (None, "colony"))
        made = made_now | cm.produces(cm.market_economies(port_mix(f, b), catalogue), f["location"], catalogue)
        gained = made - made_now
        v += 6.0 * len(gained) + 60.0 * sum(weights_k.get(k, 0) for k in gained)
        v -= 2.0 * count[f["id"]]
        return v

    # Security so far, for the max goal's floor.
    sec_now = [sum(cm.site_effects(facs[s["facility"]], i == 0, mult).get("sec", 0) for i, s in enumerate(sites))]

    pending = list(targets)
    while len(sites) < o["max_sites"]:
        if pending:
            fid, b = pending[0]
            c, _ = cm.escalated_cost(facs[fid], prior_ports, esc)
            if t3 >= c["t3"] and t2 >= c["t2"]:
                sites.append({"uid": f"g{len(sites)}", "facility": fid, "body": b["name"],
                              "status": "plan", "name": ""})
                count[fid] += 1
                t3 -= c["t3"]; t2 -= c["t2"]
                prior_ports += 1
                built.append(fid)
                sec_now[0] += cm.site_effects(facs[fid], False, mult).get("sec", 0)
                pending.pop(0)
                continue
        best = None
        for f in facs.values():
            if f["id"] in EXCLUDED:
                continue
            if f["port"]:
                if not markets or f["tier"] != 1 or (o["large_pads"] and f["pad"] != "L"):
                    continue
                for b in views:
                    if b["name"] in port_bodies or free[(b["name"], f["location"])] <= 0:
                        continue
                    if f["location"] == "surface" and not b["landable"]:
                        continue
                    val = outpost_value(f, b)
                    if best is None or val > best[0]:
                        best = (val, f, b)
                continue
            if not cm._prereq_met(f["prereq"], built):
                continue
            if t2 < f["needs"]["t2"] or t3 < f["needs"]["t3"]:
                continue
            for b in views:
                if free[(b["name"], f["location"])] <= 0:
                    continue
                if f["location"] == "surface" and not b["landable"]:
                    continue
                val = value(f, b)
                if best is None or val > best[0]:
                    best = (val, f, b)
        if best is None or (best[0] <= 0.5 and not pending):
            break
        _, f, b = best
        if f["port"]:
            port_list.append((f["id"], b))
            anchor[b["name"]] = len(port_list) - 1
            mixes.append(port_mix(f, b))
            place(f["id"], b)
            made_now = market_now(mixes)
            orbital_made = orbital_now(mixes)
            sec_now[0] += cm.site_effects(f, False, mult).get("sec", 0)
            notes.append(f"{f['name']} on {b['short']}: anchors its body so the facilities there link strongly.")
            t2 += f["gives"]["t2"]
            built.append(f["id"])
            continue
        place(f["id"], b)
        sec_now[0] += cm.site_effects(f, False, mult).get("sec", 0)
        if f["economy"] and f["economy"] != "colony":
            mixes[:] = mixes_with(f, b)
            made_now = market_now(mixes)
            orbital_made = orbital_now(mixes)
        t2 += f["gives"]["t2"] - f["needs"]["t2"]
        t3 += f["gives"]["t3"] - f["needs"]["t3"]
        built.append(f["id"])

    for fid, b in pending:
        notes.append(f"Couldn't fit {facs[fid]['name']} on {b['short']} within {o['max_sites']} sites "
                     f"and the slots — raise the site limit or set real slot counts.")
    return {"sites": sites, "options": o, "notes": notes}
