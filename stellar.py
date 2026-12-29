"""stellar.py — the star glossary: how to read a spectral label, and which
ones you've actually collected.

A journal `Scan` on a star spells its class across **three** fields:

    "StarType":"TTS", "Subclass":5, "Luminosity":"Va"      ->  TTS5 Va

…which the game then prints as one string in the system map. All three carry
information and none of them mean the same thing:

* **StarType** — the *family*. What the star is made of and what stage of life
  it's in: a main-sequence dwarf (OBAFGKM), a failed star (LTY), something still
  forming (TTS/AeBe), something dying (W, carbon, S-type), or something already
  dead (D*, N, H).
* **Subclass** — 0-9, the *temperature step inside that family*, *hottest at 0*.
  M0 is a ~3,800 K red dwarf; M9 is a ~2,400 K ember. The scale is
  counter-intuitive on purpose: it's the historical Harvard sequence, ordered by
  hydrogen line strength before anyone knew it was really a temperature ladder.
* **Luminosity** — the *size class*, Roman numerals I (largest/brightest) to VII
  (degenerate). This is the axis that separates a red dwarf from a red giant:
  both are "M", and only the luminosity says which one will fill your canopy.

So `M3 Va` and `M3 III` are the same temperature and colour and differ by a
factor of ten thousand in output.

This module is deliberately two halves that meet in [catalog]:

1. A hand-authored **reference** ([CLASSES], [LUMINOSITY], [TIERS]) — every
   `StarType` code the journal can emit, with the physical envelope, what else
   tends to be in the system, and a rarity tier.
2. A **census of the commander's own logs** — how many of each you've scanned,
   the exact `TTS5 Va` labels you've seen, your record-holder for each class,
   what those systems actually contained, and the whole thing broken down **per
   galactic region** (see [regions.py]) so "what's left to find *here*" is
   answerable the same way the Biology tab answers it.

No network, ever ([[api-frugality]]). Everything below is computed from the
parsed journal record.

The tier ladder is hand-assigned, not derived — see [TIERS]. Frequencies are
order-of-magnitude community figures and are labelled as estimates in the UI;
the only exact share on screen is *your own*, which is real data.
"""
from __future__ import annotations

import collections
from typing import Optional

# Solar radius in metres — Scan reports star Radius in metres, mass already in
# solar masses (the journal reuses the `StellarMass` field for that).
SOLAR_RADIUS_M = 695_700_000.0


# --------------------------------------------------------------------------
# The tier ladder — the "reward" axis.
#
# Hand-assigned, on the axis the commander actually cares about: how often you
# have to honk before you see one. That correlates with hot/bright/massive but
# isn't the same thing — a Y dwarf is the coldest object with a StarType and
# still Tier I, because the galaxy is full of them; a white supergiant is Tier V
# because it is not.
# --------------------------------------------------------------------------
TIERS = [
    {"tier": 1, "label": "Common",    "key": "common",
     "blurb": "The galaxy's filler. You cannot avoid these; most of your jump "
              "log is made of them."},
    {"tier": 2, "label": "Uncommon",  "key": "uncommon",
     "blurb": "Worth a glance. Sol-like stars and the ones still switching on — "
              "a normal expedition passes a few every session."},
    {"tier": 3, "label": "Rare",      "key": "rare",
     "blurb": "A good honk. Hot main-sequence giants-in-waiting and the burnt-out "
              "cores of dead ones — you'll notice when one turns up."},
    {"tier": 4, "label": "Very rare", "key": "very-rare",
     "blurb": "Worth a detour and a screenshot. Dying, deviant, or dense enough "
              "to bend your approach vector."},
    {"tier": 5, "label": "Exotic",    "key": "exotic",
     "blurb": "Trip-defining. Most commanders can name every one of these they've "
              "personally scanned."},
    {"tier": 6, "label": "Legendary", "key": "legendary",
     "blurb": "There is essentially one of these, and everybody knows where it is."},
]

TIER_BY_N = {t["tier"]: t for t in TIERS}


# --------------------------------------------------------------------------
# Luminosity classes — the size axis. Elite emits the classical Yerkes ladder
# plus the ZAMS suffix 'z' and the sub-splits a/ab/b.
# --------------------------------------------------------------------------
LUMINOSITY = [
    {"code": "0",   "name": "Hypergiant",
     "meaning": "The largest objects with a spectral class at all — shedding "
                "mass fast enough that they won't hold this shape for long.",
     "size": "hundreds to ~1,500 solar radii"},
    {"code": "Ia0", "name": "Bright hypergiant",
     "meaning": "The bright end of the hypergiants. Vanishingly rare — these are "
                "stars in the last few hundred thousand years of their lives.",
     "size": "hundreds of solar radii"},
    {"code": "Ia",  "name": "Luminous supergiant",
     "meaning": "A supergiant at the top of its class. If your arrival point is "
                "hundreds of light-seconds out, this is usually why.",
     "size": "~100-1,000 solar radii"},
    {"code": "Iab", "name": "Intermediate supergiant",
     "meaning": "Mid-range supergiant. Between Ia and Ib on brightness, same "
                "enormous physical scale.",
     "size": "~100-500 solar radii"},
    {"code": "Ib",  "name": "Less luminous supergiant",
     "meaning": "The faint end of the supergiants — still a body you cannot "
                "safely drop next to at full throttle.",
     "size": "~50-300 solar radii"},
    {"code": "II",  "name": "Bright giant",
     "meaning": "Between giant and supergiant. Uncommon as a label because stars "
                "cross this band quickly.",
     "size": "~20-100 solar radii"},
    {"code": "III", "name": "Giant",
     "meaning": "A star that has left the main sequence and swollen up. **This is "
                "the label that turns an ordinary K into an orange giant.**",
     "size": "~10-100 solar radii"},
    {"code": "IV",  "name": "Subgiant",
     "meaning": "On its way off the main sequence — hydrogen in the core running "
                "out, envelope starting to inflate.",
     "size": "~2-10 solar radii"},
    {"code": "V",   "name": "Main sequence (dwarf)",
     "meaning": "Fusing hydrogen in the core and stable. **Most stars you scan "
                "are V** — Sol is G2 V.",
     "size": "~0.1-10 solar radii"},
    {"code": "Va",  "name": "Main sequence, upper",
     "meaning": "The bright end of the main-sequence band for its class — the "
                "star sits above the middle of the strip on the H-R diagram.",
     "size": "as V, at the large end for its class"},
    {"code": "Vab", "name": "Main sequence, middle",
     "meaning": "The middle of the main-sequence band. Unremarkable, which is "
                "exactly what a main-sequence star should be.",
     "size": "as V, mid-range for its class"},
    {"code": "Vb",  "name": "Main sequence, lower",
     "meaning": "The dim end of the main-sequence band for its class.",
     "size": "as V, at the small end for its class"},
    {"code": "Vz",  "name": "Zero-age main sequence",
     "meaning": "**Freshly arrived.** The star has just finished contracting and "
                "started fusing — it sits on the lower edge of the main sequence "
                "and hasn't moved yet. A young-system marker: expect protostars "
                "nearby.",
     "size": "as V, minimum radius for its class"},
    {"code": "VI",  "name": "Subdwarf",
     "meaning": "Below the main sequence — metal-poor and therefore dimmer than a "
                "normal star of the same colour. Often an old halo star.",
     "size": "slightly smaller than V"},
    {"code": "VII", "name": "White dwarf / degenerate",
     "meaning": "Not a star any more: a dead core held up by electron degeneracy "
                "pressure. **Every white dwarf and neutron star carries VII.**",
     "size": "planet-sized or smaller"},
]

LUMINOSITY_BY_CODE = {l["code"]: l for l in LUMINOSITY}


# --------------------------------------------------------------------------
# The classes themselves.
#
# Field notes:
#   code      journal StarType, verbatim — this is what matching keys on
#   family    grouping for the UI's selector
#   tier      1-6, see TIERS
#   temp      surface temperature envelope, K
#   mass      solar masses
#   radius    solar radii
#   company   what else tends to be in a system built around this star. This is
#             the "what you see it with" column, and the census below replaces
#             the generalisation with the commander's own co-occurrence counts
#             wherever there's enough data.
#   scoopable KGBFOAM only — a fuel-scoop question, not a physics one
#   frequency order-of-magnitude community estimate, NOT measured here
# --------------------------------------------------------------------------
CLASSES = [
    # --- main sequence, hot to cold -------------------------------------
    {
        "code": "O", "name": "Class O", "family": "main", "tier": 4,
        "colour": "#9db4ff", "label": "blue",
        "temp": "30,000 - 52,000 K", "mass": "16 - 90 M☉", "radius": "6.6 - 20 R☉",
        "frequency": "fewer than 1 in 3,000",
        "blurb": "The hottest ordinary stars in the galaxy and the shortest-lived — "
                 "an O star burns through in a few million years, which is why so "
                 "few exist at any given moment. Blinding blue-white, and it will "
                 "fill your fuel tank in a single pass.",
        "company": "Young systems: hot Jupiters, scorched metal-rich worlds, and "
                   "often other massive stars nearby. Frequently sits inside or "
                   "beside a nebula, because it hasn't had time to leave the gas "
                   "it formed from.",
        "scoopable": True,
        "notes": "The best fuel star in the game — highest scoop rate of the seven "
                 "scoopables, and the reason the KGBFOAM mnemonic starts to matter.",
    },
    {
        "code": "B", "name": "Class B", "family": "main", "tier": 3,
        "colour": "#aecbff", "label": "blue-white",
        "temp": "10,000 - 30,000 K", "mass": "2.1 - 16 M☉", "radius": "1.8 - 6.6 R☉",
        "frequency": "~1 in 800",
        "blurb": "Blue-white, massive, and loud. B stars are what most of the "
                 "bright naked-eye stars in the Bubble actually are, and they end "
                 "their lives as supernovae — every neutron star you scan started "
                 "as one of these or an O.",
        "company": "Wide systems with distant arrival points. Gas giants far out, "
                   "irradiated rock close in, and very little that could ever be "
                   "terraformed — the habitable zone moves outward faster than "
                   "planets can form in it.",
        "scoopable": True,
        "notes": "**B0 Vz** — a B star at subclass 0 (the hottest step in the "
                 "class) that has only just reached the main sequence. About as "
                 "young and hot as an ordinary star gets.",
    },
    {
        "code": "A", "name": "Class A", "family": "main", "tier": 3,
        "colour": "#e8f0ff", "label": "white",
        "temp": "7,500 - 10,000 K", "mass": "1.4 - 2.1 M☉", "radius": "1.4 - 1.8 R☉",
        "frequency": "~1 in 150",
        "blurb": "Bright white and hydrogen-line dominated — the class the whole "
                 "spectral sequence was originally built around. Sirius is an A. "
                 "Short-lived by galactic standards but common enough to be a "
                 "regular sight.",
        "company": "Debris and dust: A stars are young, so their systems often "
                   "still carry belts and rings. Terraformables occur but sit far "
                   "out where the light is survivable.",
        "scoopable": True,
    },
    {
        "code": "F", "name": "Class F", "family": "main", "tier": 2,
        "colour": "#f8f7ef", "label": "yellow-white",
        "temp": "6,000 - 7,500 K", "mass": "1.04 - 1.4 M☉", "radius": "1.15 - 1.4 R☉",
        "frequency": "~1 in 30",
        "blurb": "A slightly hotter, slightly heavier Sol. Wide habitable zone and "
                 "a long enough life to have planets worth looking at — the class "
                 "that quietly produces a lot of Earth-likes.",
        "company": "The best odds of a terraformable in a single-star system, after "
                   "G. Water worlds sit further out than they would around Sol.",
        "scoopable": True,
    },
    {
        "code": "G", "name": "Class G", "family": "main", "tier": 2,
        "colour": "#ffe9a8", "label": "yellow",
        "temp": "5,300 - 6,000 K", "mass": "0.8 - 1.04 M☉", "radius": "0.96 - 1.15 R☉",
        "frequency": "~1 in 25",
        "blurb": "**Sol is G2 V.** The benchmark. Nothing about a G star is "
                 "remarkable except that we happen to be standing on a rock beside "
                 "one, which makes it the reference every other class is described "
                 "against.",
        "company": "The classic system: rocky worlds close, a water world or "
                   "Earth-like in the middle band, gas giants outside. If you're "
                   "hunting terraformables on a budget, honk G stars.",
        "scoopable": True,
    },
    {
        "code": "K", "name": "Class K", "family": "main", "tier": 1,
        "colour": "#ffbe6b", "label": "orange",
        "temp": "3,900 - 5,300 K", "mass": "0.45 - 0.8 M☉", "radius": "0.7 - 0.96 R☉",
        "frequency": "~1 in 8",
        "blurb": "Orange dwarfs — dimmer and cooler than Sol, and far longer-lived. "
                 "Astronomers call them the best candidates for life because they "
                 "sit still for tens of billions of years.",
        "company": "Tight, well-populated systems. The habitable zone is close in, "
                   "so terraformables are common but tidally locked and fast-orbiting.",
        "scoopable": True,
    },
    {
        "code": "M", "name": "Class M", "family": "main", "tier": 1,
        "colour": "#ff7a5c", "label": "red",
        "temp": "2,300 - 3,900 K", "mass": "0.08 - 0.45 M☉", "radius": "0.1 - 0.7 R☉",
        "frequency": "~1 in 3",
        "blurb": "Red dwarfs. The single most common thing in the galaxy — roughly "
                 "a third of every star you will ever scan. Dim, cool, and so "
                 "frugal with hydrogen that none of them have died yet in the whole "
                 "history of the universe.",
        "company": "Small systems with everything crammed close. Icy bodies "
                   "dominate; anything landable is usually a metal-rich or rocky "
                   "world orbiting in a matter of days.",
        "scoopable": True,
        "notes": "**M3 Va** — subclass 3 puts it at the hot end of the M range "
                 "(~3,500 K), and Va says it's a main-sequence dwarf sitting high "
                 "in the band, *not* a red giant. The luminosity is what tells you "
                 "which one you're looking at.",
    },
    # --- brown dwarfs ----------------------------------------------------
    {
        "code": "L", "name": "Class L brown dwarf", "family": "brown", "tier": 1,
        "colour": "#c96b4a", "label": "dark red",
        "temp": "1,300 - 2,400 K", "mass": "0.05 - 0.08 M☉", "radius": "~0.1 R☉",
        "frequency": "~1 in 10",
        "blurb": "Below the hydrogen-burning limit: too light to ever ignite "
                 "properly. L dwarfs still glow from the heat of their own "
                 "collapse, with metal hydrides and alkali metals in an atmosphere "
                 "cool enough to have clouds.",
        "company": "Often a companion to something brighter rather than a primary. "
                   "Where it *is* the primary, expect a nearly empty system — a "
                   "couple of icy bodies and nothing else.",
        "scoopable": False,
        "notes": "Not scoopable. A system with only brown dwarfs in it is a fuel trap.",
    },
    {
        "code": "T", "name": "Class T brown dwarf", "family": "brown", "tier": 1,
        "colour": "#a4507f", "label": "magenta",
        "temp": "500 - 1,300 K", "mass": "0.03 - 0.08 M☉", "radius": "~0.1 R☉",
        "frequency": "~1 in 15",
        "blurb": "Cool enough for methane to survive in the atmosphere, which is "
                 "the line that separates T from L. A T dwarf is barely warmer than "
                 "a hot oven and radiates almost entirely in infrared.",
        "company": "Sparse. Often paired with another brown dwarf — a T/Y or L/T "
                   "binary with two or three iceballs is a common whole system.",
        "scoopable": False,
    },
    {
        "code": "Y", "name": "Class Y brown dwarf", "family": "brown", "tier": 1,
        "colour": "#6b4a7d", "label": "dim violet",
        "temp": "under 500 K", "mass": "0.02 - 0.05 M☉", "radius": "~0.1 R☉",
        "frequency": "~1 in 20",
        "blurb": "The coldest objects the game will still call a star. Some Y "
                 "dwarfs are below the boiling point of water — you could, in "
                 "principle, stand next to one. Nearly invisible until you're on "
                 "top of it.",
        "company": "Usually alone or in a brown-dwarf pair. Y-primary systems are "
                   "the emptiest in the galaxy.",
        "scoopable": False,
        "notes": "Coldest ≠ rarest. Y dwarfs are Tier I because the galaxy is full "
                 "of them — the tier tracks how often you'll see one, not how "
                 "extreme it is.",
    },
    # --- protostars ------------------------------------------------------
    {
        "code": "TTS", "name": "T Tauri", "family": "proto", "tier": 2,
        "colour": "#ffd08a", "label": "variable yellow-orange",
        "temp": "2,500 - 7,000 K", "mass": "0.1 - 2 M☉", "radius": "1 - 5 R☉",
        "frequency": "~1 in 60",
        "blurb": "A star that hasn't started yet. T Tauri objects are still "
                 "contracting — they shine from gravitational collapse, not fusion, "
                 "and they flicker while they do it. Give one a few million years "
                 "and it becomes an ordinary K or M dwarf.",
        "company": "**Nebulae.** T Tauris are found where the gas still is, "
                   "usually several to a system, often with the system's planets "
                   "not yet cleanly formed. The best single indicator that you're "
                   "inside a star-forming region.",
        "scoopable": False,
        "notes": "**TTS5 Va** — subclass 5 (mid-range temperature for the class) "
                 "and Va, the upper main-sequence band. Protostars carry "
                 "main-sequence luminosity labels because that's where they're "
                 "heading; the label describes the strip they're arriving on.",
    },
    {
        "code": "AeBe", "name": "Herbig Ae/Be", "family": "proto", "tier": 4,
        "colour": "#cfe3ff", "label": "white-blue, veiled",
        "temp": "7,000 - 30,000 K", "mass": "2 - 8 M☉", "radius": "2 - 10 R☉",
        "frequency": "~1 in 2,000",
        "blurb": "The heavyweight version of a T Tauri: a protostar massive enough "
                 "that it will become an A or B star instead of a K or M. Still "
                 "wrapped in the disc it's eating, still not fusing hydrogen "
                 "properly. Far rarer than T Tauri because big stars form less "
                 "often *and* pass through this stage faster.",
        "company": "Deep nebula interiors, usually alongside a scatter of T Tauris. "
                   "The system is typically unfinished — belts and dust rather than "
                   "settled planets.",
        "scoopable": False,
        "notes": "**AeBe8 VI** and **AeBe3 VI** — same class, two different "
                 "temperature steps (8 is much cooler than 3), both flagged VI, "
                 "subdwarf: sitting *below* the main sequence because the star "
                 "hasn't finished contracting onto it yet. That VI on a protostar "
                 "is the giveaway that it's still on the way in.",
    },
    # --- dying / chemically peculiar -------------------------------------
    {
        "code": "W", "name": "Wolf-Rayet", "family": "dying", "tier": 5,
        "colour": "#bfe0ff", "label": "brilliant blue",
        "temp": "25,000 - 210,000 K", "mass": "10 - 25 M☉", "radius": "1 - 25 R☉",
        "frequency": "fewer than 1 in 10,000",
        "blurb": "A massive star that has blown its own hydrogen envelope into "
                 "space and is now burning its exposed core. The stellar wind comes "
                 "off at thousands of kilometres per second. Every one of these is "
                 "a supernova on a short clock.",
        "company": "Nebulae of their own making — the shell they ejected. Often "
                   "near other massive stars, in regions where whole clusters of "
                   "them formed together.",
        "scoopable": False,
    },
    {
        "code": "WN", "name": "Wolf-Rayet WN", "family": "dying", "tier": 5,
        "colour": "#bfe0ff", "label": "brilliant blue",
        "temp": "30,000 - 90,000 K", "mass": "10 - 25 M☉", "radius": "1 - 20 R☉",
        "frequency": "fewer than 1 in 10,000",
        "blurb": "Wolf-Rayet with **nitrogen** dominating the spectrum — the CNO "
                 "cycle's ash, exposed. The earlier of the two main Wolf-Rayet "
                 "stages: the hydrogen shell is gone but the helium layer is not.",
        "company": "As W. Expect a bare, blasted system with little that survived.",
        "scoopable": False,
    },
    {
        "code": "WNC", "name": "Wolf-Rayet WNC", "family": "dying", "tier": 5,
        "colour": "#bfe0ff", "label": "brilliant blue",
        "temp": "30,000 - 90,000 K", "mass": "10 - 25 M☉", "radius": "1 - 20 R☉",
        "frequency": "fewer than 1 in 20,000",
        "blurb": "The transitional Wolf-Rayet: nitrogen **and** carbon lines "
                 "together, caught mid-handover between the WN and WC stages. The "
                 "rarest of the Wolf-Rayet subtypes because the window is narrow.",
        "company": "As W.",
        "scoopable": False,
    },
    {
        "code": "WC", "name": "Wolf-Rayet WC", "family": "dying", "tier": 5,
        "colour": "#cfe8d8", "label": "blue-green tinted",
        "temp": "40,000 - 140,000 K", "mass": "10 - 25 M☉", "radius": "1 - 10 R☉",
        "frequency": "fewer than 1 in 10,000",
        "blurb": "Wolf-Rayet with **carbon** dominating — a later stage than WN, "
                 "the helium layer now stripped too, exposing the products of "
                 "helium burning. Hotter and smaller than a WN.",
        "company": "As W.",
        "scoopable": False,
    },
    {
        "code": "WO", "name": "Wolf-Rayet WO", "family": "dying", "tier": 5,
        "colour": "#d8f0ff", "label": "violet-white",
        "temp": "100,000 - 210,000 K", "mass": "10 - 25 M☉", "radius": "~1 R☉",
        "frequency": "fewer than 1 in 50,000",
        "blurb": "**Oxygen** lines: the final Wolf-Rayet stage and the hottest "
                 "ordinary stars that exist — over 200,000 K, hotter than the "
                 "surface of anything else with a spectral class. A WO is a core "
                 "collapse waiting for a trigger.",
        "company": "As W. The rarest thing you can find that still counts as a star.",
        "scoopable": False,
    },
    {
        "code": "C", "name": "Carbon star", "family": "dying", "tier": 4,
        "colour": "#d94b2b", "label": "deep red",
        "temp": "2,400 - 3,900 K", "mass": "1 - 8 M☉", "radius": "50 - 400 R☉",
        "frequency": "~1 in 3,000",
        "blurb": "A dying giant that has dredged carbon up from its own fusion core "
                 "into its atmosphere, where it condenses into soot. The soot "
                 "absorbs blue light, so a carbon star is the reddest object in the "
                 "sky — deeper red than any M dwarf.",
        "company": "Late-life systems: whatever planets survived the star's "
                   "expansion, usually scorched and stripped, plus dust.",
        "scoopable": False,
    },
    {
        "code": "CN", "name": "Carbon star CN", "family": "dying", "tier": 4,
        "colour": "#d94b2b", "label": "deep red",
        "temp": "2,400 - 3,900 K", "mass": "1 - 8 M☉", "radius": "50 - 400 R☉",
        "frequency": "~1 in 3,000",
        "blurb": "Carbon star with strong **cyanogen** bands. The commonest carbon "
                 "subtype in the galaxy and the one you'll meet first.",
        "company": "As C.",
        "scoopable": False,
    },
    {
        "code": "CJ", "name": "Carbon star CJ", "family": "dying", "tier": 5,
        "colour": "#e0553a", "label": "deep red",
        "temp": "2,400 - 3,900 K", "mass": "1 - 8 M☉", "radius": "50 - 400 R☉",
        "frequency": "fewer than 1 in 30,000",
        "blurb": "A carbon star unusually rich in **carbon-13**, the isotope. "
                 "Nobody fully agrees on how a star ends up like this. The rarest "
                 "of the carbon family by a wide margin — the app's own rarity "
                 "detector scores CJ above every other carbon subtype.",
        "company": "As C.",
        "scoopable": False,
    },
    {
        "code": "CH", "name": "Carbon star CH", "family": "dying", "tier": 4,
        "colour": "#c8563a", "label": "red",
        "temp": "3,500 - 5,000 K", "mass": "1 - 3 M☉", "radius": "10 - 100 R☉",
        "frequency": "~1 in 10,000",
        "blurb": "Carbon star with heavy **CH molecular bands** — metal-poor and "
                 "very old, a population II star. Most CH stars got their carbon "
                 "from a companion that has since become a white dwarf, so there's "
                 "often a dead star nearby.",
        "company": "Old halo systems, thin on planets. Look for a white dwarf "
                   "companion — that's the star that donated the carbon.",
        "scoopable": False,
    },
    {
        "code": "CHd", "name": "Carbon star CHd", "family": "dying", "tier": 4,
        "colour": "#c8563a", "label": "red",
        "temp": "3,500 - 5,000 K", "mass": "1 - 3 M☉", "radius": "10 - 100 R☉",
        "frequency": "fewer than 1 in 20,000",
        "blurb": "A CH star with **hydrogen-deficient** spectral lines on top — the "
                 "rarer variant of an already rare class.",
        "company": "As CH.",
        "scoopable": False,
    },
    {
        "code": "CS", "name": "Carbon star CS", "family": "dying", "tier": 4,
        "colour": "#cf5f3a", "label": "red",
        "temp": "2,500 - 3,500 K", "mass": "1 - 5 M☉", "radius": "50 - 300 R☉",
        "frequency": "~1 in 15,000",
        "blurb": "The boundary case: a star with roughly **equal carbon and "
                 "oxygen**, sitting exactly between the S-types and the true carbon "
                 "stars. Neither element wins, so both sets of bands are weak.",
        "company": "As C.",
        "scoopable": False,
    },
    {
        "code": "MS", "name": "S-type MS", "family": "dying", "tier": 4,
        "colour": "#e08a4a", "label": "orange-red",
        "temp": "2,400 - 3,500 K", "mass": "1 - 5 M☉", "radius": "50 - 300 R☉",
        "frequency": "~1 in 5,000",
        "blurb": "A red giant partway to becoming an S-type: zirconium oxide bands "
                 "appearing alongside the titanium oxide of a normal M giant. The "
                 "star is dredging up heavy elements it made itself.",
        "company": "Evolved systems — inner planets already consumed, outer gas "
                   "giants still there.",
        "scoopable": False,
    },
    {
        "code": "S", "name": "S-type", "family": "dying", "tier": 4,
        "colour": "#e08a4a", "label": "orange-red",
        "temp": "2,400 - 3,500 K", "mass": "1 - 5 M☉", "radius": "50 - 400 R☉",
        "frequency": "~1 in 8,000",
        "blurb": "**Zirconium oxide** in place of titanium oxide — the signature of "
                 "s-process elements dredged to the surface. A genuine intermediate "
                 "between the M giants and the carbon stars, and direct evidence of "
                 "a star manufacturing heavy elements in real time.",
        "company": "As MS. Frequently has a white dwarf companion.",
        "scoopable": False,
    },
    # --- giants and supergiants (journal composite codes) ----------------
    {
        "code": "K_OrangeGiant", "name": "Orange giant (K III)", "family": "giant",
        "tier": 4, "colour": "#ffab52", "label": "orange",
        "temp": "3,900 - 5,300 K", "mass": "1 - 5 M☉", "radius": "10 - 30 R☉",
        "frequency": "~1 in 5,000",
        "blurb": "A K star that has exhausted its core hydrogen and swollen. Same "
                 "colour as an orange dwarf, ten to thirty times the size — the "
                 "difference is entirely in the luminosity class.",
        "company": "Long arrival distances. Any world that used to be in the "
                   "habitable zone has been cooked; the current habitable zone sits "
                   "out where the gas giants are.",
        "scoopable": True,
    },
    {
        "code": "M_RedGiant", "name": "Red giant (M III)", "family": "giant",
        "tier": 4, "colour": "#ff6a45", "label": "deep orange-red",
        "temp": "2,300 - 3,900 K", "mass": "0.3 - 8 M☉", "radius": "20 - 100 R☉",
        "frequency": "~1 in 3,000",
        "blurb": "What Sol becomes. The core has collapsed and started fusing "
                 "helium while the envelope has ballooned outward — a red giant can "
                 "swallow the orbit of a close-in planet whole. Enormous, cool, and "
                 "unmistakable on approach.",
        "company": "The wreckage of an older system: stripped inner rocks, surviving "
                   "gas giants far out, and often a dusty belt where a planet used "
                   "to be.",
        "scoopable": True,
    },
    {
        "code": "M_RedSuperGiant", "name": "Red supergiant (M I)", "family": "giant",
        "tier": 5, "colour": "#ff5533", "label": "deep red",
        "temp": "3,000 - 4,000 K", "mass": "10 - 40 M☉", "radius": "200 - 1,500 R☉",
        "frequency": "fewer than 1 in 20,000",
        "blurb": "The largest stars by volume that exist. Betelgeuse is one. A red "
                 "supergiant is so distended its surface density is closer to a "
                 "vacuum than a solid — and it is a handful of million years from "
                 "detonating as a supernova.",
        "company": "Arrival points hundreds or thousands of light-seconds out. "
                   "Little survives close in; anything left orbits at a distance.",
        "scoopable": True,
        "notes": "Watch your drop-out. The exclusion zone on one of these is "
                 "enormous and the star's own glare hides how close you are.",
    },
    {
        "code": "A_BlueWhiteSuperGiant", "name": "Blue-white supergiant (A I)",
        "family": "giant", "tier": 5, "colour": "#dbe9ff", "label": "blue-white",
        "temp": "7,500 - 10,000 K", "mass": "10 - 40 M☉", "radius": "50 - 200 R☉",
        "frequency": "fewer than 1 in 30,000",
        "blurb": "An A-class star at supergiant scale — Deneb is one of these. "
                 "Brutally luminous: tens of thousands of times Sol's output, "
                 "sustained for only a few million years.",
        "company": "Vast, sparse systems. The arrival point alone can be a "
                   "four-figure light-second cruise.",
        "scoopable": True,
    },
    {
        "code": "B_BlueWhiteSuperGiant", "name": "Blue-white supergiant (B I)",
        "family": "giant", "tier": 5, "colour": "#c6dcff", "label": "blue-white",
        "temp": "10,000 - 30,000 K", "mass": "15 - 50 M☉", "radius": "20 - 150 R☉",
        "frequency": "fewer than 1 in 30,000",
        "blurb": "The B-class supergiant — Rigel's family. Hotter and bluer than the "
                 "A supergiants and among the most luminous objects in the galaxy "
                 "that are still fusing normally.",
        "company": "As the A supergiants: enormous, mostly empty, long cruises.",
        "scoopable": True,
    },
    {
        "code": "F_WhiteSuperGiant", "name": "White supergiant (F I)",
        "family": "giant", "tier": 5, "colour": "#f4f2e6", "label": "white",
        "temp": "6,000 - 7,500 K", "mass": "10 - 30 M☉", "radius": "50 - 200 R☉",
        "frequency": "fewer than 1 in 40,000",
        "blurb": "An F-class supergiant, crossing the instability strip on the H-R "
                 "diagram — this is the region where Cepheid variables live. Rarer "
                 "in the logs than the blue supergiants because stars pass through "
                 "this temperature band quickly on their way somewhere else.",
        "company": "Wide systems, distant arrival, little inside the old habitable "
                   "zone.",
        "scoopable": True,
    },
    {
        "code": "G_WhiteSuperGiant", "name": "Yellow supergiant (G I)",
        "family": "giant", "tier": 5, "colour": "#ffeec2", "label": "pale yellow",
        "temp": "5,000 - 6,000 K", "mass": "10 - 30 M☉", "radius": "50 - 300 R☉",
        "frequency": "fewer than 1 in 50,000",
        "blurb": "A G-class supergiant. The same colour as Sol at two hundred times "
                 "the radius — an evolved massive star caught crossing from blue to "
                 "red. One of the rarest ordinary-fusion stars in the game.",
        "company": "As the other supergiants.",
        "scoopable": True,
    },
    # --- degenerate remnants ---------------------------------------------
    {
        "code": "D", "name": "White dwarf (D)", "family": "remnant", "tier": 3,
        "colour": "#f2f6ff", "label": "white",
        "temp": "4,000 - 150,000 K", "mass": "0.5 - 1.4 M☉", "radius": "~0.01 R☉",
        "frequency": "~1 in 400",
        "blurb": "The exposed core of a dead sun-like star: roughly the mass of Sol "
                 "packed into the volume of Earth. It generates no energy at all — "
                 "everything it radiates is leftover heat, cooling for the rest of "
                 "time.",
        "company": "A picked-over system. Whatever the star burned through on its "
                   "way here is gone; what remains orbits far out.",
        "scoopable": False,
        "notes": "**Cone-boostable.** A white dwarf's jets give a smaller FSD boost "
                 "than a neutron star's and the cone is tighter — approach more "
                 "carefully than you would a neutron.",
    },
    {
        "code": "DA", "name": "White dwarf DA", "family": "remnant", "tier": 3,
        "colour": "#f2f6ff", "label": "white",
        "temp": "5,000 - 80,000 K", "mass": "0.5 - 1.4 M☉", "radius": "~0.01 R☉",
        "frequency": "~1 in 600",
        "blurb": "The commonest white dwarf: a **hydrogen** atmosphere over a "
                 "carbon-oxygen core. Roughly three quarters of all white dwarfs "
                 "are DA.",
        "company": "As D.", "scoopable": False,
    },
    {
        "code": "DB", "name": "White dwarf DB", "family": "remnant", "tier": 3,
        "colour": "#eef4ff", "label": "white",
        "temp": "12,000 - 30,000 K", "mass": "0.5 - 1.2 M☉", "radius": "~0.01 R☉",
        "frequency": "~1 in 2,000",
        "blurb": "A **helium**-atmosphere white dwarf — the hydrogen layer was "
                 "stripped or never survived. Second commonest type.",
        "company": "As D.", "scoopable": False,
    },
    {
        "code": "DC", "name": "White dwarf DC", "family": "remnant", "tier": 3,
        "colour": "#e6ecf5", "label": "featureless white",
        "temp": "4,000 - 12,000 K", "mass": "0.5 - 1.2 M☉", "radius": "~0.01 R☉",
        "frequency": "~1 in 2,000",
        "blurb": "A **continuous spectrum** — no absorption lines at all. Too cool "
                 "for anything in its atmosphere to leave a mark. These are the old "
                 "ones, quietly fading out.",
        "company": "As D.", "scoopable": False,
    },
    {
        "code": "DO", "name": "White dwarf DO", "family": "remnant", "tier": 4,
        "colour": "#e0ecff", "label": "blue-white",
        "temp": "45,000 - 120,000 K", "mass": "0.5 - 1.2 M☉", "radius": "~0.01 R☉",
        "frequency": "fewer than 1 in 20,000",
        "blurb": "**Ionised helium** lines — a white dwarf hot enough to strip its "
                 "own atmosphere's electrons. This is the freshly-exposed stage, "
                 "before it cools into a DB.",
        "company": "As D.", "scoopable": False,
    },
    {
        "code": "DQ", "name": "White dwarf DQ", "family": "remnant", "tier": 4,
        "colour": "#eaf0ff", "label": "white",
        "temp": "6,000 - 20,000 K", "mass": "0.5 - 1.2 M☉", "radius": "~0.01 R☉",
        "frequency": "fewer than 1 in 20,000",
        "blurb": "**Carbon** in the atmosphere, dredged up from the core through a "
                 "thin helium layer. A white dwarf showing you its own inside.",
        "company": "As D.", "scoopable": False,
    },
    {
        "code": "DX", "name": "White dwarf DX", "family": "remnant", "tier": 4,
        "colour": "#e6ecf5", "label": "white",
        "temp": "5,000 - 30,000 K", "mass": "0.5 - 1.2 M☉", "radius": "~0.01 R☉",
        "frequency": "fewer than 1 in 50,000",
        "blurb": "**Unclassifiable.** The spectral lines are there but they don't "
                 "match any known scheme. A genuine loose end in the catalogue.",
        "company": "As D.", "scoopable": False,
    },
    {
        "code": "DAB", "name": "White dwarf DAB", "family": "remnant", "tier": 4,
        "colour": "#f0f5ff", "label": "white",
        "temp": "12,000 - 30,000 K", "mass": "0.5 - 1.2 M☉", "radius": "~0.01 R☉",
        "frequency": "fewer than 1 in 20,000",
        "blurb": "Hydrogen **and** helium lines together — a layered atmosphere "
                 "caught mid-transition between DA and DB.",
        "company": "As D.", "scoopable": False,
    },
    {
        "code": "DAO", "name": "White dwarf DAO", "family": "remnant", "tier": 4,
        "colour": "#e8f1ff", "label": "blue-white",
        "temp": "45,000 - 120,000 K", "mass": "0.5 - 1.2 M☉", "radius": "~0.01 R☉",
        "frequency": "fewer than 1 in 30,000",
        "blurb": "Hydrogen over **ionised helium** — the very hot end of the DA "
                 "family, still shedding its outer layer.",
        "company": "As D.", "scoopable": False,
    },
    {
        "code": "DAZ", "name": "White dwarf DAZ", "family": "remnant", "tier": 4,
        "colour": "#f0f5ff", "label": "white",
        "temp": "5,000 - 30,000 K", "mass": "0.5 - 1.2 M☉", "radius": "~0.01 R☉",
        "frequency": "fewer than 1 in 30,000",
        "blurb": "A hydrogen white dwarf polluted with **metals** — and that's the "
                 "interesting part. Heavy elements sink out of a white dwarf's "
                 "atmosphere within weeks, so metals *being there* means something "
                 "fell in recently. A DAZ is a star that is currently eating a "
                 "planet.",
        "company": "As D — but the debris is the point.",
        "scoopable": False,
    },
    {
        "code": "DBZ", "name": "White dwarf DBZ", "family": "remnant", "tier": 4,
        "colour": "#eef4ff", "label": "white",
        "temp": "12,000 - 30,000 K", "mass": "0.5 - 1.2 M☉", "radius": "~0.01 R☉",
        "frequency": "fewer than 1 in 30,000",
        "blurb": "The helium-atmosphere version of a DAZ: **metal-polluted**, and "
                 "for the same reason. Something is falling into it.",
        "company": "As D.", "scoopable": False,
    },
    {
        "code": "DAV", "name": "White dwarf DAV (ZZ Ceti)", "family": "remnant",
        "tier": 4, "colour": "#f0f5ff", "label": "white, pulsing",
        "temp": "10,500 - 12,500 K", "mass": "0.5 - 1.2 M☉", "radius": "~0.01 R☉",
        "frequency": "fewer than 1 in 30,000",
        "blurb": "A **pulsating** hydrogen white dwarf — the whole star rings like a "
                 "bell, brightening and dimming over minutes. Only occurs in a "
                 "narrow 2,000 K temperature window, which is exactly why it's rare.",
        "company": "As D.", "scoopable": False,
    },
    {
        "code": "DBV", "name": "White dwarf DBV", "family": "remnant", "tier": 4,
        "colour": "#eef4ff", "label": "white, pulsing",
        "temp": "22,000 - 29,000 K", "mass": "0.5 - 1.2 M☉", "radius": "~0.01 R☉",
        "frequency": "fewer than 1 in 40,000",
        "blurb": "**Pulsating helium** white dwarf. Same phenomenon as a DAV in a "
                 "different, hotter instability strip.",
        "company": "As D.", "scoopable": False,
    },
    {
        "code": "DOV", "name": "White dwarf DOV", "family": "remnant", "tier": 4,
        "colour": "#e0ecff", "label": "blue-white, pulsing",
        "temp": "75,000 - 170,000 K", "mass": "0.5 - 1.2 M☉", "radius": "~0.01 R☉",
        "frequency": "fewer than 1 in 50,000",
        "blurb": "The hottest pulsating white dwarf — a star that has only just "
                 "stopped being a star, still over 100,000 K, and already ringing.",
        "company": "As D.", "scoopable": False,
    },
    {
        "code": "DCV", "name": "White dwarf DCV", "family": "remnant", "tier": 4,
        "colour": "#e6ecf5", "label": "white, pulsing",
        "temp": "6,000 - 12,000 K", "mass": "0.5 - 1.2 M☉", "radius": "~0.01 R☉",
        "frequency": "fewer than 1 in 50,000",
        "blurb": "A **pulsating featureless** white dwarf — no lines to read, but "
                 "measurably varying in brightness. The oddest corner of the D family.",
        "company": "As D.", "scoopable": False,
    },
    {
        "code": "N", "name": "Neutron star", "family": "remnant", "tier": 4,
        "colour": "#dff4ff", "label": "searing white-blue",
        "temp": "100,000 - 10,000,000 K", "mass": "1.4 - 3 M☉", "radius": "~0.00002 R☉",
        "frequency": "~1 in 1,500",
        "blurb": "A supernova core crushed until the electrons and protons merged "
                 "into neutrons — the mass of two Sols inside a sphere the size of "
                 "a city. A teaspoon of it weighs as much as a mountain range. It "
                 "spins fast enough to be measured in milliseconds and fires "
                 "relativistic jets from its poles.",
        "company": "A blasted system. The supernova cleared it out; what orbits "
                   "now either formed afterwards or was captured.",
        "scoopable": False,
        "notes": "**The jet cone.** Drop into the cone at low throttle and take the "
                 "supercharge for a **+300%** FSD range boost. This is what the "
                 "neutron highway is built on.",
    },
    {
        "code": "H", "name": "Black hole", "family": "remnant", "tier": 5,
        "colour": "#2a2a38", "label": "no light at all",
        "temp": "n/a", "mass": "3 - 60 M☉", "radius": "event horizon, ~10-100 km",
        "frequency": "~1 in 6,000",
        "blurb": "Gravity that won. The collapse didn't stop at neutron degeneracy "
                 "and there is now nothing there but a boundary — the event horizon "
                 "— past which no information comes back. You cannot see it; you "
                 "see the starfield behind it, bent.",
        "company": "Whatever survived the supernova, at a distance. Often binary "
                   "with a surviving star, which is how most of them were found.",
        "scoopable": False,
        "notes": "The lensing is subtle until you're close. Approach slowly and put "
                 "a bright starfield behind it — that's when the distortion reads.",
    },
    {
        "code": "SupermassiveBlackHole", "name": "Supermassive black hole",
        "family": "remnant", "tier": 6, "colour": "#15151f", "label": "no light at all",
        "temp": "n/a", "mass": "millions of M☉", "radius": "event horizon, ~10⁷ km",
        "frequency": "one, at the centre of the galaxy",
        # No backslash on the asterisk: the frontend's `mdInline` italic opener
        # can't follow a word character, so the star in "Sagittarius A*" is
        # already inert — escaping it just printed the backslash.
        "blurb": "**Sagittarius A*.** Four million solar masses at the galactic "
                 "core, and the anchor every other star in the galaxy orbits. There "
                 "is exactly one in Elite, ~25,900 LY from Sol, and reaching it is "
                 "the single most common long-haul goal in the game.",
        "company": "The core: the densest star field in the galaxy, packed with "
                   "everything on this list.",
        "scoopable": False,
        "notes": "Getting there is the achievement. The system is Sagittarius A*, "
                 "and the tourist beacon at the drop is worth the stop.",
    },
    {
        "code": "X", "name": "Exotic / unclassified", "family": "remnant", "tier": 6,
        "colour": "#8f7dff", "label": "unknown",
        "temp": "unknown", "mass": "unknown", "radius": "unknown",
        "frequency": "essentially never",
        "blurb": "The catch-all the game falls back to when a body has a StarType it "
                 "cannot describe. Almost nothing legitimately carries this — if one "
                 "turns up in your logs it is worth a screenshot and a Canonn report "
                 "before anything else.",
        "company": "Unknown by definition.",
        "scoopable": False,
    },
]

CLASSES_BY_CODE = {c["code"]: c for c in CLASSES}

FAMILIES = [
    {"key": "main",    "label": "Main sequence", "icon": "☀",
     "blurb": "Stars fusing hydrogen in the core, ordered hottest to coolest: "
              "**O B A F G K M**. All seven are fuel-scoopable — that's the KGBFOAM "
              "mnemonic — and together they are most of the galaxy."},
    {"key": "brown",   "label": "Brown dwarfs", "icon": "◐",
     "blurb": "**L T Y** — objects that formed like stars but never got heavy enough "
              "to ignite hydrogen. They glow from collapse heat alone and cool "
              "forever. Not scoopable: a brown-dwarf-only system will strand you."},
    {"key": "proto",   "label": "Protostars", "icon": "✧",
     "blurb": "**TTS** and **AeBe** — stars still forming, shining from gravitational "
              "contraction rather than fusion. Found where the gas still is, which "
              "means nebulae."},
    {"key": "dying",   "label": "Dying & peculiar", "icon": "☣",
     "blurb": "Wolf-Rayets, carbon stars and S-types: stars far enough through their "
              "lives that their own fusion products have reached the surface. What "
              "you're reading in the spectrum is the star's own ash."},
    {"key": "giant",   "label": "Giants & supergiants", "icon": "◉",
     "blurb": "The journal spells these as composite codes (`M_RedGiant`, "
              "`A_BlueWhiteSuperGiant`) rather than a class plus a luminosity. Same "
              "chemistry as their main-sequence namesakes, ten to a thousand times "
              "the radius."},
    {"key": "remnant", "label": "Remnants", "icon": "◍",
     "blurb": "What's left when fusion stops: white dwarfs, neutron stars, black "
              "holes. All carry luminosity **VII** or nothing at all, because none "
              "of them are on the H-R diagram any more. Two of the three will "
              "supercharge your FSD."},
]

FAMILY_ORDER = {f["key"]: i for i, f in enumerate(FAMILIES)}


# --------------------------------------------------------------------------
# Reading a label
# --------------------------------------------------------------------------
def spectral_label(star_type: Optional[str], subclass, luminosity: Optional[str]) -> str:
    """Rebuild the game's own one-line label from the three journal fields.

    ``("TTS", 5, "Va") -> "TTS5 Va"``. Composite giant codes carry their
    luminosity in the code already, so they're left alone.
    """
    if not star_type:
        return ""
    code = str(star_type)
    if "_" in code:                      # M_RedGiant etc — already a full label
        return (CLASSES_BY_CODE.get(code) or {}).get("name") or code
    out = code
    if subclass is not None:
        out += str(subclass)
    if luminosity:
        out += " " + str(luminosity)
    return out


def _is_star(body: dict) -> bool:
    return bool(body.get("star_type"))


# --------------------------------------------------------------------------
# The census — your own logs
# --------------------------------------------------------------------------
def _blank_stat() -> dict:
    return {
        "count": 0,
        "systems": set(),
        "labels": collections.Counter(),   # "M3 Va" -> n
        "regions": collections.Counter(),
        "first_discovered": 0,
        "hottest": None,
        "heaviest": None,
        "largest": None,
        "companions": collections.Counter(),   # planet classes in the same systems
    }


def _better(cur: Optional[dict], cand: dict, key: str) -> Optional[dict]:
    """Keep whichever record-holder has the larger `key`. Missing values lose."""
    if cand.get(key) is None:
        return cur
    if cur is None or (cur.get(key) or 0) < cand[key]:
        return cand
    return cur


def census(systems: dict, resolver=None) -> dict:
    """Walk every scanned body and tally the stars, by class and by region.

    Returns ``{"by_class": {code: stat}, "by_region": {...}, "totals": {...}}``
    with sets/Counters still live — [catalog] serialises them.
    """
    by_class: dict[str, dict] = {}
    region_stats: dict[str, dict] = {}
    total_stars = 0
    unknown_codes: collections.Counter = collections.Counter()

    for sys_name, rec in (systems or {}).items():
        bodies = (rec.get("bodies") or {}).values()
        stars = [b for b in bodies if _is_star(b)]
        if not stars:
            continue
        region = None
        if resolver is not None:
            region = resolver.region_of(sys_name, rec.get("star_pos")).get("region")
        # What else is in this system, computed once and shared by every star in
        # it — this is the "objects seen with" column, measured instead of asserted.
        planets = collections.Counter(
            b["planet_class"] for b in bodies if b.get("planet_class")
        )

        for b in stars:
            code = str(b["star_type"])
            if code not in CLASSES_BY_CODE:
                unknown_codes[code] += 1
            total_stars += 1
            st = by_class.setdefault(code, _blank_stat())
            st["count"] += 1
            st["systems"].add(sys_name)
            st["labels"][spectral_label(code, b.get("subclass"), b.get("luminosity"))] += 1
            if region:
                st["regions"][region] += 1
            # was_discovered is False only when you were the first to scan it;
            # None means the flag never arrived. See [[wasdiscovered-flips-on-resale]].
            if b.get("was_discovered") is False:
                st["first_discovered"] += 1
            st["companions"].update(planets)

            cand = {
                "name": b.get("name") or sys_name,
                "system": sys_name,
                "label": spectral_label(code, b.get("subclass"), b.get("luminosity")),
                "temperature": b.get("temperature"),
                "mass": b.get("mass_em"),
                "radius_sol": (b["radius"] / SOLAR_RADIUS_M) if b.get("radius") else None,
            }
            st["hottest"] = _better(st["hottest"], cand, "temperature")
            st["heaviest"] = _better(st["heaviest"], cand, "mass")
            st["largest"] = _better(st["largest"], cand, "radius_sol")

            if region:
                rs = region_stats.setdefault(region, {
                    "stars": 0, "codes": collections.Counter(),
                    "systems": set(), "by_tier": collections.Counter(),
                })
                rs["stars"] += 1
                rs["codes"][code] += 1
                rs["systems"].add(sys_name)
                ref = CLASSES_BY_CODE.get(code)
                if ref:
                    rs["by_tier"][ref["tier"]] += 1

    return {
        "by_class": by_class,
        "by_region": region_stats,
        "total_stars": total_stars,
        "unknown_codes": unknown_codes,
    }


def _serialise_class(ref: dict, st: Optional[dict], total_stars: int) -> dict:
    """One glossary card: the reference entry plus your own numbers on it."""
    out = dict(ref)
    out["tier_label"] = TIER_BY_N[ref["tier"]]["label"]
    out["tier_key"] = TIER_BY_N[ref["tier"]]["key"]
    if not st:
        out["you"] = {"count": 0, "systems": 0, "found": False, "labels": [],
                      "regions": [], "first_discovered": 0, "companions": [],
                      "share": 0.0, "hottest": None, "heaviest": None,
                      "largest": None}
        return out

    # The reference `company` text is a generalisation; these counts are what
    # your own logs actually contain in systems holding this class. Ring/belt
    # pseudo-bodies never reach here — they carry no planet_class.
    companions = [{"name": n, "count": c} for n, c in st["companions"].most_common(5)]
    out["you"] = {
        "count": st["count"],
        "systems": len(st["systems"]),
        "found": True,
        "first_discovered": st["first_discovered"],
        "share": (st["count"] / total_stars * 100) if total_stars else 0.0,
        "labels": [{"label": l, "count": c} for l, c in st["labels"].most_common(12)],
        "label_variants": len(st["labels"]),
        "regions": [{"region": r, "count": c} for r, c in st["regions"].most_common()],
        "companions": companions,
        "hottest": st["hottest"],
        "heaviest": st["heaviest"],
        "largest": st["largest"],
    }
    return out


def catalog(systems: dict, resolver=None) -> dict:
    """The whole tab's payload: glossary + your census + the region breakdown."""
    c = census(systems, resolver)
    by_class, total = c["by_class"], c["total_stars"]

    entries = [_serialise_class(ref, by_class.get(ref["code"]), total) for ref in CLASSES]
    entries.sort(key=lambda e: (FAMILY_ORDER.get(e["family"], 99), -e["tier"], e["code"]))

    found_codes = {code for code, st in by_class.items() if st["count"] > 0}
    known_total = len(CLASSES)
    found_known = len(found_codes & set(CLASSES_BY_CODE))

    # Tier progress — the collection ladder. Denominator is the number of
    # classes at that tier, so "3/7 Tier IV" reads as a completion bar.
    tiers = []
    for t in TIERS:
        at_tier = [ref for ref in CLASSES if ref["tier"] == t["tier"]]
        got = [ref for ref in at_tier if ref["code"] in found_codes]
        tiers.append({
            **t,
            "total": len(at_tier),
            "found": len(got),
            "stars": sum(by_class[ref["code"]]["count"] for ref in got),
            "codes": [ref["code"] for ref in at_tier],
            "found_codes": [ref["code"] for ref in got],
        })

    # Per region: which classes and which tiers you have there. A region where
    # you've only ever seen Tier I is a region with work left in it.
    regions_out = []
    for region, rs in c["by_region"].items():
        codes = rs["codes"]
        best = max((CLASSES_BY_CODE[k]["tier"] for k in codes if k in CLASSES_BY_CODE),
                   default=0)
        regions_out.append({
            "region": region,
            "stars": rs["stars"],
            "systems": len(rs["systems"]),
            "classes": len(codes),
            "best_tier": best,
            "best_tier_label": TIER_BY_N[best]["label"] if best else None,
            "by_tier": {str(t): rs["by_tier"].get(t, 0) for t in range(1, 7)},
            "top": [{"code": k, "count": v,
                     "name": (CLASSES_BY_CODE.get(k) or {}).get("name", k),
                     "tier": (CLASSES_BY_CODE.get(k) or {}).get("tier", 0)}
                    for k, v in codes.most_common(6)],
            # The rarest thing in this region, which is the row's actual headline.
            "rarest": _rarest_in(codes),
        })
    regions_out.sort(key=lambda r: (-r["best_tier"], -r["classes"], r["region"]))

    return {
        "families": FAMILIES,
        "tiers": tiers,
        "luminosity": LUMINOSITY,
        "entries": entries,
        "regions": regions_out,
        "summary": {
            "total_stars": total,
            "classes_found": found_known,
            "classes_total": known_total,
            "systems_with_stars": sum(len(st["systems"]) for st in by_class.values()),
            "label_variants": sum(len(st["labels"]) for st in by_class.values()),
            # A StarType the glossary doesn't know about is a real finding, not a
            # bug to swallow — surface it rather than dropping it silently.
            "unlisted": [{"code": k, "count": v}
                         for k, v in c["unknown_codes"].most_common()],
        },
    }


def _rarest_in(codes: collections.Counter) -> Optional[dict]:
    best = None
    for code, n in codes.items():
        ref = CLASSES_BY_CODE.get(code)
        if not ref:
            continue
        if best is None or ref["tier"] > best["tier"] or (
            ref["tier"] == best["tier"] and n < best["count"]
        ):
            best = {"code": code, "name": ref["name"], "tier": ref["tier"],
                    "tier_label": TIER_BY_N[ref["tier"]]["label"], "count": n}
    return best


# --------------------------------------------------------------------------
if __name__ == "__main__":
    # Self-test against the real journals — the same shape the route returns.
    import app

    d = app.data()
    import regions as _regions
    res = _regions.Resolver(d["systems"], d.get("codex_entries"))
    cat = catalog(d["systems"], res)
    s = cat["summary"]
    print(f"[stellar] {s['total_stars']} stars scanned across "
          f"{s['systems_with_stars']} systems")
    print(f"[stellar] {s['classes_found']}/{s['classes_total']} classes found, "
          f"{s['label_variants']} distinct spectral labels")
    for t in cat["tiers"]:
        print(f"[stellar]   Tier {t['tier']} {t['label']:<10} "
              f"{t['found']}/{t['total']} classes, {t['stars']} stars")
    if s["unlisted"]:
        print(f"[stellar] NOT IN GLOSSARY: {s['unlisted']}")
    print(f"[stellar] {len(cat['regions'])} regions with stars; "
          f"top: {[r['region'] for r in cat['regions'][:3]]}")
