"""
Kumar OS — единый слой публичной идентичности пользователя.

Все разделы (главная, рейтинг, район, Kumreddit, поиск, профиль, админка,
лента, мессенджер, сообщества) должны брать отображение игрока только отсюда.
Нельзя, чтобы в одном месте человек был ADMIN, а в другом обычным игроком,
или чтобы ник/аватар/титул отличались.
"""
from __future__ import annotations

import re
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
    "allow_friend_requests": True,   # заявки в друзья
    "show_online": True,             # индикатор онлайна
    "show_miniapp_presence": True,   # только посещения Mini App, не Telegram
    "personalized_recs": True,       # рекомендации Discover
}

# Username: 3–32, латиница/цифры/_ , начинается с буквы
RESERVED_USERNAMES = frozenset({
    "admin", "administrator", "owner", "moderator", "mod", "support", "kumar", "kumaros",
    "system", "bot", "root", "staff", "official", "legend", "vip", "null", "undefined",
})
# Самоназначаемый титул не должен имитировать роль/донат-статус.
RESERVED_TITLE_WORDS = ("admin", "owner", "moder", "support", "legend", "vip", "админ", "владел",
                        "модер", "саппорт", "поддержк", "меценат", "легенд", "kumar")

ONLINE_WINDOW = 120  # секунд

USERNAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{2,31}$")

# Social counters cache keys inside economy
SOCIAL_COUNTER_KEYS = (
    "followers_count",
    "following_count",
    "friends_count",
    "posts_count",
)


def ensure_privacy(econ: dict) -> dict:
    """Гарантирует наличие блока privacy в economy без сброса существующих значений."""
    priv = econ.get("privacy")
    if not isinstance(priv, dict):
        priv = {}
        econ["privacy"] = priv
    for key, default in PRIVACY_DEFAULTS.items():
        priv.setdefault(key, default)
    return priv


# A coarse, server-side timestamp is independent of Telegram chat activity.
MINIAPP_PRESENCE_INTERVAL = 300


def record_miniapp_presence(econ: dict, now: float) -> bool:
    bucket = int(now // MINIAPP_PRESENCE_INTERVAL) * MINIAPP_PRESENCE_INTERVAL
    try:
        old = float(econ.get("miniapp_seen_ts") or 0)
    except (ValueError, TypeError):
        old = 0
    if bucket <= old:
        return False
    econ["miniapp_seen_ts"] = bucket
    return True


def miniapp_presence(econ: dict, *, self_view: bool = False):
    priv = econ.get("privacy") or {}
    if not self_view and (not priv.get("profile_public", True) or not priv.get("show_activity", True)
                          or not priv.get("show_online", True) or not priv.get("show_miniapp_presence", True)):
        return None
    try:
        return max(0, int(float(econ.get("miniapp_seen_ts") or 0)))
    except (ValueError, TypeError, OverflowError):
        return 0


def ensure_social_profile(econ: dict, uid: int | str | None = None) -> dict:
    """
    Идемпотентная инициализация social-полей профиля.
    Не затирает существующие значения.
    """
    if not isinstance(econ, dict):
        return econ
    econ.setdefault("social_bio", "")
    if "social_avatar" not in econ:
        econ["social_avatar"] = None
    if "social_cover" not in econ:
        econ["social_cover"] = None
    econ.setdefault("os_username", str(econ.get("os_username") or "")[:64])
    econ.setdefault("social_rating", int(econ.get("social_rating") or 0))
    econ.setdefault("activity_level", int(econ.get("activity_level") or 0))
    econ.setdefault("social_xp", int(econ.get("social_xp") or 0))
    for k in SOCIAL_COUNTER_KEYS:
        if not isinstance(econ.get(k), int):
            econ[k] = int(econ.get(k) or 0)
    # titles history / achievements collection (social layer)
    if not isinstance(econ.get("social_titles"), list):
        econ["social_titles"] = list(econ.get("title_claims") or [])[:50]
    if not isinstance(econ.get("social_achievements"), list):
        econ["social_achievements"] = []
    if not econ.get("created_ts"):
        econ["created_ts"] = time.time()
    # Stable Kumar ID (string form of telegram id for now; future UUID ok)
    if uid is not None:
        try:
            econ.setdefault("kumar_id", f"k{int(uid)}")
        except (TypeError, ValueError):
            econ.setdefault("kumar_id", str(econ.get("kumar_id") or ""))
    else:
        econ.setdefault("kumar_id", str(econ.get("kumar_id") or ""))
    ensure_privacy(econ)
    return econ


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
    if tier == 1 and support_until > 0 and support_until <= now:
        pass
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
    if role == "moderator" and not (hasattr(B, "is_admin") and B.is_admin(uid_i)):
        return "moderator"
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


def _photo_payload(raw: Any, max_len: int = 0, *, max_bytes: int | None = None) -> dict | None:
    """Нормализует avatar/cover в {mime, data} (строгая проверка MIME/base64/magic bytes) или None."""
    from kumar_gameplay import RuleError
    from kumar_social_util import validate_image, MAX_AVATAR_BYTES
    if not isinstance(raw, dict):
        return None
    try:
        img = validate_image(raw, max_bytes=max_bytes or MAX_AVATAR_BYTES)
    except RuleError:
        return None
    return {"mime": img["mime"], "data": img["data"]}


def _stored_photo(raw: Any) -> dict | None:
    """Чтение уже провалидированного при записи фото (без повторного декодирования)."""
    from kumar_social_util import IMAGE_MIMES
    if isinstance(raw, dict) and raw.get("data") and str(raw.get("mime") or "") in IMAGE_MIMES:
        return {"mime": raw["mime"], "data": raw["data"]}
    return None


def _COVER_BYTES() -> int:
    from kumar_social_util import MAX_COVER_BYTES
    return MAX_COVER_BYTES


_FOLLOWER_CACHE: dict = {"id": None, "ts": 0.0, "n": -1, "counts": {}}


def _follower_counts(fol_map: dict) -> dict:
    now = time.time()
    c = _FOLLOWER_CACHE
    if c["id"] == id(fol_map) and c["n"] == len(fol_map) and now - c["ts"] < 5.0:
        return c["counts"]
    counts: dict[str, int] = {}
    for v in fol_map.values():
        if isinstance(v, list):
            for k in v:
                counts[k] = counts.get(k, 0) + 1
    c.update(id=id(fol_map), ts=now, n=len(fol_map), counts=counts)
    return counts


def _social_counters(B, uid_i: int, econ: dict) -> dict[str, int]:
    """
    Счётчики: сначала кэш в economy, иначе быстрый подсчёт из kumreddit.following.
    Друзья/посты пока из кэша (заполнятся на этапах 3–4).
    """
    followers = int(econ.get("followers_count") or 0)
    following = int(econ.get("following_count") or 0)
    friends = int(econ.get("friends_count") or 0)
    posts = int(econ.get("posts_count") or 0)

    # Live follow counts from Kumreddit (follower map cached ~5s: O(N) once, not per card)
    try:
        kr = (B.get_global_data().get("kumreddit") or {})
        fol_map = kr.get("following") or {}
        key = f"p:{uid_i}"
        own = fol_map.get(key)
        if isinstance(own, list):
            following = len(own)
        followers = _follower_counts(fol_map).get(key, 0)
    except Exception:
        pass

    return {
        "followers_count": followers,
        "following_count": following,
        "friends_count": friends,
        "posts_count": posts,
    }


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
            "kumar_id": "",
            "name": "Игрок",
            "username": "",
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

    ensure_social_profile(econ, uid_i)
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
            "kumar_id": str(econ.get("kumar_id") or f"k{uid_i}"),
            "name": "Скрытый профиль",
            "verified": bool(econ.get("feed_verified")),
            "username": "",
            "role": "user",
            "status": "none",
            "donor_tier": 0,
            "donor_label": "",
            "donor_theme": "default",
            "avatar": "🔒",
            "avatar_photo": None,
            "cover_photo": None,
            "custom_title": "",
            "title": "",
            "hidden": True,
            "privacy": {"profile_public": False},
        }

    role = effective_role(B, uid_i, econ)
    status = effective_status(econ)
    d_tier = donor_tier_of(B, uid_i, now)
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
    avatar_photo = _stored_photo(econ.get("social_avatar"))
    cover_photo = _stored_photo(econ.get("social_cover"))

    counters = _social_counters(B, uid_i, econ)

    card: dict[str, Any] = {
        "id": uid_i,
        "kumar_id": str(econ.get("kumar_id") or f"k{uid_i}"),
        "name": name,
        "username": str(econ.get("os_username") or "")[:64],
        "role": role,
        "verified": bool(econ.get("feed_verified")),
        "status": status,
        "donor_tier": d_tier,
        "donor_label": DONOR_LABEL.get(d_tier, ""),
        "donor_theme": DONOR_THEME.get(d_tier, "default"),
        "support_until": support_until if support_until > now else 0,
        "custom_title": custom_title,
        "limited_title": __import__("kumar_newyear_event").limited_title(econ),
        "live_title": __import__("kumar_live").title_for(econ) if (is_self or priv.get("show_achievements", True)) else "",
        "ultra": str(econ.get("os_plan") or "").lower() == "ultra",
        "temp_debuff": temp_debuff,
        "title": title,
        "avatar": avatar,
        "clan_badge": __import__("kumar_clan_brand").member_badge(B.get_global_data(),uid_i,econ),
        "avatar_photo": avatar_photo,
        "cover_photo": cover_photo,
        "bio": str(econ.get("social_bio") or "")[:300],
        "hidden": False,
        "is_admin": role in ("admin", "owner"),
        "is_owner": role == "owner",
        "is_moderator": role == "moderator",
        "is_vip": status == "vip" or d_tier >= 3,
        "registered_ts": float(econ.get("created_ts") or 0),
        "social_rating": int(econ.get("social_rating") or 0),
        "activity_level": int(econ.get("activity_level") or 0),
        "social_xp": int(econ.get("social_xp") or 0),
        **counters,
    }

    try:
        from kumar_market import Market
        # Jarviss login/password accounts use negative IDs, while their Kumar
        # Wallet and Market inventory are owned by the linked Telegram ID.
        # Resolve that identity before building the public cosmetic style so
        # the same equipped items appear in own profiles, peer profiles,
        # chat lists, search results and group author rows.
        market_econ = econ
        try:
            from kumar_market_link import Linker
            linked_uid = Linker(B).linked_uid(uid_i)
            if linked_uid is not None:
                market_econ = B.get_user_economy(int(linked_uid))
        except Exception:
            pass
        style = Market(B).public_style(market_econ)
        if style:
            card["market"] = style
            if style.get("avatar") and not card.get("avatar_photo"):
                card["avatar"] = style["avatar"]["value"]
    except Exception:  # косметика магазина не должна ломать карточку профиля
        pass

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
        card["social_achievements"] = list(econ.get("social_achievements") or [])[:40]
        card["social_titles"] = list(econ.get("social_titles") or [])[:40]

    presence = miniapp_presence(econ, self_view=is_self)
    if presence is not None:
        card["miniapp_seen_ts"] = presence

    show_activity = priv.get("show_activity", True) or is_self or is_admin_viewer
    if show_activity:
        card["last_active_ts"] = float(econ.get("last_active_ts") or 0)

    # Индикатор онлайна: только если пользователь не отключил show_online
    if priv.get("show_online", True) or is_self or is_admin_viewer:
        card["online"] = (now - float(econ.get("last_active_ts") or 0)) < ONLINE_WINDOW
    card["interests"] = list(econ.get("social_interests") or [])[:10]

    if is_self or is_admin_viewer or include_private:
        card["privacy"] = dict(priv)
        card["nickname"] = str(econ.get("nickname") or "")[:40]

    return card


def validate_username(username: str) -> tuple[bool, str]:
    """Проверка формата username. Возвращает (ok, error_message)."""
    u = (username or "").strip().lstrip("@")
    if not u:
        return False, "Укажи username."
    if not USERNAME_RE.match(u):
        return False, "Username: 3–32 символа, латиница/цифры/_, начинается с буквы."
    if u.lower() in RESERVED_USERNAMES:
        return False, "Этот username зарезервирован."
    return True, ""


def is_username_taken(B, username: str, *, exclude_uid: int | None = None) -> bool:
    """Проверка уникальности os_username среди economy."""
    u = (username or "").strip().lstrip("@").lower()
    if not u:
        return False
    try:
        economy = B.get_global_data().get("economy") or {}
    except Exception:
        return False
    for uid_s, e in economy.items():
        if not isinstance(e, dict):
            continue
        if exclude_uid is not None and str(uid_s) == str(exclude_uid):
            continue
        existing = str(e.get("os_username") or "").strip().lstrip("@").lower()
        if existing and existing == u:
            return True
    return False


def set_username(B, uid: int, username: str) -> tuple[bool, str]:
    """Установить уникальный username. Серверная проверка."""
    ok, err = validate_username(username)
    if not ok:
        return False, err
    clean = username.strip().lstrip("@")
    if is_username_taken(B, clean, exclude_uid=uid):
        return False, "Этот username уже занят."
    try:
        econ = B.get_user_economy(int(uid))
    except Exception:
        return False, "Пользователь не найден."
    ensure_social_profile(econ, uid)
    econ["os_username"] = clean[:64]
    return True, "OK"


def update_profile_fields(
    B,
    uid: int,
    *,
    bio: str | None = None,
    nickname: str | None = None,
    username: str | None = None,
    avatar: Any = None,
    remove_avatar: bool = False,
    cover: Any = None,
    remove_cover: bool = False,
    custom_title: str | None = None,
    interests: list | None = None,
) -> tuple[bool, str, dict]:
    """
    Редактирование своего профиля. Возвращает (ok, msg, public_card).
    Не меняет role / donor / balance.
    """
    try:
        econ = B.get_user_economy(int(uid))
    except Exception:
        return False, "Пользователь не найден.", {}

    ensure_social_profile(econ, uid)
    changed: list[str] = []

    if bio is not None:
        if not isinstance(bio, str) or len(bio.strip()) > 300:
            return False, "Биография — до 300 символов.", {}
        from kumar_social_util import clean_text
        econ["social_bio"] = clean_text(bio, 300, multiline=True)
        changed.append("bio")

    if nickname is not None:
        from kumar_social_util import clean_text
        nick = clean_text(nickname, 40)
        if not nick:
            return False, "Имя не может быть пустым.", {}
        econ["nickname"] = nick
        changed.append("nickname")

    if username is not None:
        ok, msg = set_username(B, uid, username)
        if not ok:
            return False, msg, {}
        changed.append("username")

    if remove_avatar:
        econ["social_avatar"] = None
        changed.append("avatar")
    elif avatar is not None:
        # Expect pre-validated {mime,data} from webapp/image_data
        photo = _photo_payload(avatar)
        if photo is None and avatar is not None:
            return False, "Некорректный аватар (нужен image/* до ~600KB).", {}
        econ["social_avatar"] = photo
        changed.append("avatar")

    if remove_cover:
        econ["social_cover"] = None
        changed.append("cover")
    elif cover is not None:
        photo = _photo_payload(cover, max_bytes=_COVER_BYTES())
        if photo is None and cover is not None:
            return False, "Некорректная обложка (image/* до ~900KB).", {}
        econ["social_cover"] = photo
        changed.append("cover")

    if custom_title is not None:
        from kumar_social_util import clean_text
        title = clean_text(custom_title, 20)
        if any(w in title.lower() for w in RESERVED_TITLE_WORDS):
            return False, "Титул не может имитировать роль или статус.", {}
        econ["custom_title"] = title
        changed.append("custom_title")

    if interests is not None:
        if not isinstance(interests, (list, tuple)):
            return False, "interests должен быть списком.", {}
        from kumar_social_util import clean_text
        tags: list[str] = []
        for t in interests:
            tag = clean_text(t, 24).lower().lstrip("#")
            if tag and tag not in tags:
                tags.append(tag)
        econ["social_interests"] = tags[:10]
        changed.append("interests")

    card = public_user(B, uid, viewer_id=uid, econ=econ, include_private=True)
    if not changed:
        return True, "Без изменений.", card
    try:
        from kumar_reputation import mark_profile_complete
        mark_profile_complete(B, uid)
    except Exception:
        pass
    return True, "Профиль обновлён.", card


def search_players(
    B,
    query: str,
    *,
    limit: int = 20,
    viewer_id: int | str | None = None,
    now: float | None = None,
) -> list[dict]:
    """Поиск по username, nickname, id. Возвращает public_user карточки."""
    now = time.time() if now is None else now
    q = (query or "").strip().lstrip("@").lower()
    if not q or len(q) < 1:
        return []
    limit = max(1, min(50, int(limit)))
    results: list[dict] = []
    try:
        economy = B.get_global_data().get("economy") or {}
    except Exception:
        return []

    for uid_s, e in economy.items():
        if not isinstance(e, dict) or not str(uid_s).isdigit():
            continue
        nick = str(e.get("nickname") or e.get("name") or "").lower()
        uname = str(e.get("os_username") or "").lower()
        if q not in nick and q not in uname and q not in uid_s:
            continue
        card = public_user(B, uid_s, viewer_id=viewer_id, econ=e, now=now)
        if card.get("hidden"):
            continue
        results.append(card)
        if len(results) >= limit * 2:
            break

    def score(c: dict) -> tuple:
        n = (c.get("name") or "").lower()
        u = (c.get("username") or "").lower()
        exact = 0 if n == q or u == q else 1
        starts = 0 if n.startswith(q) or u.startswith(q) else 1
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


def find_by_username(B, username: str) -> int | None:
    """Найти telegram uid по os_username. None если не найден."""
    u = (username or "").strip().lstrip("@").lower()
    if not u:
        return None
    try:
        economy = B.get_global_data().get("economy") or {}
    except Exception:
        return None
    for uid_s, e in economy.items():
        if not isinstance(e, dict) or not str(uid_s).isdigit():
            continue
        if str(e.get("os_username") or "").strip().lstrip("@").lower() == u:
            return int(uid_s)
    return None
