"""Kumar World multiplayer, ядро: присутствие и координаты.

Что здесь:
- онлайн-присутствие и переподключение (состояние только в памяти процесса);
- серверная проверка перемещения: скорость, границы карты, проходимые зоны;
- игроки поблизости, взаимодействие с объектом по радиусу;
- буфер снимков и интерполяция для плавной отрисовки на клиенте.

Что здесь НЕ делается:
- ничего не пишется в PostgreSQL. Координаты и присутствие временные, это не постоянное состояние.
  Постоянно сохраняется только место (уровень «здание») в kumar_world, как и раньше;
- клиентским координатам не доверяем: клиент шлёт намерение (цель), сервер решает, куда
  персонаж реально пришёл, и возвращает авторитетную позицию;
- транспорт (WebSocket) не подключён: в песочнице нет aiohttp. Этот модуль его не импортирует.

Один серверный экземпляр. Для нескольких экземпляров позже понадобится Pub/Sub (Redis/Upstash),
сейчас его нет, по промпту — не внедряем без необходимости.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

# Карта Кумаргорода (как в kumar_city_map.js): 1000 x 800, дороги шириной 36.
MAP_W, MAP_H = 1000, 800
ROADS = [(0, 420, 1000, 420), (500, 0, 500, 800), (120, 0, 200, 800), (860, 0, 900, 800)]
ROAD_HALF = 18
BUILDING_REACH = 30          # можно стоять в этом радиусе от центра открытого здания

MAX_SPEED = 180.0            # пикселей в секунду пешком
BIKE_SPEED = 320.0           # с велосипедом
SPEED_SLACK = 1.15           # допуск на сетевые задержки (+15%)
ABS_MIN_DT = 0.2             # секунд: быстрее этого шагов не бывает (защита от спама)
INTERACT_RADIUS = 60.0
NEARBY_RADIUS = 220.0
PRESENCE_TTL = 30.0          # секунд без связи до «оффлайн»
SNAPSHOT_KEEP = 20           # снимков на игрока для интерполяции
RENDER_DELAY = 0.1           # клиент рисует с задержкой 100 мс, чтобы интерполировать


def _seg_dist(px, py, x1, y1, x2, y2) -> float:
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


class MoveRejected(ValueError):
    pass


@dataclass
class Player:
    uid: int
    x: float
    y: float
    last_ts: float
    online: bool = True
    last_seen: float = 0.0
    speed: float = MAX_SPEED
    snaps: list = field(default_factory=list)   # [(ts, x, y)]


class World:
    """Состояние присутствия одного экземпляра. Живёт в памяти, не сохраняется."""

    def __init__(self, places: dict[str, tuple[float, float]] | None = None):
        # places: {building_id: (x, y)} — центры открытых зданий. Закрытые сюда не передаём.
        self.places = dict(places or {})
        self.players: dict[int, Player] = {}

    # ---------- зоны ----------

    def walkable(self, x: float, y: float) -> bool:
        if not (0 <= x <= MAP_W and 0 <= y <= MAP_H):
            return False
        for x1, y1, x2, y2 in ROADS:
            # дороги — отрезки (две из них диагональные, как в kumar_city_map.js)
            if _seg_dist(x, y, x1, y1, x2, y2) <= ROAD_HALF:
                return True
        for bx, by in self.places.values():
            if math.hypot(x - bx, y - by) <= BUILDING_REACH:
                return True
        return False

    # ---------- присутствие ----------

    def connect(self, uid: int, now: float, spawn: tuple[float, float] | None = None) -> Player:
        """Подключение или переподключение. Позиция сохраняется в пределах TTL."""
        p = self.players.get(uid)
        if p is None:
            x, y = spawn or next(iter(self.places.values()), (MAP_W / 2, MAP_H / 2))
            p = Player(uid=uid, x=float(x), y=float(y), last_ts=now, last_seen=now)
            self.players[uid] = p
        p.online = True
        p.last_seen = now
        p.last_ts = now
        self._snap(p, now)
        return p

    def disconnect(self, uid: int, now: float) -> None:
        p = self.players.get(uid)
        if p is not None:
            p.online = False
            p.last_seen = now

    def expire(self, now: float) -> list[int]:
        """Убирает игроков, которые не возвращались дольше PRESENCE_TTL. Позиция тоже стирается."""
        gone = [uid for uid, p in self.players.items()
                if not p.online and now - p.last_seen > PRESENCE_TTL]
        for uid in gone:
            del self.players[uid]
        return gone

    def online_count(self) -> int:
        return sum(1 for p in self.players.values() if p.online)

    # ---------- перемещение ----------

    def move(self, uid: int, tx: float, ty: float, now: float, bike: bool = False) -> Player:
        """Клиент просит идти к (tx, ty). Сервер проверяет и двигает персонажа на допустимую точку."""
        p = self.players.get(uid)
        if p is None or not p.online:
            raise MoveRejected("Персонаж не в сети.")
        try:
            tx, ty = float(tx), float(ty)
        except (TypeError, ValueError) as e:
            raise MoveRejected("Некорректные координаты.") from e
        if not (math.isfinite(tx) and math.isfinite(ty)):
            raise MoveRejected("Некорректные координаты.")
        if not (0 <= tx <= MAP_W and 0 <= ty <= MAP_H):
            raise MoveRejected("Точка за пределами карты.")
        dt = now - p.last_ts
        if dt < ABS_MIN_DT:
            raise MoveRejected("Слишком часто.")
        max_speed = BIKE_SPEED if bike else MAX_SPEED
        allowed = max_speed * dt * SPEED_SLACK
        dist = math.hypot(tx - p.x, ty - p.y)
        if dist > allowed:
            # не отказываем молча: подвигаем до предела, дальше клиент получит авторитетную позицию
            k = allowed / dist
            tx, ty = p.x + (tx - p.x) * k, p.y + (ty - p.y) * k
        if not self.walkable(tx, ty):
            raise MoveRejected("Туда нельзя пройти.")
        p.x, p.y = tx, ty
        p.last_ts = now
        p.last_seen = now
        self._snap(p, now)
        return p

    def authoritative(self, uid: int) -> tuple[float, float]:
        p = self.players[uid]
        return p.x, p.y

    # ---------- взаимодействие и видимость ----------

    def can_interact(self, uid: int, ox: float, oy: float) -> bool:
        p = self.players.get(uid)
        return p is not None and math.hypot(p.x - ox, p.y - oy) <= INTERACT_RADIUS

    def nearby(self, uid: int) -> list[dict]:
        me = self.players.get(uid)
        if me is None:
            return []
        out = []
        for other in self.players.values():
            if other.uid == uid or not other.online:
                continue
            d = math.hypot(other.x - me.x, other.y - me.y)
            if d <= NEARBY_RADIUS:
                out.append({"uid": other.uid, "x": round(other.x, 1), "y": round(other.y, 1),
                            "dist": round(d, 1)})
        return sorted(out, key=lambda r: r["dist"])

    # ---------- интерполяция ----------

    def _snap(self, p: Player, now: float) -> None:
        p.snaps.append((now, p.x, p.y))
        del p.snaps[:-SNAPSHOT_KEEP]

    def sample(self, uid: int, render_time: float) -> tuple[float, float] | None:
        """Позиция для отрисовки в момент render_time: линейная интерполяция между снимками."""
        p = self.players.get(uid)
        if p is None or not p.snaps:
            return None
        snaps = p.snaps
        if render_time <= snaps[0][0]:
            return snaps[0][1], snaps[0][2]
        if render_time >= snaps[-1][0]:
            return snaps[-1][1], snaps[-1][2]
        for (t0, x0, y0), (t1, x1, y1) in zip(snaps, snaps[1:]):
            if t0 <= render_time <= t1:
                k = 0.0 if t1 == t0 else (render_time - t0) / (t1 - t0)
                return x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
        return snaps[-1][1], snaps[-1][2]
