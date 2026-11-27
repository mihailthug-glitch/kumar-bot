"""
Kumar Feed — расширение ленты поверх Kumreddit.

Добавляет: cursor pagination, For You, multi-media, reactions, saves,
views, edit post, pin, reply-to comments. Не дублирует follow/like/comment
ядро — делегирует в Kumreddit где возможно.
"""
from __future__ import annotations

import hashlib
import time
import uuid
from typing import Any

from kumar_gameplay import RuleError
from kumar_identity import public_user, ensure_social_profile
from kumar_os_roles import can_social
from kumar_social_util import safe_int

ALLOWED_REACTIONS = ("like", "fire", "laugh", "wow", "sad", "angry")
MAX_MEDIA = 4
MAX_MEDIA_BYTES = 150_000  # per image, same as district fun
PAGE_DEFAULT = 15
PAGE_MAX = 30


def _now() -> float:
    return time.time()


def feed_root(B) -> dict:
    g = B.get_global_data()
    s = g.setdefault("social", {})
    s.setdefault("saved_posts", {})       # uid_str -> [post_id, ...]
    s.setdefault("post_views", {})        # post_id -> count
    s.setdefault("post_viewers", {})      # post_id -> {uid_str: ts} capped
    s.setdefault("reactions", {})         # post_id -> {emoji: [uid_str]}
    s.setdefault("post_edits", {})        # post_id -> last_edit_ts
    return s


def _uid(v) -> str:
    return str(int(v))


def _player_key(uid) -> str:
    return f"p:{int(uid)}"


def _parse_media(body: dict) -> list[dict]:
    """Принимает media-список или одиночное photo; строгая серверная проверка (MIME/base64/magic/размер)."""
    from kumar_fun import image_data
    from kumar_social_util import validate_image
    items = body.get("media")
    if items is None and body.get("photo") is not None:
        items = [body.get("photo")]
    if items is None:
        return []
    if not isinstance(items, list):
        raise RuleError("media должен быть списком.")
    if len(items) > MAX_MEDIA:
        raise RuleError(f"Максимум {MAX_MEDIA} изображений.")
    out = []
    for raw in items:
        if not (isinstance(raw, dict) and raw.get("mime") and raw.get("data")):
            mime, encoded = image_data(raw)  # data-url / legacy формат
            raw = {"mime": mime, "data": encoded}
        img = validate_image(raw, max_bytes=MAX_MEDIA_BYTES)
        out.append({"mime": img["mime"], "data": img["data"], "type": "image"})
    return out


def _kr_post(B, pid: str) -> dict | None:
    posts = (B.get_global_data().get("kumreddit") or {}).get("posts") or []
    return next((p for p in posts if p.get("id") == pid), None)


def _author_uid(author_key: str) -> int | None:
    if isinstance(author_key, str) and author_key.startswith("p:") and author_key[2:].isdigit():
        return int(author_key[2:])
    return None


def can_see_post(B, post: dict, viewer: int, cache: dict | None = None) -> bool:
    """Видимость поста: блоки, приватные профили, закрытые сообщества, hidden."""
    from kumar_graph import is_blocked, is_friend, is_following
    if post.get("hidden"):
        return False
    ck = (post.get("author"), post.get("community"))
    if cache is not None and ck in cache:
        return cache[ck]
    ok = _can_see_uncached(B, post, viewer, is_blocked, is_friend, is_following)
    if cache is not None:
        cache[ck] = ok
    return ok


def _can_see_uncached(B, post, viewer, is_blocked, is_friend, is_following) -> bool:
    author = _author_uid(post.get("author"))
    if author is not None and author != int(viewer):
        if is_blocked(B, viewer, author):
            return False
        try:
            aecon = B.get_user_economy(author)
            if (aecon.get("privacy") or {}).get("profile_public") is False:
                if not (is_friend(B, viewer, author) or is_following(B, viewer, author)):
                    return False
        except Exception:
            pass
    cid = post.get("community")
    if cid:
        try:
            from kumar_communities import community_visible_to
            if not community_visible_to(B, cid, viewer):
                return False
        except Exception:
            return False
    return True


def pack_post(B, post: dict, viewer: int, *, full: bool = False) -> dict:
    """Унифицированная карточка поста для API."""
    s = feed_root(B)
    pid = post["id"]
    author_key = post.get("author")
    anonymous = bool(post.get("anonymous"))
    author_card = None
    if not anonymous:
        uid = _author_uid(author_key)
        if uid is not None:
            author_card = public_user(B, uid, viewer_id=viewer)
        else:
            # virtual
            virt = ((B.get_global_data().get("kumreddit") or {}).get("virtual") or {}).get(author_key) or {}
            author_card = {
                "id": author_key,
                "name": virt.get("name") or "Житель",
                "avatar": virt.get("avatar") or "👤",
                "virtual": True,
            }
    else:
        author_card = {"id": "anon", "name": "Аноним", "avatar": "🕶️", "anonymous": True}

    likes = post.get("likes") or []
    dislikes = post.get("dislikes") or []
    viewer_key = _player_key(viewer)

    # reactions aggregate
    react_map = (s.get("reactions") or {}).get(pid) or {}
    reactions = {k: len(v) if isinstance(v, list) else 0 for k, v in react_map.items()}
    my_reaction = None
    vs = _uid(viewer)
    for k, uids in react_map.items():
        if isinstance(uids, list) and vs in uids:
            my_reaction = k
            break

    media = post.get("media")
    if not media and post.get("photo"):
        media = [post["photo"]] if isinstance(post["photo"], dict) else []

    comments = post.get("comments") or []
    packed_comments = []
    if full:
        for c in comments[-50:]:
            c_author = c.get("author")
            c_uid = _author_uid(c_author) if isinstance(c_author, str) else None
            c_card = public_user(B, c_uid, viewer_id=viewer) if c_uid else {"id": c_author, "name": "Игрок", "avatar": "👤"}
            packed_comments.append({
                "id": c.get("id"),
                "text": c.get("text"),
                "created": c.get("created"),
                "author": c_card,
                "reply_to": c.get("reply_to") or "",
                "likes": len(c.get("likes") or []),
                "liked": viewer_key in (c.get("likes") or []),
            })

    saved_list = (s.get("saved_posts") or {}).get(_uid(viewer), [])
    views = int((s.get("post_views") or {}).get(pid) or 0)

    text_full = str(post.get("text") or "")
    return {
        "id": pid,
        "title": post.get("title") or "",
        "text": text_full if full else text_full[:280],
        "truncated": (not full) and len(text_full) > 280,
        "created": post.get("created"),
        "edited_ts": (s.get("post_edits") or {}).get(pid) or 0,
        "author": author_card,
        "anonymous": anonymous,
        "media": media or [],
        "photo": post.get("photo"),  # legacy
        "likes": len(likes),
        "liked": viewer_key in likes,
        "dislikes": len(dislikes),
        "disliked": viewer_key in dislikes,
        "score": len(likes) - len(dislikes),
        "reactions": reactions,
        "my_reaction": my_reaction,
        "comment_count": len(comments),
        "comments": packed_comments if full else [],
        "views": views,
        "saved": pid in saved_list,
        "pinned": bool(post.get("pinned")),
        "boosted": float(post.get("boost_until") or 0) > _now(),
        "hidden": bool(post.get("hidden")),
        "can_edit": (not anonymous) and _author_uid(author_key) == int(viewer),
        "can_delete": _author_uid(author_key) == int(viewer) or can_social(
            viewer, "remove_post", econ=_econ_of(B, viewer), app=B),
        "community": post.get("community") or None,
        "repost_of": _pack_repost_source(B, post, viewer),
        "reposts": int((feed_root(B).get("repost_counts") or {}).get(pid) or 0),
        "can_pin": (not anonymous) and _author_uid(author_key) == int(viewer),
        "full": full,
        "source": post.get("source") or "player",
        "generated": bool(post.get("generated")),
    }


def _econ_of(B, uid: int) -> dict:
    try:
        return B.get_user_economy(int(uid))
    except Exception:
        return {}


def _pack_repost_source(B, post: dict, viewer: int) -> dict | None:
    src_id = post.get("repost_of")
    if not src_id:
        return None
    src = _kr_post(B, src_id)
    if not src or not can_see_post(B, src, viewer):
        return {"id": src_id, "unavailable": True}
    a = None if src.get("anonymous") else _author_uid(src.get("author"))
    return {
        "id": src_id,
        "title": src.get("title") or "",
        "text": str(src.get("text") or "")[:280],
        "author": public_user(B, a, viewer_id=viewer) if a is not None else {"id": "anon", "name": "Аноним"},
        "media": (src.get("media") or [])[:1],
        "created": src.get("created"),
    }


def record_view(B, viewer: int, pid: str) -> None:
    s = feed_root(B)
    views = s.setdefault("post_views", {})
    viewers = s.setdefault("post_viewers", {})
    vs = _uid(viewer)
    bucket = viewers.setdefault(pid, {})
    # one view per user per 12h
    last = float(bucket.get(vs) or 0)
    now = _now()
    if now - last < 12 * 3600:
        return
    bucket[vs] = now
    if len(bucket) > 200:
        # drop oldest
        for k, _ in sorted(bucket.items(), key=lambda x: x[1])[:50]:
            bucket.pop(k, None)
    views[pid] = int(views.get(pid) or 0) + 1


def create_post(B, uid: int, body: dict, *, community: str | None = None, repost_of: str | None = None) -> dict:
    if not can_social(uid, "post_create", econ=B.get_user_economy(uid), app=B):
        raise RuleError("Недостаточно прав.")
    if community is not None and body.get("anonymous"):
        raise RuleError("В сообществе нельзя публиковать анонимно.")
    if repost_of:
        src = _kr_post(B, repost_of)
        if not src or not can_see_post(B, src, uid):
            raise RuleError("Пост для репоста не найден.")
        if src.get("anonymous"):
            raise RuleError("Анонимные посты репостить нельзя.")
        if src.get("repost_of"):
            repost_of = src["repost_of"]  # репост репоста ссылается на оригинал
            src = _kr_post(B, repost_of) or src
        done = feed_root(B).setdefault("repost_by", {}).setdefault(repost_of, [])
        if _uid(uid) in done:
            raise RuleError("Ты уже репостил этот пост.")
    from kumar_social import Kumreddit, text
    kr = Kumreddit(B)
    kr.seed()
    viewer = _player_key(uid)
    kr.account(viewer)

    title = text(body.get("title") or body.get("text") or "Пост", 120) if body.get("title") else ""
    content_raw = body.get("text") or body.get("content") or ""
    if not isinstance(content_raw, str):
        raise RuleError("Некорректный текст.")
    media = _parse_media(body)
    anonymous = bool(body.get("anonymous"))

    if repost_of and not media and not content_raw.strip():
        content = ""
        title = title or "Репост"
    elif not media:
        content = text(content_raw, 2000)
    else:
        from kumar_social_util import clean_text
        content = clean_text(content_raw, 2000, multiline=True)
        if not content and not title:
            title = "Фото"

    if not title:
        title = (content[:80] + "…") if len(content) > 80 else (content or "Пост")

    # Rate limit via existing throttle
    activity = kr.throttle(uid, "post", 60)
    # Anon cost
    econ = B.get_user_economy(uid)
    ensure_social_profile(econ, uid)
    if anonymous:
        from kumar_social import ANON_COST
        if econ.get("balance", 0) < ANON_COST or econ.get("authority", 0) < ANON_COST:
            raise RuleError(f"Нужно {ANON_COST} напасов и авторитета для анонимного поста.")
        econ["balance"] = int(econ["balance"]) - ANON_COST
        econ["authority"] = int(econ["authority"]) - ANON_COST

    pid = uuid.uuid4().hex[:12]
    photo = media[0] if media else None
    post = {
        "id": pid,
        "author": viewer,
        "title": title[:120],
        "text": content,
        "anonymous": anonymous,
        "photo": photo,
        "media": media,
        "replies": {"authors": [], "next": 0},
        "created": kr.now,
        "generated": False,
        "source": "player",
        "likes": [],
        "dislikes": [],
        "comments": [],
        "pinned": False,
    }
    if community is not None:
        post["community"] = community
    if repost_of:
        post["repost_of"] = repost_of
    kr.data["posts"].append(post)
    activity["post"] = kr.now
    times = activity.get("post_times") or []
    times = [t for t in times if kr.now - t < 3600] + [kr.now]
    activity["post_times"] = times
    kr.trim()

    econ["posts_count"] = int(econ.get("posts_count") or 0) + 1
    if community is not None:
        idx = feed_root(B).setdefault("communities", {}).setdefault("posts", {}).setdefault(community, [])
        idx.append(pid)
    if repost_of:
        feed_root(B).setdefault("repost_by", {}).setdefault(repost_of, []).append(_uid(uid))
        rc = feed_root(B).setdefault("repost_counts", {})
        rc[repost_of] = int(rc.get(repost_of) or 0) + 1
        src_author = _author_uid(src.get("author"))
        if src_author and src_author != int(uid):
            try:
                from kumar_notify import push
                from kumar_identity import display_name
                push(B, src_author, kind="repost", title="🔁 Репост", text=display_name(B, uid),
                     ref=repost_of, meta={"actor": int(uid), "post_id": pid})
            except Exception:
                pass
    try:
        from kumar_reputation import grant_xp
        grant_xp(B, uid, "post_create")
    except Exception:
        pass

    # Mentions
    try:
        kr.mentions(title + " " + content, viewer, pid, anonymous)
    except Exception:
        pass

    return pack_post(B, post, uid, full=True)


def edit_post(B, uid: int, pid: str, body: dict) -> dict:
    post = _kr_post(B, pid)
    if not post or post.get("generated"):
        raise RuleError("Пост не найден.")
    author = _author_uid(post.get("author"))
    # Редактировать чужой контент нельзя никому (модерация = скрыть/удалить, а не переписать)
    if author != int(uid):
        raise RuleError("Можно редактировать только свой пост.")
    if not can_social(uid, "post_edit_own", econ=_econ_of(B, uid), app=B, target_uid=author):
        raise RuleError("Недостаточно прав.")

    if "text" in body:
        from kumar_social import text as text_fn
        post["text"] = text_fn(body.get("text"), 2000) if body.get("text") else post["text"]
    if "title" in body and body.get("title"):
        from kumar_social import text as text_fn
        post["title"] = text_fn(body.get("title"), 120)
    if "media" in body or "photo" in body:
        media = _parse_media(body)
        post["media"] = media
        post["photo"] = media[0] if media else None

    feed_root(B).setdefault("post_edits", {})[pid] = _now()
    return pack_post(B, post, uid, full=True)


def _purge_post_data(B, pid: str) -> None:
    s = feed_root(B)
    for bucket in ("reactions", "post_views", "post_viewers", "post_edits", "repost_counts"):
        (s.get(bucket) or {}).pop(pid, None)
    for lst in (s.get("saved_posts") or {}).values():
        if pid in lst:
            lst.remove(pid)
    c = (s.get("communities") or {}).get("posts") or {}
    for lst in c.values():
        if pid in lst:
            lst.remove(pid)


def delete_post(B, uid: int, pid: str, *, force: bool = False) -> dict:
    posts = (B.get_global_data().get("kumreddit") or {}).get("posts") or []
    post = next((p for p in posts if p.get("id") == pid), None)
    if not post:
        raise RuleError("Пост не найден.")
    author = _author_uid(post.get("author"))
    own = author == int(uid)
    if not own and not force and not can_social(uid, "remove_post", econ=_econ_of(B, uid), app=B):
        raise RuleError("Нельзя удалить чужой пост.")
    posts.remove(post)
    _purge_post_data(B, pid)
    src = post.get("repost_of")
    if src:
        rc = feed_root(B).setdefault("repost_counts", {})
        if rc.get(src):
            rc[src] = max(0, int(rc[src]) - 1)
    if author:
        try:
            econ = B.get_user_economy(author)
            econ["posts_count"] = max(0, int(econ.get("posts_count") or 0) - 1)
        except Exception:
            pass
    if not own:
        try:
            from kumar_os_audit import audit
            from kumar_os_roles import resolve_os_role
            audit(B, actor_id=int(uid), actor_role=resolve_os_role(uid, _econ_of(B, uid), B),
                  action="social_remove_post", target_id=author, old={"post": pid}, reason="moderation")
        except Exception:
            pass
    return {"deleted": pid, "ok": True}


def pin_post(B, uid: int, pid: str, enabled: bool = True) -> dict:
    post = _kr_post(B, pid)
    if not post:
        raise RuleError("Пост не найден.")
    if _author_uid(post.get("author")) != int(uid):
        raise RuleError("Закрепить можно только свой пост.")
    # unpin others of same author
    if enabled:
        author = post.get("author")
        for p in (B.get_global_data().get("kumreddit") or {}).get("posts") or []:
            if p.get("author") == author:
                p["pinned"] = False
    post["pinned"] = bool(enabled)
    return pack_post(B, post, uid, full=False)


def react(B, uid: int, pid: str, reaction: str | None, enabled: bool = True) -> dict:
    post = _kr_post(B, pid)
    if not post or not can_see_post(B, post, uid):
        raise RuleError("Пост не найден.")
    if reaction and reaction not in ALLOWED_REACTIONS:
        raise RuleError("Неизвестная реакция.")
    if enabled and reaction:
        from kumar_social_util import rate_limit
        rate_limit(B, uid, "react", 60, 60)
    s = feed_root(B)
    react_map = s.setdefault("reactions", {}).setdefault(pid, {})
    vs = _uid(uid)
    key = _player_key(uid)
    had_any = any(isinstance(u, list) and vs in u for u in react_map.values())
    # снять прошлую реакцию и синхронизированный legacy-лайк
    for uids in react_map.values():
        if isinstance(uids, list) and vs in uids:
            uids.remove(vs)
    likes = post.setdefault("likes", [])
    if key in likes:
        likes.remove(key)
    if enabled and reaction:
        react_map.setdefault(reaction, []).append(vs)
        if reaction == "like":
            likes.append(key)
        author = _author_uid(post.get("author"))
        if not had_any and author and author != int(uid) and not post.get("anonymous"):
            _reward_reaction(B, uid, author, pid)
    return pack_post(B, post, uid, full=False)


def _reward_reaction(B, giver: int, author: int, pid: str) -> None:
    """XP/уведомление за реакцию — один раз на (пользователь, пост), без фарма снятием/постановкой."""
    s = feed_root(B)
    seen = s.setdefault("react_rewarded", {}).setdefault(pid, [])
    if _uid(giver) in seen:
        return
    seen.append(_uid(giver))
    del seen[:-500]
    try:
        from kumar_reputation import grant_xp
        grant_xp(B, author, "react_received")
        grant_xp(B, giver, "react_given")
    except Exception:
        pass


def save_post(B, uid: int, pid: str, enabled: bool = True) -> dict:
    if not _kr_post(B, pid):
        raise RuleError("Пост не найден.")
    s = feed_root(B)
    saved = s.setdefault("saved_posts", {}).setdefault(_uid(uid), [])
    if enabled and pid not in saved:
        saved.insert(0, pid)
        del saved[200:]
    elif not enabled and pid in saved:
        saved.remove(pid)
    return {"post_id": pid, "saved": enabled, "ok": True}


def list_saved(B, uid: int, *, cursor: str | None = None, limit: int = PAGE_DEFAULT) -> dict:
    s = feed_root(B)
    ids = list((s.get("saved_posts") or {}).get(_uid(uid), []))
    limit = max(1, min(PAGE_MAX, int(limit)))
    start = 0
    if cursor:
        if cursor not in ids:
            return {"posts": [], "next_cursor": None, "ok": True}
        start = ids.index(cursor) + 1
    slice_ids = ids[start: start + limit]
    cache: dict = {}
    posts = []
    for pid in slice_ids:
        p = _kr_post(B, pid)
        if p and can_see_post(B, p, uid, cache):
            posts.append(pack_post(B, p, uid, full=False))
    next_cursor = slice_ids[-1] if start + limit < len(ids) else None
    return {"posts": posts, "next_cursor": next_cursor, "ok": True}


def _score_for_you(B, post: dict, viewer: int, following, interactions: dict, now: float | None = None) -> float:
    now = _now() if now is None else now
    age_h = max(0.1, (now - float(post.get("created") or now)) / 3600)
    likes = len(post.get("likes") or [])
    comments = len(post.get("comments") or [])
    author = post.get("author")
    score = likes * 2 + comments * 3
    if author in following:
        score += 15
    inter = interactions.get(author) or {}
    score += float(inter.get("score") or 0) * 0.5
    if float(post.get("boost_until") or 0) > now:
        score += 20
    if post.get("pinned"):
        score += 5
    # recency decay
    score = score / (age_h ** 0.6)
    return score


def _mode_key(B, mode: str, post: dict, uid: int, following: list, interactions: dict, as_of: float) -> float:
    if mode == "for_you":
        return _score_for_you(B, post, uid, following, interactions, now=as_of)
    if mode in ("day", "week"):
        return len(post.get("likes") or []) * 1e11 + float(post.get("created") or 0)
    return float(post.get("created") or 0)


def _encode_cursor(as_of: float, key: float, pid: str) -> str:
    return f"{int(as_of)}~{key:.9f}~{pid}"


def _decode_cursor(cursor: str | None):
    if not cursor or "~" not in str(cursor):
        return None
    try:
        as_of, key, pid = str(cursor).split("~", 2)
        return float(as_of), float(key), pid
    except ValueError:
        return None


def get_feed(
    B,
    uid: int,
    *,
    mode: str = "for_you",
    cursor: str | None = None,
    limit: int = PAGE_DEFAULT,
    community: str | None = None,
) -> dict:
    """
    mode: for_you | following | mixed | day | week
    Cursor — составной (as_of, sort_key, post_id): страницы стабильны, посты не
    дублируются и лента не «перезапускается», даже если курсорный пост удалён.
    Для For You скор считается на зафиксированный момент as_of из курсора.
    """
    from kumar_social import Kumreddit
    kr = Kumreddit(B)
    kr.seed()
    limit = max(1, min(PAGE_MAX, int(limit)))
    mode = (mode or "for_you").lower()
    if mode not in ("for_you", "following", "mixed", "day", "week"):
        mode = "for_you"

    viewer = _player_key(uid)
    econ = _econ_of(B, uid)
    following = set((kr.data.get("following") or {}).get(viewer, []))
    personalized = (econ.get("privacy") or {}).get("personalized_recs", True) is not False
    interactions = (kr.data.get("interactions") or {}).get(viewer, {}) if personalized else {}

    cur = _decode_cursor(cursor)
    as_of = cur[0] if cur else _now()

    vis_cache: dict = {}
    candidates = []
    cutoff = as_of - (86400 if mode == "day" else 7 * 86400 if mode == "week" else 0)
    for p in kr.data.get("posts") or []:
        if community is not None:
            if p.get("community") != community:
                continue
        if float(p.get("created") or 0) > as_of + 1:
            continue  # появилось после начала скролла
        if mode in ("day", "week") and float(p.get("created") or 0) < cutoff:
            continue
        if mode == "following" and (p.get("author") not in following or p.get("anonymous")):
            continue
        if not can_see_post(B, p, uid, vis_cache):
            continue
        key = _mode_key(B, mode, p, uid, list(following), interactions, as_of)
        candidates.append((key, p.get("id") or "", p))

    candidates.sort(key=lambda t: (t[0], t[1]), reverse=True)
    if cur:
        ck, cid = cur[1], cur[2]
        candidates = [t for t in candidates if (round(t[0], 9), t[1]) < (round(ck, 9), cid)]
    elif cursor:
        # legacy-курсор (просто id поста)
        for i, t in enumerate(candidates):
            if t[1] == cursor:
                candidates = candidates[i + 1:]
                break

    page = candidates[:limit]
    packed = [pack_post(B, p, uid, full=False) for _, _, p in page]
    next_cursor = _encode_cursor(as_of, page[-1][0], page[-1][1]) if len(candidates) > limit else None

    return {
        "mode": mode,
        "posts": packed,
        "next_cursor": next_cursor,
        "ok": True,
    }


def get_post(B, uid: int, pid: str) -> dict:
    post = _kr_post(B, pid)
    if not post:
        raise RuleError("Пост не найден.")
    if not can_see_post(B, post, uid) and not can_social(uid, "moderate_post", econ=_econ_of(B, uid), app=B):
        raise RuleError("Пост не найден.")
    record_view(B, uid, pid)
    return {"post": pack_post(B, post, uid, full=True), "ok": True}


class KumarFeed:
    def __init__(self, B):
        self.B = B

    def view(self, uid: int, body: dict | None = None) -> dict:
        body = body or {}
        section = str(body.get("section") or "feed")
        if section == "post":
            return get_post(self.B, uid, str(body.get("id") or body.get("post") or ""))
        if section == "saved":
            return list_saved(self.B, uid, cursor=body.get("cursor"), limit=safe_int(body.get("limit"), PAGE_DEFAULT, 1, PAGE_MAX))
        return get_feed(
            self.B,
            uid,
            mode=str(body.get("mode") or "for_you"),
            cursor=body.get("cursor"),
            limit=safe_int(body.get("limit"), PAGE_DEFAULT, 1, PAGE_MAX),
        )

    def act(self, uid: int, body: dict) -> dict:
        action = str(body.get("action") or "").strip().lower()
        pid = str(body.get("id") or body.get("post") or "")

        if action == "create":
            return {"post": create_post(self.B, uid, body), "ok": True}
        if action == "edit":
            return {"post": edit_post(self.B, uid, pid, body), "ok": True}
        if action == "delete":
            return delete_post(self.B, uid, pid)
        if action == "repost":
            return {"post": create_post(self.B, uid, body, repost_of=pid), "ok": True}
        if action == "pin":
            return {"post": pin_post(self.B, uid, pid, enabled=bool(body.get("enabled", True))), "ok": True}
        if action == "react":
            return {"post": react(self.B, uid, pid, body.get("reaction"), enabled=bool(body.get("enabled", True))), "ok": True}
        if action == "save":
            return save_post(self.B, uid, pid, enabled=bool(body.get("enabled", True)))
        if action == "unsave":
            return save_post(self.B, uid, pid, enabled=False)
        if action == "view":
            post = _kr_post(self.B, pid)
            if post and can_see_post(self.B, post, uid):
                record_view(self.B, uid, pid)
            return {"ok": True}

        # Delegate legacy like/comment/report/boost to Kumreddit
        if action in ("like", "dislike", "comment", "report", "boost", "delete_comment"):
            from kumar_social import Kumreddit
            _post = _kr_post(self.B, pid or str(body.get("post") or ""))
            if action != "delete_comment" and (not _post or not can_see_post(self.B, _post, uid)):
                raise RuleError("Пост не найден.")
            kr = Kumreddit(self.B)
            target = kr.act(uid, action if action != "delete_comment" else "delete", body)
            # return refreshed post if possible
            post = _kr_post(self.B, pid or str(body.get("post") or ""))
            if post:
                return {"post": pack_post(self.B, post, uid, full=action == "comment"), "ok": True, "target": target}
            return {"ok": True, "target": target}

        raise RuleError("Неизвестное действие ленты.")
