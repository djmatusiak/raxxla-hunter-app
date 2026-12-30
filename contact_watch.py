"""When and where you came across a commander, out of your own journals (contacts.py), and the places
you logged by hand (contact_store.py): the game shows a friend's system but never writes it down.

For your squad's contact list on Lighthouse: only commanders on it who are marked to be tracked or
wanted are ever asked for here. What someone said, your friends list and your wings stay out of it.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

SAME = timedelta(hours=1)       # closer together, in one system, is one encounter. Lighthouse counts the same way.
DAYS = 30                       # how far back a name that is new on the list is looked up
TRACKED = ("track", "wanted")
_HOW = ("fight", "scan", "chat", "logged")
_FACTS = ("ship", "squadron", "legal", "bounty")


def slug(name: str | None) -> str:
    """The way Lighthouse compares names: no capitals, no spaces, no CMDR in front."""
    s = " ".join(str(name or "").split()).lower()
    while s.startswith("cmdr "):
        s = s[5:]
    return s.replace(" ", "")


def _at(ts) -> datetime | None:
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def with_logged(people: list[dict], info: dict, systems: dict) -> list[dict]:
    """People with "logged": [{system, at}] from what you saved about them. Someone the journals never met is added.
    A system you typed gets the game's own spelling, if you have been there."""
    spelled = {n.lower(): n for n in systems}
    logged = {k: [{"system": spelled.get(s["system"].lower(), s["system"]), "at": s["at"]} for s in e.get("seen") or []]
              for k, e in info.items() if e.get("seen")}
    out = [{**p, "logged": logged[p["key"]]} if p.get("key") in logged else p for p in people]
    met = {p.get("key") for p in people}
    return out + [{"key": k, "name": info[k].get("name") or k, "logged": seen} for k, seen in logged.items() if k not in met]


def encounters(person: dict) -> list[dict]:
    """[{seen_at, system, how, ship, squadron, legal, bounty}], oldest first; seen_at is the last moment of it."""
    seen = [{"seen_at": s.get("timestamp"), "system": s.get("system"), "how": "scan", "ship": s.get("ship"), "squadron": s.get("squadron"),
             "legal": s.get("legal_status"), "bounty": s.get("bounty")} for s in person.get("scans", [])]
    seen += [{"seen_at": p.get("timestamp"), "system": p.get("system"), "how": "fight"} for p in person.get("pvp", [])]
    seen += [{"seen_at": m.get("timestamp"), "system": m.get("system"), "how": "chat"} for m in person.get("messages", [])]
    seen += [{"seen_at": s["at"], "system": s["system"], "how": "logged"} for s in person.get("logged", [])]
    out: list[dict] = []
    for x in sorted((x for x in seen if x["system"] and _at(x["seen_at"])), key=lambda x: x["seen_at"]):
        x = {**dict.fromkeys(_FACTS), **x}
        last = next((o for o in reversed(out) if o["system"] == x["system"]), None)
        if last and _at(x["seen_at"]) - _at(last["seen_at"]) <= SAME:
            last.update({k: x[k] for k in _FACTS if x[k] is not None}, seen_at=x["seen_at"], how=min(last["how"], x["how"], key=_HOW.index))
        else:
            out.append(x)
    return out


def news(contacts: list[dict], people: list[dict], now: datetime | None = None) -> list[dict]:
    """Encounters with tracked and wanted contacts that Lighthouse doesn't have from you yet, oldest first."""
    now = now or datetime.now(timezone.utc)
    known, out = {slug(p.get("name")): p for p in people}, []
    for c in contacts:
        if c["mark"] not in TRACKED or slug(c["name"]) not in known:
            continue
        since = max(now - timedelta(days=DAYS), _at(c.get("sent")) or datetime.min.replace(tzinfo=timezone.utc))
        out += [{"name": c["name"], **x} for x in encounters(known[slug(c["name"])]) if since < _at(x["seen_at"]) <= now]
    return sorted(out, key=lambda x: x["seen_at"])
