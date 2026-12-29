"""operations_runs.py — Operations runs with exact start, end, name and pay.

The game writes no accepted/completed event for an Operation and never logs a
reward, but an Operation is its own game session: launching one is a LoadGame,
and so is coming back. Each LoadGame arrives with

    Materials   (just before it)  every engineering material you hold
    Credits     (inside it)       your balance
    ShipLocker  (just after it)   your on-foot materials
    Missions    (just after it)   the Operation by name and mission id

so what a run paid is the difference between the LoadGame that opened it and
the first one after it. PowerplayMerits is logged on its own, inside the run.

Checked 2026-12-26 on the author's journals (161 runs since 4 Sept): every credit
difference is a whole number of thousands, and neither the balance nor any
material ever went DOWN across a run, synthesis included. Bounties aren't in
it: those are vouchers, paid when you cash them.

WHICH LOADS ARE AN OPERATION
----------------------------
GameModeChange says so outright, but only since 3 Sept 2026. Before that: the
load that puts you at an "$Operations_" site, or lists an Operation by name.
A load with the same mission id as the run before it is a relog into that run
(it can come back with a blank name), a different id is the next run.

"On-foot materials" is whatever the locker gained, so anything you looted and
carried out counts along with the reward. The journal can't separate them.
"""
from __future__ import annotations

OPERATIONS = {"Terminal Prosecution", "Biohazard Takedown", "Tactical Takedown", "Reclamation Point",
              "Under Siege", "Rapid Response", "Found Adrift", "Firestorm Rescue"}

EVENTS = {"Materials", "LoadGame", "GameModeChange", "Location", "Missions", "ShipLocker",
          "PowerplayMerits", "Fileheader", "Shutdown"}


def _counts(ev: dict, sections: tuple[str, ...]) -> dict:
    """{internal name: [count, display name]}"""
    out: dict = {}
    for section in sections:
        for m in ev.get(section) or []:
            key = (m.get("Name") or "").lower()
            row = out.setdefault(key, [0, m.get("Name_Localised") or key.capitalize()])
            row[0] += m.get("Count") or 0
    return out


def _gained(before: dict | None, after: dict | None) -> list[dict] | None:
    if before is None or after is None:
        return None
    rows = [{"name": name, "count": n - before.get(key, [0])[0]} for key, (n, name) in after.items()]
    return sorted((r for r in rows if r["count"] > 0), key=lambda r: (-r["count"], r["name"]))


class Tracker:
    def __init__(self):
        self.loads: list[dict] = []
        self._materials = None
        self._last = None   # newest timestamp seen
        self._quit = None   # when the game was last closed, if not loaded since

    def feed(self, ev: dict) -> None:
        event, ts = ev.get("event"), ev.get("timestamp")
        if event in EVENTS:
            self._handle(event, ts, ev)
        if ts:
            self._last = ts

    def _handle(self, event: str, ts: str | None, ev: dict) -> None:
        if event == "Materials":
            self._materials = _counts(ev, ("Raw", "Manufactured", "Encoded"))
            return
        if event == "Shutdown":
            self._quit = ts
            return
        if event == "Fileheader":
            if (ev.get("part") or 1) == 1 and self._quit is None:
                self._quit = self._last  # crashed: no Shutdown
            return
        if event == "LoadGame":
            if self.loads:
                self.loads[-1]["end"] = self._quit or ts
            self._quit = None
            self.loads.append({"start": ts, "end": None, "commander": ev.get("Commander"),
                               "credits": ev.get("Credits"), "materials": self._materials,
                               "locker": None, "mode": None, "at_site": False,
                               "mission_id": None, "name": None, "merits": 0})
            self._materials = None
            return
        if not self.loads:
            return
        load = self.loads[-1]
        if event == "GameModeChange":
            load["mode"] = ev.get("GameMode")
        elif event == "Location":
            load["at_site"] = load["at_site"] or (ev.get("StationName") or "").startswith("$Operations_")
        elif event == "ShipLocker":
            if load["locker"] is None and "Items" in ev:
                load["locker"] = _counts(ev, ("Items", "Components", "Data"))
        elif event == "PowerplayMerits":
            load["merits"] += ev.get("MeritsGained") or 0
        elif event == "Missions" and load["mission_id"] is None:
            active = ev.get("Active") or []
            named = next((m for m in active if m.get("Name") in OPERATIONS), None)
            only = named or (active[0] if len(active) == 1 else None)
            if only:
                load["mission_id"] = only.get("MissionID")
                load["name"] = named and named["Name"]

    def result(self) -> list[dict]:
        runs: list[dict] = []
        run = None  # the run the previous load belonged to
        for load in self.loads:
            relog = bool(run and load["mission_id"] and load["mission_id"] == run["mission_id"]
                         and load["commander"] == run["first"]["commander"])
            is_op = (load["mode"] == "Operation" if load["mode"]
                     else load["at_site"] or load["name"] is not None or relog)
            if is_op and relog:
                run["end"] = load["end"]
                run["name"] = run["name"] or load["name"]
                run["merits"] += load["merits"]
                continue
            if run:
                self._pay(run, load)
            run = None
            if is_op:
                run = {"start": load["start"], "end": load["end"], "name": load["name"],
                       "mission_id": load["mission_id"], "merits": load["merits"], "first": load,
                       "credits": None, "materials": None, "locker": None}
                runs.append(run)
        if runs and runs[-1]["end"] is None:
            runs[-1]["end"] = self._quit
        return [{k: v for k, v in r.items() if k not in ("first", "mission_id")} for r in runs]

    @staticmethod
    def _pay(run: dict, after: dict) -> None:
        first = run["first"]
        if first["commander"] != after["commander"]:
            return
        if first["credits"] is not None and after["credits"] is not None:
            paid = after["credits"] - first["credits"]
            run["credits"] = paid if paid >= 0 else None
        run["materials"] = _gained(first["materials"], after["materials"])
        run["locker"] = _gained(first["locker"], after["locker"])
