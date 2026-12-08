"""Регистрация и вход в Jarviss по логину и паролю (без Telegram-приглашений и ручных токенов).

Схема:
  POST /auth/register {username, password}  -> {ok, access_token, refresh_token, expires_in}
  POST /auth/login    {username, password}  -> то же
  POST /auth/refresh  {refresh_token}       -> новая пара токенов (старый refresh отзывается)
  POST /auth/logout   {refresh_token}       -> {ok}

- Пароли: scrypt (стандартная библиотека), в базе только хеш.
- access-токен ``jva_...``: подписан HMAC, живёт 1 час, проверяется без обращения к базе.
- refresh-токен ``jvr_...``: живёт 90 дней, в PostgreSQL лежит только SHA-256, при каждом обновлении заменяется.
- Аккаунт по логину получает ОТРИЦАТЕЛЬНЫЙ id (-account_id), чтобы не пересекаться с положительными
  Telegram ID и не создавать профили в экономике Кумара. Мессенджер Kumar для таких аккаунтов закрыт.
- Старые токены ``jv1_`` из Telegram-приглашений продолжают работать (см. jarviss_auth.py).
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from collections import defaultdict, deque

ACCESS_TTL = 3600
REFRESH_TTL = 90 * 24 * 3600
ACCESS_PREFIX = "jva_"
REFRESH_PREFIX = "jvr_"
USERNAME_RE = re.compile(r"^[a-z0-9_.\-]{3,32}$")

_POOL = None
_KEY = b""
_HITS: dict[str, deque] = defaultdict(deque)
_SEM = asyncio.Semaphore(3)  # scrypt тяжёлый: не даём перебору загрузить процесс бота


# ---------- утилиты ----------
def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def rate_ok(key: str, limit: int, window: int) -> bool:
    """Скользящее окно в памяти. Используется и для защиты бесплатных лимитов ИИ."""
    now = time.monotonic()
    q = _HITS[key]
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        return False
    q.append(now)
    if len(_HITS) > 20000:
        for k in [k for k, v in _HITS.items() if not v][:5000]:
            _HITS.pop(k, None)
    return True


# ---------- пароли ----------
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    n, r, p = 2 ** 14, 8, 1
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${_b64(salt)}${_b64(digest)}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        calc = hashlib.scrypt(password.encode("utf-8"), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(calc, _unb64(digest))
    except Exception:
        return False


_DUMMY_HASH = hash_password("jarviss-timing-dummy")


async def _hash(password: str) -> str:
    async with _SEM:
        return await asyncio.to_thread(hash_password, password)


async def _check(password: str, stored: str) -> bool:
    async with _SEM:
        return await asyncio.to_thread(check_password, password, stored)


def validate(username: str, password: str) -> str | None:
    """Текст ошибки или None."""
    if not USERNAME_RE.match(username):
        return "Логин: 3–32 символа, только латиница, цифры и . _ -"
    if len(password) < 8:
        return "Пароль должен быть не короче 8 символов"
    if len(password) > 128:
        return "Пароль слишком длинный (максимум 128 символов)"
    if password.lower() == username:
        return "Пароль не должен совпадать с логином"
    return None


# ---------- токены ----------
def _sign(payload: str) -> str:
    return _b64(hmac.new(_KEY, payload.encode(), hashlib.sha256).digest())


def make_access(account_id: int) -> str:
    payload = _b64(json.dumps({"sub": int(account_id), "exp": int(time.time()) + ACCESS_TTL}).encode())
    return f"{ACCESS_PREFIX}{payload}.{_sign(payload)}"


def verify_access(token: str) -> int | None:
    """id аккаунта (положительный) или None. Без обращения к базе."""
    try:
        if not _KEY or not token.startswith(ACCESS_PREFIX) or len(token) > 300:
            return None
        payload, sig = token[len(ACCESS_PREFIX):].split(".")
        if not hmac.compare_digest(sig, _sign(payload)):
            return None
        data = json.loads(_unb64(payload))
        return int(data["sub"]) if data["exp"] > time.time() else None
    except Exception:
        return None


async def issue_tokens(account_id: int) -> dict:
    refresh = REFRESH_PREFIX + secrets.token_urlsafe(32)
    async with _POOL.acquire() as conn:
        await conn.execute(
            "INSERT INTO jarviss_sessions (token_hash, account_id, expires_at) "
            "VALUES ($1, $2, now() + make_interval(secs => $3))",
            _digest(refresh), account_id, float(REFRESH_TTL),
        )
        if secrets.randbelow(50) == 0:  # изредка чистим старые сессии
            await conn.execute(
                "DELETE FROM jarviss_sessions WHERE expires_at < now() - interval '7 days' "
                "OR revoked_at < now() - interval '7 days'"
            )
    return {"ok": True, "access_token": make_access(account_id), "refresh_token": refresh, "expires_in": ACCESS_TTL}


# ---------- инициализация ----------
async def init(pool, secret: str) -> None:
    global _POOL, _KEY
    if not secret:
        raise RuntimeError("нужен JARVISS_AUTH_SECRET или BOT_TOKEN для подписи токенов")
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS jarviss_accounts (
                id BIGSERIAL PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                pw_hash TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS jarviss_sessions (
                token_hash TEXT PRIMARY KEY,
                account_id BIGINT NOT NULL REFERENCES jarviss_accounts(id) ON DELETE CASCADE,
                expires_at TIMESTAMPTZ NOT NULL,
                revoked_at TIMESTAMPTZ
            )
        """)
        await conn.execute("CREATE INDEX IF NOT EXISTS jarviss_sessions_account_idx ON jarviss_sessions (account_id)")
    _KEY = hashlib.sha256(b"jarviss-access|" + secret.encode()).digest()
    _POOL = pool


# ---------- логика эндпоинтов (возвращает (http_status, json)) ----------
def _err(status: int, msg: str):
    return status, {"ok": False, "msg": msg}


def _norm(value) -> str:
    return str(value or "").strip().lower()[:64]


async def register_core(ip: str, username, password):
    if _POOL is None:
        return _err(503, "Аккаунты временно недоступны")
    if os.environ.get("JARVISS_OPEN_REGISTRATION", "1").strip() == "0":
        return _err(403, "Регистрация закрыта администратором")
    if not rate_ok(f"reg:{ip}", 5, 3600):
        return _err(429, "Слишком много регистраций с этого адреса. Попробуй позже.")
    username, password = _norm(username), str(password or "")[:200]
    problem = validate(username, password)
    if problem:
        return _err(400, problem)
    pw_hash = await _hash(password)
    async with _POOL.acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO jarviss_accounts (username, pw_hash) VALUES ($1, $2) "
            "ON CONFLICT (username) DO NOTHING RETURNING id",
            username, pw_hash,
        )
    if row is None:
        return _err(409, "Этот логин уже занят")
    return 200, await issue_tokens(int(row["id"]))


async def search_accounts(query: str, limit: int = 20) -> list[dict]:
    """Search public app accounts by their unique login username."""
    if _POOL is None:
        return []
    q = _norm(query).lstrip("@")
    if len(q) < 2:
        return []
    limit = max(1, min(30, int(limit)))
    async with _POOL.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, username FROM jarviss_accounts "
            "WHERE left(username, char_length($1)) = $1 ORDER BY username LIMIT $2",
            q, limit,
        )
    return [{"account_id": int(row["id"]), "username": str(row["username"])} for row in rows]


async def list_account_ids() -> list[int]:
    """Return every registered login/password account id for the shared Kumar CHAT room."""
    if _POOL is None:
        return []
    async with _POOL.acquire() as conn:
        rows = await conn.fetch("SELECT id FROM jarviss_accounts ORDER BY id")
    return [int(row["id"]) for row in rows]


async def account_username(account_id: int) -> str | None:
    """Return a registered app username for its positive database account id."""
    if _POOL is None:
        return None
    try:
        account_id = int(account_id)
    except (TypeError, ValueError):
        return None
    if account_id <= 0:
        return None
    async with _POOL.acquire() as conn:
        value = await conn.fetchval("SELECT username FROM jarviss_accounts WHERE id=$1", account_id)
    return str(value) if value else None


async def account_exists(account_id: int) -> bool:
    """Check that a negative Messenger identity maps to a real app account."""
    return await account_username(account_id) is not None


async def login_core(ip: str, username, password):
    if _POOL is None:
        return _err(503, "Аккаунты временно недоступны")
    username, password = _norm(username), str(password or "")[:200]
    if not rate_ok(f"login:{ip}", 20, 600) or not rate_ok(f"loginu:{username}", 10, 600):
        return _err(429, "Слишком много попыток входа. Подожди несколько минут.")
    async with _POOL.acquire() as conn:
        row = await conn.fetchrow("SELECT id, pw_hash FROM jarviss_accounts WHERE username=$1", username)
    ok = await _check(password, row["pw_hash"] if row else _DUMMY_HASH)  # время ответа не выдаёт, есть ли логин
    if row is None or not ok:
        return _err(401, "Неверный логин или пароль")
    return 200, await issue_tokens(int(row["id"]))


async def refresh_core(ip: str, refresh):
    if _POOL is None:
        return _err(503, "Аккаунты временно недоступны")
    refresh = str(refresh or "")
    if not rate_ok(f"refresh:{ip}", 60, 600):
        return _err(429, "Слишком много запросов")
    if not refresh.startswith(REFRESH_PREFIX) or len(refresh) > 100:
        return _err(401, "Сессия истекла, войди заново")
    async with _POOL.acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE jarviss_sessions SET revoked_at=now() "
            "WHERE token_hash=$1 AND revoked_at IS NULL AND expires_at>now() RETURNING account_id",
            _digest(refresh),
        )
    if row is None:
        return _err(401, "Сессия истекла, войди заново")
    return 200, await issue_tokens(int(row["account_id"]))


async def logout_core(refresh):
    refresh = str(refresh or "")
    if _POOL is not None and refresh.startswith(REFRESH_PREFIX) and len(refresh) <= 100:
        async with _POOL.acquire() as conn:
            await conn.execute(
                "UPDATE jarviss_sessions SET revoked_at=now() WHERE token_hash=$1 AND revoked_at IS NULL",
                _digest(refresh),
            )
    return 200, {"ok": True}


# ---------- aiohttp-обработчики ----------
def _ip(request) -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    return (forwarded.split(",")[0].strip() if forwarded else "") or request.remote or "?"


async def _handle(request, core):
    from aiohttp import web
    if request.content_length is not None and request.content_length > 4000:
        status, payload = _err(413, "Запрос слишком большой")
    else:
        try:
            data = await request.json()
        except Exception:
            data = None
        if not isinstance(data, dict):
            status, payload = _err(400, "Некорректный запрос")
        else:
            status, payload = await core(request, data)
    return web.json_response(payload, status=status, dumps=lambda v: json.dumps(v, ensure_ascii=False))


async def register_handler(request):
    return await _handle(request, lambda r, d: register_core(_ip(r), d.get("username"), d.get("password")))


async def login_handler(request):
    return await _handle(request, lambda r, d: login_core(_ip(r), d.get("username"), d.get("password")))


async def refresh_handler(request):
    return await _handle(request, lambda r, d: refresh_core(_ip(r), d.get("refresh_token")))


async def logout_handler(request):
    return await _handle(request, lambda r, d: logout_core(d.get("refresh_token")))


def register_routes(app) -> None:
    app.router.add_post("/auth/register", register_handler)
    app.router.add_post("/auth/login", login_handler)
    app.router.add_post("/auth/refresh", refresh_handler)
    app.router.add_post("/auth/logout", logout_handler)
