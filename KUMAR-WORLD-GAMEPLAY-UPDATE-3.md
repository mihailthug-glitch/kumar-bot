# Kumar World — Gameplay Update 3

## Scope
This update adds the first server-validated proximity interaction path for city buildings. It does not claim to implement building interiors or collision geometry.

## Changes
- `kumar_world.py`: building snapshots now include their static `x` and `y` map coordinates so the client can show proximity affordances.
- `kumar_world_realtime.py`: added the WebSocket `interact` message. The server validates that the target is an open building and that the authenticated player's authoritative position is within `INTERACT_RADIUS` before returning an `interaction` event.
- `kumar_app.html`: added a contextual map action, hidden until the player is within 60 world units of an open building. Tapping a building or pressing the contextual action sends the same server-validated interaction intent. On acceptance, the existing Kumar World location selection flow is invoked.
- `test_kumar_world_realtime.py`: tests accepted, out-of-range, and unknown/closed building interactions.
- `test_kumar_app_realtime.js`: tests visibility of the contextual action and the client message sent to the server.

## Compatibility and deployment
- No database schema changes or migrations.
- No new dependencies or environment variables.
- Existing WebSocket `move` and `ping` messages remain unchanged.
- Existing HTTP world actions and bot commands remain unchanged.

## Verified
- Python: `python -m pytest -q test_kumar_world_presence.py test_kumar_world_realtime.py test_kumar_world_api.py test_kumar_world_home.py test_kumar_world_ws_integration.py`
- JavaScript: `node test_kumar_app_realtime.js`
- Python syntax: `python -m py_compile kumar_world.py kumar_world_realtime.py`

## Not implemented in this update
- Physical building collision geometry.
- Separate interior instances and shared interior presence.
- Door-based enter/exit transitions.
- Dedicated bank/shop/workplace interior panels.

The contextual action opens the existing location-selection flow; it is not a separate 3D/2D interior transition.
