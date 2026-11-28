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
