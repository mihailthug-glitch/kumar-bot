"""Privacy-conscious Telegram account analytics for KUMAR OS.

Only aggregates counts and timestamps; message text is never read or stored.
Sampling is deliberately bounded to protect the user's Telegram account.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any


async def collect_account_analytics(account_manager: Any, user_id: int, days: int = 7) -> dict[str, Any]:
    client = getattr(account_manager, "clients", {}).get(int(user_id))
    if client is None:
        raise RuntimeError("Аккаунт не запущен. Открой «Аккаунты» и запусти личный режим Кумара.")
    if days not in (1, 7, 30):
        days = 7
    me = await client.get_me()
    own_id = int(getattr(me, "id", 0) or 0)
    now = datetime.now(timezone.utc)
    since = now.replace(hour=0,minute=0,second=0,microsecond=0) - timedelta(days=days-1)
    prior = since - timedelta(days=days)
    daily = {}
    previous = 0
    total = incoming = outgoing = media = 0
    per_chat: list[dict[str, Any]] = []
    # Hard limits: at most 20 dialogs x 300 recent messages. No message bodies.
    dialogs = await client.get_dialogs(limit=20)
    for dialog in dialogs:
        entity = getattr(dialog, "entity", None)
        if entity is None:
            continue
        count = inc = out = med = 0
        async for msg in client.iter_messages(entity, limit=300):
            dt = getattr(msg, "date", None)
            if dt is not None:
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if dt < prior:
                    # Telethon yields newest first; remaining messages are older.
                    break
                if dt < since:
                    previous += 1
                    continue
                day = dt.astimezone(timezone.utc).date().isoformat()
                daily[day] = daily.get(day,0) + 1
            else:
                continue
            count += 1
            if bool(getattr(msg, "out", False)) or int(getattr(msg, "sender_id", 0) or 0) == own_id:
                out += 1
            else:
                inc += 1
            if getattr(msg, "media", None) is not None:
                med += 1
        if count:
            title = (getattr(dialog, "name", None) or getattr(entity, "title", None)
                     or " ".join(filter(None, [getattr(entity, "first_name", None), getattr(entity, "last_name", None)]))
                     or "Чат")
            per_chat.append({"title": str(title)[:50], "total": count, "incoming": inc, "outgoing": out, "media": med})
            total += count; incoming += inc; outgoing += out; media += med
    per_chat.sort(key=lambda x: x["total"], reverse=True)
    return {"daily": daily, "previous": previous, "days": days, "total": total, "incoming": incoming, "outgoing": outgoing,
            "media": media, "chats_scanned": len(dialogs), "active_chats": len(per_chat),
            "top_chats": per_chat[:7], "sample_limit": "до 20 чатов × 300 последних сообщений",
            "generated_at": time.time()}

# Privacy-minimal KUMAR OS 4.0 aggregate analytics.
def collect_v4_analytics(app):
    from kumar_os_analytics_v4 import snapshot
    return snapshot(app)
