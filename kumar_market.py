"""Kumar Market и Kumar Wallet: цифровые товары за Napas.

Баланс — единственный: ``get_user_economy(uid)["balance"]`` (тот же, что в Telegram-боте и игре).
Новой валюты и клиентского баланса нет. Каждое изменение баланса идёт через ``kumar_tx`` и попадает
в общий ledger (его же показывает история кошелька).

Покупка выполняется одной синхронной функцией (без ``await`` между проверкой, списанием и выдачей),
поэтому внутри процесса бота она атомарна. Повторный запрос с тем же ``op_id`` возвращает
сохранённый результат и ничего не списывает. Если выдача товара упала после списания, Napas
возвращаются автоматически, а заказ получает статус ``failed_refunded``.
"""
from __future__ import annotations

import re
import secrets
import time
from typing import Any

import kumar_tx

OP_RE = re.compile(r"^[A-Za-z0-9_\-]{8,64}$")
ID_RE = re.compile(r"^[a-z0-9_]{2,40}$")
ORDER_RE = re.compile(r"\[(mk_[a-z0-9]+)\]")
MAX_ORDERS = 3000
RARITIES = ("common", "rare", "epic", "legendary", "exclusive")
RARITY_LABEL = {"common": "Обычный", "rare": "Редкий", "epic": "Эпический",
                "legendary": "Легендарный", "exclusive": "Эксклюзивный"}

CATEGORIES = [
    {"id": "avatars", "title": "Аватары", "emoji": "🧑‍🎤", "slot": "avatar"},
    {"id": "frames", "title": "Рамки профиля", "emoji": "🖼️", "slot": "frame"},
    {"id": "themes", "title": "Темы оформления", "emoji": "🎨", "slot": "theme"},
    {"id": "colors", "title": "Цветовые стили", "emoji": "🌈", "slot": "color"},
    {"id": "effects", "title": "Эффекты профиля", "emoji": "✨", "slot": "effect"},
    {"id": "badges", "title": "Значки и достижения", "emoji": "🏅", "slot": "badge"},
    {"id": "stickers", "title": "Эмодзи и стикеры", "emoji": "😎", "slot": None},
    {"id": "music", "title": "Музыка профиля", "emoji": "🎵", "slot": "music"},
    {"id": "exclusive", "title": "Эксклюзив Kumar World", "emoji": "👑", "slot": "exclusive"},
    {"id": "game", "title": "Игровые предметы", "emoji": "🎮", "slot": None},
]
CATEGORY_IDS = {c["id"] for c in CATEGORIES}
SLOT_BY_CATEGORY = {c["id"]: c["slot"] for c in CATEGORIES}


def _item(id_, cat, title, desc, price, rarity, emoji, g1, g2, value="", **extra):
    d = {"id": id_, "category": cat, "title": title, "desc": desc, "price": price, "rarity": rarity,
         "preview": {"emoji": emoji, "from": g1, "to": g2}, "image_url": "", "enabled": True,
         "stock": None, "repeatable": False, "value": value or emoji}
    d.update(extra)
    return d


# Базовый каталог. Админ может менять и добавлять товары (g["market"]["items"]), код не меняется.
SEED_ITEMS = [
    _item("av_wolf", "avatars", "Волк-одиночка", "Эмодзи-аватар 🐺 для профиля.", 1500, "common", "🐺", "#3b0d17", "#8a1230"),
    _item("av_dragon", "avatars", "Дракон", "Аватар 🐉 с красным свечением.", 6000, "epic", "🐉", "#2b0710", "#e11d48"),
    _item("av_crown", "avatars", "Корона", "Аватар 👑 для тех, кто наверху.", 20000, "legendary", "👑", "#3a2a05", "#f5c451"),
    _item("fr_crimson", "frames", "Багровая рамка", "Рамка вокруг аватара в профиле и чатах.", 2500, "common", "🟥", "#4a0a1a", "#e11d48", "crimson"),
    _item("fr_gold", "frames", "Золотая рамка", "Золотой контур вокруг аватара.", 9000, "rare", "🟨", "#3a2a05", "#f5c451", "gold"),
    _item("fr_neon", "frames", "Неоновая рамка", "Переливающийся неон.", 15000, "epic", "🔷", "#052a3a", "#22d3ee", "neon"),
    _item("th_blood", "themes", "Тема «Кровь»", "Тёмная тема с насыщенным красным.", 4000, "rare", "🩸", "#1a0508", "#9f1239", "blood"),
    _item("th_ice", "themes", "Тема «Лёд»", "Холодная синяя тема.", 4000, "rare", "🧊", "#06141f", "#38bdf8", "ice"),
    _item("th_gold", "themes", "Тема «Золото»", "Тёмная тема с золотыми акцентами.", 12000, "epic", "🌟", "#1f1605", "#f5c451", "gold"),
    _item("co_rose", "colors", "Цвет ника: роза", "Цветной ник в чатах и профиле.", 1800, "common", "🌹", "#4a0a1a", "#fb7185", "#fb7185"),
    _item("co_cyan", "colors", "Цвет ника: циан", "Холодный голубой ник.", 1800, "common", "💠", "#052a3a", "#22d3ee", "#22d3ee"),
    _item("co_gold", "colors", "Цвет ника: золото", "Золотой ник.", 7000, "rare", "🥇", "#3a2a05", "#f5c451", "#f5c451"),
    _item("ef_sparks", "effects", "Искры", "Анимация искр на карточке профиля.", 8000, "rare", "✨", "#2b0710", "#fb7185", "sparks"),
    _item("ef_flame", "effects", "Пламя", "Огненный эффект на карточке профиля.", 18000, "epic", "🔥", "#3b0d00", "#fb923c", "flame"),
    _item("bd_early", "badges", "Значок «Первопроходец»", "Показывается рядом с именем.", 3000, "common", "🚀", "#1a1a2e", "#8b5cf6", "🚀"),
    _item("bd_shark", "badges", "Значок «Акула»", "Для тех, кто любит напасы.", 11000, "rare", "🦈", "#06141f", "#38bdf8", "🦈"),
    _item("bd_diamond", "badges", "Значок «Бриллиант»", "Редкий значок рядом с именем.", 30000, "legendary", "💎", "#052a3a", "#67e8f9", "💎"),
    _item("st_cool", "stickers", "Набор «Крутые»", "Набор эмодзи для сообщений: 😎🔥💀🤝👀.", 2000, "common", "😎", "#2b0710", "#e11d48", "😎🔥💀🤝👀"),
    _item("st_money", "stickers", "Набор «Деньги»", "Набор эмодзи: 💸💰🤑🏦📈.", 3500, "rare", "🤑", "#052e16", "#22c55e", "💸💰🤑🏦📈"),
    _item("mu_midnight", "music", "Трек «Полночь»", "Музыкальная подпись профиля: ♪ Полночь.", 5000, "rare", "🌙", "#0f1020", "#6366f1", "Полночь"),
    _item("mu_drive", "music", "Трек «Драйв»", "Музыкальная подпись профиля: ♪ Драйв.", 5000, "rare", "🚗", "#1f0a0a", "#ef4444", "Драйв"),
    _item("ex_founder", "exclusive", "Статус «Основатель»", "Эксклюзив Kumar World, количество ограничено.", 100000, "exclusive", "🏛️", "#2a1a05", "#fbbf24", "Основатель", stock=50),
    _item("gm_sneakers", "game", "Тихие кроссовки", "Игровой предмет: +2% к шансу находки.", 2500, "common", "👟", "#1a1a1a", "#9ca3af", "sneakers", game_key="sneakers"),
    _item("gm_chain", "game", "Цепь удачи", "Игровой предмет: +5 авторитета за успешный замут.", 12000, "rare", "📿", "#3a2a05", "#f5c451", "lucky_chain", game_key="lucky_chain"),
]


class MarketError(Exception):
    def __init__(self, msg: str, code: str = "error", status: int = 400):
        super().__init__(msg)
        self.msg, self.code, self.status = msg, code, status


def _int(v, default=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


class Market:
    def __init__(self, B):
        self.B = B

    # ---------- состояние ----------
    def _state(self) -> dict:
        g = self.B.get_global_data()
        m = g.setdefault("market", {})
        m.setdefault("items", {})     # админские товары и правки: id -> поля
        m.setdefault("orders", {})    # order_id -> заказ
        m.setdefault("ops", {})       # "uid:op_id" -> order_id
        m.setdefault("sold", {})      # item_id -> выдано штук
        return m

    def _econ(self, uid: int) -> dict:
        return self.B.get_user_economy(int(uid))

    @staticmethod
    def _require_telegram(uid: int) -> None:
        if int(uid) <= 0:
            raise MarketError("Кошелёк работает только с Telegram-аккаунтом Kumar. Привяжи Telegram в боте.",
                              "telegram_required", 403)

    def catalog_items(self) -> dict[str, dict]:
        items = {i["id"]: {**i, "preview": dict(i["preview"])} for i in SEED_ITEMS}
        for id_, patch in self._state()["items"].items():
            if id_ in items:
                items[id_].update({k: v for k, v in patch.items() if k != "id"})
            else:
                items[id_] = {**_item(id_, "exclusive", id_, "", 1, "common", "🎁", "#222", "#555"), **patch, "id": id_}
        return items

    def _owned(self, econ: dict) -> dict:
        return econ.setdefault("market_inv", {})

    def _sold(self, item_id: str) -> int:
        return _int(self._state()["sold"].get(item_id))

    def _public_item(self, item: dict, econ: dict | None = None) -> dict:
        owned = self._owned(econ) if econ is not None else {}
        stock = item.get("stock")
        sold = self._sold(item["id"])
        left = None if stock is None else max(0, int(stock) - sold)
        have = item["id"] in owned
        if not item.get("enabled", True):
            status = "disabled"
        elif left == 0:
            status = "sold_out"
        elif have and not item.get("repeatable"):
            status = "owned"
        else:
            status = "available"
        return {
            "id": item["id"], "category": item["category"], "title": item["title"], "desc": item["desc"],
            "price": int(item["price"]), "rarity": item["rarity"], "rarity_label": RARITY_LABEL.get(item["rarity"], ""),
            "preview": item["preview"], "image_url": item.get("image_url", ""), "repeatable": bool(item.get("repeatable")),
            "stock_left": left, "status": status, "owned": have,
            "owned_count": _int((owned.get(item["id"]) or {}).get("count")) if have else 0,
            "equippable": SLOT_BY_CATEGORY.get(item["category"]) is not None,
        }

    # ---------- кошелёк ----------
    def wallet(self, uid: int) -> dict:
        self._require_telegram(uid)
        econ = self._econ(uid)
        return {"ok": True, "currency": "Napas", "balance": max(0, _int(econ.get("balance"))),
                "wallet_id": str(econ.get("kumar_id") or f"k{int(uid)}"), "server_time": time.time()}

    @staticmethod
    def _classify(entry: dict) -> str:
        reason = str(entry.get("reason") or "")
        money = _int(entry.get("money"))
        low = reason.lower()
        if low.startswith("kumar market: возврат"):
            return "refund"
        if low.startswith("kumar market"):
            return "purchase"
        if "перевод" in low:
            return "transfer"
        return "topup" if money > 0 else "debit"

    def history(self, uid: int, kind: str = "all", limit: int = 50) -> dict:
        self._require_telegram(uid)
        econ = self._econ(uid)
        orders = self._state()["orders"]
        out = []
        seen_entries: set[tuple[float, int, int, int]] = set()
        for e in reversed(list(econ.get("ledger") or [])):
            money = _int(e.get("money"))
            if money == 0:
                continue
            ts = float(e.get("ts") or 0)
            balance_after = _int(e.get("balance"))
            # A single credit can be recorded once by tx.credit and again by
            # progression.sync with the same timestamp and resulting balance.
            # Collapse only exact ledger fingerprints; separate transactions
            # naturally have different balance_after values.
            fingerprint = (round(ts, 6), money, balance_after, _int(e.get("authority")))
            if fingerprint in seen_entries:
                continue
            seen_entries.add(fingerprint)
            k = self._classify(e)
            if kind != "all" and k != kind:
                continue
            reason = str(e.get("reason") or "")
            m = ORDER_RE.search(reason)
            order = orders.get(m.group(1)) if m else None
            out.append({"ts": ts, "title": ORDER_RE.sub("", reason).strip(), "amount": money,
                        "kind": k, "balance_after": balance_after,
                        "status": (order or {}).get("status", "completed"),
                        "order_id": m.group(1) if m else ""})
            if len(out) >= max(1, min(100, limit)):
                break
        return {"ok": True, "items": out}

    # ---------- каталог ----------
    def catalog(self, uid: int, category: str = "") -> dict:
        econ = self._econ(uid) if int(uid) > 0 else None
        items = [self._public_item(i, econ) for i in self.catalog_items().values()
                 if i.get("enabled", True) and (not category or i["category"] == category)]
        return {"ok": True, "categories": CATEGORIES, "items": items}

    def item(self, uid: int, item_id: str) -> dict:
        item = self.catalog_items().get(str(item_id))
        if not item:
            raise MarketError("Товар не найден.", "not_found", 404)
        return {"ok": True, "item": self._public_item(item, self._econ(uid) if int(uid) > 0 else None)}

    # ---------- покупка ----------
    def _grant(self, econ: dict, item: dict, now: float, order_id: str) -> None:
        inv = self._owned(econ)
        rec = inv.get(item["id"]) or {"ts": now, "count": 0}
        rec["count"] = _int(rec.get("count")) + 1
        rec["order_id"] = order_id
        key = item.get("game_key")
        if key:
            items = econ.setdefault("items", [])
            if key not in items:
                items.append(key)
        inv[item["id"]] = rec

    def purchase(self, uid: int, item_id: str, op_id: str, now: float | None = None) -> dict:
        """Синхронная атомарная покупка. Ни одного await между проверками, списанием и выдачей."""
        now = time.time() if now is None else now
        self._require_telegram(uid)
        if not OP_RE.match(str(op_id or "")):
            raise MarketError("Некорректный ID операции.", "bad_op", 400)
        st = self._state()
        key = f"{int(uid)}:{op_id}"
        prior = st["ops"].get(key)
        if prior and prior in st["orders"]:
            order = st["orders"][prior]
            if order["item_id"] != str(item_id):
                raise MarketError("Этот ID операции уже использован для другого товара.", "op_conflict", 409)
            return {"ok": order["status"] == "completed", "replayed": True, "order": self._public_order(order),
                    "balance": max(0, _int(self._econ(uid).get("balance"))),
                    "msg": "Покупка уже обработана." if order["status"] == "completed" else "Покупка не выполнена, Napas возвращены."}

        item = self.catalog_items().get(str(item_id))
        if not item or not item.get("enabled", True):
            raise MarketError("Товар недоступен.", "unavailable", 404)
        price = _int(item.get("price"))  # цена только из серверного каталога
        if price <= 0:
            raise MarketError("У товара некорректная цена.", "bad_price", 409)
        econ = self._econ(uid)
        if item["id"] in self._owned(econ) and not item.get("repeatable"):
            raise MarketError("Уже приобретено.", "already_owned", 409)
        if item.get("stock") is not None and self._sold(item["id"]) >= int(item["stock"]):
            raise MarketError("Товар закончился.", "sold_out", 409)
        if item.get("game_key") and item["game_key"] in (econ.get("items") or []):
            raise MarketError("Этот игровой предмет у тебя уже есть.", "already_owned", 409)
        if _int(econ.get("balance")) < price:
            raise MarketError("Недостаточно Napas для покупки", "insufficient", 402)

        order_id = "mk_" + secrets.token_hex(8)
        order = {"order_id": order_id, "uid": int(uid), "item_id": item["id"], "title": item["title"], "price": price,
                 "status": "pending", "ts": now, "op_id": op_id}
        kumar_tx.debit(econ, price, reason=f"Kumar Market: {item['title']} [{order_id}]", now=now)
        st["orders"][order_id] = order
        st["ops"][key] = order_id
        st["sold"][item["id"]] = self._sold(item["id"]) + 1
        try:
            self._grant(econ, item, now, order_id)
            order["status"] = "completed"
        except Exception:
            # Выдача не удалась после списания: компенсация, без потери Napas.
            kumar_tx.credit(econ, price, reason=f"Kumar Market: возврат {item['title']} [{order_id}]", now=now)
            st["sold"][item["id"]] = max(0, self._sold(item["id"]) - 1)
            order["status"] = "failed_refunded"
            self._trim(st)
            raise MarketError("Не удалось выдать товар. Napas возвращены.", "grant_failed", 500)
        self._trim(st)
        return {"ok": True, "replayed": False, "order": self._public_order(order), "balance": max(0, _int(econ.get("balance"))),
                "msg": f"Покупка выполнена: {item['title']}"}

    @staticmethod
    def _public_order(o: dict) -> dict:
        return {k: o[k] for k in ("order_id", "item_id", "title", "price", "status", "ts")}

    @staticmethod
    def _trim(st: dict) -> None:
        orders = st["orders"]
        if len(orders) > MAX_ORDERS:
            for oid in sorted(orders, key=lambda k: orders[k]["ts"])[: len(orders) - MAX_ORDERS]:
                orders.pop(oid, None)
            live = set(orders)
            for k in [k for k, v in st["ops"].items() if v not in live]:
                st["ops"].pop(k, None)

    # ---------- инвентарь ----------
    def inventory(self, uid: int) -> dict:
        self._require_telegram(uid)
        econ = self._econ(uid)
        cat = self.catalog_items()
        active = econ.get("market_active") or {}
        rows = []
        for item_id, rec in self._owned(econ).items():
            item = cat.get(item_id)
            if not item:
                continue
            pub = self._public_item(item, econ)
            slot = SLOT_BY_CATEGORY.get(item["category"])
            pub.update({"acquired_ts": float(rec.get("ts") or 0), "active": bool(slot and active.get(slot) == item_id)})
            rows.append(pub)
        rows.sort(key=lambda r: -r["acquired_ts"])
        return {"ok": True, "items": rows, "active": dict(active)}

    def equip(self, uid: int, item_id: str, on: bool) -> dict:
        self._require_telegram(uid)
        econ = self._econ(uid)
        item = self.catalog_items().get(str(item_id))
        if not item or str(item_id) not in self._owned(econ):
            raise MarketError("Этого предмета нет в твоих покупках.", "not_owned", 404)
        slot = SLOT_BY_CATEGORY.get(item["category"])
        if not slot:
            raise MarketError("Этот предмет нельзя надеть: он уже работает в коллекции.", "not_equippable", 400)
        active = econ.setdefault("market_active", {})
        if on:
            active[slot] = item["id"]
        elif active.get(slot) == item["id"]:
            active.pop(slot, None)
        return {"ok": True, "active": dict(active), "msg": "Надето." if on else "Снято."}

    def public_style(self, econ: dict) -> dict:
        """Что видят другие: надетые рамка, значок, цвет, эффект, тема, трек, аватар."""
        cat = self.catalog_items()
        out = {}
        for slot, item_id in (econ.get("market_active") or {}).items():
            item = cat.get(item_id)
            if item and item_id in (econ.get("market_inv") or {}):
                out[slot] = {"id": item_id, "title": item["title"], "value": item.get("value", ""), "emoji": item["preview"]["emoji"]}
        stickers = []
        for item_id in (econ.get("market_inv") or {}):
            item = cat.get(item_id)
            if item and item["category"] == "stickers":
                stickers.append(item.get("value", ""))
        if stickers:
            out["stickers"] = stickers
        return out

    # ---------- админка ----------
    def admin_upsert(self, uid: int, data: dict) -> dict:
        if not self.B.is_admin(int(uid)):
            raise MarketError("Нет доступа.", "forbidden", 403)
        id_ = str(data.get("id") or "")
        if not ID_RE.match(id_):
            raise MarketError("id: 2–40 символов a-z, 0-9, _.", "bad_id", 400)
        cat_known = self.catalog_items().get(id_)
        patch: dict[str, Any] = {}
        if "category" in data:
            if data["category"] not in CATEGORY_IDS:
                raise MarketError("Неизвестная категория.", "bad_category", 400)
            patch["category"] = data["category"]
        for f, lim in (("title", 60), ("desc", 300), ("image_url", 300)):
            if f in data:
                patch[f] = str(data[f])[:lim]
        if "price" in data:
            p = _int(data["price"])
            if p <= 0 or p > 1_000_000_000:
                raise MarketError("Цена: целое число от 1.", "bad_price", 400)
            patch["price"] = p
        if "rarity" in data:
            if data["rarity"] not in RARITIES:
                raise MarketError("Неизвестная редкость.", "bad_rarity", 400)
            patch["rarity"] = data["rarity"]
        for f in ("enabled", "repeatable"):
            if f in data:
                patch[f] = bool(data[f])
        if "stock" in data:
            patch["stock"] = None if data["stock"] in (None, "") else max(0, _int(data["stock"]))
        if "value" in data:
            patch["value"] = str(data["value"])[:60]
        if "preview" in data and isinstance(data["preview"], dict):
            pv = data["preview"]
            patch["preview"] = {"emoji": str(pv.get("emoji") or "🎁")[:8], "from": str(pv.get("from") or "#222")[:9], "to": str(pv.get("to") or "#555")[:9]}
        if not cat_known and not {"category", "title", "price"} <= set(patch):
            raise MarketError("Новому товару нужны category, title, price.", "incomplete", 400)
        st = self._state()
        st["items"].setdefault(id_, {}).update(patch)
        return {"ok": True, "item": self._public_item(self.catalog_items()[id_])}

    def admin_orders(self, uid: int, target: int = 0, limit: int = 100) -> dict:
        if not self.B.is_admin(int(uid)):
            raise MarketError("Нет доступа.", "forbidden", 403)
        rows = [o for o in self._state()["orders"].values() if not target or o["uid"] == int(target)]
        rows.sort(key=lambda o: -o["ts"])
        return {"ok": True, "orders": [{**self._public_order(o), "uid": o["uid"]} for o in rows[: max(1, min(300, limit))]]}
