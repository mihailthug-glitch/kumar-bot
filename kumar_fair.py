"""Городская ярмарка Кумаргорода (этап 3).

Раз в неделю витрина из FAIR_PER_WEEK косметических предметов (выбор детерминированно по неделе).
Покупка за обычные напасы: списание через kumar_tx.debit (колбэк из вызывающего кода),
выручка уходит в казну города через единственную точку E._tre.
Цена зависит только от спроса на ПРОШЛОЙ неделе, поэтому в течение недели цена не прыгает.
Один предмет — одна покупка на игрока (навсегда).
"""
from __future__ import annotations

import hashlib

import kumar_evolution as E


class FairError(ValueError):
    pass


FAIR_PER_WEEK = 3
DEMAND_STEP = 0.05             # +5% к цене за каждую покупку на прошлой неделе
DEMAND_CAP = 20                # потолок спроса: +100% максимум
KEEP_WEEKS = 4

ITEMS = (
    {"id": "cap", "title": "Кепка «Кумар»", "emoji": "🧢", "base": 300},
    {"id": "scarf", "title": "Шарф городского стиля", "emoji": "🧣", "base": 450},
    {"id": "glasses", "title": "Очки-авиаторы", "emoji": "🕶️", "base": 600},
    {"id": "umbrella", "title": "Зонт с узором банка", "emoji": "☂️", "base": 350},
    {"id": "balloon", "title": "Воздушный шар мэрии", "emoji": "🎈", "base": 250},
    {"id": "skate", "title": "Скейт с гербом", "emoji": "🛹", "base": 800},
    {"id": "bike", "title": "Велосипед из парка", "emoji": "🚲", "base": 1200},
    {"id": "crown", "title": "Корона дня города", "emoji": "👑", "base": 2000},
)
_BY_ID = {i["id"]: i for i in ITEMS}


def _h(text: str) -> int:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest(), 16)


def _fair(st: dict) -> dict:
    return st.setdefault("fair", {"owned": {}, "sales": {}})


def week_of(now: float) -> int:
    return int(now // E.WEEK)


def showcase(week: int) -> list[dict]:
    """Витрина недели: FAIR_PER_WEEK предметов, порядок и выбор — по sha256 от недели."""
    order = sorted(ITEMS, key=lambda i: _h(f"fair{week}:{i['id']}"))
    return order[:FAIR_PER_WEEK]


def price(st: dict, item_id: str, week: int) -> int:
    base = _BY_ID[item_id]["base"]
    prev = int(_fair(st)["sales"].get(str(week - 1), {}).get(item_id, 0))
    return int(round(base * (1 + min(prev, DEMAND_CAP) * DEMAND_STEP)))


def buy(st: dict, uid: int, item_id: str, now: float, debit, req_id: str = "") -> dict:
    """debit(amount) списывает напасы у игрока или поднимает исключение (нет денег)."""
    week = week_of(now)
    on_sale = {i["id"] for i in showcase(week)}
    if str(item_id) not in on_sale:
        raise FairError("Этого предмета нет на витрине этой недели.")
    f = _fair(st)
    owned = f["owned"].setdefault(str(int(uid)), [])
    if item_id in owned:
        raise FairError("Этот предмет уже куплен — одна покупка на игрока.")
    p = price(st, item_id, week)
    debit(p)                                   # исключение = нет напасов, состояние не тронуто
    owned.append(item_id)
    sales = f["sales"].setdefault(str(week), {})
    sales[item_id] = int(sales.get(item_id, 0)) + 1
    E._tre(st, now, p, f"Ярмарка: {_BY_ID[item_id]['title']}")
    for k in list(f["sales"].keys()):
        if int(k) < week - KEEP_WEEKS:
            del f["sales"][k]
    return {"ok": True, "item": item_id, "price": p}


def view(st: dict, now: float, uid: int) -> dict:
    week = week_of(now)
    f = _fair(st)
    owned = set(f["owned"].get(str(int(uid)), []))
    items = []
    for it in showcase(week):
        items.append({"id": it["id"], "title": it["title"], "emoji": it["emoji"],
                      "price": price(st, it["id"], week), "owned": it["id"] in owned,
                      "sold_last_week": int(f["sales"].get(str(week - 1), {}).get(it["id"], 0))})
    return {"week": week, "ends": (week + 1) * E.WEEK, "items": items, "owned": sorted(owned)}
