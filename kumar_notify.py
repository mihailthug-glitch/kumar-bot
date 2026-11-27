"""
Kumar OS — единый inbox уведомлений (Mini App + сервер).

Хранение: get_global_data()["inbox"][user_id_str] = [entries...]
Дедуп по ключу kind|ref на окно 24ч.
Настройки: economy["notify_prefs"].
"""
from __future__ import annotations

import time
import uuid
from typing import Any

MAX_PER_USER = 80
DEDUP_TTL = 86400

DEFAULT_PREFS = {
    "social": True,
    "economy": True,
    "donate": True,
    "admin": True,
    "achievements": True,
    "system": True,
    "telegram_social": True,  # дублировать социальные события в ЛС бота
}

KIND_CATEGORY = {
    "reply": "social",
    "comment": "social",
    "like": "social",
    "follow": "social",
    "friend_request": "social",
    "friend_accept": "social",
    "message": "social",
    "community_invite": "social",
    "story_reaction": "social",
    "story_reply": "social",
    "repost": "social",
    "mention": "social",
    "daily_donate": "donate",
    "donate_granted": "donate",
    "role": "admin",
    "status": "admin",
    "resources": "admin",
    "block": "admin",
    "announce": "system",
    "achievement": "achievements",
    "district": "system",
    "reward": "economy",
    "evolution_level": "economy",
    "evolution_event": "economy",
}


# Социальные события, которые дублируются в ЛС бота (без текста сообщений — только факт)
TG_SOCIAL_KINDS = {
    "friend_request", "friend_accept", "follow", "message", "community_invite",
    "story_reaction", "story_reply", "repost", "like", "comment", "reply", "mention",
}
# Анти-спам: минимальный интервал между сообщениями бота одного типа одному игроку (сек.)
TG_COOLDOWN = {"friend_request": 0, "friend_accept": 0, "community_invite": 0}
_TG_LAST: dict = {}
_TG_QUEUE_MAX = 300


def _queue_tg(B, uid: int, kind: str, title: str, text: str, now: float) -> None:
    if kind not in TG_SOCIAL_KINDS:
        return
    try:
        econ = B.get_user_economy(uid)
    except Exception:
        return
    if not ensure_prefs(econ).get("telegram_social", True):
        return
    key = (uid, kind)
    if now - _TG_LAST.get(key, 0.0) < TG_COOLDOWN.get(kind, 60):
        return
    _TG_LAST[key] = now
    if kind == "message":
        # в Telegram не отправляем текст чужих сообщений: только факт и где открыть
        msg = f"💬 Новое сообщение от {title}\nОткрой Kumar → Соцсеть → Сообщения."
    else:
        msg = f"{title}\n{text}\nОткрой Kumar → Соцсеть." if text else f"{title}\nОткрой Kumar → Соцсеть."
    queue = getattr(B, "_tg_outbox", None)
    if queue is None:
        queue = []
        setattr(B, "_tg_outbox", queue)
    if len(queue) < _TG_QUEUE_MAX:
        queue.append((uid, msg[:900]))


async def flush_tg(B, limit: int = 30) -> int:
    """Отправить накопленные сообщения в ЛС бота. Вызывать как фоновую задачу, не в polling-цикле."""
    import asyncio
    bot = getattr(B, "bot", None)
    queue = getattr(B, "_tg_outbox", None)
    if not bot or not queue:
        return 0
    batch = queue[:limit]
    del queue[:limit]
    sent = 0
    for uid, text in batch:
        try:
            await asyncio.wait_for(bot.send_message(chat_id=uid, text=text), timeout=3)
            sent += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
    return sent


def _bucket(B) -> dict:
    g = B.get_global_data()
    inbox = g.get("inbox")
    if not isinstance(inbox, dict):
        inbox = {}
        g["inbox"] = inbox
    return inbox


def _user_list(B, uid: int | str) -> list:
    key = str(int(uid))
    box = _bucket(B)
    items = box.get(key)
    if not isinstance(items, list):
        items = []
        box[key] = items
    return items


def ensure_prefs(econ: dict) -> dict:
    prefs = econ.get("notify_prefs")
    if not isinstance(prefs, dict):
        prefs = {}
        econ["notify_prefs"] = prefs
    for k, v in DEFAULT_PREFS.items():
        prefs.setdefault(k, v)
    return prefs


def _allowed(econ: dict, kind: str) -> bool:
    prefs = ensure_prefs(econ)
    cat = KIND_CATEGORY.get(kind, "system")
    return bool(prefs.get(cat, True))


def push(
    B,
    user_id: int | str,
    *,
    kind: str,
    title: str,
    text: str = "",
    ref: str = "",
    meta: dict | None = None,
    force: bool = False,
) -> dict | None:
    """Добавить уведомление. Возвращает entry или None при дедупе/выкл. настройках."""
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    if uid <= 0:
        return None
    try:
        econ = B.get_user_economy(uid)
    except Exception:
        econ = {}
    if not force and not _allowed(econ, kind):
        return None

    # Нет уведомлений от пользователей в блоке
    actor = (meta or {}).get("actor")
    if actor is not None and not force:
        try:
            from kumar_graph import is_blocked
            if is_blocked(B, uid, int(actor)):
                return None
        except Exception:
            pass

    now = time.time()
    dedup_key = f"{kind}|{ref}|{title}"[:120]
    items = _user_list(B, uid)
    # Дедуп только по НЕпрочитанным: после прочтения новое событие снова уведомляет
    for it in items[-30:]:
        if (it.get("dedup") == dedup_key and not it.get("read")
                and now - float(it.get("ts") or 0) < DEDUP_TTL):
            return None

    entry = {
        "id": uuid.uuid4().hex[:12],
        "ts": now,
        "kind": str(kind)[:40],
        "title": str(title)[:120],
        "text": str(text or "")[:400],
        "ref": str(ref or "")[:80],
        "meta": meta or {},
        "read": False,
        "dedup": dedup_key,
    }
    items.append(entry)
    _queue_tg(B, uid, kind, title, text, now)
    if len(items) > MAX_PER_USER:
        del items[:-MAX_PER_USER]
    return entry


def route_of(it: dict) -> dict:
    """Куда вести пользователя по клику на уведомление (переход к источнику события)."""
    kind, ref, meta = it.get("kind"), it.get("ref") or "", it.get("meta") or {}
    actor = meta.get("actor")
    if kind == "message":
        return {"section": "messenger", "conv_id": meta.get("conv_id") or ref}
    if kind in ("friend_request", "friend_accept"):
        return {"section": "friends", "tab": "requests" if kind == "friend_request" else "friends"}
    if kind in ("like", "comment", "reply", "mention", "repost"):
        return {"section": "feed", "post_id": meta.get("post_id") or ref}
    if kind == "follow":
        return {"section": "profile", "user_id": int(actor[2:]) if isinstance(actor, str) and actor[2:].isdigit()
                else actor}
    if kind == "community_invite":
        return {"section": "communities", "community_id": meta.get("community_id") or ref}
    if kind in ("story_reaction", "story_reply"):
        return {"section": "moments", "story_id": ref}
    if kind == "achievement":
        return {"section": "reputation"}
    return {"section": "notifications"}


def list_inbox(B, user_id: int, *, limit: int = 30, unread_only: bool = False) -> dict[str, Any]:
    items = list(_user_list(B, user_id))
    items.reverse()  # newest first
    if unread_only:
        items = [x for x in items if not x.get("read")]
    limit = max(1, min(100, int(limit)))
    unread = sum(1 for x in _user_list(B, user_id) if not x.get("read"))
    econ = {}
    try:
        econ = B.get_user_economy(int(user_id))
    except Exception:
        pass

    # Group similar notifications (same kind+ref within window)
    grouped = []
    bucket: dict[str, dict] = {}
    for it in items[: limit * 2]:
        key = f"{it.get('kind')}|{it.get('ref') or it.get('title')}"
        if key in bucket and len(grouped) < limit:
            g = bucket[key]
            g["count"] = int(g.get("count") or 1) + 1
            g["items"] = (g.get("items") or [g.get("id")])[:5]
            if it.get("id") not in g["items"]:
                g["items"].append(it.get("id"))
            if not it.get("read"):
                g["read"] = False
            continue
        entry = dict(it)
        entry["route"] = route_of(it)
        entry["count"] = 1
        entry["items"] = [it.get("id")]
        bucket[key] = entry
        grouped.append(entry)
        if len(grouped) >= limit:
            break

    return {
        "items": grouped[:limit],
        "unread": unread,
        "total": len(_user_list(B, user_id)),
        "prefs": ensure_prefs(econ),
    }


def mark_read(B, user_id: int, notif_id: str | None = None, all_items: bool = False,
              ids: list | None = None) -> int:
    """Отметить прочитанным: одно (notif_id), несколько (ids — для сгруппированных) или всё."""
    wanted = {str(x) for x in (ids or [])[:100]}
    if notif_id:
        wanted.add(str(notif_id))
    n = 0
    for it in _user_list(B, user_id):
        if all_items or it.get("id") in wanted:
            if not it.get("read"):
                it["read"] = True
                n += 1
    return n


def clear_inbox(B, user_id: int, *, read_only: bool = False) -> int:
    key = str(int(user_id))
    box = _bucket(B)
    items = list(box.get(key) or [])
    if read_only:
        kept = [x for x in items if not x.get("read")]
        removed = len(items) - len(kept)
        box[key] = kept
        return removed
    box[key] = []
    return len(items)


def set_prefs(B, user_id: int, updates: dict) -> dict:
    econ = B.get_user_economy(int(user_id))
    prefs = ensure_prefs(econ)
    for k in DEFAULT_PREFS:
        if k in updates:
            prefs[k] = bool(updates[k])
    return prefs


def unread_count(B, user_id: int) -> int:
    return sum(1 for x in _user_list(B, user_id) if not x.get("read"))


# ---- helpers for common events ----

def notify_social(B, target_key: str, actor_key: str, kind: str, pid: str = "", anonymous: bool = False, actor_name: str = ""):
    """Mirror Kumreddit social events into in-app inbox."""
    if not target_key.startswith("p:") or target_key == actor_key:
        return
    try:
        tid = int(target_key[2:])
    except ValueError:
        return
    name = "Аноним" if anonymous else (actor_name or "Игрок")
    titles = {
        "лайкнул твой пост": ("like", "❤️ Лайк поста"),
        "лайкнул твой комментарий": ("like", "❤️ Лайк комментария"),
        "прокомментировал твой пост": ("comment", "💬 Новый комментарий"),
        "ответил на твой комментарий": ("reply", "↩️ Ответ на комментарий"),
        "ответил на твой пост": ("reply", "↩️ Ответ на пост"),
        "подписался на тебя": ("follow", "➕ Новая подписка"),
        "упомянул тебя": ("mention", "🔔 Упоминание"),
    }
    mapped = titles.get(kind, ("social", f"🍊 {kind}"))
    push(B, tid, kind=mapped[0], title=mapped[1], text=f"{name}", ref=str(pid or ""), meta={"actor": actor_key})


def notify_admin_event(B, target_id: int, kind: str, title: str, text: str = ""):
    push(B, target_id, kind=kind, title=title, text=text, force=True)


def notify_donate(B, target_id: int, title: str, text: str = "", ref: str = ""):
    push(B, target_id, kind="donate_granted", title=title, text=text, ref=ref)


def notify_daily(B, target_id: int, napas: int, authority: int):
    push(
        B,
        target_id,
        kind="daily_donate",
        title="🎁 Ежедневный донат-бонус",
        text=f"+{napas} напасов, +{authority} авторитета",
        ref=time.strftime("%Y-%m-%d"),
    )
