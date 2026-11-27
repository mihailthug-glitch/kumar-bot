"""Centralized KUMAR OS roles and permissions.

OWNER is fixed by Telegram numeric ID — never by username.
Visual titles (Support, Legend, Admin badge) are display-only.
All authority checks go through this module or effective_role.
"""
from __future__ import annotations

from typing import Any

# Single source of truth — matches bot.OWNER_TELEGRAM_ID
OWNER_TELEGRAM_ID = 8647510533

ROLE_USER = "user"
ROLE_ADMIN = "admin"
ROLE_OWNER = "owner"
ROLE_MODERATOR = "moderator"  # назначается только сервером (econ["role"]), даёт ТОЛЬКО social-модерацию

# Права модератора (не админ: доступ в админку/систему/донат не даёт)
MODERATOR_PERMS = frozenset({"social_moderate", "social_view_reports"})

# Permission keys for ADMIN (OWNER has all implicitly)
PERMISSIONS = (
    "users_view",
    "users_manage",
    "plans_manage",
    "modules_manage",
    "automations_view",
    "automations_manage",
    "notifications_send",
    "analytics_view",
    "audit_view",
    "system_manage",
    "accounts_view",
    "admin_manage",  # only OWNER should grant this in practice
    # --- Social RBAC (server-side only) ---
    "social_moderate",       # hide/remove posts, handle reports
    "social_ban",            # block users platform-wide
    "social_communities",    # manage any community
    "social_view_reports",   # see report queue
    "social_stats",          # social analytics
)

DEFAULT_ADMIN_PERMS = {
    "users_view": True,
    "users_manage": False,
    "plans_manage": False,
    "modules_manage": False,
    "automations_view": True,
    "automations_manage": False,
    "notifications_send": False,
    "analytics_view": True,
    "audit_view": True,
    "system_manage": False,
    "accounts_view": True,
    "admin_manage": False,
    "social_moderate": True,
    "social_ban": False,
    "social_communities": False,
    "social_view_reports": True,
    "social_stats": True,
}

# Social actions available to regular users (checked server-side)
SOCIAL_USER_ACTIONS = frozenset({
    "post_create",
    "post_edit_own",
    "post_delete_own",
    "comment",
    "react",
    "follow",
    "unfollow",
    "friend_request",
    "message",
    "story_create",
    "community_create",
    "community_join",
    "report",
    "save_post",
})


def is_system_owner(user_id: int | str) -> bool:
    try:
        return int(user_id) == int(OWNER_TELEGRAM_ID)
    except (TypeError, ValueError):
        return False


def resolve_os_role(user_id: int, econ: dict | None = None, app: Any = None) -> str:
    """Единый источник ролей для обычного Kumar и Kumar OS.

    Сначала проверяется системный OWNER, затем канонический B.is_admin().
    Это не позволяет двум интерфейсам расходиться из-за устаревшего os_role.
    """
    if is_system_owner(user_id):
        return ROLE_OWNER
    if app is not None:
        try:
            if app.is_admin(int(user_id)):
                return ROLE_ADMIN
            if econ is None:
                econ = app.get_user_economy(int(user_id))
            # Модератор (social-only) назначается сервером; legacy os_role не трогаем.
            if str((econ or {}).get("role") or "").lower() == ROLE_MODERATOR:
                return ROLE_MODERATOR
            return ROLE_USER
        except Exception:
            # Нет полноценного app (изолированные тесты): падаем в fallback ниже, как в оригинале.
            pass
    # Fallback для изолированных модульных тестов без полноценного bot.py.
    role = str((econ or {}).get("role") or ROLE_USER).lower()
    if role == ROLE_ADMIN:
        return ROLE_ADMIN
    if role == ROLE_MODERATOR:
        return ROLE_MODERATOR
    os_role = str((econ or {}).get("os_role") or ROLE_USER).lower()
    return ROLE_ADMIN if os_role == ROLE_ADMIN else ROLE_USER


def get_admin_permissions(econ: dict) -> dict[str, bool]:
    raw = (econ or {}).get("os_admin_perms")
    if not isinstance(raw, dict):
        raw = {}
    out = dict(DEFAULT_ADMIN_PERMS)
    for k in PERMISSIONS:
        if k in raw:
            out[k] = raw[k] is True
    return out


def set_admin_permissions(econ: dict, perms: dict) -> dict[str, bool]:
    cleaned = dict(DEFAULT_ADMIN_PERMS)
    for k in PERMISSIONS:
        if k in perms:
            cleaned[k] = perms[k] is True
    econ["os_admin_perms"] = cleaned
    return cleaned


def has_permission(user_id: int, econ: dict, perm: str, app: Any = None) -> bool:
    role = resolve_os_role(user_id, econ, app)
    if role == ROLE_OWNER:
        return True
    if role == ROLE_MODERATOR:
        return perm in MODERATOR_PERMS
    if role != ROLE_ADMIN:
        return False
    if perm in ("admin_manage", "admins_manage", "system_manage"):
        return False
    return bool(get_admin_permissions(econ).get(perm, False))


def social_ban_info(econ: dict | None) -> dict | None:
    """Активный платформенный бан social-функций или None. Истёкший бан не действует."""
    import time
    ban = (econ or {}).get("social_ban")
    if not isinstance(ban, dict):
        return None
    until = float(ban.get("until") or 0)  # 0 = бессрочно
    if until and until <= time.time():
        return None
    return ban


def can_social(user_id: int, action: str, *, econ: dict | None = None, app: Any = None, target_uid: int | None = None) -> bool:
    """
    Server-side check for social actions.
    - Regular user actions from SOCIAL_USER_ACTIONS: allowed unless blocked.
    - Moderation actions require admin social_* permissions.
    Does NOT trust client role strings.
    """
    action = str(action or "").strip().lower()
    if not action:
        return False

    role = resolve_os_role(user_id, econ, app)

    # Platform moderation
    if action in ("moderate_post", "hide_post", "remove_post", "resolve_report"):
        return role == ROLE_OWNER or has_permission(user_id, econ or {}, "social_moderate", app)
    if action in ("platform_ban", "platform_unban", "set_moderator"):
        if action == "set_moderator":
            return role == ROLE_OWNER
        return role == ROLE_OWNER or has_permission(user_id, econ or {}, "social_ban", app)
    if action in ("manage_any_community", "force_community"):
        return role == ROLE_OWNER or has_permission(user_id, econ or {}, "social_communities", app)
    if action == "view_reports":
        return role == ROLE_OWNER or has_permission(user_id, econ or {}, "social_view_reports", app)

    # Платформенный бан отключает все пользовательские social-действия (но не админов/владельца)
    if role in (ROLE_USER, ROLE_MODERATOR):
        if econ is None and app is not None:
            try:
                econ = app.get_user_economy(int(user_id))
            except Exception:
                econ = None
        if social_ban_info(econ):
            return False

    # Own-content shortcuts
    if action in ("post_edit_own", "post_delete_own") and target_uid is not None:
        try:
            if int(target_uid) == int(user_id):
                return True
        except (TypeError, ValueError):
            pass
        return role == ROLE_OWNER or has_permission(user_id, econ or {}, "social_moderate", app)

    if action in SOCIAL_USER_ACTIONS:
        return True

    return False


def enforce_owner_plan(econ: dict, user_id: int) -> bool:
    """If user is system OWNER, force ULTRA plan. Returns True if changed."""
    from kumar_os_plans import PLAN_ULTRA

    if not is_system_owner(user_id):
        return False
    changed = False
    if str(econ.get("os_plan") or "").lower() != PLAN_ULTRA:
        econ["os_plan"] = PLAN_ULTRA
        if not econ.get("os_plan_ts"):
            import time
            econ["os_plan_ts"] = time.time()
        changed = True
    if econ.get("os_role") != ROLE_OWNER:
        econ["os_role"] = ROLE_OWNER
        changed = True
    # Ensure economy role stays owner for game systems too
    if str(econ.get("role") or "") != ROLE_OWNER:
        econ["role"] = ROLE_OWNER
        changed = True
    return changed


def can_modify_target_plan(actor_id: int, target_id: int, new_plan: str) -> tuple[bool, str]:
    """Block demoting OWNER or forging owner status."""
    from kumar_os_plans import PLAN_FREE, PLAN_PRO, PLAN_ULTRA

    if is_system_owner(target_id):
        if str(new_plan).lower() != PLAN_ULTRA:
            return False, "Нельзя изменить тариф главного OWNER."
        return True, ""
    if str(new_plan).lower() not in (PLAN_FREE, PLAN_PRO, PLAN_ULTRA):
        return False, "Неизвестный тариф."
    return True, ""


def role_badge(role: str, donor_tier: int = 0, donor_label: str = "") -> str:
    """Короткий визуальный бейдж для UI (не источник прав)."""
    r = (role or "user").lower()
    if r == "owner":
        return "OWNER"
    if r == "admin":
        return "ADMIN"
    if donor_label:
        return donor_label
    if donor_tier >= 4:
        return "Legend"
    if donor_tier >= 3:
        return "VIP"
    if donor_tier >= 2:
        return "Меценат"
    if donor_tier >= 1:
        return "Support"
    return ""
