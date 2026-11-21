# KUMAR OS 2.1 — установка и обновление

## Состав релиза

Положить рядом с основным `bot.py` все файлы из архива, сохраняя имена:

- `bot.py`
- `kumar_os.py`, `kumar_os_core.py`, `kumar_os_plans.py`, `kumar_os_modules.py`
- `kumar_os_roles.py`, `kumar_os_admin.py`, `kumar_os_audit.py`, `kumar_os_analytics.py`
- `kumar_account_ai.py`, `kumar_account_tools.py`
- `kumar_models.py`, `kumar_webapp.py`, `kumar_app.html`
- `requirements.txt`

Архив сохраняет совместимые имена модулей и Mini App. Если в вашем основном репозитории есть более новые изменения в `bot.py`, `kumar_webapp.py` или `kumar_app.html`, не перезаписывайте их вслепую: сначала сравните версии и перенесите соответствующие изменения.

## Render

1. Сделайте резервную копию текущего деплоя/репозитория.
2. Загрузите обновлённые файлы в корень проекта рядом с `bot.py`.
3. Установите зависимости: `pip install -r requirements.txt`.
4. Перезапустите сервис и проверьте Render Logs.
5. Откройте Telegram: `/kumaros`.

Существующие переменные окружения сохраняются. Для личного Telegram-аккаунта должны быть заданы `USER_SESSION_ENCRYPTION_KEY`, а также пользовательские Telegram API ID/API Hash вводятся в приватном мастере подключения. Не публикуйте эти секреты.

## Что изменилось

- `chat_analytics` переведён на FREE. `account_manager` остаётся PRO.
- Chat Analytics работает через уже запущенный личный Telethon-клиент: до 20 диалогов × 300 последних сообщений на диалог. Выводятся агрегаты; текст сообщений не читается и не сохраняется.
- В главном меню KUMAR OS добавлен прямой раздел Chat Analytics и понятные статусы модулей.
- Права админов KUMAR OS хранятся отдельно в `os_role`; явное снятие роли больше не должно восстанавливаться из legacy-списка админов бота.
- Все admin callback-маршруты повторно проверяют permission на сервере. Рассылка повторно проверяет право перед отправкой.
- OWNER с Telegram ID `8647510533` автоматически получает ULTRA.

## Проверка

Запустить локально: `python -m unittest discover -s tests -v` и `python -m compileall -q .`.

Chat Analytics требует подключённый и запущенный личный аккаунт. Ограниченная выборка не является полным экспортом истории Telegram. AutoPilot поддерживает триггеры «новое сообщение» и «ключевое слово», условия always/text_match/keyword/chat и действия notify/draft_reply/ai_process/log_event. Расписание, системные события, AI-условие и безопасный run_command пока не реализованы; модуль честно помечен как частичный.
