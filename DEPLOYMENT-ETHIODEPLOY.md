# Kumar deployment checklist

## Обязательные настройки

1. Запускай один `worker` для одного `BOT_TOKEN`. Не включай дополнительные replicas/workers для того же токена.
2. Задай `DATABASE_URL` для основной PostgreSQL.
3. Если `DATABASE_URL` содержит `-pooler` (Neon/PgBouncer transaction pooling), задай `INSTANCE_LOCK_DATABASE_URL` как прямой адрес той же базы без `-pooler`.
4. Не задавай `ALLOW_UNSAFE_SINGLE_INSTANCE=1` в Production. Он отключает защиту и предназначен только для явно осознанного локального одиночного запуска.
5. Не запускай локальную копию бота с Production `BOT_TOKEN`, пока Production worker работает.
6. Все развёртывания одного `BOT_TOKEN` должны использовать одну и ту же PostgreSQL базу блокировки.

## Что изменено в старте

- Отсутствие общей PostgreSQL блокировки останавливает запуск, вместо молчаливого старта без защиты.
- При rolling deploy новый процесс выдерживает 15 секунд перед запуском Telegram polling.
- Ожидающие Telegram updates не удаляются при старте.
- Procfile запускает Python с `-u`, чтобы логи сразу попадали в панель деплоя.

## Диагностика TelegramConflictError

Если `TelegramConflictError: terminated by other getUpdates request` повторяется:

1. Найди в логах `[instance-lock] INSTANCE_LOCK_ACQUIRED` у текущего релиза.
2. Убедись, что нет второго сервиса с тем же `BOT_TOKEN`.
3. Убедись, что все версии используют одну базу блокировки, а не разные Neon branches/databases.
4. Проверь, что старый deployment полностью остановился, а не продолжает работать как отдельный worker.
5. Не запускай одновременно локальную копию и Production polling.

`TelegramNetworkError: ServerDisconnectedError` может быть временным сетевым разрывом. Сам по себе он не доказывает конфликт экземпляров.


## TURN для надёжных голосовых и видеозвонков

Без TURN WebRTC пытается соединить устройства напрямую через STUN. В мобильных сетях, CGNAT и строгих корпоративных сетях это может не сработать. Для production настрой Coturn или совместимый TURN-сервис и задай переменные окружения:

- `KUMAR_TURN_URLS`: список через запятую, например `turn:turn.example.com:3478?transport=udp,turns:turn.example.com:5349?transport=tcp`.
- `KUMAR_TURN_SECRET`: shared secret Coturn REST API (`use-auth-secret` / `static-auth-secret`). Храни только в секретах deployment, не в Android.
- `KUMAR_TURN_CREDENTIAL_TTL`: срок временных учётных данных в секундах, по умолчанию 3600, допустимый диапазон 300–86400.

Backend выдаёт каждому участнику временный username формата `expiry:uid` и HMAC-SHA1 credential, совместимый с Coturn REST API. Android получает эти данные через аутентифицированный ответ создания/подключения звонка. Не публикуй shared secret в приложении или репозитории.

Старые `KUMAR_TURN_USERNAME` и `KUMAR_TURN_CREDENTIAL` остаются как fallback для миграции, но предпочтительнее временные credentials. Если TURN-переменные не заданы, звонки продолжают использовать только публичные STUN-серверы и не получают гарантии соединения через NAT.
