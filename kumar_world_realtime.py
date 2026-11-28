"""Kumar World realtime: протокол поверх kumar_world_presence.World.

Модуль НЕ импортирует aiohttp. Транспорт (WebSocket) подключается в kumar_webapp и передаёт
сюда две корутины на соединение: send(dict) и close(). Так протокол тестируется без сети.

Протокол (JSON):
  сервер -> клиент:
    {"t":"hello","uid","x","y","nearby":[...]}   после подключения
    {"t":"join","uid","x","y"}                    игрок появился рядом
    {"t":"pos","uid","x","y","ts"}                игрок рядом двигается
    {"t":"me","x","y"}                            авторитетная позиция отправителя
    {"t":"leave","uid"}                           игрок отключился
    {"t":"error","msg"}
    {"t":"pong","ts"}
  клиент -> сервер:
    {"t":"move","x":..,"y":..}
    {"t":"ping"}

Правила:
- uid берётся только из аутентифицированного соединения (проверка initData в webapp), не из сообщения;
- координаты проверяются World.move (скорость, границы, проходимость);
- рассылка только игрокам в радиусе видимости, не всем;
- ограничение частоты сообщений на соединение;
- позиция сохраняется через persist(): при отключении, при смене зоны и не чаще SAVE_INTERVAL.
"""
from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass

import kumar_world_presence as P

MAX_MSG_PER_SEC = 12
SAVE_INTERVAL = 30.0
ZONE_MIN_GAP = 5.0            # секунд: не записывать смену зоны чаще, чем раз в 5 с (ходьба туда-обратно)          # секунд между периодическими сохранениями позиции одного игрока
MAX_MSG_BYTES = 512


@dataclass
class Conn:
    uid: int
    send: object   # async def send(dict)
    close: object  # async def close()


def zone_of(world: P.World, x: float, y: float) -> str | None:
    """Ближайшее открытое здание, в радиусе которого стоит игрок, или None (дорога)."""
    best, best_d = None, None
    for pid, (bx, by) in world.places.items():
        d = math.hypot(x - bx, y - by)
        if d <= P.BUILDING_REACH and (best_d is None or d < best_d):
            best, best_d = pid, d
    return best


class Hub:
    """Протокол Kumar World. persist(uid, x, y, zone) -> bool пишет позицию в хранилище.
    on_zone(uid, zone) — необязательный вызов при смене зоны (только память, без записи)."""

    def __init__(self, world: P.World, persist, on_zone=None):
        self.world = world
        self.persist = persist
        self.on_zone = on_zone
        self.conns: dict[int, Conn] = {}
        self._rate: dict[int, deque] = {}
        self._last_save: dict[int, float] = {}
        self._zone: dict[int, str | None] = {}
        self._dirty: set[int] = set()     # позиции, которые изменились и ещё не записаны
        self._cell_size = float(P.NEARBY_RADIUS)
        self._spatial: dict[tuple[int, int], set[int]] = {}
        self._player_cell: dict[int, tuple[int, int]] = {}

    # ---------- соединения ----------

    async def join(self, uid: int, send, close, now: float, spawn=None) -> Conn:
        uid = int(uid)
        self.world.expire(now)   # очистка и при входе: давно ушедших не держим в памяти
        if spawn is not None and not self.world.walkable(*spawn):
            spawn = None   # сохранённая точка больше не проходима (карта изменилась): ставим по умолчанию
        old = self.conns.get(uid)
        self._index_remove(uid)
        if old is not None:
            # переподключение с того же аккаунта: старое соединение закрываем, позиция сохраняется
            try:
                await old.close()
            except Exception:
                pass
        conn = Conn(uid, send, close)
        self.conns[uid] = conn
        self._rate[uid] = deque()
        p = self.world.connect(uid, now, spawn)
        self._index_add(uid, p.x, p.y)
        self._zone[uid] = zone_of(self.world, p.x, p.y)
        self._last_save[uid] = now   # отсчёт периодического сохранения от подключения
        await self._safe_send(uid, {"t": "hello", "uid": uid, "x": round(p.x, 1), "y": round(p.y, 1),
                                    "nearby": self.world.nearby(uid)})
        for other in self._near(uid, p.x, p.y):
            await self._safe_send(other, {"t": "join", "uid": uid, "x": round(p.x, 1), "y": round(p.y, 1)})
        return conn

    async def leave(self, uid: int, now: float, conn: Conn | None = None) -> None:
        """conn — соединение, которое закрывается. Если оно уже заменено переподключением,
        ничего не делаем: новое соединение того же игрока остаётся."""
        uid = int(uid)
        current = self.conns.get(uid)
        if current is None or (conn is not None and current is not conn):
            return
        self.conns.pop(uid, None)
        self._index_remove(uid)
        p = self.world.players.get(uid)
        self.world.disconnect(uid, now)
        self.world.expire(now)   # убираем давно отключившихся: иначе запись о них живёт в памяти вечно
        if p is not None:
            await self._save(uid, p, now)          # при корректном отключении сохраняем всегда
            for other in self._near(uid, p.x, p.y):
                await self._safe_send(other, {"t": "leave", "uid": uid})
        self._rate.pop(uid, None)
        self._dirty.discard(uid)

    # ---------- сообщения ----------

    async def handle(self, uid: int, msg, now: float, bike: bool = False) -> None:
        uid = int(uid)
        if uid not in self.conns:
            return
        if not self._allow(uid, now):
            await self._safe_send(uid, {"t": "error", "msg": "Слишком много сообщений."})
            return
        if not isinstance(msg, dict):
            await self._safe_send(uid, {"t": "error", "msg": "Неверное сообщение."})
            return
        kind = msg.get("t")
        if kind == "ping":
            await self._safe_send(uid, {"t": "pong", "ts": now})
            return
        if kind != "move":
            await self._safe_send(uid, {"t": "error", "msg": "Неизвестный тип сообщения."})
            return
        try:
            # bike решает сервер по инвентарю; флаг из сообщения клиента не учитываем
            p = self.world.move(uid, msg.get("x"), msg.get("y"), now, bike=bool(bike))
        except P.MoveRejected as e:
            await self._safe_send(uid, {"t": "error", "msg": str(e)})
            await self._safe_send(uid, self._me(uid))
            return
        self._index_move(uid, p.x, p.y)
        self._dirty.add(uid)
        await self._safe_send(uid, {"t": "me", "x": round(p.x, 1), "y": round(p.y, 1)})
        for other in self._near(uid, p.x, p.y):
            await self._safe_send(other, {"t": "pos", "uid": uid, "x": round(p.x, 1),
                                          "y": round(p.y, 1), "ts": round(now, 2)})
        zone = zone_of(self.world, p.x, p.y)
        if zone != self._zone.get(uid):
            self._zone[uid] = zone
            if self.on_zone is not None:
                try:
                    self.on_zone(uid, zone)        # только память: зона видна в списке присутствия
                except Exception:
                    pass
            # смена зоны — важный момент, пишем сразу, но не чаще ZONE_MIN_GAP
            if now - self._last_save.get(uid, float("-inf")) >= ZONE_MIN_GAP:
                await self._save(uid, p, now)

    async def flush(self, now: float) -> int:
        """Периодическое сохранение активных игроков с изменившейся позицией.
        Вызывается фоновой задачей раз в SAVE_INTERVAL. Возвращает число записей."""
        n = 0
        for uid in list(self._dirty):
            p = self.world.players.get(uid)
            if uid not in self.conns or p is None:
                self._dirty.discard(uid)
                continue
            if now - self._last_save.get(uid, float("-inf")) >= SAVE_INTERVAL:
                if await self._save(uid, p, now):
                    n += 1
        return n

    # ---------- внутреннее ----------

    async def _save(self, uid: int, p, now: float) -> bool:
        """Одна точечная запись. При ошибке позиция остаётся «грязной» и уйдёт в следующем flush."""
        x, y = round(p.x, 1), round(p.y, 1)
        try:
            res = await self.persist(uid, x, y, zone_of(self.world, p.x, p.y))
            ok = res is not False
        except Exception:
            ok = False
        if ok:
            self._dirty.discard(uid)
            self._last_save[uid] = now
        return ok

    def _me(self, uid: int) -> dict:
        p = self.world.players[uid]
        return {"t": "me", "x": round(p.x, 1), "y": round(p.y, 1)}

    def _allow(self, uid: int, now: float) -> bool:
        q = self._rate.setdefault(uid, deque())
        while q and now - q[0] > 1.0:
            q.popleft()
        if len(q) >= MAX_MSG_PER_SEC:
            return False
        q.append(now)
        return True

    def _cell(self, x: float, y: float) -> tuple[int, int]:
        return (math.floor(x / self._cell_size), math.floor(y / self._cell_size))

    def _index_add(self, uid: int, x: float, y: float) -> None:
        cell = self._cell(x, y)
        self._spatial.setdefault(cell, set()).add(uid)
        self._player_cell[uid] = cell

    def _index_remove(self, uid: int) -> None:
        cell = self._player_cell.pop(uid, None)
        if cell is None:
            return
        members = self._spatial.get(cell)
        if members is not None:
            members.discard(uid)
            if not members:
                self._spatial.pop(cell, None)

    def _index_move(self, uid: int, x: float, y: float) -> None:
        new_cell = self._cell(x, y)
        old_cell = self._player_cell.get(uid)
        if old_cell == new_cell:
            return
        self._index_remove(uid)
        self._spatial.setdefault(new_cell, set()).add(uid)
        self._player_cell[uid] = new_cell

    def _near(self, uid: int, x: float, y: float) -> list[int]:
        # Spatial grid: inspect only the 3x3 cells around the sender, not every world player.
        cx, cy = self._cell(x, y)
        candidates = set()
        for gx in range(cx - 1, cx + 2):
            for gy in range(cy - 1, cy + 2):
                candidates.update(self._spatial.get((gx, gy), ()))
        out = []
        for other_uid in candidates:
            if other_uid == uid or other_uid not in self.conns:
                continue
            other = self.world.players.get(other_uid)
            if other is None or not other.online:
                continue
            if math.hypot(other.x - x, other.y - y) <= P.NEARBY_RADIUS:
                out.append(other_uid)
        return out

    async def _safe_send(self, uid: int, payload: dict) -> None:
        conn = self.conns.get(uid)
        if conn is None:
            return
        try:
            await conn.send(payload)
        except Exception:
            # Соединение оборвано: убираем из realtime и помечаем присутствие оффлайн,
            # чтобы TTL-механизм World мог очистить оставшуюся запись игрока.
            self.conns.pop(uid, None)
            self._index_remove(uid)
            self._dirty.discard(uid)
            self.world.disconnect(uid, time.monotonic())
