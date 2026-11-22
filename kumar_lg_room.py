"""LG в мультиплеере: общая карта меток и роли на двоих.

Два игрока в одной смене:
  * «sweep»    — подметает метки (как раньше, 5 сек, награда за метку);
  * «conveyor» — работает на конвейере: жмёт «Грузить», 5 сек, награда за загрузку.
Каждую минуту мастер кричит «Меняйтесь местами!» и роли меняются местами.

Метки и позиции живут на сервере у комнаты. Экономику (награды, лимиты) считает
веб-слой, как в обычном LG.
"""
from __future__ import annotations

import random

# Те же точки, что на клиенте (x, y — центры зон карты LG).
LOCATIONS = [
    (90, 80, "Цех А"), (430, 70, "Склад"), (100, 280, "Коридор"),
    (420, 270, "Отгрузка"), (260, 70, "Офис"), (270, 290, "Столовая"),
    (180, 180, "Конвейер"), (350, 180, "Стеллажи"),
]
OPEN_SPOTS = 4
COOLDOWN = 4.5

MAP_W, MAP_H = 520, 360
ROLE_SWEEP = "sweep"
ROLE_CONVEYOR = "conveyor"
SWAP_SECONDS = 60            # мастер говорит «Меняйтесь местами!» раз в минуту
LOAD_SECONDS = 5.0           # длительность загрузки на конвейере (как подметание)
LOAD_REWARD = 50             # напасов за загрузку
CONVEYOR = (260.0, 170.0)    # метка конвейера (центр ленты)
CONVEYOR_RADIUS = 70.0


class LGRoomError(Exception):
    """Понятная пользователю ошибка."""


class LGRoom:
    def __init__(self, rng: random.Random | None = None):
        self.rng = rng or random.Random()
        self.spots: list[dict] = []
        self.next_id = 1
        self.scores: dict[int, int] = {}
        self.loads: dict[int, int] = {}
        self.last_ts: dict[int, float] = {}
        self.started_ts: float | None = None
        self.base_role: dict[int, str] = {}
        self.pos: dict[int, tuple[float, float]] = {}
        self.loading: dict[int, float] = {}
        self._refill()

    # ----- смена и роли ---------------------------------------------------
    def start(self, players: list[int], now: float) -> None:
        """Запускает смену: первый игрок подметает, второй работает на конвейере."""
        self.started_ts = now
        self.base_role = {}
        if players:
            self.base_role[players[0]] = ROLE_SWEEP
        if len(players) > 1:
            self.base_role[players[1]] = ROLE_CONVEYOR
        for uid in players:
            self.pos.setdefault(uid, (260.0, 180.0))

    def swaps(self, now: float) -> int:
        """Сколько раз мастер уже скомандовал «Меняйтесь местами!»."""
        if self.started_ts is None:
            return 0
        return max(0, int((now - self.started_ts) // SWAP_SECONDS))

    def role(self, uid: int, now: float) -> str | None:
        base = self.base_role.get(uid)
        if base is None:
            return None
        if self.swaps(now) % 2 == 0:
            return base
        return ROLE_CONVEYOR if base == ROLE_SWEEP else ROLE_SWEEP

    def _require_role(self, uid: int, now: float, want: str) -> None:
        if self.base_role and self.role(uid, now) != want:
            if want == ROLE_SWEEP:
                raise LGRoomError("Сейчас ты на конвейере. Подметает напарник.")
            raise LGRoomError("Сейчас ты подметаешь. Конвейер — у напарника.")

    # ----- метки ----------------------------------------------------------
    def _refill(self) -> None:
        used = {s["loc"] for s in self.spots}
        tries = 0
        while len(self.spots) < OPEN_SPOTS and tries < 60:
            tries += 1
            loc = self.rng.randrange(len(LOCATIONS))
            if loc in used:
                continue
            used.add(loc)
            x, y, name = LOCATIONS[loc]
            self.spots.append({
                "id": self.next_id, "loc": loc, "name": name,
                "x": round(x + (self.rng.random() - 0.5) * 50, 1),
                "y": round(y + (self.rng.random() - 0.5) * 36, 1),
            })
            self.next_id += 1

    def claim(self, uid: int, spot_id: int, now: float) -> dict:
        self._require_role(uid, now, ROLE_SWEEP)
        spot = next((s for s in self.spots if s["id"] == spot_id), None)
        if spot is None:
            raise LGRoomError("Эту метку уже подмели. Бери другую.")
        if uid in self.last_ts and now - self.last_ts[uid] < COOLDOWN:
            raise LGRoomError("Подожди немного перед следующей меткой.")
        self.spots.remove(spot)
        self.scores[uid] = self.scores.get(uid, 0) + 1
        self.last_ts[uid] = now
        self._refill()
        return spot

    # ----- позиции и конвейер ---------------------------------------------
    def move(self, uid: int, x: float, y: float) -> None:
        try:
            x, y = float(x), float(y)
        except (TypeError, ValueError):
            raise LGRoomError("Некорректные координаты.")
        if not (x == x and y == y):
            raise LGRoomError("Некорректные координаты.")
        self.pos[uid] = (min(max(x, 22.0), MAP_W - 22.0), min(max(y, 28.0), MAP_H - 28.0))

    def _near_conveyor(self, uid: int) -> bool:
        x, y = self.pos.get(uid, (-1e9, -1e9))
        return ((x - CONVEYOR[0]) ** 2 + (y - CONVEYOR[1]) ** 2) ** 0.5 <= CONVEYOR_RADIUS

    def load_start(self, uid: int, now: float) -> None:
        self._require_role(uid, now, ROLE_CONVEYOR)
        if not self._near_conveyor(uid):
            raise LGRoomError("Подойди к конвейеру.")
        self.loading[uid] = now

    def load_done(self, uid: int, now: float) -> int:
        self._require_role(uid, now, ROLE_CONVEYOR)
        started = self.loading.get(uid)
        if started is None:
            raise LGRoomError("Сначала нажми «Грузить» на конвейере.")
        if now - started < LOAD_SECONDS - 0.5:
            raise LGRoomError("Ещё грузим, подожди до конца.")
        if not self._near_conveyor(uid):
            self.loading.pop(uid, None)
            raise LGRoomError("Ты отошёл от конвейера. Груз не засчитан.")
        del self.loading[uid]
        self.loads[uid] = self.loads.get(uid, 0) + 1
        return LOAD_REWARD

    def state(self) -> dict:
        return {
            "spots": [dict(s) for s in self.spots],
            "scores": {str(k): v for k, v in self.scores.items()},
        }
