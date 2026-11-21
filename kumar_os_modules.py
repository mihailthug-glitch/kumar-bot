"""Module status helpers and backend wiring hints for KUMAR OS.

Does not re-implement AI/voice/search — points at existing bot capabilities.
"""
from __future__ import annotations

from typing import Any
from kumar_os_local_account import linked

from kumar_os_plans import MODULES, PLAN_LABELS, can_use_module, module_is_toggleable, get_limits
from kumar_os_core import ensure_os_fields, get_plan, check_module


STATUS_LABEL = {
    "ready": "РАБОТАЕТ",
    "partial": "ЧАСТИЧНО",
    "dev": "В РАЗРАБОТКЕ",
}


def module_card(econ: dict, module_id: str) -> dict[str, Any]:
    """Build a display card for one module."""
    meta = MODULES.get(module_id) or {}
    plan = get_plan(econ)
    allowed = can_use_module(plan, module_id)
    toggleable = module_is_toggleable(module_id)
    enabled = bool((econ.get("os_modules") or {}).get(module_id)) if allowed and toggleable else False
    st = meta.get("status", "dev")

    if st == "dev":
        state = "В РАЗРАБОТКЕ"
    elif not allowed:
        state = "НЕДОСТУПЕН ПО ТАРИФУ"
    elif not toggleable:
        state = "В РАЗРАБОТКЕ"
    elif enabled:
        state = "ВКЛЮЧЁН"
    else:
        state = "ВЫКЛЮЧЕН"

    return {
        "id": module_id,
        "title": meta.get("title", module_id),
        "desc": meta.get("desc", ""),
        "min_plan": meta.get("min_plan", "free"),
        "plan_label": PLAN_LABELS.get(meta.get("min_plan", "free"), ""),
        "status": st,
        "status_label": STATUS_LABEL.get(st, st),
        "state": state,
        "allowed": allowed,
        "enabled": enabled,
        "toggleable": toggleable and allowed,
        "backend": meta.get("backend", ""),
        "requires_account": module_id in ("chat_analytics", "account_manager", "ai_search", "rp_engine"),
    }


def list_module_cards(econ: dict, user_id: int | None = None) -> list[dict[str, Any]]:
    ensure_os_fields(econ, user_id)
    cards = [module_card(econ, mid) for mid in MODULES]
    if user_id is not None:
        try:
            from kumar_os_roles import is_system_owner
            if is_system_owner(user_id):
                for c in cards:
                    c["allowed"] = True
                    if c.get("status") in ("ready", "partial"):
                        c["toggleable"] = True
                        c["state"] = "ВКЛЮЧЁН" if c.get("enabled") else "ВЫКЛЮЧЕН"
        except Exception:
            pass
    return cards


def count_enabled_modules(econ: dict) -> int:
    ensure_os_fields(econ)
    return sum(1 for v in (econ.get("os_modules") or {}).values() if v)


def can_enable_more(econ: dict) -> tuple[bool, str]:
    plan = get_plan(econ)
    limits = get_limits(plan)
    on = count_enabled_modules(econ)
    cap = int(limits.get("max_modules_on", 3))
    if on >= cap:
        return False, f"Лимит модулей на тарифе: {cap}"
    return True, ""


def backend_hint(module_id: str, app: Any = None) -> str:
    """Human-readable link to existing project capability."""
    meta = MODULES.get(module_id) or {}
    b = meta.get("backend", "")
    hints = {
        "memory": "Команды /memory, /find, досье в LONG_TERM_MEMORY",
        "voice": "Edge TTS / ElevenLabs в bot.py",
        "search": "kumar_account_tools.web_search",
        "chat_stats": "Личный Telegram-аккаунт · анализ количества сообщений, активности и чатов (без чтения текста переписок)",
        "rp": "Частично: стиль общения и ролевые ответы ИИ",
        "automation": "KUMAR OS AutoPilot",
        "media": "Команды /pic, /gen",
        "accounts": "kumar_account_ai · Telethon-сессии",
    }
    return hints.get(b, "")


def account_summary(app: Any, user_id: int) -> dict[str, Any]:
    """Read-only view of Account AI record for this user."""
    try:
        g = app.get_global_data()
        rec = (g.get("account_ai_accounts") or {}).get(str(user_id)) or {}
    except Exception:
        rec = {}
    connected = linked(rec)
    enabled = bool(rec.get("enabled"))
    phone_masked = ""
    try:
        manager = getattr(app, "ACCOUNT_AI", None)
        if rec.get("phone_enc") and manager:
            phone_masked = manager._mask_phone(manager._open(rec.get("phone_enc", "")))
    except Exception:
        phone_masked = "подключён · номер скрыт"
    return {
        "connected": connected,
        "enabled": user_id in getattr(getattr(app,"ACCOUNT_AI",None),"clients",{}),
        "has_phone": bool(rec.get("phone_enc")),
        "phone_masked": phone_masked,
        "status": "running" if user_id in getattr(getattr(app,"ACCOUNT_AI",None),"clients",{}) else ("connected" if connected else "not_connected"),
    }


def model_snapshot(app: Any) -> dict[str, Any]:
    """Snapshot of active models from the host bot module."""
    try:
        active = list(getattr(app, "ACTIVE_MODELS", []) or [])
        images = list(getattr(app, "ACTIVE_IMAGE_MODELS", []) or [])
        status = dict(getattr(app, "MODEL_STATUS", {}) or {})
        last = getattr(app, "LAST_WORKING_MODEL", None)
    except Exception:
        active, images, status, last = [], [], {}, None
    return {
        "text_models": active[:8],
        "image_models": images[:6],
        "last_working": last,
        "status": {m: ("Последний вызов успешен" if str(status[m]).startswith("OK") else "Последний вызов с ошибкой") for m in active if m in status},
    }

# KUMAR OS 4.0 app store facade; old module-card API remains unchanged.
def v4_catalog(econ):
    from kumar_os_modules_v4 import catalog_for
    return catalog_for(econ)

def v4_install(econ, app_id):
    from kumar_os_modules_v4 import install
    return install(econ, app_id)

def v4_uninstall(econ, app_id):
    from kumar_os_modules_v4 import uninstall
    return uninstall(econ, app_id)

def v4_reorder(econ, order):
    from kumar_os_modules_v4 import reorder
    return reorder(econ, order)
