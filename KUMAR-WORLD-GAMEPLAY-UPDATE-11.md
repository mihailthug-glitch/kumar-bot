# Kumar World — Gameplay Update 11

## Public building services

- Bank: deposit and withdraw napas using the existing player economy. Bank funds are stored per player under `kumar_world.bank_accounts` and are not city treasury funds.
- Hospital: characters now have a health value (legacy characters are migrated to 100 on their next world load). Treatment restores up to 25 health for 150 napas, capped at 100.
- Police station: players can submit a short report (8–300 characters); reports are retained in a bounded server-side list and rate-limited per player.
- The public interior UI exposes actions only in the matching building. The API independently checks the character's current world place.
- Bank and hospital operations use transaction IDs to prevent duplicate charges. All balance changes use `kumar_tx`.

## Compatibility

- Existing napas remain the only currency.
- Existing inventory, house, city treasury and reward systems remain separate and unchanged.
- Existing world saves are migrated lazily; no destructive migration is required.

## Current limitations

- Police reports are recorded but there is not yet a moderator inbox / response workflow.
- Supermarket catalog purchase and restaurant food effects are not part of this update; the supermarket links back to the existing world shop. Restaurant is currently a social interior.
- Bank funds are internal game savings, not a real payment or withdrawable currency.
- The public-service API checks the server-side character place. It does not yet verify WebSocket room membership across processes.
