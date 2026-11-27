"""
Kumar Social Reputation — XP, levels, achievements, titles.

Отдельно от напасов / authority. Anti-abuse: cooldown per action type,
daily caps, no infinite XP from repeats.
"""
from __future__ import annotations

import time
from typing import Any

from kumar_identity import ensure_social_profile, public_user

# XP curve: level L requires sum of thresholds
# level 1 at 0, level 2 at 100, level 3 at 250, ...
def xp_to_level(xp: int) -> int:
    xp = max(0, int(xp))
    level = 1
    need = 100
    total = 0
    while total + need <= xp and level < 100:
        total += need
        level += 1
        need = int(100 * (1.35 ** (level - 1)))
    return level


def level_progress(xp: int) -> dict:
    xp = max(0, int(xp))
    level = 1
    need = 100
    total = 0
    while total + need <= xp and level < 100:
        total += need
        level += 1
        need = int(100 * (1.35 ** (level - 1)))
    into = xp - total
    return {
        "level": level,
        "xp": xp,
        "xp_into_level": into,
        "xp_need": need if level < 100 else 0,
        "pct": int(into * 100 / need) if need and level < 100 else 100,
    }


# Action -> base XP
XP_RULES = {
    "post_create": 15,
    "comment": 5,
    "react_received": 2,
    "react_given": 1,
    "follow_gained": 8,
    "friend_accept": 20,
    "message_first_daily": 5,
    "story_create": 10,
    "community_join": 5,
    "community_create": 40,
    "profile_complete": 30,
}

# Daily caps per action type
DAILY_CAPS = {
    "post_create": 5,
    "comment": 30,
    "react_received": 50,
    "react_given": 40,
    "follow_gained": 20,
    "friend_accept": 15,
    "message_first_daily": 1,
    "story_create": 5,
    "community_join": 10,
    "community_create": 3,
    "profile_complete": 1,
}

# Min seconds between same action grants (anti-spam)
COOLDOWNS = {
    "post_create": 120,
    "comment": 15,
    "react_given": 3,
    "react_received": 0,
    "follow_gained": 0,
    "friend_accept": 0,
    "story_create": 300,
    "community_join": 30,
    "community_create": 600,
    "message_first_daily": 0,
    "profile_complete": 0,
}

ACHIEVEMENTS = {
    "first_post": {
        "title": "Первый пост",
        "desc": "Опубликуй первую запись",
        "icon": "📝",
        "check": lambda s: int(s.get("posts_created") or 0) >= 1,
    },
    "social_10": {
        "title": "Свой круг",
        "desc": "10 подписчиков",
        "icon": "👥",
        "check": lambda s: int(s.get("followers_peak") or 0) >= 10,
    },
    "social_100": {
        "title": "Известный",
        "desc": "100 подписчиков",
        "icon": "🌟",
        "check": lambda s: int(s.get("followers_peak") or 0) >= 100,
    },
    "friends_5": {
        "title": "Бригада",
        "desc": "5 друзей",
        "icon": "🤝",
        "check": lambda s: int(s.get("friends_peak") or 0) >= 5,
    },
    "chatty": {
        "title": "На связи",
        "desc": "50 сообщений",
        "icon": "💬",
        "check": lambda s: int(s.get("messages_sent") or 0) >= 50,
    },
    "storyteller": {
        "title": "Storyteller",
        "desc": "10 историй",
        "icon": "📱",
        "check": lambda s: int(s.get("stories_created") or 0) >= 10,
    },
    "community_founder": {
        "title": "Основатель",
        "desc": "Создай сообщество",
        "icon": "🏘️",
        "check": lambda s: int(s.get("communities_created") or 0) >= 1,
    },
    "level_5": {
        "title": "Уровень 5",
        "desc": "Достигни 5 social level",
        "icon": "5️⃣",
        "check": lambda s: xp_to_level(int(s.get("xp") or 0)) >= 5,
    },
    "level_10": {
        "title": "Уровень 10",
        "desc": "Достигни 10 social level",
        "icon": "🔟",
        "check": lambda s: xp_to_level(int(s.get("xp") or 0)) >= 10,
    },
    "profile_pro": {
        "title": "Профиль 100%",
        "desc": "Заполни bio, avatar, username",
        "icon": "✅",
        "check": lambda s: bool(s.get("profile_complete")),
    },
}

TITLES_BY_LEVEL = [
    (1, "Новичок"),
    (3, "Свой"),
    (5, "Участник"),
    (8, "Активист"),
    (12, "Авторитет района"),
    (18, "Легенда района"),
    (25, "Столп Kumar"),
]


def _now() -> float:
    return time.time()


def _day_key(ts: float | None = None) -> str:
    t = time.gmtime(ts or _now())
    return f"{t.tm_year:04d}-{t.tm_mon:02d}-{t.tm_mday:02d}"


def social_stats(econ: dict) -> dict:
    ensure_social_profile(econ)
    st = econ.get("social_stats")
    if not isinstance(st, dict):
        st = {}
        econ["social_stats"] = st
    st.setdefault("xp", int(econ.get("social_xp") or 0))
    st.setdefault("xp_log", [])          # recent grants
    st.setdefault("daily", {})           # day -> {action: count}
    st.setdefault("last_grant", {})      # action -> ts
    st.setdefault("posts_created", 0)
    st.setdefault("messages_sent", 0)
    st.setdefault("stories_created", 0)
    st.setdefault("communities_created", 0)
    st.setdefault("followers_peak", int(econ.get("followers_count") or 0))
    st.setdefault("friends_peak", int(econ.get("friends_count") or 0))
    st.setdefault("profile_complete", False)
    return st


def grant_xp(B, uid: int, action: str, *, amount: int | None = None, meta: dict | None = None) -> dict:
    """
    Начислить social XP. Возвращает {granted, xp, level, new_achievements}.
    Не начисляет при cooldown / daily cap.
    """
    action = str(action or "").strip()
    if action not in XP_RULES and amount is None:
        return {"granted": 0, "reason": "unknown_action"}

    try:
        econ = B.get_user_economy(int(uid))
    except Exception:
        return {"granted": 0, "reason": "no_user"}

    st = social_stats(econ)
    now = _now()
    base = int(amount if amount is not None else XP_RULES.get(action, 0))
    if base <= 0:
        return {"granted": 0, "reason": "zero"}

    # cooldown
    cd = float(COOLDOWNS.get(action, 0) or 0)
    last = float((st.get("last_grant") or {}).get(action) or 0)
    if cd > 0 and now - last < cd:
        return {"granted": 0, "reason": "cooldown", "retry_in": int(cd - (now - last))}

    # daily cap
    day = _day_key(now)
    daily = st.setdefault("daily", {})
    # prune old days
    for k in list(daily.keys()):
        if k != day:
            daily.pop(k, None)
    day_map = daily.setdefault(day, {})
    used = int(day_map.get(action) or 0)
    cap = int(DAILY_CAPS.get(action, 50))
    if used >= cap:
        return {"granted": 0, "reason": "daily_cap"}

    day_map[action] = used + 1
    st.setdefault("last_grant", {})[action] = now

    st["xp"] = int(st.get("xp") or 0) + base
    econ["social_xp"] = st["xp"]
    econ["activity_level"] = xp_to_level(st["xp"])
    econ["social_rating"] = int(st["xp"] // 10)  # simple rating mirror

    log = st.setdefault("xp_log", [])
    log.append({"ts": now, "action": action, "xp": base, "meta": meta or {}})
    del log[:-50]

    # counter side-effects
    if action == "post_create":
        st["posts_created"] = int(st.get("posts_created") or 0) + 1
    elif action == "story_create":
        st["stories_created"] = int(st.get("stories_created") or 0) + 1
    elif action == "community_create":
        st["communities_created"] = int(st.get("communities_created") or 0) + 1
    elif action == "message_first_daily":
        st["messages_sent"] = int(st.get("messages_sent") or 0) + 1

    # peaks
    st["followers_peak"] = max(int(st.get("followers_peak") or 0), int(econ.get("followers_count") or 0))
    st["friends_peak"] = max(int(st.get("friends_peak") or 0), int(econ.get("friends_count") or 0))

    new_achs = check_achievements(B, uid, econ)
    prog = level_progress(st["xp"])
    title = current_title(prog["level"])

    # notify on level-up (detect by log - simple: if crossed threshold)
    return {
        "granted": base,
        "xp": st["xp"],
        "level": prog["level"],
        "progress": prog,
        "title": title,
        "new_achievements": new_achs,
        "ok": True,
    }


def check_achievements(B, uid: int, econ: dict | None = None) -> list[dict]:
    if econ is None:
        econ = B.get_user_economy(int(uid))
    st = social_stats(econ)
    owned = set(econ.get("social_achievements") or [])
    unlocked = []
    for key, spec in ACHIEVEMENTS.items():
        if key in owned:
            continue
        try:
            ok = bool(spec["check"](st))
        except Exception:
            ok = False
        if ok:
            owned.add(key)
            unlocked.append({
                "id": key,
                "title": spec["title"],
                "desc": spec["desc"],
                "icon": spec["icon"],
                "ts": _now(),
            })
            try:
                from kumar_notify import push
                push(B, uid, kind="achievement", title=f"{spec['icon']} {spec['title']}", text=spec["desc"], ref=key)
            except Exception:
                pass
    econ["social_achievements"] = list(owned)
    # titles history
    titles = list(econ.get("social_titles") or [])
    cur = current_title(xp_to_level(int(st.get("xp") or 0)))
    if cur and cur not in titles:
        titles.append(cur)
        econ["social_titles"] = titles[-30:]
    return unlocked


def current_title(level: int) -> str:
    title = TITLES_BY_LEVEL[0][1]
    for lvl, name in TITLES_BY_LEVEL:
        if level >= lvl:
            title = name
    return title


def mark_profile_complete(B, uid: int) -> dict | None:
    """Call after profile update if bio+username+avatar present."""
    try:
        econ = B.get_user_economy(int(uid))
    except Exception:
        return None
    st = social_stats(econ)
    if st.get("profile_complete"):
        return None
    bio = str(econ.get("social_bio") or "").strip()
    uname = str(econ.get("os_username") or "").strip()
    av = econ.get("social_avatar")
    if bio and uname and av:
        st["profile_complete"] = True
        return grant_xp(B, uid, "profile_complete")
    return None


def snapshot(B, uid: int) -> dict:
    econ = B.get_user_economy(int(uid))
    st = social_stats(econ)
    prog = level_progress(int(st.get("xp") or 0))
    owned = set(econ.get("social_achievements") or [])
    ach_list = []
    for key, spec in ACHIEVEMENTS.items():
        ach_list.append({
            "id": key,
            "title": spec["title"],
            "desc": spec["desc"],
            "icon": spec["icon"],
            "unlocked": key in owned,
        })
    return {
        "xp": prog["xp"],
        "level": prog["level"],
        "progress": prog,
        "title": current_title(prog["level"]),
        "rating": int(econ.get("social_rating") or 0),
        "achievements": ach_list,
        "titles": list(econ.get("social_titles") or []),
        "stats": {
            "posts_created": int(st.get("posts_created") or 0),
            "messages_sent": int(st.get("messages_sent") or 0),
            "stories_created": int(st.get("stories_created") or 0),
            "communities_created": int(st.get("communities_created") or 0),
            "followers_peak": int(st.get("followers_peak") or 0),
            "friends_peak": int(st.get("friends_peak") or 0),
        },
        "ok": True,
    }


def leaderboard(B, *, limit: int = 20, viewer_id: int | None = None) -> list[dict]:
    economy = B.get_global_data().get("economy") or {}
    ranked = []
    for uid_s, e in economy.items():
        if not str(uid_s).isdigit() or not isinstance(e, dict):
            continue
        xp = int(e.get("social_xp") or 0)
        if xp <= 0:
            continue
        ranked.append((xp, uid_s))
    ranked.sort(reverse=True)
    out = []
    for xp, uid_s in ranked[: max(1, min(50, limit))]:
        card = public_user(B, uid_s, viewer_id=viewer_id)
        if card.get("hidden"):
            continue
        prog = level_progress(xp)
        out.append({
            "user": card,
            "xp": xp,
            "level": prog["level"],
            "title": current_title(prog["level"]),
        })
    return out


class KumarReputation:
    def __init__(self, B):
        self.B = B

    def view(self, uid: int, body: dict | None = None) -> dict:
        from kumar_gameplay import RuleError
        from kumar_social_util import safe_int
        body = body or {}
        section = str(body.get("section") or "me")
        if section == "leaderboard":
            return {"leaderboard": leaderboard(self.B, limit=safe_int(body.get("limit"), 20, 1, 50), viewer_id=uid), "ok": True}
        target = safe_int(body.get("target"), uid, 1, 10**15)
        if target != int(uid):
            from kumar_graph import can_view_profile
            if not can_view_profile(self.B, uid, target):
                raise RuleError("Профиль приватный.")
        return snapshot(self.B, target)

    def act(self, uid: int, body: dict) -> dict:
        from kumar_gameplay import RuleError
        # XP начисляет только сервер за реальные действия; клиент может лишь пересчитать достижения
        action = str(body.get("action") or "").lower()
        if action == "refresh":
            check_achievements(self.B, uid)
            return snapshot(self.B, uid)
        if action == "grant":
            from kumar_os_roles import has_permission
            econ = self.B.get_user_economy(uid)
            if not has_permission(uid, econ, "users_manage", self.B):
                raise RuleError("Нет прав.")
            target = int(body.get("target") or uid)
            amount = max(1, min(1000, int(body.get("amount") or 10)))
            res = grant_xp(self.B, target, "admin_grant", amount=amount, meta={"by": int(uid)})
            try:
                from kumar_os_audit import audit
                audit(self.B, actor_id=int(uid), actor_role="admin", action="social_xp_grant",
                      target_id=target, new={"amount": amount}, reason=str(body.get("reason") or "")[:200])
            except Exception:
                pass
            return res
        raise RuleError("Неизвестное действие reputation.")
