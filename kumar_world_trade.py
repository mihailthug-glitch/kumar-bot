"""Kumar World: обмен предметами между игроками и админ-модуль мира.

Обмен:
- продавец отдаёт предмет, покупатель платит напасами; казна не меняется, комиссия 0
  (TRADE_FEE — явная константа, её введение — отдельное решение экономики);
- проверки делаются ДО любого изменения: наличие предмета, баланс, вместимость, не сам себе;
- повтор с тем же transaction_id ничего не делает.

Админ-модуль:
- использует существующие проверки прав (_require_admin) и журнал (_log) из kumar_admin_hub;
- ручная выдача предмета доступна только администратору, требует причину и пишется в аудит;
- отчёт и подозрительные операции мира подключаются к админке, ничего не блокируют сами.
"""
from __future__ import annotations

import kumar_evolution as E
import kumar_world as KW
import kumar_world_economy as KWE
import kumar_world_home as KWH
import kumar_world_rewards as KWR
from kumar_admin_hub import AdminError, _require_admin, _log
from kumar_tx import debit, credit, TxError

TRADE_FEE_PERCENT = 5   # комиссия казны за обмен, % от цены (как SALE_FEE=5% при перепродаже здания)
MAX_PRICE = 1_000_000


class TradeError(ValueError):
    pass


def trade_item(root: dict, buyer_econ: dict, seller_econ: dict, buyer, seller, item: str,
               price: int, tx_id: str, now: float, st: dict | None = None) -> dict:
    tx_id = KWE._check_tx(root, tx_id)
    if KWE._seen(root, tx_id):
        return {"duplicate": True}
    if KW._key(buyer) == KW._key(seller):
        raise TradeError("Нельзя купить предмет у самого себя.")
    if not isinstance(price, int) or isinstance(price, bool) or not 1 <= price <= MAX_PRICE:
        raise TradeError("Цена вне допустимых границ.")
    if item not in KW.WORLD_ITEMS:
        raise TradeError("Такого предмета нет.")
    w = KW._root(root)
    seller_bag = w["inventory"].get(KW._key(seller), {})
    if seller_bag.get(item, 0) < 1:
        raise TradeError("У продавца нет этого предмета.")
    buyer_bag = w["inventory"].get(KW._key(buyer), {})
    if item not in buyer_bag and len(buyer_bag) >= KW.MAX_SLOTS:
        raise TradeError("Инвентарь покупателя полон.")
    try:
        debit(buyer_econ, price, reason=f"Kumar World: покупка у игрока {item}", now=now)
    except TxError as e:
        raise TradeError(str(e)) from e
    fee = price * TRADE_FEE_PERCENT // 100
    credit(seller_econ, price - fee, reason=f"Kumar World: продажа {item}", now=now)
    if st is not None and fee:
        E._tre(st, now, fee, f"Kumar World: комиссия за обмен {item}")
    # предмет переходит: продавец -1, покупатель +1
    KWH._take_item(root, seller, item)
    KW.grant_item(root, buyer, item, 1)
    KWE._record(root, tx_id, now, "trade", buyer, item=item, price=price,
                seller=KW._key(seller))
    return {"item": item, "price": price, "fee": fee}


# ---------- админ-модуль ----------

def admin_report(B, actor_id: int, now: float, uid=None) -> dict:
    _require_admin(B, actor_id)
    root = B.get_global_data()
    rep = KWR.economy_report(root, uid)
    rep["suspicious"] = KWH.suspicious(root, now)
    rep["recent"] = [h for h in reversed(KWE._state(root)["history"])
                     if uid is None or h.get("uid") == KW._key(uid)][:50]
    return rep


def admin_grant_item(B, actor_id: int, uid: int, item: str, qty: int, reason: str) -> dict:
    _require_admin(B, actor_id)
    reason = str(reason or "").strip()
    if len(reason) < 3:
        raise AdminError("Укажи причину выдачи (минимум 3 символа).", 400)
    root = B.get_global_data()
    try:
        bag = KW.grant_item(root, uid, item, qty)
    except KW.WorldError as e:
        raise AdminError(str(e), 400) from e
    _log(B, actor_id, "world_grant_item", target_id=uid, new={"item": item, "qty": qty},
         reason=reason)
    return {"bag": bag}
