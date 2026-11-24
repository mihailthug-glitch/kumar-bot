"""Комнаты мультиплеера Кумара: коды входа, приглашения, список игроков.

Чистая логика без Telegram и HTTP — её можно тестировать отдельно.
Состояние живёт в памяти процесса (после перезапуска бота комнаты сбрасываются).
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass, field

GAMES = {"lg": "LG — Подметальщик", "warehouse": "Склад Кумара", "nards": "Нарды", "durak": "Дурак"}
MAX_PLAYERS = 2
GAME_CAPACITY = {"durak": 4}  # за столом дурака до 4 игроков, остальные игры на двоих
ROOM_IDLE_TTL = 2 * 3600      # комната без активности закрывается через 2 часа
INVITE_TTL = 10 * 60          # приглашение живёт 10 минут


def capacity(game: str) -> int:
    return GAME_CAPACITY.get(game, MAX_PLAYERS)


class RoomError(Exception):
    """Понятная пользователю ошибка (текст уходит в интерфейс)."""


@dataclass
class Room:
    code: str
    game: str
    host_id: int
    players: list[int] = field(default_factory=list)
    invites: dict[int, dict] = field(default_factory=dict)   # to_id -> {"from": uid, "ts": float}
    created_ts: float = 0.0
    touched_ts: float = 0.0


class RoomManager:
    def __init__(self, now=time.time, rng: random.Random | None = None):
        self._now = now
        self._rng = rng or random.Random()
        self.rooms: dict[str, Room] = {}
        self.user_room: dict[int, str] = {}

    # ----- служебное -------------------------------------------------------
    def _gc(self) -> None:
        now = self._now()
        for code, room in list(self.rooms.items()):
            if now - room.touched_ts > ROOM_IDLE_TTL:
                self._drop(code)
                continue
            for to_id, inv in list(room.invites.items()):
                if now - inv["ts"] > INVITE_TTL:
                    del room.invites[to_id]

    def _drop(self, code: str) -> None:
        room = self.rooms.pop(code, None)
        if room:
            for uid in room.players:
                if self.user_room.get(uid) == code:
                    del self.user_room[uid]

    def _new_code(self) -> str:
        for _ in range(100):
            code = f"{self._rng.randint(0, 999999):06d}"
            if code not in self.rooms:
                return code
        raise RoomError("Не удалось создать комнату, попробуй ещё раз.")

    def _touch(self, room: Room) -> None:
        room.touched_ts = self._now()

    def _get(self, code: str) -> Room:
        self._gc()
        room = self.rooms.get(str(code or "").strip())
        if not room:
            raise RoomError("Комната не найдена или уже закрыта.")
        return room

    # ----- публичные операции ----------------------------------------------
    def current(self, uid: int) -> Room | None:
        self._gc()
        code = self.user_room.get(uid)
        return self.rooms.get(code) if code else None

    def leave(self, uid: int) -> None:
        room = self.current(uid)
        if not room:
            return
        room.players = [p for p in room.players if p != uid]
        self.user_room.pop(uid, None)
        room.invites.pop(uid, None)
        if not room.players:
            self._drop(room.code)
            return
        if room.host_id == uid:
            room.host_id = room.players[0]
        self._touch(room)

    def create(self, uid: int, game: str) -> Room:
        if game not in GAMES:
            raise RoomError("Неизвестная игра.")
        self.leave(uid)
        now = self._now()
        room = Room(code=self._new_code(), game=game, host_id=uid, players=[uid],
                    created_ts=now, touched_ts=now)
        self.rooms[room.code] = room
        self.user_room[uid] = room.code
        return room

    def join(self, uid: int, code: str) -> Room:
        room = self._get(code)
        if uid in room.players:
            room.invites.pop(uid, None)
            return room
        if len(room.players) >= capacity(room.game):
            raise RoomError("В комнате уже нет свободных мест.")
        self.leave(uid)
        room.players.append(uid)
        room.invites.pop(uid, None)
        self.user_room[uid] = room.code
        self._touch(room)
        return room

    def invite(self, from_uid: int, to_uid: int) -> Room:
        if to_uid == from_uid:
            raise RoomError("Нельзя пригласить самого себя.")
        room = self.current(from_uid)
        if not room:
            raise RoomError("Сначала создай комнату.")
        if len(room.players) >= capacity(room.game):
            raise RoomError("В комнате уже нет свободных мест.")
        if to_uid in room.players:
            raise RoomError("Этот игрок уже в комнате.")
        if to_uid in self.user_room and self.user_room[to_uid] != room.code:
            raise RoomError("Игрок сейчас в другой комнате.")
        room.invites[to_uid] = {"from": from_uid, "ts": self._now()}
        self._touch(room)
        return room

    def invites_for(self, uid: int) -> list[dict]:
        self._gc()
        out = []
        for room in self.rooms.values():
            inv = room.invites.get(uid)
            if inv:
                out.append({"code": room.code, "game": room.game, "from": inv["from"],
                            "ts": inv["ts"]})
        return sorted(out, key=lambda x: -x["ts"])

    def accept(self, uid: int, code: str) -> Room:
        room = self._get(code)
        inv = room.invites.get(uid)
        if not inv:
            raise RoomError("Приглашение не найдено или истекло.")
        return self.join(uid, code)

    def decline(self, uid: int, code: str) -> None:
        room = self._get(code)
        room.invites.pop(uid, None)
