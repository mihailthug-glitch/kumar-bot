"""Centralized KUMAR OS roles and permissions.

OWNER is fixed by Telegram numeric ID — never by username.
"""
from __future__ import annotations

from typing import Any

# Single source of truth — matches bot.OWNER_TELEGRAM_ID
OWNER_TELEGRAM_ID = 8647510533

ROLE_USER = "user"
ROLE_ADMIN = "admin"
ROLE_OWNER = "owner"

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
}


def is_system_owner(user_id: int | str) -> bool:
    try:
        return int(user_id) == int(OWNER_TELEGRAM_ID)
    except (TypeError, ValueError):
        return False


def resolve_os_role(user_id: int, econ: dict | None = None, app: Any = None) -> str:
    """Return user | admin | owner for OS context."""
    if is_system_owner(user_id):
        return ROLE_OWNER
    if econ is not None:
        # KUMAR OS role is authoritative once explicitly written. This prevents
        # a removed admin from being re-promoted by the legacy bot-wide admins list.
        if "os_role" in econ:
            role = str(econ.get("os_role") or ROLE_USER).lower()
            return ROLE_ADMIN if role == ROLE_ADMIN else ROLE_USER
        role = str((econ or {}).get("role") or ROLE_USER).lower()
        if role == ROLE_ADMIN:
            return ROLE_ADMIN
        # A non-owner can never become OWNER through editable economy data.
        if role == ROLE_OWNER:
            return ROLE_USER
    if app is not None:
        try:
            if app.is_admin(user_id):
                return ROLE_ADMIN
        except Exception:
            pass
    return ROLE_USER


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
    if role != ROLE_ADMIN:
        return False
    if perm in ("admin_manage", "admins_manage", "system_manage"):
        return False
    return bool(get_admin_permissions(econ).get(perm, False))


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
