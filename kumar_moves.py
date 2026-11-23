"""Crash и Mines — серверная логика раундов раздела «Движ».

Все решения принимает сервер: точка краша и позиции мин генерируются здесь и никогда
не отдаются клиенту до конца раунда. Состояние раунда лежит в экономике игрока, поэтому
переживает обновление Mini App и перезапуск бота. Списания и начисления идут через kumar_tx.
Функции синхронные и не делают await между чтением и записью, поэтому каждая операция атомарна.
"""
from __future__ import annotations

import math
import secrets
import random

from kumar_tx import debit, credit, TxError


class MoveError(ValueError):
    pass


HISTORY_MAX = 20
BET_MIN = 1
BET_MAX = 1_000_000

# Crash: вероятность дожить до множителя x равна CRASH_EDGE / x (house edge 1%)
CRASH_EDGE = 0.99
CRASH_RATE = math.log(2) / 10.0      # рост: ×2 за 10 секунд
CRASH_CAP = 1000.0

# Mines: поле 5×5, множитель = EDGE / P(все k клеток безопасны), P = C(25-m,k)/C(25,k)
MINES_CELLS = 25
MINES_EDGE = 0.97
MINES_COUNTS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 20, 24)


def _floor2(x: float) -> float:
    return math.floor(x * 100 + 1e-9) / 100


def _check_bet(econ: dict, bet) -> int:
    try:
        bet = int(bet)
    except (TypeError, ValueError):
        raise MoveError("Некорректная ставка.")
    if bet < BET_MIN or bet > BET_MAX:
        raise MoveError(f"Ставка от {BET_MIN} до {BET_MAX:,} напасов.".replace(",", " "))
    if int(econ.get("balance", 0)) < bet:
        raise MoveError("Не хватает напасов на ставку.")
    return bet


def _stats(econ: dict, key: str) -> dict:
    return econ.setdefault(key, {"games": 0, "wins": 0, "losses": 0, "best": 0.0, "best_safe": 0})


def _push_history(econ: dict, key: str, row: dict) -> None:
    hist = econ.setdefault(key, [])
    hist.append(row)
    if len(hist) > HISTORY_MAX:
        del hist[:len(hist) - HISTORY_MAX]


# ---------------------------------------------------------------- CRASH

def crash_point(roll: float) -> float:
    """Точка краша из равномерного roll в [0, 1). P(точка >= x) = CRASH_EDGE / x."""
    x = max(1.0, CRASH_EDGE / (1.0 - roll))
    return min(CRASH_CAP, _floor2(x))


def crash_multiplier(elapsed_s: float) -> float:
    return _floor2(math.exp(CRASH_RATE * max(0.0, elapsed_s)))


AUTO_MIN = 1.01
AUTO_MAX = 100.0


def _auto_value(auto) -> float | None:
    """Авто-вывод: None (выключен) или множитель от AUTO_MIN до AUTO_MAX."""
    if auto in (None, "", 0, "0"):
        return None
    try:
        v = float(str(auto).replace(",", "."))
    except (TypeError, ValueError):
        raise MoveError("Некорректный авто-вывод.")
    if not (AUTO_MIN <= v <= AUTO_MAX):
        raise MoveError(f"Авто-вывод от ×{AUTO_MIN:.2f} до ×{AUTO_MAX:.0f}.")
    return _floor2(v)


def _crash_finish(econ: dict, now: float, rnd: dict, won: bool, mult: float, payout: int, auto: bool = False) -> None:
    st = _stats(econ, "crash_stats")
    st["games"] += 1
    if won:
        st["wins"] += 1
        st["best"] = max(float(st.get("best", 0)), mult)
    else:
        st["losses"] += 1
    row = {"id": rnd["id"], "bet": rnd["bet"], "mult": mult, "won": won, "payout": payout,
           "ts": int(now), "auto": bool(auto)}
    _push_history(econ, "crash_hist", row)
    econ["crash_last"] = dict(row, crash=rnd["crash"])
    econ["crash_round"] = None


def _crash_settle_if_due(econ: dict, now: float) -> bool:
    rnd = econ.get("crash_round")
    if not rnd:
        return False
    e = now - rnd["start"]
    auto = rnd.get("auto")
    if auto and auto < rnd["crash"] and crash_multiplier(e) >= auto:
        # авто-вывод сработал раньше взрыва: выплачиваем по заявленному множителю
        payout = int(math.floor(rnd["bet"] * auto + 1e-9))
        credit(econ, payout, reason="Crash: авто-вывод", now=now)
        _crash_finish(econ, now, rnd, won=True, mult=auto, payout=payout, auto=True)
        return True
    if crash_multiplier(e) >= rnd["crash"]:
        _crash_finish(econ, now, rnd, won=False, mult=rnd["crash"], payout=0)
        return True
    return False


def crash_due(rnd: dict) -> float:
    """Момент, когда раунд закроется на сервере: взрыв или авто-вывод, что раньше."""
    t = math.log(rnd["crash"]) / CRASH_RATE
    auto = rnd.get("auto")
    if auto and auto < rnd["crash"]:
        t = min(t, math.log(auto) / CRASH_RATE)
    return rnd["start"] + t


def crash_view(econ: dict, now: float) -> dict:
    _crash_settle_if_due(econ, now)
    rnd = econ.get("crash_round")
    base = {
        "bet_min": BET_MIN, "bet_max": min(BET_MAX, int(econ.get("balance", 0))),
        "stats": _stats(econ, "crash_stats"),
        "history": list(econ.get("crash_hist", []))[-HISTORY_MAX:][::-1],
    }
    if rnd:
        base.update({"active": True, "id": rnd["id"], "bet": rnd["bet"], "start": rnd["start"],
                     "auto": rnd.get("auto"),
                     "server_now": now, "mult": crash_multiplier(now - rnd["start"]),
                     "payout": int(math.floor(rnd["bet"] * crash_multiplier(now - rnd["start"]) + 1e-9))})
    else:
        base.update({"active": False, "last": econ.get("crash_last")})
    return base


def crash_start(econ: dict, now: float, bet, roll: float | None = None, auto=None) -> dict:
    _crash_settle_if_due(econ, now)
    if econ.get("crash_round"):
        raise MoveError("Раунд ещё идёт: сначала забери выигрыш.")
    bet = _check_bet(econ, bet)
    auto_v = _auto_value(auto)          # проверяем всё до списания
    debit(econ, bet, reason="Crash: ставка", now=now)
    if roll is None:
        roll = secrets.randbelow(10**9) / 10**9
    econ["crash_round"] = {"id": secrets.token_hex(8), "bet": bet, "start": now,
                           "crash": crash_point(roll), "auto": auto_v}
    return crash_view(econ, now)


def crash_cashout(econ: dict, now: float, round_id: str) -> dict:
    if _crash_settle_if_due(econ, now):
        last = econ.get("crash_last") or {}
        raise MoveError("Авто-вывод уже сработал." if last.get("auto") else "Ракета уже взорвалась.")
    rnd = econ.get("crash_round")
    if not rnd:
        raise MoveError("Нет активного раунда.")
    if str(round_id) != rnd["id"]:
        raise MoveError("Раунд уже завершён.")
    mult = crash_multiplier(now - rnd["start"])
    payout = int(math.floor(rnd["bet"] * mult + 1e-9))
    credit(econ, payout, reason="Crash: выигрыш", now=now)
    _crash_finish(econ, now, rnd, won=True, mult=mult, payout=payout)
    return crash_view(econ, now)


# ---------------------------------------------------------------- MINES

def mines_mult(count: int, k: int) -> float:
    if k <= 0:
        return 1.0
    safe = MINES_CELLS - count
    if k > safe:
        raise MoveError("Таких клеток не бывает.")
    return _floor2(MINES_EDGE * math.comb(MINES_CELLS, k) / math.comb(safe, k))


def _mines_finish(econ: dict, now: float, rnd: dict, won: bool, mult: float, payout: int) -> None:
    st = _stats(econ, "mines_stats")
    st["games"] += 1
    if won:
        st["wins"] += 1
        st["best"] = max(float(st.get("best", 0)), mult)
        st["best_safe"] = max(int(st.get("best_safe", 0)), len(rnd["opened"]))
    else:
        st["losses"] += 1
    row = {"id": rnd["id"], "bet": rnd["bet"], "count": rnd["count"], "opened": len(rnd["opened"]),
           "mult": mult, "won": won, "payout": payout, "ts": int(now)}
    _push_history(econ, "mines_hist", row)
    econ["mines_last"] = dict(row, mines=rnd["mines"], cells=list(rnd["opened"]))
    econ["mines_round"] = None


def mines_view(econ: dict, now: float | None = None) -> dict:
    rnd = econ.get("mines_round")
    base = {
        "cells": MINES_CELLS, "counts": list(MINES_COUNTS),
        "stats": _stats(econ, "mines_stats"),
        "history": list(econ.get("mines_hist", []))[-HISTORY_MAX:][::-1],
    }
    if rnd:
        k = len(rnd["opened"])
        safe_left = MINES_CELLS - rnd["count"] - k
        base.update({
            "active": True, "id": rnd["id"], "bet": rnd["bet"], "count": rnd["count"],
            "opened": list(rnd["opened"]), "mult": mines_mult(rnd["count"], k),
            "next_mult": mines_mult(rnd["count"], k + 1) if safe_left > 0 else None,
            "payout": int(math.floor(rnd["bet"] * mines_mult(rnd["count"], k) + 1e-9)),
        })
    else:
        base.update({"active": False, "last": econ.get("mines_last")})
    return base


def mines_start(econ: dict, now: float, bet, count, rng=None) -> dict:
    if econ.get("mines_round"):
        raise MoveError("Раунд ещё идёт: открой клетку или забери выигрыш.")
    try:
        count = int(count)
    except (TypeError, ValueError):
        raise MoveError("Некорректное число мин.")
    if count not in MINES_COUNTS:
        raise MoveError("Выбери число мин из списка.")
    bet = _check_bet(econ, bet)
    debit(econ, bet, reason="Mines: ставка", now=now)
    rng = rng or secrets.SystemRandom()
    mines = sorted(rng.sample(range(MINES_CELLS), count))
    econ["mines_round"] = {"id": secrets.token_hex(8), "bet": bet, "count": count,
                           "mines": mines, "opened": [], "start": now}
    return mines_view(econ, now)


def _mines_active(econ: dict, round_id) -> dict:
    rnd = econ.get("mines_round")
    if not rnd:
        raise MoveError("Нет активного раунда.")
    if str(round_id) != rnd["id"]:
        raise MoveError("Раунд уже завершён.")
    return rnd


def mines_open(econ: dict, now: float, round_id, cell) -> dict:
    rnd = _mines_active(econ, round_id)
    try:
        cell = int(cell)
    except (TypeError, ValueError):
        raise MoveError("Некорректная клетка.")
    if not (0 <= cell < MINES_CELLS):
        raise MoveError("Некорректная клетка.")
    if cell in rnd["opened"]:
        raise MoveError("Эта клетка уже открыта.")
    if cell in rnd["mines"]:
        _mines_finish(econ, now, rnd, won=False, mult=0.0, payout=0)
        return mines_view(econ, now)
    rnd["opened"].append(cell)
    if len(rnd["opened"]) == MINES_CELLS - rnd["count"]:
        return _mines_payout(econ, now, rnd)
    return mines_view(econ, now)


def _mines_payout(econ: dict, now: float, rnd: dict) -> dict:
    k = len(rnd["opened"])
    mult = mines_mult(rnd["count"], k)
    payout = int(math.floor(rnd["bet"] * mult + 1e-9))
    credit(econ, payout, reason="Mines: выигрыш", now=now)
    _mines_finish(econ, now, rnd, won=True, mult=mult, payout=payout)
    return mines_view(econ, now)


def mines_cashout(econ: dict, now: float, round_id) -> dict:
    rnd = _mines_active(econ, round_id)
    if not rnd["opened"]:
        raise MoveError("Открой хотя бы одну клетку, чтобы забрать выигрыш.")
    return _mines_payout(econ, now, rnd)


def mines_cancel(econ: dict, now: float, round_id) -> dict:
    rnd = _mines_active(econ, round_id)
    if rnd["opened"]:
        raise MoveError("Раунд уже начат. Его можно только завершить.")
    credit(econ, rnd["bet"], reason="Mines: отмена раунда", now=now)
    econ["mines_round"] = None
    return mines_view(econ, now)


# ---------------------------------------------------------------- ДОСТИЖЕНИЯ И СТАТИСТИКА

# Достижения вычисляются из состояния игрока, отдельно не хранятся.
# Награды косметические: без напасов и без реальной ценности.
ACHIEVEMENTS = (
    ("first_game", "🎮 Первая игра", "Сыграй любой раунд Crash или Mines", "games", 1),
    ("first_win", "🏆 Первый успех", "Выиграй любой раунд", "wins", 1),
    ("games_10", "🔟 Ветеран", "Сыграй 10 раундов", "games", 10),
    ("games_50", "🎯 Завсегдатай", "Сыграй 50 раундов", "games", 50),
    ("games_100", "💯 Легенда зала", "Сыграй 100 раундов", "games", 100),
    ("crash_x5", "🚀 Пять иксов", "В Crash забери ×5", "crash_best", 5),
    ("crash_x10", "🌌 Десять иксов", "В Crash забери ×10", "crash_best", 10),
    ("mines_master", "💎 Мастер Mines", "В Mines открой 10 безопасных клеток за раунд", "mines_best_safe", 10),
    ("crash_king", "👑 Король Crash", "Выиграй 25 раундов Crash", "crash_wins", 25),
)


def _metrics(econ: dict) -> dict:
    c = _stats(econ, "crash_stats")
    m = _stats(econ, "mines_stats")
    return {
        "games": int(c["games"]) + int(m["games"]),
        "wins": int(c["wins"]) + int(m["wins"]),
        "crash_wins": int(c["wins"]),
        "crash_best": float(c.get("best", 0)),
        "mines_best_safe": int(m.get("best_safe", 0)),
    }


def achievements(econ: dict) -> list[dict]:
    met = _metrics(econ)
    out = []
    for aid, title, desc, key, target in ACHIEVEMENTS:
        value = met[key]
        out.append({"id": aid, "title": title, "desc": desc,
                    "done": value >= target,
                    "progress": min(value, target), "target": target})
    return out


def new_achievements(econ: dict) -> list[str]:
    """Достижения, которые открылись с прошлой проверки. Возвращает названия и запоминает их."""
    seen = set(econ.get("moves_ach") or [])
    fresh = [a for a in achievements(econ) if a["done"] and a["id"] not in seen]
    if fresh:
        econ["moves_ach"] = sorted(seen | {a["id"] for a in fresh})
    return [a["title"] for a in fresh]


def stats_summary(econ: dict) -> dict:
    c = _stats(econ, "crash_stats")
    m = _stats(econ, "mines_stats")
    rows = [dict(r, game="crash") for r in econ.get("crash_hist", [])]
    rows += [dict(r, game="mines") for r in econ.get("mines_hist", [])]
    rows.sort(key=lambda r: r.get("ts", 0), reverse=True)
    last = [{"game": r["game"], "won": bool(r["won"]), "mult": float(r.get("mult", 0)),
             "payout": int(r.get("payout", 0)), "ts": int(r.get("ts", 0))} for r in rows[:5]]
    return {
        "games": int(c["games"]) + int(m["games"]),
        "wins": int(c["wins"]) + int(m["wins"]),
        "losses": int(c["losses"]) + int(m["losses"]),
        "crash": {"games": int(c["games"]), "wins": int(c["wins"]), "best": float(c.get("best", 0))},
        "mines": {"games": int(m["games"]), "wins": int(m["wins"]), "best_safe": int(m.get("best_safe", 0))},
        "last": last,
    }
