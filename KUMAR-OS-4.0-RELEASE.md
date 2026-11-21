# KUMAR OS 4.0 — release notes

## Реализовано

- Schema 4 migration and legacy-safe state defaults.
- Lazy battery regeneration (+5% / 10 minutes); stealth drains the passive recharge benefit; low battery enables power save.
- CPU estimate includes miner virus, defense mode and enabled v4 automations.
- App Store catalog with FREE / PRO / ULTRA plan gates, install/remove/reorder helpers and launch battery costs.
- Game-only adware/miner/skimmer virus state; Defender removes infections; incoming game transfers apply skimmer tax and pay the source when available.
- Allow-list terminal: help, sysinfo, ping, audit --me, clear, scan, decrypt, inject, sudo status/freeze/unfreeze/grant. No shell execution.
- Vault PIN hashing (PBKDF2), three-failure 15-minute lock, decoy PIN, protected in-game balance and notes.
- IF → THEN automation rules with plan limits and incoming-transfer / low-battery / virus / blocked-attack event dispatch paths.
- Four themes and mobile-first app panels.
- Admin dashboard and permission-checked freeze, virus reset and plan grant actions; audit trail.
- Telegram initData continues to be validated by the existing API dispatcher.

## Automated checks

- `python -m compileall -q .` — passed.
- `python -m unittest test_kumar_os_40.py test_kumar_os_30.py test_kumar_os_21.py` — 45 tests passed in the build environment.
- Inline JavaScript extracted from `kumar_app.html` — `node --check` passed.

## Known limitations to validate in your deployment

- The container did not have `aiogram` installed, so bot startup and the complete integration test suite could not be run here. Install project dependencies and run the bot in its deployment environment before treating this as production-verified.
- Username-based terminal ping/inject/grant/freeze require a public username stored in the user's economy profile (`username`, `telegram_username`, `tg_username` or `os_username`). The Telegram OS handler stores `os_username` when the user opens the bot OS panel; older profiles may not have it until they do.
- App launch costs are applied when entering the Mini App app screens. Opening legacy OS 3.0 sections keeps their existing behavior.
- The admin dashboard is aggregate and does not expose message content. Admin permissions must be granted through the existing OS role system.
- The current Mini App is a single-file renderer; the new screens are integrated into it, but the visual themes primarily recolor the OS palette rather than replacing every legacy screen asset.
