# Kumar OS 5.0 — Foundation (Identity & Privacy)

## Added
- `kumar_identity.py` — единый слой публичной идентичности
- API `profile` — просмотр профиля любого игрока
- API `privacy` — настройки видимости профиля/статистики/активности
- API `search` — поиск по нику + рекомендации знакомых/активных
- Поле `privacy` в economy (defaults: всё открыто)
- `identity` объект в snapshot главной

## Changed
- Рейтинг и Район используют единую карточку пользователя
- Kumreddit авторы берут роль/донат/ник из identity
- Баланс в публичных топах скрыт от чужих
- Support tier корректно гаснет после `support_until`

## Security
- Роли и донат-тиры по-прежнему считаются только на сервере
- Скрытые профили не отдаются в поиск/рейтинг чужим
- Auth initData без изменений (HMAC + TTL)

## Compatibility
- Старые поля API сохранены
- Данные пользователей и платежей не трогались

## UI pass (этап 1)

### Главная
- Поиск игроков (ник/ID) + рекомендации при пустом запросе
- Быстрые кнопки: профиль, район, Kumreddit, приватность

### Профиль
- При открытии ника подгружается игровая карточка (`/api/profile`)
- Статы: авторитет, репутация, замуты, дуэли, дата регистрации
- Скрытый профиль показывается корректно

### Приватность
- Sheet с тумблерами profile_public / stats / activity / achievements / messages
- Переключатель «Тяжёлые анимации доната» (localStorage + CSS reduce-motion)

### Район
- Баланс в топе не ломается, если сервер скрыл его (null)

Донат-свечения Support/Меценат/VIP/Legend уже были — сохранены, можно отключить анимации.

## Admin Hub (этап 2)

### Backend
- `kumar_admin_hub.py` — единый серверный слой админки
- API `GET/POST /api/admin_hub`
- Действия: search, player, roles, resources, block, donate (target), debuff, god, audit
- Все действия пишутся в `os_audit`
- Бесплатный донат выдаётся **цели** (`target`), без фиктивного Stars-платежа
- Исправлено: старый `donate_free` больше не только «себе»

### UI
- Раздел «Ещё → Админ» = Admin Hub
- Обзор: игроки / админы / stars / платежи
- Финансы: платежи, топ донатеров, free grants
- Поиск игроков + карточка цели
- Выдача VIP/PREMIUM/ADMIN, ресурсов, донат-тиров, блок
- Журнал audit
- Legacy-консоль свёрнута в details

Права по-прежнему только server-side (`is_admin` / owner).

## Admin Hub polish

- История начислений по игроку: ledger + Stars payments + admin actions
- Подозрительные аномалии: крупные выдачи, много free grants без Stars, отрицательные балансы
- Фильтр audit по action prefix (и target если выбран)
- grant_resources пишет в ledger через kumar_tx / progression entry
- UI: кнопка «История», блок anomalies, фильтр журнала

## Notifications (единый inbox)

- `kumar_notify.py` — серверный inbox с дедупом и prefs
- API `GET/POST /api/notifications` (list / read / read_all / clear / prefs)
- Snapshot: `unread_notifications`, `notify_prefs`
- Источники: Kumreddit (лайки, ответы, подписки), админ-действия, daily donate
- UI: кнопка 🔔 на главной, sheet inbox + настройки категорий
- Telegram DM outbox Kumreddit сохранён параллельно
