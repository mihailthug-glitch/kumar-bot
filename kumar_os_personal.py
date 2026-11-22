"""Personal Kumar inside KUMAR OS: manage the connected personal Telegram account and its dot-commands.

Everything goes through the live AccountAIManager (B.ACCOUNT_AI) that the bot already runs,
so start, stop, connect and delete behave exactly like the old /menu panel.
"""
import re
from kumar_os_local_account import linked, configured

MAX_COMMANDS = 20
MAX_INSTRUCTION = 1200
NAME_RE = re.compile(r"[a-zа-яё0-9_]{2,20}", re.I)
# Same names as KNOWN_COMMANDS in kumar_account_ai.py: custom commands must not reuse them.
BUILTIN = {"help", "помощь", "пинг", "ping", "майди", "айди", "блок", "анблок", "бинфо", "поиск", "трек",
           "вспомнить", "дел", "пик", "кратко", "контакт", "запомни", "сравни", "статус",
           "прочитай", "статистика", "голос", "перевод", "таблица", "чтоесли", "автокоманда", "кумар", "скачать",
           "набить", "обнять", "поцеловать", "датьпять", "пнуть", "укусить", "пожатьруку", "погладить",
           "прижать", "шлепнуть", "поддержать", "поздравить", "покормить", "напугать", "рассмешить"}
BUILTIN_HINT = [".помощь — список команд", ".голос текст — голосовое сообщение",
                ".поиск запрос — поиск в интернете", ".статус — состояние аккаунта",
                ".запомни факт — сохранить факт", ".поздравить @ник — RP-действие"]

def _mgr(B):
    mgr = getattr(B, "ACCOUNT_AI", None)
    if mgr is None:
        raise RuntimeError("Личный режим сейчас недоступен.")
    return mgr

def _record(mgr, uid):
    return mgr._records().get(str(uid)) or {}

def status(B, uid):
    mgr = _mgr(B)
    rec = _record(mgr, uid)
    phone = "скрыт"
    if rec.get("phone_enc"):
        try:
            phone = mgr._mask_phone(mgr._open(rec["phone_enc"]))
        except Exception:
            phone = "скрыт"
    off = set(rec.get("custom_off") or [])
    commands = [{"name": k, "instruction": str(v)[:300], "enabled": k not in off}
                for k, v in (rec.get("custom_commands") or {}).items()]
    return {
        "connected": linked(rec),
        "configured": configured(uid),
        "running": uid in mgr.clients and bool(rec.get("enabled")),
        "phone": phone,
        "commands": commands,
        "limit": MAX_COMMANDS,
        "builtin": BUILTIN_HINT,
    }

async def start(B, uid):
    return await _mgr(B)._start_account(uid)

async def stop(B, uid):
    await _mgr(B)._stop_account(uid)
    return True, "Личный режим остановлен."

async def connect(B, uid):
    mgr = _mgr(B)
    if not configured(uid):
        raise ValueError("Подключение доступно на собственном сервере с локальной сессией.")
    if linked(_record(mgr, uid)):
        raise ValueError("Аккаунт уже подключён.")
    mgr._records()[str(uid)] = {"local_session": True, "enabled": False}
    ok, detail = await mgr._start_account(uid)
    if not ok:
        mgr._records().pop(str(uid), None)
        await B.save_memory_to_storage(reason="os_connect_failed")
    return ok, detail

async def reconnect(B, uid):
    if not B.kumar_os_module_enabled(uid, "account_manager"):
        raise PermissionError("Для переподключения нужен Account Manager (PRO).")
    await stop(B, uid)
    return await start(B, uid)

async def delete(B, uid):
    mgr = _mgr(B)
    await mgr._delete_account(uid)
    return True, "Подключение и сохранённая сессия удалены."

async def create_command(B, uid, name, instruction):
    mgr = _mgr(B)
    name = str(name or "").strip().lower().lstrip(".")
    instruction = str(instruction or "").strip()
    if not NAME_RE.fullmatch(name):
        raise ValueError("Имя команды: 2–20 букв, цифр или _.")
    if name in BUILTIN or name in {"автокоманда", "кумар"}:
        raise ValueError("Это имя занято встроенной командой. Выбери другое.")
    if not instruction:
        raise ValueError("Опиши, что делает команда.")
    rec = mgr._records().setdefault(str(uid), {})
    custom = rec.setdefault("custom_commands", {})
    if name not in custom and len(custom) >= MAX_COMMANDS:
        raise ValueError(f"Лимит — {MAX_COMMANDS} команд.")
    custom[name] = instruction[:MAX_INSTRUCTION]
    await B.save_memory_to_storage(force=True, reason="Личные команды из KUMAR OS")
    return f"Команда .{name} сохранена. Запуск в Telegram: .{name} запрос"

async def delete_command(B, uid, name):
    mgr = _mgr(B)
    name = str(name or "").strip().lower().lstrip(".")
    rec = mgr._records().get(str(uid)) or {}
    custom = rec.get("custom_commands") or {}
    if custom.pop(name, None) is None:
        raise ValueError("Такой команды нет.")
    rec["custom_off"] = [x for x in (rec.get("custom_off") or []) if x != name]
    await B.save_memory_to_storage(force=True, reason="Удаление личной команды из KUMAR OS")
    return f"Команда .{name} удалена."

async def toggle_command(B, uid, name, enabled):
    mgr = _mgr(B)
    name = str(name or "").strip().lower().lstrip(".")
    rec = mgr._records().get(str(uid)) or {}
    if name not in (rec.get("custom_commands") or {}):
        raise ValueError("Такой команды нет.")
    off = [x for x in (rec.get("custom_off") or []) if x != name]
    if not enabled:
        off.append(name)
    rec["custom_off"] = off
    await B.save_memory_to_storage(force=True, reason="Вкл/выкл личной команды")
    return f"Команда .{name} {'включена' if enabled else 'выключена'}."
