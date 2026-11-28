"""Глобальная защита от двух экземпляров Telegram polling с одним BOT_TOKEN.

Механизм: PostgreSQL session-level advisory lock (pg_try_advisory_lock) на ОТДЕЛЬНОМ соединении
asyncpg, не из пула. Блокировка живёт, пока открыто это соединение; при обрыве соединения или
завершении процесса PostgreSQL освобождает её сам.

- Ключ блокировки — производный от BOT_TOKEN (sha256 с пространством имён, затем знаковый int64).
  Сам токен нигде не сохраняется и не логируется.
- Разные BOT_TOKEN дают разные ключи и независимые блокировки.
- Соединение с блокировкой проверяется heartbeat-запросом. Если оно потеряно (termination listener
  или heartbeat), вызывается on_lost: вызывающий код обязан немедленно остановить polling.
  Переполучения блокировки внутри того же процесса нет: процесс завершается и поднимается заново.
- Транзакционную блокировку (pg_advisory_xact_lock) не используем: она держалась бы до конца транзакции.
"""
from __future__ import annotations

import asyncio
import os
import hashlib
import struct

import kumar_write_fence as WF

NAMESPACE = b"kumar-bot-polling-lock-v1"
HEARTBEAT_SECONDS = 10.0
HEARTBEAT_TIMEOUT = 5.0
# Эвристика, НЕ гарантия: getUpdates у Telegram длится до таймаута long polling (aiogram по умолчанию ~10 с).
# Пока открыт старый getUpdates, Telegram отвечает новому 409 Conflict и aiogram повторяет попытку.
TAKEOVER_GRACE_SECONDS = 15.0


def _log(event: str, detail: str = "") -> None:
    # Логируем только события и отсутствие секретов: ни токен, ни ключ сюда не попадают.
    print(f"[instance-lock] {event}{(' ' + detail) if detail else ''}", flush=True)


def lock_key_for_token(token: str) -> int:
    """Знаковый int64 для pg_try_advisory_lock(bigint), производный от токена."""
    if not token:
        raise ValueError("BOT_TOKEN пуст: нечего блокировать")
    digest = hashlib.sha256(NAMESPACE + b":" + token.encode("utf-8")).digest()
    return struct.unpack(">q", digest[:8])[0]


class LockConfigError(RuntimeError):
    pass


def resolve_lock_dsn(env) -> str | None:
    """Адрес для блокировки. None возвращается только при явном ALLOW_UNSAFE_SINGLE_INSTANCE=1.
    Без адреса по умолчанию запуск запрещён. Пулер (PgBouncer transaction mode, адрес Neon с "-pooler") session lock не удерживает,
    поэтому без явного INSTANCE_LOCK_DATABASE_URL запуск отказывается: лучше остановиться, чем
    работать с иллюзией защиты."""
    explicit = (env.get("INSTANCE_LOCK_DATABASE_URL") or "").strip()
    dsn = (env.get("DATABASE_URL") or "").strip()
    if explicit:
        if dsn and not same_database(explicit, dsn):
            raise LockConfigError("INSTANCE_LOCK_DATABASE_URL указывает на другую базу, чем DATABASE_URL. "
                                  "Эпоха и записи должны быть в одной базе.")
        return explicit
    if not dsn:
        if str(env.get("ALLOW_UNSAFE_SINGLE_INSTANCE", "")).strip() == "1":
            return None
        raise LockConfigError(
            "Не задан DATABASE_URL или INSTANCE_LOCK_DATABASE_URL. "
            "Для Telegram polling нужна общая PostgreSQL advisory lock; "
            "либо явно задай ALLOW_UNSAFE_SINGLE_INSTANCE=1 (не рекомендуется).")
    if "-pooler" in dsn:
        raise LockConfigError(
            "DATABASE_URL похож на пулер Neon (-pooler). Session advisory lock через пулер ненадёжен. "
            "Задай INSTANCE_LOCK_DATABASE_URL с прямым адресом Neon без -pooler.")
    return dsn


class OneShotGate:
    """Защита от повторного входа: только один вызов получает разрешение, пока не будет reset()."""

    def __init__(self) -> None:
        self._taken = False

    def try_take(self) -> bool:
        if self._taken:
            return False
        self._taken = True
        return True

    def reset(self) -> None:
        self._taken = False

    @property
    def taken(self) -> bool:
        return self._taken


class InstanceLock:
    def __init__(self, dsn: str, token: str, *, connect=None, on_lost=None,
                 heartbeat_seconds: float = HEARTBEAT_SECONDS,
                 heartbeat_timeout: float = HEARTBEAT_TIMEOUT):
        self._dsn = dsn
        self._key = lock_key_for_token(token)
        self._connect = connect
        self._on_lost = on_lost
        self._hb_seconds = heartbeat_seconds
        self._hb_timeout = heartbeat_timeout
        self._conn = None
        self._hb_task = None
        self._lost = False
        self._released = False
        self._epoch = None

    # ---------- получение ----------

    async def _open(self):
        if self._connect is not None:
            return await self._connect(self._dsn)
        import asyncpg  # ленивый импорт: модуль тестируется без asyncpg
        return await asyncpg.connect(self._dsn, timeout=10)

    async def try_acquire(self) -> bool:
        """True — блокировка получена. False — занята другим экземпляром (INSTANCE_LOCK_BUSY)."""
        conn = await self._open()
        try:
            ok = await conn.fetchval("SELECT pg_try_advisory_lock($1)", self._key)
        except Exception:
            await _close_quietly(conn)
            raise
        if not ok:
            await _close_quietly(conn)
            _log("INSTANCE_LOCK_BUSY", "другой экземпляр уже опрашивает Telegram")
            return False
        try:
            epoch = await _claim_epoch(conn)
        except Exception:
            # без эпохи запись не защищена: блокировку отдаём и пробуем снова
            try:
                await conn.fetchval("SELECT pg_advisory_unlock($1)", self._key)
            except Exception:
                pass
            await _close_quietly(conn)
            raise
        self._epoch = epoch
        WF.enable(epoch)   # с этого момента каждая запись проверяется токеном в БД
        self._conn = conn
        self._lost = False
        self._released = False
        self._add_termination_listener(conn)
        self._hb_task = asyncio.ensure_future(self._heartbeat())
        _log("INSTANCE_LOCK_ACQUIRED", f"pid={os.getpid()}")
        return True

    async def acquire_blocking(self, retry_seconds: float = 20.0) -> None:
        """Ждать освобождения блокировки (режим ожидания). Ошибки сети не выходят наружу."""
        while True:
            try:
                if await self.try_acquire():
                    return
            except Exception as e:
                _log("INSTANCE_LOCK_ERROR", type(e).__name__)
            await asyncio.sleep(retry_seconds)

    # ---------- удержание ----------

    def held(self) -> bool:
        return self._conn is not None and not self._lost and not self._released and not self._conn.is_closed()

    def _add_termination_listener(self, conn) -> None:
        try:
            conn.add_termination_listener(lambda _c: self._mark_lost("connection_terminated"))
        except AttributeError:
            pass  # в тестовых фейках нет такого метода; потерю ловит heartbeat

    async def _heartbeat(self) -> None:
        while not self._lost and not self._released:
            await asyncio.sleep(self._hb_seconds)
            if self._lost or self._released:
                return
            try:
                await asyncio.wait_for(self._conn.fetchval("SELECT 1"), self._hb_timeout)
            except Exception:
                self._mark_lost("heartbeat_failed")
                return

    def _mark_lost(self, reason: str) -> None:
        if self._lost or self._released:
            return
        self._lost = True
        WF.close(f"блокировка экземпляра потеряна ({reason})")   # первым делом: больше ни одной записи
        _log("INSTANCE_LOCK_LOST", reason)
        if self._on_lost is not None:
            asyncio.ensure_future(self._on_lost())

    async def release(self) -> None:
        """Штатное освобождение. Безопасно вызывать повторно."""
        if self._released:
            return
        self._released = True
        if self._hb_task is not None:
            self._hb_task.cancel()
            self._hb_task = None
        conn, self._conn = self._conn, None
        if conn is None:
            return
        try:
            if not conn.is_closed():
                await asyncio.wait_for(conn.fetchval("SELECT pg_advisory_unlock($1)", self._key), 5)
        except Exception:
            pass
        await _close_quietly(conn)
        _log("INSTANCE_LOCK_RELEASED")


CREATE_KV = (
    "CREATE TABLE IF NOT EXISTS kumar_kv ("
    " key TEXT PRIMARY KEY,"
    " value TEXT NOT NULL,"
    " updated_at TIMESTAMPTZ NOT NULL DEFAULT now())"
)


async def _claim_epoch(conn) -> str:
    """Новый fencing token вида "счётчик:nonce". UPDATE ждёт начатые записи (FOR SHARE) старых экземпляров.

    INSERT ... ON CONFLICT DO NOTHING не сбрасывает существующую строку: счётчик растёт монотонно.
    Nonce (gen_random_uuid) делает токен уникальным даже если строку удалили вручную и счётчик обнулился.
    """
    async with conn.transaction():
        await conn.execute("SET LOCAL lock_timeout = '15s'")  # зависшая запись старого не держит нас вечно
        await conn.execute(CREATE_KV)
        await conn.execute(
            "INSERT INTO kumar_kv (key, value) VALUES ($1, '0:init') ON CONFLICT (key) DO NOTHING", WF.EPOCH_KEY)
        token = await conn.fetchval(
            "UPDATE kumar_kv SET value = (split_part(value, ':', 1)::bigint + 1)::text || ':' || "
            "gen_random_uuid()::text, updated_at = now() WHERE key = $1 RETURNING value", WF.EPOCH_KEY)
    return str(token)


def same_database(dsn_a: str, dsn_b: str) -> bool:
    """Оба адреса должны вести в одну базу: эпоха и записи обязаны быть в одном месте."""
    from urllib.parse import urlparse
    def norm(d):
        p = urlparse(d)
        host = (p.hostname or "").replace("-pooler", "")
        return (host, (p.path or "").lstrip("/"), p.port)
    return norm(dsn_a) == norm(dsn_b)


async def _close_quietly(conn) -> None:
    try:
        await asyncio.wait_for(conn.close(), 5)
    except Exception:
        try:
            conn.terminate()
        except Exception:
            pass
