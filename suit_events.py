"""suit_events.py — on-foot suits, weapons, and loadout profiles.

Same contract as combat_events.py: a pure function over a list of raw journal
event dicts (already in journal order), no journal I/O, directly
unit-testable with synthetic event dicts.

Two views over the same raw events:

* `parse_events` — a chronological log, one row per SuitLoadout/
  SwitchSuitLoadout/Buy·Sell·Upgrade(Suit|Weapon) event. Mirrors
  combat_events.py's log shape.
* `build_state` — "what do I currently have", folded from that same log by
  replaying it in order: last write wins per SuitID/SuitModuleID/LoadoutID,
  and a Sell event removes the entry. Same last-write-wins trust in journal
  order that parser.py's ship_loadouts tracker already relies on.

Odyssey suit `Name_Localised` is frequently an un-substituted placeholder
token (`"$TacticalSuit_Class1_Name;"`) — a known journal quirk that never
affects weapons, whose `Name_Localised` is always resolved. `SUIT_LABELS`
below is the fallback brand-name map for suits; weapons never need one.
"""
from __future__ import annotations

import re

RELEVANT_EVENTS = {
    "SuitLoadout", "SwitchSuitLoadout", "CreateSuitLoadout", "DeleteSuitLoadout",
    "LoadoutEquipModule",
    "BuySuit", "SellSuit", "BuyWeapon", "SellWeapon",
    "UpgradeSuit", "UpgradeWeapon",
}

# Internal name prefix (before "_classN") -> the brand name Frontier shows
# in the store, for when Name_Localised is an unresolved placeholder.
SUIT_LABELS = {
    "explorationsuit": "Artemis Suit",
    "tacticalsuit": "Dominator Suit",
    "utilitysuit": "Maverick Suit",
    "flightsuit": "Flight Suit",
}

_CLASS_SUFFIX_RE = re.compile(r"_class(\d)$")


def suit_label(internal_name: str | None) -> str:
    """Brand name for a suit's internal name, e.g. "utilitysuit_class5" ->
    "Maverick Suit". Falls back to the internal name itself for anything
    unrecognised (a future suit type this map hasn't been taught yet)."""
    if not internal_name:
        return "Unknown Suit"
    base = _CLASS_SUFFIX_RE.sub("", internal_name.lower())
    return SUIT_LABELS.get(base, internal_name)


def _suit_class_from_name(internal_name: str | None) -> int | None:
    if not internal_name:
        return None
    m = _CLASS_SUFFIX_RE.search(internal_name.lower())
    return int(m.group(1)) if m else None


def _modules(ev: dict) -> list[dict]:
    out = []
    for m in ev.get("Modules") or []:
        out.append({
            "slot": m.get("SlotName"),
            "suit_module_id": m.get("SuitModuleID"),
            "name": m.get("ModuleName_Localised") or m.get("ModuleName"),
            "internal": m.get("ModuleName"),
            "class": m.get("Class"),
            "mods": m.get("WeaponMods") or [],
        })
    return out


def _loadout_signature(suit_id, loadout_id, suit_mods, modules) -> tuple:
    return (
        loadout_id, suit_id, tuple(suit_mods),
        tuple((m["slot"], m["suit_module_id"], m["class"], tuple(m["mods"])) for m in modules),
    )


def parse_events(events: list[dict]) -> list[dict]:
    """Turn raw suit/weapon events (already in journal order) into a
    chronological log of structured records.

    The game refires SuitLoadout/SwitchSuitLoadout defensively any time the
    role-select panel renders your suit — boarding or exiting your ship,
    dying, docking, sometimes just the panel being on screen — not only when
    you actually change something. A commander who glances at that panel a
    lot ends up with the *same* loadout "saved" dozens of times an hour.
    Consecutive re-declarations of an identical loadout (same LoadoutID,
    suit, mods, and modules as the last one logged) are collapsed to the
    first; build_state() is unaffected, since it folds every raw event
    regardless of what the log shows."""
    log: list[dict] = []
    last_loadout_sig = None
    for ev in events:
        event = ev.get("event")
        ts = ev.get("timestamp")
        system = ev.get("_system")

        if event in ("SuitLoadout", "SwitchSuitLoadout", "CreateSuitLoadout"):
            suit_id = ev.get("SuitID")
            loadout_id = ev.get("LoadoutID")
            suit_mods = ev.get("SuitMods") or []
            modules = _modules(ev)
            sig = _loadout_signature(suit_id, loadout_id, suit_mods, modules)
            if sig == last_loadout_sig:
                continue
            last_loadout_sig = sig
            kind = {"SuitLoadout": "suit_loadout", "SwitchSuitLoadout": "switch_suit_loadout",
                    "CreateSuitLoadout": "loadout_created"}[event]
            log.append({
                "timestamp": ts,
                "kind": kind,
                "system": system,
                "suit_id": suit_id,
                "suit_name": suit_label(ev.get("SuitName")),
                "suit_internal": ev.get("SuitName"),
                "suit_class": _suit_class_from_name(ev.get("SuitName")),
                "suit_mods": suit_mods,
                "loadout_id": loadout_id,
                "loadout_name": ev.get("LoadoutName"),
                "modules": modules,
            })

        elif event == "DeleteSuitLoadout":
            last_loadout_sig = None  # the ID may be reused by a later Create
            log.append({
                "timestamp": ts, "kind": "loadout_deleted", "system": system,
                "suit_id": ev.get("SuitID"),
                "suit_name": suit_label(ev.get("SuitName")),
                "loadout_id": ev.get("LoadoutID"),
                "loadout_name": ev.get("LoadoutName"),
            })

        elif event == "LoadoutEquipModule":
            log.append({
                "timestamp": ts, "kind": "loadout_equip_module", "system": system,
                "suit_id": ev.get("SuitID"),
                "suit_name": suit_label(ev.get("SuitName")),
                "loadout_id": ev.get("LoadoutID"),
                "loadout_name": ev.get("LoadoutName"),
                "slot": ev.get("SlotName"),
                "weapon_name": ev.get("ModuleName_Localised") or ev.get("ModuleName"),
                "weapon_internal": ev.get("ModuleName"),
                "weapon_class": ev.get("Class"),
                "suit_module_id": ev.get("SuitModuleID"),
            })

        elif event == "BuySuit":
            log.append({
                "timestamp": ts, "kind": "buy_suit", "system": system,
                "suit_id": ev.get("SuitID"),
                "suit_name": suit_label(ev.get("Name")),
                "suit_internal": ev.get("Name"),
                "suit_class": _suit_class_from_name(ev.get("Name")),
                "suit_mods": ev.get("SuitMods") or [],
                "price": ev.get("Price"),
            })

        elif event == "SellSuit":
            log.append({
                "timestamp": ts, "kind": "sell_suit", "system": system,
                "suit_id": ev.get("SuitID"),
                "suit_name": suit_label(ev.get("Name")),
                "suit_internal": ev.get("Name"),
                "price": ev.get("Price"),
            })

        elif event == "BuyWeapon":
            log.append({
                "timestamp": ts, "kind": "buy_weapon", "system": system,
                "suit_module_id": ev.get("SuitModuleID"),
                "weapon_name": ev.get("Name_Localised") or ev.get("Name"),
                "weapon_internal": ev.get("Name"),
                "weapon_class": ev.get("Class"),
                "weapon_mods": ev.get("WeaponMods") or [],
                "price": ev.get("Price"),
            })

        elif event == "SellWeapon":
            log.append({
                "timestamp": ts, "kind": "sell_weapon", "system": system,
                "suit_module_id": ev.get("SuitModuleID"),
                "weapon_name": ev.get("Name_Localised") or ev.get("Name"),
                "weapon_internal": ev.get("Name"),
                "price": ev.get("Price"),
            })

        elif event == "UpgradeSuit":
            log.append({
                "timestamp": ts, "kind": "upgrade_suit", "system": system,
                "suit_id": ev.get("SuitID"),
                "suit_name": suit_label(ev.get("Name")),
                "suit_internal": ev.get("Name"),
                "suit_class": ev.get("Class"),
                "cost": ev.get("Cost"),
            })

        elif event == "UpgradeWeapon":
            log.append({
                "timestamp": ts, "kind": "upgrade_weapon", "system": system,
                "suit_module_id": ev.get("SuitModuleID"),
                "weapon_name": ev.get("Name_Localised") or ev.get("Name"),
                "weapon_internal": ev.get("Name"),
                "weapon_class": ev.get("Class"),
                "cost": ev.get("Cost"),
            })

    return log


def build_state(events: list[dict]) -> dict:
    """Fold the same raw events into "what do I currently have": loadout
    profiles, owned suits, owned weapons — each keyed by the journal's own
    stable ID (LoadoutID/SuitID/SuitModuleID) and replayed last-write-wins,
    with a Sell event dropping the entry entirely.

    Journal-only, like every other tab here: a suit bought before your
    journal history starts is invisible until it next shows up in a
    SuitLoadout, same gap the ship_loadouts tracker already lives with."""
    loadouts: dict[int, dict] = {}
    suits: dict[int, dict] = {}
    weapons: dict[int, dict] = {}
    # Usage, kept apart from the gear itself. `last_used` is the latest raw
    # SuitLoadout/Switch/Create for a LoadoutID (a LoadoutEquipModule edit
    # doesn't count: you can tailor a loadout you're not wearing).
    # `switches` counts changes *into* a loadout only, since the game
    # refires SuitLoadout for whatever you already wear.
    last_used: dict[int, str] = {}
    switches: dict[int, int] = {}
    active_id = None

    for ev in events:
        event = ev.get("event")
        ts = ev.get("timestamp")

        if event in ("SuitLoadout", "SwitchSuitLoadout", "CreateSuitLoadout"):
            suit_id = ev.get("SuitID")
            loadout_id = ev.get("LoadoutID")
            suit_name = ev.get("SuitName")
            if suit_id is not None:
                prior = suits.get(suit_id, {})
                suits[suit_id] = {
                    "suit_id": suit_id,
                    "name": suit_label(suit_name),
                    "internal": suit_name,
                    "class": _suit_class_from_name(suit_name) or prior.get("class"),
                    "mods": ev.get("SuitMods") or [],
                    "updated_at": ts,
                }
            if loadout_id is not None:
                last_used[loadout_id] = ts
                if loadout_id != active_id:
                    switches[loadout_id] = switches.get(loadout_id, 0) + 1
                active_id = loadout_id
                loadouts[loadout_id] = {
                    "loadout_id": loadout_id,
                    "loadout_name": ev.get("LoadoutName"),
                    "suit_id": suit_id,
                    "suit_name": suit_label(suit_name),
                    "suit_mods": ev.get("SuitMods") or [],
                    "modules": _modules(ev),
                    "updated_at": ts,
                }
            for m in ev.get("Modules") or []:
                mod_id = m.get("SuitModuleID")
                if mod_id is None:
                    continue
                prior = weapons.get(mod_id, {})
                weapons[mod_id] = {
                    "suit_module_id": mod_id,
                    "name": m.get("ModuleName_Localised") or m.get("ModuleName"),
                    "internal": m.get("ModuleName"),
                    "class": m.get("Class") or prior.get("class"),
                    "mods": m.get("WeaponMods") or [],
                    "updated_at": ts,
                }

        elif event == "DeleteSuitLoadout":
            # LoadoutID gets reused by the next loadout created in that slot,
            # so this must actually remove the entry rather than leave a
            # stale one a later Create/SuitLoadout has to overwrite.
            gone = ev.get("LoadoutID")
            loadouts.pop(gone, None)
            last_used.pop(gone, None)
            switches.pop(gone, None)
            if active_id == gone:
                active_id = None

        elif event == "LoadoutEquipModule":
            # A single-slot weapon swap inside an existing loadout — the only
            # event fired if the tailor is closed without the role panel
            # re-displaying the whole loadout afterward, so it's the only
            # place that particular weapon might ever surface.
            loadout_id = ev.get("LoadoutID")
            slot = ev.get("SlotName")
            mod_id = ev.get("SuitModuleID")
            new_module = {
                "slot": slot, "suit_module_id": mod_id,
                "name": ev.get("ModuleName_Localised") or ev.get("ModuleName"),
                "internal": ev.get("ModuleName"),
                "class": ev.get("Class"),
                "mods": ev.get("WeaponMods") or [],
            }
            lo = loadouts.get(loadout_id)
            if lo is not None:
                modules = [m for m in lo["modules"] if m["slot"] != slot]
                modules.append(new_module)
                lo["modules"] = modules
                lo["updated_at"] = ts
            if mod_id is not None:
                prior = weapons.get(mod_id, {})
                weapons[mod_id] = {
                    "suit_module_id": mod_id,
                    "name": new_module["name"],
                    "internal": new_module["internal"],
                    "class": new_module["class"] or prior.get("class"),
                    "mods": new_module["mods"],
                    "updated_at": ts,
                }

        elif event == "BuySuit":
            suit_id = ev.get("SuitID")
            if suit_id is not None:
                suits[suit_id] = {
                    "suit_id": suit_id,
                    "name": suit_label(ev.get("Name")),
                    "internal": ev.get("Name"),
                    "class": _suit_class_from_name(ev.get("Name")),
                    "mods": ev.get("SuitMods") or [],
                    "updated_at": ts,
                }

        elif event == "SellSuit":
            suits.pop(ev.get("SuitID"), None)

        elif event == "UpgradeSuit":
            suit_id = ev.get("SuitID")
            if suit_id is not None:
                prior = suits.get(suit_id, {})
                prior.update({
                    "suit_id": suit_id,
                    "name": suit_label(ev.get("Name")) if ev.get("Name") else prior.get("name"),
                    "internal": ev.get("Name") or prior.get("internal"),
                    "class": ev.get("Class"),
                    "mods": prior.get("mods", []),
                    "updated_at": ts,
                })
                suits[suit_id] = prior

        elif event == "BuyWeapon":
            mod_id = ev.get("SuitModuleID")
            if mod_id is not None:
                weapons[mod_id] = {
                    "suit_module_id": mod_id,
                    "name": ev.get("Name_Localised") or ev.get("Name"),
                    "internal": ev.get("Name"),
                    "class": ev.get("Class"),
                    "mods": ev.get("WeaponMods") or [],
                    "updated_at": ts,
                }

        elif event == "SellWeapon":
            weapons.pop(ev.get("SuitModuleID"), None)

        elif event == "UpgradeWeapon":
            mod_id = ev.get("SuitModuleID")
            if mod_id is not None:
                prior = weapons.get(mod_id, {})
                prior.update({
                    "suit_module_id": mod_id,
                    "name": (ev.get("Name_Localised") or ev.get("Name")) or prior.get("name"),
                    "internal": ev.get("Name") or prior.get("internal"),
                    "class": ev.get("Class"),
                    "mods": prior.get("mods", []),
                    "updated_at": ts,
                })
                weapons[mod_id] = prior

    for lo_id, lo in loadouts.items():
        suit = suits.get(lo.get("suit_id")) or {}
        lo["suit_class"] = suit.get("class")
        lo["last_used"] = last_used.get(lo_id)
        lo["switches"] = switches.get(lo_id, 0)
        # UpgradeWeapon only touches the owned weapon, so take its class
        # from there: a loadout dumped before the upgrade would show it stale.
        for m in lo["modules"]:
            w = weapons.get(m.get("suit_module_id"))
            if w and w.get("class") is not None:
                m["class"] = w["class"]

    return {
        "current_loadout_id": active_id if active_id in loadouts else None,
        "loadouts": sorted(loadouts.values(), key=lambda r: r.get("loadout_name") or ""),
        "suits": sorted(suits.values(), key=lambda r: -(r.get("class") or 0)),
        "weapons": sorted(weapons.values(), key=lambda r: -(r.get("class") or 0)),
    }
