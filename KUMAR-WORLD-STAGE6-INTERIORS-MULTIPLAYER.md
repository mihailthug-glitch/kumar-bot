# Kumar World — Stage 6: Live interiors & multiplayer

## Client
- Added a dedicated virtual joystick inside the interior viewport. It uses pointer capture, 360-degree input, and stops movement on release/cancel.
- Replaced the four arrow-only movement buttons with the interior joystick.
- Added distinct top-down floor palettes for the bank, hospital, police station, supermarket, restaurant, and home.
- Split interior actors into a live DOM layer so room positions/emotes repaint on every realtime packet without rebuilding the whole modal.
- Added player display names and avatars inside shared rooms, with short CSS position transitions.

## Realtime / authority
- Reuses the existing authenticated one-use-ticket WebSocket connection.
- Interior movement still sends intents to the server; server-side speed limits and furniture collision checks remain authoritative.
- Public interiors and shared homes continue to broadcast room join/position/leave events only to occupants of the same room.
- Main city map continues to show nearby online players from the server's proximity-filtered realtime stream.

## Validation
- `node --check` on the inline application JavaScript.
- `test_kumar_app_live_interiors.js`: 8/8.
- `test_kumar_app_public_interiors.js`: 5/5.
- `test_kumar_app_realtime.js`: 8/8.
- `test_kumar_app_room_emotes.js`: 5/5.
- `test_kumar_app_shared_room.js`: 7/7 (updated for joystick controls).
- Python suites `test_kumar_world_interiors`, `test_kumar_world_realtime`, `test_kumar_world_ws_integration`: 55/55.
