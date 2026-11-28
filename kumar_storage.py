"""Хранилище данных бота: основная база Postgres (Neon) и зеркало в Upstash.

Правила:
- Основная база (DATABASE_URL) — источник правды. Каждое сохранение пишется туда.
- Upstash (UPSTASH_URL / UPSTASH_TOKEN) — зеркало. Пишется не чаще MIRROR_INTERVAL секунд
  и при принудительном сохранении (остановка бота). Так расход команд Upstash резко падает.
- Если основная база недоступна при записи, данные сразу пишутся в зеркало, чтобы ничего не потерять.
- При чтении сначала основная база. Если там пусто или она недоступна, берём зеркало
  (это же и миграция: первый запуск с пустым Postgres подхватит данные из Upstash).
- Если DATABASE_URL не задан, поведение как раньше: только Upstash (зеркало пишется на каждое сохранение).

asyncpg и aiohttp импортируются лениво, чтобы модуль тестировался на поддельных бэкендах.
"""
from __future__ import annotations

import logging
import time

import kumar_write_fence as WF

log = logging.getLogger("kumar.storage")

MIRROR_INTERVAL = 300.0   # сек: как часто обновлять зеркало в Upstash при обычных сохранениях
MIRROR_WRITE_TIMEOUT = 4  # сек: короче TAKEOVER_GRACE_SECONDS, чтобы поздняя запись зеркала не дошла после захвата


class PgKV:
    """Ключ-значение в Postgres. Одна таблица kumar_kv."""

    def __init__(self, dsn: str):
        self.dsn = dsn
        self._pool = None

    async def _get_pool(self):
        if self._pool is None:
            import asyncpg
            pool = await asyncpg.create_pool(self.dsn, min_size=1, max_size=2, command_timeout=20)
            try:
                async with pool.acquire() as conn:
                    await conn.execute(
                        "CREATE TABLE IF NOT EXISTS kumar_kv ("
                        " key TEXT PRIMARY KEY,"
                        " value TEXT NOT NULL,"
                        " updated_at TIMESTAMPTZ NOT NULL DEFAULT now())"
                    )
            except Exception:
                await pool.close()
                raise
            self._pool = pool
        return self._pool

    async def get(self, key: str) -> str | None:
        pool = await self._get_pool()
        row = await pool.fetchrow("SELECT value FROM kumar_kv WHERE key = $1", key)
        return row["value"] if row else None

    async def set(self, key: str, raw: str) -> None:
        WF.check()  # быстрый отказ; гарантия ниже, в БД
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            async with conn.transaction():
                if WF.enforced():
                    # Fencing token. FOR SHARE держит строку эпохи до фиксации этой транзакции:
                    # захват новой эпохи (UPDATE той же строки) дождётся её завершения.
                    row = await conn.fetchval(
                        "SELECT value FROM kumar_kv WHERE key = $1 FOR SHARE", WF.EPOCH_KEY)
                    if row is None or str(row) != WF.epoch():
                        raise WF.FencedWrite("устаревший токен эпохи: запись отклонена БД")
                await conn.execute(
                    "INSERT INTO kumar_kv (key, value, updated_at) VALUES ($1, $2, now()) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
                    key, raw,
                )

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None


class UpstashKV:
    """Ключ-значение через REST-API Upstash. Ошибки поднимаются наружу."""

    def __init__(self, url: str, token: str):
        self.url = url.rstrip("/")
        self.token = token

    async def get(self, key: str) -> str | None:
        import aiohttp
        headers = {"Authorization": f"Bearer {self.token}"}
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{self.url}/get/{key}", headers=headers, timeout=10) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"Upstash GET {key}: HTTP {resp.status}")
                data = await resp.json()
                return data.get("result")

    async def set(self, key: str, raw: str) -> None:
        WF.check()
        import aiohttp
        headers = {"Authorization": f"Bearer {self.token}"}
        async with aiohttp.ClientSession() as session:
            async with session.post(f"{self.url}/set/{key}", headers=headers,
                                    data=raw.encode("utf-8"), timeout=MIRROR_WRITE_TIMEOUT) as resp:
                resp.raise_for_status()


class Storage:
    def __init__(self, primary=None, mirror=None, mirror_interval: float = MIRROR_INTERVAL,
                 clock=time.monotonic):
        self.primary = primary
        self.mirror = mirror
        self.mirror_interval = mirror_interval
        self.clock = clock
        self._last_mirror = None  # время последней успешной записи в зеркало
        self.read_ok = False      # результат последнего load(), см. docstring

    @property
    def enabled(self) -> bool:
        return self.primary is not None or self.mirror is not None

    async def load(self, key: str) -> tuple[str | None, str | None]:
        """Вернуть (значение, источник) или (None, None).

        После вызова self.read_ok говорит, можно ли доверять результату:
        True — основная база ответила (с данными или пустая, и зеркало не нужно/пусто);
        False — база недоступна, и мы не знаем, есть ли там данные. В этом случае
        запускать бота с пустой памятью нельзя: первое сохранение затрёт настоящие данные.
        """
        self.read_ok = False
        if self.primary is not None:
            try:
                value = await self.primary.get(key)
            except Exception as e:
                log.error("storage load %s from primary failed: %s", key, type(e).__name__)
                return None, None
            if value:
                self.read_ok = True
                return value, "primary"
        # Основная база пуста или её нет: проверяем зеркало (миграция с Upstash).
        if self.mirror is not None:
            try:
                value = await self.mirror.get(key)
            except Exception as e:
                log.error("storage load %s from mirror failed: %s", key, type(e).__name__)
                return None, None
            if value:
                self.read_ok = True
                return value, "mirror"
        # Обе базы ответили и пусты (или их нет): это новый запуск.
        self.read_ok = True
        return None, None

    async def save(self, key: str, raw: str, force: bool = False) -> bool:
        """Сохранить. True только если основной backend подтвердил запись; при mirror-only это mirror."""
        primary_ok = False
        if self.primary is not None:
            try:
                await self.primary.set(key, raw)
                primary_ok = True
            except Exception as e:
                log.error("storage save %s to primary failed: %s", key, type(e).__name__)

        if self.mirror is None:
            return primary_ok

        now = self.clock()
        due = (self._last_mirror is None or now - self._last_mirror >= self.mirror_interval)
        # Основной базы нет (или упала): зеркало пишем сразу, иначе данные могут потеряться.
        if force or due or not primary_ok or self.primary is None:
            try:
                await self.mirror.set(key, raw)
                self._last_mirror = now
                # If PostgreSQL is configured it remains the source of truth. A mirror-only
                # success is useful for recovery, but must not be reported as a durable commit.
                return primary_ok if self.primary is not None else True
            except Exception as e:
                log.error("storage save %s to mirror failed: %s", key, type(e).__name__)
        return primary_ok

    async def close(self) -> None:
        if self.primary is not None and hasattr(self.primary, "close"):
            await self.primary.close()


def build_storage(env, *, clock=time.monotonic) -> Storage:
    dsn = (env.get("DATABASE_URL") or "").strip()
    up_url = (env.get("UPSTASH_URL") or "").strip().rstrip("/")
    up_token = (env.get("UPSTASH_TOKEN") or "").strip()
    primary = PgKV(dsn) if dsn else None
    mirror = UpstashKV(up_url, up_token) if (up_url and up_token) else None
    return Storage(primary=primary, mirror=mirror, clock=clock)
