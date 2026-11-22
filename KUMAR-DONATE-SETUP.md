# Kumar Donate — интеграция Telegram Stars

## Что включено
- Кнопка «Донат» на стартовом экране Mini App.
- Магазин Support (25 XTR), Меценат (100 XTR), VIP Supporter (250 XTR), Legend (500 XTR).
- Создание счёта в личном чате существующего бота через Telegram Stars.
- Проверка `pre_checkout_query` (payload, владелец счёта, валюта и точная сумма).
- Начисление только после `successful_payment`.
- Идемпотентность по `telegram_payment_charge_id`.
- Хранение истории и агрегатов в существующем глобальном хранилище Kumar (Upstash, если он настроен).
- Уведомление Telegram ID разработчика 8647510533.
- Топ донатеров и базовый донорский бейдж для профилей, где используется `renderPlayerName`.

## Настройка Render
1. Развернуть обновлённый архив из этого проекта.
2. Не менять `BOT_TOKEN`, `UPSTASH_URL` и `UPSTASH_TOKEN`.
3. Убедиться, что бот может писать пользователю в личный чат: пользователь должен хотя бы раз открыть чат с ботом и нажать Start.
4. Проверить оплату небольшим пакетом Support. Mini App создаёт invoice, который Telegram отправляет в личный чат с ботом; оплатить его нужно там.

## Важные ограничения текущей версии
- Титул Support действует 7 дней и продлевается от текущего срока, если купить повторно.
- Меценат/VIP/Legend сохраняют максимальный достигнутый донорский уровень.
- Покупки сохраняются в глобальном хранилище бота. Резервные копии хранилища должны быть включены.
- Персональные темы, рамки аватаров и спецэффекты пока представлены как описания товаров; их полноценная визуальная активация во всех экранах требует отдельного прохода по компонентам Kumar OS и профилям.
- `/paysupport` и `/terms` необходимо добавить/проверить перед публичным запуском магазина согласно требованиям Telegram.

## Безопасность
Не добавляйте Bot Token или Upstash credentials в HTML/JavaScript. Не выдавайте привилегии по ответу Mini App: источником истины является обработчик `successful_payment`.


## Финальная сборка Donate
- Исправлена причина ошибки сервера при покупке: модуль API использует `uuid` для уникального invoice payload, импорт добавлен.
- Если пользователь ещё не запускал бота, API теперь возвращает понятную подсказку открыть @KNapasovich_bot и нажать `/start`.
- Кнопки магазина вынесены в отдельную адаптивную сетку, чтобы цена не перекрывала описание.
- Добавлены уровневые цвета интерфейса, рамки и свечение аватара; статус отображается в профиле и в Donate.
- Добавлены команды `/terms` и `/paysupport`; запрос поддержки пересылается администратору.
- Telegram Stars — реальные платежи. Не проверяй покупку на основном боте, пока не готов оплатить реальные Stars.

## Admin finance panel (added 2026-11-22)

Open the Kumar OS Mini App as an account with the existing ADMIN/OWNER role, then open **Ещё → Админ-панель**. The **Kumar Donate — финансы** card shows the sum of confirmed Stars payments recorded by the bot, payment and donor counts, the latest 12 payments, and the top 10 donors. The endpoint `GET /api/admin_donations` checks `B.is_admin()` on the server; regular users cannot access this data.

Important: this is a ledger of successful Kumar Donate payments, not the live Stars wallet balance in Telegram. Check the bot's actual Stars balance and withdrawal options in Telegram's bot revenue/Stars interface. Free/admin-granted perks are not counted as paid donations.
