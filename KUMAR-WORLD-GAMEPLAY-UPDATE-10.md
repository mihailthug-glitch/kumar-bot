# Kumar World — Update 10: Multiplayer RP emotes

## What changed

- Added six room actions: wave, dance, clap, laugh, heart, and sit.
- Actions are available in both shared home rooms and public building interiors.
- The server checks that the player is currently a member of a room.
- The server accepts only a fixed whitelist of emote identifiers and maps each identifier to a safe emoji; arbitrary client text/HTML is never broadcast.
- Emotes are broadcast only to members of the same room, including the sender.
- A server-side 1.5-second per-player cooldown prevents rapid spam.
- The client renders a short-lived speech-style emoji bubble over the acting player's avatar.
- Cooldown state is cleaned up when the player disconnects.

## Compatibility

- No database schema changes, migrations, new dependencies, or environment variables.
- Existing room movement, furniture collisions, home privacy, and public-room authorization are unchanged.
- The existing global realtime message-rate limit remains in force as an additional protection.

## Not implemented in this update

- Persistent character health, hospital treatment, bank account operations, supermarket checkout, or police workflows.
- Full-body sprite animations; actions currently appear as temporary emoji bubbles.
- Player-to-player collision or cross-process room synchronization.

## Validation

- `python -m py_compile kumar_world_realtime.py kumar_world_interiors.py kumar_webapp.py`
- `python -m pytest -q test_kumar_world*.py`
- `node test_kumar_app_room_emotes.js`
- Existing public-interior, shared-room, home-room, and realtime client tests.
- Inline JavaScript syntax check.
