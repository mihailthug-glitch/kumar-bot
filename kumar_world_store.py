"""Kumar World: точечное сохранение позиции игрока.

Где хранится: в существующей таблице kumar_kv (ключ-значение в Postgres, см. kumar_storage.PgKV).
Новых таблиц нет. Одна строка на игрока: ключ "kumar_world_pos:<uid>",
значение — JSON {"x", "y", "zone", "ts"}. Время обновления пишет сама таблица (updated_at).

Что НЕ делаем:
- не вызываем полное сохранение состояния (api._save / kumar_memory_v1) ради координат;
- не пишем в зеркало Upstash: позиция пишется только в основную базу (primary);
- не пишем каждое движение: запись делает Hub (при отключении, при смене зоны с ограничением
  частоты и периодически для активных игроков с изменившейся позицией).

Ошибки хранилища не роняют игру: они логируются, позиция остаётся в памяти и будет записана повторно.
"""
from __future__ import annotations

import json
import logging
import math
import time

log = logging.getLogger("kumar.world.store")
KEY_PREFIX = "kumar_world_pos:"
_warned_no_db = False


def key_for(uid) -> str:
    return f"{KEY_PREFIX}{int(uid)}"


def encode(x: float, y: float, zone, ts: float) -> str:
    return json.dumps({"x": round(float(x), 1), "y": round(float(y), 1),
                       "zone": zone if isinstance(zone, str) else None, "ts": int(ts)},
                      separators=(",", ":"))


def decode(raw):
    """Вернуть (x, y, zone) или None. Битые и нечисловые значения отбрасываются."""
    try:
        d = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    x, y = d.get("x"), d.get("y")
    for v in (x, y):
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
            return None
    zone = d.get("zone")
    return float(x), float(y), (zone if isinstance(zone, str) else None)


async def save_position(primary, uid, x: float, y: float, zone, now_wall: float | None = None) -> bool:
    """Записать позицию одной строкой. True — записано. Никогда не бросает исключений наружу."""
    global _warned_no_db
    if primary is None:
        if not _warned_no_db:
            log.warning("kumar world: DATABASE_URL не задан, позиции не сохраняются между перезапусками")
            _warned_no_db = True
        return False
    try:
        await primary.set(key_for(uid), encode(x, y, zone, now_wall if now_wall is not None else time.time()))
        return True
    except Exception as e:  # сеть, таймаут, нет прав — игра продолжается
        log.error("kumar world: сохранение позиции uid=%s не удалось: %s", uid, type(e).__name__)
        return False


async def load_position(primary, uid):
    """(x, y, zone) из хранилища или None. Ошибки чтения логируются и не ломают вход."""
    if primary is None:
        return None
    try:
        raw = await primary.get(key_for(uid))
    except Exception as e:
        log.error("kumar world: чтение позиции uid=%s не удалось: %s", uid, type(e).__name__)
        return None
    return decode(raw) if raw else None
