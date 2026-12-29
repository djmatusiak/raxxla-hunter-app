"""Naming-anomaly detector — find hand-placed system names.

Every Elite system has a *procedural* name derived from its boxel position (e.g.
``Synuefe IU-M d8-3``). FDev overlays *curated* names on notable ones: real stars
(``Sirius``), catalogue designations (``HIP 12345``, ``Gliese 900``), region
sectors (``Pleiades Sector …``), and lore systems. A name that matches **neither**
the procedural form **nor** a real astronomical catalogue is **hand-placed** — a
deliberate label FDev painted on an otherwise-anonymous system.

Delphi is the verified control: its engine name is ``Synuefe IU-M d8-N``, renamed
``Delphi`` by hand. Most hand-placed names are famous landmarks (Beagle Point,
Sagittarius A*, Colonia) — the interesting residual is the **deep, obscure** ones,
the kind of deliberate breadcrumb a Raxxla hunter wants. Everything is offline.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
import sys
from pathlib import Path

import id64

from config import CFG

_VENDOR = CFG.vendor_dir
if str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))
try:
    from edtslib import pgnames as _pgnames  # type: ignore
except Exception:  # pragma: no cover
    _pgnames = None

_ID64_NAMES = CFG.data_dir / "id64_names.json"
_CATALOG_DB = CFG.catalog_db

# Real astronomical catalogue prefixes — expected curated names, not anomalies.
_CATALOG = re.compile(
    r"^(HIP|HD|HR|GJ|Gliese|LHS|LP|LTT|LFT|NLTT|2MASS|WISE|SDSS|PSR|Gaia|StKM|"
    r"UGCS|LAWD|Wolf|Ross|Lalande|Struve|Kruger|Luyten|BD|CD|CPD|NN|G|V|IC|NGC|"
    r"Col|Cl|KOI|OGLE|Hen|HEN|CSI|LGM|GCRV|WMW|Haffner)\b", re.I)
# Bayer / Flamsteed real-star names (constellation genitive).
_CONSTEL = re.compile(
    r"\b(Cygni|Eridani|Ceti|Hydri|Centauri|Aquarii|Draconis|Tauri|Leonis|Orionis|"
    r"Pegasi|Ursae|Bootis|Cancri|Persei|Herculis|Arietis|Coronae|Serpentis|Scorpii|"
    r"Sagittarii|Piscium|Virginis|Librae|Geminorum|Aurigae|Lyrae|Aquilae|Cassiopeiae|"
    r"Andromedae|Trianguli|Camelopardalis|Ophiuchi|Pavonis|Gruis|Indi|Tucanae|Reticuli|"
    r"Doradus|Carinae|Velorum|Puppis|Hydrae|Crucis|Muscae|Fornacis|Caeli|Columbae|Lupi|"
    r"Normae|Arae|Telescopii|Octantis|Volantis|Chamaeleontis|Chamaelontis|Apodis|Mensae|"
    r"Horologii|Sculptoris|Phoenicis|Majoris|Minoris|Cephei|Canis)\b", re.I)


def classify(name: str) -> str:
    """'procedural' | 'catalog' | 'curated'. Curated = hand-placed anomaly."""
    if _pgnames is not None and _pgnames.is_pg_system_name(name, strict=False):
        return "procedural"
    if _CATALOG.match(name) or _CONSTEL.search(name) or re.match(r"^\d+\s+[A-Z]", name):
        return "catalog"
    return "curated"


def underlay(id64v: int) -> str | None:
    """The procedural name the engine uses under a curated label (approx — uses
    the boxel centre, so high mass-codes may land in an adjacent boxel)."""
    if _pgnames is None:
        return None
    x, y, z = id64.decode_coords(id64v)
    s = _pgnames.get_system([x, y, z], "abcdefgh"[id64v & 7], allow_ha=False)
    return s.name if s else None


def _corpus(known_systems: dict | None) -> dict[str, int]:
    """name -> id64 across every local source (dump map, catalogues, your systems)."""
    out: dict[str, int] = {}
    if _ID64_NAMES.exists():
        try:
            for k, v in json.loads(_ID64_NAMES.read_text(encoding="utf-8")).items():
                out.setdefault(v, int(k))
        except (OSError, json.JSONDecodeError):
            pass
    if _CATALOG_DB.exists():
        conn = sqlite3.connect(f"file:{_CATALOG_DB}?mode=ro", uri=True)
        for table in ("tourist_beacons", "scenic_sites", "xeno_sites", "background_sites"):
            try:
                for nm, addr in conn.execute(
                        f"SELECT system_name, system_address FROM {table} "
                        "WHERE system_address IS NOT NULL"):
                    if nm:
                        out.setdefault(nm, int(addr))
            except sqlite3.OperationalError:
                pass
        conn.close()
    if known_systems:
        for nm, rec in known_systems.items():
            if rec.get("system_address") and not nm.startswith("[unmapped"):
                out.setdefault(nm, int(rec["system_address"]))
    return out


def hand_placed(known_systems: dict | None = None) -> list[dict]:
    """Every hand-placed (curated) system name found locally, with its procedural
    underlay, distance from Sol, and your visited status — sorted deepest first
    (the obscure deep ones are the interesting breadcrumbs).
    """
    known_norm = {}
    if known_systems:
        for nm, rec in known_systems.items():
            known_norm[nm.upper()] = rec

    out = []
    for name, addr in _corpus(known_systems).items():
        if classify(name) != "curated":
            continue
        rec = known_norm.get(name.upper())
        # Prefer the real StarPos from the journals. Decoding an id64 only fixes
        # the *boxel* (median ~14 ly off), which put Sol 33 ly from Sol and
        # Duamta at 33 ly when it is actually 9.9.
        pos = rec.get("star_pos") if rec else None
        if pos and len(pos) == 3:
            x, y, z = pos
            approx = False
        else:
            x, y, z = id64.decode_coords(addr)
            approx = True
        out.append({
            "name": name,
            "system_address": addr,
            "star_pos": [x, y, z],      # real StarPos where known, else boxel centre
            "dist_from_sol": round(math.sqrt(x * x + y * y + z * z), 1),
            "dist_approx": approx,      # True => boxel centre, not the real star
            "underlay": underlay(addr),
            "visited": bool(rec and (rec.get("visits", 0) > 0 or rec.get("in_visited_cache"))),
            # NOTE: in_dump means "this id64 is in our harvested id64_names.json"
            # (2,910 entries) — NOT "the community has no record". Absence is not
            # evidence of absence, so callers must not render it as "uncharted".
            # None (no such file on this install) stays None.
            "in_dump": None if rec and rec.get("in_dump") is None else bool(rec and rec["in_dump"]),
        })
    out.sort(key=lambda s: s["dist_from_sol"], reverse=True)
    return out
