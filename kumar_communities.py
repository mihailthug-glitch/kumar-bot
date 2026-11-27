"""
Kumar Communities — сообщества + Discover.

Хранение: _global["social"]["communities"]
Роли: owner, administrator, moderator, member
"""
from __future__ import annotations

import re
import time
import uuid
from typing import Any

from kumar_gameplay import RuleError
from kumar_identity import public_user, ensure_social_profile, search_players, recommend_players, display_name
from kumar_os_roles import can_social
from kumar_social_util import clean_text, safe_int, validate_image, rate_limit

ROLES = ("owner", "administrator", "moderator", "member")
ROLE_RANK = {"owner": 4, "administrator": 3, "moderator": 2, "member": 1}
MAX_COMMUNITIES_PER_USER = 20
MAX_MEMBERS = 500
SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{2,31}$")


def _now() -> float:
    return time.time()


def _uid(v) -> str:
    return str(int(v))


def root(B) -> dict:
    g = B.get_global_data()
    s = g.setdefault("social", {})
    c = s.setdefault("communities", {})
    c.setdefault("items", {})          # id -> community
    c.setdefault("members", {})        # id -> {uid: {role, joined_ts}}
    c.setdefault("invites", {})        # id -> {uid: {from, ts}}
    c.setdefault("requests", {})       # id -> {uid: ts}  join requests for private
    c.setdefault("user_index", {})     # uid -> [community_id]
    c.setdefault("slug_index", {})     # slug -> id
    c.setdefault("posts", {})          # community_id -> [post_id] (посты хранятся в kumreddit, здесь индекс)
    c.setdefault("pinned", {})         # community_id -> [post_id] закреплённые объявления (до 3)
    c.setdefault("bans", {})           # community_id -> {uid: ts} исключённые с запретом возврата
    return c


def community_visible_to(B, cid: str, viewer: int) -> bool:
    """Контент сообщества виден: публичное — всем, закрытое — участникам."""
    c = root(B)
    item = (c.get("items") or {}).get(cid)
    if not item or item.get("deleted"):
        return False
    return bool(item.get("public", True)) or _member(c, cid, viewer) is not None


def _img(raw) -> dict | None:
    """Аватар/обложка сообщества: строгая проверка либо None."""
    if raw is None:
        return None
    from kumar_social_util import MAX_COVER_BYTES
    return validate_image(raw, max_bytes=MAX_COVER_BYTES)


def _get(c: dict, cid: str) -> dict:
    item = (c.get("items") or {}).get(cid)
    if not item or item.get("deleted"):
        raise RuleError("Сообщество не найдено.")
    return item


def _member(c: dict, cid: str, uid: int) -> dict | None:
    return ((c.get("members") or {}).get(cid) or {}).get(_uid(uid))


def _require_member(c: dict, cid: str, uid: int) -> dict:
    m = _member(c, cid, uid)
    if not m:
        raise RuleError("Вы не участник сообщества.")
    return m


def _require_role(c: dict, cid: str, uid: int, min_role: str) -> dict:
    m = _require_member(c, cid, uid)
    if ROLE_RANK.get(m.get("role") or "member", 0) < ROLE_RANK.get(min_role, 99):
        # platform admin override
        raise RuleError("Недостаточно прав в сообществе.")
    return m


def _pack(B, c: dict, cid: str, viewer: int) -> dict:
    item = _get(c, cid)
    members = (c.get("members") or {}).get(cid) or {}
    my = members.get(_uid(viewer))
    owner_id = int(item.get("owner") or 0)
    return {
        "id": cid,
        "slug": item.get("slug") or "",
        "title": item.get("title") or "",
        "description": item.get("description") or "",
        "avatar": item.get("avatar"),
        "cover": item.get("cover"),
        "public": bool(item.get("public", True)),
        "members_count": len(members),
        "owner": public_user(B, owner_id, viewer_id=viewer) if owner_id else None,
        "my_role": (my or {}).get("role") if my else None,
        "is_member": bool(my),
        "pending_invite": _uid(viewer) in ((c.get("invites") or {}).get(cid) or {}),
        "pending_request": _uid(viewer) in ((c.get("requests") or {}).get(cid) or {}),
        "created_ts": item.get("created_ts") or 0,
        "posts_count": len((c.get("posts") or {}).get(cid) or []),
        "can_post": bool(my),
        "can_moderate": bool(my) and ROLE_RANK.get((my or {}).get("role") or "member", 0) >= ROLE_RANK["moderator"],
    }


def create_community(B, uid: int, body: dict) -> dict:
    if not can_social(uid, "community_create", econ=B.get_user_economy(uid), app=B):
        raise RuleError("Недостаточно прав.")
    c = root(B)
    owned = [x for x in (c.get("user_index") or {}).get(_uid(uid), [])
             if (_member(c, x, uid) or {}).get("role") == "owner"]
    if len(owned) >= MAX_COMMUNITIES_PER_USER:
        raise RuleError(f"Лимит сообществ: {MAX_COMMUNITIES_PER_USER}.")

    rate_limit(B, uid, "community_create", 5, 3600)
    title = clean_text(body.get("title"), 80)
    if len(title) < 2:
        raise RuleError("Название слишком короткое.")
    description = clean_text(body.get("description"), 500, multiline=True)
    slug = str(body.get("slug") or "").strip().lower()
    if not slug:
        # auto slug from title
        base = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:24] or "club"
        slug = base
        n = 1
        while slug in (c.get("slug_index") or {}):
            n += 1
            slug = f"{base}_{n}"
    if not SLUG_RE.match(slug):
        raise RuleError("Slug: 3–32, латиница/цифры/_, с буквы.")
    if slug in (c.get("slug_index") or {}):
        raise RuleError("Такой slug уже занят.")

    cid = uuid.uuid4().hex[:12]
    now = _now()
    c.setdefault("items", {})[cid] = {
        "id": cid,
        "slug": slug,
        "title": title,
        "description": description,
        "avatar": _img(body.get("avatar")),
        "cover": _img(body.get("cover")),
        "public": bool(body.get("public", True)),
        "owner": int(uid),
        "created_ts": now,
        "deleted": False,
    }
    c.setdefault("slug_index", {})[slug] = cid
    c.setdefault("members", {})[cid] = {
        _uid(uid): {"role": "owner", "joined_ts": now}
    }
    c.setdefault("user_index", {}).setdefault(_uid(uid), []).append(cid)
    c.setdefault("posts", {})[cid] = []
    c.setdefault("invites", {})[cid] = {}
    c.setdefault("requests", {})[cid] = {}
    try:
        from kumar_reputation import grant_xp
        grant_xp(B, uid, "community_create")
    except Exception:
        pass
    return _pack(B, c, cid, uid)


def update_community(B, uid: int, cid: str, body: dict) -> dict:
    c = root(B)
    item = _get(c, cid)
    _require_role(c, cid, uid, "administrator")
    if "title" in body:
        t = clean_text(body.get("title"), 80)
        if len(t) < 2:
            raise RuleError("Название слишком короткое.")
        item["title"] = t
    if "description" in body:
        item["description"] = clean_text(body.get("description"), 500, multiline=True)
    if "public" in body:
        item["public"] = bool(body.get("public"))
    if "avatar" in body:
        item["avatar"] = _img(body.get("avatar"))
    if "cover" in body:
        item["cover"] = _img(body.get("cover"))
    return _pack(B, c, cid, uid)


def join_community(B, uid: int, cid: str) -> dict:
    c = root(B)
    item = _get(c, cid)
    if _member(c, cid, uid):
        return _pack(B, c, cid, uid)
    if _uid(uid) in (c.get("bans") or {}).get(cid, {}):
        raise RuleError("Вы исключены из этого сообщества.")
    from kumar_graph import is_blocked
    if is_blocked(B, uid, int(item.get("owner") or 0)):
        raise RuleError("Сообщество недоступно.")
    rate_limit(B, uid, "community_join", 20, 3600)
    members = c.setdefault("members", {}).setdefault(cid, {})
    if len(members) >= MAX_MEMBERS:
        raise RuleError("Сообщество заполнено.")

    # invite takes priority
    invites = c.setdefault("invites", {}).setdefault(cid, {})
    if _uid(uid) in invites:
        members[_uid(uid)] = {"role": "member", "joined_ts": _now()}
        invites.pop(_uid(uid), None)
        idx = c.setdefault("user_index", {}).setdefault(_uid(uid), [])
        if cid not in idx:
            idx.append(cid)
        return _pack(B, c, cid, uid)

    if not item.get("public", True):
        # join request
        c.setdefault("requests", {}).setdefault(cid, {})[_uid(uid)] = _now()
        return {"ok": True, "status": "requested", "community": _pack(B, c, cid, uid)}

    members[_uid(uid)] = {"role": "member", "joined_ts": _now()}
    c.setdefault("user_index", {}).setdefault(_uid(uid), []).append(cid)
    try:
        from kumar_reputation import grant_xp
        grant_xp(B, uid, "community_join")
    except Exception:
        pass
    return _pack(B, c, cid, uid)


def leave_community(B, uid: int, cid: str) -> dict:
    c = root(B)
    item = _get(c, cid)
    m = _require_member(c, cid, uid)
    if m.get("role") == "owner":
        # transfer or delete if sole member
        members = c.get("members", {}).get(cid) or {}
        others = [u for u, info in members.items() if u != _uid(uid)]
        if others:
            # promote highest role
            others.sort(key=lambda u: -ROLE_RANK.get((members[u] or {}).get("role") or "member", 0))
            new_owner = others[0]
            members[new_owner]["role"] = "owner"
            item["owner"] = int(new_owner)
        else:
            item["deleted"] = True
            slug = item.get("slug")
            if slug:
                (c.get("slug_index") or {}).pop(slug, None)
    members = c.setdefault("members", {}).setdefault(cid, {})
    members.pop(_uid(uid), None)
    lst = c.setdefault("user_index", {}).setdefault(_uid(uid), [])
    if cid in lst:
        lst.remove(cid)
    return {"ok": True, "left": cid}


def invite_member(B, uid: int, cid: str, target: int) -> dict:
    c = root(B)
    _require_role(c, cid, uid, "moderator")
    if _member(c, cid, target):
        raise RuleError("Уже участник.")
    from kumar_graph import is_blocked
    if is_blocked(B, uid, target):
        raise RuleError("Пользователь недоступен.")
    if _uid(target) in (c.get("bans") or {}).get(cid, {}):
        raise RuleError("Пользователь исключён из сообщества.")
    if _uid(target) in (c.get("invites") or {}).get(cid, {}):
        raise RuleError("Приглашение уже отправлено.")
    rate_limit(B, uid, "community_invite", 30, 3600)
    c.setdefault("invites", {}).setdefault(cid, {})[_uid(target)] = {
        "from": int(uid), "ts": _now()
    }
    try:
        from kumar_notify import push
        push(B, target, kind="community_invite", title="Приглашение в сообщество",
             text=f"{display_name(B, uid)} приглашает в «{_get(c, cid).get('title')}»",
             ref=cid, meta={"community_id": cid, "actor": int(uid)})
    except Exception:
        pass
    return {"ok": True, "invited": int(target)}


def handle_join_request(B, uid: int, cid: str, target: int, accept: bool) -> dict:
    c = root(B)
    _require_role(c, cid, uid, "moderator")
    reqs = c.setdefault("requests", {}).setdefault(cid, {})
    if _uid(target) not in reqs:
        raise RuleError("Заявка не найдена.")
    reqs.pop(_uid(target), None)
    if accept:
        members = c.setdefault("members", {}).setdefault(cid, {})
        if len(members) >= MAX_MEMBERS:
            raise RuleError("Сообщество заполнено.")
        if _uid(target) not in members:
            members[_uid(target)] = {"role": "member", "joined_ts": _now()}
            idx = c.setdefault("user_index", {}).setdefault(_uid(target), [])
            if cid not in idx:
                idx.append(cid)
        return {"ok": True, "accepted": int(target)}
    return {"ok": True, "rejected": int(target)}


def set_role(B, uid: int, cid: str, target: int, role: str) -> dict:
    c = root(B)
    role = str(role or "").lower()
    if role not in ("administrator", "moderator", "member"):
        raise RuleError("Роль: administrator | moderator | member.")
    actor = _require_role(c, cid, uid, "administrator")
    tm = _require_member(c, cid, target)
    if tm.get("role") == "owner":
        raise RuleError("Нельзя менять роль владельца.")
    if role == "administrator" and actor.get("role") != "owner":
        raise RuleError("Администраторов назначает только owner.")
    tm["role"] = role
    return {"ok": True, "target": int(target), "role": role}


def kick_member(B, uid: int, cid: str, target: int, ban: bool = True) -> dict:
    c = root(B)
    actor = _require_role(c, cid, uid, "moderator")
    tm = _member(c, cid, target)
    if not tm:
        raise RuleError("Не участник.")
    if tm.get("role") == "owner":
        raise RuleError("Нельзя исключить владельца.")
    if ROLE_RANK.get(tm.get("role"), 0) >= ROLE_RANK.get(actor.get("role"), 0) and actor.get("role") != "owner":
        raise RuleError("Недостаточно прав для исключения.")
    (c.get("members") or {}).get(cid, {}).pop(_uid(target), None)
    lst = c.setdefault("user_index", {}).setdefault(_uid(target), [])
    if cid in lst:
        lst.remove(cid)
    if ban:  # без бана исключённый мог бы мгновенно вернуться в публичное сообщество
        c.setdefault("bans", {}).setdefault(cid, {})[_uid(target)] = _now()
    return {"ok": True, "kicked": int(target), "banned": bool(ban)}


def unban_member(B, uid: int, cid: str, target: int) -> dict:
    c = root(B)
    _require_role(c, cid, uid, "administrator")
    (c.get("bans") or {}).get(cid, {}).pop(_uid(target), None)
    return {"ok": True, "unbanned": int(target)}


# ---------- Посты и объявления сообщества ----------

MAX_PINNED = 3


def create_community_post(B, uid: int, cid: str, body: dict) -> dict:
    from kumar_feed import create_post
    c = root(B)
    _get(c, cid)
    _require_member(c, cid, uid)
    return {"post": create_post(B, uid, body, community=cid), "ok": True}


def list_community_posts(B, viewer: int, cid: str, *, cursor: str | None = None, limit: int = 15) -> dict:
    from kumar_feed import get_feed, pack_post, _kr_post
    c = root(B)
    _get(c, cid)
    if not community_visible_to(B, cid, viewer):
        raise RuleError("Сообщество закрытое.")
    page = get_feed(B, viewer, mode="mixed", cursor=cursor, limit=limit, community=cid)
    pinned = []
    if not cursor:
        for pid in (c.get("pinned") or {}).get(cid, []):
            p = _kr_post(B, pid)
            if p:
                card = pack_post(B, p, viewer, full=False)
                card["announcement"] = True
                pinned.append(card)
    pinned_ids = {x["id"] for x in pinned}
    page["posts"] = [x for x in page["posts"] if x["id"] not in pinned_ids]
    page["pinned"] = pinned
    return page


def pin_announcement(B, uid: int, cid: str, pid: str, enabled: bool = True) -> dict:
    from kumar_feed import _kr_post
    c = root(B)
    _require_role(c, cid, uid, "moderator")
    post = _kr_post(B, pid)
    if not post or post.get("community") != cid:
        raise RuleError("Пост не из этого сообщества.")
    lst = c.setdefault("pinned", {}).setdefault(cid, [])
    if enabled and pid not in lst:
        if len(lst) >= MAX_PINNED:
            raise RuleError(f"Можно закрепить не более {MAX_PINNED} объявлений.")
        lst.insert(0, pid)
    elif not enabled and pid in lst:
        lst.remove(pid)
    return {"ok": True, "pinned": list(lst)}


def remove_community_post(B, uid: int, cid: str, pid: str) -> dict:
    from kumar_feed import _kr_post, delete_post
    c = root(B)
    post = _kr_post(B, pid)
    if not post or post.get("community") != cid:
        raise RuleError("Пост не найден.")
    own = post.get("author") == f"p:{int(uid)}"
    if not own:
        _require_role(c, cid, uid, "moderator")
    lst = (c.get("pinned") or {}).get(cid, [])
    if pid in lst:
        lst.remove(pid)
    return delete_post(B, uid, pid, force=True)


def list_members(B, cid: str, viewer: int, *, limit: int = 50) -> list[dict]:
    c = root(B)
    item = _get(c, cid)
    if not item.get("public", True) and not _member(c, cid, viewer):
        raise RuleError("Сообщество закрытое.")
    members = (c.get("members") or {}).get(cid) or {}
    out = []
    for u_s, info in members.items():
        card = public_user(B, int(u_s), viewer_id=viewer)
        out.append({"user": card, "role": info.get("role"), "joined_ts": info.get("joined_ts")})
    out.sort(key=lambda x: (-ROLE_RANK.get(x.get("role") or "member", 0), x.get("joined_ts") or 0))
    return out[: max(1, min(200, limit))]


def list_communities(B, viewer: int, *, section: str = "mine", query: str = "", limit: int = 30) -> dict:
    c = root(B)
    limit = max(1, min(50, int(limit)))
    items = c.get("items") or {}

    if section == "mine":
        ids = list((c.get("user_index") or {}).get(_uid(viewer), []))
    elif section == "invites":
        ids = [cid for cid, inv in (c.get("invites") or {}).items() if _uid(viewer) in inv]
    else:
        ids = list(items.keys())

    q = (query or "").strip().lower()
    out = []
    for cid in ids:
        item = items.get(cid)
        if not item or item.get("deleted"):
            continue
        if section == "discover" and not item.get("public", True):
            continue
        if q and q not in (item.get("title") or "").lower() and q not in (item.get("slug") or ""):
            continue
        out.append(_pack(B, c, cid, viewer))
        if len(out) >= limit * 2:
            break

    if section == "discover":
        out.sort(key=lambda x: (-int(x.get("members_count") or 0), -float(x.get("created_ts") or 0)))
    return {"communities": out[:limit], "ok": True}


def get_community(B, viewer: int, cid_or_slug: str) -> dict:
    c = root(B)
    cid = cid_or_slug
    if cid not in (c.get("items") or {}):
        cid = (c.get("slug_index") or {}).get(str(cid_or_slug).lower()) or cid_or_slug
    item = _get(c, cid)
    if not item.get("public", True) and not _member(c, cid, viewer):
        # limited preview
        return {
            "community": {
                "id": cid,
                "title": item.get("title"),
                "slug": item.get("slug"),
                "public": False,
                "members_count": len((c.get("members") or {}).get(cid) or {}),
                "is_member": False,
            },
            "ok": True,
        }
    data = _pack(B, c, cid, viewer)
    return {"community": data, "ok": True}


# ---------- Discover ----------

def _cards(B, viewer: int, uids, limit: int) -> list[dict]:
    """Карточки без себя, без блокировок и скрытых профилей."""
    from kumar_graph import is_blocked
    out = []
    for u in uids:
        if int(u) == int(viewer) or is_blocked(B, viewer, u):
            continue
        card = public_user(B, u, viewer_id=viewer)
        if card.get("hidden"):
            continue
        out.append(card)
        if len(out) >= limit:
            break
    return out


def recommend_users(B, viewer: int, *, limit: int = 12) -> list[dict]:
    """
    Рекомендации на открытых сигналах (личные сообщения НЕ анализируются):
      общие друзья, общие подписки, общие сообщества, взаимодействия с публичными
      постами, явно заданные интересы; фоллбэк — недавно активные.
    Каждая карточка содержит `reasons` — почему показана. Отключается privacy.personalized_recs.
    """
    from kumar_graph import is_blocked, is_friend, is_following, social_root
    econ = B.get_user_economy(viewer)
    ensure_social_profile(econ, viewer)
    if (econ.get("privacy") or {}).get("personalized_recs", True) is False:
        return []
    limit = max(1, min(30, int(limit)))
    g = B.get_global_data()
    kr = g.get("kumreddit") or {}
    fol = kr.get("following") or {}
    friendships = social_root(B).get("friendships") or {}
    me = _uid(viewer)
    my_key = f"p:{me}"
    scores: dict[str, float] = {}
    reasons: dict[str, dict[str, Any]] = {}

    def add(u, pts: float, reason: str, detail: Any = True):
        u = str(u)
        if not u.isdigit() or u == me:
            return
        scores[u] = scores.get(u, 0.0) + pts
        reasons.setdefault(u, {})[reason] = detail

    # 1) общие друзья
    mutual: dict[str, int] = {}
    my_friends = set(friendships.get(me, []))
    for f in my_friends:
        for g_ in friendships.get(f, []):
            if g_ != me and g_ not in my_friends:
                mutual[g_] = mutual.get(g_, 0) + 1
    for u, n in mutual.items():
        add(u, 4.0 * min(n, 5), "mutual_friends", n)

    # 2) на кого подписаны мои подписки
    my_following = set(fol.get(my_key, []) if isinstance(fol.get(my_key), list) else [])
    via: dict[str, int] = {}
    for k in my_following:
        for other in (fol.get(k) or []) if isinstance(fol.get(k), list) else []:
            if isinstance(other, str) and other.startswith("p:") and other != my_key and other not in my_following:
                via[other[2:]] = via.get(other[2:], 0) + 1
    for u, n in via.items():
        add(u, 2.0 * min(n, 5), "followed_by_your_follows", n)

    # 3) общие сообщества
    cr = root(B)
    shared: dict[str, int] = {}
    for cid in (cr.get("user_index") or {}).get(me, []):
        item = (cr.get("items") or {}).get(cid)
        if not item or item.get("deleted") or not item.get("public", True):
            continue  # закрытые сообщества не раскрываем рекомендациями
        for u in list(((cr.get("members") or {}).get(cid) or {}).keys())[:300]:
            if u != me:
                shared[u] = shared.get(u, 0) + 1
    for u, n in shared.items():
        add(u, 3.0 * min(n, 4), "shared_communities", n)

    # 4) взаимодействия с публичными постами (kumreddit interactions)
    inter = (kr.get("interactions") or {}).get(my_key) or {}
    if isinstance(inter, dict):
        for other, val in inter.items():
            if isinstance(other, str) and other.startswith("p:"):
                try:
                    add(other[2:], min(5.0, float(val or 1)), "interactions")
                except (TypeError, ValueError):
                    add(other[2:], 1.0, "interactions")

    # 5) явные интересы + фоллбэк по активности
    my_tags = set(econ.get("social_interests") or [])
    now = _now()
    for uid_s, e in (g.get("economy") or {}).items():
        if not isinstance(e, dict) or not str(uid_s).isdigit() or uid_s == me:
            continue
        common = my_tags & set(e.get("social_interests") or [])
        if common:
            add(uid_s, 3.0 * len(common), "interests", sorted(common)[:5])
        last = float(e.get("last_active_ts") or 0)
        if last > now - 3 * 86400:
            scores[uid_s] = scores.get(uid_s, 0.0) + 0.3  # слабый фоллбэк, причин не создаёт

    out = []
    for u, _ in sorted(scores.items(), key=lambda x: -x[1]):
        if is_friend(B, viewer, u) or is_following(B, viewer, u) or is_blocked(B, viewer, u):
            continue
        if not reasons.get(u):
            continue
        card = public_user(B, u, viewer_id=viewer)
        if card.get("hidden"):
            continue
        card["reasons"] = reasons[u]
        out.append(card)
        if len(out) >= limit:
            break
    if len(out) < limit:  # фоллбэк: недавно активные
        seen = {c["id"] for c in out}
        extra = [u for u, sc in sorted(scores.items(), key=lambda x: -x[1]) if sc and int(u) not in seen
                 and not is_friend(B, viewer, u) and not is_following(B, viewer, u)]
        for card in _cards(B, viewer, extra, limit - len(out)):
            card["reasons"] = {"active": True}
            out.append(card)
    return out


def common_with(B, viewer: int, other: int, limit: int = 30) -> dict:
    """Общие друзья и общие (публичные или свои) сообщества с пользователем."""
    from kumar_graph import common_friends
    cr = root(B)
    mine = set((cr.get("user_index") or {}).get(_uid(viewer), []))
    theirs = set((cr.get("user_index") or {}).get(_uid(other), []))
    shared = []
    for cid in mine & theirs:
        item = (cr.get("items") or {}).get(cid)
        if item and not item.get("deleted"):
            shared.append(_pack(B, cr, cid, viewer))
    return {
        "friends": common_friends(B, viewer, other, viewer_id=viewer, limit=limit),
        "communities": shared[: max(1, min(50, limit))],
        "ok": True,
    }


def discover(B, viewer: int, body: dict | None = None) -> dict:
    """Поиск, популярные / новые / активные, рекомендации, общие друзья и сообщества."""
    body = body or {}
    section = str(body.get("section") or "home")
    q = clean_text(body.get("q") or body.get("query"), 64)
    limit = safe_int(body.get("limit"), 12, 1, 30)
    economy = B.get_global_data().get("economy") or {}

    def uids():
        return [u for u, e in economy.items() if isinstance(e, dict) and str(u).isdigit()]

    if section == "search" or q:
        users = _search_users(B, viewer, q, limit)
        comm = list_communities(B, viewer, section="discover", query=q, limit=limit)
        return {"users": users, "communities": comm.get("communities") or [], "ok": True}

    if section == "popular":
        ranked = sorted(uids(), reverse=True, key=lambda u: int(economy[u].get("followers_count") or 0) * 10
                        + int(economy[u].get("social_xp") or 0) + int(economy[u].get("authority") or 0) // 100)
        return {"users": _cards(B, viewer, ranked, limit), "ok": True}

    if section == "active":
        now = _now()
        ranked = sorted((u for u in uids() if float(economy[u].get("last_active_ts") or 0) > now - 3 * 86400),
                        reverse=True, key=lambda u: float(economy[u].get("last_active_ts") or 0))
        return {"users": _cards(B, viewer, ranked, limit), "ok": True}

    if section == "new":
        ranked = sorted(uids(), reverse=True, key=lambda u: float(economy[u].get("created_ts") or 0))
        return {"users": _cards(B, viewer, ranked, limit), "ok": True}

    if section == "recommended":
        return {"recommended_users": recommend_users(B, viewer, limit=limit), "ok": True}

    if section == "common":
        other = safe_int(body.get("target") or body.get("other"), 0, 1, 10**15)
        if not other:
            raise RuleError("Не указан пользователь.")
        return common_with(B, viewer, other, limit)

    if section == "communities":
        return list_communities(B, viewer, section="discover", query=q, limit=limit)

    # home: рекомендации (если не отключены) + популярные сообщества
    econ = B.get_user_economy(viewer)
    ensure_social_profile(econ, viewer)
    enabled = (econ.get("privacy") or {}).get("personalized_recs", True) is not False
    popular_c = list_communities(B, viewer, section="discover", limit=8)
    return {
        "recommended_users": recommend_users(B, viewer, limit=limit) if enabled else [],
        "personalized": enabled,
        "communities": popular_c.get("communities") or [],
        "ok": True,
    }


def _search_users(B, viewer: int, q: str, limit: int) -> list[dict]:
    from kumar_graph import is_blocked
    if not q:
        return []
    found = search_players(B, q, limit=limit * 2, viewer_id=viewer)
    return [u for u in found if int(u["id"]) != int(viewer) and not is_blocked(B, viewer, u["id"])][:limit]


def _target(body: dict) -> int:
    try:
        return int(body.get("target"))
    except (TypeError, ValueError):
        raise RuleError("Некорректный target.")


class KumarCommunities:
    def __init__(self, B):
        self.B = B

    def view(self, uid: int, body: dict | None = None) -> dict:
        body = body or {}
        section = str(body.get("section") or "mine")
        cid = str(body.get("id") or body.get("slug") or "")

        if section == "get" or (cid and section in ("mine", "discover", "")):
            if cid:
                data = get_community(self.B, uid, cid)
                if body.get("with_members"):
                    data["members"] = list_members(self.B, data["community"]["id"], uid, limit=safe_int(body.get("limit"), 50, 1, 200))
                return data

        if section == "posts":
            return list_community_posts(self.B, uid, cid, cursor=body.get("cursor"),
                                        limit=safe_int(body.get("limit"), 15, 1, 30))

        if section == "members":
            return {"members": list_members(self.B, cid, uid, limit=safe_int(body.get("limit"), 50, 1, 200)), "ok": True}

        if section == "requests":
            c = root(self.B)
            _require_role(c, cid, uid, "moderator")
            reqs = (c.get("requests") or {}).get(cid) or {}
            out = []
            for u_s, ts in reqs.items():
                out.append({"user": public_user(self.B, int(u_s), viewer_id=uid), "ts": ts})
            return {"requests": out, "ok": True}

        return list_communities(
            self.B, uid,
            section=section if section in ("mine", "discover", "invites") else "mine",
            query=str(body.get("q") or ""),
            limit=safe_int(body.get("limit"), 30, 1, 50),
        )

    def act(self, uid: int, body: dict) -> dict:
        action = str(body.get("action") or "").strip().lower()
        cid = str(body.get("id") or body.get("community_id") or "")

        if action == "create":
            return {"community": create_community(self.B, uid, body), "ok": True}
        if action == "update":
            return {"community": update_community(self.B, uid, cid, body), "ok": True}
        if action == "join":
            result = join_community(self.B, uid, cid)
            if isinstance(result, dict) and result.get("status") == "requested":
                return result
            return {"community": result, "ok": True}
        if action == "leave":
            return leave_community(self.B, uid, cid)
        if action == "invite":
            return invite_member(self.B, uid, cid, _target(body))
        if action == "accept_request":
            return handle_join_request(self.B, uid, cid, _target(body), True)
        if action == "reject_request":
            return handle_join_request(self.B, uid, cid, _target(body), False)
        if action == "set_role":
            return set_role(self.B, uid, cid, _target(body), str(body.get("role") or "member"))
        if action == "kick":
            return kick_member(self.B, uid, cid, _target(body), ban=bool(body.get("ban", True)))
        if action == "unban":
            return unban_member(self.B, uid, cid, _target(body))
        if action == "post":
            return create_community_post(self.B, uid, cid, body)
        if action == "pin_announcement":
            return pin_announcement(self.B, uid, cid, str(body.get("post_id") or ""), bool(body.get("enabled", True)))
        if action == "remove_post":
            return remove_community_post(self.B, uid, cid, str(body.get("post_id") or ""))
        raise RuleError("Неизвестное действие сообщества.")


class KumarDiscover:
    def __init__(self, B):
        self.B = B

    def view(self, uid: int, body: dict | None = None) -> dict:
        return discover(self.B, uid, body or {})
