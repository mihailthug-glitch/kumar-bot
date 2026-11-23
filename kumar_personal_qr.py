"""QR-вход личного аккаунта Кумара (для любого игрока).

Как работает:
1. Игрок жмёт «Подключить аккаунт» в KUMAR OS. Бот присылает в личку одноразовую ссылку tg://login.
2. Игрок открывает её на телефоне или в Telegram Desktop и подтверждает вход. SMS-код боту не нужен.
3. Если у аккаунта включён пароль 2FA, мини-апп спросит его. Пароль уходит по защищённому запросу
   к серверу, а не в чат.
4. Сессия шифруется (USER_SESSION_ENCRYPTION_KEY) и сохраняется. Затем запускается менеджер аккаунта.

Модуль не импортирует Telethon на уровне файла: клиент и исключение 2FA передаются извне,
поэтому логику можно проверить тестами на поддельном клиенте.
Серверу нужны KUMAR_TG_API_ID и KUMAR_TG_API_HASH (приложение на my.telegram.org).
"""
from __future__ import annotations

import asyncio
import os
import time

PENDING_TTL = 300          # сек: ссылка живёт пять минут, потом вход отменяется
REFRESH_EVERY = 25         # сек: после этого обновляем токен QR/ссылки


class QrError(ValueError):
    pass


_PENDING: dict[int, dict] = {}


def api_credentials() -> tuple[int, str]:
    raw_id = os.environ.get("KUMAR_TG_API_ID", "").strip()
    api_hash = os.environ.get("KUMAR_TG_API_HASH", "").strip()
    if not raw_id.isdigit() or not api_hash:
        raise QrError("Подключение пока не настроено администратором: нет KUMAR_TG_API_ID и KUMAR_TG_API_HASH.")
    return int(raw_id), api_hash


def has_credentials() -> bool:
    try:
        api_credentials()
        return True
    except QrError:
        return False


async def _default_factory(api_id: int, api_hash: str):
    from telethon import TelegramClient
    from telethon.sessions import StringSession
    return TelegramClient(StringSession(), api_id, api_hash)


def _default_password_error():
    from telethon.errors import SessionPasswordNeededError
    return SessionPasswordNeededError


async def _close(uid: int, logout: bool = False) -> None:
    p = _PENDING.pop(int(uid), None)
    if not p:
        return
    client = p["client"]
    try:
        if logout:
            await client.log_out()
        else:
            await client.disconnect()
    except Exception:
        pass


def _drop_expired(now: float) -> None:
    for uid in [u for u, p in _PENDING.items() if now - p["t"] > PENDING_TTL]:
        _PENDING.pop(uid, None)


async def start(uid: int, *, factory=None, now: float | None = None) -> dict:
    uid = int(uid)
    now = time.time() if now is None else now
    _drop_expired(now)
    await _close(uid)
    api_id, api_hash = api_credentials()
    client = await (factory or _default_factory)(api_id, api_hash)
    await client.connect()
    qr = await client.qr_login()
    _PENDING[uid] = {"client": client, "qr": qr, "api_id": api_id, "api_hash": api_hash,
                     "t": now, "refreshed": now, "password": False}
    return {"state": "waiting", "url": qr.url}


async def poll(uid: int, *, now: float | None = None, pwd_exc=None) -> dict:
    """Проверить подтверждение. Возвращает {'state': waiting|need_password|none|expired}.
    Когда вход завершён, вызывающий код вызывает finish(...)."""
    uid = int(uid)
    now = time.time() if now is None else now
    p = _PENDING.get(uid)
    if not p:
        return {"state": "none"}
    if now - p["t"] > PENDING_TTL:
        await _close(uid)
        return {"state": "expired"}
    if p["password"]:
        return {"state": "need_password"}
    pwd_exc = pwd_exc or _default_password_error()
    try:
        await asyncio.wait_for(p["qr"].wait(), timeout=2)
    except asyncio.TimeoutError:
        if now - p["refreshed"] > REFRESH_EVERY:
            try:
                await p["qr"].recreate()
                p["refreshed"] = now
            except Exception:
                pass
        return {"state": "waiting", "url": p["qr"].url}
    except pwd_exc:
        p["password"] = True
        return {"state": "need_password"}
    return {"state": "confirmed"}


async def password(uid: int, pwd: str, *, now: float | None = None) -> dict:
    uid = int(uid)
    p = _PENDING.get(uid)
    if not p or not p["password"]:
        raise QrError("Пароль сейчас не нужен.")
    now = time.time() if now is None else now
    if now - p["t"] > PENDING_TTL:
        await _close(uid)
        raise QrError("Время входа вышло. Начни подключение заново.")
    if not pwd:
        raise QrError("Введи пароль двухфакторной защиты.")
    try:
        await p["client"].sign_in(password=pwd)
    except Exception:
        raise QrError("Пароль не подошёл. Попробуй ещё раз.")
    return {"state": "confirmed"}


async def finish(uid: int, *, records: dict, seal, own_check_ok_for=None) -> dict:
    """Сохранить зашифрованную сессию, если вход подтверждён и это аккаунт самого игрока."""
    uid = int(uid)
    p = _PENDING.get(uid)
    if not p:
        raise QrError("Подключение не найдено. Начни заново.")
    client = p["client"]
    me = await client.get_me()
    if int(me.id) != uid:
        await _close(uid, logout=True)
        raise QrError("Вход выполнен не в твой Telegram-аккаунт. Подключение отменено.")
    records[str(uid)] = {
        "api_id_enc": seal(str(p["api_id"])),
        "api_hash_enc": seal(p["api_hash"]),
        "session_enc": seal(client.session.save()),
        "enabled": False,
    }
    await _close(uid)
    return {"state": "saved"}


async def cancel(uid: int) -> dict:
    await _close(int(uid), logout=True)
    return {"state": "none"}


def pending(uid: int) -> bool:
    return int(uid) in _PENDING
