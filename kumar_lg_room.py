"""LG в мультиплеере: общая карта меток на двоих.

Метки живут на сервере у комнаты. Подметает тот, кто первым нажал «Подмести»
на метке; метка тут же пропадает у соперника и появляется новая.
Экономику (награда, дневной лимит) считает веб-слой, как в обычном LG.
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


class LGRoomError(Exception):
    """Понятная пользователю ошибка."""


class LGRoom:
    def __init__(self, rng: random.Random | None = None):
        self.rng = rng or random.Random()
        self.spots: list[dict] = []
        self.next_id = 1
        self.scores: dict[int, int] = {}
        self.last_ts: dict[int, float] = {}
        self._refill()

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

    def state(self) -> dict:
        return {
            "spots": [dict(s) for s in self.spots],
            "scores": {str(k): v for k, v in self.scores.items()},
        }
