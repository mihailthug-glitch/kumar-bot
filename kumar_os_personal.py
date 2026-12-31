"""Personal Kumar inside KUMAR OS: manage the connected personal Telegram account and its dot-commands.

Everything goes through the live AccountAIManager (B.ACCOUNT_AI) that the bot already runs,
so start, stop, connect and delete behave exactly like the old /menu panel.
"""
import re
from kumar_os_local_account import linked, configured
from kumar_os_roles import is_system_owner
import kumar_personal_qr as QR
import kumar_personal_sms as SMS
from kumar_autoresponder import MAX_CHATS as AUTOREPLY_MAX_CHATS
from kumar_autoresponder_outreach import MAX_THREADS as OUTREACH_MAX_THREADS

MAX_COMMANDS = 20
MAX_INSTRUCTION = 1200
NAME_RE = re.compile(r"[a-zа-яё0-9_]{2,20}", re.I)
# Same names as KNOWN_COMMANDS in kumar_account_ai.py: custom commands must not reuse them.
BUILTIN = {"help", "помощь", "пинг", "ping", "майди", "айди", "блок", "анблок", "бинфо", "поиск", "трек",
           "вспомнить", "дел", "пик", "кратко", "контакт", "запомни", "сравни", "статус",
           "прочитай", "статистика", "голос", "перевод", "таблица", "чтоесли", "автокоманда", "кумар", "скачать",
           "набить", "обнять", "поцеловать", "датьпять", "пнуть", "укусить", "пожатьруку", "погладить",
           "прижать", "шлепнуть", "поддержать", "поздравить", "покормить", "напугать", "рассмешить", "реклама",
           "автоответчик", "автоответчикг", "поздр"}
BUILTIN_HINT = [".помощь — список команд", ".голос текст — голосовое сообщение",
                ".автоответчик — вкл/выкл автоответы Кумара в этом чате",
                ".автоответчикг — в комментариях канала: ЛС комментаторам, потом автоответчик",
                ".поиск запрос — поиск в интернете", ".статус — состояние аккаунта",
                ".запомни факт — сохранить факт", ".поздравить @ник — RP-действие"]

def _mgr(B):
    mgr = getattr(B, "ACCOUNT_AI", None)
    if mgr is None:
        raise RuntimeError("Личный режим сейчас недоступен.")
    return mgr

def _record(mgr, uid):
    return mgr._records().get(str(uid)) or {}

DIALOG_KINDS = {"chat": "autoresponder", "dialog": "autoresponder", "comments": "outreach"}


def dialogs(rec):
    """Всё, что личный аккаунт делает сам: чаты с автоответчиком (.автоответчик), диалоги, которые начались
    с приветствия комментатору и перешли на автоответчик, и посты с режимом .автоответчикг.
    Выключенные записи тоже показываются: их можно снова включить или удалить."""
    out = []
    for key, a in (rec.get("autoresponder") or {}).items():
        if isinstance(a, dict):
            out.append({"kind": "dialog" if a.get("outreach") else "chat", "key": str(key),
                        "title": str(a.get("title") or "чат")[:60], "active": bool(a.get("active")),
                        "count": int(a.get("count") or 0), "since": float(a.get("since") or 0)})
    for key, a in (rec.get("outreach") or {}).items():
        if isinstance(a, dict):
            out.append({"kind": "comments", "key": str(key), "title": str(a.get("title") or "комментарии")[:60],
                        "active": bool(a.get("active")), "count": int(a.get("sent") or 0),
                        "replied": int(a.get("replied") or 0), "since": float(a.get("since") or 0)})
    out.sort(key=lambda d: (not d["active"], -d["since"]))
    return out


def scheduled_ads(rec):
    """Рекламные расписания личного аккаунта для панели KUMAR OS."""
    rows = []
    for key, ad in (rec.get("scheduled_ads") or {}).items():
        if not isinstance(ad, dict):
            continue
        interval = max(60, int(ad.get("interval_seconds") or 1200))
        rows.append({
            "key": str(key),
            "title": str(ad.get("chat_title") or f"Чат {key}")[:100],
            "active": bool(ad.get("active")),
            "text": str(ad.get("text") or "")[:180],
            "interval_minutes": max(1, interval // 60),
            "sent_count": int(ad.get("sent_count") or 0),
            "has_media": bool(ad.get("media_message_id")),
            "created_at": float(ad.get("created_at") or 0),
            "next_at": float(ad.get("next_at") or 0),
            "last_error": str(ad.get("last_error") or "")[:180],
        })
    rows.sort(key=lambda row: (not row["active"], -row["created_at"]))
    return rows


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
    autoreply = [{"title": str(a.get("title") or "чат")[:60], "count": int(a.get("count") or 0)}
                 for a in (rec.get("autoresponder") or {}).values()
                 if isinstance(a, dict) and a.get("active") and not a.get("outreach")]
    owner = is_system_owner(uid)
    return {
        "connected": linked(rec),
        "configured": configured(uid),
        "can_qr": QR.can_connect(),
        # Что именно не задано на сервере — видно только владельцу бота.
        "is_owner": owner,
        "qr_missing": QR.missing_credentials() if owner else [],
        "running": uid in mgr.clients and bool(rec.get("enabled")),
        "phone": phone,
        "commands": commands,
        "autoreply": autoreply,
        "dialogs": dialogs(rec),
        "ads": scheduled_ads(rec),
        "web_messenger_enabled": bool(rec.get("web_messenger_enabled")),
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

async def _bot_send(B, uid, text):
    bot = getattr(B, "bot", None)
    if bot is None:
        raise QR.QrError("Бот сейчас недоступен, попробуй позже.")
    await bot.send_message(chat_id=int(uid), text=text)


async def _complete(B, uid):
    """Вход подтверждён: сохранить зашифрованную сессию и запустить личный режим."""
    mgr = _mgr(B)
    phone = SMS.phone_of(uid)
    await QR.finish(uid, records=mgr._records(), seal=mgr._seal)
    if phone:
        mgr._records()[str(uid)]["phone_enc"] = mgr._seal(phone)
    ok, msg = await mgr._start_account(uid)
    await B.save_memory_to_storage(force=True, reason="Подключение личного аккаунта (QR)")
    return {"state": "done" if ok else "error", "msg": msg}


async def qr_start(B, uid):
    mgr = _mgr(B)
    if linked(_record(mgr, uid)):
        raise ValueError("Аккаунт уже подключён.")
    res = await QR.start(uid)
    await _bot_send(B, uid,
        "🔐 Подтверждение входа для Личного Кумара.\n"
        "Открой эту ссылку на телефоне, где открыт твой Telegram, и подтверди вход.\n"
        f"{res['url']}\n\n"
        "Ссылка одноразовая и живёт около пяти минут. Никому её не отправляй. "
        "Если это был не ты, ничего не подтверждай.")
    return {"state": "waiting", "msg": "Ссылка для входа отправлена тебе в личку с ботом."}


async def qr_poll(B, uid):
    res = await QR.poll(uid)
    if res["state"] == "confirmed":
        return await _complete(B, uid)
    return res


async def qr_password(B, uid, password):
    await QR.password(uid, password)
    return await _complete(B, uid)


async def phone_start(B, uid, phone):
    mgr = _mgr(B)
    if linked(_record(mgr, uid)):
        raise ValueError("Аккаунт уже подключён.")
    res = await SMS.start(uid, phone)
    return {"state": res["state"], "msg": res["msg"]}


async def phone_code(B, uid, code):
    res = await SMS.code(uid, code)
    if res["state"] == "confirmed":
        return await _complete(B, uid)
    return res


async def phone_password(B, uid, password):
    await SMS.password(uid, password)
    return await _complete(B, uid)


async def phone_cancel(B, uid):
    await QR.cancel(uid)
    return {"state": "none", "msg": "Подключение отменено."}


async def qr_cancel(B, uid):
    await QR.cancel(uid)
    return {"state": "none", "msg": "Подключение отменено."}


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


def _dialog_entry(mgr, uid, kind, key):
    store = DIALOG_KINDS.get(str(kind or ""))
    if not store:
        raise ValueError("Неизвестный тип записи.")
    rec = mgr._records().get(str(uid)) or {}
    items = rec.get(store)
    entry = items.get(str(key)) if isinstance(items, dict) else None
    wrong_kind = store == "autoresponder" and (kind == "dialog") != bool((entry or {}).get("outreach"))
    if not isinstance(entry, dict) or wrong_kind:
        raise ValueError("Такой записи уже нет. Обнови экран.")
    return items, entry


async def set_dialog(B, uid, kind, key, enabled):
    """Включить или выключить автоответы в чате, диалоге или в комментариях под постом."""
    mgr = _mgr(B)
    items, entry = _dialog_entry(mgr, uid, kind, key)
    enabled = bool(enabled)
    if enabled and not entry.get("active"):
        if kind == "chat" and sum(1 for a in items.values() if isinstance(a, dict) and a.get("active")
                                  and not a.get("outreach")) >= AUTOREPLY_MAX_CHATS:
            raise ValueError(f"Лимит — {AUTOREPLY_MAX_CHATS} чатов с автоответчиком. Сначала выключи один из них.")
        if kind == "comments" and sum(1 for a in items.values() if isinstance(a, dict) and a.get("active")) >= OUTREACH_MAX_THREADS:
            raise ValueError(f"Лимит — {OUTREACH_MAX_THREADS} постов с автоответчиком для комментариев. Сначала выключи один из них.")
    entry["active"] = enabled
    await B.save_memory_to_storage(force=True, reason="Вкл/выкл автоответов из KUMAR OS")
    return f"{'Включено' if enabled else 'Выключено'}: {entry.get('title') or 'запись'}."


async def set_web_messenger(B, uid, enabled):
    """Enable/disable the user's browser access without stopping or deleting Telegram."""
    mgr = _mgr(B)
    rec = _record(mgr, uid)
    if enabled and not linked(rec):
        raise ValueError("Сначала подключи свой Telegram-аккаунт в Личном Kumar.")
    if enabled:
        # Revoking first guarantees old cookies cannot become valid again after re-enable.
        try:
            from kumar_web_messenger import revoke_user_sessions
            await revoke_user_sessions(int(uid))
        except Exception as exc:
            raise ValueError("Не удалось безопасно обновить веб-сессии. Попробуй позже.") from exc
    rec["web_messenger_enabled"] = bool(enabled)
    await B.save_memory_to_storage(force=True, reason="Переключение Kumar Web Messenger")
    if not enabled:
        try:
            from kumar_web_messenger import revoke_user_sessions
            await revoke_user_sessions(int(uid))
        except Exception as exc:
            print(f"[Kumar Web Messenger] session revoke failed uid={int(uid)}: {type(exc).__name__}")
    return "Web Messenger включён." if enabled else "Web Messenger выключен. Браузерные сессии отозваны."


async def set_ad(B, uid, key, enabled):
    """Включить или приостановить одно расписание .реклама из KUMAR OS."""
    mgr = _mgr(B)
    rec = _record(mgr, uid)
    ads = rec.get("scheduled_ads")
    ad = ads.get(str(key)) if isinstance(ads, dict) else None
    if not isinstance(ad, dict):
        raise ValueError("Такой рекламы уже нет. Обнови экран.")
    enabled = bool(enabled)
    ad["active"] = enabled
    await B.save_memory_to_storage(force=True, reason="Вкл/выкл рекламу из KUMAR OS")
    # Если личный аккаунт уже подключён, запускаем цикл, если он ещё не запущен.
    # Иначе расписание начнёт работать автоматически при следующем подключении.
    if enabled and int(uid) in getattr(mgr, "clients", {}):
        mgr._start_ads_loop(int(uid))
    return f"{'Включена' if enabled else 'Приостановлена'} реклама: {ad.get('chat_title') or key}."


async def delete_dialog(B, uid, kind, key):
    """Убрать запись совсем: автоответчик там больше не работает."""
    mgr = _mgr(B)
    items, entry = _dialog_entry(mgr, uid, kind, key)
    title = entry.get("title") or "запись"
    items.pop(str(key), None)
    await B.save_memory_to_storage(force=True, reason="Удаление автоответов из KUMAR OS")
    return f"Удалено: {title}."
