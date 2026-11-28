# Kumar World — Gameplay Update 8

## Server-authoritative furniture collision inside shared home rooms

- The realtime hub loads the owner's saved furniture layout when a player enters or re-enters a home room.
- Furniture positions and rotations are cached per home, so movement packets do not trigger database reads.
- Room movement checks the full movement segment at short intervals; players cannot tunnel through furniture by sending a large movement step.
- Furniture footprints rotate with the saved 90-degree orientation.
- When a direct path is blocked, the server attempts axis sliding so players can move around furniture instead of becoming stuck.
- The existing home visit authorization and privacy check still runs before room membership is granted.
- Re-entering the room refreshes the cached layout after the owner edits furniture; all current visitors then use the refreshed collision map.

## Files changed

- `kumar_world_realtime.py` — room layout cache, rotated furniture footprints, swept collision checks, axis sliding.
- `kumar_webapp.py` — secure server-side home layout provider for the realtime hub.
- `test_kumar_world_realtime.py` — collision, rotation, and no-layout compatibility tests.

## Validation performed

- `python -m py_compile kumar_world_realtime.py kumar_webapp.py`
- `pytest -q test_kumar_world_realtime.py test_kumar_world_ws_integration.py test_kumar_world_home.py test_kumar_world_presence.py`
- `node test_kumar_app_shared_room.js`
- `node test_kumar_app_home_room.js`
- `node test_kumar_app_realtime.js`

This update does not yet add player-to-player collision, a free-form touch joystick inside rooms, or public-building interiors.
