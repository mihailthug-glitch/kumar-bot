# Kumar World — Gameplay Update 4

## Scope
This update adds server-authoritative collision checks for a subset of standalone city buildings. It does not claim that every visual structure is already a solid collider: several catalog buildings overlap the existing road corridors in the current map layout, and blocking those footprints would cut off the road network.

## Changes
- `kumar_world_presence.py`
  - Adds a configurable static obstacle model with rectangular building footprints.
  - Adds an 8-world-unit player collision radius and denser path sampling.
  - Keeps a narrow doorway corridor from each configured building to its nearest road.
  - Adds `city_obstacles(catalog)` to build colliders from the existing `kumar_evolution.CATALOG`, using the same footprint sizes as the city renderer.
  - Buildings whose current footprint overlaps a road corridor are intentionally omitted from collision blocking to preserve traversable streets. With the current 24-entry catalog, 9 standalone buildings receive colliders; the remaining 15 overlap a road corridor or intersection and are deliberately left passable until the city layout is revised.
- `kumar_webapp.py`
  - Configures the existing realtime world with colliders derived from the existing city catalog.
- `test_kumar_world_presence.py`
  - Adds tests for solid building walls, door passage, server-side path rejection, and road-overlap exclusions.

## Compatibility and deployment
- No database schema changes or migrations.
- No new dependencies or environment variables.
- Existing WebSocket protocol and movement message shape are unchanged.
- Existing bot commands, economy, homes, and stored player positions are unchanged.
- Collision geometry is in-memory static map configuration; no production data is rewritten.

## Verification
- Python targeted World/realtime/API/home/persistence/expiry/reward/calibration/client-contract tests: 126 passed, 17 subtests passed.
- JavaScript realtime client tests: 8/8 passed.
- JavaScript social UI smoke test passed.
- Python compilation for modified modules.

## Known limitations
- Collision geometry is not yet applied to every building because the current map places some structures directly over road corridors.
- No interior instances, door-based room transitions, or shared indoor presence are implemented here.
- This update does not add client-side prediction; the server remains authoritative and rejects movement paths through walls.
