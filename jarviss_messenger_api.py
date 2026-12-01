"""Bearer-authenticated REST and WebSocket bridge for the native Jarviss Kumar Messenger."""
from __future__ import annotations

import asyncio
import json
import secrets
import time
from collections import defaultdict

from aiohttp import WSMsgType, web

import jarviss_auth
import jarviss_accounts
import kumar_messenger
from kumar_communities import KumarDiscover
from kumar_gameplay import RuleError
from kumar_identity import public_user
from kumar_messenger import KumarMessenger, root as messenger_root
from kumar_webapp import KumarWebApi, RateLimiter


class MessengerHub:
    """Process-local realtime fan-out. REST remains the source of truth after reconnects."""

    def __init__(self):
        self.clients: dict[int, set] = defaultdict(set)
        self.tickets: dict[str, tuple[int, float]] = {}
        self.ticket_hits: dict[int, list[float]] = defaultdict(list)

    def issue(self, uid: int) -> str:
        now = time.monotonic()
        for key, (_, expires) in list(self.tickets.items()):
            if expires <= now:
                self.tickets.pop(key, None)
        hits = [t for t in self.ticket_hits[int(uid)] if now - t < 60.0]
        if len(hits) >= 20:
            raise RuleError("Слишком много попыток подключения. Подожди минуту.")
        hits.append(now)
        self.ticket_hits[int(uid)] = hits
        ticket = secrets.token_urlsafe(32)
        self.tickets[ticket] = (int(uid), now + 30.0)
        return ticket

    async def publish(self, B, conv_id: str, event: dict) -> None:
        members = (messenger_root(B).get("members") or {}).get(str(conv_id)) or {}
        recipients = {
            int(uid) for uid, info in members.items()
            if str(uid).lstrip("-").isdigit() and str(uid).lstrip("-") and not (info or {}).get("left")
        }
        payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
        for uid in recipients:
            for ws in tuple(self.clients.get(uid, ())):
                try:
                    await ws.send_str(payload)
                except Exception:
                    self.clients[uid].discard(ws)
            if not self.clients.get(uid):
                self.clients.pop(uid, None)


def register(app: web.Application, B) -> None:
    hub = MessengerHub()
    api = KumarWebApi(B)
    limiter = RateLimiter(limit=60, window=10.0)

    def reply(data: dict, status: int = 200):
        return web.json_response(data, status=status,
                                 dumps=lambda value: json.dumps(value, ensure_ascii=False))

    async def authenticate(request):
        try:
            return await jarviss_auth.authenticate_request(request)
        except Exception as exc:
            print(f"[Jarviss Messenger] auth error: {type(exc).__name__}")
            return None

    async def messenger_handler(request):
        uid = await authenticate(request)
        if uid is None:
            return reply({"ok": False, "msg": "Войди в Kumar через Telegram или логин и пароль."}, 401)
        if not limiter.allow(int(uid)):
            return reply({"ok": False, "msg": "Слишком много запросов. Подожди немного."}, 429)
        if request.content_length is not None and request.content_length > 300_000:
            return reply({"ok": False, "msg": "Запрос слишком большой."}, 413)
        try:
            body = await request.json()
        except Exception:
            return reply({"ok": False, "msg": "Некорректный JSON."}, 400)
        if not isinstance(body, dict):
            return reply({"ok": False, "msg": "Ожидался JSON-объект."}, 400)

        try:
            try:
                B.get_user_economy(int(uid))["last_active_ts"] = time.time()
            except Exception:
                pass
            if body.get("view") is True or body.get("_view") is True:
                section = str(body.get("section") or "list").strip().lower()
                if section == "users":
                    query = str(body.get("q") or "").strip().lstrip("@")[:32].lower()
                    limit = max(1, min(30, int(body.get("limit") or 20)))
                    result = KumarDiscover(B).view(uid, {
                        "section": "search", "q": query, "limit": limit,
                    })
                    if query:
                        accounts = await jarviss_accounts.search_accounts(query, limit)
                        account_cards = []
                        for account in accounts:
                            account_uid = -int(account["account_id"])
                            account_econ = B.get_user_economy(account_uid)
                            account_econ["os_username"] = account["username"]
                            if not str(account_econ.get("nickname") or "").strip():
                                account_econ["nickname"] = account["username"]
                            card = public_user(B, account_uid, viewer_id=uid, econ=account_econ)
                            card["username"] = account["username"]
                            card["messenger_account"] = True
                            account_cards.append(card)
                        existing = {int(x.get("id") or 0) for x in (result.get("users") or [])}
                        result["users"] = (result.get("users") or []) + [
                            card for card in account_cards if int(card.get("id") or 0) not in existing
                        ]
                        result["users"] = result["users"][:limit]
                    result["ok"] = True
                elif section == "profile":
                    result = {"user": public_user(B, uid, viewer_id=uid, include_private=True), "ok": True}
                else:
                    result = KumarMessenger(B).view(uid, body)
                return reply(result)

            action = str(body.get("action") or "").strip().lower()
            if action == "open_dm":
                try:
                    target_uid = int(body.get("target"))
                except (TypeError, ValueError):
                    return reply({"ok": False, "msg": "Пользователь не найден."}, 400)
                if target_uid < 0 and not await jarviss_accounts.account_exists(-target_uid):
                    return reply({"ok": False, "msg": "Аккаунт Kumar не найден."}, 404)
            elif action == "create_group":
                for raw_member in body.get("members") or []:
                    try:
                        member_uid = int(raw_member)
                    except (TypeError, ValueError):
                        continue
                    if member_uid < 0 and not await jarviss_accounts.account_exists(-member_uid):
                        return reply({"ok": False, "msg": "Один из аккаунтов группы не найден."}, 404)
            result = KumarMessenger(B).act(uid, body)
            await api._save()

            if action in ("open_dm", "create_group"):
                conv = result.get("conversation") if isinstance(result, dict) else None
                if conv and conv.get("id"):
                    await hub.publish(B, str(conv["id"]), {
                        "t": "conversation", "conv_id": str(conv["id"])
                    })
            if getattr(B, "_tg_outbox", None):
                try:
                    from kumar_notify import flush_tg
                    asyncio.create_task(flush_tg(B))
                except Exception:
                    pass
            return reply(result)
        except RuleError as exc:
            return reply({"ok": False, "msg": str(exc)}, 400)
        except (TypeError, ValueError):
            return reply({"ok": False, "msg": "Проверь параметры запроса."}, 400)
        except Exception as exc:
            print(f"[Jarviss Messenger] request error: {type(exc).__name__}")
            return reply({"ok": False, "msg": "Ошибка сервера мессенджера."}, 500)

    async def ticket_handler(request):
        uid = await authenticate(request)
        if uid is None:
            return reply({"ok": False, "msg": "Нет доступа."}, 401)
        try:
            ticket = hub.issue(int(uid))
        except RuleError as exc:
            return reply({"ok": False, "msg": str(exc)}, 429)
        return reply({"ok": True, "ticket": ticket, "expires_in": 30})

    async def websocket_handler(request):
        # Android native clients may omit Origin. If supplied, it must be same-origin.
        origin = request.headers.get("Origin", "")
        if origin:
            from urllib.parse import urlsplit
            try:
                if urlsplit(origin).netloc.lower() != request.host.lower():
                    return web.Response(status=403, text="Недопустимый источник запроса.")
            except Exception:
                return web.Response(status=403, text="Недопустимый источник запроса.")
        ticket = request.query.get("ticket", "")
        ticket_data = hub.tickets.pop(ticket, None) if ticket else None
        if ticket_data is None or ticket_data[1] <= time.monotonic():
            return web.Response(status=401, text="Сессия истекла. Получи новый билет.")
        uid = int(ticket_data[0])
        ws = web.WebSocketResponse(heartbeat=25.0, max_msg_size=8192)
        await ws.prepare(request)
        hub.clients[uid].add(ws)
        await ws.send_json({"t": "hello", "uid": uid})
        try:
            async for message in ws:
                if message.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(message.data)
                    except (TypeError, ValueError):
                        data = {}
                    if isinstance(data, dict) and data.get("t") == "ping":
                        await ws.send_json({"t": "pong", "ts": time.time()})
                elif message.type in (WSMsgType.ERROR, WSMsgType.CLOSE, WSMsgType.CLOSED):
                    break
        finally:
            hub.clients[uid].discard(ws)
            if not hub.clients[uid]:
                hub.clients.pop(uid, None)
        return ws

    def event_sink(backend, conv_id, event):
        try:
            asyncio.get_running_loop().create_task(hub.publish(backend, str(conv_id), event))
        except RuntimeError:
            pass

    # Notify native clients about messages sent from both Jarviss and the Telegram Mini App.
    kumar_messenger.EVENT_SINK = event_sink
    app.router.add_post("/jarvis/messenger", messenger_handler)
    app.router.add_post("/jarvis/messenger/ws-ticket", ticket_handler)
    app.router.add_get("/jarvis/messenger/ws", websocket_handler)
