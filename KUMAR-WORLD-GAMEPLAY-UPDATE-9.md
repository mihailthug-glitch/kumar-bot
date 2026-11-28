# Kumar World — Gameplay Update 9

## Shared public-building interiors

This update adds the first public interiors to the existing shared-room realtime system.

### Included buildings

- Bank (`bank`)
- Hospital (`hospital`)
- Police station (`police`)
- Supermarket (`supermarket`)
- Restaurant (`restaurant`)

### Behavior

- Each supported building has its own static interior layout, title, description, object placements, and room capacity.
- The client only receives an interior after the HTTP action confirms the building is open and the character's current city location matches that building.
- WebSocket room entry is separately authorized by the server. The authenticated player's authoritative city position must still be within the building interaction radius.
- Players entering the same public building join the same room instance (`public:<building_id>`), see each other's presence and movement, and are isolated from other building interiors.
- Reconnection restores public-room membership by building ID.
- Interior objects are loaded into the same server-side movement collision system used by home rooms.
- Existing home-room keys and entry messages remain compatible.

### Files changed

- `kumar_world_interiors.py` — static public interior catalog and safe copy-returning accessor.
- `kumar_world_realtime.py` — separate public-room authorization/layout callbacks and room namespaces.
- `kumar_webapp.py` — authenticated HTTP entry action and WebSocket proximity authorization.
- `kumar_app.html` — public building entry controls, room presentation, and reconnect behavior.
- `test_kumar_world_realtime.py`, `test_kumar_world_interiors.py`, `test_kumar_app_public_interiors.js` — coverage for layouts, shared occupancy, authorization, collision layouts, and UI wiring.

### Compatibility

- No database schema changes or migrations.
- No new third-party dependencies or environment variables.
- Existing home-room entry, privacy checks, furniture editing, and realtime movement remain available.
- Public interiors are static in this update; their props are not user-editable.

### Not implemented

- Bank transactions, hospital healing, police actions, or supermarket purchases from inside the room.
- Player-to-player physical collision.
- Free-form touch joystick inside interiors (movement still uses the directional controls).
- Door-based automatic exit to the exact city coordinate; close button leaves the room overlay.
- Cross-process room synchronization between multiple server instances. Room presence remains in the current realtime process.

### Validation performed

- `python -m py_compile kumar_world_interiors.py kumar_world_realtime.py kumar_webapp.py`
- `pytest -q test_kumar_world_realtime.py test_kumar_world_interiors.py test_kumar_world_home.py test_kumar_world_presence.py`
- `node test_kumar_app_public_interiors.js`
- `node test_kumar_app_shared_room.js`
- `node test_kumar_app_home_room.js`
- `node test_kumar_app_realtime.js`
- Inline JavaScript syntax check with `node --check`.
