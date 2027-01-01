# KUMAR LIVE compact / territory-2027.2

## Player experience

- Buildings use a responsive 3/4-column tile grid, with all/claimable/ours/battles filters. Only actual catalog locations look interactive, and each map marker is a native touch/keyboard control. A small touch jitter no longer pans the map.
- Brigade headquarters is a compact dashboard. Territory, roster, directory, treasury/roles, invites, history, base and old personal assets open on demand. Other brigades have public emblems and descriptions; only the boss can edit their own brigade's emblem and description. The 12 fixed emblems are lightweight, with legacy emoji fallback and no photo upload.
- Influence, weekly scores, and operation history have independent paginated views. Old weekly rewards remain unchanged.
- Common player-name rendering shows the brigade emblem on participating Mini App profiles, rankings, search results and social cards according to existing profile privacy. The personal avatar editor on home and My Profile uses the existing own-profile JPEG/PNG endpoint and does not change brigade emblems.
- The seasonal panel defaults to collapsed for new real sessions while honoring explicitly saved choices. Home shortcuts, menu, district hub, profile and OS use tighter spacing/tiles with native inputs and accessible controls. Game achievements can be expanded from the player profile.

## Territory payouts

Hourly building budgets are the original rate clamped to 100–1,000 virtual napas: 100 for small sites, 200 for medium sites, 700 for large sites and 1,000 for the stadium. Non-claimable municipal locations do not pay. Both protected and owned districts pay the same building budget. Each complete hour is split among current verified members (including offline players). Whole-unit rounding remainders rotate across members; existing wallet caps remain in force. No personal investment income is deducted or replaced.

The first income hour for previously controlled buildings starts from the first settlement after release. New captures start a new clock; an upgrade by the same clan preserves its clock. A lost building stops crediting the former owner at the operation deadline. Release and dissolved clans stop subsequent accrual. Completed missed hours are aggregated rather than replayed one by one. Wallet credits and the durable per-building paid-through cursor are persisted together through the existing instance fence. Failed-save retry, restart, calendar time advancement, transfer, equal shares and inactive members are covered by isolated tests.

## Release / rollback

No migration deletes or rewrites player data. Old city investments, ownership, and clan membership continue to exist. The public health endpoint advertises build live-2027.3 and territory-2027.2. The public HTML versions the city JS URLs to avoid stale WebView scripts. A rollback must not restore an outdated balance snapshot or clear the territory state: stop the new scheduler by reverting code, leaving durable data intact.
