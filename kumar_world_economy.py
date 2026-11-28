"""Kumar World: покупки за напасы (предметы и дома).

Правила:
- оплата в существующих напасах игрока (kumar_tx.debit), отдельной валюты нет;
- выручка идёт в казну Кумаргорода через единственную точку казны E._tre;
- все проверки делаются ДО списания; если списание не прошло, ничего не меняется;
- каждая покупка имеет transaction_id, повтор с тем же id не списывает деньги второй раз;
- операции пишутся в историю (root["kumar_world"]["history"]).

Выдача предметов и домов из наград и событий сюда не входит: она идёт через
kumar_world.grant_item / grant_home и не трогает казну.
"""
from __future__ import annotations

import kumar_evolution as E
import kumar_world as KW
from kumar_tx import debit, TxError

TX_KEEP = 20000
HISTORY_KEEP = 500
MAX_TX_ID = 64

# Цены предметов Kumar World. Привязаны к шкале магазина игры (kumar_economy / SHOP_ITEMS):
#   бита 500, булик 1000, кроссовки 2500, фонарик 6500.
#   Декор — как бита/булик, предметы с эффектом — как кроссовки.
#   Для ориентира: владелец small-здания получает ~18 напасов/ч, так что 600 ≈ 33 ч дохода.
# Подробный расчёт: ECONOMY-CALIBRATION.md. Значения предварительные до решения владельца.
ITEM_PRICES = {
    "kw_key": 300,          # ключ от подъезда: дешевле биты, как мелкий расходник
    "kw_map": 600,          # карта района: около биты
    "kw_bike": 2500,        # велосипед: уровень кроссовок
    "kw_furn_lamp": 1000,   # торшер: уровень булика
    "kw_furn_sofa": 2500,   # диван: уровень кроссовок
}


class WorldEconomyError(ValueError):
    pass


def _state(root: dict) -> dict:
    w = KW._root(root)
    w.setdefault("txs", [])
    w.setdefault("history", [])
    return w


def _check_tx(root: dict, tx_id: str) -> str:
    tx_id = str(tx_id or "")
    if not tx_id or len(tx_id) > MAX_TX_ID:
        raise WorldEconomyError("Нет идентификатора операции.")
    return tx_id


def _tx_key(tx_id: str, uid, kind: str) -> str:
    return f"{KW._key(uid)}:{kind}:{tx_id}"


def _seen(root: dict, tx_id: str, uid=None, kind: str | None = None) -> bool:
    txs = _state(root)["txs"]
    # Raw IDs are legacy entries from previous releases. Keep honoring them during rollout;
    # new entries are scoped by player and operation type to avoid cross-player collisions.
    if tx_id in txs:
        return True
    return uid is not None and kind is not None and _tx_key(tx_id, uid, kind) in txs


def _record(root: dict, tx_id: str, now: float, kind: str, uid, **extra) -> None:
    w = _state(root)
    w["txs"].append(_tx_key(tx_id, uid, kind))
    del w["txs"][:-TX_KEEP]
    w["history"].append({"ts": int(now), "tx": tx_id, "kind": kind, "uid": str(int(uid)), **extra})
    del w["history"][:-HISTORY_KEEP]


def _pay(econ: dict, price: int, reason: str, now: float) -> None:
    try:
        debit(econ, price, reason=reason, now=now)
    except TxError as e:
        raise WorldEconomyError(str(e)) from e


def _to_treasury(st: dict, now: float, price: int, reason: str) -> None:
    E._tre(st, now, price, reason)


def home_price(st: dict, bid: str) -> int:
    """Цена дома = цена покупки здания по той же формуле, что у города (с учётом админского множителя)."""
    return E.purchase_price(bid, int(st["buildings"][bid]["level"]), E.cost_mult(st, bid))


def buy_item(root: dict, st: dict, econ: dict, uid, item: str, tx_id: str, now: float) -> dict:
    tx_id = _check_tx(root, tx_id)
    if _seen(root, tx_id, uid, "item_buy"):
        return {"duplicate": True}
    if item not in KW.WORLD_ITEMS or item not in ITEM_PRICES:
        raise WorldEconomyError("Такого предмета нет в магазине Kumar World.")
    price = ITEM_PRICES[item]
    # проверки вместимости до списания: если места нет, деньги не списываются
    bag = KW._root(root)["inventory"].get(KW._key(uid), {})
    if item not in bag and len(bag) >= KW.MAX_SLOTS:
        raise WorldEconomyError("Инвентарь полон.")
    _pay(econ, price, f"Kumar World: {item}", now)
    try:
        KW.grant_item(root, uid, item, 1)
    except KW.WorldError as e:  # не должно случиться после проверки, но если случилось — возвращаем деньги
        from kumar_tx import credit
        credit(econ, price, reason=f"Возврат: Kumar World {item}", now=now)
        raise WorldEconomyError(str(e)) from e
    _to_treasury(st, now, price, f"Kumar World: покупка {item}")
    _record(root, tx_id, now, "item_buy", uid, item=item, price=price)
    return {"item": item, "price": price}


def buy_home(root: dict, st: dict, econ: dict, uid, place: str, tx_id: str, now: float) -> dict:
    tx_id = _check_tx(root, tx_id)
    if _seen(root, tx_id, uid, "home_buy"):
        return {"duplicate": True}
    place = str(place or "")
    if place not in st["buildings"]:
        raise WorldEconomyError("Такого здания нет в городе.")
    b = st["buildings"][place]
    if int(b.get("level", 0)) <= 0:
        raise WorldEconomyError("Здание разрушено, дом здесь купить нельзя.")
    if b.get("disabled"):
        raise WorldEconomyError("Здание сейчас отключено администрацией города.")
    w = KW._root(root)
    if KW._key(uid) in w["homes"]:
        raise WorldEconomyError("У тебя уже есть дом.")
    if place in w["homes"].values():
        raise WorldEconomyError("Это здание уже занято другим домом.")
    price = home_price(st, place)
    _pay(econ, price, f"Kumar World: дом {place}", now)
    KW.grant_home(root, uid, place, {place: {"level": b["level"]}})
    _to_treasury(st, now, price, f"Kumar World: покупка дома {place}")
    _record(root, tx_id, now, "home_buy", uid, place=place, price=price)
    return {"place": place, "price": price}
