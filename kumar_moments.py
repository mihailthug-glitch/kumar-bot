"""
Kumar Moments — Stories (24h).

Хранение: _global["social"]["moments"]
Авто-истечение по expires_ts; cleanup() удаляет просроченные.
"""
from __future__ import annotations

import time
import uuid
from typing import Any

from kumar_gameplay import RuleError
from kumar_identity import public_user, ensure_social_profile
from kumar_graph import is_following, is_friend, is_blocked
from kumar_os_roles import can_social
from kumar_social_util import clean_text, safe_int, validate_image

STORY_TTL = 86400  # 24h
MAX_ACTIVE_PER_USER = 30
ARCHIVE_TTL = 30 * 86400   # автор видит свои истёкшие истории в архиве 30 дней, потом удаляются совсем
STORY_REACTIONS = ("like", "fire", "laugh", "wow", "sad", "heart")
_CLEANUP_EVERY = 60.0


def _now() -> float:
    return time.time()


def _uid(v) -> str:
    return str(int(v))


def root(B) -> dict:
    g = B.get_global_data()
    s = g.setdefault("social", {})
    m = s.setdefault("moments", {})
    m.setdefault("items", {})       # id -> story
    m.setdefault("by_user", {})     # uid -> [story_id]
    m.setdefault("views", {})       # story_id -> {uid: ts}
    m.setdefault("reactions", {})   # story_id -> {uid: reaction}
    return m


def _drop(m: dict, sid: str, st: dict) -> None:
    m["items"].pop(sid, None)
    m.get("views", {}).pop(sid, None)
    m.get("reactions", {}).pop(sid, None)
    lst = (m.get("by_user") or {}).get(str(st.get("author") or "")) or []
    if sid in lst:
        lst.remove(sid)


def is_expired(st: dict, now: float | None = None) -> bool:
    return float(st.get("expires_ts") or 0) <= (_now() if now is None else now)


def cleanup(B, *, force: bool = False) -> int:
    """
    Жёстко удаляет истории (и медиа) старше срока архива. Истёкшие (24ч) становятся
    недоступными всем, кроме автора (архив). Дёргается не чаще раза в минуту.
    """
    m = root(B)
    now = _now()
    if not force and now - float(m.get("_last_cleanup") or 0) < _CLEANUP_EVERY:
        return 0
    m["_last_cleanup"] = now
    removed = 0
    for sid, st in list((m.get("items") or {}).items()):
        if float(st.get("expires_ts") or 0) + ARCHIVE_TTL <= now:
            _drop(m, sid, st)
            removed += 1
    return removed


def _pack_story(B, st: dict, viewer: int, *, include_viewers: bool = False) -> dict:
    m = root(B)
    sid = st["id"]
    author_id = int(st.get("author") or 0)
    views = (m.get("views") or {}).get(sid) or {}
    reacts = (m.get("reactions") or {}).get(sid) or {}
    card = {
        "id": sid,
        "author": public_user(B, author_id, viewer_id=viewer),
        "type": st.get("type") or "image",
        "media": st.get("media"),
        "text": st.get("text") or "",
        "created_ts": st.get("created_ts") or 0,
        "expires_ts": st.get("expires_ts") or 0,
        "views_count": len(views),
        "viewed": _uid(viewer) in views,
        "my_reaction": reacts.get(_uid(viewer)),
        "reactions_count": len(reacts),
        "privacy": st.get("privacy") or "followers",
        "expired": is_expired(st),
    }
    if include_viewers and int(viewer) == author_id:
        viewers = []
        for u_s, ts in sorted(views.items(), key=lambda x: -float(x[1]))[:50]:
            viewers.append({
                "user": public_user(B, int(u_s), viewer_id=viewer),
                "ts": ts,
                "reaction": reacts.get(u_s),
            })
        card["viewers"] = viewers
    return card


def _can_view(B, st: dict, viewer: int) -> bool:
    author = int(st.get("author") or 0)
    if int(viewer) == author:
        return True
    if is_expired(st):
        return False
    if is_blocked(B, author, viewer):
        return False
    priv = st.get("privacy") or "followers"
    if priv == "public":
        return True
    if priv == "friends":
        return is_friend(B, author, viewer)
    # followers (default)
    return is_following(B, viewer, author) or is_friend(B, author, viewer)


def create_story(B, uid: int, body: dict) -> dict:
    if not can_social(uid, "story_create", econ=B.get_user_economy(uid), app=B):
        raise RuleError("Недостаточно прав.")
    cleanup(B)
    from kumar_social_util import rate_limit
    rate_limit(B, uid, "story_create", 20, 3600)
    m = root(B)
    active = [s for s in (m.get("by_user") or {}).get(_uid(uid), [])
              if s in (m.get("items") or {}) and not is_expired(m["items"][s])]
    if len(active) >= MAX_ACTIVE_PER_USER:
        raise RuleError(f"Лимит активных историй: {MAX_ACTIVE_PER_USER}.")

    media = body.get("media")
    text = clean_text(body.get("text"), 200)
    stype = str(body.get("type") or "image").lower()
    if stype not in ("image", "video", "text"):
        stype = "image"
    if stype == "video":
        raise RuleError("Видео-истории пока не поддерживаются: нет видео-хранилища. Используй фото.")
    if stype == "image":
        media = validate_image(media)  # MIME whitelist, magic bytes, размер
    else:
        media = None
    if stype == "text" and not text:
        raise RuleError("Текстовая история не может быть пустой.")

    privacy = str(body.get("privacy") or "followers").lower()
    if privacy not in ("public", "followers", "friends"):
        privacy = "followers"

    sid = uuid.uuid4().hex[:12]
    now = _now()
    st = {
        "id": sid,
        "author": int(uid),
        "type": stype,
        "media": media,
        "text": text,
        "created_ts": now,
        "expires_ts": now + STORY_TTL,
        "privacy": privacy,
    }
    m.setdefault("items", {})[sid] = st
    m.setdefault("by_user", {}).setdefault(_uid(uid), []).append(sid)
    m.setdefault("views", {})[sid] = {}
    m.setdefault("reactions", {})[sid] = {}
    try:
        from kumar_reputation import grant_xp
        grant_xp(B, uid, "story_create")
    except Exception:
        pass
    return _pack_story(B, st, uid, include_viewers=True)


def delete_story(B, uid: int, sid: str) -> dict:
    m = root(B)
    st = (m.get("items") or {}).get(sid)
    if not st:
        raise RuleError("История не найдена.")
    if int(st.get("author") or 0) != int(uid) and not can_social(uid, "remove_post", econ=B.get_user_economy(uid), app=B):
        raise RuleError("Можно удалить только свою историю.")
    own = int(st.get("author") or 0) == int(uid)
    _drop(m, sid, st)
    if not own:
        try:
            from kumar_os_audit import audit
            audit(B, actor_id=int(uid), actor_role="admin", action="social_remove_story",
                  target_id=int(st.get("author") or 0), old={"story": sid}, reason="moderation")
        except Exception:
            pass
    return {"ok": True, "deleted": sid}


def view_story(B, viewer: int, sid: str) -> dict:
    cleanup(B)
    m = root(B)
    st = (m.get("items") or {}).get(sid)
    if not st or (is_expired(st) and int(st.get("author") or 0) != int(viewer)):
        raise RuleError("История недоступна.")
    if not _can_view(B, st, viewer):
        raise RuleError("Нет доступа к истории.")
    views = m.setdefault("views", {}).setdefault(sid, {})
    if _uid(viewer) not in views and int(st.get("author") or 0) != int(viewer):
        views[_uid(viewer)] = _now()
    return _pack_story(B, st, viewer, include_viewers=(int(st.get("author") or 0) == int(viewer)))


def react_story(B, viewer: int, sid: str, reaction: str | None, enabled: bool = True) -> dict:
    view_story(B, viewer, sid)  # доступ + учёт просмотра
    m = root(B)
    reacts = m.setdefault("reactions", {}).setdefault(sid, {})
    st = m["items"][sid]
    if enabled:
        reaction = str(reaction or "like").lower()
        if reaction not in STORY_REACTIONS:
            raise RuleError("Неизвестная реакция.")
        fresh = _uid(viewer) not in reacts
        reacts[_uid(viewer)] = reaction
        author = int(st.get("author") or 0)
        if fresh and author != int(viewer):
            try:
                from kumar_notify import push
                from kumar_identity import display_name
                push(B, author, kind="story_reaction", title="Реакция на историю",
                     text=f"{display_name(B, viewer)}: {reaction}", ref=sid,
                     meta={"actor": int(viewer), "story_id": sid})
            except Exception:
                pass
    else:
        reacts.pop(_uid(viewer), None)
    return _pack_story(B, st, viewer)


def reply_story(B, viewer: int, sid: str, text: str) -> dict:
    """Ответ на историю — личное сообщение автору (с проверкой блокировок и приватности)."""
    st_pack = view_story(B, viewer, sid)
    author = int(st_pack["author"]["id"])
    if author == int(viewer):
        raise RuleError("Нельзя отвечать на свою историю.")
    from kumar_messenger import open_dm, send_message
    conv = open_dm(B, viewer, author)
    reply_text = clean_text(text, 500)
    if not reply_text:
        raise RuleError("Пустой ответ.")
    res = send_message(B, viewer, conv["id"], {"text": f"↩️ Ответ на историю: {reply_text}"})
    try:
        from kumar_notify import push
        from kumar_identity import display_name
        push(B, author, kind="story_reply", title="Ответ на историю",
             text=f"{display_name(B, viewer)}: {reply_text[:80]}", ref=sid,
             meta={"actor": int(viewer), "story_id": sid, "conv_id": conv["id"]})
    except Exception:
        pass
    return {"conv_id": conv["id"], "message": res.get("message"), "ok": True}


def list_feed(B, viewer: int) -> dict:
    """Stories from self + following/friends, grouped by author."""
    cleanup(B)
    m = root(B)
    now = _now()
    items = m.get("items") or {}
    by_user = m.get("by_user") or {}

    # candidate authors: self + people we follow (via graph/kumreddit)
    authors = {_uid(viewer)}
    try:
        fol = (B.get_global_data().get("kumreddit") or {}).get("following") or {}
        for key in fol.get(f"p:{int(viewer)}", []) or []:
            if isinstance(key, str) and key.startswith("p:"):
                authors.add(key[2:])
    except Exception:
        pass
    try:
        from kumar_graph import social_root
        friends = (social_root(B).get("friendships") or {}).get(_uid(viewer), [])
        authors.update(friends)
    except Exception:
        pass

    groups = []
    for u_s in authors:
        sids = [s for s in by_user.get(u_s, []) if s in items and not is_expired(items[s], now)]
        if not sids:
            continue
        # filter visibility
        visible = []
        for sid in sids:
            st = items[sid]
            if _can_view(B, st, viewer):
                visible.append(_pack_story(B, st, viewer))
        if not visible:
            continue
        visible.sort(key=lambda x: float(x.get("created_ts") or 0))
        all_viewed = all(v.get("viewed") or int(u_s) == int(viewer) for v in visible)
        groups.append({
            "author": public_user(B, int(u_s), viewer_id=viewer),
            "stories": visible,
            "all_viewed": all_viewed,
            "latest_ts": max(float(v.get("created_ts") or 0) for v in visible),
        })
    groups.sort(key=lambda g: (g.get("all_viewed"), -float(g.get("latest_ts") or 0)))
    return {"groups": groups, "ok": True}


def list_archive(B, uid: int, *, limit: int = 30) -> dict:
    """Архив автора: активные и истёкшие истории (хранятся ARCHIVE_TTL), новые сверху."""
    cleanup(B)
    m = root(B)
    items = m.get("items") or {}
    sids = list((m.get("by_user") or {}).get(_uid(uid), []))
    out = []
    for sid in reversed(sids):
        st = items.get(sid)
        if st:
            out.append(_pack_story(B, st, uid, include_viewers=True))
        if len(out) >= limit:
            break
    return {"stories": out, "ok": True}


class KumarMoments:
    def __init__(self, B):
        self.B = B

    def view(self, uid: int, body: dict | None = None) -> dict:
        body = body or {}
        section = str(body.get("section") or "feed")
        if section == "archive":
            return list_archive(self.B, uid, limit=safe_int(body.get("limit"), 30, 1, 100))
        if section == "story":
            return {"story": view_story(self.B, uid, str(body.get("id") or "")), "ok": True}
        return list_feed(self.B, uid)

    def act(self, uid: int, body: dict) -> dict:
        action = str(body.get("action") or "").strip().lower()
        sid = str(body.get("id") or body.get("story_id") or "")
        if action == "create":
            return {"story": create_story(self.B, uid, body), "ok": True}
        if action == "delete":
            return delete_story(self.B, uid, sid)
        if action == "view":
            return {"story": view_story(self.B, uid, sid), "ok": True}
        if action == "react":
            return {"story": react_story(self.B, uid, sid, body.get("reaction"), bool(body.get("enabled", True))), "ok": True}
        if action == "reply":
            return reply_story(self.B, uid, sid, body.get("text") or "")
        if action == "cleanup":
            return {"removed": cleanup(self.B, force=True), "ok": True}
        raise RuleError("Неизвестное действие Moments.")
