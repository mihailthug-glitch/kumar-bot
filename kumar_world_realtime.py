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
  {"t":"interact","place":"bank"}                 proximity-checked building interaction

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

    def __init__(self, world: P.World, persist, on_zone=None, authorize_room=None, room_layout=None,
                 authorize_public_room=None, public_room_layout=None):
        self.world = world
        self.persist = persist
        self.on_zone = on_zone
        self.authorize_room = authorize_room
        self.room_layout = room_layout
        self.authorize_public_room = authorize_public_room
        self.public_room_layout = public_room_layout
        self._room_obstacles: dict[str, list[dict]] = {}
        self._room_of: dict[int, str] = {}
        self._room_emote_at: dict[int, float] = {}
        self._rooms: dict[str, dict[int, dict]] = {}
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
        self._room_leave(uid)  # при переподключении старое присутствие в комнате не должно зависнуть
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
        self._room_leave(uid)
        self._room_emote_at.pop(uid, None)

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
        if kind == "room_enter":
            room_kind = str(msg.get("kind") or "home")
            if room_kind == "public":
                place = msg.get("place")
                if not isinstance(place, str) or not place or len(place) > 40:
                    await self._safe_send(uid, {"t": "error", "msg": "Некорректное общественное помещение."})
                    return
                allowed = False
                try:
                    allowed = bool(await self.authorize_public_room(uid, place)) if self.authorize_public_room else False
                except Exception:
                    allowed = False
                if not allowed:
                    await self._safe_send(uid, {"t": "error", "msg": "Подойди ко входу в открытое здание."})
                    return
                room_key = "public:" + place
                try:
                    layout = await self.public_room_layout(place) if self.public_room_layout else {}
                    furniture = layout.get("furniture", []) if isinstance(layout, dict) else []
                    self._room_obstacles[room_key] = [
                        {"x": float(f.get("x", 50)), "y": float(f.get("y", 50)),
                         "rotation": int(f.get("rotation", 0)) % 180}
                        for f in furniture if isinstance(f, dict)
                    ][:32]
                except Exception:
                    await self._safe_send(uid, {"t": "error", "msg": "Не удалось загрузить интерьер."})
                    return
            else:
                owner = msg.get("owner")
                if not isinstance(owner, (int, str)) or not str(owner).isdigit():
                    await self._safe_send(uid, {"t": "error", "msg": "Некорректный дом."})
                    return
                owner = str(int(owner))
                allowed = False
                try:
                    allowed = bool(await self.authorize_room(uid, int(owner))) if self.authorize_room else uid == int(owner)
                except Exception:
                    allowed = False
                if not allowed:
                    await self._safe_send(uid, {"t": "error", "msg": "Нет доступа к этому дому."})
                    return
                room_key = owner
                # Layout is loaded only on room entry (or re-entry after furniture edits).
                if self.room_layout:
                    try:
                        layout = await self.room_layout(int(owner))
                        furniture = layout.get("furniture", []) if isinstance(layout, dict) else []
                        self._room_obstacles[room_key] = [
                            {"x": float(f.get("x", 50)), "y": float(f.get("y", 50)),
                             "rotation": int(f.get("rotation", 0)) % 180}
                            for f in furniture if isinstance(f, dict)
                        ][:32]
                    except Exception:
                        await self._safe_send(uid, {"t": "error", "msg": "Не удалось загрузить интерьер дома."})
                        return
            self._room_leave(uid)
            members = self._rooms.setdefault(room_key, {})
            members[uid] = {"x": 50.0, "y": 76.0, "ts": now}
            self._room_of[uid] = room_key
            await self._safe_send(uid, {"t": "room_state", "owner": room_key,
                                        "kind": room_kind, "players": [{"uid": k, **v} for k, v in members.items()]})
            for other in list(members):
                if other != uid:
                    await self._safe_send(other, {"t": "room_join", "uid": uid, "x": 50.0, "y": 76.0})
            return
        if kind == "room_leave":
            self._room_leave(uid)
            return
        if kind == "room_emote":
            room_key = self._room_of.get(uid)
            members = self._rooms.get(room_key or "")
            emote = msg.get("emote")
            allowed_emotes = {"wave": "👋", "dance": "💃", "clap": "👏", "laugh": "😂", "heart": "❤️", "sit": "🪑"}
            if not room_key or not members or uid not in members:
                await self._safe_send(uid, {"t": "error", "msg": "Сначала войди в помещение."})
                return
            if emote not in allowed_emotes:
                await self._safe_send(uid, {"t": "error", "msg": "Такое действие недоступно."})
                return
            if now - self._room_emote_at.get(uid, float("-inf")) < 1.5:
                await self._safe_send(uid, {"t": "error", "msg": "Не так быстро — подожди немного."})
                return
            self._room_emote_at[uid] = now
            payload = {"t": "room_emote", "uid": uid, "emote": emote, "emoji": allowed_emotes[emote]}
            for member in list(members):
                await self._safe_send(member, payload)
            return
        if kind == "room_move":
            owner = self._room_of.get(uid)
            members = self._rooms.get(owner or "")
            if not owner or not members or uid not in members:
                await self._safe_send(uid, {"t": "error", "msg": "Сначала войди в дом."})
                return
            try:
                x, y = float(msg.get("x")), float(msg.get("y"))
                if not math.isfinite(x) or not math.isfinite(y) or not (5 <= x <= 95 and 8 <= y <= 92):
                    raise ValueError
            except (TypeError, ValueError):
                await self._safe_send(uid, {"t": "error", "msg": "Некорректная позиция в комнате."})
                return
            old = members[uid]
            # Server-side speed limit: max 38 normalized units per second, with a small first-step allowance.
            elapsed = max(0.05, min(1.0, now - float(old.get("ts", now))))
            limit = 8.0 + 38.0 * elapsed
            dx, dy = x - old["x"], y - old["y"]
            dist = math.hypot(dx, dy)
            if dist > limit:
                scale = limit / dist
                x, y = old["x"] + dx * scale, old["y"] + dy * scale
            obstacles = self._room_obstacles.get(owner, [])
            def blocked(px, py):
                if not (5 <= px <= 95 and 8 <= py <= 92):
                    return True
                for item in obstacles:
                    # Furniture is rendered as a compact tile; rotation swaps its footprint.
                    half_x, half_y = (7.0, 5.0) if item["rotation"] else (5.0, 7.0)
                    if abs(px - item["x"]) <= half_x + 1.8 and abs(py - item["y"]) <= half_y + 1.8:
                        return True
                return False
            def path_clear(sx, sy, tx, ty):
                # Sweep the whole movement segment so a fast packet cannot tunnel through a sofa.
                steps = max(1, int(math.ceil(math.hypot(tx - sx, ty - sy) / 2.0)))
                for step in range(1, steps + 1):
                    ratio = step / steps
                    if blocked(sx + (tx - sx) * ratio, sy + (ty - sy) * ratio):
                        return False
                return True
            if not path_clear(old["x"], old["y"], x, y):
                # Axis sliding keeps movement responsive when brushing past furniture.
                slide_x = path_clear(old["x"], old["y"], x, old["y"])
                slide_y = path_clear(old["x"], old["y"], old["x"], y)
                if slide_x:
                    y = old["y"]
                elif slide_y:
                    x = old["x"]
                else:
                    x, y = old["x"], old["y"]
            members[uid] = {"x": round(x, 1), "y": round(y, 1), "ts": now}
            await self._safe_send(uid, {"t": "room_me", "x": round(x, 1), "y": round(y, 1)})
            for other in list(members):
                if other != uid:
                    await self._safe_send(other, {"t": "room_pos", "uid": uid, "x": round(x, 1), "y": round(y, 1)})
            return
        if kind == "interact":
            place = msg.get("place")
            if not isinstance(place, str) or place not in self.world.places:
                await self._safe_send(uid, {"t": "error", "msg": "Объект недоступен."})
                return
            ox, oy = self.world.places[place]
            if not self.world.can_interact(uid, ox, oy):
                await self._safe_send(uid, {"t": "error", "msg": "Подойди ближе к зданию."})
                return
            await self._safe_send(uid, {"t": "interaction", "place": place})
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

    def _room_leave(self, uid: int) -> None:
        owner = self._room_of.pop(int(uid), None)
        if owner is None:
            return
        members = self._rooms.get(owner)
        if members is None:
            return
        members.pop(int(uid), None)
        for other in list(members):
            # fire-and-forget is deliberately avoided; queue is drained by the caller via a task.
            conn = self.conns.get(other)
            if conn is not None:
                try:
                    import asyncio
                    asyncio.get_running_loop().create_task(conn.send({"t": "room_leave", "uid": int(uid)}))
                except Exception:
                    pass
        if not members:
            self._rooms.pop(owner, None)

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
            self._room_leave(uid)
            self._room_emote_at.pop(uid, None)
            self.world.disconnect(uid, time.monotonic())
