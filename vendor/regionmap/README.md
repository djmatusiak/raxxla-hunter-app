# EliteDangerousRegionMap (vendored)

Source: https://github.com/klightspeed/EliteDangerousRegionMap — MIT licensed
(see `LICENSE`, retained verbatim as the licence requires). Unmodified.

Maps galactic coordinates to Elite's 42 codex regions via a 93x30 polar grid at
~49.35 ly spacing, run-length encoded in `RegionMapData.py`. Boundaries were
mapped by observing the region name the game displays when jumping.

**Use `findRegionForBoxel(id64)`, not `findRegion(x, y, z)`.** Elite assigns a
codex entry's region from the system's *boxel* coordinates, not its exact
position. Measured against 128 systems the game itself labelled in a real save:
boxel **128/128**, exact coordinates **127/128**. The single disagreement
(Byua Auwsy EL-P e5-31 — the game says Formorian Frontier, its true position
falls in The Veils) is the boxel/coordinate discrepancy the upstream README
documents, not an error in the map.

`findRegionsForSystems()` calls EDSM; [regions.py](../../regions.py) never uses
it, so nothing here touches the network.
