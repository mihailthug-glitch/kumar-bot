"""Мини-игра «Розовая пантера»: раскопки нор и ломбард.

Вся логика (таймер, шансы, цены) на сервере: клиент только рисует и просит
«начать копать / забрать находку / продать». Состояние лежит в записи экономики
игрока (econ["panther"]) и сохраняется вместе с остальным прогрессом.
"""
from __future__ import annotations

import random

DIG_SECONDS = 7          # одна раскопка
DIG_SLACK = 0.6          # допуск на задержку сети при завершении
NAPAS_CHANCE = 0.40      # удачная находка -> напасы
ITEM_CHANCE = 0.15       # интересная вещь
NAPAS_REWARD = 100
HOLES = 8                # количество нор на карте (координаты рисует клиент)

# id -> (эмодзи, название, редкость, вес выпадения, цена в ломбарде)
# Вес — доля среди предметов (сумма 100). Минимальная цена вещи — 100 напасов.
ITEMS = {
    "wrapper":  ("🍬", "Фантик от конфеты", "Мусор",        16, 100),
    "cucumber": ("🥒", "Вялый огурец",      "Мусор",        14, 100),
    "rag":      ("🧽", "Тряпка",            "Мусор",        12, 120),
    "water":    ("🫗", "Бутыль воды",       "Обычное",      11, 150),
    "pickles":  ("🫙", "Банка огурцов",     "Обычное",       9, 220),
    "vodka":    ("🍾", "Пузырь водки",      "Обычное",       8, 300),
    "vest":     ("🦺", "Жилетка",           "Необычное",     7, 350),
    "lego":     ("🧱", "Лего",              "Необычное",     6, 450),
    "fan":      ("🌀", "Вентилятор",        "Редкое",        5, 600),
    "phone":    ("📱", "Мобила",            "Редкое",        4, 900),
    "garik":    ("🗿", "Гарик",             "Эпическое",     3, 1200),
    "projector": ("📽️", "Проектор",         "Эпическое",     3, 1500),
    "wing":     ("✈️", "Крыло самолёта",    "Легендарное",   2, 5000),
}
assert sum(v[3] for v in ITEMS.values()) == 100
assert all(v[4] >= 100 for v in ITEMS.values())


class PantherError(ValueError):
    pass


def _state(econ: dict) -> dict:
    st = econ.setdefault("panther", {})
    st.setdefault("dig_hole", -1)
    st.setdefault("dig_start", 0.0)
    st.setdefault("digs", 0)
    st.setdefault("finds", 0)        # удачные находки напасов
    st.setdefault("misses", 0)
    st.setdefault("items_found", 0)
    st.setdefault("sold_total", 0)
    st.setdefault("inv", {})
    return st


def catalog() -> list[dict]:
    return [{"id": k, "emoji": v[0], "name": v[1], "rarity": v[2], "price": v[4]} for k, v in ITEMS.items()]


def view(econ: dict, now: float) -> dict:
    st = _state(econ)
    digging = st["dig_hole"] >= 0
    inv = [{"id": k, "emoji": ITEMS[k][0], "name": ITEMS[k][1], "rarity": ITEMS[k][2],
            "price": ITEMS[k][4], "count": int(n)}
           for k, n in st["inv"].items() if k in ITEMS and int(n) > 0]
    inv.sort(key=lambda x: -x["price"])
    return {
        "holes": HOLES, "dig_seconds": DIG_SECONDS,
        "digging": digging, "dig_hole": int(st["dig_hole"]),
        "dig_left": max(0.0, st["dig_start"] + DIG_SECONDS - now) if digging else 0,
        "digs": int(st["digs"]), "finds": int(st["finds"]), "misses": int(st["misses"]),
        "items_found": int(st["items_found"]), "sold_total": int(st["sold_total"]),
        "inv": inv, "inv_value": sum(i["price"] * i["count"] for i in inv),
        "napas_chance": int(NAPAS_CHANCE * 100), "item_chance": int(ITEM_CHANCE * 100),
        "napas_reward": NAPAS_REWARD, "catalog": catalog(),
    }


def start_dig(econ: dict, now: float, hole) -> dict:
    st = _state(econ)
    if isinstance(hole, bool) or not isinstance(hole, int) or not (0 <= hole < HOLES):
        raise PantherError("Такой норы нет.")
    if st["dig_hole"] >= 0:
        raise PantherError("Ты уже копаешь.")
    st["dig_hole"], st["dig_start"] = hole, float(now)
    return {"msg": "⛏ Копаем…", "kind": "ok"}


def finish_dig(econ: dict, now: float, rng: random.Random | random = random) -> dict:
    """Забрать результат раскопки. Бросок делается здесь, только после таймера."""
    st = _state(econ)
    if st["dig_hole"] < 0:
        raise PantherError("Ты сейчас ничего не копаешь.")
    left = st["dig_start"] + DIG_SECONDS - DIG_SLACK - now
    if left > 0:
        raise PantherError(f"Ещё копать {int(left + DIG_SLACK + .999)} сек.")
    hole = st["dig_hole"]
    st["dig_hole"], st["dig_start"] = -1, 0.0
    st["digs"] += 1
    roll = rng.random()
    if roll < ITEM_CHANCE:
        ids = list(ITEMS)
        iid = rng.choices(ids, weights=[ITEMS[i][3] for i in ids], k=1)[0]
        st["inv"][iid] = int(st["inv"].get(iid, 0)) + 1
        st["items_found"] += 1
        e, name, rarity, _w, price = ITEMS[iid]
        return {"result": "item", "item": iid, "hole": hole, "kind": "win",
                "msg": f"{e} Нашёл: {name} ({rarity.lower()}). В ломбарде дадут {price} 🚬"}
    if roll < ITEM_CHANCE + NAPAS_CHANCE:
        econ["balance"] = max(0, int(econ.get("balance", 0))) + NAPAS_REWARD
        st["finds"] += 1
        return {"result": "napas", "hole": hole, "kind": "win",
                "msg": f"💰 Находка! +{NAPAS_REWARD} напасов"}
    st["misses"] += 1
    return {"result": "nothing", "hole": hole, "kind": "ok", "msg": "🕳 Ненаход."}


def sell(econ: dict, item, count) -> dict:
    st = _state(econ)
    if item not in ITEMS:
        raise PantherError("Такой вещи нет.")
    have = int(st["inv"].get(item, 0))
    if have <= 0:
        raise PantherError("У тебя нет такой вещи.")
    if count == "all":
        qty = have
    elif isinstance(count, int) and not isinstance(count, bool) and count >= 1:
        qty = min(count, have)
    else:
        raise PantherError("Неверное количество.")
    total = ITEMS[item][4] * qty
    st["inv"][item] = have - qty
    if st["inv"][item] <= 0:
        del st["inv"][item]
    econ["balance"] = max(0, int(econ.get("balance", 0))) + total
    st["sold_total"] += total
    e, name = ITEMS[item][0], ITEMS[item][1]
    return {"msg": f"🏦 Ломбард: {e} {name} ×{qty} → +{total} напасов", "kind": "win", "total": total}


def sell_all(econ: dict) -> dict:
    st = _state(econ)
    total = qty = 0
    for iid, n in list(st["inv"].items()):
        n = int(n)
        if iid in ITEMS and n > 0:
            total += ITEMS[iid][4] * n
            qty += n
    if not qty:
        raise PantherError("Продавать нечего.")
    st["inv"] = {}
    econ["balance"] = max(0, int(econ.get("balance", 0))) + total
    st["sold_total"] += total
    return {"msg": f"🏦 Ломбард: продано вещей {qty} → +{total} напасов", "kind": "win", "total": total}


def act(econ: dict, now: float, body: dict, rng=random) -> dict:
    action = str(body.get("action") or "")
    if action == "start":
        return start_dig(econ, now, body.get("hole"))
    if action == "finish":
        return finish_dig(econ, now, rng)
    if action == "sell":
        return sell(econ, str(body.get("item") or ""), body.get("count", 1))
    if action == "sell_all":
        return sell_all(econ)
    raise PantherError("Неизвестное действие.")
