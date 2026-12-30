"""The Raxxla story: the places its chapters point to, and how many you've checked.

The telling lives in ``static/story.js``. This holds what has to be looked up:
where the systems of the 1984 game are in today's galaxy, and every eighth moon
of a gas giant you've scanned (the Codex says the Dark Wheel's first station
circled one, and not which).

Pure functions over the parsed journals. No network: positions are the game's
own, read from EDSM once (2026-12-29) and kept here.
"""

import re

# Systems on the first 1984 chart that still exist near Lave under the same name.
# {name: [x, y, z]}. static/elite84.js knows where the old chart had them.
FROM_1984 = {
    "Aona": [71.34375, 67.46875, 68.03125], "Arexe": [69.375, 38.90625, 78.0625],
    "Diso": [72.15625, 48.75, 70.75], "Ededleen": [93.0625, 41.4375, 82.3125],
    "Ensoreus": [69.15625, 66.21875, 69.5625], "Isinor": [67.125, 68.1875, 54.96875],
    "Larais": [65.96875, 43.25, 51.5], "Lave": [75.75, 48.75, 70.75],
    "Leesti": [72.75, 48.75, 68.25], "Legees": [73.6875, 67.09375, 69.40625],
    "Leoned": [96.1875, 65.28125, 79.21875], "Oresqu": [57.875, 45.84375, 46.90625],
    "Orerve": [74.03125, 48.75, 64.75], "Orrere": [68.84375, 48.75, 76.75],
    "Qube": [71.75, 33.34375, 62.5625], "Qucerere": [61.84375, 53.96875, 70.96875],
    "Quator": [71.625, 47.75, 64.8125], "Qutiri": [75.78125, 47.90625, 54.46875],
    "Reorte": [75.75, 48.75, 75.15625], "Riedquat": [68.84375, 48.75, 69.75],
    "Ritila": [86.59375, 60.8125, 71.28125], "Teorge": [79.4375, 60.65625, 74.3125],
    "Teveri": [65.59375, 58.90625, 85.90625], "Tianve": [90.9375, 31.375, 77.9375],
    "Tibionis": [98.5, 31.15625, 58.0625], "Tionisla": [82.25, 48.75, 68.15625],
    "Uszaa": [68.84375, 48.75, 74.75], "Zaonce": [80.75, 48.75, 69.25],
    "Zarece": [96.09375, 65.71875, 69.1875],
}

# Named in the Codex entries on Raxxla and the Dark Wheel.
CODEX_PLACES = {
    "Tau Ceti": [-0.375, -11.40625, -3.5],
    "Shinrarta Dezhra": [55.71875, 17.59375, 27.15625],
}

# Where pilots have read the Dark Wheel's toast, and why. Theories, not the game's word.
TOAST_PLACES = {
    "27 Gamma Cassiopeiae": ([-455.3125, -17.9375, -306.4375], "The jewel on the mother's brow"),
    "Sol": ([0, 0, 0], "Persephone, the lost daughter, far out in the dark"),
    "Stuemeae JM-W c1-5825": ([14.4375, -24.84375, 25895.25], "The siren: where the Landscape Signal comes from"),
}

# Where the other clues have been followed to.
CLUE_PLACES = {
    "Alpheratz": ([-75.46875, -52.40625, -31.21875], "The mare's navel; omphalos is Greek for navel"),
    "Artemis": ([14.28125, -63.1875, -24.875], "Michael Brookes set his Elite novel here"),
    "Delphi": ([-63.59375, -147.40625, -319.09375], "The Greeks kept the omphalos stone at Delphi"),
    "Pareco": ([-77.3125, 12.3125, 21.40625], "Six stations whose names seem to follow the toast"),
}

_EIGHTH = re.compile(r" \d+ h$")


def place(name: str, pos: list, systems: dict) -> dict:
    rec = systems.get(name) or {}
    return {"name": name, "star_pos": pos,
            "been": bool(rec.get("visits") or rec.get("in_visited_cache")),
            "all_found": bool(rec.get("fully_fss"))}


def eighth_moons(systems: dict) -> list:
    """Every eighth moon ("… 5 h") of a gas giant in your scans, in name order."""
    out = []
    for name, rec in systems.items():
        pos = rec.get("star_pos")
        bodies = rec.get("bodies") or {}
        for body in bodies.values():
            if not pos or not _EIGHTH.search(body.get("name") or ""):
                continue
            # A moon can circle a twin first, so look for the nearest planet above it.
            up = next((p["Planet"] for p in body.get("parents") or [] if "Planet" in p), None)
            giant = (bodies.get(up) or {}).get("planet_class") or ""
            if "giant" in giant.lower():
                out.append({"name": body["name"], "system": name, "star_pos": pos,
                            "giant": giant, "mapped": bool(body.get("mapped"))})
    return sorted(out, key=lambda m: m["name"])


def build(systems: dict) -> dict:
    return {"old_worlds": [place(n, p, systems) for n, p in FROM_1984.items()],
            "codex": [place(n, p, systems) for n, p in CODEX_PLACES.items()],
            "toast": [{**place(n, p, systems), "why": why} for n, (p, why) in TOAST_PLACES.items()],
            "clues": [{**place(n, p, systems), "why": why} for n, (p, why) in CLUE_PLACES.items()],
            "moons": eighth_moons(systems)}
