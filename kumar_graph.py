"""
Kumar Social Graph — follows bridge, friend requests, friendships, blocks.

Primary store: _global["social"]
Follows stay in kumreddit.following for feed compatibility; this module
keeps counters and friendship/block state consistent.
"""
from __future__ import annotations

import time
import uuid
from typing import Any

from kumar_gameplay import RuleError
from kumar_identity import ensure_social_profile, public_user


def _now() -> float:
    return time.time()


def social_root(B) -> dict:
    g = B.get_global_data()
    s = g.setdefault("social", {})
    s.setdefault("friend_requests", {})   # id -> {id, from, to, ts, status}
    s.setdefault("friendships", {})       # uid_str -> [uid_str, ...]
    s.setdefault("blocks", {})            # uid_str -> [uid_str, ...]
    s.setdefault("request_index", {})     # "from:to" -> request_id (pending only)
    return s


def _uid(v) -> str:
    return str(int(v))


def _player_key(uid) -> str:
    return f"p:{int(uid)}"


def is_blocked(B, a, b) -> bool:
    """True if a blocked b OR b blocked a."""
    s = social_root(B)
    a_s, b_s = _uid(a), _uid(b)
    blocks = s.get("blocks") or {}
    return b_s in (blocks.get(a_s) or []) or a_s in (blocks.get(b_s) or [])


def is_friend(B, a, b) -> bool:
    s = social_root(B)
    a_s, b_s = _uid(a), _uid(b)
    return b_s in (s.get("friendships") or {}).get(a_s, [])


def is_following(B, viewer, target) -> bool:
    try:
        if int(viewer) < 0 or int(target) < 0:
            s = social_root(B)
            fol = s.get("standalone_following") or {}
            return _uid(target) in (fol.get(_uid(viewer)) or [])
        fol = (B.get_global_data().get("kumreddit") or {}).get("following") or {}
        lst = fol.get(_player_key(viewer), [])
        return _player_key(target) in lst if isinstance(lst, list) else False
    except Exception:
        return False


def _sync_follow_counters(B, uid: int) -> None:
    """Refresh followers/following counts on economy from kumreddit."""
    try:
        econ = B.get_user_economy(int(uid))
        ensure_social_profile(econ, uid)
        kr = (B.get_global_data().get("kumreddit") or {})
        fol_map = kr.get("following") or {}
        key = _player_key(uid)
        own = fol_map.get(key)
        econ["following_count"] = len(own) if isinstance(own, list) else 0
        cnt = 0
        for _k, v in fol_map.items():
            if isinstance(v, list) and key in v:
                cnt += 1
        econ["followers_count"] = cnt
    except Exception:
        pass


def _sync_friend_counter(B, uid: int) -> None:
    try:
        econ = B.get_user_economy(int(uid))
        ensure_social_profile(econ, uid)
        friends = (social_root(B).get("friendships") or {}).get(_uid(uid), [])
        econ["friends_count"] = len(friends) if isinstance(friends, list) else 0
    except Exception:
        pass


def follow(B, viewer: int, target: int, enabled: bool = True, *, force: bool = False) -> dict:
    if int(viewer) == int(target):
        raise RuleError("На себя подписываться не нужно.")
    if not force and is_blocked(B, viewer, target):
        raise RuleError("Действие недоступно: пользователь в блоке.")
    was_following = is_following(B, viewer, target)
    if int(viewer) < 0 or int(target) < 0:
        from kumar_social_util import rate_limit
        if enabled and not force and not was_following:
            rate_limit(B, viewer, "follow", 30, 60)
            try:
                priv = (B.get_user_economy(int(target)).get("privacy") or {})
                if priv.get("profile_public") is False and not is_friend(B, viewer, target):
                    raise RuleError("Профиль приватный — отправь заявку в друзья.")
            except RuleError:
                raise
            except Exception:
                pass
        fol = social_root(B).setdefault("standalone_following", {})
        own = fol.setdefault(_uid(viewer), [])
        if enabled and _uid(target) not in own:
            own.append(_uid(target))
        elif not enabled and _uid(target) in own:
            own.remove(_uid(target))
        try:
            econ = B.get_user_economy(int(viewer))
            econ["following_count"] = len(own)
            target_econ = B.get_user_economy(int(target))
            target_econ["followers_count"] = sum(
                1 for values in fol.values() if _uid(target) in values
            )
        except Exception:
            pass
        return {"target": int(target), "following": is_following(B, viewer, target), "ok": True}
    if enabled and not force and not was_following:
        from kumar_social_util import rate_limit
        rate_limit(B, viewer, "follow", 30, 60)
        # Приватный профиль: подписка только через дружбу
        try:
            tpriv = ensure_social_profile(B.get_user_economy(int(target)), target).get("privacy") or {}
            if tpriv.get("profile_public") is False and not is_friend(B, viewer, target):
                raise RuleError("Профиль приватный — отправь заявку в друзья.")
        except RuleError:
            raise
        except Exception:
            pass
    # Ensure economy records exist (Kumreddit.account requires them)
    try:
        B.get_user_economy(int(viewer))
        B.get_user_economy(int(target))
    except Exception:
        pass
    # Reuse Kumreddit follow storage
    from kumar_social import Kumreddit
    kr = Kumreddit(B)
    kr.seed()
    result_target = kr.act(viewer, "follow", {
        "target": _player_key(target),
        "enabled": bool(enabled),
    })
    _sync_follow_counters(B, viewer)
    _sync_follow_counters(B, target)
    if enabled and not was_following and is_following(B, viewer, target):
        # XP — один раз на пару (follow/unfollow-цикл не фармит опыт)
        if _once_per_pair(B, "follow_xp", viewer, target):
            try:
                from kumar_reputation import grant_xp
                grant_xp(B, target, "follow_gained")
            except Exception:
                pass
    return {
        "target": int(target),
        "following": is_following(B, viewer, target),
        "ok": True,
    }


def send_friend_request(B, viewer: int, target: int) -> dict:
    if int(viewer) == int(target):
        raise RuleError("Нельзя отправить заявку себе.")
    if is_blocked(B, viewer, target):
        raise RuleError("Действие недоступно: пользователь в блоке.")
    if is_friend(B, viewer, target):
        raise RuleError("Вы уже друзья.")

    # Privacy
    try:
        te = B.get_user_economy(int(target))
        priv = te.get("privacy") or {}
        if priv.get("allow_friend_requests") is False:
            raise RuleError("Пользователь не принимает заявки в друзья.")
    except RuleError:
        raise
    except Exception:
        pass

    from kumar_social_util import rate_limit
    rate_limit(B, viewer, "friend_request", 20, 3600)
    s = social_root(B)
    a, b = _uid(viewer), _uid(target)
    idx_key = f"{a}:{b}"
    rev_key = f"{b}:{a}"

    # После отклонения — пауза, чтобы нельзя было заваливать заявками
    now = _now()
    for r in (s.get("friend_requests") or {}).values():
        if (int(r.get("from", 0)) == int(viewer) and int(r.get("to", 0)) == int(target)
                and r.get("status") == "rejected" and now - float(r.get("resolved_ts") or 0) < REQUEST_COOLDOWN):
            raise RuleError("Заявка недавно отклонена. Попробуй позже.")

    # Already pending from me
    if idx_key in (s.get("request_index") or {}):
        raise RuleError("Заявка уже отправлена.")

    # Incoming pending from them → auto-accept (mutual intent)
    if rev_key in (s.get("request_index") or {}):
        rid = s["request_index"][rev_key]
        return accept_friend_request(B, viewer, rid)

    rid = uuid.uuid4().hex[:12]
    s["friend_requests"][rid] = {
        "id": rid,
        "from": int(viewer),
        "to": int(target),
        "ts": _now(),
        "status": "pending",
    }
    s["request_index"][idx_key] = rid
    _prune_requests(s)

    # Notification hook
    try:
        from kumar_notify import push
        from kumar_identity import display_name
        name = display_name(B, viewer)
        push(B, int(target), kind="friend_request", title="Заявка в друзья", text=f"{name} хочет добавить вас в друзья", ref=rid, meta={"actor": int(viewer)})
    except Exception:
        pass

    return {"request_id": rid, "status": "pending", "ok": True}


def _once_per_pair(B, bucket: str, a, b) -> bool:
    """True только при первом вызове для упорядоченной пары (a→b)."""
    seen = social_root(B).setdefault("pair_once", {}).setdefault(bucket, {})
    key = f"{int(a)}:{int(b)}"
    if key in seen:
        return False
    seen[key] = _now()
    return True


REQUEST_COOLDOWN = 24 * 3600


def _prune_requests(s: dict, keep_days: int = 30, max_items: int = 5000) -> None:
    reqs = s.get("friend_requests") or {}
    if len(reqs) <= max_items:
        return
    cutoff = _now() - keep_days * 86400
    for rid, r in list(reqs.items()):
        if r.get("status") != "pending" and float(r.get("resolved_ts") or r.get("ts") or 0) < cutoff:
            reqs.pop(rid, None)


def _get_pending(s: dict, request_id: str) -> dict:
    req = (s.get("friend_requests") or {}).get(str(request_id))
    if not req or req.get("status") != "pending":
        raise RuleError("Заявка не найдена или уже обработана.")
    return req


def accept_friend_request(B, viewer: int, request_id: str) -> dict:
    s = social_root(B)
    req = _get_pending(s, request_id)
    if int(req["to"]) != int(viewer):
        raise RuleError("Это не твоя заявка.")
    if is_blocked(B, req["from"], req["to"]):
        raise RuleError("Действие недоступно: блок.")

    a, b = _uid(req["from"]), _uid(req["to"])
    friends = s.setdefault("friendships", {})
    la = friends.setdefault(a, [])
    lb = friends.setdefault(b, [])
    if b not in la:
        la.append(b)
    if a not in lb:
        lb.append(a)

    req["status"] = "accepted"
    req["resolved_ts"] = _now()
    # clear index both ways
    s.get("request_index", {}).pop(f"{a}:{b}", None)
    s.get("request_index", {}).pop(f"{b}:{a}", None)

    _sync_friend_counter(B, int(req["from"]))
    _sync_friend_counter(B, int(req["to"]))
    lo, hi = sorted((int(req["from"]), int(req["to"])))
    if _once_per_pair(B, "friend_xp", lo, hi):
        try:
            from kumar_reputation import grant_xp
            grant_xp(B, int(req["from"]), "friend_accept")
            grant_xp(B, int(req["to"]), "friend_accept")
        except Exception:
            pass

    try:
        from kumar_notify import push
        from kumar_identity import display_name
        name = display_name(B, viewer)
        push(B, int(req["from"]), kind="friend_accept", title="Заявка принята", text=f"{name} принял(а) вашу заявку в друзья", ref=request_id, meta={"actor": int(viewer)})
    except Exception:
        pass

    return {"status": "accepted", "friend_id": int(req["from"]), "ok": True}


def reject_friend_request(B, viewer: int, request_id: str) -> dict:
    s = social_root(B)
    req = _get_pending(s, request_id)
    if int(req["to"]) != int(viewer) and int(req["from"]) != int(viewer):
        raise RuleError("Это не твоя заявка.")
    a, b = _uid(req["from"]), _uid(req["to"])
    req["status"] = "rejected" if int(req["to"]) == int(viewer) else "cancelled"
    req["resolved_ts"] = _now()
    s.get("request_index", {}).pop(f"{a}:{b}", None)
    return {"status": req["status"], "ok": True}


def remove_friend(B, viewer: int, target: int) -> dict:
    s = social_root(B)
    a, b = _uid(viewer), _uid(target)
    friends = s.setdefault("friendships", {})
    la = friends.setdefault(a, [])
    lb = friends.setdefault(b, [])
    if b in la:
        la.remove(b)
    if a in lb:
        lb.remove(a)
    _sync_friend_counter(B, viewer)
    _sync_friend_counter(B, target)
    return {"friend_id": int(target), "friends": False, "ok": True}


def block_user(B, viewer: int, target: int, enabled: bool = True) -> dict:
    if int(viewer) == int(target):
        raise RuleError("Нельзя заблокировать себя.")
    s = social_root(B)
    a, b = _uid(viewer), _uid(target)
    blocks = s.setdefault("blocks", {})
    lst = blocks.setdefault(a, [])
    if enabled:
        if b not in lst:
            lst.append(b)
        # Remove friendship both ways
        remove_friend(B, viewer, target)
        # Unfollow both directions if following
        try:
            if is_following(B, viewer, target):
                follow(B, viewer, target, enabled=False, force=True)
            if is_following(B, target, viewer):
                follow(B, target, viewer, enabled=False, force=True)
        except Exception:
            pass
        # Cancel pending requests
        idx = s.get("request_index") or {}
        for key in (f"{a}:{b}", f"{b}:{a}"):
            rid = idx.pop(key, None)
            if rid and rid in s.get("friend_requests", {}):
                s["friend_requests"][rid]["status"] = "cancelled"
                s["friend_requests"][rid]["resolved_ts"] = _now()
    else:
        if b in lst:
            lst.remove(b)
    return {"target": int(target), "blocked": enabled, "ok": True}


def list_friends(B, uid: int, *, viewer_id: int | None = None, limit: int = 50) -> list[dict]:
    s = social_root(B)
    ids = (s.get("friendships") or {}).get(_uid(uid), [])[: max(1, min(100, limit))]
    out = []
    for fid in ids:
        card = public_user(B, fid, viewer_id=viewer_id or uid)
        if not card.get("hidden"):
            out.append(card)
    return out


def list_requests(B, uid: int, direction: str = "incoming") -> list[dict]:
    s = social_root(B)
    out = []
    for req in (s.get("friend_requests") or {}).values():
        if req.get("status") != "pending":
            continue
        if direction == "incoming" and int(req.get("to", 0)) == int(uid):
            card = public_user(B, req["from"], viewer_id=uid)
            out.append({"request_id": req["id"], "ts": req.get("ts"), "user": card})
        elif direction == "outgoing" and int(req.get("from", 0)) == int(uid):
            card = public_user(B, req["to"], viewer_id=uid)
            out.append({"request_id": req["id"], "ts": req.get("ts"), "user": card})
    out.sort(key=lambda x: -float(x.get("ts") or 0))
    return out


def list_followers(B, uid: int, *, viewer_id: int | None = None, limit: int = 50) -> list[dict]:
    kr = (B.get_global_data().get("kumreddit") or {}).get("following") or {}
    key = _player_key(uid)
    ids = []
    for k, v in kr.items():
        if isinstance(v, list) and key in v and isinstance(k, str) and k.startswith("p:"):
            ids.append(k[2:])
    out = []
    for fid in ids[: max(1, min(100, limit))]:
        if is_blocked(B, viewer_id or uid, fid):
            continue
        card = public_user(B, fid, viewer_id=viewer_id or uid)
        if not card.get("hidden"):
            out.append(card)
    return out


def list_following(B, uid: int, *, viewer_id: int | None = None, limit: int = 50) -> list[dict]:
    kr = (B.get_global_data().get("kumreddit") or {}).get("following") or {}
    lst = kr.get(_player_key(uid), [])
    out = []
    if not isinstance(lst, list):
        return out
    for key in lst[: max(1, min(100, limit))]:
        if not (isinstance(key, str) and key.startswith("p:")):
            continue
        fid = key[2:]
        if is_blocked(B, viewer_id or uid, fid):
            continue
        card = public_user(B, fid, viewer_id=viewer_id or uid)
        if not card.get("hidden"):
            out.append(card)
    return out


def common_friends(B, a: int, b: int, *, viewer_id: int | None = None, limit: int = 30) -> list[dict]:
    s = social_root(B)
    fa = set((s.get("friendships") or {}).get(_uid(a), []))
    fb = set((s.get("friendships") or {}).get(_uid(b), []))
    common = list(fa & fb)[: max(1, min(50, limit))]
    out = []
    for fid in common:
        card = public_user(B, fid, viewer_id=viewer_id or a)
        if not card.get("hidden"):
            out.append(card)
    return out


def can_view_profile(B, viewer: int, target: int) -> bool:
    """Приватный профиль (и его социальные списки) виден себе, друзьям, админам. Блок скрывает профиль."""
    if int(viewer) == int(target):
        return True
    if is_blocked(B, viewer, target):
        return False
    try:
        if B.is_admin(int(viewer)):
            return True
        priv = B.get_user_economy(int(target)).get("privacy") or {}
    except Exception:
        return True
    return priv.get("profile_public", True) is not False or is_friend(B, viewer, target)


def relation_summary(B, viewer: int, target: int) -> dict:
    """Отношение viewer → target для UI профиля."""
    if int(viewer) == int(target):
        return {"self": True}
    s = social_root(B)
    index = s.get("request_index") or {}
    pending_out_id = str(index.get(f"{_uid(viewer)}:{_uid(target)}") or "")
    pending_in_id = str(index.get(f"{_uid(target)}:{_uid(viewer)}") or "")
    return {
        "self": False,
        "following": is_following(B, viewer, target),
        "followed_by": is_following(B, target, viewer),
        "friends": is_friend(B, viewer, target),
        "blocked": is_blocked(B, viewer, target),
        "blocked_by_me": _uid(target) in (s.get("blocks") or {}).get(_uid(viewer), []),
        "pending_out": bool(pending_out_id),
        "pending_in": bool(pending_in_id),
        "request_id": pending_in_id,
    }


class SocialGraph:
    """Thin facade used by webapp."""

    def __init__(self, B):
        self.B = B

    def view(self, uid: int, body: dict | None = None) -> dict:
        body = body or {}
        section = str(body.get("section") or "overview")
        from kumar_social_util import safe_int
        try:
            target = int(body.get("target", uid))
        except (TypeError, ValueError):
            raise RuleError("Пользователь не найден.")
        if target == 0 or abs(target) > 10**15:
            raise RuleError("Пользователь не найден.")
        limit = safe_int(body.get("limit"), 50, 1, 100)
        if section in ("friends", "followers", "following", "overview", "common") and not can_view_profile(self.B, uid, target):
            raise RuleError("Профиль приватный.")

        if section == "friends":
            return {"friends": list_friends(self.B, target, viewer_id=uid, limit=limit)}
        if section == "requests":
            return {
                "incoming": list_requests(self.B, uid, "incoming"),
                "outgoing": list_requests(self.B, uid, "outgoing"),
            }
        if section == "followers":
            return {"followers": list_followers(self.B, target, viewer_id=uid, limit=limit)}
        if section == "following":
            return {"following": list_following(self.B, target, viewer_id=uid, limit=limit)}
        if section == "common":
            other = safe_int(body.get("other"), target, 1, 10**15)
            return {"common_friends": common_friends(self.B, uid, other, viewer_id=uid, limit=limit)}
        if section == "relation":
            return {"relation": relation_summary(self.B, uid, target)}
        if section == "blocks":
            s = social_root(self.B)
            ids = (s.get("blocks") or {}).get(_uid(uid), [])
            users = [public_user(self.B, x, viewer_id=uid) for x in ids[:limit]]
            return {"blocks": users}

        # overview
        return {
            "friends": list_friends(self.B, target, viewer_id=uid, limit=min(20, limit)),
            "incoming_requests": list_requests(self.B, uid, "incoming")[:10],
            "relation": relation_summary(self.B, uid, target) if int(target) != int(uid) else {"self": True},
            "counts": {
                "friends": len((social_root(self.B).get("friendships") or {}).get(_uid(target), [])),
                "followers": (self.B.get_user_economy(target).get("followers_count") or 0),
                "following": (self.B.get_user_economy(target).get("following_count") or 0),
            },
        }

    def act(self, uid: int, body: dict) -> dict:
        action = str(body.get("action") or "").strip().lower()
        target = body.get("target")
        if target is not None:
            try:
                target = int(target)
            except (TypeError, ValueError):
                raise RuleError("Некорректный target.")

        if action in ("follow", "unfollow", "friend_request", "friend_remove", "block", "unblock") and target is None:
            raise RuleError("Не указан target.")
        if action == "follow":
            return follow(self.B, uid, target, enabled=bool(body.get("enabled", True)))
        if action == "unfollow":
            return follow(self.B, uid, target, enabled=False)
        if action == "friend_request":
            return send_friend_request(self.B, uid, target)
        if action == "friend_accept":
            return accept_friend_request(self.B, uid, str(body.get("request_id") or ""))
        if action == "friend_reject":
            return reject_friend_request(self.B, uid, str(body.get("request_id") or ""))
        if action == "friend_remove":
            return remove_friend(self.B, uid, target)
        if action == "block":
            return block_user(self.B, uid, target, enabled=True)
        if action == "unblock":
            return block_user(self.B, uid, target, enabled=False)
        raise RuleError("Неизвестное действие social graph.")
