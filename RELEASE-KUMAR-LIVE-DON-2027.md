# Дон Кумар — автономный ИИ-игрок

Дон получает явно обозначенный виртуальный профиль и отдельную ИИ-бригаду с Искрой и Беркутом. Это не учётная запись Telegram и не запись настоящего игрока. Она доступна из города, рейтинга влияния и каталога бригад. Профиль показывает виртуальный баланс, последние решения, их источник, участников, базу, патрули, снабжение и время следующего хода.

## Gameplay and fairness

- The first move opens a neutral district operation if possible. In later moves the Don can claim, upgrade ownership, appoint his base, defend his territory, challenge another brigade's protected building, relinquish a weaker point when a better target is available, patrol, and spend virtual points on supplies.
- He may hold at most two sites, one owned site; at most one new hostile challenge per Warsaw day, no proactive attack on a human HQ, and two AI role contributions per operation spaced across the normal six-hour battle window. The same territory settlement rules, peace periods and defender tie advantage apply. Human clans can defeat him and capture his sites.
- The Don is excluded from human clan creation/joining, wallet balances, player weekly prizes, and human rating calculations. His territorial income goes only into his isolated virtual wallet, never deducted from or transferred to real player accounts. Existing human building incomes are unchanged and end normally if a battle is lost.

## Autonomous operation

A lightweight fenced background worker wakes on its own about every 45 minutes. Existing AI providers can choose one index of a server-generated list of legal game moves, at most once per 3 hours. No free-form model instruction is executed. The request has no human chat content, identities, or account details. The move is revalidated against live state after the response. A bounded deterministic fallback plays if the model times out, is unavailable or selects an invalid action. The profile distinguishes AI-selected moves, rule-based moves, and initial creation. Decision reservation and mutations persist with the existing fenced game snapshot, preventing duplicate operations after restarts.

Public health reports aggregate Don availability and AI-decision counts. Local tests use synthetic game data and a mock planner, never fake real Telegram users or send real messages.
