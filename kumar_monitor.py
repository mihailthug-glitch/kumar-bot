"""Read-only, on-demand health snapshots for the Telegram admin panel."""
from __future__ import annotations

import asyncio
import logging
import shutil
import time
import threading
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp

CACHE_SECONDS = 15
PROBE_TIMEOUT = 4
ROOT = Path(__file__).resolve().parent


def allowed(memory, uid, owner_id):
    """Match existing owner/admin/legacy roles without initializing user records."""
    g = memory.get("_global", {})
    if not isinstance(g, dict):
        return False
    if uid == owner_id:
        return True
    economy = g.get("economy", {})
    record = economy.get(str(uid), economy.get(uid, {})) if isinstance(economy, dict) else {}
    admins = g.get("admins", [])
    return (isinstance(record, dict) and record.get("role") in ("admin", "owner")) or (
        isinstance(admins, list) and uid in admins)


def _read(path):
    return Path(path).read_text(encoding="ascii")


def _cpu():
    values = list(map(int, _read("/proc/stat").splitlines()[0].split()[1:9]))
    return sum(values), values[3] + values[4]


def _proc_fields(path):
    return {k: int(v.split()[0]) for line in _read(path).splitlines()
            if ":" in line for k, v in [line.split(":", 1)]
            if v.split() and v.split()[0].isdigit()}


def _safe(fn, default="н/д"):
    try:
        return fn()
    except (OSError, ValueError, IndexError, KeyError, ZeroDivisionError):
        return default


def _usage(used, total):
    return f"{used:.0f}/{total:.0f} ({100 * used / total:.1f}%)" if total > 0 else "н/д"


def _duration(seconds):
    seconds = max(0, int(seconds))
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes = seconds // 60
    return f"{days}д {hours}ч {minutes}м"


def _ram():
    m = _proc_fields("/proc/meminfo")
    total = m["MemTotal"]
    return _usage((total - m["MemAvailable"]) / 1024, total / 1024) + " МиБ"


def _rss():
    rss = _proc_fields("/proc/self/status")["VmRSS"]
    return f"{rss / 1024:.1f} МиБ"


def _disk():
    d = shutil.disk_usage(ROOT)
    return _usage(d.used / 2**30, d.total / 2**30) + " ГиБ"


async def host_metrics():
    first = _safe(_cpu, None)
    await asyncio.sleep(0.2)
    last = _safe(_cpu, None)
    cpu = "н/д"
    if first and last and last[0] > first[0]:
        cpu = f"{max(0, min(100, 100 * (1 - (last[1] - first[1]) / (last[0] - first[0])))):.1f}%"
    return [
        f"CPU (сервер): {cpu}",
        f"RAM (сервер): {_safe(_ram)}",
        f"RAM (бот RSS): {_safe(_rss)}",
        f"Диск (раздел проекта): {_safe(_disk)}",
        f"Uptime сервера: {_safe(lambda: _duration(float(_read('/proc/uptime').split()[0])))}",
    ]


async def _probe(call):
    start = time.monotonic()
    try:
        result = await asyncio.wait_for(call(), PROBE_TIMEOUT)
        if not result:
            return "🔴 Ошибка ответа"
        return f"🟢 OK · {(time.monotonic() - start) * 1000:.0f} мс"
    except asyncio.TimeoutError:
        return "🔴 Таймаут"
    except Exception:
        # Never disclose connection strings, URLs, exception messages or response bodies.
        return "🔴 Ошибка соединения"


async def postgres(primary):
    if primary is None:
        return "⚪ Не настроен"
    pool = getattr(primary, "_pool", None)
    if pool is None:
        return "🟡 Пул не открыт"
    async def query():
        return await pool.fetchval("SELECT 1", timeout=PROBE_TIMEOUT) == 1
    return await _probe(query)


async def mini_app(url, port):
    if url:
        try:
            u = urlsplit(url)
            if u.scheme != "https" or not u.hostname or u.username or u.password or u.query or u.fragment:
                return "Публичный", "🟡 Некорректный HTTPS URL"
        except ValueError:
            return "Публичный", "🟡 Некорректный HTTPS URL"
        target = url.rstrip("/") + "/app"
        scope = "Публичный"
    else:
        target = f"http://127.0.0.1:{port}/app"
        scope = "Локальный"
    async def request():
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=PROBE_TIMEOUT)) as session:
            async with session.head(target, allow_redirects=False) as response:
                return response.status == 200 and response.content_type == "text/html"
    return scope, await _probe(request)


class ErrorCounter:
    """Count enabled ERROR records without adding handlers or changing output."""
    def __init__(self):
        self.count = 0
        self._lock = threading.Lock()

    def emit(self, record):
        if record.levelno >= logging.ERROR:
            with self._lock:
                self.count += 1


class Monitor:
    def __init__(self):
        self._lock = asyncio.Lock()
        self._cached = None
        self._sampled = float("-inf")
        self.errors = ErrorCounter()
        self.started = time.monotonic()
        self._installed = False

    def install(self):
        if self._installed:
            return
        previous = logging.getLogRecordFactory()
        def factory(*args, **kwargs):
            record = previous(*args, **kwargs)
            self.errors.emit(record)
            return record
        logging.setLogRecordFactory(factory)
        self._installed = True

    async def snapshot(self, *, storage, bot, webapp_url, port, admin_log):
        async with self._lock:
            if self._cached is not None and time.monotonic() - self._sampled < CACHE_SECONDS:
                return self._cached
            async def telegram():
                return await bot.get_me() is not None
            metrics, pg, tg, (scope, app) = await asyncio.gather(
                host_metrics(), postgres(storage.primary), _probe(telegram),
                mini_app(webapp_url, port))
            stamp = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
            admin_errors = sum("] [ERR] " in line for line in admin_log)
            self._cached = (
                "📊 <b>Kumar Monitor</b>\n\n"
                "<b>🖥 Сервер</b>\n" + "\n".join(metrics) +
                f"\nUptime бота: {_duration(time.monotonic() - self.started)}"
                f"\n\n<b>🔌 Сервисы</b>\nPostgreSQL: {pg}"
                f"\nTelegram API (сеть): {tg}\nMini App ({scope} /app): {app}"
                f"\n\n<b>⚠️ Ошибки</b>\nERROR/CRITICAL логов с запуска: {self.errors.count}"
                f"\nОшибок в буфере админки: {admin_errors}"
                f"\n<i>Не включает print и журнал systemd. Снимок: {stamp}; кэш {CACHE_SECONDS} сек.</i>"
            )
            self._sampled = time.monotonic()
            return self._cached
