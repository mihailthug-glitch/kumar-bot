# Kumar World — 2D city environment pass

## What changed

- Reworked the static city background into a clearer top-down street layout: sidewalks, curbs, lane markings, pedestrian crossings and stop-line details.
- Added deterministic street trees, small park paths, benches and street fixtures so the map has readable public spaces.
- Added simple flat top-down car sprites to the road network. They are decorative map art and do not claim to be drivable vehicles.
- Improved building roof detail with rooftop equipment, skylights and clearer entrances while keeping every building a flat top-down footprint (no isometric walls or perspective).
- Preserved the existing world coordinates, building hitboxes, server-authoritative interaction, joystick input, multiplayer actors, zoom/pan and day/night/weather layers.

## Validation

- `node --check kumar_city_map.js`
- `node test_kumar_app_realtime.js` — 8/8
- `node test_kumar_app_public_interiors.js` — 5/5
- `node test_kumar_app_home_room.js` — 11/11
- `node test_kumar_app_shared_room.js` — 7/7
- `node test_kumar_app_room_emotes.js` — 5/5
- `python -m pytest -q test_kumar_world_update12.py test_kumar_world_interiors.py test_kumar_world_presence.py test_kumar_world_api.py test_kumar_world_client_contract.py` — 43 passed, 10 subtests passed

Decorative vehicles are not yet interactive, and this pass does not add vehicle driving, combat, or new server-side gameplay systems.
