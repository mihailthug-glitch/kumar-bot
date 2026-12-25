"""
Kumar Messenger — личные и групповые чаты.

Хранение: _global["social"]["messenger"]
Realtime: polling (get_messages since_ts / since_id) + typing timestamps.
Защита: membership check на каждый доступ, idempotency_key, rate limits.
"""
from __future__ import annotations

import time
import uuid
import re
from typing import Any

from kumar_gameplay import RuleError
from kumar_identity import public_user, display_name, ensure_social_profile
from kumar_graph import is_blocked
from kumar_os_roles import can_social
from kumar_social_util import clean_text, rate_limit, safe_int, validate_attachment

GLOBAL_CHAT_ID = "kumar-global-chat"
GLOBAL_CHAT_TITLE = "Kumar CHAT"

MAX_MESSAGE_LEN = 4000
MAX_E2E_LEN = 900_000          # opaque ciphertext blob of an end-to-end encrypted message
ALLOWED_TTL = (0, 30, 300, 3600, 86400, 604800)  # disappearing-message timers, seconds
MAX_POLL_OPTIONS = 8
MAX_GROUP_MEMBERS = 50
MAX_COMMUNITY_MEMBERS = 500
PAGE_SIZE = 40
TYPING_TTL = 6.0
RATE_MSG_PER_MIN = 40

# Optional realtime publisher installed by the aiohttp application at startup.
EVENT_SINK = None


def _emit_event(B, conv_id: str, event: dict) -> None:
    sink = EVENT_SINK
    if callable(sink):
        try:
            sink(B, str(conv_id), event)
        except Exception:
            pass


def _now() -> float:
    return time.time()


def root(B) -> dict:
    g = B.get_global_data()
    s = g.setdefault("social", {})
    m = s.setdefault("messenger", {})
    m.setdefault("conversations", {})   # id -> conv
    m.setdefault("messages", {})        # conv_id -> [msg, ...]
    m.setdefault("members", {})         # conv_id -> {uid_str: {role, joined_ts, last_read_id, muted}}
    m.setdefault("user_index", {})      # uid_str -> [conv_id, ...]
    m.setdefault("dm_index", {})        # "min:max" -> conv_id
    m.setdefault("typing", {})          # conv_id -> {uid_str: ts}
    m.setdefault("idempotency", {})     # key -> msg_id (TTL cleanup)
    return m


def _uid(v) -> str:
    return str(int(v))


def _dm_key(a: int, b: int) -> str:
    x, y = sorted((int(a), int(b)))
    return f"{x}:{y}"


def _get_conv(m: dict, cid: str) -> dict:
    conv = (m.get("conversations") or {}).get(cid)
    if not conv:
        raise RuleError("Диалог не найден.")
    return conv


def _require_member(m: dict, cid: str, uid: int) -> dict:
    mem = (m.get("members") or {}).get(cid) or {}
    info = mem.get(_uid(uid))
    if not info or info.get("left"):
        raise RuleError("Нет доступа к диалогу.")
    return info


def _user_convs(m: dict, uid: int) -> list[str]:
    return list((m.get("user_index") or {}).get(_uid(uid), []))


def _add_to_index(m: dict, uid: int, cid: str) -> None:
    lst = m.setdefault("user_index", {}).setdefault(_uid(uid), [])
    if cid not in lst:
        lst.insert(0, cid)
    # move to front
    elif lst[0] != cid:
        lst.remove(cid)
        lst.insert(0, cid)


def _rate_check(B, uid: int) -> None:
    econ = B.get_user_economy(uid)
    ensure_social_profile(econ, uid)
    bucket = econ.setdefault("_msg_rate", {"ts": 0, "n": 0})
    now = _now()
    if now - float(bucket.get("ts") or 0) > 60:
        bucket["ts"] = now
        bucket["n"] = 0
    bucket["n"] = int(bucket.get("n") or 0) + 1
    if bucket["n"] > RATE_MSG_PER_MIN:
        raise RuleError("Слишком много сообщений. Подожди минуту.")


class _Ctx:
    """Кэш на один API-вызов: карточки пользователей (защита от N+1) и позиции участников."""

    def __init__(self, B, viewer: int, m: dict, cid: str, user_cache: dict[int, dict] | None = None):
        self.B, self.viewer = B, int(viewer)
        self.members = (m.get("members") or {}).get(cid) or {}
        # A list response shares this cache across conversations, avoiding repeated
        # public-profile/economy lookups for the same people in many chats.
        self._users = user_cache if user_cache is not None else {}

    def user(self, uid: int) -> dict:
        uid = int(uid)
        if uid not in self._users:
            self._users[uid] = public_user(self.B, uid, viewer_id=self.viewer)
        return self._users[uid]

    def status_details(self, msg: dict) -> tuple[str, float]:
        """sent → delivered → read. В группах учитываем всех активных получателей."""
        author = str(int(msg.get("author") or 0))
        created = float(msg.get("created") or 0)
        others = [i for u, i in self.members.items() if u != author and not (i or {}).get("left")]
        if not others:
            return "sent", created
        read_times = [float((i or {}).get("last_read_ts") or 0) for i in others]
        if all(ts >= created for ts in read_times):
            read_at = [float((i or {}).get("last_read_at") or read_times[index]) for index, i in enumerate(others)]
            return "read", min(read_at)
        delivered_times = [
            max(float((i or {}).get("last_delivered_ts") or 0), read_times[index])
            for index, i in enumerate(others)
        ]
        if all(ts >= created for ts in delivered_times):
            delivered_at = [
                max(float((i or {}).get("last_delivered_at") or 0),
                    float((i or {}).get("last_read_at") or 0))
                or delivered_times[index]
                for index, i in enumerate(others)
            ]
            return "delivered", min(delivered_at)
        return "sent", created

    def status(self, msg: dict) -> str:
        return self.status_details(msg)[0]


def _pack_member(B, uid: int, info: dict, viewer: int, ctx: _Ctx | None = None) -> dict:
    card = ctx.user(uid) if ctx else public_user(B, uid, viewer_id=viewer)
    viewer_info = (ctx.members.get(_uid(viewer)) or {}) if ctx else {}
    muted_senders = {str(x) for x in (viewer_info.get("muted_senders") or [])}
    return {
        "user": card,
        "role": info.get("role") or "member",
        "joined_ts": info.get("joined_ts") or 0,
        "last_read_id": info.get("last_read_id") or "",
        "muted": bool(info.get("muted")),
        "is_me": int(uid) == int(viewer),
        "muted_by_me": str(int(uid)) in muted_senders,
    }


def _pack_message(B, msg: dict, viewer: int, ctx: _Ctx | None = None) -> dict:
    author_id = int(msg.get("author") or 0)
    if ctx is None:
        ctx = _Ctx(B, viewer, root(B), msg.get("conv_id"))
    deleted = bool(msg.get("deleted"))
    reacts = msg.get("reactions") or {}
    return {
        "id": msg.get("id"),
        "conv_id": msg.get("conv_id"),
        "author": (msg.get("system_author") if author_id == 0 else ctx.user(author_id)),
        "type": msg.get("type") or "text",
        "text": "" if deleted else (msg.get("text") or ""),
        "media": None if deleted else msg.get("media"),
        "reply_to": msg.get("reply_to"),
        "reactions": {k: len(v) for k, v in reacts.items() if v},
        "my_reaction": next((k for k, v in reacts.items() if _uid(viewer) in v), None),
        "created": msg.get("created"),
        "edited_ts": msg.get("edited_ts") or 0,
        "deleted": deleted,
        "snowman_deleted": bool(msg.get("snowman_deleted")),
        "pinned": bool(msg.get("pinned")),
        "status": ("sent" if (author_id == int(viewer) and (root(B).get("conversations") or {}).get(str(msg.get("conv_id") or ""), {}).get("type") == "global") else ctx.status(msg)) if author_id == int(viewer) else None,
        "status_at": (float(msg.get("created") or 0) if (root(B).get("conversations") or {}).get(str(msg.get("conv_id") or ""), {}).get("type") == "global" else ctx.status_details(msg)[1]) if author_id == int(viewer) else None,
        "call": msg.get("call") if msg.get("type") == "call" else None,
        "expires": msg.get("expires") or None,
        "poll": _pack_poll(msg, viewer) if msg.get("type") == "poll" and not deleted else None,
    }


def _pack_poll(msg: dict, viewer: int) -> dict:
    poll = msg.get("poll") or {}
    options = [str(x) for x in poll.get("options") or []]
    votes = poll.get("votes") or {}
    counts = [0] * len(options)
    for choice in votes.values():
        if isinstance(choice, int) and 0 <= choice < len(counts):
            counts[choice] += 1
    mine = votes.get(_uid(viewer))
    return {
        "question": str(poll.get("question") or ""),
        "options": [{"text": t, "votes": counts[i]} for i, t in enumerate(options)],
        "total": sum(counts),
        "my_vote": mine if isinstance(mine, int) else -1,
    }


def _unread_count(info: dict, msgs: list, viewer: int) -> int:
    """Непрочитанные = чужие неудалённые сообщения новее last_read_ts (не ломается при обрезке истории)."""
    since = float(info.get("last_read_ts") or 0)
    if not since and info.get("last_read_id"):
        ref = next((x for x in msgs if x.get("id") == info["last_read_id"]), None)
        since = float((ref or {}).get("created") or 0)
    v = int(viewer)
    return sum(1 for x in msgs
               if float(x.get("created") or 0) > since and not x.get("deleted") and int(x.get("author") or 0) != v)


def _pack_conv(B, m: dict, cid: str, viewer: int, user_cache: dict[int, dict] | None = None) -> dict:
    conv = _get_conv(m, cid)
    ctx = _Ctx(B, viewer, m, cid, user_cache)
    members = ctx.members
    my = members.get(_uid(viewer)) or {}
    msgs = m.get("messages", {}).get(cid) or []
    last = None
    for msg in reversed(msgs):
        if not msg.get("deleted"):
            last = _pack_message(B, msg, viewer, ctx)
            if last.get("type") == "e2e" and len(last.get("text") or "") > 3000:
                last["text"] = ""  # keep the chat list light; the client shows a generic "encrypted" preview
                last["e2e_large"] = True
            break

    unread = _unread_count(my, msgs, viewer)

    peer = None
    if conv.get("type") == "dm":
        for u_s in members:
            if int(u_s) != int(viewer) and not (members[u_s] or {}).get("left"):
                peer = ctx.user(int(u_s))
                break

    typing_map = (m.get("typing") or {}).get(cid) or {}
    now = _now()
    typing_users = []
    for u_s, ts in typing_map.items():
        if now - float(ts or 0) <= TYPING_TTL and int(u_s) != int(viewer):
            typing_users.append(ctx.user(int(u_s)))

    return {
        "id": cid,
        "type": conv.get("type") or "dm",
        "is_community": bool(conv.get("is_community")),
        "community_public": bool(conv.get("community_public")),
        "title": conv.get("title") or (peer.get("name") if peer else "Чат"),
        "description": str(conv.get("description") or ""),
        "avatar": conv.get("avatar"),
        "peer": peer,
        "online": bool(peer and peer.get("online")),
        "members_count": sum(1 for info in members.values() if not info.get("left")),
        "last_message": last,
        "unread": unread,
        "archived": bool(my.get("archived")),
        "muted": bool(my.get("muted")),
        "notification_mode": str(my.get("notification_mode") or ("none" if my.get("muted") else "all")),
        "notification_sound": bool(my.get("notification_sound", True)),
        "notification_preview": bool(my.get("notification_preview", True)),
        "pinned": bool(my.get("pinned")),
        "favorite": bool(my.get("favorite")),
        "typing": typing_users,
        "updated_ts": conv.get("updated_ts") or 0,
        "created_ts": conv.get("created_ts") or 0,
    }


def open_dm(B, viewer: int, target: int) -> dict:
    if int(viewer) == int(target):
        raise RuleError("Нельзя писать себе.")
    if is_blocked(B, viewer, target):
        raise RuleError("Пользователь недоступен.")
    # privacy allow_messages
    try:
        te = B.get_user_economy(int(target))
        if (te.get("privacy") or {}).get("allow_messages") is False:
            raise RuleError("Пользователь не принимает сообщения.")
    except RuleError:
        raise
    except Exception:
        pass

    m = root(B)
    key = _dm_key(viewer, target)
    cid = (m.get("dm_index") or {}).get(key)
    if cid and cid in (m.get("conversations") or {}):
        # rejoin if left
        for u in (viewer, target):
            info = m.setdefault("members", {}).setdefault(cid, {}).setdefault(_uid(u), {})
            info["left"] = False
            info.setdefault("role", "member")
            info.setdefault("joined_ts", _now())
            _add_to_index(m, u, cid)
        return _pack_conv(B, m, cid, viewer)

    cid = uuid.uuid4().hex[:12]
    now = _now()
    m.setdefault("conversations", {})[cid] = {
        "id": cid,
        "type": "dm",
        "title": "",
        "avatar": None,
        "created_ts": now,
        "updated_ts": now,
        "created_by": int(viewer),
    }
    m.setdefault("dm_index", {})[key] = cid
    m.setdefault("messages", {})[cid] = []
    members = m.setdefault("members", {}).setdefault(cid, {})
    for u in (viewer, target):
        members[_uid(u)] = {
            "role": "member",
            "joined_ts": now,
            "last_read_id": "",
            "muted": False,
            "archived": False,
            "left": False,
        }
        _add_to_index(m, u, cid)
    return _pack_conv(B, m, cid, viewer)


def _accepts_group_invite(B, viewer: int, target: int) -> bool:
    """Нельзя затащить в группу того, кто закрыл личные сообщения (кроме друзей)."""
    from kumar_graph import is_friend
    try:
        priv = B.get_user_economy(int(target)).get("privacy") or {}
    except Exception:
        return True
    return priv.get("allow_messages") is not False or is_friend(B, viewer, target)


def create_group(B, viewer: int, title: str, member_ids: list | None = None, avatar: Any = None) -> dict:
    if not can_social(viewer, "message", econ=B.get_user_economy(viewer), app=B):
        raise RuleError("Недостаточно прав.")
    rate_limit(B, viewer, "create_group", 10, 3600)
    title = clean_text(title, 60)
    if len(title) < 1:
        raise RuleError("Укажи название группы.")
    if avatar is not None:
        from kumar_social_util import validate_image
        avatar = validate_image(avatar) if isinstance(avatar, dict) else None
    m = root(B)
    cid = uuid.uuid4().hex[:12]
    now = _now()
    members_set = {int(viewer)}
    for x in member_ids or []:
        try:
            mid = int(x)
        except (TypeError, ValueError):
            continue
        if mid == int(viewer):
            continue
        if is_blocked(B, viewer, mid) or not _accepts_group_invite(B, viewer, mid):
            continue
        members_set.add(mid)
        if len(members_set) >= MAX_GROUP_MEMBERS:
            break

    m.setdefault("conversations", {})[cid] = {
        "id": cid,
        "type": "group",
        "title": title,
        "avatar": avatar if isinstance(avatar, dict) else None,
        "created_ts": now,
        "updated_ts": now,
        "created_by": int(viewer),
    }
    m.setdefault("messages", {})[cid] = []
    mem = m.setdefault("members", {}).setdefault(cid, {})
    for u in members_set:
        mem[_uid(u)] = {
            "role": "owner" if int(u) == int(viewer) else "member",
            "joined_ts": now,
            "last_read_ts": now,
            "last_read_id": "",
            "muted": False,
            "archived": False,
            "left": False,
        }
        _add_to_index(m, u, cid)
    return _pack_conv(B, m, cid, viewer)


def create_community(B, viewer: int, title: str, description: str = "", avatar: Any = None) -> dict:
    """Create a discoverable public community backed by the existing group-chat engine."""
    if not can_social(viewer, "message", econ=B.get_user_economy(viewer), app=B):
        raise RuleError("Недостаточно прав.")
    rate_limit(B, viewer, "create_community", 3, 3600)
    conv = create_group(B, viewer, title, [], avatar)
    cid = str(conv.get("id") or "")
    raw = (root(B).get("conversations") or {}).get(cid)
    if not isinstance(raw, dict):
        raise RuleError("Не удалось создать сообщество.")
    raw["is_community"] = True
    raw["community_public"] = True
    raw["description"] = clean_text(description, 500, multiline=True)
    raw["community_created_ts"] = _now()
    raw["updated_ts"] = _now()
    _emit_event(B, cid, {"t": "conversation", "conv_id": cid, "reason": "community_created"})
    return _pack_conv(B, root(B), cid, viewer)


def list_communities(B, viewer: int, query: str = "", limit: int = 50) -> dict:
    """Return only explicitly public communities; never expose private group metadata."""
    m = root(B)
    needle = clean_text(query, 64).casefold()
    rows = []
    for cid, conv in (m.get("conversations") or {}).items():
        if not isinstance(conv, dict) or conv.get("type") != "group":
            continue
        if not conv.get("is_community") or not conv.get("community_public", True):
            continue
        title = str(conv.get("title") or "Сообщество")
        description = str(conv.get("description") or "")
        if needle and needle not in title.casefold() and needle not in description.casefold():
            continue
        members = (m.get("members") or {}).get(str(cid)) or {}
        active = [info for info in members.values() if not (info or {}).get("left")]
        my_info = members.get(_uid(viewer)) or {}
        owner_id = int(conv.get("created_by") or 0)
        owner = public_user(B, owner_id, viewer_id=viewer) if owner_id else None
        rows.append({
            "id": str(cid), "title": title, "description": description,
            "avatar": conv.get("avatar"), "members_count": len(active),
            "joined": bool(my_info and not my_info.get("left")),
            "owner": owner, "updated_ts": float(conv.get("updated_ts") or conv.get("created_ts") or 0),
        })
    rows.sort(key=lambda row: (not row["joined"], -row["members_count"], -row["updated_ts"]))
    return {"ok": True, "communities": rows[:safe_int(limit, 50, 1, 100)]}


def join_community(B, viewer: int, cid: str) -> dict:
    m = root(B)
    conv = _get_conv(m, cid)
    if conv.get("type") != "group" or not conv.get("is_community") or not conv.get("community_public", True):
        raise RuleError("Публичное сообщество не найдено.")
    members = m.setdefault("members", {}).setdefault(cid, {})
    existing = members.get(_uid(viewer)) or {}
    if existing and not existing.get("left"):
        return {"ok": True, "joined": True, "already_joined": True,
                "conversation": _pack_conv(B, m, cid, viewer)}
    owner_id = int(conv.get("created_by") or 0)
    if owner_id and is_blocked(B, viewer, owner_id):
        raise RuleError("Сообщество недоступно.")
    if owner_id and not _accepts_group_invite(B, owner_id, viewer):
        raise RuleError("Настройки приватности не позволяют вступить в это сообщество.")
    active = sum(1 for info in members.values() if not (info or {}).get("left"))
    if active >= MAX_COMMUNITY_MEMBERS:
        raise RuleError("В сообществе достигнут лимит участников.")
    now = _now()
    members[_uid(viewer)] = {
        "role": "member", "joined_ts": now, "last_read_ts": now,
        "last_read_id": "", "muted": False, "archived": False, "left": False,
    }
    _add_to_index(m, viewer, cid)
    conv["updated_ts"] = now
    _emit_event(B, cid, {"t": "conversation", "conv_id": cid, "reason": "community_join"})
    return {"ok": True, "joined": True, "already_joined": False,
            "conversation": _pack_conv(B, m, cid, viewer)}


def ensure_global_chat(B, user_ids: list[int] | None = None) -> dict:
    """Create the single shared Kumar CHAT room and attach all known app accounts."""
    m = root(B)
    cid = GLOBAL_CHAT_ID
    now = _now()
    conversations = m.setdefault("conversations", {})
    if cid not in conversations:
        conversations[cid] = {
            "id": cid, "type": "global", "title": GLOBAL_CHAT_TITLE,
            "description": "Официальный общий чат сообщества Kumar.",
            "avatar": None, "created_ts": now, "updated_ts": now,
            "created_by": 0, "system": True,
        }
    m.setdefault("messages", {}).setdefault(cid, [])
    members = m.setdefault("members", {}).setdefault(cid, {})
    # The current authenticated identity is always attached, even if account enumeration is unavailable.
    ids = {int(x) for x in (user_ids or []) if int(x) != 0}
    for uid in ids:
        key = _uid(uid)
        info = members.get(key)
        if not info or info.get("left"):
            members[key] = {
                "role": "member", "joined_ts": now, "last_read_ts": now,
                "last_read_id": "", "muted": False, "archived": False, "left": False,
            }
        _add_to_index(m, uid, cid)
    return _pack_conv(B, m, cid, next(iter(ids)) if ids else 0)


def send_system_message(B, text: str) -> dict:
    """Append a server-authored KUMAR announcement; clients cannot choose this author."""
    m = root(B)
    cid = GLOBAL_CHAT_ID
    conv = _get_conv(m, cid)
    clean = clean_text(text, 1000)
    if not clean:
        raise RuleError("Сообщение не может быть пустым.")
    now = _now()
    msg = {
        "id": uuid.uuid4().hex, "conv_id": cid, "author": 0,
        "system_author": {"id": 0, "name": "KUMAR", "nickname": "KUMAR", "system": True},
        "type": "text", "text": clean, "created": now, "reactions": {},
    }
    m.setdefault("messages", {}).setdefault(cid, []).append(msg)
    conv["updated_ts"] = now
    return {"message": msg, "ok": True}


def list_conversations(B, viewer: int, *, include_archived: bool = False, archived_only: bool = False) -> dict:
    m = root(B)
    ids = _user_convs(m, viewer)
    out = []
    user_cache: dict[int, dict] = {}
    for cid in ids:
        try:
            conv = _get_conv(m, cid)
            info = _require_member(m, cid, viewer)
        except RuleError:
            continue
        # Advance delivery only to a real message timestamp. This is idempotent
        # and avoids websocket refresh loops between the two participants.
        latest_created = max((float(x.get("created") or 0) for x in (m.get("messages", {}).get(cid) or [])), default=0.0)
        if latest_created > float(info.get("last_delivered_ts") or 0):
            info["last_delivered_ts"] = latest_created
            info["last_delivered_at"] = _now()
            _emit_event(B, cid, {"t": "delivery", "conv_id": cid, "uid": int(viewer)})
        if info.get("archived") and not include_archived:
            continue
        if archived_only and not info.get("archived"):
            continue
        out.append(_pack_conv(B, m, cid, viewer, user_cache))
    out.sort(key=lambda c: -float(c.get("updated_ts") or 0))
    total_unread = sum(int(c.get("unread") or 0) for c in out)
    return {"conversations": out, "unread_total": total_unread, "ok": True}


def _purge_expired(m: dict, cid: str) -> None:
    """Disappearing messages: drop everything whose timer ran out."""
    bucket = m.get("messages", {}).get(cid)
    if not bucket:
        return
    now = _now()
    if any(x.get("expires") and x["expires"] < now for x in bucket):
        bucket[:] = [x for x in bucket if not (x.get("expires") and x["expires"] < now)]


def vote_poll(B, viewer: int, cid: str, mid: str, option: int) -> dict:
    m = root(B)
    _require_member(m, cid, viewer)
    msg = next((x for x in m.get("messages", {}).get(cid) or [] if x.get("id") == mid), None)
    if not msg or msg.get("type") != "poll" or msg.get("deleted"):
        raise RuleError("Опрос не найден.")
    poll = msg.setdefault("poll", {})
    if not 0 <= option < len(poll.get("options") or []):
        raise RuleError("Нет такого варианта.")
    votes = poll.setdefault("votes", {})
    if votes.get(_uid(viewer)) == option:
        votes.pop(_uid(viewer), None)  # tapping your choice again withdraws the vote
    else:
        votes[_uid(viewer)] = option
    _emit_event(B, cid, {"t": "invalidate", "conv_id": cid, "reason": "poll_vote"})
    return {"message": _pack_message(B, msg, viewer), "ok": True}


def get_messages(
    B,
    viewer: int,
    cid: str,
    *,
    before_id: str | None = None,
    since_id: str | None = None,
    around_id: str | None = None,
    limit: int = PAGE_SIZE,
) -> dict:
    m = root(B)
    info = _require_member(m, cid, viewer)
    _purge_expired(m, cid)
    msgs = list(m.get("messages", {}).get(cid) or [])
    limit = max(1, min(100, int(limit)))
    info["last_delivered_ts"] = _now()

    if around_id:
        center = next((i for i, msg in enumerate(msgs) if msg.get("id") == around_id), -1)
        if center < 0:
            raise RuleError("Сообщение больше недоступно.")
        start = max(0, center - limit // 2)
        slice_msgs = msgs[start: start + limit]
    elif since_id:
        # polling: сообщения после since_id (если id уже обрезан из истории — отдаём хвост)
        start = 0
        for i, msg in enumerate(msgs):
            if msg.get("id") == since_id:
                start = i + 1
                break
        else:
            start = max(0, len(msgs) - limit)
        slice_msgs = msgs[start: start + limit]
    elif before_id:
        end = len(msgs)
        for i, msg in enumerate(msgs):
            if msg.get("id") == before_id:
                end = i
                break
        slice_msgs = msgs[max(0, end - limit): end]
    else:
        slice_msgs = msgs[-limit:]

    ctx = _Ctx(B, viewer, m, cid)
    packed = [_pack_message(B, msg, viewer, ctx) for msg in slice_msgs]
    # Статусы своих последних сообщений — клиенту при polling обновлять галочки
    statuses = {x["id"]: ctx.status(x) for x in msgs[-50:] if int(x.get("author") or 0) == int(viewer)}
    typing_map = (m.get("typing") or {}).get(cid) or {}
    now = _now()
    typing_users = [
        ctx.user(int(u))
        for u, ts in typing_map.items()
        if now - float(ts or 0) <= TYPING_TTL and int(u) != int(viewer)
    ]
    first_id = slice_msgs[0].get("id") if slice_msgs else None
    has_more = bool(first_id and msgs and msgs[0].get("id") != first_id) if not since_id else False
    return {
        "conv_id": cid,
        "messages": packed,
        "statuses": statuses,
        "typing": typing_users,
        "has_more": has_more,
        "ok": True,
    }


def search_messages(B, viewer: int, query: str, *, cid: str | None = None, limit: int = 30) -> dict:
    """Поиск по перепискам пользователя. Ищет только в диалогах, где он состоит."""
    q = clean_text(query, 80).lower()
    if len(q) < 2:
        raise RuleError("Введите минимум 2 символа для поиска.")
    rate_limit(B, viewer, "msg_search", 30, 60)
    m = root(B)
    limit = max(1, min(50, int(limit)))
    cids = [cid] if cid else _user_convs(m, viewer)
    hits: list[tuple[float, dict, str]] = []
    for c in cids:
        try:
            info = _require_member(m, c, viewer)
        except RuleError:
            if cid:
                raise
            continue
        joined = float(info.get("joined_ts") or 0)
        for msg in m.get("messages", {}).get(c) or []:
            if msg.get("deleted") or float(msg.get("created") or 0) < joined:
                continue
            if q in str(msg.get("text") or "").lower():
                hits.append((float(msg.get("created") or 0), msg, c))
    hits.sort(key=lambda t: -t[0])
    out = []
    ctxs: dict[str, _Ctx] = {}
    for _, msg, c in hits[:limit]:
        ctx = ctxs.setdefault(c, _Ctx(B, viewer, m, c))
        out.append({"conv_id": c, "message": _pack_message(B, msg, viewer, ctx)})
    return {"results": out, "total": len(hits), "ok": True}


def send_message(B, viewer: int, cid: str, body: dict) -> dict:
    if not can_social(viewer, "message", econ=B.get_user_economy(viewer), app=B):
        raise RuleError("Недостаточно прав.")
    m = root(B)
    conv = _get_conv(m, cid)
    _require_member(m, cid, viewer)

    # idempotency: повтор запроса не создаёт дубль и не тратит лимит
    idem = clean_text(body.get("idempotency_key") or body.get("client_id") or "", 64)
    if idem:
        existing = (m.get("idempotency") or {}).get(f"{cid}:{idem}")
        if existing:
            for msg in m.get("messages", {}).get(cid) or []:
                if msg.get("id") == existing:
                    return {"message": _pack_message(B, msg, viewer, _Ctx(B, viewer, m, cid)), "duplicate": True, "ok": True}

    _rate_check(B, viewer)

    # E2E is disabled for new messages. Keep legacy encrypted messages readable in history.
    msg_type = str(body.get("type") or "text").lower()
    if msg_type == "e2e":
        raise RuleError("Сквозное шифрование отключено. Обнови приложение и отправь сообщение ещё раз.")
    if msg_type not in ("text", "image", "file", "voice", "location", "poll"):
        msg_type = "text"

    poll = None
    media = None
    if msg_type == "location":
        text = clean_text(body.get("text"), 64)
        try:
            lat_s, lon_s = text.split(",", 1)
            lat, lon = float(lat_s), float(lon_s)
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError
        except ValueError:
            raise RuleError("Некорректная геопозиция.")
        text = f"{lat:.5f},{lon:.5f}"
    elif msg_type == "poll":
        if conv.get("type") != "group":
            raise RuleError("Опросы доступны в группах.")
        question = clean_text(body.get("question") or body.get("text"), 200)
        options = [clean_text(x, 80) for x in (body.get("options") or []) if clean_text(x, 80)]
        if not question or not 2 <= len(options) <= MAX_POLL_OPTIONS:
            raise RuleError(f"Опрос: вопрос и от 2 до {MAX_POLL_OPTIONS} вариантов.")
        poll = {"question": question, "options": options, "votes": {}}
        text = question
    else:
        text = clean_text(body.get("text"), MAX_MESSAGE_LEN + 1, multiline=True)
    if msg_type == "text":
        if not text or len(text) > MAX_MESSAGE_LEN:
            raise RuleError(f"Текст сообщения: 1–{MAX_MESSAGE_LEN} символов.")
    elif msg_type in ("e2e", "location", "poll"):
        pass
    else:
        media = validate_attachment(msg_type, body.get("media"))  # MIME whitelist + magic bytes + размер
        text = text[:500]

    reply_to = str(body.get("reply_to") or "")[:20] or None
    if reply_to and not any(x.get("id") == reply_to for x in m.get("messages", {}).get(cid) or []):
        reply_to = None

    # DM block check against peer
    if conv.get("type") == "dm":
        for u_s, info in (m.get("members", {}).get(cid) or {}).items():
            if int(u_s) != int(viewer) and is_blocked(B, viewer, int(u_s)):
                raise RuleError("Пользователь недоступен.")

    mid = uuid.uuid4().hex[:12]
    now = _now()
    msg = {
        "id": mid,
        "conv_id": cid,
        "author": int(viewer),
        "type": msg_type,
        "text": text,
        "media": media,
        "reply_to": reply_to,
        "reactions": {},
        "created": now,
        "edited_ts": 0,
        "deleted": False,
        "pinned": False,
    }
    if poll:
        msg["poll"] = poll
    try:
        ttl = int(body.get("ttl") or 0)
    except (TypeError, ValueError):
        ttl = 0
    if ttl in ALLOWED_TTL and ttl > 0:
        msg["expires"] = now + ttl
    bucket = m.setdefault("messages", {}).setdefault(cid, [])
    bucket.append(msg)
    if len(bucket) > 2000:
        del bucket[:-2000]

    conv["updated_ts"] = now
    me = (m.get("members", {}).get(cid) or {}).get(_uid(viewer))
    if me:  # собственное сообщение считается прочитанным автором
        me["last_read_ts"] = now
        me["last_read_at"] = now
        me["last_delivered_ts"] = now
        me["last_delivered_at"] = now
        me["left"] = False
    if idem:
        idemp = m.setdefault("idempotency", {})
        idemp[f"{cid}:{idem}"] = mid
        if len(idemp) > 5000:
            for k in list(idemp.keys())[:2000]:
                idemp.pop(k, None)

    for u_s, info in (m.get("members", {}).get(cid) or {}).items():
        if not info.get("left"):
            _add_to_index(m, int(u_s), cid)
            if int(u_s) != int(viewer) and info.get("archived"):
                info["archived"] = False  # новое сообщение возвращает чат из архива

    # счётчик сообщений для достижений + XP (раз в день)
    try:
        from kumar_reputation import grant_xp, social_stats
        st = social_stats(B.get_user_economy(viewer))
        st["messages_sent"] = int(st.get("messages_sent") or 0) + 1
        grant_xp(B, viewer, "message_first_daily")
    except Exception:
        pass

    try:
        from kumar_notify import push
        name = display_name(B, viewer)
        preview = text[:80] if text else f"[{msg_type}]"
        for u_s, info in (m.get("members", {}).get(cid) or {}).items():
            if info.get("left") or int(u_s) == int(viewer):
                continue
            mode = str(info.get("notification_mode") or ("none" if info.get("muted") else "all"))
            if mode == "none" or info.get("muted"):
                continue
            if _uid(viewer) in {str(x) for x in (info.get("muted_senders") or [])}:
                continue
            if mode == "mentions":
                if msg_type != "text" or not _message_mentions_user(B, int(u_s), text):
                    continue
            safe_preview = preview if info.get("notification_preview", True) and msg_type == "text" else "Новое сообщение"
            push(
                B, int(u_s),
                kind="message",
                title=name,
                text=safe_preview,
                ref=cid,
                meta={"conv_id": cid, "msg_id": mid, "actor": int(viewer)},
            )
    except Exception:
        pass

    packed = _pack_message(B, msg, viewer, _Ctx(B, viewer, m, cid))
    _emit_event(B, cid, {"t": "invalidate", "conv_id": cid})
    return {"message": packed, "ok": True}


def edit_message(B, viewer: int, cid: str, mid: str, text: str) -> dict:
    m = root(B)
    _require_member(m, cid, viewer)
    msgs = m.get("messages", {}).get(cid) or []
    msg = next((x for x in msgs if x.get("id") == mid), None)
    if not msg or msg.get("deleted"):
        raise RuleError("Сообщение не найдено.")
    if int(msg.get("author") or 0) != int(viewer):
        raise RuleError("Можно редактировать только своё сообщение.")
    text = clean_text(text, MAX_MESSAGE_LEN + 1, multiline=True)
    if not text or len(text) > MAX_MESSAGE_LEN:
        raise RuleError(f"Текст: 1–{MAX_MESSAGE_LEN} символов.")
    if msg.get("type") != "text":
        raise RuleError("Редактировать можно только текстовые сообщения.")
    msg["text"] = text
    msg["edited_ts"] = _now()
    _get_conv(m, cid)["updated_ts"] = msg["edited_ts"]
    _emit_event(B, cid, {"t": "invalidate", "conv_id": cid, "reason": "message_edit"})
    return {"message": _pack_message(B, msg, viewer), "ok": True}


def delete_message(B, viewer: int, cid: str, mid: str) -> dict:
    m = root(B)
    _require_member(m, cid, viewer)
    msgs = m.get("messages", {}).get(cid) or []
    msg = next((x for x in msgs if x.get("id") == mid), None)
    if not msg:
        raise RuleError("Сообщение не найдено.")
    is_author = int(msg.get("author") or 0) == int(viewer)
    mem = (m.get("members", {}).get(cid) or {}).get(_uid(viewer)) or {}
    is_mod = mem.get("role") in ("owner", "admin")
    if not is_author and not is_mod:
        raise RuleError("Нельзя удалить это сообщение.")
    msg["deleted"] = True
    msg["text"] = ""
    msg["media"] = None
    _emit_event(B, cid, {"t": "invalidate", "conv_id": cid, "reason": "message_delete"})
    return {"deleted": mid, "ok": True}


def react_message(B, viewer: int, cid: str, mid: str, reaction: str | None, enabled: bool = True) -> dict:
    m = root(B)
    _require_member(m, cid, viewer)
    msgs = m.get("messages", {}).get(cid) or []
    msg = next((x for x in msgs if x.get("id") == mid), None)
    if not msg or msg.get("deleted"):
        raise RuleError("Сообщение не найдено.")
    reaction = (reaction or "like").lower()[:16]
    reacts = msg.setdefault("reactions", {})
    vs = _uid(viewer)
    for k, lst in list(reacts.items()):
        if vs in lst:
            lst.remove(vs)
    if enabled:
        lst = reacts.setdefault(reaction, [])
        if vs not in lst:
            lst.append(vs)
    _emit_event(B, cid, {"t": "invalidate", "conv_id": cid, "reason": "message_reaction"})
    return {"message": _pack_message(B, msg, viewer), "ok": True}


def pin_message(B, viewer: int, cid: str, mid: str, enabled: bool = True) -> dict:
    m = root(B)
    mem = _require_member(m, cid, viewer)
    conv = _get_conv(m, cid)
    if conv.get("type") == "group" and mem.get("role") not in ("owner", "admin"):
        raise RuleError("Закреплять может владелец или админ группы.")
    msgs = m.get("messages", {}).get(cid) or []
    msg = next((x for x in msgs if x.get("id") == mid), None)
    if not msg or msg.get("deleted"):
        raise RuleError("Сообщение не найдено.")
    # Multiple messages may stay pinned at once. Unpin only the selected message.
    msg["pinned"] = bool(enabled)
    _emit_event(B, cid, {"t": "invalidate", "conv_id": cid, "reason": "message_pin"})
    return {"message": _pack_message(B, msg, viewer), "ok": True}


def mark_read(B, viewer: int, cid: str, last_id: str | None = None) -> dict:
    """Прочитано до last_id включительно (по умолчанию — до конца). Только вперёд."""
    m = root(B)
    info = _require_member(m, cid, viewer)
    msgs = m.get("messages", {}).get(cid) or []
    target = None
    if last_id:
        target = next((x for x in msgs if x.get("id") == str(last_id)), None)
    elif msgs:
        target = msgs[-1]
    if target is not None:
        ts = float(target.get("created") or 0)
        if ts >= float(info.get("last_read_ts") or 0):
            info["last_read_ts"] = ts
            info["last_read_at"] = _now()
            info["last_read_id"] = target.get("id") or ""
    info["last_delivered_ts"] = max(float(info.get("last_delivered_ts") or 0), float(info.get("last_read_ts") or 0))
    info["last_delivered_at"] = max(float(info.get("last_delivered_at") or 0), float(info.get("last_read_at") or 0))
    _emit_event(B, cid, {"t": "read", "conv_id": cid, "uid": int(viewer), "last_read_id": info.get("last_read_id")})
    return {"ok": True, "last_read_id": info.get("last_read_id"), "unread": _unread_count(info, msgs, viewer)}


def set_typing(B, viewer: int, cid: str) -> dict:
    m = root(B)
    _require_member(m, cid, viewer)
    now = _now()
    t = m.setdefault("typing", {}).setdefault(cid, {})
    t[_uid(viewer)] = now
    for k in [k for k, ts in t.items() if now - float(ts or 0) > 60]:  # чистим устаревшее
        t.pop(k, None)
    _emit_event(B, cid, {"t": "typing", "conv_id": cid, "uid": int(viewer)})
    return {"ok": True}


def _message_mentions_user(B, uid: int, message: str) -> bool:
    """Match explicit @username mentions without treating substrings as mentions."""
    try:
        card = public_user(B, int(uid), viewer_id=int(uid))
    except Exception:
        card = {}
    econ = {}
    try:
        econ = B.get_user_economy(int(uid))
    except Exception:
        pass
    usernames = {
        str(card.get("username") or "").strip().lstrip("@").lower(),
        str(card.get("os_username") or "").strip().lstrip("@").lower(),
        str(econ.get("os_username") or "").strip().lstrip("@").lower(),
        str(econ.get("username") or "").strip().lstrip("@").lower(),
    }
    text = str(message or "").lower()
    for username in usernames:
        if username and re.search(r"(?<![a-z0-9_.-])@" + re.escape(username) + r"(?![a-z0-9_.-])", text):
            return True
    return False


def set_notification_settings(
    B, viewer: int, cid: str, mode: str = "all",
    sound: bool = True, preview: bool = True,
) -> dict:
    m = root(B)
    info = _require_member(m, cid, viewer)
    mode = str(mode or "all").strip().lower()
    if mode not in ("all", "mentions", "none"):
        raise RuleError("Неизвестный режим уведомлений.")
    info["notification_mode"] = mode
    info["muted"] = mode == "none"  # legacy clients still respect the mute flag
    info["notification_sound"] = bool(sound)
    info["notification_preview"] = bool(preview)
    _emit_event(B, cid, {"t": "conversation", "conv_id": cid})
    return {
        "ok": True, "notification_mode": mode, "muted": mode == "none",
        "notification_sound": bool(info["notification_sound"]),
        "notification_preview": bool(info["notification_preview"]),
    }


def set_sender_mute(B, viewer: int, cid: str, target: int, enabled: bool = True) -> dict:
    m = root(B)
    own = _require_member(m, cid, viewer)
    target_info = (m.get("members", {}).get(cid) or {}).get(_uid(target))
    if not target_info or target_info.get("left"):
        raise RuleError("Участник не найден.")
    if int(target) == int(viewer):
        raise RuleError("Нельзя отключить уведомления от самого себя.")
    muted = {str(x) for x in (own.get("muted_senders") or [])}
    if enabled:
        muted.add(_uid(target))
    else:
        muted.discard(_uid(target))
    own["muted_senders"] = sorted(muted)
    _emit_event(B, cid, {"t": "conversation", "conv_id": cid})
    return {"ok": True, "target_id": int(target), "muted": bool(enabled)}


def archive_conv(B, viewer: int, cid: str, enabled: bool = True) -> dict:
    m = root(B)
    info = _require_member(m, cid, viewer)
    info["archived"] = bool(enabled)
    _emit_event(B, cid, {"t": "conversation", "conv_id": cid})
    return {"ok": True, "archived": bool(enabled)}


def pin_conversation(B, viewer: int, cid: str, enabled: bool = True) -> dict:
    m = root(B)
    info = _require_member(m, cid, viewer)
    info["pinned"] = bool(enabled)
    _emit_event(B, cid, {"t": "conversation", "conv_id": cid})
    return {"ok": True, "pinned": bool(enabled)}


def favorite_conversation(B, viewer: int, cid: str, enabled: bool = True) -> dict:
    m = root(B)
    info = _require_member(m, cid, viewer)
    info["favorite"] = bool(enabled)
    _emit_event(B, cid, {"t": "conversation", "conv_id": cid})
    return {"ok": True, "favorite": bool(enabled)}


def leave_group(B, viewer: int, cid: str) -> dict:
    m = root(B)
    conv = _get_conv(m, cid)
    if conv.get("type") != "group":
        raise RuleError("Из ЛС нельзя выйти — заархивируй или заблокируй.")
    info = _require_member(m, cid, viewer)
    info["left"] = True
    # remove from index
    lst = m.setdefault("user_index", {}).setdefault(_uid(viewer), [])
    if cid in lst:
        lst.remove(cid)
    _emit_event(B, cid, {"t": "conversation", "conv_id": cid})
    return {"ok": True, "left": cid}


def add_members(B, viewer: int, cid: str, member_ids: list) -> dict:
    m = root(B)
    conv = _get_conv(m, cid)
    if conv.get("type") != "group":
        raise RuleError("Только для групп.")
    mem = _require_member(m, cid, viewer)
    if mem.get("role") not in ("owner", "admin"):
        raise RuleError("Недостаточно прав.")
    members = m.setdefault("members", {}).setdefault(cid, {})
    active = sum(1 for i in members.values() if not i.get("left"))
    added = []
    for x in member_ids or []:
        try:
            mid = int(x)
        except (TypeError, ValueError):
            continue
        if is_blocked(B, viewer, mid) or not _accepts_group_invite(B, viewer, mid):
            continue
        if active >= MAX_GROUP_MEMBERS:
            break
        info = members.get(_uid(mid))
        if info and not info.get("left"):
            continue
        members[_uid(mid)] = {
            "role": "member",
            "joined_ts": _now(),
            "last_read_ts": _now(),
            "last_read_id": "",
            "muted": False,
            "archived": False,
            "left": False,
        }
        _add_to_index(m, mid, cid)
        added.append(mid)
        active += 1
    return {"ok": True, "added": added}


def manage_group_member(B, viewer: int, cid: str, target: int, operation: str) -> dict:
    m = root(B)
    conv = _get_conv(m, cid)
    if conv.get("type") != "group":
        raise RuleError("Только для обычных групп.")
    members = m.setdefault("members", {}).setdefault(cid, {})
    actor = _require_member(m, cid, viewer)
    target_info = members.get(_uid(target))
    if not target_info or target_info.get("left"):
        raise RuleError("Участник уже не состоит в группе.")
    actor_role = str(actor.get("role") or "member")
    target_role = str(target_info.get("role") or "member")
    if actor_role not in ("owner", "admin"):
        raise RuleError("Недостаточно прав.")
    if int(target) == int(viewer):
        raise RuleError("Нельзя управлять собственной ролью этим способом.")
    if target_role == "owner":
        raise RuleError("Нельзя изменить права создателя группы.")

    op = str(operation or "").strip().lower()
    if op == "promote":
        if actor_role != "owner":
            raise RuleError("Назначать администраторов может только создатель.")
        if target_role == "admin":
            raise RuleError("Пользователь уже администратор.")
        target_info["role"] = "admin"
    elif op == "demote":
        if actor_role != "owner":
            raise RuleError("Снимать права администратора может только создатель.")
        if target_role != "admin":
            raise RuleError("Пользователь не является администратором.")
        target_info["role"] = "member"
    elif op == "remove":
        if actor_role == "admin" and target_role != "member":
            raise RuleError("Администратор может удалять только обычных участников.")
        target_info["left"] = True
        target_list = m.setdefault("user_index", {}).setdefault(_uid(target), [])
        if cid in target_list:
            target_list.remove(cid)
    else:
        raise RuleError("Неизвестное действие с участником.")

    conv["updated_ts"] = _now()
    _emit_event(B, cid, {"t": "conversation", "conv_id": cid})
    return {"ok": True, "operation": op, "user_id": int(target), "role": target_info.get("role")}


def update_group(B, viewer: int, cid: str, title: str | None = None, avatar: Any = None, description: str | None = None) -> dict:
    m = root(B)
    conv = _get_conv(m, cid)
    if conv.get("type") != "group":
        raise RuleError("Только для групп.")
    mem = _require_member(m, cid, viewer)
    if mem.get("role") not in ("owner", "admin"):
        raise RuleError("Недостаточно прав.")
    if title is not None:
        t = clean_text(title, 60)
        if len(t) < 1:
            raise RuleError("Название слишком короткое.")
        conv["title"] = t
    if avatar is not None:
        from kumar_social_util import validate_image
        conv["avatar"] = validate_image(avatar) if isinstance(avatar, dict) else None
    if description is not None:
        conv["description"] = clean_text(description, 500, multiline=True)
    conv["updated_ts"] = _now()
    _emit_event(B, cid, {"t": "conversation", "conv_id": cid})
    return _pack_conv(B, m, cid, viewer)


class KumarMessenger:
    def __init__(self, B):
        self.B = B

    def view(self, uid: int, body: dict | None = None) -> dict:
        body = body or {}
        section = str(body.get("section") or "list")
        cid = str(body.get("conv_id") or body.get("id") or "")

        if section == "communities":
            return list_communities(self.B, uid, str(body.get("q") or ""),
                                    safe_int(body.get("limit"), 50, 1, 100))
        if section == "pinned":
            m = root(self.B)
            _require_member(m, cid, uid)
            _purge_expired(m, cid)
            ctx = _Ctx(self.B, uid, m, cid)
            pinned = [
                _pack_message(self.B, msg, uid, ctx)
                for msg in (m.get("messages", {}).get(cid) or [])
                if msg.get("pinned") and not msg.get("deleted")
            ]
            pinned.sort(key=lambda msg: float(msg.get("created") or 0), reverse=True)
            return {"conv_id": cid, "messages": pinned, "total": len(pinned), "ok": True}
        if section == "messages":
            return get_messages(
                self.B, uid, cid,
                before_id=body.get("before_id"),
                since_id=body.get("since_id"),
                around_id=body.get("around_id"),
                limit=safe_int(body.get("limit"), PAGE_SIZE, 1, 100),
            )
        if section == "search":
            return search_messages(self.B, uid, str(body.get("q") or ""), cid=cid or None,
                                   limit=safe_int(body.get("limit"), 30, 1, 50))
        if section == "conv":
            m = root(self.B)
            _require_member(m, cid, uid)
            return {"conversation": _pack_conv(self.B, m, cid, uid), "ok": True}
        if section == "members":
            m = root(self.B)
            _require_member(m, cid, uid)
            members = m.get("members", {}).get(cid) or {}
            ctx = _Ctx(self.B, uid, m, cid)
            out = [_pack_member(self.B, int(u), info, uid, ctx) for u, info in members.items() if not info.get("left")]
            return {"members": out, "my_role": str((m.get("members", {}).get(cid, {}).get(_uid(uid)) or {}).get("role") or "member"), "ok": True}

        return list_conversations(
            self.B, uid,
            include_archived=bool(body.get("archived")),
            archived_only=bool(body.get("archived_only")),
        )

    def act(self, uid: int, body: dict) -> dict:
        action = str(body.get("action") or "").strip().lower()
        cid = str(body.get("conv_id") or body.get("id") or "")

        if action == "open_dm":
            if not can_social(uid, "message", econ=self.B.get_user_economy(uid), app=self.B):
                raise RuleError("Недостаточно прав.")
            target_raw = body.get("target")
            try:
                target_uid = int(target_raw)
            except (TypeError, ValueError):
                raise RuleError("Пользователь не найден.")
            if target_uid == 0 or abs(target_uid) > 10**15:
                raise RuleError("Пользователь не найден.")
            return {"conversation": open_dm(self.B, uid, target_uid), "ok": True}
        if action == "create_group":
            return {"conversation": create_group(self.B, uid, body.get("title") or "", body.get("members") or [], body.get("avatar")), "ok": True}
        if action == "create_community":
            return {"conversation": create_community(
                self.B, uid, body.get("title") or "", body.get("description") or "", body.get("avatar")
            ), "ok": True}
        if action == "join_community":
            return join_community(self.B, uid, cid)
        if action == "send":
            return send_message(self.B, uid, cid, body)
        if action == "edit":
            return edit_message(self.B, uid, cid, str(body.get("msg_id") or ""), body.get("text") or "")
        if action == "delete":
            return delete_message(self.B, uid, cid, str(body.get("msg_id") or ""))
        if action == "vote":
            return vote_poll(self.B, uid, cid, str(body.get("msg_id") or ""), safe_int(body.get("option"), -1, -1, 50))
        if action == "react":
            return react_message(self.B, uid, cid, str(body.get("msg_id") or ""), body.get("reaction"), bool(body.get("enabled", True)))
        if action == "pin":
            return pin_message(self.B, uid, cid, str(body.get("msg_id") or ""), bool(body.get("enabled", True)))
        if action == "read":
            return mark_read(self.B, uid, cid, body.get("last_id"))
        if action == "typing":
            return set_typing(self.B, uid, cid)
        if action == "archive":
            return archive_conv(self.B, uid, cid, bool(body.get("enabled", True)))
        if action == "pin_conv":
            return pin_conversation(self.B, uid, cid, bool(body.get("enabled", True)))
        if action == "favorite_conv":
            return favorite_conversation(self.B, uid, cid, bool(body.get("enabled", True)))
        if action == "set_sender_mute":
            return set_sender_mute(self.B, uid, cid, safe_int(body.get("target_id"), 0, 1, 10**15), bool(body.get("enabled", True)))
        if action == "set_notifications":
            return set_notification_settings(
                self.B, uid, cid,
                mode=body.get("mode", "all"),
                sound=body.get("sound", True),
                preview=body.get("preview", True),
            )
        if action == "leave":
            return leave_group(self.B, uid, cid)
        if action == "add_members":
            return add_members(self.B, uid, cid, body.get("members") or [])
        if action == "update_group":
            return {"conversation": update_group(self.B, uid, cid, body.get("title"), body.get("avatar"), body.get("description")), "ok": True}
        if action == "manage_member":
            try:
                target_id = int(body.get("target_id"))
            except (TypeError, ValueError):
                raise RuleError("Участник не найден.")
            if target_id == 0 or abs(target_id) > 10**15:
                raise RuleError("Участник не найден.")
            return manage_group_member(self.B, uid, cid, target_id, body.get("operation") or "")

        raise RuleError("Неизвестное действие мессенджера.")
