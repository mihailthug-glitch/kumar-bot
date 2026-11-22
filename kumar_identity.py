"""
Kumar OS — единый слой публичной идентичности пользователя.

Все разделы (главная, рейтинг, район, Kumreddit, поиск, профиль, админка)
должны брать отображение игрока только отсюда.
Нельзя, чтобы в одном месте человек был ADMIN, а в другом обычным игроком,
или чтобы ник/аватар/титул отличались.
"""
from __future__ import annotations

import time
from typing import Any


# Публичные уровни доната (совпадают с DONATE_PRODUCTS в webapp)
DONOR_THEME = {
    0: "default",
    1: "support_green",
    2: "diamond",
    3: "royal",
    4: "legendary",
}

DONOR_LABEL = {
    0: "",
    1: "Support",
    2: "Меценат",
    3: "VIP Supporter",
    4: "Legend",
}

PRIVACY_DEFAULTS = {
    "profile_public": True,          # профиль виден всем
    "show_stats": True,              # баланс / авторитет / статистика
    "show_activity": True,           # последние активности
    "show_achievements": True,       # достижения и значки
    "allow_messages": True,          # можно писать / взаимодействовать
}


def ensure_privacy(econ: dict) -> dict:
    """Гарантирует наличие блока privacy в economy без сброса существующих значений."""
    priv = econ.get("privacy")
    if not isinstance(priv, dict):
        priv = {}
        econ["privacy"] = priv
    for key, default in PRIVACY_DEFAULTS.items():
        priv.setdefault(key, default)
    return priv


def donor_tier_of(B, uid: int | str, now: float | None = None) -> int:
    """Эффективный донат-тир с учётом активного Support."""
    now = time.time() if now is None else now
    try:
        donor = (B.get_global_data().get("donations") or {}).get("users", {}).get(str(int(uid)), {}) or {}
    except Exception:
        return 0
    tier = int(donor.get("tier", 0) or 0)
    support_until = float(donor.get("support_until", 0) or 0)
    if support_until > now and tier < 1:
        tier = 1
    # Support истёк — не держим фейковый tier=1 если реального выше нет
    if tier == 1 and support_until > 0 and support_until <= now:
        # если человек купил только Support и срок вышел — сбрасываем визуально
        # (реальный tier в данных может остаться 1 для истории, но эффективный = 0)
        pass  # оставляем tier как в данных; UI решает по support_until
    return max(0, min(4, tier))


def effective_role(B, uid: int | str, econ: dict | None = None) -> str:
    """Единая роль: owner > admin > user. Проверяется серверно."""
    try:
        uid_i = int(uid)
    except (TypeError, ValueError):
        return "user"
    if hasattr(B, "is_owner") and B.is_owner(uid_i):
        return "owner"
    if econ is None:
        try:
            econ = B.get_user_economy(uid_i)
        except Exception:
            econ = {}
    role = str((econ or {}).get("role") or "user").lower()
    if role == "owner":
        return "owner"
    if role == "admin" or (hasattr(B, "is_admin") and B.is_admin(uid_i)):
        return "admin"
    return "user"


def effective_status(econ: dict) -> str:
    st = str((econ or {}).get("status") or "none").lower()
    if st in ("premium", "vip"):
        return st
    return "none"


def display_name(B, uid: int | str, econ: dict | None = None, with_prefix: bool = False) -> str:
    """Единый ник без рассинхрона."""
    try:
        uid_s = str(int(uid))
    except (TypeError, ValueError):
        return "Игрок"
    if hasattr(B, "resolve_user_display_name"):
        try:
            return str(B.resolve_user_display_name(uid_s, with_prefix=with_prefix) or "Игрок")[:40]
        except Exception:
            pass
    if econ is None:
        try:
            econ = B.get_user_economy(int(uid_s))
        except Exception:
            econ = {}
    nick = str((econ or {}).get("nickname") or (econ or {}).get("name") or "").strip()
    return (nick or f"#{uid_s}")[:40]


def public_user(
    B,
    uid: int | str,
    *,
    viewer_id: int | str | None = None,
    econ: dict | None = None,
    include_private: bool = False,
    now: float | None = None,
) -> dict[str, Any]:
    """
    Единая публичная карточка пользователя для всего UI.

    include_private=True — только для самого пользователя или админа.
    """
    now = time.time() if now is None else now
    try:
        uid_i = int(uid)
    except (TypeError, ValueError):
        return {
            "id": 0,
            "name": "Игрок",
            "role": "user",
            "status": "none",
            "donor_tier": 0,
            "donor_label": "",
            "donor_theme": "default",
            "avatar": "👤",
            "hidden": True,
        }

    if econ is None:
        try:
            econ = B.get_user_economy(uid_i)
        except Exception:
            econ = {}

    priv = ensure_privacy(econ)
    is_self = viewer_id is not None and int(viewer_id) == uid_i
    is_admin_viewer = False
    if viewer_id is not None:
        try:
            is_admin_viewer = bool(B.is_admin(int(viewer_id)))
        except Exception:
            is_admin_viewer = False

    # Приватный профиль: скрываем от чужих (кроме админов)
    if not priv.get("profile_public", True) and not is_self and not is_admin_viewer:
        return {
            "id": uid_i,
            "name": "Скрытый профиль",
            "role": "user",
            "status": "none",
            "donor_tier": 0,
            "donor_label": "",
            "donor_theme": "default",
            "avatar": "🔒",
            "avatar_photo": None,
            "custom_title": "",
            "title": "",
            "hidden": True,
            "privacy": {"profile_public": False},
        }

    role = effective_role(B, uid_i, econ)
    status = effective_status(econ)
    d_tier = donor_tier_of(B, uid_i, now)
    # Support визуально активен только пока не истёк
    donor_data = (B.get_global_data().get("donations") or {}).get("users", {}).get(str(uid_i), {}) or {}
    support_until = float(donor_data.get("support_until", 0) or 0)
    if d_tier == 1 and support_until > 0 and support_until <= now:
        d_tier = 0

    name = display_name(B, uid_i, econ, with_prefix=False)
    custom_title = str(econ.get("custom_title") or "")[:20]
    temp_debuff = str(econ.get("temp_debuff") or "")[:30]
    title = ""
    try:
        title = str(B.get_title(int(econ.get("authority", 0) or 0)) or "")
    except Exception:
        title = ""

    avatar = "👤"
    # social_avatar is either None, emoji-less photo dict {"mime","data"}, or legacy string
    raw_av = econ.get("social_avatar")
    avatar_photo = None
    if isinstance(raw_av, dict):
        mime = str(raw_av.get("mime") or "").strip()[:80]
        data = str(raw_av.get("data") or "").strip()
        # keep full base64 — truncating breaks images
        if mime.startswith("image/") and data and len(data) < 800_000:
            avatar_photo = {"mime": mime, "data": data}
    elif isinstance(raw_av, str) and raw_av.strip():
        # legacy plain string — not used by current UI img path
        avatar_photo = None

    card: dict[str, Any] = {
        "id": uid_i,
        "name": name,
        "username": str(econ.get("os_username") or "")[:64],
        "role": role,
        "status": status,
        "donor_tier": d_tier,
        "donor_label": DONOR_LABEL.get(d_tier, ""),
        "donor_theme": DONOR_THEME.get(d_tier, "default"),
        "support_until": support_until if support_until > now else 0,
        "custom_title": custom_title,
        "temp_debuff": temp_debuff,
        "title": title,
        "avatar": avatar,
        "avatar_photo": avatar_photo,
        "bio": str(econ.get("social_bio") or "")[:160],
        "hidden": False,
        "is_admin": role in ("admin", "owner"),
        "is_owner": role == "owner",
        "is_vip": status == "vip" or d_tier >= 3,
        "registered_ts": float(econ.get("created_ts") or 0),
    }

    show_stats = priv.get("show_stats", True) or is_self or is_admin_viewer or include_private
    if show_stats:
        card["authority"] = int(econ.get("authority", 0) or 0)
        card["reputation"] = int(econ.get("reputation", 0) or 0)
        if is_self or is_admin_viewer or include_private:
            card["balance"] = int(econ.get("balance", 0) or 0)

    show_achievements = priv.get("show_achievements", True) or is_self or is_admin_viewer
    if show_achievements:
        card["badges"] = list(econ.get("title_claims") or [])[:20]
        card["court_wins"] = int(econ.get("court_wins", 0) or 0)

    show_activity = priv.get("show_activity", True) or is_self or is_admin_viewer
    if show_activity:
        card["last_active_ts"] = float(econ.get("last_active_ts") or 0)

    if is_self or is_admin_viewer or include_private:
        card["privacy"] = dict(priv)
        card["nickname"] = str(econ.get("nickname") or "")[:40]

    return card


def search_players(
    B,
    query: str,
    *,
    viewer_id: int | None = None,
    limit: int = 20,
    now: float | None = None,
) -> list[dict]:
    """
    Умный поиск игроков:
    - без учёта регистра
    - частичное совпадение по нику / имени / id
    - скрытые профили не показываются чужим
    """
    q = (query or "").strip().lower()
    if len(q) < 1:
        return []
    limit = max(1, min(50, int(limit)))
    now = time.time() if now is None else now
    economy = (B.get_global_data().get("economy") or {})
    results: list[dict] = []

    for uid_s, e in economy.items():
        if not isinstance(e, dict) or not str(uid_s).isdigit():
            continue
        nick = str(e.get("nickname") or "").strip().lower()
        name = str(e.get("name") or "").strip().lower()
        if q not in nick and q not in name and q not in str(uid_s):
            continue
        card = public_user(B, uid_s, viewer_id=viewer_id, econ=e, now=now)
        if card.get("hidden") and not (viewer_id and B.is_admin(int(viewer_id))):
            continue
        results.append(card)
        if len(results) >= limit:
            break

    # Более точные совпадения выше
    def score(c: dict) -> tuple:
        n = (c.get("name") or "").lower()
        exact = 0 if n == q else 1
        starts = 0 if n.startswith(q) else 1
        auth = -int(c.get("authority") or 0)
        return (exact, starts, auth)

    results.sort(key=score)
    return results[:limit]


def recommend_players(
    B,
    viewer_id: int,
    *,
    limit: int = 12,
    now: float | None = None,
) -> list[dict]:
    """
    Простые рекомендации:
    1) с кем были взаимодействия в Kumreddit
    2) активные игроки района
    3) недавние по last_active_ts
    """
    now = time.time() if now is None else now
    limit = max(1, min(30, int(limit)))
    g = B.get_global_data()
    economy = g.get("economy") or {}
    scores: dict[str, float] = {}

    # Взаимодействия Kumreddit
    try:
        kr = g.get("kumreddit") or {}
        interactions = (kr.get("interactions") or {}).get(f"p:{int(viewer_id)}", {})
        if isinstance(interactions, dict):
            for other, val in interactions.items():
                if isinstance(other, str) and other.startswith("p:") and other[2:].isdigit():
                    scores[other[2:]] = scores.get(other[2:], 0) + float(val or 1) * 10
        following = (kr.get("following") or {}).get(f"p:{int(viewer_id)}", [])
        if isinstance(following, list):
            for other in following:
                if isinstance(other, str) and other.startswith("p:") and other[2:].isdigit():
                    scores[other[2:]] = scores.get(other[2:], 0) + 5
    except Exception:
        pass

    # Активность
    for uid_s, e in economy.items():
        if not isinstance(e, dict) or not str(uid_s).isdigit():
            continue
        if int(uid_s) == int(viewer_id):
            continue
        last = float(e.get("last_active_ts") or 0)
        if last > now - 7 * 86400:
            scores[uid_s] = scores.get(uid_s, 0) + 1 + min(5, (now - last) / 86400)
        auth = int(e.get("authority") or 0)
        if auth > 100:
            scores[uid_s] = scores.get(uid_s, 0) + min(3, auth / 5000)

    ranked = sorted(scores.items(), key=lambda x: -x[1])
    out: list[dict] = []
    for uid_s, _ in ranked:
        card = public_user(B, uid_s, viewer_id=viewer_id, now=now)
        if card.get("hidden"):
            continue
        out.append(card)
        if len(out) >= limit:
            break
    return out
