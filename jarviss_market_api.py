"""Bearer-REST для Kumar Wallet и Kumar Market: POST /jarviss/wallet и POST /jarviss/market."""
from __future__ import annotations

import json
import time

from aiohttp import web

import jarviss_auth
import jarviss_accounts
from kumar_market import Market, MarketError
from kumar_market_link import Linker, LinkError
from kumar_webapp import RateLimiter

READ_ACTIONS = {"catalog", "item", "inventory"}
WRITE_ACTIONS = {"buy", "equip", "admin_upsert"}


def register(app: web.Application, B) -> None:
    market = Market(B)
    linker = Linker(B)
    limiter = RateLimiter(limit=40, window=10.0)
    buy_limiter = RateLimiter(limit=6, window=10.0)
    link_limiter = RateLimiter(limit=5, window=60.0)

    def _effective(uid: int) -> int:
        tg = linker.linked_uid(uid)
        if tg is None:
            raise MarketError("Подключи Telegram-аккаунт Kumar, чтобы пользоваться кошельком и магазином.", "link_required", 403)
        return tg

    def reply(data: dict, status: int = 200):
        return web.json_response(data, status=status, dumps=lambda v: json.dumps(v, ensure_ascii=False))

    async def _persist(reason: str) -> None:
        try:
            await B.save_memory_to_storage(force=True, reason=reason)
        except Exception as exc:  # состояние уже в памяти бота; повторная запись будет при следующем сохранении
            print(f"[Kumar Market] save failed: {type(exc).__name__}")

    async def _prepare(request):
        try:
            uid = await jarviss_auth.authenticate_request(request)
        except Exception:
            uid = None
        if uid is None:
            return None, None, reply({"ok": False, "msg": "Войди в Kumar.", "code": "unauthorized"}, 401)
        if not limiter.allow(int(uid)):
            return None, None, reply({"ok": False, "msg": "Слишком много запросов. Подожди немного.", "code": "rate_limited"}, 429)
        if request.content_length is not None and request.content_length > 20_000:
            return None, None, reply({"ok": False, "msg": "Запрос слишком большой.", "code": "too_large"}, 413)
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            return None, None, reply({"ok": False, "msg": "Ожидался JSON-объект.", "code": "bad_json"}, 400)
        return int(uid), body, None

    async def wallet_handler(request):
        uid, body, err = await _prepare(request)
        if err:
            return err
        try:
            action = str(body.get("action") or "balance")
            uid = _effective(uid)
            if action == "balance":
                return reply(market.wallet(uid))
            if action == "history":
                kind = str(body.get("kind") or "all")
                if kind not in ("all", "topup", "purchase", "transfer", "refund", "debit"):
                    raise MarketError("Неизвестный фильтр.", "bad_filter", 400)
                return reply(market.history(uid, kind, int(body.get("limit") or 50)))
            raise MarketError("Неизвестное действие.", "bad_action", 400)
        except MarketError as e:
            return reply({"ok": False, "msg": e.msg, "code": e.code}, e.status)
        except Exception as exc:
            print(f"[Kumar Wallet] error: {type(exc).__name__}")
            return reply({"ok": False, "msg": "Кошелёк временно недоступен.", "code": "server_error"}, 503)

    async def market_handler(request):
        uid, body, err = await _prepare(request)
        if err:
            return err
        action = str(body.get("action") or "catalog")
        try:
            if action == "link_start":
                if uid > 0:
                    return reply({"ok": True, "linked": True})
                name = await jarviss_accounts.account_username(-uid) or ""
                if linker.linked_uid(uid):
                    return reply({"ok": True, "linked": True})
                if not link_limiter.allow(uid):
                    raise MarketError("Слишком часто. Подожди минуту.", "rate_limited", 429)
                res = linker.start(uid, name)
                await _persist("market_link_start")
                return reply({"ok": True, "linked": False, **res})
            if action == "link_status":
                return reply({"ok": True, "linked": linker.linked_uid(uid) is not None})
            uid = _effective(uid)
            if action == "catalog":
                return reply(market.catalog(uid, str(body.get("category") or "")))
            if action == "item":
                return reply(market.item(uid, str(body.get("item_id") or "")))
            if action == "inventory":
                return reply(market.inventory(uid))
            if action == "buy":
                if not buy_limiter.allow(uid):
                    raise MarketError("Слишком часто. Подожди несколько секунд.", "rate_limited", 429)
                result = market.purchase(uid, str(body.get("item_id") or ""), str(body.get("op_id") or ""))
                await _persist("market_buy")
                return reply(result)
            if action == "equip":
                result = market.equip(uid, str(body.get("item_id") or ""), bool(body.get("on", True)))
                await _persist("market_equip")
                return reply(result)
            if action == "admin_upsert":
                result = market.admin_upsert(uid, body.get("item") if isinstance(body.get("item"), dict) else {})
                await _persist("market_admin")
                return reply(result)
            if action == "admin_orders":
                return reply(market.admin_orders(uid, int(body.get("user_id") or 0), int(body.get("limit") or 100)))
            raise MarketError("Неизвестное действие.", "bad_action", 400)
        except MarketError as e:
            if e.code == "grant_failed":
                await _persist("market_refund")
            return reply({"ok": False, "msg": e.msg, "code": e.code}, e.status)
        except Exception as exc:
            print(f"[Kumar Market] error: {type(exc).__name__}")
            return reply({"ok": False, "msg": "Магазин временно недоступен.", "code": "server_error"}, 503)

    app.router.add_post("/jarviss/wallet", wallet_handler)
    app.router.add_post("/jarviss/market", market_handler)
