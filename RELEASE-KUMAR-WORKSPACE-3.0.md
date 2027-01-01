# Kumar Workspace 3.0 — audit and navigation consolidation

## Scope and findings
Reviewed the current Mini App entry point, menu, Home, District, player profile,
shell navigation, API wrapper, polling/refresh paths and existing browser and
server regression contracts. The 584 KB HTML serves game, OS, social, LIVE,
donate and launcher surfaces; replacing the application wholesale would risk
breaking legacy content, deep links, game sessions and Telegram authentication.

| Finding | Resolution |
|---|---|
| Menu has duplicated labels and no direct entries for some district screens | One static catalog for Menu, Home shortcuts and District; current LIVE route replaces the historical city entry |
| All menu items occupy vertical space, limited keyword matching | One expanded category at a time; multiword case-insensitive search with Russian ё/е normalization and aliases |
| Home has repeated shortcuts and secondary character information | Four customizable locally stored shortcuts; collapsible character/garage section; daily reward stays on Home |
| Profile settings precede player search and repeat privacy | Search above secondary settings; own-profile settings grouped; another player's privacy respected |
| Background rerender closes disclosure panels | Preserve the state of curated disclosures across renders |
| Work/card-game/Crash timers can still poll while launcher or OS is active | Require active game shell; single-flight recurring state reads and ignore stale route responses; skip hidden-document countdown work |
| Concurrent balance polls and edits may cause unnecessary rerenders | One balance refresh in flight; snapshot header updates without rebuilding interactive screens; avoid active input/sheet and hidden state |
| Returning from a menu subpage can preserve old scroll position | Reset scroll on explicit menu navigation |

## Constraints and compatibility
- No new dependencies, backend API requests for the catalog/search/pins, assets,
  service loops, database migration, economy rules or Telegram permissions.
- Only allowlisted section identifiers are persisted under the numeric authenticated
  user ID; no user content or credentials. Admin links are conditional on current
  role and never pinnable; backend auth is unchanged.
- Max four pins. These preferences stay on the device; they do not sync across devices.
- Existing five main tabs, routes, notification/game actions, LIVE, OS, seasonal
  content and donor frames are retained. The historical 2.0 build marker is kept
  for compatibility; the workspace marker is 3.0.
- Scope is the Mini App shell and integration paths, not a penetration test or
  exhaustive revalidation of every game/backend implementation.

## Validation
Browser fixture tests cover compact navigation, search aliases, pin capacity,
account isolation, persistence, invalid local IDs, disclosure persistence,
profile and privacy, and background polling on an inactive shell. Run the
existing Mini App workflow for real HTML, server contracts and old game tests.
