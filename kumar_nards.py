"""Длинные нарды: правила, ходы, бот, партия на двоих.

Чистая логика без Telegram и HTTP. Все ходы проверяет сервер.

Представление:
- Своя нумерация каждой стороны: точка p = 1..24, дом = 19..24, выход за 24.
- Абсолютная нумерация доски 1..24 (для отрисовки и для описания ходов клиенту).
  Белые: abs = p. Чёрные: abs = ((p + 11) % 24) + 1  (их старт p=1 лежит в abs 13).
- Шашка на точке, которую занимает соперник в количестве >= 2, ходить туда нельзя (блок).
- Одиночная шашка соперника выбивается: уходит на вход (bar), вход — кубиком d на точку d.
- Дубль = 4 хода. Обязательно использовать максимум возможных ходов.
- Выход: все 15 шашек в доме; точным кубиком или большим, если нет шашек дальше.
- Победа 1, «мars» (соперник не вывел ни одной) — ×2.
"""
from __future__ import annotations

import random

WHITE, BLACK = "white", "black"
OTHER = {WHITE: BLACK, BLACK: WHITE}
START = {1: 2, 12: 5, 17: 3, 19: 5}   # одинаково в собственной нумерации
HOME = 19
PER_PLAYER = 15


class NardsError(Exception):
    """Понятная пользователю ошибка."""


def _abs(player: str, p: int) -> int:
    return p if player == WHITE else ((p + 11) % 24) + 1


def _rel(player: str, a: int) -> int:
    return a if player == WHITE else ((a - 13) % 24) + 1


def new_game() -> dict:
    st = {
        "phase": "opening", "turn": None, "dice": [], "rolled": False,
        "opening": {WHITE: None, BLACK: None},
        "pts": {WHITE: [0] * 25, BLACK: [0] * 25},
        "bar": {WHITE: 0, BLACK: 0}, "off": {WHITE: 0, BLACK: 0},
        "winner": None, "mult": 1,
    }
    for p, n in START.items():
        st["pts"][WHITE][p] = n
        st["pts"][BLACK][p] = n
    return st


def clone(st: dict) -> dict:
    return {
        "phase": st["phase"], "turn": st["turn"], "dice": list(st["dice"]),
        "rolled": st["rolled"], "opening": dict(st["opening"]),
        "pts": {k: list(v) for k, v in st["pts"].items()},
        "bar": dict(st["bar"]), "off": dict(st["off"]),
        "winner": st["winner"], "mult": st["mult"],
    }


def total_checkers(st: dict, player: str) -> int:
    return sum(st["pts"][player]) + st["bar"][player] + st["off"][player]


# ----- ходы ----------------------------------------------------------------

def _can_land(st: dict, player: str, a: int) -> bool:
    opp = OTHER[player]
    return st["pts"][opp][_rel(opp, a)] < 2


def _can_bear_off(st: dict, player: str, p: int, d: int) -> bool:
    if st["bar"][player]:
        return False
    if any(st["pts"][player][q] for q in range(1, HOME)):
        return False
    if d == 25 - p:
        return True
    return not any(st["pts"][player][q] for q in range(1, p))


def _steps(st: dict, player: str, dice: list[int]) -> list[tuple]:
    out = []
    for d in sorted(set(dice)):
        if st["bar"][player]:
            if _can_land(st, player, _abs(player, d)):
                out.append(("bar", d))
            continue
        for p in range(1, 25):
            if not st["pts"][player][p]:
                continue
            t = p + d
            if t <= 24:
                if _can_land(st, player, _abs(player, t)):
                    out.append((p, d))
            elif _can_bear_off(st, player, p, d):
                out.append((p, d))
    return out


def _apply(st: dict, player: str, frm, d: int) -> None:
    opp = OTHER[player]
    if frm == "bar":
        st["bar"][player] -= 1
        t = d
    else:
        st["pts"][player][frm] -= 1
        t = frm + d
    if t > 24:
        st["off"][player] += 1
    else:
        q = _rel(opp, _abs(player, t))
        if st["pts"][opp][q] == 1:          # выбивание
            st["pts"][opp][q] = 0
            st["bar"][opp] += 1
        st["pts"][player][t] += 1
    st["dice"].remove(d)


def _max_depth(st: dict, player: str, dice: list[int]) -> int:
    if not dice:
        return 0
    best = 0
    for frm, d in _steps(st, player, dice):
        c = clone(st)
        _apply(c, player, frm, d)
        best = max(best, 1 + _max_depth(c, player, c["dice"]))
        if best == len(dice):
            break
    return best


def legal_steps(st: dict) -> list[dict]:
    """Ходы текущего игрока, которые ведут к максимальному использованию кубиков."""
    if st["phase"] != "play" or not st["rolled"] or st["winner"]:
        return []
    player = st["turn"]
    scored = []
    for frm, d in _steps(st, player, st["dice"]):
        c = clone(st)
        _apply(c, player, frm, d)
        scored.append((1 + _max_depth(c, player, c["dice"]), frm, d))
    if not scored:
        return []
    best = max(s[0] for s in scored)
    return [{"from": frm, "die": d} for depth, frm, d in scored if depth == best]


def describe(player: str, step: dict) -> tuple:
    """Ход в абсолютной нумерации: (откуда, куда). Откуда: 'bar' или точка; куда: точка или 'off'."""
    if step["from"] == "bar":
        frm, t = "bar", step["die"]
    else:
        frm, t = _abs(player, step["from"]), step["from"] + step["die"]
    to = "off" if t > 24 else _abs(player, t)
    return frm, to


def _check_winner(st: dict, player: str) -> None:
    if st["off"][player] == PER_PLAYER:
        st["winner"] = player
        st["phase"] = "over"
        st["mult"] = 2 if st["off"][OTHER[player]] == 0 else 1


def end_turn(st: dict) -> None:
    st["turn"] = OTHER[st["turn"]]
    st["rolled"] = False
    st["dice"] = []


def _settle(st: dict) -> None:
    """Если кубики кончились или ходов нет — передаём ход."""
    if st["winner"] or st["phase"] != "play" or not st["rolled"]:
        return
    if not st["dice"] or not legal_steps(st):
        end_turn(st)


def roll_opening(st: dict, player: str, rng: random.Random) -> str:
    if st["phase"] != "opening":
        raise NardsError("Бросок за начало уже сделан.")
    if st["opening"][player] is not None:
        raise NardsError("Ты уже бросил кубик.")
    st["opening"][player] = rng.randint(1, 6)
    w, b = st["opening"][WHITE], st["opening"][BLACK]
    if w is None or b is None:
        return "wait"
    if w == b:
        st["opening"] = {WHITE: None, BLACK: None}
        return "tie"
    first = WHITE if w > b else BLACK
    st.update(phase="play", turn=first, dice=[w, b], rolled=True)
    _settle(st)
    return "start"


def roll_dice(st: dict, player: str, rng: random.Random) -> tuple:
    if st["phase"] != "play" or st["winner"]:
        raise NardsError("Партия уже не идёт.")
    if st["turn"] != player:
        raise NardsError("Сейчас ход соперника.")
    if st["rolled"]:
        raise NardsError("Кубики уже брошены.")
    a, b = rng.randint(1, 6), rng.randint(1, 6)
    st["dice"] = [a] * 4 if a == b else [a, b]
    st["rolled"] = True
    _settle(st)
    return a, b


def move(st: dict, player: str, frm, to) -> dict:
    """Ход по абсолютным координатам: frm = 'bar' | точка, to = точка | 'off'."""
    if st["phase"] != "play" or st["winner"]:
        raise NardsError("Партия уже не идёт.")
    if st["turn"] != player or not st["rolled"]:
        raise NardsError("Сейчас не твой ход.")
    for step in legal_steps(st):
        if describe(player, step) == (frm, to):
            _apply(st, player, step["from"], step["die"])
            _check_winner(st, player)
            _settle(st)
            return step
    raise NardsError("Этот ход сейчас недоступен.")


def _score(st: dict, player: str) -> float:
    opp = OTHER[player]
    s = st["off"][player] * 30 + st["bar"][opp] * 8
    s += sum(p * n for p, n in enumerate(st["pts"][player]) if n)
    s -= sum(4 for p, n in enumerate(st["pts"][player]) if n == 1 and p)
    return s


def bot_play(st: dict, player: str, rng: random.Random) -> None:
    """Бот бросает кубики и делает жадные ходы, пока не передаст ход."""
    if st["turn"] != player or st["winner"] or st["phase"] != "play":
        return
    if not st["rolled"]:
        roll_dice(st, player, rng)
    while st["turn"] == player and st["rolled"] and not st["winner"]:
        steps = legal_steps(st)
        if not steps:
            break
        best = None
        for step in steps:
            c = clone(st)
            _apply(c, player, step["from"], step["die"])
            _check_winner(c, player)
            sc = _score(c, player) + rng.random() * 0.1
            if best is None or sc > best[0]:
                best = (sc, step)
        step = best[1]
        _apply(st, player, step["from"], step["die"])
        _check_winner(st, player)
        _settle(st)


def auto_bots(st: dict, seats: dict, rng: random.Random) -> None:
    """Прогоняет ходы бота, пока ход не у человека или партия не закончена."""
    for _ in range(8):
        if st["winner"]:
            return
        if st["phase"] == "opening":
            if seats.get(BLACK) == "bot" and st["opening"][BLACK] is None and st["opening"][WHITE] is not None:
                roll_opening(st, BLACK, rng)
                continue
            return
        turn = st["turn"]
        if seats.get(turn) == "bot":
            bot_play(st, turn, rng)
            continue
        return


# ----- партия (привязка к игрокам) ----------------------------------------

class NardsMatch:
    def __init__(self, seats: dict, rng: random.Random | None = None):
        self.seats = dict(seats)          # {'white': uid, 'black': uid | 'bot'}
        self.rng = rng or random.Random()
        self.st = new_game()
        self.last_ts = 0.0
        auto_bots(self.st, self.seats, self.rng)

    def seat_of(self, uid) -> str | None:
        for seat, owner in self.seats.items():
            if owner == uid:
                return seat
        return None

    def _seat(self, uid) -> str:
        seat = self.seat_of(uid)
        if not seat:
            raise NardsError("Ты не участник этой партии.")
        return seat

    def roll(self, uid) -> None:
        seat = self._seat(uid)
        if self.st["phase"] == "opening":
            roll_opening(self.st, seat, self.rng)
        else:
            roll_dice(self.st, seat, self.rng)
        auto_bots(self.st, self.seats, self.rng)

    def move(self, uid, frm, to) -> None:
        seat = self._seat(uid)
        move(self.st, seat, frm, to)
        auto_bots(self.st, self.seats, self.rng)

    def view(self, uid=None) -> dict:
        st = self.st
        seat = self.seat_of(uid)
        points = []
        for a in range(1, 25):
            w = st["pts"][WHITE][_rel(WHITE, a)]
            b = st["pts"][BLACK][_rel(BLACK, a)]
            if w:
                points.append({"owner": WHITE, "n": w})
            elif b:
                points.append({"owner": BLACK, "n": b})
            else:
                points.append(None)
        legal = []
        if seat and st["turn"] == seat and st["rolled"] and not st["winner"]:
            seen = set()
            for step in legal_steps(st):
                frm, to = describe(seat, step)
                if (frm, to) in seen:
                    continue
                seen.add((frm, to))
                legal.append({"from": frm, "to": to, "die": step["die"]})
        my_turn = bool(seat) and st["turn"] == seat
        can_roll = bool(seat) and not st["winner"] and (
            (st["phase"] == "opening" and st["opening"][seat] is None)
            or (st["phase"] == "play" and my_turn and not st["rolled"]))
        return {
            "phase": st["phase"], "turn": st["turn"], "dice": list(st["dice"]),
            "rolled": st["rolled"], "points": points,
            "bar": dict(st["bar"]), "off": dict(st["off"]),
            "opening": dict(st["opening"]), "winner": st["winner"], "mult": st["mult"],
            "seat": seat, "my_turn": my_turn, "can_roll": can_roll, "legal": legal,
            "players": {WHITE: self.seats.get(WHITE), BLACK: self.seats.get(BLACK)},
        }
