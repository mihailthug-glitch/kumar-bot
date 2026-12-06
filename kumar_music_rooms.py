"""Shared, authenticated Kumar Music rooms for Jarviss Messenger.

Room state lives in the bot's persistent global data. Playback positions are anchored
to server time so clients can correct drift after reconnecting.
"""
from __future__ import annotations

import os
import secrets
import time
from urllib.parse import urlparse

import kumar_music as MU
from kumar_gameplay import RuleError
from kumar_messenger import root as messenger_root, KumarMessenger

MAX_ROOM_MEMBERS = 50
MAX_QUEUE = 100
MAX_FRAGMENT_MS = 60_000
MAX_POSITION_MS = 6 * 60 * 60 * 1000
MAX_ROOM_CHAT = 100
MAX_EXTERNAL_QUEUE = 50


def _external_link(value: str) -> tuple[str, str]:
    raw = str(value or "").strip()
    if len(raw) > 2048:
        raise RuleError("Ссылка слишком длинная.")
    parsed = urlparse(raw)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise RuleError("Нужна корректная HTTPS-ссылка YouTube или SoundCloud.")
    host = parsed.hostname.lower().rstrip(".")
    if host in {"youtu.be", "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
        provider = "youtube"
    elif host in {"soundcloud.com", "www.soundcloud.com", "m.soundcloud.com", "on.soundcloud.com"}:
        provider = "soundcloud"
    else:
        raise RuleError("Пока поддерживаются только YouTube и SoundCloud.")
    return provider, raw


def _start_external(room: dict, item: dict, now: float) -> None:
    room["current_external"] = {
        **{k: item[k] for k in ("provider", "url", "title", "sender_id") if k in item},
        "play_id": secrets.token_hex(6),
    }
    room["current_track"] = None
    room["position_ms"] = 0
    room["playing"] = True
    room["started_at"] = now


def _root(B) -> dict:
    data = B.get_global_data().setdefault("music_rooms", {})
    data.setdefault("rooms", {})
    return data


def _uid(value) -> str:
    try:
        uid = int(value)
    except (TypeError, ValueError):
        raise RuleError("Пользователь не найден.")
    if uid == 0 or abs(uid) > 10**15:
        raise RuleError("Пользователь не найден.")
    return str(uid)


def _conversation(B, conv_id: str, uid: int) -> tuple[dict, dict]:
    m = messenger_root(B)
    conv = (m.get("conversations") or {}).get(str(conv_id))
    members = (m.get("members") or {}).get(str(conv_id)) or {}
    info = members.get(_uid(uid))
    if not conv or not info or info.get("left"):
        raise RuleError("Музыкальная комната доступна только участникам чата.")
    return conv, members


def _room(B, room_id: str, uid: int) -> dict:
    room = (_root(B).get("rooms") or {}).get(str(room_id))
    if not isinstance(room, dict) or room.get("closed"):
        raise RuleError("Музыкальная комната не найдена или закрыта.")
    if _uid(uid) not in (room.get("members") or []):
        raise RuleError("Сначала войди в музыкальную комнату.")
    # The source chat is authoritative. Prune room members who were removed
    # from it, and elect a new host if the previous host lost access.
    _conv, chat_members = _conversation(B, str(room.get("conversation_id") or ""), uid)
    active_members = [
        member_id for member_id in (room.get("members") or [])
        if (chat_members.get(str(member_id)) or {}).get("left") is not True
    ]
    room["members"] = active_members
    if not active_members:
        room["closed"] = True
        room["playing"] = False
        raise RuleError("В музыкальной комнате больше нет участников.")
    if str(room.get("owner") or "") not in {str(x) for x in active_members}:
        room["owner"] = int(active_members[0])
    return room


def _track(B, track_id: str) -> dict:
    store = MU.store_of(B.get_global_data())
    track = MU.find_track(store, str(track_id))
    if not track:
        raise RuleError("Трек не найден в библиотеке Kumar Music.")
    return track


def _position(room: dict, now: float | None = None) -> int:
    now = time.time() if now is None else float(now)
    pos = max(0, int(room.get("position_ms") or 0))
    if room.get("playing") and room.get("started_at"):
        pos += max(0, int((now - float(room["started_at"])) * 1000))
    return min(MAX_POSITION_MS, pos)


def snapshot(room: dict, uid: int, now: float | None = None) -> dict:
    now = time.time() if now is None else float(now)
    return {
        "room": {
            "id": str(room["id"]),
            "title": str(room.get("title") or "Kumar Music"),
            "conversation_id": str(room.get("conversation_id") or ""),
            "owner": int(room.get("owner") or 0),
            "members": [int(x) for x in room.get("members") or []],
            "queue": list(room.get("queue") or []),
            "current_track": room.get("current_track"),
            "playing": bool(room.get("playing")),
            "position_ms": _position(room, now),
            "server_time": now,
            "started_at": float(room.get("started_at") or 0),
            "is_host": int(room.get("owner") or 0) == int(uid),
            "chat": list(room.get("chat") or [])[-MAX_ROOM_CHAT:],
            "external_queue": list(room.get("external_queue") or [])[-MAX_EXTERNAL_QUEUE:],
            "current_external": room.get("current_external"),
        },
        "ok": True,
    }


def act(B, uid: int, body: dict) -> dict:
    uid = int(uid)
    action = str(body.get("action") or "list").strip().lower()
    rooms = _root(B)["rooms"]

    if action == "list":
        out = []
        for room in rooms.values():
            if room.get("closed") or _uid(uid) not in (room.get("members") or []):
                continue
            try:
                _conversation(B, str(room.get("conversation_id") or ""), uid)
            except RuleError:
                continue
            out.append(snapshot(room, uid)["room"])
        out.sort(key=lambda x: x["id"])
        return {"rooms": out, "ok": True}

    if action == "library":
        directory = MU.music_dir(os.path.dirname(os.path.abspath(__file__)))
        tracks = MU.public_list(MU.store_of(B.get_global_data()), directory)
        return {"tracks": tracks, "ok": True}

    if action == "create":
        conv_id = str(body.get("conv_id") or "").strip()[:40]
        conv, _members = _conversation(B, conv_id, uid)
        # One shared room per chat: the next participant opening Music joins the same room.
        existing = next((r for r in reversed(list(rooms.values()))
                         if not r.get("closed") and r.get("conversation_id") == conv_id), None)
        if existing:
            members = existing.setdefault("members", [])
            if _uid(uid) not in members:
                if len(members) >= MAX_ROOM_MEMBERS:
                    raise RuleError("В комнате уже 50 участников.")
                members.append(_uid(uid))
            return snapshot(existing, uid)
        room_id = secrets.token_urlsafe(9)
        room = {
            "id": room_id,
            "title": " ".join(str(body.get("title") or "Kumar Music").split())[:60] or "Kumar Music",
            "conversation_id": conv_id,
            "owner": uid,
            "members": [_uid(uid)],
            "queue": [],
            "external_queue": [],
            "chat": [],
            "current_track": None,
            "current_external": None,
            "playing": False,
            "position_ms": 0,
            "started_at": 0.0,
            "created_at": time.time(),
            "closed": False,
        }
        rooms[room_id] = room
        return snapshot(room, uid)

    room_id = str(body.get("room_id") or "").strip()[:40]
    if action == "join":
        room = rooms.get(room_id)
        if not isinstance(room, dict) or room.get("closed"):
            raise RuleError("Музыкальная комната не найдена.")
        _conversation(B, str(room.get("conversation_id") or ""), uid)
        members = room.setdefault("members", [])
        if _uid(uid) not in members:
            if len(members) >= MAX_ROOM_MEMBERS:
                raise RuleError("В комнате уже 50 участников.")
            members.append(_uid(uid))
        return snapshot(room, uid)

    room = _room(B, room_id, uid)
    now = time.time()

    if action == "state":
        return snapshot(room, uid, now)

    if action == "send_link":
        conv, _members = _conversation(B, str(room.get("conversation_id") or ""), uid)
        provider, url = _external_link(body.get("url"))
        title = " ".join(str(body.get("title") or "").split())[:120]
        message = {
            "message_id": secrets.token_hex(8), "type": "link", "provider": provider,
            "url": url, "title": title or ("YouTube" if provider == "youtube" else "SoundCloud"),
            "sender_id": uid, "created_at": now,
        }
        chat = room.setdefault("chat", [])
        chat.append(message)
        del chat[:-MAX_ROOM_CHAT]
        item = {**message, "queue_id": secrets.token_hex(6), "added_by": uid}
        # A pasted link starts playing for the whole room right away, whether or not
        # anyone else is connected: server time is the single source of truth, and
        # late joiners catch up from the anchored position.
        _start_external(room, item, now)
        return {**snapshot(room, uid, now), "message": message, "queued": item}

    if action == "play_external":
        queue_id = str(body.get("queue_id") or "")[:24]
        item = next((x for x in room.get("external_queue") or [] if x.get("queue_id") == queue_id), None)
        if item is None:
            raise RuleError("Ссылка не найдена в очереди.")
        room["external_queue"].remove(item)
        _start_external(room, item, now)
        return snapshot(room, uid, now)

    if action == "external_ended":
        current = room.get("current_external") or {}
        if not current or str(current.get("play_id") or "") != str(body.get("play_id") or ""):
            return snapshot(room, uid, now)  # already advanced by another client
        queue = room.setdefault("external_queue", [])
        if queue:
            _start_external(room, queue.pop(0), now)
        else:
            room["playing"] = False
            room["position_ms"] = 0
            room["started_at"] = 0.0
        return snapshot(room, uid, now)

    if action in ("resume_external", "pause_external", "seek_external"):
        if not room.get("current_external"):
            raise RuleError("Внешний трек не выбран.")
        if action == "resume_external":
            room["playing"] = True
            room["started_at"] = now
        elif action == "pause_external":
            room["position_ms"] = _position(room, now)
            room["playing"] = False
            room["started_at"] = 0.0
        else:
            try:
                pos = int(body.get("position_ms"))
            except (TypeError, ValueError):
                raise RuleError("Некорректная позиция.")
            room["position_ms"] = max(0, min(MAX_POSITION_MS, pos))
            if room.get("playing"):
                room["started_at"] = now
        return snapshot(room, uid, now)

    if action == "leave":
        room["members"] = [x for x in room.get("members") or [] if x != _uid(uid)]
        if not room["members"]:
            room["closed"] = True
            room["playing"] = False
        elif int(room.get("owner") or 0) == uid:
            room["owner"] = int(room["members"][0])
        return {"room_id": room_id, "closed": bool(room.get("closed")), "ok": True}

    if action == "enqueue":
        track = _track(B, str(body.get("track_id") or ""))
        queue = room.setdefault("queue", [])
        if len(queue) >= MAX_QUEUE:
            raise RuleError("Очередь заполнена.")
        queue_item = {
            "queue_id": secrets.token_hex(6),
            "track_id": str(track.get("id")),
            "title": str(track.get("title") or "Без названия")[:80],
            "by": str(track.get("by") or "")[:40],
            "added_by": uid,
        }
        queue.append(queue_item)
        return {**snapshot(room, uid, now), "queued": queue_item}

    if action == "remove":
        queue_id = str(body.get("queue_id") or "")[:24]
        item = next((x for x in room.get("queue") or [] if x.get("queue_id") == queue_id), None)
        if not item:
            raise RuleError("Элемент очереди не найден.")
        if int(room.get("owner") or 0) != uid and int(item.get("added_by") or 0) != uid:
            raise RuleError("Убрать трек может добавивший его или ведущий комнаты.")
        room["queue"].remove(item)
        return snapshot(room, uid, now)

    if action in ("play", "pause", "seek", "next"):
        if action == "next" and body.get("ended_track_id"):
            # Every client reports "track ended"; only the first report advances the room.
            current = room.get("current_track") or {}
            if str(current.get("track_id") or "") != str(body.get("ended_track_id")):
                return snapshot(room, uid, now)
        if action == "play":
            requested = str(body.get("track_id") or "")
            if requested:
                room["current_external"] = None
                track = _track(B, requested)
                room["current_track"] = {
                    "track_id": str(track.get("id")),
                    "title": str(track.get("title") or "Без названия")[:80],
                    "by": str(track.get("by") or "")[:40],
                }
                room["queue"] = [x for x in room.get("queue") or [] if x.get("track_id") != requested]
                room["position_ms"] = max(0, min(MAX_POSITION_MS, int(body.get("position_ms") or 0)))
            elif not room.get("current_track") and room.get("queue"):
                room["current_external"] = None
                item = room["queue"].pop(0)
                track = _track(B, item["track_id"])
                room["current_track"] = {"track_id": str(track.get("id")), "title": str(track.get("title") or ""), "by": str(track.get("by") or "")}
                room["position_ms"] = 0
            if not room.get("current_track"):
                raise RuleError("Добавь трек в очередь.")
            room["playing"] = True
            room["started_at"] = now
        elif action == "pause":
            room["position_ms"] = _position(room, now)
            room["playing"] = False
            room["started_at"] = 0.0
        elif action == "seek":
            try:
                pos = int(body.get("position_ms"))
            except (TypeError, ValueError):
                raise RuleError("Некорректная позиция.")
            room["position_ms"] = max(0, min(MAX_POSITION_MS, pos))
            if room.get("playing"):
                room["started_at"] = now
        elif action == "next":
            queue = room.setdefault("queue", [])
            if not queue:
                room["current_track"] = None
                room["current_external"] = None
                room["playing"] = False
                room["position_ms"] = 0
                room["started_at"] = 0.0
            else:
                item = queue.pop(0)
                track = _track(B, item["track_id"])
                room["current_external"] = None
                room["current_track"] = {"track_id": str(track.get("id")), "title": str(track.get("title") or ""), "by": str(track.get("by") or "")}
                room["playing"] = True
                room["position_ms"] = 0
                room["started_at"] = now
        return snapshot(room, uid, now)

    if action == "share_fragment":
        conv_id = str(room.get("conversation_id") or "")
        conv, _ = _conversation(B, conv_id, uid)
        if conv.get("type") != "group":
            raise RuleError("Фрагмент музыки можно отправить только в групповой чат, чтобы не обходить E2EE личных сообщений.")
        track = _track(B, str(body.get("track_id") or ""))
        try:
            start_ms = int(body.get("start_ms") or 0)
            duration_ms = int(body.get("duration_ms") or 0)
        except (TypeError, ValueError):
            raise RuleError("Некорректный фрагмент.")
        if start_ms < 0 or not 1000 <= duration_ms <= MAX_FRAGMENT_MS:
            raise RuleError("Фрагмент должен длиться от 1 до 60 секунд.")
        text = (
            f"🎵 Фрагмент Kumar Music: {str(track.get('title') or 'Трек')[:80]}\n"
            f"kumar://music-fragment/{track.get('id')}?start={start_ms}&duration={duration_ms}"
        )
        result = KumarMessenger(B).act(uid, {
            "action": "send", "conv_id": conv_id, "type": "text",
            "text": text, "idempotency_key": secrets.token_hex(16),
        })
        return {"message": result.get("message"), "conversation_id": conv_id, "ok": True}

    raise RuleError("Неизвестное действие Kumar Music.")
