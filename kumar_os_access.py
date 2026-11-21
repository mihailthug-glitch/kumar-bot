"""Shared operational gates for Telegram, WebApp and message listeners."""
from kumar_os_admin import get_feature_flags
from kumar_os_roles import has_permission, is_system_owner


def unavailable(app, uid, action):
    flags = get_feature_flags(app)
    if not flags["os_enabled"] or flags["maintenance"]:
        econ = app.get_user_economy(uid)
        management = action in ("admin", "main") or action.startswith("adm_")
        if not (management and (is_system_owner(uid) or any(
                has_permission(uid, econ, p, app) for p in
                ("users_view", "plans_manage", "audit_view", "notifications_send", "analytics_view", "modules_manage")))):
            return "KUMAR OS на обслуживании. Попробуй позже."
    if action in ("buy_pro", "buy_pro_yes","preview_pro") and not flags["pro_purchase_enabled"]:
        return "Покупка PRO временно отключена."
    if action in ("mod", "toggle_module", "adm_mod", "chat_analytics", "backup_restore") and not flags["modules_enabled"]:
        return "Модули временно отключены."
    if action.startswith(("auto_", "aw_")) and not (flags["automations_enabled"] and flags["modules_enabled"]):
        return "Автоматизации временно отключены."
    return ""

# KUMAR OS 4.0 server-side resource / operational gates.
def require_operational_v4(econ, **kwargs):
    from kumar_os_access_v4 import require_operational
    return require_operational(econ, **kwargs)

def set_theme_v4(econ, theme, uid=None):
    from kumar_os_access_v4 import set_theme
    return set_theme(econ, theme, uid)
