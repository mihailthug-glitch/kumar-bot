"""Bearer-authenticated REST and WebSocket bridge for the native Jarviss Kumar Messenger."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict

from aiohttp import WSMsgType, web

import jarviss_auth
import jarviss_accounts
import jarviss_updates
import kumar_music_rooms
import kumar_messenger
from kumar_communities import KumarDiscover
from kumar_gameplay import RuleError
from kumar_identity import public_user, display_name
from kumar_messenger import KumarMessenger, root as messenger_root
from kumar_webapp import KumarWebApi, RateLimiter


class MessengerHub:
    """Process-local realtime fan-out. REST remains the source of truth after reconnects."""

    def __init__(self):
        self.clients: dict[int, set] = defaultdict(set)
        self.tickets: dict[str, tuple[int, float]] = {}
        self.ticket_hits: dict[int, list[float]] = defaultdict(list)
        self.calls: dict[str, dict] = {}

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
    # ICE candidates can arrive in short bursts; keep a separate WebSocket guard.
    signal_limiter = RateLimiter(limit=120, window=10.0)

    def social_graph():
        root = B.get_global_data().setdefault("jarviss_social", {})
        root.setdefault("friends", {})
        root.setdefault("requests", [])
        root.setdefault("blocks", {})
        return root

    def relationship_view(viewer_id: int, target_id: int) -> dict:
        from kumar_social import Kumreddit, player_key
        graph = social_graph()
        friends = graph["friends"]
        requests = graph["requests"]
        blocks = graph["blocks"]
        viewer_key, target_key = str(int(viewer_id)), str(int(target_id))
        viewer_friends = set(str(x) for x in friends.get(viewer_key, []))
        target_friends = set(str(x) for x in friends.get(target_key, []))
        outgoing = next((r for r in requests if int(r.get("from") or 0) == int(viewer_id)
                        and int(r.get("to") or 0) == int(target_id)), None)
        incoming = next((r for r in requests if int(r.get("from") or 0) == int(target_id)
                        and int(r.get("to") or 0) == int(viewer_id)), None)
        blocked_by_me = str(int(target_id)) in set(str(x) for x in blocks.get(viewer_key, []))
        blocked = str(int(viewer_id)) in set(str(x) for x in blocks.get(target_key, []))
        if int(target_id) < 0:
            follows = set(str(x) for x in (graph.get("following") or {}).get(viewer_key, []))
        else:
            follows = set(str(x) for x in (Kumreddit(B).data.get("following") or {}).get(player_key(viewer_id), []))
        return {
            "friends": viewer_key in target_friends and target_key in viewer_friends,
            "pending_out": bool(outgoing),
            "pending_in": bool(incoming),
            "request_id": str((incoming or {}).get("id") or ""),
            "following": player_key(target_id) in follows,
            "blocked_by_me": blocked_by_me,
            "blocked": blocked,
        }

    async def social_action(viewer_id: int, body: dict) -> dict:
        from kumar_social import Kumreddit, player_key
        graph = social_graph()
        friends, requests, blocks = graph["friends"], graph["requests"], graph["blocks"]
        action = str(body.get("action") or "").strip().lower()
        try:
            target_id = int(body.get("target"))
        except (TypeError, ValueError):
            raise RuleError("Пользователь не найден.")
        if target_id == int(viewer_id):
            raise RuleError("Нельзя выполнить это действие со своим профилем.")
        if target_id < 0 and not await jarviss_accounts.account_exists(-target_id):
            raise RuleError("Аккаунт Kumar не найден.")
        if target_id > 0 and str(target_id) not in B.get_global_data().get("economy", {}):
            raise RuleError("Пользователь не найден.")
        target_econ = B.get_user_economy(target_id)
        if not target_econ and target_id >= 0:
            raise RuleError("Пользователь не найден.")
        viewer_key, target_key = str(int(viewer_id)), str(target_id)
        viewer_friends = set(str(x) for x in friends.get(viewer_key, []))
        target_friends = set(str(x) for x in friends.get(target_key, []))
        viewer_blocks = set(str(x) for x in blocks.get(viewer_key, []))
        target_blocks = set(str(x) for x in blocks.get(target_key, []))
        if action in ("friend_request", "friend_accept", "friend_remove", "follow", "unfollow", "block", "unblock"):
            if action == "friend_request":
                privacy = target_econ.get("privacy") or {}
                if not privacy.get("allow_friend_requests", True):
                    raise RuleError("Этот пользователь запретил заявки в друзья.")
                if target_key in viewer_blocks or viewer_key in target_blocks:
                    raise RuleError("Взаимодействие ограничено блокировкой.")
                if target_key in viewer_friends and viewer_key in target_friends:
                    return {"ok": True, "msg": "Вы уже друзья."}
                if any(int(r.get("from") or 0) == int(viewer_id) and int(r.get("to") or 0) == target_id for r in requests):
                    return {"ok": True, "msg": "Заявка уже отправлена."}
                request_id = secrets.token_hex(12)
                requests.append({"id": request_id, "from": int(viewer_id), "to": target_id, "created": time.time()})
                return {"ok": True, "request_id": request_id}
            if action == "friend_accept":
                request_id = str(body.get("request_id") or "")
                request = next((r for r in requests if str(r.get("id") or "") == request_id
                                and int(r.get("to") or 0) == int(viewer_id)
                                and int(r.get("from") or 0) == target_id), None)
                if request is None:
                    # Accepting from the profile may omit the ID; match the incoming request safely.
                    request = next((r for r in requests if int(r.get("to") or 0) == int(viewer_id)
                                    and int(r.get("from") or 0) == target_id), None)
                if request is None:
                    raise RuleError("Заявка уже обработана.")
                if target_key in viewer_blocks or viewer_key in target_blocks:
                    raise RuleError("Сначала снимите блокировку.")
                viewer_friends.add(target_key); target_friends.add(viewer_key)
                friends[viewer_key] = sorted(viewer_friends)
                friends[target_key] = sorted(target_friends)
                graph["requests"] = [r for r in requests if r is not request]
                return {"ok": True}
            if action == "friend_remove":
                viewer_friends.discard(target_key); target_friends.discard(viewer_key)
                friends[viewer_key] = sorted(viewer_friends); friends[target_key] = sorted(target_friends)
                return {"ok": True}
            if action in ("follow", "unfollow"):
                if target_id < 0:
                    follows = graph.setdefault("following", {}).setdefault(viewer_key, [])
                    if action == "follow" and target_key not in follows:
                        follows.append(target_key)
                    elif action == "unfollow" and target_key in follows:
                        follows.remove(target_key)
                else:
                    Kumreddit(B).act(viewer_id, "follow", {
                        "target": player_key(target_id), "enabled": action == "follow",
                    })
                return {"ok": True}
            if action == "block":
                viewer_blocks.add(target_key)
                blocks[viewer_key] = sorted(viewer_blocks)
                viewer_friends.discard(target_key); target_friends.discard(viewer_key)
                friends[viewer_key] = sorted(viewer_friends); friends[target_key] = sorted(target_friends)
                graph["requests"] = [r for r in requests if not (
                    {int(r.get("from") or 0), int(r.get("to") or 0)} == {int(viewer_id), target_id})]
                return {"ok": True}
            if action == "unblock":
                viewer_blocks.discard(target_key)
                blocks[viewer_key] = sorted(viewer_blocks)
                return {"ok": True}
        raise RuleError("Неизвестное действие профиля.")

    def reply(data: dict, status: int = 200):
        return web.json_response(data, status=status,
                                 dumps=lambda value: json.dumps(value, ensure_ascii=False))

    async def authenticate(request):
        try:
            uid = await jarviss_auth.authenticate_request(request)
            return uid
        except Exception as exc:
            print(f"[Jarviss Messenger] auth error: {type(exc).__name__}")
            return None

    async def messenger_handler(request):
        uid = await authenticate(request)
        if uid is None:
            return reply({"ok": False, "msg": "Войди в Kumar через Telegram или логин и пароль."}, 401)
        if not limiter.allow(int(uid)):
            return reply({"ok": False, "msg": "Слишком много запросов. Подожди немного."}, 429)
        if request.content_length is not None and request.content_length > 1_000_000:
            return reply({"ok": False, "msg": "Запрос слишком большой (лимит 1 МБ)."}, 413)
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
                elif section == "relation":
                    try:
                        target = int(body.get("target"))
                    except (TypeError, ValueError):
                        return reply({"ok": False, "msg": "Пользователь не найден."}, 400)
                    result = {"ok": True, "relation": relationship_view(int(uid), target)}
                elif section == "e2ee_key":
                    try:
                        target = int(body.get("user_id"))
                    except (TypeError, ValueError):
                        return reply({"ok": False, "msg": "Пользователь не найден."}, 400)
                    entry = B.get_user_economy(target).get("e2ee_pub") or {}
                    result = {"ok": True, "key": str(entry.get("key") or ""), "ts": float(entry.get("ts") or 0)}
                elif section in ("relation", "requests", "friends", "followers", "following", "common"):
                    from kumar_graph import SocialGraph
                    target = body.get("target", uid)
                    try:
                        target = int(target)
                    except (TypeError, ValueError):
                        return reply({"ok": False, "msg": "Пользователь не найден."}, 400)
                    graph_body = dict(body)
                    graph_body["target"] = target
                    result = SocialGraph(B).view(int(uid), graph_body)
                    result["ok"] = True
                elif section == "profile":
                    try:
                        target_uid = int(body.get("user_id") or uid)
                    except (TypeError, ValueError):
                        return reply({"ok": False, "msg": "Пользователь не найден."}, 400)
                    target_econ = B.get_user_economy(target_uid)
                    card = public_user(B, target_uid, viewer_id=uid, econ=target_econ,
                                       include_private=(target_uid == int(uid)))
                    # Audio is returned only on an explicit profile request, never in user-search lists.
                    # Private profiles do not expose their greeting clip to other users.
                    if not card.get("hidden") and (target_uid == int(uid) or
                            (target_econ.get("privacy") or {}).get("profile_public", True)):
                        music = target_econ.get("social_intro_music") or {}
                        if isinstance(music, dict) and music.get("data"):
                            card["intro_music"] = {
                                "mime": str(music.get("mime") or "audio/mp4"),
                                "data": str(music.get("data") or ""),
                                "duration_ms": 5000,
                                "enabled": bool(target_econ.get("social_intro_music_enabled", True)),
                            }
                    result = {"user": card, "ok": True}
                else:
                    result = KumarMessenger(B).view(uid, body)
                return reply(result)

            action = str(body.get("action") or "").strip().lower()
            if action in ("follow", "unfollow", "friend_request", "friend_accept", "friend_reject",
                          "friend_remove", "block", "unblock"):
                from kumar_graph import SocialGraph
                from kumar_os_roles import can_social
                permission = {
                    "follow": "follow", "unfollow": "unfollow",
                    "friend_request": "friend_request", "friend_accept": "friend_request",
                    "friend_reject": "friend_request", "friend_remove": "friend_request",
                    "block": "message", "unblock": "message",
                }.get(action, action)
                if not can_social(int(uid), permission, econ=B.get_user_economy(int(uid)), app=B):
                    return reply({"ok": False, "msg": "Недостаточно прав."}, 403)
                result = SocialGraph(B).act(int(uid), body)
                await api._save()
                return reply({**result, "ok": True})
            if action in ("friend_request", "friend_accept", "friend_remove", "follow", "unfollow", "block", "unblock"):
                result = await social_action(int(uid), body)
                await api._save()
                return reply(result)
            if action == "profile_update":
                from kumar_identity import update_profile_fields
                ok, msg, card = update_profile_fields(
                    B, int(uid),
                    bio=body.get("bio") if isinstance(body.get("bio"), str) else None,
                    nickname=body.get("nickname") if isinstance(body.get("nickname"), str) else None,
                    username=body.get("username") if isinstance(body.get("username"), str) else None,
                    avatar=body.get("avatar") if isinstance(body.get("avatar"), dict) else None,
                    remove_avatar=bool(body.get("remove_avatar")),
                    cover=body.get("cover") if isinstance(body.get("cover"), dict) else None,
                    remove_cover=bool(body.get("remove_cover")),
                )
                if not ok:
                    return reply({"ok": False, "msg": msg}, 400)
                await api._save()
                return reply({"ok": True, "msg": msg, "user": card})
            if action == "profile_music_update":
                econ = B.get_user_economy(int(uid))
                enabled = body.get("enabled")
                if enabled is not None:
                    econ["social_intro_music_enabled"] = bool(enabled)
                if body.get("remove") is True:
                    econ.pop("social_intro_music", None)
                elif isinstance(body.get("music"), dict):
                    item = body["music"]
                    mime = str(item.get("mime") or "").lower().strip()
                    if mime not in ("audio/mp4", "audio/aac", "audio/mpeg", "audio/ogg", "audio/wav"):
                        return reply({"ok": False, "msg": "Формат аудио не поддерживается."}, 400)
                    encoded = str(item.get("data") or "")
                    try:
                        raw_audio = base64.b64decode(encoded, validate=True)
                    except Exception:
                        raw_audio = b""
                    if not raw_audio or len(raw_audio) > 120_000:
                        return reply({"ok": False, "msg": "Музыкальный фрагмент должен быть до 120 КБ."}, 400)
                    if int(item.get("duration_ms") or 0) != 5000:
                        return reply({"ok": False, "msg": "Нужен аудиофрагмент ровно 5 секунд."}, 400)
                    econ["social_intro_music"] = {
                        "mime": mime, "data": encoded, "duration_ms": 5000,
                    }
                    econ.setdefault("social_intro_music_enabled", True)
                elif enabled is None:
                    return reply({"ok": False, "msg": "Не передан музыкальный фрагмент."}, 400)
                await api._save()
                return reply({"ok": True, "enabled": bool(econ.get("social_intro_music_enabled", True)),
                              "has_music": bool(econ.get("social_intro_music"))})
            if action == "e2ee_set_key":
                key = str(body.get("key") or "").strip()
                try:
                    raw = base64.b64decode(key, validate=True)
                except Exception:
                    raw = b""
                if len(raw) != 91 and len(raw) != 65:  # X.509 P-256 public key (91 bytes) or raw EC point (65)
                    return reply({"ok": False, "msg": "Некорректный ключ шифрования."}, 400)
                B.get_user_economy(int(uid))["e2ee_pub"] = {"key": key, "ts": time.time()}
                await api._save()
                return reply({"ok": True})
            if action == "open_dm":
                try:
                    target_uid = int(body.get("target"))
                except (TypeError, ValueError):
                    return reply({"ok": False, "msg": "Пользователь не найден."}, 400)
                if target_uid < 0 and not await jarviss_accounts.account_exists(-target_uid):
                    return reply({"ok": False, "msg": "Аккаунт Kumar не найден."}, 404)
            elif action == "create_group":
                # Negative ids belong exclusively to registered login/password accounts.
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

    async def music_handler(request):
        uid = await authenticate(request)
        if uid is None:
            return reply({"ok": False, "msg": "Войди в аккаунт Kumar."}, 401)
        if not limiter.allow(int(uid)):
            return reply({"ok": False, "msg": "Слишком много запросов. Подожди немного."}, 429)
        if request.content_length is not None and request.content_length > 12_000:
            return reply({"ok": False, "msg": "Запрос слишком большой."}, 413)
        try:
            body = await request.json()
        except Exception:
            return reply({"ok": False, "msg": "Некорректный JSON."}, 400)
        if not isinstance(body, dict):
            return reply({"ok": False, "msg": "Ожидался JSON-объект."}, 400)
        try:
            result = kumar_music_rooms.act(B, int(uid), body)
            action = str(body.get("action") or "list").lower()
            if action not in ("list", "state"):
                await api._save()
            room_id = str((result.get("room") or {}).get("id") or result.get("room_id") or body.get("room_id") or "")
            room = (B.get_global_data().get("music_rooms") or {}).get("rooms", {}).get(room_id)
            # State reads are polled by clients and must never fan out another
            # music_room event. Broadcasting a read causes every listener to
            # refresh, which creates an unbounded request/event feedback loop.
            if action not in ("list", "state", "library") and room_id and isinstance(room, dict):
                event = {"t": "music_room", "room_id": room_id, "action": action,
                         "room": (result.get("room") if isinstance(result.get("room"), dict) else None)}
                payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
                for member in tuple(room.get("members") or []):
                    try:
                        member_id = int(member)
                    except (TypeError, ValueError):
                        continue
                    for peer_ws in tuple(hub.clients.get(member_id, ())):
                        try:
                            await peer_ws.send_str(payload)
                        except Exception:
                            hub.clients[member_id].discard(peer_ws)
            if action == "share_fragment" and result.get("conversation_id"):
                await hub.publish(B, str(result["conversation_id"]), {
                    "t": "conversation", "conv_id": str(result["conversation_id"])
                })
            return reply(result)
        except RuleError as exc:
            return reply({"ok": False, "msg": str(exc)}, 400)
        except (TypeError, ValueError):
            return reply({"ok": False, "msg": "Проверь параметры музыкальной комнаты."}, 400)
        except Exception as exc:
            print(f"[Jarviss Music] request error: {type(exc).__name__}")
            return reply({"ok": False, "msg": "Ошибка Kumar Music."}, 500)

    async def push_token_handler(request):
        uid = await authenticate(request)
        if uid is None:
            return reply({"ok": False, "msg": "Войди в аккаунт Kumar."}, 401)
        if not limiter.allow(int(uid)):
            return reply({"ok": False, "msg": "Слишком много запросов. Подожди немного."}, 429)
        try:
            body = await request.json()
        except Exception:
            return reply({"ok": False, "msg": "Некорректный JSON."}, 400)
        if not isinstance(body, dict):
            return reply({"ok": False, "msg": "Ожидался JSON-объект."}, 400)
        action = str(body.get("action") or "register").lower()
        token = str(body.get("token") or "").strip()
        if action not in ("register", "unregister") or (action == "register" and not 100 <= len(token) <= 4096):
            return reply({"ok": False, "msg": "Некорректный FCM-токен."}, 400)
        try:
            economy = B.get_user_economy(int(uid))
            tokens = economy.setdefault("fcm_tokens", [])
            if not isinstance(tokens, list):
                tokens = economy["fcm_tokens"] = []
            if action == "register":
                if token not in tokens:
                    tokens.append(token)
                economy["fcm_tokens"] = tokens[-10:]
            else:
                economy["fcm_tokens"] = [x for x in tokens if x != token]
            await api._save()
            return reply({"ok": True, "registered": action == "register"})
        except Exception as exc:
            print(f"[Jarviss Messenger] push token error: {type(exc).__name__}")
            return reply({"ok": False, "msg": "Не удалось сохранить push-токен."}, 500)

    async def log_call(call: dict, reason: str, actor: int = 0) -> None:
        """Write one call record into the chat (once per call): completed / missed / declined / cancelled."""
        if not call or call.get("logged"):
            return
        call["logged"] = True
        try:
            started = call.get("connected_at")
            if started:
                outcome, duration = "completed", max(0, int(time.time() - float(started)))
            else:
                duration = 0
                outcome = "declined" if reason == "decline" else ("cancelled" if reason in ("end", "leave") else "missed")
            cid = str(call.get("conv_id") or "")
            m = messenger_root(B)
            bucket = m.setdefault("messages", {}).setdefault(cid, [])
            now = time.time()
            caller = int(call.get("caller") or 0)
            text = {"completed": "Звонок завершён", "declined": "Звонок отклонён",
                    "cancelled": "Отменённый звонок", "missed": "Пропущенный звонок"}[outcome]
            bucket.append({
                "id": secrets.token_hex(6), "conv_id": cid, "author": caller, "type": "call",
                "text": text, "media": None, "reply_to": None, "reactions": {}, "created": now,
                "edited_ts": 0, "deleted": False, "pinned": False,
                "call": {"outcome": outcome, "duration": duration, "video": bool(call.get("video")),
                         "caller": caller, "by": int(actor or 0)},
            })
            if len(bucket) > 2000:
                del bucket[:-2000]
            conv = (m.get("conversations") or {}).get(cid)
            if isinstance(conv, dict):
                conv["updated_ts"] = now
            await api._save()
            await hub.publish(B, cid, {"t": "conversation", "conv_id": cid})
            if outcome in ("missed", "cancelled"):
                # Stops the ringing notification and leaves a "missed call" one (best-effort).
                for rid in call.get("invitees") or []:
                    try:
                        tokens = B.get_user_economy(int(rid)).get("fcm_tokens") or []
                        if tokens:
                            from kumar_fcm import send_missed_call
                            asyncio.create_task(asyncio.to_thread(
                                send_missed_call, list(tokens), call_id=str(call.get("id") or ""),
                                conv_id=cid, caller_name=str(call.get("caller_name") or ""),
                                video=bool(call.get("video"))))
                    except Exception as exc:
                        print(f"[Kumar FCM] missed-call queue error: {type(exc).__name__}")
        except Exception as exc:
            print(f"[Jarviss Messenger] call log error: {type(exc).__name__}")

    async def call_handler(request):
        uid = await authenticate(request)
        if uid is None:
            return reply({"ok": False, "msg": "Войди в аккаунт Kumar."}, 401)
        try:
            body = await request.json()
        except Exception:
            return reply({"ok": False, "msg": "Некорректный JSON."}, 400)
        if not isinstance(body, dict):
            return reply({"ok": False, "msg": "Ожидался JSON-объект."}, 400)
        if not limiter.allow(int(uid)):
            return reply({"ok": False, "msg": "Слишком много запросов. Подожди немного."}, 429)
        action = str(body.get("action") or "").lower()
        call_id = str(body.get("call_id") or "")[:40]
        try:
            if action == "start":
                conv_id = str(body.get("conv_id") or "")[:40]
                members = (messenger_root(B).get("members") or {}).get(conv_id) or {}
                member_ids = {int(k) for k, v in members.items()
                              if (str(k).lstrip("-").isdigit() and not (v or {}).get("left"))}
                if int(uid) not in member_ids:
                    return reply({"ok": False, "msg": "Ты не участник этого чата."}, 403)
                if len(member_ids) != 2:
                    return reply({"ok": False, "msg": "Пока доступны звонки один на один. Групповые звонки появятся после подключения mesh-соединений."}, 400)
                participants = set(member_ids)
                now = time.time()
                for old_id, old_call in list(hub.calls.items()):
                    invite_expired = now >= float(old_call.get("invite_expires_at") or 0)
                    if old_call.get("ended") or (invite_expired and len(old_call.get("joined", ())) <= 1):
                        await log_call(old_call, "expired")
                        hub.calls.pop(old_id, None)
                now = time.time()
                active = next((c for c in hub.calls.values()
                               if not c.get("ended") and c.get("conv_id") == conv_id
                               and (len(c.get("joined", ())) > 1
                                    or now < float(c.get("invite_expires_at") or 0))), None)
                if active:
                    return reply({"ok": False, "msg": "В этом чате уже идёт звонок.", "call_id": active["id"]}, 409)
                call_id = secrets.token_urlsafe(18)
                invite_expires_at = now + 60.0
                try:
                    caller_name = (await jarviss_accounts.account_username(-int(uid))) if int(uid) < 0 else None
                    caller_name = caller_name or display_name(B, int(uid))
                except Exception:
                    caller_name = "Пользователь Kumar"
                call = {"id": call_id, "conv_id": conv_id, "caller": int(uid),
                        "caller_name": str(caller_name)[:80],
                        "participants": participants, "invitees": sorted(participants - {int(uid)}),
                        "joined": {int(uid)},
                        "created": now, "invite_expires_at": invite_expires_at,
                        "ended": False, "video": bool(body.get("video"))}
                hub.calls[call_id] = call
                # Push is best-effort; active WebSocket delivery remains immediate.
                recipient_ids = participants - {int(uid)}
                for recipient_id in recipient_ids:
                    try:
                        recipient_tokens = B.get_user_economy(int(recipient_id)).get("fcm_tokens") or []
                        if recipient_tokens:
                            from kumar_fcm import send_incoming_call
                            asyncio.create_task(asyncio.to_thread(
                                send_incoming_call, list(recipient_tokens),
                                call_id=call_id, conv_id=conv_id,
                                caller_name=call["caller_name"], video=call["video"],
                            ))
                    except Exception as exc:
                        print(f"[Kumar FCM] queue error: {type(exc).__name__}")
                event = {"t": "call_invite", "call_id": call_id, "conv_id": conv_id,
                         "caller": int(uid), "caller_name": call["caller_name"],
                         "video": call["video"], "expires_at": invite_expires_at}
                for peer in participants - {int(uid)}:
                    for peer_ws in tuple(hub.clients.get(peer, ())):
                        try: await peer_ws.send_json(event)
                        except Exception: pass
                return reply({"ok": True, "call": {"id": call_id, "conv_id": conv_id,
                    "participants": sorted(participants), "joined": [int(uid)], "video": call["video"],
                    "ice_servers": _ice_servers(int(uid))}})
            if action in ("join", "decline", "leave", "end", "state"):
                call = hub.calls.get(call_id)
                if not call or call.get("ended") or int(uid) not in call.get("participants", set()):
                    return reply({"ok": False, "msg": "Звонок недоступен."}, 404)
                if (action == "join" and int(uid) not in call.get("joined", set())
                        and len(call.get("joined", ())) <= 1
                        and time.time() >= float(call.get("invite_expires_at") or 0)):
                    call["ended"] = True
                    call["participants"].clear()
                    await log_call(call, "expired")
                    expired_notice = {"t": "call_ended", "call_id": call_id, "reason": "invite_expired"}
                    for peer in tuple(call.get("joined", ())):
                        for peer_ws in tuple(hub.clients.get(peer, ())):
                            try:
                                await peer_ws.send_json(expired_notice)
                            except Exception:
                                hub.clients[peer].discard(peer_ws)
                    return reply({"ok": False, "msg": "Время ожидания звонка истекло. Попроси собеседника позвонить ещё раз."}, 410)
                notify_peers = set(call["joined"]) - {int(uid)}
                if action == "join":
                    call["joined"].add(int(uid))
                    if len(call["joined"]) >= 2 and not call.get("connected_at"):
                        call["connected_at"] = time.time()
                    notice = {"t": "call_joined", "call_id": call_id, "uid": int(uid)}
                elif action in ("leave", "decline", "end"):
                    if action == "end" and int(uid) != int(call["caller"]):
                        return reply({"ok": False, "msg": "Завершить звонок для всех может инициатор."}, 403)
                    notify_peers = set(call["joined"]) - {int(uid)}
                    call["joined"].discard(int(uid))
                    if action in ("leave", "decline"):
                        call["participants"].discard(int(uid))
                    # A one-to-one call cannot remain active with only one joined peer.
                    if action == "end" or len(call["joined"]) < 2:
                        call["ended"] = True
                        call["participants"].clear()
                        await log_call(call, action, int(uid))
                    notice = {"t": "call_ended" if call["ended"] else "call_left",
                              "call_id": call_id, "uid": int(uid)}
                else:
                    notice = {"t": "call_state", "call_id": call_id}
                for peer in notify_peers:
                    if peer == int(uid): continue
                    for peer_ws in tuple(hub.clients.get(peer, ())):
                        try: await peer_ws.send_json(notice)
                        except Exception: pass
                return reply({"ok": True, "call": {"id": call_id, "joined": sorted(call["joined"]),
                    "participants": sorted(call["participants"]), "ended": call["ended"],
                    "ice_servers": _ice_servers(int(uid))}})
            if action == "invite":
                return reply({"ok": False, "msg": "Добавление участников в активный звонок появится вместе с групповым WebRTC mesh."}, 409)
            return reply({"ok": False, "msg": "Неизвестное действие звонка."}, 400)
        except (TypeError, ValueError):
            return reply({"ok": False, "msg": "Некорректные параметры звонка."}, 400)

    def _ice_servers(uid: int):
        import os
        servers = [{"urls": ["stun:stun.l.google.com:19302", "stun:stun1.l.google.com:19302"]}]
        turn_urls = [x.strip() for x in os.environ.get("KUMAR_TURN_URLS", "").split(",") if x.strip()]
        turn_secret = os.environ.get("KUMAR_TURN_SECRET", "")
        if turn_urls and turn_secret:
            # Coturn REST API credentials: username is expiry:uid and the password
            # is Base64(HMAC-SHA1(shared-secret, username)). Credentials expire
            # automatically, limiting the damage if a client extracts them.
            try:
                ttl = max(300, min(86400, int(os.environ.get("KUMAR_TURN_CREDENTIAL_TTL", "3600"))))
            except (TypeError, ValueError):
                ttl = 3600
            username = f"{int(time.time()) + ttl}:{int(uid)}"
            digest = hmac.new(turn_secret.encode("utf-8"), username.encode("utf-8"), hashlib.sha1).digest()
            credential = base64.b64encode(digest).decode("ascii")
            servers.append({"urls": turn_urls, "username": username, "credential": credential})
        else:
            # Backward-compatible static credentials for existing deployments.
            turn_user = os.environ.get("KUMAR_TURN_USERNAME", "")
            turn_pass = os.environ.get("KUMAR_TURN_CREDENTIAL", "")
            if turn_urls and turn_user and turn_pass:
                servers.append({"urls": turn_urls, "username": turn_user, "credential": turn_pass})
        return servers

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
        # SDP (especially video) can exceed 8 KiB. Keep this above the
        # explicit 24 KiB signaling-payload limit below.
        ws = web.WebSocketResponse(heartbeat=25.0, max_msg_size=32768)
        await ws.prepare(request)
        hub.clients[uid].add(ws)
        await ws.send_json({"t": "hello", "uid": uid})
        # Replay still-valid incoming invitations after a temporary disconnect.
        # This covers app resume/reconnect; durable push delivery is a separate FCM stage.
        now = time.time()
        for call in tuple(hub.calls.values()):
            if call.get("ended") or int(uid) not in call.get("participants", set()):
                continue
            if int(uid) == int(call.get("caller") or 0) or int(uid) in call.get("joined", set()):
                continue
            expires_at = float(call.get("invite_expires_at") or 0)
            if expires_at <= now:
                if len(call.get("joined", ())) <= 1:
                    call["ended"] = True
                    call["participants"].clear()
                    await log_call(call, "expired")
                    expired_notice = {"t": "call_ended", "call_id": call.get("id"), "reason": "invite_expired"}
                    for peer in tuple(call.get("joined", ())):
                        for peer_ws in tuple(hub.clients.get(peer, ())):
                            try:
                                await peer_ws.send_json(expired_notice)
                            except Exception:
                                hub.clients[peer].discard(peer_ws)
                continue
            await ws.send_json({
                "t": "call_invite", "call_id": call["id"], "conv_id": call["conv_id"],
                "caller": int(call["caller"]), "caller_name": str(call.get("caller_name") or "Пользователь Kumar")[:80],
                "video": bool(call.get("video")), "expires_at": expires_at, "replayed": True,
            })
        try:
            async for message in ws:
                if message.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(message.data)
                    except (TypeError, ValueError):
                        data = {}
                    if isinstance(data, dict) and data.get("t") == "ping":
                        await ws.send_json({"t": "pong", "ts": time.time()})
                    elif isinstance(data, dict) and data.get("t") == "call_signal":
                        if not signal_limiter.allow(int(uid)):
                            await ws.send_json({"t": "call_error", "msg": "Слишком много сигналов. Подожди немного."})
                            continue
                        call_id = str(data.get("call_id") or "")[:40]
                        call = hub.calls.get(call_id)
                        if (not call or call.get("ended") or int(uid) not in call.get("participants", set())
                                or int(uid) not in call.get("joined", set())):
                            await ws.send_json({"t": "call_error", "call_id": call_id, "msg": "Звонок уже завершён или доступ запрещён."})
                            continue
                        kind = str(data.get("kind") or "")
                        if kind not in ("offer", "answer", "ice", "renegotiate", "state", "ice_restart_request"):
                            continue
                        payload = data.get("data")
                        if not isinstance(payload, dict):
                            await ws.send_json({"t": "call_error", "call_id": call_id, "msg": "Некорректные данные сигнала."})
                            continue
                        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                        if len(encoded) > 24000:
                            await ws.send_json({"t": "call_error", "call_id": call_id, "msg": "Слишком большой сигнал звонка."})
                            continue
                        event = {"t": "call_signal", "call_id": call_id, "from": int(uid),
                                 "kind": kind, "data": payload}
                        for recipient in tuple(call.get("joined", set())):
                            if recipient == int(uid):
                                continue
                            for peer_ws in tuple(hub.clients.get(recipient, ())):
                                try:
                                    await peer_ws.send_json(event)
                                except Exception:
                                    hub.clients[recipient].discard(peer_ws)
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
    async def _start_update_watch(_app):
        _app["jarviss_update_task"] = asyncio.create_task(jarviss_updates.watch(B, api._save))

    async def _stop_update_watch(_app):
        task = _app.get("jarviss_update_task")
        if task:
            task.cancel()

    app.on_startup.append(_start_update_watch)
    app.on_cleanup.append(_stop_update_watch)
    app.router.add_post("/jarvis/messenger", messenger_handler)
    app.router.add_post("/jarvis/messenger/music", music_handler)
    app.router.add_post("/jarvis/messenger/push-token", push_token_handler)
    app.router.add_post("/jarvis/messenger/ws-ticket", ticket_handler)
    app.router.add_post("/jarvis/messenger/call", call_handler)
    app.router.add_get("/jarvis/messenger/ws", websocket_handler)
