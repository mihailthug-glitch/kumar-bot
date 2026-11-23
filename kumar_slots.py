"""SLOTS — игровой автомат раздела «Движ».

Серверная логика: барабаны, таблица выплат, RTP, раунд, история, достижения.
Результат выбирает сервер (secrets), клиент только показывает уже известный результат.
Ставки — напасы через kumar_tx, как у Crash и Mines. Фриспины — развлекательные, без выплат.
"""
from __future__ import annotations

import random
import secrets

from kumar_tx import debit, credit, TxError


class SlotsError(ValueError):
    pass


BET_MIN = 1
BET_MAX = 1_000_000
HISTORY_MAX = 20
REQ_MEMORY = 40
FREE_SPINS_PER_BONUS = 5
LUCKY_ODDS = 50                 # Lucky Spin: 1 раунд из 50, выплата ×2

# Символы: код, название, цвет, ранг редкости (для «самой редкой комбинации»)
SYMBOLS = {
    "cherry":     {"name": "Вишня",        "rank": 1},
    "lemon":      {"name": "Лимон",        "rank": 2},
    "grape":      {"name": "Виноград",     "rank": 3},
    "watermelon": {"name": "Арбуз",        "rank": 4},
    "bell":       {"name": "Колокольчик",  "rank": 5},
    "bar":        {"name": "BAR",          "rank": 6},
    "diamond":    {"name": "Алмаз",        "rank": 7},
    "star":       {"name": "Золотая звезда", "rank": 9},
    "seven":      {"name": "Семёрка",      "rank": 8},
    "bonus":      {"name": "Бонус",        "rank": 0},
}

# Состав барабана: 24 позиции. Все три барабана одинаковые по составу, порядок разный.
REEL_COUNTS = {
    "cherry": 6, "lemon": 4, "grape": 3, "watermelon": 3, "bell": 2,
    "bar": 2, "diamond": 1, "star": 1, "seven": 1, "bonus": 1,
}
REEL_LEN = sum(REEL_COUNTS.values())  # 24

# Выплаты за три одинаковых, множитель к ставке. Пара вишен — отдельная строка.
PAYTABLE = {
    "cherry": 9, "lemon": 18, "grape": 27, "watermelon": 36, "bell": 54,
    "bar": 90, "diamond": 180, "star": 360, "seven": 540,
}
PAIR_CHERRY = 3
BONUS_TRIPLE = "bonus"

# Особые названия комбинаций
SPECIAL = {"seven": "Джекпот 777", "star": "Golden Jackpot"}

_STRIPS = None


def strips() -> list[list[str]]:
    """Барабаны — детерминированно (порядок фиксирован сидом, виден всем и проверяем)."""
    global _STRIPS
    if _STRIPS is None:
        base = []
        for sym, n in REEL_COUNTS.items():
            base += [sym] * n
        out = []
        for r in range(3):
            order = base[:]
            random.Random(7000 + r).shuffle(order)
            out.append(order)
        _STRIPS = out
    return _STRIPS


def evaluate(reels: list[str], bet: int, lucky: bool) -> dict:
    """Чистая функция: по трём символам возвращает выплату. Никакой случайности здесь нет."""
    cnt = {}
    for s in reels:
        cnt[s] = cnt.get(s, 0) + 1
    kind, label, mult, rarity = "lose", "Без выигрыша", 0, 0
    bonus = cnt.get(BONUS_TRIPLE, 0) == 3
    top = [s for s in reels if s in PAYTABLE]
    if len(set(reels)) == 1 and reels[0] in PAYTABLE:
        sym = reels[0]
        mult = PAYTABLE[sym]
        kind = "triple"
        label = SPECIAL.get(sym, f"Три: {SYMBOLS[sym]['name']}")
        rarity = SYMBOLS[sym]["rank"]
    elif cnt.get("cherry", 0) == 2:
        mult = PAIR_CHERRY
        kind = "pair"
        label = "Две вишни"
        rarity = 0.5
    near = (not kind == "triple") and cnt.get("seven", 0) == 2
    payout = int(bet * mult) * (2 if lucky and mult else 1)
    if lucky and mult:
        label = f"Lucky Spin · {label}"
    return {
        "kind": kind, "label": label, "mult": mult * (2 if lucky and mult else 1),
        "payout": payout, "rarity": rarity, "bonus": bonus,
        "lucky": bool(lucky and mult), "near_miss": bool(near),
        "golden": reels == ["star", "star", "star"],
        "jackpot": reels == ["seven", "seven", "seven"],
    }


def exact_rtp() -> float:
    """Точный RTP перебором всех 24³ позиций (без Lucky Spin), плюс фактор Lucky Spin."""
    s = strips()
    total = 0.0
    n = REEL_LEN
    for a in range(n):
        for b in range(n):
            for c in range(n):
                r = [s[0][a], s[1][b], s[2][c]]
                total += evaluate(r, 1, False)["mult"]
    base = total / (n ** 3)
    return base * ((LUCKY_ODDS - 1) / LUCKY_ODDS + 2 / LUCKY_ODDS)


def _check_bet(econ: dict, bet) -> int:
    try:
        bet = int(bet)
    except (TypeError, ValueError):
        raise SlotsError("Некорректная ставка.")
    if bet < BET_MIN or bet > BET_MAX:
        raise SlotsError(f"Ставка от {BET_MIN} до {BET_MAX:,} напасов.".replace(",", " "))
    if int(econ.get("balance", 0)) < bet:
        raise SlotsError("Не хватает напасов на ставку.")
    return bet


def _st(econ: dict) -> dict:
    return econ.setdefault("slots", {"free": 0, "last": None, "hist": [], "req": [], "seen": [],
                                     "games": 0, "wins": 0, "triples": 0, "golden": 0,
                                     "jackpots": 0, "bonus": 0, "best_payout": 0, "rarest": 0,
                                     "best_mult": 0, "lucky": 0, "ach": []})


def spin(econ: dict, now: float, bet, req_id: str, picks: list[int] | None = None,
         lucky_roll: int | None = None) -> dict:
    st = _st(econ)
    req_id = str(req_id or "")[:64]
    if not req_id:
        raise SlotsError("Нет идентификатора спина.")
    if req_id in st["req"]:
        raise SlotsError("Этот спин уже обработан.")   # защита от повторной отправки
    free = st["free"] > 0
    if free:
        stake = 0
    else:
        stake = _check_bet(econ, bet)
    # Списание и выплата атомарны: всё в одной синхронной функции
    if stake:
        debit(econ, stake, reason="SLOTS: ставка", now=now)
    if picks is None:
        picks = [secrets.randbelow(REEL_LEN) for _ in range(3)]
    if lucky_roll is None:
        lucky_roll = secrets.randbelow(LUCKY_ODDS)
    s = strips()
    reels = [s[i][picks[i]] for i in range(3)]
    res = evaluate(reels, stake or 1, lucky_roll == 0) if not free else evaluate(reels, 1, False)
    payout = 0 if free else res["payout"]
    if payout:
        credit(econ, payout, reason=f"SLOTS: {res['label']}", now=now)
    if free:
        st["free"] -= 1
    if res["bonus"]:
        st["free"] += FREE_SPINS_PER_BONUS
        st["bonus"] += 1
    st["games"] += 1
    if res["kind"] != "lose":
        st["wins"] += 1
    if res["kind"] == "triple":
        st["triples"] += 1
    if res["golden"]:
        st["golden"] += 1
    if res["jackpot"]:
        st["jackpots"] += 1
    if res["lucky"]:
        st["lucky"] += 1
    st["best_payout"] = max(st["best_payout"], payout)
    st["best_mult"] = max(st["best_mult"], res["mult"])
    st["rarest"] = max(st["rarest"], res["rarity"] if res["kind"] == "triple" else 0)
    for sym in set(reels):
        if sym not in st["seen"]:
            st["seen"].append(sym)
    row = {"id": req_id[:12], "reels": reels, "picks": list(picks), "bet": stake, "payout": payout, "mult": res["mult"],
           "label": res["label"], "kind": res["kind"], "free": free, "lucky": res["lucky"],
           "golden": res["golden"], "bonus": res["bonus"], "near_miss": res["near_miss"],
           "ts": int(now)}
    st["hist"].append(row)
    if len(st["hist"]) > HISTORY_MAX:
        del st["hist"][:len(st["hist"]) - HISTORY_MAX]
    st["req"].append(req_id)
    if len(st["req"]) > REQ_MEMORY:
        del st["req"][:len(st["req"]) - REQ_MEMORY]
    st["last"] = row
    return {"row": row, "picks": picks, "free_left": st["free"], "stake": stake}


def view(econ: dict) -> dict:
    st = _st(econ)
    rank_name = {v["rank"]: k for k, v in SYMBOLS.items()}
    return {
        "bet_min": BET_MIN, "bet_max": min(BET_MAX, int(econ.get("balance", 0))),
        "strips": strips(), "symbols": {k: v["name"] for k, v in SYMBOLS.items()},
        "paytable": [{"sym": k, "name": SYMBOLS[k]["name"], "mult": v} for k, v in PAYTABLE.items()],
        "pair_cherry": PAIR_CHERRY, "free": st["free"],
        "last": st["last"], "history": list(reversed(st["hist"]))[:HISTORY_MAX],
        "stats": {"games": st["games"], "wins": st["wins"], "triples": st["triples"],
                  "golden": st["golden"], "jackpots": st["jackpots"], "bonus": st["bonus"],
                  "best_payout": st["best_payout"], "best_mult": st["best_mult"],
                  "rarest": rank_name.get(st["rarest"], "—") if st["rarest"] else "—",
                  "lucky": st["lucky"], "seen": len(st["seen"])},
    }


# ---------------------------------------------------------------- ДОСТИЖЕНИЯ

ACHIEVEMENTS = (
    ("slot_first", "🎰 Первое вращение", "Сделай первый спин", "games", 1),
    ("slot_10", "🔟 Десять барабанов", "Сделай 10 спинов", "games", 10),
    ("slot_50", "🎲 Полсотни", "Сделай 50 спинов", "games", 50),
    ("slot_100", "💯 Сотня", "Сделай 100 спинов", "games", 100),
    ("slot_triple", "🍒 Первая тройка", "Выиграй первую тройку", "triples", 1),
    ("slot_golden", "🌟 Первый Golden Jackpot", "Выпадет три золотые звезды", "golden", 1),
    ("slot_collector", "🧩 Коллекционер символов", "Увидеть все 10 символов, включая бонус", "seen", 10),
    ("slot_master", "👑 Мастер SLOTS", "Собери 10 троек", "triples", 10),
)


def _metric(st: dict, key: str) -> int:
    return len(st["seen"]) if key == "seen" else int(st.get(key, 0))


def achievements(econ: dict) -> list[dict]:
    st = _st(econ)
    out = []
    for aid, title, desc, key, target in ACHIEVEMENTS:
        v = _metric(st, key)
        out.append({"id": aid, "title": title, "desc": desc, "done": v >= target,
                    "progress": min(v, target), "target": target})
    return out


def new_achievements(econ: dict) -> list[str]:
    st = _st(econ)
    seen = set(st.get("ach") or [])
    fresh = [a for a in achievements(econ) if a["done"] and a["id"] not in seen]
    if fresh:
        st["ach"] = sorted(seen | {a["id"] for a in fresh})
    return [a["title"] for a in fresh]
