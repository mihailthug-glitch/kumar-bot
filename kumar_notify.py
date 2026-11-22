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
}

KIND_CATEGORY = {
    "reply": "social",
    "comment": "social",
    "like": "social",
    "follow": "social",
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

    now = time.time()
    dedup_key = f"{kind}|{ref}|{title}"[:120]
    items = _user_list(B, uid)
    # dedup
    for it in items[-30:]:
        if it.get("dedup") == dedup_key and now - float(it.get("ts") or 0) < DEDUP_TTL:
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
    if len(items) > MAX_PER_USER:
        del items[:-MAX_PER_USER]
    return entry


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
    return {
        "items": items[:limit],
        "unread": unread,
        "total": len(_user_list(B, user_id)),
        "prefs": ensure_prefs(econ),
    }


def mark_read(B, user_id: int, notif_id: str | None = None, all_items: bool = False) -> int:
    items = _user_list(B, user_id)
    n = 0
    for it in items:
        if all_items or (notif_id and it.get("id") == notif_id):
            if not it.get("read"):
                it["read"] = True
                n += 1
            if notif_id and not all_items:
                break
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
