# KUMAR OS 1.0 — установка

## Файлы

Новые (положить рядом с `bot.py`):
- `kumar_os_plans.py`
- `kumar_os_core.py`
- `kumar_os_modules.py`
- `kumar_os.py`

Изменённые:
- `bot.py` — импорт/инициализация, кнопка меню, миграция `os_*`, handler `menu:kumar_os`
- `kumar_models.py` — поля OS в EconomyRecord
- `requirements.txt` — комментарии по optional deps (новых обязательных нет)

## Render

1. Задеплой все файлы в ту же service root, где лежит `bot.py`.
2. Build: `pip install -r requirements.txt`
3. Start: как раньше (`python bot.py` или твой Procfile).
4. Новых env-переменных **нет**. Используются существующие:
   - `BOT_TOKEN`
   - `GEMINI_API_KEY` / `OPENAI_API_KEY` / `GROQ_API_KEY` — ИИ
   - `USER_SESSION_ENCRYPTION_KEY` — Account AI (Fernet)
   - `ELEVENLABS_*` — голос (опционально)
   - Upstash / `MEMORY_FILE` — как было

5. После рестарта открой `/menu` → **KUMAR OS** или `/kumaros`.

## Миграция данных

Поля `os_plan`, `os_modules`, … добавляются через `setdefault` в `get_user_economy`.
Старые пользователи получают FREE автоматически. Баланс и ledger не трогаются.

## Админ

```
/osadmin status <user_id>
/osadmin pro <user_id>
/osadmin ultra <user_id>
/osadmin free <user_id>
/osadmin log <user_id>
/grantultra <user_id>   # alias
```
Можно ответом на сообщение пользователя вместо id.

## KUMAR OS 2.0

Новые файлы:
- kumar_os_roles.py — OWNER/ADMIN/USER, permissions
- kumar_os_audit.py — журнал админ-действий
- kumar_os_admin.py — Admin Control Center backend

OWNER (8647510533) всегда ULTRA + ADMIN CONTROL CENTER.
