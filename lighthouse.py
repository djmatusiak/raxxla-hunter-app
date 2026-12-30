"""lighthouse.py — the link to Raxxla Lighthouse (https://raxxla.app).

Your squad lists the systems it wants there. This app fetches that list, checks
it against your own journals here on this computer, and sends one system when
you press Send. Lighthouse is never told what else you have visited, and nothing
is sent by itself unless you switch that on: for your squad's faction, and for the
commanders on its contact list (see below).
It can also fill in your profile there, and your combat bonds for
a job you are flying on, the same way.

This app has no password for Lighthouse. A one-time code gets it a key of its
own, which can only read the list and answer it, and which you can switch off on
the website. The key travels in the request body, never in the address, because
addresses end up in logs (net_gateway's own among them). That also means it can't
follow a redirect to another site: urllib drops the body when it follows one.

docs/lighthouse.md describes the messages.
"""
from __future__ import annotations

import base64
import functools
import hashlib
import json
import os
import platform
import re
import threading
import time
import urllib.error
import urllib.parse
from datetime import datetime, timezone

import bio_values
import claims
import colonisation_data
import colonisation_finder
import contact_watch
import contacts
import faction_watch
import faction_work
import net_gateway
import powerplay
import rarity_detectors
import stellar
import system_export
from body_value import body_value
from config import CFG
from version import VERSION as HUNTER

_TEST = os.environ.get("RAXXLA_LIGHTHOUSE_URL", "")     # for trying both apps on one computer: _url()
# A test keeps its link in a file of its own, never in place of the real one.
STORE = CFG.library_dir / ("lighthouse-test.json" if _TEST and net_gateway.on_this_computer(_TEST) else "lighthouse.json")
GONE = "This Hunter is not connected any more"      # how Lighthouse's answer to an unknown key starts
FORMAT, VERSION = "raxxla-hunter/system-survey", 1
SITE = "https://raxxla.app"
# What a squad can ask for. The same keys are in Lighthouse's 0008_hunter_orders.sql.
NEEDS = ("scan", "map", "life", "rings")
PROFILE_FORMAT = "raxxla-hunter/commander"
BONDS_FORMAT = "raxxla-hunter/bonds"
FACTION_FORMAT = "raxxla-hunter/faction"
MERITS_FORMAT = "raxxla-hunter/merits"
WORK_FORMAT = "raxxla-hunter/work"
VISITS_FORMAT = "raxxla-hunter/visits"
SIGHTINGS_FORMAT = "raxxla-hunter/sightings"
MAX_SIGHTINGS = 100     # in one message. The same limit is in Lighthouse's 0034_squad_contacts.sql.
MARKS = ("squad", "ally", "track", "wanted")
WATCH_EVERY = 5 * 60    # seconds between looks at the contact list, while you play
WATCH_REST = 60         # and at the least between two reports
KEEP_REST = 60          # seconds between two updates of the systems your squad keeps
KEEP_SAME = 10 * 60     # and between two surveys of one system, so a scan session is a few messages
KEEP_LOOK = 30 * 60     # and between two looks at that list
PLACE_REST = 60         # seconds between two times you say where you are
MERITS_SEEN_DAYS = 14   # who held a system longer ago than this says little about now
FACTION_DAYS = 60       # an older visit says nothing about today
MAX_SYSTEMS = 100       # in one message. The same limit is in Lighthouse's 0013_squad_faction.sql.
AUTO_REST = 15 * 60     # seconds to leave it after a try that failed
ASKED_EVERY = 5 * 60    # seconds between looks at whether a squad has accepted you
FINISH_EVERY = 10       # and while you are making your login on the website
FINISH_FOR = 15 * 60
WARS = ("war", "civilwar", "election")
MAX_STATIONS = 100      # of one system
MAX_PINS = 2000         # of one system. The same limit is in Lighthouse's 0037_watched_systems.sql.
MAX_CASH_INS = 200      # in one claim. The same limit is in Lighthouse's 0011_hunter_bonds.sql.
# Our name for each career total on your profile: where the journal's Statistics event
# keeps it. The same names are in Lighthouse's 0009_profiles.sql. No credits among them.
CAREER = {
    "systems": ("Exploration", "Systems_Visited"), "jumps": ("Exploration", "Total_Hyperspace_Jumps"),
    "light_years": ("Exploration", "Total_Hyperspace_Distance"), "first_footfalls": ("Exploration", "First_Footfalls"),
    "bio_samples": ("Exobiology", "Organic_Data"), "bounties": ("Combat", "Bounties_Claimed"),
    "combat_bonds": ("Combat", "Combat_Bonds"), "tons_mined": ("Mining", "Quantity_Mined"),
}


class LighthouseError(Exception):
    """Something to show the commander, in plain words."""


too_old = False     # Lighthouse's last answer was that this Hunter has to be updated first


def _url() -> str:
    """RAXXLA_LIGHTHOUSE_URL is for trying both apps on one computer, so only an
    address on this computer counts: the key must never go anywhere else."""
    test = os.environ.get("RAXXLA_LIGHTHOUSE_URL", "")
    if test and net_gateway.on_this_computer(test):
        return test
    return f"{SITE}/api/hunter"


# --- what this computer remembers -------------------------------------------

_busy = threading.RLock()


def _alone(work):
    """One at a time: each of these reads what is stored, asks the site and stores it
    again. Side by side with the automatic one, a Disconnect could be undone."""
    @functools.wraps(work)
    def run(*args, **kwargs):
        with _busy:
            return work(*args, **kwargs)
    return run


def _stored() -> dict:
    try:
        data = json.loads(STORE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load() -> dict:
    """{"key", "commander", "orders", "checked_at"}, or {} when not connected."""
    data = _stored()
    if not data.get("key"):
        return {}
    for j in data.get("jobs", []):      # saved by a version that only knew one rate
        j.setdefault("station", "")
        j["progress"] = _progress(j)
        j["rates"] = _rates(j)
    return data


def _save(data: dict) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    # Only you may read it, on systems that keep such permissions. On Windows your
    # user folder already sees to that.
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp, STORE)


# --- talking to the site ----------------------------------------------------

def _ask(action: str, **more) -> dict:
    global too_old
    body = json.dumps({"v": VERSION, "app": HUNTER, "action": action, **more}).encode("utf-8")
    try:
        answer = net_gateway.fetch_json("lighthouse", _url(), method="POST", data=body,
                                        headers={"Content-Type": "application/json"}, timeout=30)
    except urllib.error.HTTPError as e:
        try:
            said = json.loads(e.read().decode("utf-8")).get("error")
            too_old = e.code == 426
        except (ValueError, AttributeError, OSError):
            said = None
        if isinstance(said, str) and said.startswith(GONE):
            STORE.unlink(missing_ok=True)       # the key is no use now, so the page asks for a new code
        raise LighthouseError(said if isinstance(said, str) else f"Lighthouse could not answer ({e.code}). Try again later.") from None
    except net_gateway.NetworkRefused as e:
        raise LighthouseError(f"Nothing was sent: {e}.") from None
    except ValueError:
        answer = None
    except OSError:
        raise LighthouseError("Could not reach Lighthouse. Check your connection and try again.") from None
    if not isinstance(answer, dict):
        raise LighthouseError("Lighthouse gave an answer this version does not understand.")
    too_old = False
    return answer


def _link() -> dict:
    link = load()
    if not link:
        raise LighthouseError("Connect this Hunter to Lighthouse first.")
    return link


@_alone
def connect(code: str, commander: str) -> None:
    # The computer's name, so you can tell two of them apart on the website.
    answer = _ask("connect", code=code.strip(), commander=commander, label=platform.node()[:60])
    if not isinstance(answer.get("key"), str) or not answer["key"]:
        raise LighthouseError("Lighthouse gave an answer this version does not understand.")
    _save({"key": answer["key"], "commander": commander, "orders": [], "checked_at": None})


# --- asking to join a squad ---------------------------------------------------
# Without an account: the squad gets your commander name and squadron from the journals and
# decides. The key it hands out becomes this Hunter's own once you have a login there.

def asking() -> dict:
    """{"key", "squad", "commander", "squadron", "status", "asked_at"} of your request to join a squad, or {}."""
    ask = _stored().get("ask")
    return ask if isinstance(ask, dict) and ask.get("key") else {}


def _handle(code: str) -> str:
    """The squad's code, also out of a whole raxxla.app/join/... link."""
    return code.strip().rstrip("/").rsplit("/", 1)[-1][:40]


def who(login: dict | None, configured: str | None) -> tuple[str, str]:
    """Your commander and squadron as the journals have them."""
    name, squadron = ((login or {}).get(k) or "" for k in ("commander", "squadron"))
    if not name:
        raise LighthouseError("Hunter has not read your commander name yet. Start the game once, then try again.")
    if configured and configured.casefold() != name.casefold():
        raise LighthouseError(f"You last played as CMDR {name}, but Hunter is set to CMDR {configured}. Log in to the game as the one who is joining, or change the setting.")
    return name, squadron


def find_squad(code: str) -> dict:
    answer = _ask("squad", squad=_handle(code))
    if not all(isinstance(answer.get(k), str) and answer[k] for k in ("name", "handle")):
        raise LighthouseError("Lighthouse gave an answer this version does not understand.")
    return {"name": answer["name"], "handle": answer["handle"]}


@_alone
def ask_to_join(code: str, commander: str, squadron: str) -> None:
    if load():
        raise LighthouseError("This Hunter is connected already. Join from the website.")
    answer = _ask("ask", squad=_handle(code), commander=commander, squadron=squadron, label=platform.node()[:60])
    if not all(isinstance(answer.get(k), str) and answer[k] for k in ("key", "name")):
        raise LighthouseError("Lighthouse gave an answer this version does not understand.")
    _save({"ask": {"key": answer["key"], "squad": answer["name"], "commander": commander, "squadron": squadron,
                   "status": "asked", "asked_at": _now()}})


@_alone
def look_asked() -> str:
    """What the squad has said. Once you have your login there, this connects Hunter."""
    ask = asking()
    if not ask:
        return ""
    status = _ask("asked", key=ask["key"]).get("status")
    if status == "connected":
        _save({"key": ask["key"], "commander": ask["commander"], "orders": [], "checked_at": None})
    elif status in ("asked", "in", "declined", "gone"):
        if status != ask["status"]:
            _save({"ask": {**ask, "status": status}})
    else:
        raise LighthouseError("Lighthouse gave an answer this version does not understand.")
    return status


@_alone
def welcome() -> str:
    """The address where you make your login. It works for 24 hours, and only for you."""
    ask = asking()
    if not ask:
        raise LighthouseError("Ask to join a squad first.")
    token = _ask("welcome", key=ask["key"]).get("token")
    if not isinstance(token, str) or not re.fullmatch(r"[0-9A-Za-z-]{20,100}", token):
        raise LighthouseError("Lighthouse gave an answer this version does not understand.")
    _save({"ask": {**ask, "finishing_at": _now()}})
    return f"{SITE}/welcome#{token}"


@_alone
def take_back() -> None:
    """Forget the request, here and there."""
    ask = asking()
    if ask and ask["status"] in ("asked", "in"):
        _ask("take_back", key=ask["key"])
    if ask:
        STORE.unlink(missing_ok=True)


class Asking:
    """While a request is open, looks now and then whether the squad has answered."""

    def __init__(self):
        self.next = 0.0

    def turn(self, squadron: str | None = None, now: float | None = None) -> None:
        ask, now = asking(), time.time() if now is None else now
        if not ask or ask["status"] not in ("asked", "in") or now < self.next:
            return
        finishing = now - _when(ask.get("finishing_at")) < FINISH_FOR
        self.next = now + (FINISH_EVERY if finishing else ASKED_EVERY)
        try:
            if look_asked() == "connected":
                check(ask["commander"], squadron)
        except LighthouseError:
            self.next = now + (60 if finishing else AUTO_REST)

    def again(self) -> None:
        self.next = 0.0


@_alone
def disconnect() -> bool:
    """Forget the key. True if Lighthouse has also been told to refuse it."""
    link = load()
    STORE.unlink(missing_ok=True)
    try:
        if link:
            _ask("disconnect", key=link["key"])
        return True
    except LighthouseError:
        return False


def _order(raw) -> dict | None:
    """One order, keeping only what this version knows. Orders of a kind it
    doesn't know (a later Lighthouse may have some) are left out."""
    if not isinstance(raw, dict) or raw.get("for") != "squad":
        return None
    text = lambda k: raw[k] if isinstance(raw.get(k), str) else ""
    if not text("id") or not text("system"):
        return None
    needs = raw.get("needs") if isinstance(raw.get("needs"), list) else []
    return {"id": text("id"), "who": text("who"), "system": text("system"), "note": text("note"),
            "needs": [n for n in NEEDS if n in needs], "sent_at": text("sent_at") or None,
            "in_contract": raw.get("in_contract") is True,
            # When anyone in the squad was last there. A Lighthouse that doesn't watch systems has no such key.
            "watched": "seen_at" in raw, "seen_at": text("seen_at") or None}


def _rates(raw: dict) -> dict:
    """What the job pays for 1 credit of bonds: {"any": 2}, or "ship" and "foot" apart.
    Empty when it pays for no bonds. An older Lighthouse only says "rate"."""
    rates = raw["rates"] if isinstance(raw.get("rates"), dict) else {"any": raw.get("rate")}
    return {k: v for k, v in rates.items() if k in ("any", "ship", "foot") and isinstance(v, int) and v > 0}


def _progress(raw: dict) -> dict | None:
    """Credits of bonds that count on the job: yours, yours the client approved, everyone's,
    and how many are wanted. None from a Lighthouse that does not say."""
    p = raw.get("progress")
    if not isinstance(p, dict) or not all(isinstance(p.get(k), int) for k in ("mine", "approved", "all")):
        return None
    return {**{k: p[k] for k in ("mine", "approved", "all")}, "goal": p["goal"] if isinstance(p.get("goal"), int) and p["goal"] > 0 else None}


def _job(raw) -> dict | None:
    """One job you are flying on that is about a faction, or None if it can't be read."""
    if not isinstance(raw, dict):
        return None
    text = lambda k: raw[k] if isinstance(raw.get(k), str) else ""
    if not all(map(text, ("id", "system", "side", "posted_at"))):
        return None
    used = raw.get("used") if isinstance(raw.get("used"), list) else []
    return {"progress": _progress(raw), **{k: text(k) for k in ("id", "ref", "title", "system", "side", "target", "posted_at")},
            "war_from": text("war_from") or None, "closed_at": text("closed_at") or None,
            "rates": _rates(raw), "station": text("station"), "used": [u for u in used if isinstance(u, str)]}


def _push(raw) -> dict | None:
    """A call to action from your squad's leader, or None if it can't be read."""
    if not isinstance(raw, dict):
        return None
    text = lambda k: raw[k] if isinstance(raw.get(k), str) else ""
    count = lambda k: raw[k] if isinstance(raw.get(k), int) else 0
    if not all(map(text, ("id", "system", "title"))):
        return None
    return {**{k: text(k) for k in ("id", "system", "title", "note", "started_by")}, "ends_on": text("ends_on") or None,
            "pilots": count("pilots"), "posts": count("posts"), "joined": raw.get("joined") is True,
            **({"merits": m} if (m := _merits(raw.get("merits"))) else {}), **({"work": w} if (w := _work(raw.get("work"))) else {})}


def _merits(raw) -> dict | None:
    """What a push for a power counts, or None for any other push."""
    if not isinstance(raw, dict) or not isinstance(raw.get("power"), str) or not raw["power"]:
        return None
    count = lambda k: raw[k] if type(raw.get(k)) is int and raw[k] >= 0 else None
    text = lambda k: raw[k] if isinstance(raw.get(k), str) and raw[k] else None
    return {"power": raw["power"], "target": count("target") or None, "total": count("total") or 0, "mine": count("mine"),
            "seen_at": text("seen_at"), "joined_at": text("joined_at")}


def _work(raw) -> dict | None:
    """What a push for a faction counts, or None for any other push."""
    if not isinstance(raw, dict) or not isinstance(raw.get("faction"), str) or not raw["faction"] or raw.get("counts_in") not in ("bonds", "inf"):
        return None
    count = lambda k, d=raw: d[k] if type(d.get(k)) is int and d[k] >= 0 else 0
    text = lambda k: raw[k] if isinstance(raw.get(k), str) and raw[k] else None
    mine = {k: count(k, raw["mine"]) for k in faction_work.COUNTS} if isinstance(raw.get("mine"), dict) else None
    return {"faction": raw["faction"], "counts_in": raw["counts_in"], "target": count("target") or None, "total": count("total"), "mine": mine,
            "seen_at": text("seen_at"), "joined_at": text("joined_at")}


def _open_job(raw) -> dict | None:
    """One job on the galaxy map: one you're on, or one your squad has that you could take."""
    if not isinstance(raw, dict):
        return None
    text = lambda k: raw[k] if isinstance(raw.get(k), str) else ""
    if not all(map(text, ("id", "system", "title"))):
        return None
    work = raw["work"] if isinstance(raw.get("work"), list) else []
    return {**{k: text(k) for k in ("id", "ref", "title", "system", "side", "target", "station")}, "ends_on": text("ends_on") or None,
            "joined": raw.get("joined") is True,
            "work": [{"kind": w["kind"], "item": w["item"] if isinstance(w.get("item"), str) else "", "rate": w["rate"]}
                     for w in work if isinstance(w, dict) and isinstance(w.get("kind"), str) and type(w.get("rate")) is int]}


def _board(raw) -> dict:
    """Those jobs, and how many more are open whose system only the pilots let in may know.
    Empty from a Lighthouse that doesn't say."""
    raw = raw if isinstance(raw, dict) else {}
    jobs = raw["jobs"] if isinstance(raw.get("jobs"), list) else []
    return {"jobs": [j for j in map(_open_job, jobs) if j], "hidden": max(0, raw["hidden"]) if type(raw.get("hidden")) is int else 0}


def _chat(raw) -> dict | None:
    """How many messages are unread in your squad's chat, room by room, and in talks with other squads. Never the messages."""
    if not isinstance(raw, dict):
        return None
    return {k: max(0, raw[k]) for k in ("all", "staff", "talks") if type(raw.get(k)) is int} or None


def _faction(raw) -> dict | None:
    """The faction your squad follows, and when anyone last saw each of its systems."""
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str) or not raw["name"]:
        return None
    text = lambda k: raw[k] if isinstance(raw.get(k), str) else ""
    seen = raw.get("seen") if isinstance(raw.get("seen"), dict) else {}
    return {"name": raw["name"], "squad": text("squad"), "power": text("power"), "seen": {k: v for k, v in seen.items() if isinstance(v, str)}}


def _contacts(raw) -> dict | None:
    """Your squad's contact list. None without a squad, or from a Lighthouse that has no such list."""
    if not isinstance(raw, dict) or not isinstance(raw.get("squad"), str) or not isinstance(raw.get("list"), list):
        return None
    text = lambda c, k: c[k] if isinstance(c.get(k), str) else ""
    return {"squad": raw["squad"], "list": [{"name": text(c, "name"), "mark": c["mark"], "reason": text(c, "reason"), "sent": text(c, "sent") or None}
                                            for c in raw["list"] if isinstance(c, dict) and text(c, "name") and c.get("mark") in MARKS]}


def _keep_contacts(link: dict, raw) -> None:
    was, now = link.get("contacts"), _contacts(raw)
    # You said yes to one squad. Another one has to ask again.
    same = bool(was and now and was["squad"] == now["squad"])
    link["spot"], link["keep"] = bool(link.get("spot") and same), bool(link.get("keep") and same)
    link["contacts"] = now


@_alone
def check(commander: str, squadron: str | None = None) -> None:
    link = _link()
    # Your squadron's name, so that the leader's own Hunter can tell Lighthouse what the squad is called in game.
    answer = _ask("orders", key=link["key"], commander=commander, **({"squadron": squadron} if squadron else {}))
    listed = lambda k: answer[k] if isinstance(answer.get(k), list) else []
    link["orders"] = [o for o in map(_order, listed("orders")) if o]
    link["jobs"] = [j for j in map(_job, listed("jobs")) if j]
    link["pushes"] = [p for p in map(_push, listed("pushes")) if p]
    link["chat"] = _chat(answer.get("chat"))
    link["board"] = _board(answer.get("board"))
    _keep_contacts(link, answer.get("contacts"))
    for k, now in (("sent", link["orders"]), ("sent_deposits", link["orders"]), ("extras", link["orders"]), ("war_sent", link["jobs"])):
        link[k] = {x["id"]: link[k][x["id"]] for x in now if x["id"] in link.get(k, {})}
    was, now = link.get("faction"), _faction(answer.get("faction"))
    # You said yes to one squad. Another one has to ask again.
    link["auto"] = bool(link.get("auto") and was and now and was["squad"] == now["squad"])
    link["faction"] = now
    link.pop("place_sent", None)        # you may have removed it on the website
    link["checked_at"] = _now()
    _save(link)


def find(order_id: str) -> dict:
    order = next((o for o in _link()["orders"] if o["id"] == order_id), None)
    if not order:
        raise LighthouseError("That system is not on the list any more. Check for orders again.")
    return order


@_alone
def send(order: dict, commander: str, data: dict, extras: dict | None = None, plain: dict | None = None) -> None:
    """`plain` is the same survey without anything you ticked, to tell later whether you know more."""
    link = _link()
    answer = _ask("send", key=link["key"], commander=commander, order=order["id"], data=data)
    for o in link["orders"]:
        if o["id"] == order["id"]:
            o["sent_at"] = answer.get("sent_at") if isinstance(answer.get("sent_at"), str) else _now()
    link["sent"] = {**link.get("sent", {}), order["id"]: print_of(plain or data)}
    link["sent_deposits"] = {**link.get("sent_deposits", {}), order["id"]: deposits_print(data)}
    link["extras"] = {**link.get("extras", {}), order["id"]: extras or {}}
    _save(link)


@_alone
def join(push_id: str, commander: str, on: bool) -> None:
    """Tell your squad that you are in a push, or out of it again."""
    link = _link()
    push = next((p for p in link.get("pushes", []) if p["id"] == push_id), None)
    if not push:
        raise LighthouseError("That push is not on the list any more. Check for orders again.")
    answer = _ask("join", key=link["key"], commander=commander, push=push_id, **{"in": on})
    joined = answer.get("joined") is True
    push["pilots"] = max(0, push["pilots"] + joined - push["joined"])
    push["joined"] = joined
    if "merits" in push and (m := _merits(answer.get("merits"))):     # your count starts here
        push["merits"] = m
    if "work" in push and (w := _work(answer.get("work"))):
        push["work"] = w
    _save(link)


def find_push(push_id: str) -> dict:
    push = next((p for p in _link().get("pushes", []) if p["id"] == push_id), None)
    if not push:
        raise LighthouseError("That push is not on the list any more. Check for orders again.")
    return push


def _when(ts: str | None) -> float:
    """Seconds since 1970, or 0 for no time at all."""
    try:
        return datetime.fromisoformat((ts or "")[:19]).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return 0.0


def merits(push: dict, tracker) -> dict:
    """What goes to a push for a power: your merits in that one system since you joined it, and
    who held it when you last saw it. Not your rank, your total, or merits from anywhere else."""
    m = push.get("merits")
    if not m:
        raise LighthouseError("That push is not about merits.")
    if not push["joined"] or not m["joined_at"]:
        raise LighthouseError("Say you are in first.")
    held = powerplay.seen_in(tracker, push["system"])
    if held and time.time() - _when(held["seen_at"]) <= MERITS_SEEN_DAYS * 86400:
        amount = lambda k: held[k] if type(held[k]) is int and 0 <= held[k] < 10 ** 9 else None
        race = next((p for name, p in held["race"] if name.casefold() == m["power"].casefold()), None)
        seen = {"seen_at": held["seen_at"], "power": held["power"], "state": held["state"], "progress": race if race is None or race <= 100 else None,
                "reinforced": amount("reinforced"), "undermined": amount("undermined")}
    else:
        seen = None
    return {"format": MERITS_FORMAT, "version": VERSION, "exported_at": _now(), "system": push["system"], "since": m["joined_at"],
            "merits": powerplay.merits_in(tracker, push["system"], m["joined_at"]), "power": getattr(tracker, "power", None), "seen": seen}


def push_merits(push: dict, tracker) -> dict:
    """A push as the page shows it: one for a power also says what you have to send."""
    if "merits" not in push or not push["joined"] or not push["merits"]["joined_at"]:
        return push
    doc, m = merits(push, tracker), push["merits"]
    look = doc["seen"] and _when(doc["seen"]["seen_at"]) > _when(m["seen_at"])
    return {**push, "ready": {"merits": doc["merits"], "power": doc["power"], "more": doc["merits"] != (m["mine"] or 0), "look": bool(look)}}


@_alone
def send_merits(push: dict, commander: str, data: dict) -> None:
    link = _link()
    answer = _ask("merits", key=link["key"], commander=commander, push=push["id"], data=data)
    for p in link.get("pushes", []):
        if p["id"] == push["id"] and "merits" in p:
            p["merits"] = _merits(answer.get("merits")) or {**p["merits"], "mine": data["merits"]}
    _save(link)


def work(push: dict, d: dict) -> dict:
    """What goes to a push for a faction: what you did for it in that one system since you joined,
    and how that system was when you last saw it. Nothing for other factions or from other systems."""
    w = push.get("work")
    if not w:
        raise LighthouseError("That push is not for a faction.")
    if not push["joined"] or not w["joined_at"]:
        raise LighthouseError("Say you are in first.")
    seen = getattr(d.get("faction_watch"), "latest", {}).get(faction_work.key(push["system"]))
    if seen and time.time() - _when(seen["seen_at"]) > MERITS_SEEN_DAYS * 86400:
        seen = None
    return {"format": WORK_FORMAT, "version": VERSION, "exported_at": _now(), "system": push["system"], "faction": w["faction"], "since": w["joined_at"],
            **faction_work.work_in(d, push["system"], w["faction"], w["joined_at"], w["counts_in"]), "seen": seen}


def push_ready(push: dict, d: dict) -> dict:
    """A push as the page shows it: one that counts something also says what you have to send."""
    if "work" not in push:
        return push_merits(push, d.get("powerplay"))
    if not push["joined"] or not push["work"]["joined_at"]:
        return push
    doc, w = work(push, d), push["work"]
    done = {k: doc[k] for k in faction_work.COUNTS}
    return {**push, "ready": {"work": done, "held": faction_work.held(d, w["faction"]), "more": done != (w["mine"] or dict.fromkeys(done, 0)),
                              "look": bool(doc["seen"]) and _when(doc["seen"]["seen_at"]) > _when(w["seen_at"])}}


@_alone
def send_work(push: dict, commander: str, data: dict) -> None:
    link = _link()
    answer = _ask("work", key=link["key"], commander=commander, push=push["id"], data=data)
    for p in link.get("pushes", []):
        if p["id"] == push["id"] and "work" in p:
            p["work"] = _work(answer.get("work")) or {**p["work"], "mine": {k: data[k] for k in faction_work.COUNTS}}
    _save(link)


def find_job(job_id: str) -> dict:
    job = next((j for j in _link().get("jobs", []) if j["id"] == job_id), None)
    if not job:
        raise LighthouseError("You are not flying on that job any more. Check again.")
    return job


@_alone
def send_bonds(job: dict, commander: str, data: dict) -> None:
    if not data["cash_ins"] and not data["war"]:
        raise LighthouseError("Choose at least one cash-in.")
    link = _link()
    _ask("bonds", key=link["key"], commander=commander, job=job["id"], data=data)
    counted = sum(_counts(job, c)[0] for c in data["cash_ins"])
    for j in link["jobs"]:
        if j["id"] == job["id"]:
            j["used"] = [*j["used"], *(c["at"] for c in data["cash_ins"])]
            if j["progress"]:
                j["progress"] = {**j["progress"], "mine": j["progress"]["mine"] + counted, "all": j["progress"]["all"] + counted}
    if data["war"]:
        link["war_sent"] = {**link.get("war_sent", {}), job["id"]: data["war"]["seen_at"]}
    _save(link)


@_alone
def picture(commander: str) -> bytes:
    """The picture on your own Lighthouse profile."""
    link = _link()
    found = re.fullmatch(r"data:image/jpeg;base64,([A-Za-z0-9+/]+={0,2})", str(_ask("picture", key=link["key"], commander=commander).get("picture") or "")[:200_000])
    if not found:
        raise LighthouseError("There is no picture on your Lighthouse profile yet.")
    try:
        return base64.b64decode(found[1], validate=True)
    except ValueError:
        raise LighthouseError("Lighthouse sent a picture this version does not understand.") from None


def send_profile(commander: str, data: dict) -> None:
    link = _link()
    answer = _ask("profile", key=link["key"], commander=commander, data=data)
    link["profile_at"] = answer.get("sent_at") if isinstance(answer.get("sent_at"), str) else _now()
    link["profile"] = {k: data[k] for k in ("about", "ranks", "stats")}
    _save(link)


def profile_shown(sent: dict | None) -> dict:
    """The places you ticked the last time your profile went."""
    about = (sent or {}).get("about", {})
    return {"location": "system" in about, "carrier_location": "carrier_system" in about}


def profile_changes(sent: dict | None, now: dict) -> list[str] | None:
    """What is different from the profile you sent, or None if this computer has no
    copy of it. Places count only if you chose to show them."""
    if not sent:
        return None
    was, about = sent["about"], now["about"]
    same = lambda *keys: all(was.get(k) == about.get(k) for k in keys)
    out = {"ship": same("ship", "ship_name", "ship_ident"), "carrier": same("carrier_name", "carrier_callsign"),
           "ranks": sent["ranks"] == now["ranks"], "career": sent["stats"] == now["stats"],
           "location": "system" not in was or same("system"), "carrier_location": "carrier_system" not in was or same("carrier_system")}
    return [k for k, ok in out.items() if not ok]


def print_of(doc: dict) -> str:
    """A fingerprint of a survey, to tell whether you know more than you sent. What you
    can tick is left out, so unticking a box is not news."""
    plain = {**doc, "bodies": [{k: v for k, v in b.items() if k != "note"} for b in doc["bodies"]]}
    for k in ("exported_at", "deposits"):
        plain.pop(k, None)
    return hashlib.sha256(json.dumps(plain, sort_keys=True).encode()).hexdigest()


def deposits_print(doc: dict) -> str:
    """The same for the deposits you ticked, so a new one or a new outline is news."""
    return hashlib.sha256(json.dumps(doc.get("deposits"), sort_keys=True).encode()).hexdigest()


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# --- your squad's faction ---------------------------------------------------

def faction_news(link: dict, watch) -> list[dict]:
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - FACTION_DAYS * 86400))
    return watch.news(link["faction"]["name"], link["faction"]["seen"], since) if watch and link.get("faction") else []


def faction_doc(link: dict, watch) -> dict:
    """What goes to your squad's faction page: systems with that faction where your visit is
    the latest. Nothing about you but your name and when you were there."""
    if not link.get("faction"):
        raise LighthouseError("Your squad has not set a faction yet.")
    return {"format": FACTION_FORMAT, "version": VERSION, "exported_at": _now(), "faction": link["faction"]["name"],
            "systems": faction_news(link, watch)[:MAX_SYSTEMS]}


@_alone
def send_faction(commander: str, watch) -> int:
    link = _link()
    doc = faction_doc(link, watch)
    if not doc["systems"]:
        raise LighthouseError("Your squad already has everything you have seen.")
    _ask("faction", key=link["key"], commander=commander, data=doc)
    seen = {k: v for k, v in link["faction"]["seen"].items() if faction_watch.key(k) not in {faction_watch.key(s["system"]) for s in doc["systems"]}}
    link["faction"]["seen"] = {**seen, **{s["system"]: s["seen_at"] for s in doc["systems"]}}
    link["faction_at"] = _now()
    _save(link)
    return len(doc["systems"])


@_alone
def set_auto(on: bool) -> None:
    link = _link()
    if on and not link.get("faction"):
        raise LighthouseError("Your squad has not set a faction yet.")
    link["auto"] = on
    _save(link)


# --- visits to the systems your squad watches -------------------------------

def visits(link: dict, d: dict) -> list[dict]:
    """Systems on your squad's list where your visit is later than anyone's it knows of, latest first."""
    watch, since = d.get("faction_watch"), time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - FACTION_DAYS * 86400))
    out = []
    for o in link.get("orders", []):
        seen = watch.visit(o["system"]) if watch and o.get("watched") else None
        if seen and seen["seen_at"][:19] > max((o.get("seen_at") or "")[:19], since):
            pos = (record(d["systems"], o["system"]) or {}).get("star_pos")
            out.append({**seen, **({"position": list(pos)} if pos else {})})
    return sorted(out, key=lambda s: s["seen_at"], reverse=True)


def visits_doc(link: dict, d: dict) -> dict:
    """What goes to your squad's pages for those systems. Never a system that isn't on its list."""
    return {"format": VISITS_FORMAT, "version": VERSION, "exported_at": _now(), "systems": visits(link, d)[:MAX_SYSTEMS]}


@_alone
def send_visits(commander: str, d: dict) -> None:
    link = _link()
    doc = visits_doc(link, d)
    if not doc["systems"]:
        raise LighthouseError("Your squad already has your latest visits.")
    _ask("visits", key=link["key"], commander=commander, data=doc)
    at = {faction_watch.key(s["system"]): s["seen_at"] for s in doc["systems"]}
    for o in link["orders"]:
        o["seen_at"] = at.get(faction_watch.key(o["system"]), o.get("seen_at"))
    link["visits_at"] = _now()
    _save(link)


@_alone
def set_keep(on: bool) -> None:
    link = _link()
    if on and not link.get("contacts"):     # it comes with every squad, so without it you have none
        raise LighthouseError("You are not in a squad yet, or press Check for orders first.")
    link["keep"] = on
    _save(link)


class Keeper:
    """Keeps the systems on your squad's list up to date as you fly, if you switched that on:
    your visits, and your scans whenever you know more than you sent."""

    def __init__(self) -> None:
        self.problem: str | None = None
        self.again()

    def again(self) -> None:
        self.rest_until = 0.0
        self.sent_at: dict[str, float] = {}     # order id -> when its survey last went

    def turn(self, commander: str, squadron: str | None, d: dict, ready, send_one) -> None:
        """`ready(link)` gives the orders with something new, `send_one(order)` sends one."""
        now = time.time()
        if now < self.rest_until or not load().get("keep"):
            return
        self.rest_until = now + KEEP_REST
        try:
            try:
                if _age(load().get("checked_at")) > KEEP_LOOK:
                    check(commander, squadron)
                self._send(commander, d, ready, send_one, now)
            except LighthouseError:
                # The list may have changed, or you may be in another squad: ask once.
                check(commander, squadron)
                if load().get("keep"):
                    self._send(commander, d, ready, send_one, now)
            self.problem = None
        except LighthouseError as e:
            self.problem, self.rest_until = str(e), now + AUTO_REST

    def _send(self, commander, d, ready, send_one, now) -> None:
        if not load().get("keep"):
            return
        if visits(load(), d):
            send_visits(commander, d)
        for order in ready(load()):
            # One that is part of a survey contract stays your own decision.
            if not order["in_contract"] and now - self.sent_at.get(order["id"], 0) >= KEEP_SAME:
                self.sent_at[order["id"]] = now      # first, so one that is refused doesn't hold up the others
                send_one(order)


def _age(at: str | None) -> float:
    """Seconds since a time of ours, or forever."""
    try:
        return time.time() - datetime.fromisoformat((at or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return float("inf")


# --- where you are, for your own distances ----------------------------------

def _say_place(link: dict, commander: str, here: dict | None) -> None:
    _ask("place", key=link["key"], commander=commander, data=here)
    link["place_sent"] = here["system"] if here else None
    _save(link)


@_alone
def set_place(on: bool, commander: str, here: dict | None) -> None:
    """Whether Lighthouse may know where you are. Only you see it there. Off takes it away at once."""
    link = _link()
    if on and not here:
        raise LighthouseError("Hunter doesn't know where you are yet. Start the game once, then try again.")
    link["place"] = on
    _say_place(link, commander, here if on else None)


class Placer:
    """Keeps that place up to date as you fly, if you switched it on."""

    def __init__(self) -> None:
        self.rest_until = 0.0
        self.problem: str | None = None

    def turn(self, commander: str, here: dict | None) -> None:
        with _busy:
            link, now = load(), time.time()
            if not link.get("place") or not here or now < self.rest_until or link.get("place_sent") == here["system"]:
                return
            try:
                _say_place(link, commander, here)
                self.problem, self.rest_until = None, now + PLACE_REST
            except LighthouseError as e:
                self.problem, self.rest_until = str(e), now + AUTO_REST


class Auto:
    """Sends news of your squad's faction as you fly, if you switched that on."""

    def __init__(self) -> None:
        self.rest_until = 0.0
        self.problem: str | None = None

    def turn(self, commander: str, watch) -> None:
        with _busy:
            link = load()
            if not link.get("auto") or time.time() < self.rest_until or not faction_news(link, watch):
                return
            try:
                try:
                    send_faction(commander, watch)
                except LighthouseError:
                    # The squad may follow another faction by now, or have let you go: ask once.
                    check(commander)
                    if load().get("auto") and faction_news(load(), watch):
                        send_faction(commander, watch)
                self.problem = None
            except LighthouseError as e:
                self.problem, self.rest_until = str(e), time.time() + AUTO_REST


# --- your squad's contacts --------------------------------------------------

def sightings(link: dict, book: dict | None) -> list[dict]:
    """Where you came across someone your squad tracks, and hasn't heard of from you."""
    return contact_watch.news(link["contacts"]["list"], (book or {}).get("people", [])) if link.get("contacts") else []


def sightings_doc(link: dict, book: dict | None) -> dict:
    """What goes to your squad's contact pages. Only commanders on the list marked to be tracked or wanted."""
    if not link.get("contacts"):
        raise LighthouseError("Your squad has no contact list here yet. Check for orders first.")
    return {"format": SIGHTINGS_FORMAT, "version": VERSION, "exported_at": _now(), "squad": link["contacts"]["squad"],
            "sightings": sightings(link, book)[:MAX_SIGHTINGS]}


def _tell(link: dict, commander: str, doc: dict | None) -> None:
    answer = _ask("contacts", key=link["key"], commander=commander, **({"data": doc} if doc else {}))
    _keep_contacts(link, answer.get("contacts"))
    if doc:
        link["contacts_at"] = _now()
    _save(link)


@_alone
def send_sightings(commander: str, book: dict | None) -> None:
    link = _link()
    doc = sightings_doc(link, book)
    if not doc["sightings"]:
        raise LighthouseError("There is nothing new to tell.")
    _tell(link, commander, doc)


@_alone
def set_spot(on: bool) -> None:
    link = _link()
    if on and not link.get("contacts"):
        raise LighthouseError("Your squad has no contact list here yet. Check for orders first.")
    link["spot"] = on
    _save(link)


class Spotter:
    """Fetches your squad's contact list while you play and tells it whom you came across, if you
    switched that on. Outside the game it does nothing."""

    def __init__(self) -> None:
        self.next_look = self.next_report = 0.0
        self.problem: str | None = None

    def again(self) -> None:
        self.next_look = self.next_report = 0.0

    def turn(self, commander: str, book: dict | None) -> None:
        with _busy:
            link, now = load(), time.time()
            if not link.get("spot") or not book or now < self.next_report or not contacts.game_running(book):
                return
            found = sightings(link, book)
            if not found and now < self.next_look:
                return
            try:
                try:
                    _tell(link, commander, sightings_doc(link, book) if found else None)
                except LighthouseError:
                    # You may be in another squad by now: ask once, and that switches it off.
                    check(commander)
                self.problem = None
                self.next_look, self.next_report = now + WATCH_EVERY, now + WATCH_REST
            except LighthouseError as e:
                self.problem, self.next_report = str(e), now + AUTO_REST


# --- your profile -----------------------------------------------------------

def profile(d: dict, *, location: bool = False, carrier_location: bool = False) -> dict:
    """What goes on your Lighthouse profile. Where you are and where your carrier is
    are left out unless you ticked them."""
    ship, carrier, stats = d.get("ship") or {}, d.get("carrier") or {}, d.get("statistics") or {}
    about = {
        "ship": ship.get("type_name"), "ship_name": ship.get("name"), "ship_ident": ship.get("ident"),
        "carrier_name": carrier.get("name"), "carrier_callsign": carrier.get("callsign"),
        "system": d.get("current_system") if location else None,
        "carrier_system": carrier.get("system") if carrier_location else None,
    }
    career = {k: (stats.get(part) or {}).get(name) for k, (part, name) in CAREER.items()}
    played = (stats.get("Exploration") or {}).get("Time_Played")
    career["hours"] = played // 3600 if played else None
    # The game keeps no total of these, so it is what this computer's journals show.
    career["first_discoveries"] = sum(claims.first_discovered_by_you(b) for r in d["systems"].values() for b in _bodies(r))
    return {
        "format": PROFILE_FORMAT, "version": VERSION, "exported_at": _now(),
        "about": {k: v for k, v in about.items() if v},
        "ranks": {k.lower(): v for k, v in (d.get("ranks") or {}).items() if v is not None},
        "stats": {k: int(v) for k, v in career.items() if v},
    }


# --- combat bonds for a job ---------------------------------------------------

def _counts(job: dict, c: dict) -> tuple[int, str | None]:
    """How much of a cash-in this job pays for, and why not when that is nothing."""
    rates, same = job["rates"], lambda name: " ".join((name or "").split()).lower()
    if job["station"] and same(c["station"]) != same(job["station"]):
        return 0, "station"
    if not rates or "any" in rates:
        return c["amount"], None
    if c["ship"] is None:
        return 0, "unknown"
    n = ("ship" in rates) * c["ship"] + ("foot" in rates) * (c["amount"] - c["ship"])
    return n, None if n else "kind"


def job_bonds(job: dict, ledger) -> dict:
    """What you have for one job, for this page only: bonds not cashed in yet, the
    cash-ins that count, and the war as you last saw it. They count from when the job
    was posted, and before that if they are from the same war."""
    if not ledger:
        return {"pending": None, "cash_ins": [], "war": None}
    mine, same = ledger.for_faction(job["side"]), lambda name: " ".join((name or "").split()).lower()
    ends = (job["closed_at"] or "9")[:19]
    since, posted = (job.get("war_from") or job["posted_at"])[:19], job["posted_at"][:19]
    war = ledger.war(job["system"], job["side"])
    # One that was over before the job was posted, or last seen long ago, is an older war.
    if not _war(war) or war["seen_at"][:19] < (posted if war["status"] == "over" else since):
        war = None

    def counts(c: dict) -> bool:
        if posted <= c["at"][:19]:
            return True
        w = c["war"]
        return bool(war and w and since <= c["at"][:19] and w["began"] == war["began"] and w["status"] != "over" and w["type"] in ("war", "civilwar")
                    and same(c["system"]) == same(job["system"]) and same(job["target"]) in ("", same(w["against"])))

    return {
        "pending": mine["pending"],
        "cash_ins": [{**c, "used": c["at"] in job["used"], "here": same(c["system"]) == same(job["system"]),
                      **dict(zip(("counts", "why"), _counts(job, c)))}
                     for c in mine["cash_ins"] if c["at"][:19] <= ends and counts(c)],
        "war": _war(war),
    }


def _war(w: dict | None) -> dict | None:
    return {k: v for k, v in w.items() if k != "began"} if w and w["type"] in WARS and w["seen_at"] else None


def bonds(job: dict, ledger, chosen: list[str]) -> dict:
    """What goes to Lighthouse: the cash-ins you ticked, and the war as you last saw it."""
    have = job_bonds(job, ledger)
    picked = [c for c in have["cash_ins"] if c["at"] in chosen and not c["used"] and c["counts"]]
    if len(picked) > MAX_CASH_INS:
        raise LighthouseError(f"Send up to {MAX_CASH_INS} cash-ins at a time.")
    return {
        "format": BONDS_FORMAT, "version": VERSION, "exported_at": _now(), "faction": job["side"],
        "cash_ins": [{**{k: c[k] for k in ("at", "amount", "system", "station", "bonds", "on_foot", "ship")}, "war": _war(c["war"])} for c in picked],
        "war": have["war"],
    }


# --- what you have on one system --------------------------------------------

def record(systems: dict, name: str) -> dict | None:
    """The system by name, however the person who asked for it typed the capitals."""
    if name in systems:
        return systems[name]
    low = name.lower()
    return next((r for n, r in systems.items() if n.lower() == low), None)


def _bodies(rec: dict) -> list[dict]:
    """Scanned stars and planets. Belt clusters and rings have records of their own
    but are neither."""
    return [b for b in system_export._by_distance(rec) if b.get("star_type") or b.get("planet_class")]


def _tidy(text: str | None, *drop: str) -> str | None:
    """'thin ammonia atmosphere' -> 'Thin ammonia'; the journal's own 'None' -> None."""
    text = (text or "").strip()
    for word in drop:
        text = text.removesuffix(word).strip()
    return text[:1].upper() + text[1:] if text and text != "None" else None


def _type(b: dict) -> str:
    code = b.get("star_type")
    if not code:
        return b["planet_class"]
    known = stellar.CLASSES_BY_CODE.get(code)
    label = stellar.spectral_label(code, b.get("subclass"), b.get("luminosity"))
    return f"{label} ({known['name']})" if known and known["name"] != label and not known["name"].startswith("Class ") else label


def _rings(rec: dict, b: dict, hotspots: list[dict]) -> list[dict]:
    probed = {x["name"] for x in rec["bodies"].values() if x.get("mapped") and x.get("name")}
    found = {h["body"]: h["hotspots"] for h in hotspots}
    return [{"name": r["name"], "type": "Metallic" if r.get("class") == "Metalic" else r.get("class"),
             "probed": r["name"] in probed or r["name"] in found,
             "hotspots": [{"mineral": system_export.mineral(h["commodity"]), "count": h["count"]} for h in found.get(r["name"], [])]}
            for r in b.get("rings") or [] if r.get("name") and not r["name"].endswith("Belt")]


def _life(b: dict) -> list[dict]:
    organic, out = b.get("organic") or {}, []
    for genus in sorted({*organic, *(b.get("genera_present") or [])}):
        o = organic.get(genus) or {}
        status = "sampled" if o.get("analyse") else "seen" if o else "probe"
        out += [{"name": s, "status": status, "value_cr": bio_values.SPECIES_VALUE.get(s)} for s in o.get("species") or [genus]]
    return out


def _parent(rec: dict, b: dict) -> str | None:
    for p in b.get("parents") or []:
        for kind, body_id in p.items():
            if kind != "Null":
                return (rec["bodies"].get(body_id) or {}).get("name")
    return None


def _body(rec: dict, b: dict, hotspots: list[dict], notes: dict[str, str]) -> dict:
    mapped = bool(b.get("mapped")) and not b.get("map_lost")
    out = {
        "id": b.get("id"), "name": b["name"], "kind": "star" if b.get("star_type") else "planet", "type": _type(b),
        "parent": _parent(rec, b), "distance_ls": b.get("distance_ls"),
        "gravity_g": round(b["gravity"] / 9.81, 3) if b.get("gravity") is not None else None,
        "temperature_k": b.get("temperature"),
        "pressure_atm": round(b["surface_pressure"] / 101325, 4) if b.get("surface_pressure") is not None else None,
        "radius_m": b.get("radius"), "mass": b.get("mass_em"), "landable": b.get("landable"),
        "atmosphere": _tidy(b.get("atmosphere"), "atmosphere"), "volcanism": _tidy(b.get("volcanism"), "volcanism"),
        "terraform": _tidy(b.get("terraform")), "reserve": _tidy(b.get("reserve_level"), "Resources"),
        "life_signals": b.get("biological_count") or 0, "geo_signals": b.get("geological_count") or 0,
        "mining_locations": b.get("mining_location_count") or 0, "value_cr": body_value(b),
        "mapped": bool(b.get("mapped")), "first_discovered": claims.first_discovered_by_you(b),
        "first_mapped": mapped and b.get("was_mapped") is False and not b.get("charted_space"),
        "footfall": bool(b.get("footfall")),
        "rings": _rings(rec, b, hotspots), "life": _life(b),
        "materials": [{"name": m["name"].title(), "percent": round(m["percent"], 1), "grade": m.get("grade")}
                      for m in b.get("materials") or [] if m.get("name") and m.get("percent") is not None],
        "finds": [f.detail for f in rarity_detectors.detect_body(b) if f.weight > 0],
    }
    if notes.get(b["name"]):
        out["note"] = notes[b["name"]]
    # Leaving out what isn't known keeps a big system small.
    return {k: v for k, v in out.items() if v not in (None, [], "")}


# The journal's station types in plain words. Any other goes as it is.
STATIONS = {"Coriolis": "Coriolis starport", "Orbis": "Orbis starport", "Ocellus": "Ocellus starport", "Bernal": "Ocellus starport",
            "Dodec": "Dodec starport", "AsteroidBase": "Asteroid base", "Outpost": "Outpost", "CraterOutpost": "Surface outpost",
            "CraterPort": "Surface port", "OnFootSettlement": "Settlement", "SurfaceStation": "Surface station"}


def _stations(rec: dict) -> list[dict]:
    """Stations you docked at, nearest first. When you were there stays out."""
    out = [{"name": s["name"], "type": STATIONS.get(s["type"], s["type"]), "distance_ls": s.get("distance_ls"),
            "economy": _tidy(s.get("economy")), "pads": s.get("pads")} for s in (rec.get("stations") or {}).values()]
    out.sort(key=lambda s: (s["distance_ls"] is None, s["distance_ls"] or 0, s["name"]))
    return [{k: v for k, v in s.items() if v is not None} for s in out[:MAX_STATIONS]]


def _colony(rec: dict) -> dict | None:
    """The colony finder's own rating and its reasons. None before a planet was scanned."""
    if not any(b.get("planet_class") for b in rec["bodies"].values()):
        return None
    s = colonisation_finder.score_system(rec, colonisation_data.load()["body_economies"])
    return {"score": s["score"], "reasons": s["breakdown"], "best": s["highlights"], "economies": s["economies"], "warnings": s["flags"]}


def survey(name: str, rec: dict, hotspots: list[dict], *, notes: dict[str, str] | None = None,
           deposits: list[dict] | None = None) -> dict:
    """One system as Lighthouse gets it. `notes` (body_notes, which are written to be
    shared) and `deposits` (system_export.for_squad) are passed in only when the commander ticked them. Notes on
    the system itself (notes.py) are private and have no way in here."""
    here = [h for h in hotspots if h.get("system_address") == rec.get("system_address")]
    pos = rec.get("star_pos")
    out = {
        "format": FORMAT, "version": VERSION, "exported_at": _now(),
        # Lighthouse compares the name with the one asked for. The address is text
        # because it is too long for a number in a browser.
        "system": {"name": name, "address": str(rec["system_address"]) if rec.get("system_address") else None,
                   "position": list(pos) if pos else None, "from_sol_ly": rec.get("dist_from_sol"),
                   "region": rec.get("region") if isinstance(rec.get("region"), str) else None,
                   "body_count": rec.get("body_count") or None, "all_found": bool(rec.get("fully_fss")),
                   # 0 only when the game said so on arrival, not when you were never told.
                   "population": rec.get("population") or (0 if rec.get("economy_raw") else None),
                   "economy": _tidy(rec.get("economy")), "government": _tidy(rec.get("government")),
                   "allegiance": _tidy((rec.get("allegiance") or "").replace("PilotsFederation", "Pilots Federation")), "security": _tidy(rec.get("security"), "Security"),
                   "stations": _stations(rec), "colony": _colony(rec)},
        "bodies": [_body(rec, b, here, notes or {}) for b in _bodies(rec)],
        "sites": [{"body": p.get("body"), "label": p["label"], "lat": p.get("lat"), "lon": p.get("lon")}
                  for p in rec.get("surface_pois") or [] if p.get("label")],
    }
    if deposits:
        out["deposits"] = deposits
    return out


def have(rec: dict | None, hotspots: list[dict]) -> dict | None:
    """How far you got with each thing a squad can ask for, as [done, of]; `of` is None
    when the journals don't say. None if you have no scans there at all."""
    doc = survey(rec["name"], rec, hotspots) if rec else None
    if not doc or not doc["bodies"]:
        return None
    planets = [b for b in doc["bodies"] if b["kind"] == "planet"]
    rings = [r for b in doc["bodies"] for r in b.get("rings", [])]
    return {
        "scan": [len(doc["bodies"]), doc["system"]["body_count"]],
        "map": [sum(b["mapped"] for b in planets), len(planets)],
        "life": [sum(x["status"] == "sampled" for b in planets for x in b.get("life", [])),
                 sum(max(b["life_signals"], len(b.get("life", []))) for b in planets)],
        "rings": [sum(r["probed"] for r in rings), len(rings)],
    }
