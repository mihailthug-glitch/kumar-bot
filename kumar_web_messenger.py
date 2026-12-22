"""Per-user web access to the Telegram account already connected to Personal Kumar.

The browser never receives an MTProto session or API credentials. Login credentials are
bound to the Telegram ID that sends /login in a private chat, and every request resolves
that ID server-side before using only its own running Telethon client.
"""
from __future__ import annotations

import asyncio
import hashlib
import html
import json
import os
import re
import secrets
import time
from collections import defaultdict
from datetime import datetime, timezone

from aiohttp import WSMsgType, web
from aiogram import Dispatcher, types
from aiogram.filters import Command, CommandObject

POOL = None
COOKIE_NAME = "kumar_web_session"
SESSION_SECONDS = 30 * 24 * 3600
MAX_BODY = 128 * 1024
MAX_TEXT = 4096
MAX_MEDIA_BYTES = 12 * 1024 * 1024
USERNAME_RE = re.compile(r"^[a-z0-9_.-]{3,32}$")
_DIALOG_CACHE: dict[int, tuple[float, list]] = {}
_LISTENERS: dict[int, tuple[object, object]] = {}
_WS_CLIENTS: dict[int, set] = defaultdict(set)
_API_HITS: dict[int, list[float]] = defaultdict(list)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _json(data: dict, status: int = 200) -> web.Response:
    return web.json_response(data, status=status,
                             dumps=lambda value: json.dumps(value, ensure_ascii=False))


async def init(pool) -> None:
    """Create the web-only credential/session tables using the existing PostgreSQL pool."""
    global POOL
    if pool is None:
        raise RuntimeError("Kumar Web Messenger requires PostgreSQL")
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS kumar_web_accounts (
                id BIGSERIAL PRIMARY KEY,
                telegram_id BIGINT NOT NULL UNIQUE,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS kumar_web_sessions (
                token_hash TEXT PRIMARY KEY,
                telegram_id BIGINT NOT NULL REFERENCES kumar_web_accounts(telegram_id) ON DELETE CASCADE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                expires_at TIMESTAMPTZ NOT NULL,
                last_used_at TIMESTAMPTZ,
                revoked_at TIMESTAMPTZ
            )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS kumar_web_sessions_user_active_idx
            ON kumar_web_sessions (telegram_id, expires_at) WHERE revoked_at IS NULL
        """)
    POOL = pool


def register_bot(dp: Dispatcher) -> None:
    """Register /login. The command is private-chat only and deleted before DB work."""
    @dp.message(Command("login"))
    async def set_web_login(message: types.Message, command: CommandObject):
        user = message.from_user
        raw = str(command.args or "")
        if not user or message.chat.type != "private":
            return
        try:
            await message.delete()
        except Exception:
            await message.answer(
                "Не удалось удалить сообщение с паролем, поэтому данные не сохранены. "
                "Попробуй ещё раз в личке с Кумаром."
            )
            return
        if POOL is None:
            await message.answer("Авторизация веб-мессенджера сейчас недоступна. Попробуй позже.")
            return
        parts = raw.strip().split(maxsplit=1)
        if len(parts) != 2:
            await message.answer(
                "Формат: /login логин пароль\n"
                "Используй только в личке с Кумаром. Сообщение с командой удаляется автоматически."
            )
            return
        username, password = parts[0].strip().lower(), parts[1]
        if not USERNAME_RE.fullmatch(username):
            await message.answer("Логин: 3–32 символа, латиница, цифры и . _ -.")
            return
        if not 8 <= len(password) <= 128 or password.lower() == username:
            await message.answer("Пароль должен быть 8–128 символов и не совпадать с логином.")
            return
        try:
            import jarviss_accounts
            if not jarviss_accounts.rate_ok("kumar-web-command:" + str(user.id), 4, 600):
                await message.answer("Слишком часто меняешь данные для сайта. Попробуй позже.")
                return
            password_hash = await asyncio.to_thread(jarviss_accounts.hash_password, password)
            async with POOL.acquire() as conn:
                async with conn.transaction():
                    owner = await conn.fetchval(
                        "SELECT telegram_id FROM kumar_web_accounts WHERE username=$1 AND telegram_id<>$2",
                        username, int(user.id),
                    )
                    if owner is not None:
                        await message.answer("Этот логин уже занят. Выбери другой.")
                        return
                    await conn.execute("""
                        INSERT INTO kumar_web_accounts (telegram_id, username, password_hash)
                        VALUES ($1, $2, $3)
                        ON CONFLICT (telegram_id) DO UPDATE
                        SET username=EXCLUDED.username, password_hash=EXCLUDED.password_hash,
                            updated_at=now()
                    """, int(user.id), username, password_hash)
                    await conn.execute(
                        "UPDATE kumar_web_sessions SET revoked_at=now() "
                        "WHERE telegram_id=$1 AND revoked_at IS NULL", int(user.id)
                    )
            await message.answer(
                "✅ Данные для Kumar Web Messenger сохранены.\n"
                f"Логин: <code>{html.escape(username)}</code>\n"
                "Открой сайт и войди с этим логином и паролем. "
                "Доступ к чатам отдельно включается в KUMAR OS → Личный Kumar → Web Messenger.",
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception as exc:
            print(f"[Kumar Web Messenger] /login failed: {type(exc).__name__}")
            await message.answer("Не удалось сохранить логин. Попробуй ещё раз позже.")


def _account_access_problem(B, telegram_id: int) -> str:
    """Fail closed unless the user's own Personal Kumar client is enabled and connected."""
    mgr = getattr(B, "ACCOUNT_AI", None)
    if mgr is None:
        return "Личный Kumar сейчас недоступен."
    rec = (mgr._records().get(str(int(telegram_id))) or {})
    if not rec.get("web_messenger_enabled"):
        return "Доступ к Web Messenger выключен. Включи его в KUMAR OS → Личный Kumar."
    if not rec.get("enabled") or int(telegram_id) not in getattr(mgr, "clients", {}):
        return "Запусти свой Telegram-аккаунт в KUMAR OS → Личный Kumar, затем обнови страницу."
    client = mgr.clients.get(int(telegram_id))
    try:
        if client is None or not client.is_connected():
            return "Личный Telegram-клиент не подключён. Запусти Личный Kumar и обнови страницу."
    except Exception:
        return "Не удалось проверить подключение Telegram. Запусти Личный Kumar ещё раз."
    return ""


def _same_origin(request: web.Request) -> bool:
    origin = request.headers.get("Origin", "")
    if not origin:
        return False
    try:
        from urllib.parse import urlsplit
        parsed = urlsplit(origin)
        return parsed.scheme == "https" and parsed.netloc.lower() == request.host.lower()
    except Exception:
        return False


async def _session_user(request: web.Request) -> int | None:
    if POOL is None:
        return None
    token = str(request.cookies.get(COOKIE_NAME) or "")
    if len(token) < 40 or len(token) > 160:
        return None
    async with POOL.acquire() as conn:
        uid = await conn.fetchval("""
            UPDATE kumar_web_sessions SET last_used_at=now()
            WHERE token_hash=$1 AND revoked_at IS NULL AND expires_at>now()
            RETURNING telegram_id
        """, _digest(token))
    return int(uid) if uid else None


def _api_rate_ok(uid: int, limit: int = 180, window: float = 60.0) -> bool:
    now = time.monotonic()
    hits = [stamp for stamp in _API_HITS[int(uid)] if now - stamp < window]
    if len(hits) >= limit:
        _API_HITS[int(uid)] = hits
        return False
    hits.append(now)
    _API_HITS[int(uid)] = hits
    if len(_API_HITS) > 10000:
        for key in list(_API_HITS)[:2000]:
            if not _API_HITS[key]:
                _API_HITS.pop(key, None)
    return True


def _client_for(B, uid: int):
    reason = _account_access_problem(B, uid)
    if reason:
        raise PermissionError(reason)
    return B.ACCOUNT_AI.clients[int(uid)]


async def _dialogs_for(uid: int, client, force: bool = False) -> list:
    cached = _DIALOG_CACHE.get(int(uid))
    now = time.monotonic()
    if not force and cached and now - cached[0] < 8:
        return cached[1]
    dialogs = await client.get_dialogs(limit=150)
    result = list(dialogs or [])
    _DIALOG_CACHE[int(uid)] = (now, result)
    return result


def _dialog_entity(dialog):
    return getattr(dialog, "entity", None)


def _dialog_id(dialog) -> int:
    # Telethon Dialog.id is a marked peer ID (negative for groups/channels), so
    # a private user and a group with the same raw Telegram ID cannot collide.
    try:
        value = int(getattr(dialog, "id", 0) or 0)
        if value:
            return value
    except (TypeError, ValueError):
        pass
    entity = _dialog_entity(dialog)
    try:
        from telethon.utils import get_peer_id
        return int(get_peer_id(entity))
    except Exception:
        return int(getattr(entity, "id", 0) or 0)


def _pack_dialog(dialog) -> dict:
    entity = _dialog_entity(dialog)
    message = getattr(dialog, "message", None)
    title = (getattr(dialog, "name", None) or getattr(entity, "title", None)
             or " ".join(filter(None, [getattr(entity, "first_name", None),
                                       getattr(entity, "last_name", None)]))
             or "Чат")
    username = str(getattr(entity, "username", None) or "")
    if getattr(entity, "broadcast", False):
        kind = "channel"
    elif getattr(entity, "megagroup", False) or getattr(entity, "gigagroup", False):
        kind = "group"
    elif getattr(entity, "bot", False):
        kind = "bot"
    else:
        kind = "private" if getattr(entity, "first_name", None) else "group"
    date_value = getattr(message, "date", None)
    try:
        date_ts = date_value.timestamp() if date_value else 0
    except Exception:
        date_ts = 0
    return {
        "id": _dialog_id(dialog),
        "title": str(title)[:120],
        "username": username[:64],
        "kind": kind,
        "unread": int(getattr(dialog, "unread_count", 0) or 0),
        "last_text": str(getattr(message, "raw_text", None) or "")[:400],
        "last_ts": date_ts,
        "has_media": bool(getattr(message, "media", None)) if message else False,
    }


def _pack_message(message) -> dict:
    date_value = getattr(message, "date", None)
    try:
        date_ts = date_value.timestamp() if date_value else 0
    except Exception:
        date_ts = 0
    reply = getattr(message, "reply_to_msg_id", None)
    sender = getattr(message, "sender", None)
    sender_name = (" ".join(filter(None, [getattr(sender, "first_name", None),
                                          getattr(sender, "last_name", None)]))
                   or getattr(sender, "title", None) or "")
    return {
        "id": int(getattr(message, "id", 0) or 0),
        "text": str(getattr(message, "raw_text", None) or "")[:MAX_TEXT],
        "out": bool(getattr(message, "out", False)),
        "date": date_ts,
        "reply_to": int(reply) if reply else None,
        "sender": str(sender_name)[:100],
        "has_media": bool(getattr(message, "media", None)),
        "media_type": type(getattr(message, "media", None)).__name__ if getattr(message, "media", None) else "",
        "is_photo": bool(getattr(message, "photo", None)),
        "is_voice": bool(getattr(message, "voice", False)),
    }


async def _ensure_listener(uid: int, client) -> None:
    current = _LISTENERS.get(int(uid))
    if current and current[0] is client:
        return
    if current:
        try:
            current[0].remove_event_handler(current[1])
        except Exception:
            pass
    from telethon import events

    async def on_message(event):
        try:
            await _publish(int(uid), {
                "t": "message",
                "chat_id": int(getattr(event, "chat_id", 0) or 0),
                "message_id": int(getattr(getattr(event, "message", None), "id", 0) or 0),
                "out": bool(getattr(getattr(event, "message", None), "out", False)),
            })
        except Exception:
            pass

    client.add_event_handler(on_message, events.NewMessage())
    _LISTENERS[int(uid)] = (client, on_message)


async def _publish(uid: int, payload: dict) -> None:
    stale = []
    for ws in tuple(_WS_CLIENTS.get(int(uid), ())):
        try:
            await ws.send_json(payload)
        except Exception:
            stale.append(ws)
    for ws in stale:
        _WS_CLIENTS[int(uid)].discard(ws)
    if not _WS_CLIENTS.get(int(uid)):
        _WS_CLIENTS.pop(int(uid), None)


async def revoke_user_sessions(uid: int) -> None:
    """Revoke browser sessions and close every active web socket when access is disabled."""
    db_error = None
    if POOL is None:
        db_error = RuntimeError("Kumar Web Messenger database is not initialized")
    else:
        try:
            async with POOL.acquire() as conn:
                await conn.execute(
                    "UPDATE kumar_web_sessions SET revoked_at=now() "
                    "WHERE telegram_id=$1 AND revoked_at IS NULL", int(uid)
                )
        except Exception as exc:
            db_error = exc
    # Close live sockets even if PostgreSQL is temporarily unavailable. The Personal
    # Kumar flag is checked on every new request, and re-enabling requires a DB revoke.
    sockets = tuple(_WS_CLIENTS.get(int(uid), ()))
    for ws in sockets:
        try:
            await ws.close(code=4001, message=b"Web Messenger disabled")
        except Exception:
            pass
    _WS_CLIENTS.pop(int(uid), None)
    _DIALOG_CACHE.pop(int(uid), None)
    if db_error is not None:
        raise db_error


def register(app: web.Application, B) -> None:
    app._client_max_size = max(int(getattr(app, "_client_max_size", 1024 * 1024)), MAX_MEDIA_BYTES + 128 * 1024)
    async def site(request):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kumar_messenger_web.html")
        try:
            with open(path, "rb") as file:
                body = file.read()
        except OSError:
            return web.Response(status=500, text="Kumar Web Messenger UI is missing")
        return web.Response(body=body, content_type="text/html", charset="utf-8",
                            headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    async def login(request):
        if not _same_origin(request):
            return _json({"ok": False, "msg": "Недопустимый источник запроса."}, 403)
        if POOL is None:
            return _json({"ok": False, "msg": "Авторизация временно недоступна."}, 503)
        try:
            if request.content_length and request.content_length > 8192:
                return _json({"ok": False, "msg": "Слишком большой запрос."}, 413)
            data = await request.json()
            if not isinstance(data, dict):
                return _json({"ok": False, "msg": "Некорректный запрос."}, 400)
        except Exception:
            return _json({"ok": False, "msg": "Некорректный запрос."}, 400)
        username = str(data.get("username") or "").strip().lower()[:32]
        password = str(data.get("password") or "")
        if not USERNAME_RE.fullmatch(username) or not password or len(password) > 128:
            return _json({"ok": False, "msg": "Проверь логин и пароль."}, 400)
        try:
            import jarviss_accounts
            ip = request.headers.get("X-Forwarded-For", "").split(",")[0].strip() or request.remote or "unknown"
            if (not jarviss_accounts.rate_ok("kumar-web-login-ip:" + ip, 60, 600)
                    or not jarviss_accounts.rate_ok("kumar-web-login-user:" + username, 12, 600)):
                return _json({"ok": False, "msg": "Слишком много попыток. Подожди несколько минут."}, 429)
            async with POOL.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT telegram_id, password_hash FROM kumar_web_accounts WHERE username=$1",
                    username,
                )
            stored_hash = str(row["password_hash"]) if row else jarviss_accounts._DUMMY_HASH
            valid_password = await asyncio.to_thread(
                jarviss_accounts.check_password, password, stored_hash
            )
            if row is None or not valid_password:
                return _json({"ok": False, "msg": "Неверный логин или пароль."}, 401)
            uid = int(row["telegram_id"])
            reason = _account_access_problem(B, uid)
            if reason:
                return _json({"ok": False, "msg": reason}, 403)
            raw = secrets.token_urlsafe(48)
            async with POOL.acquire() as conn:
                await conn.execute(
                    "INSERT INTO kumar_web_sessions (token_hash, telegram_id, expires_at) "
                    "VALUES ($1, $2, now() + make_interval(secs => $3))",
                    _digest(raw), uid, float(SESSION_SECONDS),
                )
            response = _json({"ok": True, "user": {"username": username}})
            response.set_cookie(
                COOKIE_NAME, raw, max_age=SESSION_SECONDS, path="/messenger",
                secure=True, httponly=True, samesite="Strict",
            )
            return response
        except Exception as exc:
            print(f"[Kumar Web Messenger] login failed: {type(exc).__name__}")
            return _json({"ok": False, "msg": "Ошибка входа. Попробуй ещё раз."}, 500)

    async def logout(request):
        if not _same_origin(request):
            return _json({"ok": False, "msg": "Недопустимый источник запроса."}, 403)
        token = str(request.cookies.get(COOKIE_NAME) or "")
        if POOL is not None and token:
            async with POOL.acquire() as conn:
                await conn.execute(
                    "UPDATE kumar_web_sessions SET revoked_at=now() "
                    "WHERE token_hash=$1 AND revoked_at IS NULL", _digest(token)
                )
        response = _json({"ok": True})
        response.del_cookie(COOKIE_NAME, path="/messenger")
        return response

    async def me(request):
        uid = await _session_user(request)
        if uid is None:
            return _json({"ok": False, "msg": "Войди в аккаунт."}, 401)
        reason = _account_access_problem(B, uid)
        if reason:
            return _json({"ok": False, "msg": reason}, 403)
        async with POOL.acquire() as conn:
            username = await conn.fetchval(
                "SELECT username FROM kumar_web_accounts WHERE telegram_id=$1", uid
            )
        client = _client_for(B, uid)
        await _ensure_listener(uid, client)
        try:
            account = await client.get_me()
        except Exception:
            account = None
        return _json({"ok": True, "user": {
            "username": str(username or ""),
            "name": " ".join(filter(None, [getattr(account, "first_name", None),
                                             getattr(account, "last_name", None)])) or str(username or "Telegram"),
            "telegram_username": str(getattr(account, "username", None) or ""),
        }})

    async def chats(request):
        uid = await _session_user(request)
        if uid is None:
            return _json({"ok": False, "msg": "Войди в аккаунт."}, 401)
        if not _api_rate_ok(uid):
            return _json({"ok": False, "msg": "Слишком много запросов."}, 429)
        reason = _account_access_problem(B, uid)
        if reason:
            return _json({"ok": False, "msg": reason}, 403)
        client = _client_for(B, uid)
        await _ensure_listener(uid, client)
        try:
            dialogs = await _dialogs_for(uid, client, force=request.query.get("refresh") == "1")
            return _json({"ok": True, "chats": [_pack_dialog(item) for item in dialogs]})
        except Exception as exc:
            print(f"[Kumar Web Messenger] chats uid={uid}: {type(exc).__name__}")
            return _json({"ok": False, "msg": "Не удалось загрузить список чатов Telegram."}, 502)

    async def messages(request):
        uid = await _session_user(request)
        if uid is None:
            return _json({"ok": False, "msg": "Войди в аккаунт."}, 401)
        if not _api_rate_ok(uid):
            return _json({"ok": False, "msg": "Слишком много запросов."}, 429)
        reason = _account_access_problem(B, uid)
        if reason:
            return _json({"ok": False, "msg": reason}, 403)
        try:
            chat_id = int(request.query.get("chat_id") or 0)
        except (TypeError, ValueError):
            return _json({"ok": False, "msg": "Некорректный чат."}, 400)
        if not chat_id:
            return _json({"ok": False, "msg": "Выбери чат."}, 400)
        client = _client_for(B, uid)
        try:
            dialogs = await _dialogs_for(uid, client)
            dialog = next((item for item in dialogs if _dialog_id(item) == chat_id), None)
            if dialog is None:
                return _json({"ok": False, "msg": "Этот чат не принадлежит подключённому аккаунту."}, 404)
            entity = _dialog_entity(dialog)
            try:
                await client.send_read_acknowledge(entity)
            except Exception:
                pass
            history = await client.get_messages(entity, limit=60)
            packed = [_pack_message(item) for item in reversed(list(history or []))]
            return _json({"ok": True, "messages": packed, "chat": _pack_dialog(dialog)})
        except Exception as exc:
            print(f"[Kumar Web Messenger] history uid={uid}: {type(exc).__name__}")
            return _json({"ok": False, "msg": "Не удалось загрузить переписку."}, 502)

    async def send(request):
        if not _same_origin(request):
            return _json({"ok": False, "msg": "Недопустимый источник запроса."}, 403)
        uid = await _session_user(request)
        if uid is None:
            return _json({"ok": False, "msg": "Войди в аккаунт."}, 401)
        if not _api_rate_ok(uid, limit=45):
            return _json({"ok": False, "msg": "Слишком много сообщений. Подожди минуту."}, 429)
        reason = _account_access_problem(B, uid)
        if reason:
            return _json({"ok": False, "msg": reason}, 403)
        try:
            data = await request.json()
            chat_id = int(data.get("chat_id") or 0)
            text = str(data.get("text") or "").strip()
            reply_to = int(data.get("reply_to") or 0)
        except Exception:
            return _json({"ok": False, "msg": "Некорректный запрос."}, 400)
        if not chat_id or not text or len(text) > MAX_TEXT:
            return _json({"ok": False, "msg": "Сообщение пустое или превышает 4096 символов."}, 400)
        client = _client_for(B, uid)
        try:
            dialogs = await _dialogs_for(uid, client)
            dialog = next((item for item in dialogs if _dialog_id(item) == chat_id), None)
            if dialog is None:
                return _json({"ok": False, "msg": "Чат не найден в твоём Telegram-аккаунте."}, 404)
            sent = await client.send_message(
                _dialog_entity(dialog), text, reply_to=reply_to or None,
                link_preview=False, parse_mode=None,
            )
            _DIALOG_CACHE.pop(uid, None)
            await _publish(uid, {"t": "message", "chat_id": chat_id,
                                 "message_id": int(getattr(sent, "id", 0) or 0)})
            return _json({"ok": True, "message": _pack_message(sent)})
        except Exception as exc:
            print(f"[Kumar Web Messenger] send uid={uid}: {type(exc).__name__}")
            return _json({"ok": False, "msg": "Telegram не принял сообщение. Проверь чат и попробуй снова."}, 502)

    async def edit_message(request):
        if not _same_origin(request):
            return _json({"ok": False, "msg": "Недопустимый источник запроса."}, 403)
        uid = await _session_user(request)
        if uid is None:
            return _json({"ok": False, "msg": "Войди в аккаунт."}, 401)
        if not _api_rate_ok(uid, limit=30):
            return _json({"ok": False, "msg": "Слишком много запросов."}, 429)
        reason = _account_access_problem(B, uid)
        if reason:
            return _json({"ok": False, "msg": reason}, 403)
        try:
            data = await request.json()
            chat_id, message_id = int(data.get("chat_id") or 0), int(data.get("message_id") or 0)
            text = str(data.get("text") or "").strip()
        except Exception:
            return _json({"ok": False, "msg": "Некорректный запрос."}, 400)
        if not chat_id or not message_id or not text or len(text) > MAX_TEXT:
            return _json({"ok": False, "msg": "Проверь текст сообщения."}, 400)
        client = _client_for(B, uid)
        try:
            dialogs = await _dialogs_for(uid, client)
            dialog = next((item for item in dialogs if _dialog_id(item) == chat_id), None)
            if dialog is None:
                return _json({"ok": False, "msg": "Чат не найден."}, 404)
            existing = await client.get_messages(_dialog_entity(dialog), ids=message_id)
            if not existing or not getattr(existing, "out", False):
                return _json({"ok": False, "msg": "Можно редактировать только свои сообщения."}, 403)
            edited = await client.edit_message(_dialog_entity(dialog), message_id, text, parse_mode=None)
            _DIALOG_CACHE.pop(uid, None)
            await _publish(uid, {"t": "message", "chat_id": chat_id, "message_id": message_id})
            return _json({"ok": True, "message": _pack_message(edited)})
        except Exception as exc:
            print(f"[Kumar Web Messenger] edit uid={uid}: {type(exc).__name__}")
            return _json({"ok": False, "msg": "Не удалось изменить сообщение."}, 502)

    async def media(request):
        uid = await _session_user(request)
        if uid is None:
            return web.Response(status=401, text="Login required")
        if not _api_rate_ok(uid, limit=90):
            return web.Response(status=429, text="Too many requests")
        reason = _account_access_problem(B, uid)
        if reason:
            return web.Response(status=403, text=reason)
        try:
            chat_id = int(request.query.get("chat_id") or 0)
            message_id = int(request.query.get("message_id") or 0)
        except (TypeError, ValueError):
            return web.Response(status=400, text="Invalid media reference")
        if not chat_id or not message_id:
            return web.Response(status=400, text="Invalid media reference")
        client = _client_for(B, uid)
        try:
            dialogs = await _dialogs_for(uid, client)
            dialog = next((item for item in dialogs if _dialog_id(item) == chat_id), None)
            if dialog is None:
                return web.Response(status=404, text="Chat not found")
            message = await client.get_messages(_dialog_entity(dialog), ids=message_id)
            if not message or not getattr(message, "media", None):
                return web.Response(status=404, text="Media not found")
            media_bytes = await client.download_media(message, file=bytes)
            if not media_bytes or len(media_bytes) > MAX_MEDIA_BYTES:
                return web.Response(status=413, text="Media is unavailable or too large")
            mime = "image/jpeg" if getattr(message, "photo", None) else ""
            document = getattr(message, "document", None)
            if document:
                for attr in (getattr(document, "attributes", None) or []):
                    if getattr(attr, "voice", False):
                        mime = "audio/ogg"
                        break
                mime = mime or str(getattr(document, "mime_type", "") or "")
            if not mime:
                mime = "application/octet-stream"
            filename = "voice.ogg" if mime.startswith("audio/") else ("photo.jpg" if mime.startswith("image/") else "telegram-media")
            return web.Response(body=media_bytes, content_type=mime,
                                headers={"Content-Disposition": f'inline; filename="{filename}"',
                                         "Cache-Control": "private, no-store",
                                         "X-Content-Type-Options": "nosniff"})
        except Exception as exc:
            print(f"[Kumar Web Messenger] media uid={uid}: {type(exc).__name__}")
            return web.Response(status=502, text="Could not load Telegram media")

    async def upload_media(request):
        if not _same_origin(request):
            return _json({"ok": False, "msg": "Недопустимый источник запроса."}, 403)
        uid = await _session_user(request)
        if uid is None:
            return _json({"ok": False, "msg": "Войди в аккаунт."}, 401)
        if not _api_rate_ok(uid, limit=12):
            return _json({"ok": False, "msg": "Слишком много вложений. Подожди немного."}, 429)
        reason = _account_access_problem(B, uid)
        if reason:
            return _json({"ok": False, "msg": reason}, 403)
        if request.content_length and request.content_length > MAX_MEDIA_BYTES + 128 * 1024:
            return _json({"ok": False, "msg": "Файл больше 12 МБ."}, 413)
        try:
            reader = await request.multipart()
            fields = {}
            payload = None
            filename = "upload"
            mime = ""
            while field := await reader.next():
                if field.name == "file":
                    filename = str(field.filename or "upload")[:120]
                    mime = str(field.headers.get("Content-Type") or "")[:100]
                    payload = await field.read(decode=False)
                    if len(payload) > MAX_MEDIA_BYTES:
                        return _json({"ok": False, "msg": "Файл больше 12 МБ."}, 413)
                elif field.name in ("chat_id", "reply_to"):
                    fields[field.name] = (await field.text())[:30]
            chat_id = int(fields.get("chat_id") or 0)
            reply_to = int(fields.get("reply_to") or 0)
            if not payload or not chat_id:
                return _json({"ok": False, "msg": "Выбери чат и файл."}, 400)
            is_voice = mime.startswith("audio/") or filename.lower().endswith((".ogg", ".opus", ".webm", ".m4a"))
            if not is_voice and not mime.startswith("image/"):
                return _json({"ok": False, "msg": "Можно отправлять только фотографии и голосовые."}, 415)
            if mime.startswith("image/") and not mime.startswith(("image/jpeg", "image/png", "image/webp", "image/gif")):
                return _json({"ok": False, "msg": "Поддерживаются JPG, PNG, WEBP и GIF."}, 415)
            client = _client_for(B, uid)
            dialogs = await _dialogs_for(uid, client)
            dialog = next((item for item in dialogs if _dialog_id(item) == chat_id), None)
            if dialog is None:
                return _json({"ok": False, "msg": "Чат не найден в твоём Telegram-аккаунте."}, 404)
            safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", filename)[:80] or ("voice.ogg" if is_voice else "photo.jpg")
            sent = await client.send_file(
                _dialog_entity(dialog), payload, file_name=safe_name,
                voice_note=is_voice, reply_to=reply_to or None,
                force_document=False,
            )
            if isinstance(sent, list):
                sent = sent[0] if sent else None
            _DIALOG_CACHE.pop(uid, None)
            await _publish(uid, {"t": "message", "chat_id": chat_id,
                                 "message_id": int(getattr(sent, "id", 0) or 0),
                                 "out": True})
            return _json({"ok": True, "message": _pack_message(sent) if sent else {}})
        except Exception as exc:
            print(f"[Kumar Web Messenger] media upload uid={uid}: {type(exc).__name__}")
            return _json({"ok": False, "msg": "Не удалось отправить вложение в Telegram."}, 502)

    async def websocket(request):
        if not _same_origin(request):
            return web.Response(status=403, text="Invalid origin")
        uid = await _session_user(request)
        if uid is None:
            return web.Response(status=401, text="Login required")
        reason = _account_access_problem(B, uid)
        if reason:
            return web.Response(status=403, text=reason)
        ws = web.WebSocketResponse(heartbeat=25, max_msg_size=4096)
        await ws.prepare(request)
        _WS_CLIENTS[int(uid)].add(ws)
        await ws.send_json({"t": "ready"})
        try:
            async for message in ws:
                if message.type == WSMsgType.ERROR:
                    break
        finally:
            _WS_CLIENTS[int(uid)].discard(ws)
            if not _WS_CLIENTS[int(uid)]:
                _WS_CLIENTS.pop(int(uid), None)
        return ws

    app.router.add_get("/messenger", site)
    app.router.add_get("/messenger/", site)
    app.router.add_post("/messenger/api/login", login)
    app.router.add_post("/messenger/api/logout", logout)
    app.router.add_get("/messenger/api/me", me)
    app.router.add_get("/messenger/api/chats", chats)
    app.router.add_get("/messenger/api/messages", messages)
    app.router.add_post("/messenger/api/send", send)
    app.router.add_post("/messenger/api/edit", edit_message)
    app.router.add_get("/messenger/api/media", media)
    app.router.add_post("/messenger/api/upload", upload_media)
    app.router.add_get("/messenger/ws", websocket)
