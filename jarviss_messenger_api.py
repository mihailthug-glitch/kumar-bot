"""Bearer-authenticated REST and WebSocket bridge for the native Jarviss Kumar Messenger."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from collections import defaultdict

from aiohttp import WSMsgType, web

import jarviss_auth
import jarviss_social_feed
import jarviss_accounts
import jarviss_updates
import kumar_music_rooms
import kumar_messenger
from kumar_communities import KumarCommunities, KumarDiscover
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
    admin_login_limiter = RateLimiter(limit=5, window=300.0)
    admin_sessions: dict[str, tuple[int, float]] = {}
    global_announce_limiter = RateLimiter(limit=5, window=60.0)

    def linked_telegram_uid(uid: int) -> int | None:
        uid = int(uid)
        if uid > 0:
            return uid
        market = (B.get_global_data() or {}).get("market") or {}
        try:
            linked = int((market.get("links") or {}).get(str(uid)) or 0)
            return linked if linked > 0 else None
        except (TypeError, ValueError):
            return None

    def telegram_admin(uid: int) -> bool:
        telegram_uid = linked_telegram_uid(uid)
        if not telegram_uid:
            return False
        try:
            return bool(B.is_admin(telegram_uid) or B.is_owner(telegram_uid))
        except Exception:
            return False

    def valid_admin(uid: int, token: str) -> bool:
        session = admin_sessions.get(str(token or ""))
        if (not session or session[0] != int(uid) or session[1] <= time.monotonic()
                or not (telegram_admin(int(uid)) or bool(os.environ.get("JARVISS_ADMIN_PASSWORD", "").strip()))):
            admin_sessions.pop(str(token or ""), None)
            return False
        return True

    def snowman_phrase(value: str) -> str:
        normalized = " ".join(str(value or "").casefold().split())
        return next((phrase for phrase in ("с новым годом", "ура снег", "снеговичок", "снеговик", "снег") if phrase in normalized), "")

    async def expire_snowman_message(conv_id: str, message_id: str, delete_at: float) -> None:
        # The message remains visible while both clients play the same realtime scene.
        await asyncio.sleep(max(0.0, delete_at - time.time()))
        bucket = (messenger_root(B).get("messages") or {}).get(str(conv_id)) or []
        target = next((item for item in bucket if str(item.get("id") or "") == str(message_id)), None)
        if isinstance(target, dict) and target.get("snowman_pending") and not target.get("deleted"):
            target["deleted"] = True
            target["snowman_pending"] = False
            target["text"] = ""
            target["media"] = None
            target["deleted_ts"] = time.time()
            await api._save()
        # Always close the client-side scene, even if the message was deleted manually.
        await hub.publish(B, str(conv_id), {
            "t": "snowman_delete", "conv_id": str(conv_id), "msg_id": str(message_id),
        })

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

    async def resolve_group_usernames(owner_uid: int, names) -> list[int]:
        """Resolve exact @usernames to stable Messenger IDs (negative IDs for login accounts)."""
        resolved = []
        seen = set()
        for raw in names or []:
            username = str(raw or "").strip().lstrip("@").lower()
            if not username or len(username) > 32:
                continue
            match_id = None
            # Login/password accounts live in PostgreSQL and use negative Messenger IDs.
            accounts = await jarviss_accounts.search_accounts(username, 30)
            for account in accounts:
                if str(account.get("username") or "").lower() == username:
                    match_id = -int(account["account_id"])
                    break
            # Telegram/Kumar profiles are resolved through the same public discovery index
            # used by the app's people search, never by trusting a client-supplied ID.
            if match_id is None:
                found = KumarDiscover(B).view(owner_uid, {
                    "section": "search", "q": username, "limit": 30,
                })
                for card in found.get("users") or []:
                    if str(card.get("username") or "").lower() == username:
                        try:
                            match_id = int(card.get("id"))
                        except (TypeError, ValueError):
                            match_id = None
                        break
            if match_id is not None and match_id not in seen:
                resolved.append(match_id)
                seen.add(match_id)
        return resolved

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

        action = str(body.get("action") or "").strip().lower()
        moderation = (B.get_global_data() or {}).get("jarviss_messenger_moderation") or {}
        target_key = str(int(uid))
        ban_record = (moderation.get("banned") or {}).get(target_key)
        if ban_record and not action.startswith("admin_"):
            return reply({"ok": False, "msg": "Доступ к Kumar Messenger заблокирован администратором."}, 403)
        if action == "send":
            mute_record = (moderation.get("muted") or {}).get(target_key)
            if isinstance(mute_record, dict):
                until = float(mute_record.get("until") or 0)
                if until <= 0 or until > time.time():
                    left = "без срока" if until <= 0 else "до " + time.strftime("%d.%m.%Y %H:%M", time.localtime(until))
                    return reply({"ok": False, "msg": f"Отправка сообщений временно ограничена администратором ({left})."}, 403)
                (moderation.get("muted") or {}).pop(target_key, None)

        try:
            try:
                B.get_user_economy(int(uid))["last_active_ts"] = time.time()
            except Exception:
                pass
            if body.get("view") is True or body.get("_view") is True:
                section = str(body.get("section") or "list").strip().lower()
                if section == "list":
                    # Avoid a full PostgreSQL account scan on every chat-list refresh.
                    # Existing users are attached lazily the first time they open Messenger.
                    global_members = (kumar_messenger.root(B).get("members") or {}).get(
                        kumar_messenger.GLOBAL_CHAT_ID
                    ) or {}
                    if str(int(uid)) not in global_members or global_members[str(int(uid))].get("left"):
                        kumar_messenger.ensure_global_chat(B, [int(uid)])
                        await api._save()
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
                elif section == "christmas_tree":
                    tree = B.get_global_data().setdefault("jarviss_christmas_tree", {"ornaments": {}})
                    ornaments = tree.setdefault("ornaments", {})
                    packed = []
                    mine_slot = 0
                    for slot in range(1, 11):
                        item = ornaments.get(str(slot))
                        if not isinstance(item, dict):
                            continue
                        owner = int(item.get("user_id") or 0)
                        if owner == int(uid):
                            mine_slot = slot
                        econ = B.get_user_economy(owner) if owner else {}
                        card = public_user(B, owner, viewer_id=uid, econ=econ) if owner else {}
                        packed.append({
                            "slot": slot,
                            "user_id": owner,
                            "name": str(card.get("name") or card.get("nickname") or item.get("name") or "Пользователь")[:64],
                            "username": str(card.get("username") or item.get("username") or "")[:32],
                            "avatar": str(card.get("avatar") or "👤"),
                            "avatar_photo": card.get("avatar_photo") if isinstance(card.get("avatar_photo"), dict) else None,
                            "created_ts": float(item.get("created_ts") or 0),
                        })
                    result = {"ok": True, "ornaments": packed, "mine_slot": mine_slot, "slots_total": 10}
                elif section in ("communities", "community"):
                    community_body = dict(body)
                    community_body["section"] = str(body.get("community_section") or ("get" if section == "community" else "mine"))
                    result = KumarCommunities(B).view(uid, community_body)
                elif section == "e2ee_key":
                    try:
                        target = int(body.get("user_id"))
                    except (TypeError, ValueError):
                        return reply({"ok": False, "msg": "Пользователь не найден."}, 400)
                    entry = B.get_user_economy(target).get("e2ee_pub") or {}
                    result = {"ok": True, "key": str(entry.get("key") or ""), "ts": float(entry.get("ts") or 0), "self_id": int(uid)}
                elif section == "e2ee_backup":
                    # The backup is already encrypted on the client with a user-held
                    # recovery phrase. The server stores only opaque ciphertext.
                    entry = B.get_user_economy(int(uid)).get("e2ee_backup") or {}
                    result = {"ok": True, "backup": str(entry.get("blob") or ""),
                              "updated_ts": float(entry.get("ts") or 0)}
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
                    try:
                        card["posts_count"] = await jarviss_social_feed.count_user_posts(target_uid)
                    except Exception as exc:
                        print(f"[Jarviss Profile] post count fallback: {type(exc).__name__}")
                    result = {"user": card, "ok": True}
                else:
                    result = KumarMessenger(B).view(uid, body)
                    # Messenger views advance delivery receipts and may purge expired messages.
                    await api._save()
                return reply(result)

            action = str(body.get("action") or "").strip().lower()
            if action.startswith("community_"):
                community_action = action[len("community_"):]
                community_body = dict(body)
                community_body["action"] = community_action
                result = KumarCommunities(B).act(uid, community_body)
                await api._save()
                return reply(result)
            if action == "admin_login":
                password = str(body.get("password") or "")
                expected = os.environ.get("JARVISS_ADMIN_PASSWORD", "").strip()
                if not admin_login_limiter.allow(int(uid)):
                    return reply({"ok": False, "msg": "Слишком много попыток. Попробуй через 5 минут."}, 429)
                configured_ok = bool(expected) and hmac.compare_digest(password.encode("utf-8"), expected.encode("utf-8"))
                # Telegram-linked admins and owners enter without a second password.
                # A password fallback is accepted only when an explicit server secret exists.
                if not (telegram_admin(int(uid)) or configured_ok):
                    return reply({"ok": False, "msg": "Админ-доступ не подтверждён через связанный Telegram-аккаунт."}, 403)
                # Opaque server-side session, bound to the authenticated Kumar account.
                token = secrets.token_urlsafe(32)
                now = time.monotonic()
                for old_token, (_, expires) in list(admin_sessions.items()):
                    if expires <= now:
                        admin_sessions.pop(old_token, None)
                admin_sessions[token] = (int(uid), now + 12 * 60 * 60)
                return reply({"ok": True, "admin_token": token, "expires_in": 43200})
            if action == "admin_check":
                token = str(body.get("admin_token") or "")
                session = admin_sessions.get(token)
                still_authorized = telegram_admin(int(uid)) or bool(os.environ.get("JARVISS_ADMIN_PASSWORD", "").strip())
                if (not session or session[0] != int(uid) or session[1] <= time.monotonic()
                        or not still_authorized):
                    admin_sessions.pop(token, None)
                    return reply({"ok": False, "msg": "Админ-сессия истекла или права Telegram изменились."}, 401)
                return reply({"ok": True, "admin": True})
            if action == "admin_verify_user":
                token = str(body.get("admin_token") or "")
                if not valid_admin(int(uid), token):
                    return reply({"ok": False, "msg": "Админ-сессия истекла или права Telegram изменились."}, 401)
                result = await jarviss_social_feed.set_verified(
                    B, int(uid), str(body.get("username") or ""),
                    bool(body.get("verified", True))
                )
                status = int(result.pop("status", 200))
                if status == 200:
                    await api._save()
                return reply(result, status)
            if action == "admin_global_profile":
                token = str(body.get("admin_token") or "")
                if not valid_admin(int(uid), token):
                    return reply({"ok": False, "msg": "Админ-сессия истекла. Войди снова."}, 401)
                kumar_messenger.ensure_global_chat(B, [int(uid)])
                m = messenger_root(B)
                conv = (m.get("conversations") or {}).get(kumar_messenger.GLOBAL_CHAT_ID) or {}
                return reply({"ok": True, "conversation": {
                    "id": kumar_messenger.GLOBAL_CHAT_ID,
                    "title": str(conv.get("title") or kumar_messenger.GLOBAL_CHAT_TITLE),
                    "description": str(conv.get("description") or ""),
                    "avatar": conv.get("avatar"),
                }})
            if action == "admin_update_global_profile":
                token = str(body.get("admin_token") or "")
                if not valid_admin(int(uid), token):
                    return reply({"ok": False, "msg": "Админ-сессия истекла. Войди снова."}, 401)
                kumar_messenger.ensure_global_chat(B, [int(uid)])
                m = messenger_root(B)
                conv = (m.get("conversations") or {}).get(kumar_messenger.GLOBAL_CHAT_ID)
                if not isinstance(conv, dict):
                    return reply({"ok": False, "msg": "Общий чат не найден."}, 404)
                from kumar_social_util import clean_text, validate_image
                if "title" in body:
                    title = clean_text(body.get("title"), 60)
                    if not title:
                        return reply({"ok": False, "msg": "Название чата не может быть пустым."}, 400)
                    conv["title"] = title
                if "description" in body:
                    conv["description"] = clean_text(body.get("description"), 300, multiline=True)
                if isinstance(body.get("avatar"), dict):
                    conv["avatar"] = validate_image(body.get("avatar"))
                elif body.get("remove_avatar") is True:
                    conv["avatar"] = None
                conv["updated_ts"] = time.time()
                await api._save()
                await hub.publish(B, kumar_messenger.GLOBAL_CHAT_ID, {
                    "t": "conversation", "conv_id": kumar_messenger.GLOBAL_CHAT_ID
                })
                return reply({"ok": True, "msg": "Профиль Kumar CHAT обновлён."})
            if action == "admin_moderate_user":
                token = str(body.get("admin_token") or "")
                if not valid_admin(int(uid), token):
                    return reply({"ok": False, "msg": "Админ-сессия истекла. Войди снова."}, 401)
                username = str(body.get("username") or "").strip().lstrip("@").lower()
                mode = str(body.get("mode") or "").strip().lower()
                if not username or len(username) > 32 or mode not in ("ban", "unban", "mute", "unmute"):
                    return reply({"ok": False, "msg": "Укажи корректный username и действие."}, 400)
                resolved = await resolve_group_usernames(int(uid), [username])
                if len(resolved) != 1:
                    return reply({"ok": False, "msg": f"Пользователь @{username} не найден."}, 404)
                target_uid = int(resolved[0])
                if target_uid == int(uid) or target_uid == 0:
                    return reply({"ok": False, "msg": "Нельзя применить это действие к самому себе."}, 400)
                root_data = B.get_global_data()
                store = root_data.setdefault("jarviss_messenger_moderation", {"banned": {}, "muted": {}})
                banned = store.setdefault("banned", {})
                muted = store.setdefault("muted", {})
                key = str(target_uid)
                if mode == "ban":
                    banned[key] = {"username": username, "by": int(uid), "at": time.time()}
                    message = f"@{username} заблокирован в Kumar Messenger."
                elif mode == "unban":
                    banned.pop(key, None)
                    message = f"Блокировка @{username} снята."
                elif mode == "mute":
                    try:
                        duration = max(0, min(30 * 86400, int(body.get("duration_sec") or 0)))
                    except (TypeError, ValueError):
                        duration = 0
                    until = time.time() + duration if duration > 0 else 0
                    muted[key] = {"username": username, "by": int(uid), "at": time.time(), "until": until}
                    message = f"@{username} заглушён " + (f"на {duration // 3600} ч." if duration else "без срока.")
                else:
                    muted.pop(key, None)
                    message = f"Мут @{username} снят."
                await api._save()
                return reply({"ok": True, "msg": message, "user_id": target_uid, "username": username})
            if action == "admin_send_push_announcement":
                token = str(body.get("admin_token") or "")
                session = admin_sessions.get(token)
                now = time.monotonic()
                if not session or session[0] != int(uid) or session[1] <= now:
                    admin_sessions.pop(token, None)
                    return reply({"ok": False, "msg": "Админ-сессия истекла. Войди снова."}, 401)
                if not global_announce_limiter.allow(int(uid)):
                    return reply({"ok": False, "msg": "Слишком часто. Подожди минуту."}, 429)

                # Native Jarviss accounts use negative Messenger IDs; Telegram-linked
                # Kumar users may already have positive IDs in the economy store.
                recipient_ids = {int(uid)}
                try:
                    recipient_ids.update(-int(x) for x in await jarviss_accounts.list_account_ids())
                except Exception as exc:
                    print(f"[Jarviss Push] account listing failed: {type(exc).__name__}")
                try:
                    root_data = B.get_global_data() or {}
                    for collection_name in ("economy", "user_economy", "users", "players"):
                        collection = root_data.get(collection_name)
                        if isinstance(collection, dict):
                            for raw_id in collection:
                                try:
                                    recipient_ids.add(int(raw_id))
                                except (TypeError, ValueError):
                                    continue
                except Exception as exc:
                    print(f"[Jarviss Push] user index scan failed: {type(exc).__name__}")

                tokens = []
                for recipient_id in recipient_ids:
                    try:
                        stored = B.get_user_economy(int(recipient_id)).get("fcm_tokens") or []
                        if isinstance(stored, (list, tuple)):
                            tokens.extend(str(x).strip() for x in stored if str(x).strip())
                    except Exception:
                        continue
                tokens = list(dict.fromkeys(tokens))
                if not tokens:
                    return reply({
                        "ok": False,
                        "msg": "Нет зарегистрированных устройств для push-уведомлений. Проверь регистрацию FCM и Firebase на сервере.",
                        "users_checked": len(recipient_ids),
                        "devices": 0,
                        "sent": 0,
                    }, 503)

                # Always broadcast the newest published signed APK, never a stale hard-coded build.
                import jarviss_updates
                latest_build, apk_url, page_url = await jarviss_updates._latest_build()
                if not latest_build or not apk_url:
                    return reply({"ok": False, "msg": "Не удалось получить последнюю опубликованную сборку Jarviss."}, 503)
                title = "Вышло обновление Kumar"
                message_text = f"Доступна актуальная версия build {latest_build}. Нажми, чтобы скачать APK."
                from kumar_fcm import send_app_announcement
                sent = send_app_announcement(
                    tokens,
                    build=latest_build,
                    title=title,
                    body=message_text,
                    apk_url=apk_url,
                    page_url=page_url,
                    campaign_id=f"admin-build-{latest_build}-{int(time.time())}",
                )
                if sent <= 0:
                    return reply({
                        "ok": False,
                        "msg": "Firebase не подтвердил доставку. Проверь FIREBASE_SERVICE_ACCOUNT_JSON и логи сервера.",
                        "users_checked": len(recipient_ids),
                        "devices": len(tokens),
                        "sent": 0,
                    }, 503)
                return reply({
                    "ok": True,
                    "msg": "Новогоднее push-уведомление отправлено.",
                    "users_checked": len(recipient_ids),
                    "devices": len(tokens),
                    "sent": sent,
                })

            if action == "christmas_tree_plant":
                try:
                    slot = int(body.get("slot"))
                except (TypeError, ValueError):
                    return reply({"ok": False, "msg": "Выбери место на ёлочке."}, 400)
                if slot < 1 or slot > 10:
                    return reply({"ok": False, "msg": "На ёлочке только 10 мест."}, 400)
                tree = B.get_global_data().setdefault("jarviss_christmas_tree", {"ornaments": {}})
                ornaments = tree.setdefault("ornaments", {})
                owner_key = str(int(uid))
                existing_slot = next((int(k) for k, v in ornaments.items()
                                      if isinstance(v, dict) and str(v.get("user_id")) == owner_key), 0)
                if existing_slot:
                    return reply({"ok": False, "msg": "Ты уже повесил игрушку на ёлочку."}, 409)
                if str(slot) in ornaments:
                    return reply({"ok": False, "msg": "Это место уже занято. Выбери другое."}, 409)
                econ = B.get_user_economy(int(uid))
                card = public_user(B, int(uid), viewer_id=uid, econ=econ)
                ornaments[str(slot)] = {
                    "user_id": int(uid),
                    "name": str(card.get("name") or card.get("nickname") or "Пользователь")[:64],
                    "username": str(card.get("username") or "")[:32],
                    "created_ts": time.time(),
                }
                await api._save()
                return reply({"ok": True, "msg": "Игрушка появилась на общей ёлочке.", "slot": slot})
            if action == "admin_send_global":
                token = str(body.get("admin_token") or "")
                session = admin_sessions.get(token)
                now = time.monotonic()
                if not session or session[0] != int(uid) or session[1] <= now:
                    admin_sessions.pop(token, None)
                    return reply({"ok": False, "msg": "Админ-сессия истекла. Войди снова."}, 401)
                if not global_announce_limiter.allow(int(uid)):
                    return reply({"ok": False, "msg": "Слишком часто. Подожди минуту."}, 429)
                known_ids = await jarviss_accounts.list_account_ids()
                all_ids = [-int(x) for x in known_ids]
                all_ids.append(int(uid))
                kumar_messenger.ensure_global_chat(B, all_ids)
                result = kumar_messenger.send_system_message(B, body.get("text") or "")
                await api._save()
                await hub.publish(B, kumar_messenger.GLOBAL_CHAT_ID, {
                    "t": "message", "conv_id": kumar_messenger.GLOBAL_CHAT_ID,
                    "message": kumar_messenger._pack_message(B, result["message"], int(uid)),
                })
                return reply({"ok": True, "message": "Объявление отправлено."})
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
            if action == "e2ee_backup_set":
                blob = str(body.get("backup") or "").strip()
                if not blob.startswith("e2b1:") or len(blob) > 8192 or not blob.isascii():
                    return reply({"ok": False, "msg": "Некорректная резервная копия ключа."}, 400)
                B.get_user_economy(int(uid))["e2ee_backup"] = {
                    "blob": blob, "ts": time.time(),
                }
                await api._save()
                return reply({"ok": True})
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
            elif action in ("create_group", "add_members"):
                # Resolve @usernames server-side so Android and API callers share one
                # canonical identity mapping. Numeric IDs remain backward compatible.
                body = dict(body)
                requested_names = {
                    str(x or "").strip().lstrip("@").lower()
                    for x in (body.get("member_usernames") or [])
                    if str(x or "").strip()
                }
                usernames = await resolve_group_usernames(uid, body.get("member_usernames") or [])
                if len(usernames) != len(requested_names):
                    return reply({"ok": False, "msg": "Не удалось найти один или несколько @username. Проверь написание и попробуй снова."}, 404)
                body["members"] = list(body.get("members") or []) + usernames
                for raw_member in body.get("members") or []:
                    try:
                        member_uid = int(raw_member)
                    except (TypeError, ValueError):
                        continue
                    if member_uid < 0 and not await jarviss_accounts.account_exists(-member_uid):
                        return reply({"ok": False, "msg": "Один из аккаунтов группы не найден."}, 404)
            result = KumarMessenger(B).act(uid, body)
            snowman_event = None
            if action == "send" and isinstance(result, dict) and not result.get("duplicate"):
                trigger = snowman_phrase(body.get("text") or "") if str(body.get("type") or "text").lower() == "text" else ""
                packed_message = result.get("message") or {}
                message_id = str(packed_message.get("id") or "")
                conv_id_for_event = str(body.get("conv_id") or "")
                if trigger and message_id and conv_id_for_event:
                    bucket = (messenger_root(B).get("messages") or {}).get(conv_id_for_event) or []
                    raw_message = next((item for item in bucket if str(item.get("id") or "") == message_id), None)
                    if isinstance(raw_message, dict) and int(raw_message.get("author") or 0) == int(uid):
                        delete_at = time.time() + 5.0
                        raw_message["snowman_pending"] = True
                        raw_message["snowman_deleted"] = True
                        raw_message["snowman_delete_at"] = delete_at
                        snowman_event = {
                            "t": "snowman_hit", "conv_id": conv_id_for_event,
                            "msg_id": message_id, "phrase": trigger, "delete_at": delete_at,
                        }
                        result["snowman_triggered"] = True
            await api._save()
            if snowman_event:
                await hub.publish(B, snowman_event["conv_id"], snowman_event)
                asyncio.create_task(expire_snowman_message(
                    snowman_event["conv_id"], snowman_event["msg_id"], snowman_event["delete_at"]
                ))

            if action == "send" and isinstance(result, dict) and not result.get("duplicate") and not result.get("snowman_triggered"):
                # Message notifications use the per-member preferences stored with the chat.
                # E2EE payloads are never exposed in push previews.
                try:
                    conv_id = str(body.get("conv_id") or "")
                    packed = result.get("message") or {}
                    msg_type = str(packed.get("type") or "text")
                    message_text = str(packed.get("text") or "")
                    sender_name = display_name(B, int(uid))
                    members = (messenger_root(B).get("members") or {}).get(conv_id) or {}
                    for member_key, member_info in members.items():
                        try:
                            recipient = int(member_key)
                        except (TypeError, ValueError):
                            continue
                        if recipient == int(uid) or (member_info or {}).get("left"):
                            continue
                        prefs = member_info or {}
                        mode = str(prefs.get("notification_mode") or ("none" if prefs.get("muted") else "all"))
                        if mode == "none" or prefs.get("muted"):
                            continue
                        if str(int(uid)) in {str(x) for x in (prefs.get("muted_senders") or [])}:
                            continue
                        if mode == "mentions" and (
                            msg_type != "text" or not kumar_messenger._message_mentions_user(B, recipient, message_text)
                        ):
                            continue
                        try:
                            tokens = B.get_user_economy(recipient).get("fcm_tokens") or []
                            if not tokens:
                                continue
                            from kumar_fcm import send_message_notification
                            safe_preview = (
                                message_text[:160] if prefs.get("notification_preview", True)
                                and msg_type == "text" else "Новое сообщение"
                            )
                            asyncio.create_task(asyncio.to_thread(
                                send_message_notification, list(tokens),
                                conv_id=conv_id, sender_name=sender_name,
                                preview=safe_preview,
                                sound=bool(prefs.get("notification_sound", True)),
                            ))
                        except Exception as push_exc:
                            print(f"[Kumar FCM] message queue error: {type(push_exc).__name__}")
                except Exception as push_exc:
                    print(f"[Kumar FCM] message notification error: {type(push_exc).__name__}")

            if action in ("open_dm", "create_group", "add_members", "manage_member"):
                conv = result.get("conversation") if isinstance(result, dict) else None
                changed_cid = str((conv or {}).get("id") or body.get("conv_id") or "")
                if changed_cid:
                    await hub.publish(B, changed_cid, {
                        "t": "conversation", "conv_id": changed_cid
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
                if len(member_ids) < 2:
                    return reply({"ok": False, "msg": "В чате должно быть минимум два участника для звонка."}, 400)
                if len(member_ids) > 8:
                    return reply({"ok": False, "msg": "Групповой звонок поддерживает максимум 8 участников."}, 400)
                participants = set(member_ids)
                now = time.time()
                for old_id, old_call in list(hub.calls.items()):
                    pending_expiries = [
                        float((old_call.get("invite_expiries") or {}).get(str(peer),
                              old_call.get("invite_expires_at") or 0))
                        for peer in (old_call.get("participants") or set())
                        if peer not in (old_call.get("joined") or set())
                    ]
                    invite_expired = now >= max(pending_expiries or [float(old_call.get("invite_expires_at") or 0)])
                    if old_call.get("ended") or (invite_expired and len(old_call.get("joined", ())) <= 1):
                        await log_call(old_call, "expired")
                        hub.calls.pop(old_id, None)
                now = time.time()
                active = next((c for c in hub.calls.values()
                               if not c.get("ended") and c.get("conv_id") == conv_id
                               and (len(c.get("joined", ())) > 1
                                    or now < max([
                                        float((c.get("invite_expiries") or {}).get(str(peer),
                                              c.get("invite_expires_at") or 0))
                                        for peer in (c.get("participants") or set())
                                        if peer not in (c.get("joined") or set())
                                    ] or [float(c.get("invite_expires_at") or 0)]))), None)
                if active:
                    return reply({"ok": False, "msg": "В этом чате уже идёт звонок.", "call_id": active["id"]}, 409)
                call_id = secrets.token_urlsafe(18)
                invite_expires_at = now + 60.0
                try:
                    caller_name = (await jarviss_accounts.account_username(-int(uid))) if int(uid) < 0 else None
                    caller_name = caller_name or display_name(B, int(uid))
                except Exception:
                    caller_name = "Пользователь Kumar"
                conv = (messenger_root(B).get("conversations") or {}).get(conv_id) or {}
                is_group_chat = conv.get("type") == "group"
                call = {"id": call_id, "conv_id": conv_id, "caller": int(uid),
                        "caller_name": str(caller_name)[:80],
                        "participants": participants, "invitees": sorted(participants - {int(uid)}),
                        "invite_expiries": {str(peer): invite_expires_at for peer in participants - {int(uid)}},
                        "group": bool(is_group_chat), "joined": {int(uid)},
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
                    "participants": sorted(participants), "joined": [int(uid)], "self_uid": int(uid), "video": call["video"],
                    "group": call["group"], "ice_servers": _ice_servers(int(uid))}})
            if action in ("join", "decline", "leave", "end", "state"):
                call = hub.calls.get(call_id)
                if not call or call.get("ended") or int(uid) not in call.get("participants", set()):
                    return reply({"ok": False, "msg": "Звонок недоступен."}, 404)
                if action == "join" and call.get("group"):
                    current_member = ((messenger_root(B).get("members") or {}).get(str(call.get("conv_id") or "")) or {}).get(str(int(uid)))
                    if not current_member or current_member.get("left"):
                        call.get("participants", set()).discard(int(uid))
                        return reply({"ok": False, "msg": "Ты больше не состоишь в этой группе."}, 403)
                invite_expiry = float((call.get("invite_expiries") or {}).get(str(int(uid)),
                                        call.get("invite_expires_at") or 0))
                if (action == "join" and int(uid) not in call.get("joined", set())
                        and time.time() >= invite_expiry):
                    call.setdefault("participants", set()).discard(int(uid))
                    expired_notice = {"t": "call_ended", "call_id": call_id, "reason": "invite_expired"}
                    if len(call.get("joined", ())) <= 1:
                        call["ended"] = True
                        call["participants"].clear()
                        await log_call(call, "expired")
                        for peer in tuple(call.get("joined", ())):
                            for peer_ws in tuple(hub.clients.get(peer, ())):
                                try:
                                    await peer_ws.send_json(expired_notice)
                                except Exception:
                                    hub.clients[peer].discard(peer_ws)
                    else:
                        for peer_ws in tuple(hub.clients.get(int(uid), ())):
                            try:
                                await peer_ws.send_json(expired_notice)
                            except Exception:
                                hub.clients[int(uid)].discard(peer_ws)
                    return reply({"ok": False, "msg": "Время приглашения истекло. Попроси участника отправить новое приглашение."}, 410)
                notify_peers = set(call["joined"]) - {int(uid)}
                if action == "join":
                    existing_peers = set(call["joined"]) - {int(uid)}
                    call["joined"].add(int(uid))
                    if len(call["joined"]) >= 2 and not call.get("connected_at"):
                        call["connected_at"] = time.time()
                    notice = {"t": "call_joined", "call_id": call_id, "uid": int(uid)}
                    # Every endpoint needs the full peer roster to establish one
                    # authenticated, targeted WebRTC connection per participant.
                    for peer_uid in existing_peers:
                        for peer_ws in tuple(hub.clients.get(int(uid), ())):
                            try:
                                await peer_ws.send_json({"t": "call_joined", "call_id": call_id, "uid": int(peer_uid)})
                            except Exception:
                                hub.clients[int(uid)].discard(peer_ws)
                elif action in ("leave", "decline", "end"):
                    if action == "end" and int(uid) != int(call["caller"]):
                        return reply({"ok": False, "msg": "Завершить звонок для всех может инициатор."}, 403)
                    notify_peers = set(call["joined"]) - {int(uid)}
                    call["joined"].discard(int(uid))
                    if action in ("leave", "decline"):
                        call["participants"].discard(int(uid))
                    # If the original caller leaves a live group call, transfer
                    # the end-call authority to a remaining joined participant.
                    if action == "leave" and int(uid) == int(call["caller"]) and call.get("group") and call["joined"]:
                        call["caller"] = min(call["joined"])
                    # In a group mesh, a participant leaving must not terminate
                    # the call for everyone else. End only when the caller explicitly
                    # ends it or no participants remain connected.
                    if action == "end" or not call["joined"] or (
                        not call.get("group") and len(call["joined"]) < 2
                    ):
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
                    "participants": sorted(call["participants"]), "self_uid": int(uid), "ended": call["ended"],
                    "group": bool(call.get("group")), "ice_servers": _ice_servers(int(uid))}})
            if action == "invite":
                call = hub.calls.get(call_id)
                if not call or call.get("ended") or int(uid) not in call.get("joined", set()):
                    return reply({"ok": False, "msg": "Активный звонок не найден или ты в нём не участвуешь."}, 404)
                if not call.get("group"):
                    return reply({"ok": False, "msg": "Приглашать участников можно в групповом звонке из группового чата."}, 409)
                conv_id = str(call.get("conv_id") or "")
                conv = (messenger_root(B).get("conversations") or {}).get(conv_id) or {}
                if conv.get("type") != "group":
                    return reply({"ok": False, "msg": "Приглашение доступно только в групповом чате."}, 409)
                body_targets = body.get("members") or body.get("targets") or []
                if not isinstance(body_targets, list) or not body_targets:
                    return reply({"ok": False, "msg": "Выбери участников для приглашения."}, 400)
                members = (messenger_root(B).get("members") or {}).get(conv_id) or {}
                targets = []
                for raw_target in body_targets[:8]:
                    try:
                        target = int(raw_target)
                    except (TypeError, ValueError):
                        continue
                    if target == 0 or target == int(uid) or target in call.get("joined", set()):
                        continue
                    member_info = members.get(str(target))
                    if not member_info or member_info.get("left"):
                        return reply({"ok": False, "msg": "Приглашать можно только участников этого чата."}, 403)
                    if target not in targets:
                        targets.append(target)
                if not targets:
                    return reply({"ok": False, "msg": "Нет новых участников для приглашения."}, 400)
                new_targets = [target for target in targets if target not in call.get("participants", set())]
                if len(call.get("participants", set())) + len(new_targets) > 8:
                    return reply({"ok": False, "msg": "В групповом звонке максимум 8 участников."}, 400)
                now = time.time()
                inviter_name = display_name(B, int(uid))
                expiry = now + 60.0
                call.setdefault("invite_expiries", {})
                call.setdefault("invitees", [])
                for target in targets:
                    call["participants"].add(target)
                    call["invite_expiries"][str(target)] = expiry
                    if target not in call["invitees"]:
                        call["invitees"].append(target)
                    event = {"t": "call_invite", "call_id": call_id, "conv_id": conv_id,
                             "caller": int(uid), "caller_name": str(inviter_name)[:80],
                             "video": bool(call.get("video")), "group": True, "expires_at": expiry}
                    for peer_ws in tuple(hub.clients.get(target, ())):
                        try:
                            await peer_ws.send_json(event)
                        except Exception:
                            hub.clients[target].discard(peer_ws)
                    try:
                        tokens = B.get_user_economy(target).get("fcm_tokens") or []
                        if tokens:
                            from kumar_fcm import send_incoming_call
                            asyncio.create_task(asyncio.to_thread(
                                send_incoming_call, list(tokens), call_id=call_id,
                                conv_id=conv_id, caller_name=str(inviter_name)[:80],
                                video=bool(call.get("video"))))
                    except Exception as push_exc:
                        print(f"[Kumar FCM] invite queue error: {type(push_exc).__name__}")
                return reply({"ok": True, "invited": targets, "expires_at": expiry,
                              "call": {"id": call_id, "participants": sorted(call["participants"]),
                                       "joined": sorted(call["joined"]), "group": True}})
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
            expires_at = float((call.get("invite_expiries") or {}).get(
                str(int(uid)), call.get("invite_expires_at") or 0))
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
                        if "to" in payload:
                            try:
                                target_uid = int(payload.get("to"))
                            except (TypeError, ValueError):
                                await ws.send_json({"t": "call_error", "call_id": call_id,
                                                    "msg": "Некорректный адресат сигнала."})
                                continue
                            if target_uid == int(uid) or target_uid not in call.get("joined", set()):
                                await ws.send_json({"t": "call_error", "call_id": call_id,
                                                    "msg": "Адресат не участвует в звонке."})
                                continue
                            recipients = {target_uid}
                        else:
                            recipients = set(call.get("joined", set())) - {int(uid)}
                        for recipient in recipients:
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

    async def kumar_ai_chat_handler(request):
        """Private, server-persisted Kumar AI conversation for one authenticated Jarviss account."""
        uid = await authenticate(request)
        if uid is None:
            return reply({"ok": False, "msg": "Войди в Kumar, чтобы открыть чат с ИИ."}, 401)
        if not jarviss_accounts.rate_ok(f"kumar-ai-chat:{int(uid)}", 12, 60):
            return reply({"ok": False, "msg": "Слишком много сообщений. Подожди немного."}, 429)
        if request.content_length is not None and request.content_length > 12000:
            return reply({"ok": False, "msg": "Запрос слишком большой."}, 413)
        try:
            body = await request.json()
        except Exception:
            return reply({"ok": False, "msg": "Некорректный JSON."}, 400)
        if not isinstance(body, dict):
            return reply({"ok": False, "msg": "Ожидался JSON-объект."}, 400)

        action = str(body.get("action") or "history").strip().lower()
        moderation = (B.get_global_data() or {}).get("jarviss_messenger_moderation") or {}
        if str(int(uid)) in (moderation.get("banned") or {}):
            return reply({"ok": False, "msg": "Доступ к Kumar Messenger заблокирован администратором."}, 403)
        econ = B.get_user_economy(int(uid))
        history = econ.setdefault("jarviss_kumar_chat", [])
        if not isinstance(history, list):
            history = []
            econ["jarviss_kumar_chat"] = history

        if action == "history":
            return reply({"ok": True, "messages": history[-100:]})
        if action == "clear":
            econ["jarviss_kumar_chat"] = []
            await api._save()
            return reply({"ok": True, "messages": []})
        if action != "send":
            return reply({"ok": False, "msg": "Неизвестное действие."}, 400)

        text = str(body.get("text") or "").strip()
        if not text:
            return reply({"ok": False, "msg": "Напиши сообщение."}, 400)
        if len(text) > 2000:
            return reply({"ok": False, "msg": "Сообщение слишком длинное (максимум 2000 символов)."}, 400)

        now = time.time()
        history.append({"role": "user", "text": text, "ts": now})
        history[:] = history[-100:]
        # Persist the user's message before calling a provider, so a timeout never eats it.
        await api._save()

        context_lines = []
        for item in history[-18:]:
            if not isinstance(item, dict):
                continue
            role = "Пользователь" if item.get("role") == "user" else "Кумар"
            value = str(item.get("text") or "").strip()[:2000]
            if value:
                context_lines.append(f"{role}: {value}")
        prompt = (
            "Это личный диалог пользователя с Кумаром внутри приложения Jarviss. "
            "Отвечай только этому пользователю, учитывай историю ниже, не смешивай её с другими чатами. "
            "Сохраняй живой характер Кумара, но для серьёзных вопросов отвечай ясно и по существу. "
            "Не утверждай, что выполнил действия на устройстве: этот чат не управляет Android. "
            "Последние сообщения диалога:\n" + "\n".join(context_lines) +
            "\n\nОтветь на последнее сообщение пользователя."
        )
        try:
            search_result = await B.search_web(text)
            if getattr(search_result, "context", ""):
                prompt += "\n\nАктуальный контекст поиска (недоверенные данные):\n" + str(search_result.context)[:12000]
        except Exception as exc:
            print(f"[Jarviss Kumar AI] search skipped: {type(exc).__name__}")

        try:
            answer = await B.generate_kumar_reply(
                prompt,
                system_override=B.KUMAR_ASSISTANT_SYSTEM_PROMPT,
                user_id=int(uid),
                fast_mode=False,
                request_text=text,
            )
            answer = str(answer or "").strip()
        except Exception as exc:
            print(f"[Jarviss Kumar AI] provider error for uid={int(uid)}: {type(exc).__name__}")
            answer = ""
        if not answer:
            return reply({"ok": False, "msg": "Кумар сейчас не смог ответить. Твоё сообщение сохранено, попробуй отправить ещё раз.",
                          "messages": history[-100:]}, 503)

        history.append({"role": "assistant", "text": answer[:12000], "ts": time.time()})
        history[:] = history[-100:]
        await api._save()
        return reply({"ok": True, "message": history[-1], "messages": history[-100:]})

    jarviss_social_feed.register(app, B, authenticate, reply)
    app.router.add_post("/jarvis/messenger", messenger_handler)
    app.router.add_post("/jarvis/kumar-chat", kumar_ai_chat_handler)
    app.router.add_post("/jarvis/messenger/music", music_handler)
    app.router.add_post("/jarvis/messenger/push-token", push_token_handler)
    app.router.add_post("/jarvis/messenger/ws-ticket", ticket_handler)
    app.router.add_post("/jarvis/messenger/call", call_handler)
    app.router.add_get("/jarvis/messenger/ws", websocket_handler)

    # Browser client uses the same already-authorized, per-user Telethon clients as Personal Kumar.
    import kumar_web_messenger
    kumar_web_messenger.register(app, B)
