"""KUMAR OS core: plans, access control, secure PRO purchase, admin ops.

All data lives inside the existing economy record.
Money moves only through kumar_tx.debit / credit.
"""
from __future__ import annotations

import asyncio
import time
from uuid import uuid4
from kumar_os_state import notify
from typing import Any

from kumar_os_roles import (
    OWNER_TELEGRAM_ID,
    is_system_owner,
    enforce_owner_plan,
    resolve_os_role,
    has_permission,
    can_modify_target_plan,
    ROLE_OWNER,
)
from kumar_os_plans import (
    PLAN_FREE,
    PLAN_PRO,
    PLAN_ULTRA,
    PLAN_LABELS,
    PLAN_EMOJI,
    PRO_PRICE,
    FEATURES,
    MODULES,
    TRIGGERS,
    CONDITIONS,
    ACTIONS,
    plan_rank,
    has_feature,
    can_use_module,
    default_modules_for_plan,
    module_is_toggleable,
    get_limits, profile_limits,
)

MAX_HISTORY = 80
MAX_AUTOMATIONS = 20

# Per-user locks for purchase / plan mutations (process-local atomicity)
_PLAN_LOCKS: dict[int, asyncio.Lock] = {}
_PLAN_LOCKS_GUARD = asyncio.Lock()


async def _user_lock(user_id: int) -> asyncio.Lock:
    async with _PLAN_LOCKS_GUARD:
        lock = _PLAN_LOCKS.get(user_id)
        if lock is None:
            lock = asyncio.Lock()
            _PLAN_LOCKS[user_id] = lock
        return lock


def _now() -> float:
    return time.time()


# ------------------------------------------------------------------
# Migration
# ------------------------------------------------------------------

def ensure_os_fields(econ: dict, user_id: int | None = None) -> dict:
    """Idempotent migration. Safe on every access.

    If user_id is the system OWNER, os_plan is forced to ULTRA.
    """
    if not isinstance(econ, dict):
        return econ

    econ["os_schema"] = max(4, econ.get("os_schema") if isinstance(econ.get("os_schema"),int) else 0)
    econ.setdefault("os_plan", PLAN_FREE)
    econ.setdefault("os_plan_ts", 0.0)
    econ.setdefault("os_modules", {})
    econ.setdefault("os_settings", {})
    econ.setdefault("os_history", [])
    econ.setdefault("os_automations", [])
    econ.setdefault("os_stats", {})
    econ.setdefault("os_purchase_log", [])  # durable purchase/admin events
    econ.setdefault("os_admin_perms", {})
    econ.setdefault("os_favorites", [])
    econ.setdefault("os_admin_notes", "")  # visible only to staff

    # OWNER always ULTRA — recover after restart / migration / reset
    if user_id is not None and is_system_owner(user_id):
        enforce_owner_plan(econ, user_id)

    plan = str(econ.get("os_plan") or PLAN_FREE).lower()
    if plan not in (PLAN_FREE, PLAN_PRO, PLAN_ULTRA):
        plan = PLAN_FREE
        econ["os_plan"] = plan
    econ["os_plan"] = plan

    modules = econ.get("os_modules")
    if not isinstance(modules, dict):
        modules = {}
        econ["os_modules"] = modules

    defaults = default_modules_for_plan(plan)
    for mid, default_val in defaults.items():
        if mid not in modules:
            modules[mid] = default_val
    for mid in list(modules.keys()):
        if mid in MODULES and not can_use_module(plan, mid):
            modules[mid] = False

    settings = econ.get("os_settings")
    if not isinstance(settings, dict):
        settings = {}
        econ["os_settings"] = settings
    settings.setdefault("notify_os", True)
    settings.setdefault("compact_mode", False)
    settings.setdefault("ai_style", "default")
    for key in ("os_inbox", "os_favorites"):
        if not isinstance(econ.get(key), list):
            econ[key] = []
    if not isinstance(econ.get("os_metrics"), dict):
        econ["os_metrics"] = {}
    if not isinstance(settings.get("muted"), list):
        settings["muted"] = []

    if not isinstance(econ.get("os_limit_caps"),dict):
        econ["os_limit_caps"] = {}
    if not isinstance(econ.get("os_history"), list):
        econ["os_history"] = []
    if not isinstance(econ.get("os_automations"), list):
        econ["os_automations"] = []
    if not isinstance(econ.get("os_stats"), dict):
        econ["os_stats"] = {}
    if not isinstance(econ.get("os_purchase_log"), list):
        econ["os_purchase_log"] = []

    stats = econ["os_stats"]
    stats.setdefault("opens", 0)
    stats.setdefault("module_toggles", 0)
    stats.setdefault("automations_run", 0)
    stats.setdefault("last_open_ts", 0.0)

    # KUMAR OS 4.0 fields are repaired lazily for every legacy profile.
    from kumar_os_v4_state import ensure_v4_fields
    ensure_v4_fields(econ)
    if econ.get("newyear_2026_ultra"):
        from kumar_newyear_event import expire_ultra
        expire_ultra(econ)
    return econ


# ------------------------------------------------------------------
# Plan helpers
# ------------------------------------------------------------------

def get_plan(econ: dict, user_id: int | None = None) -> str:
    ensure_os_fields(econ, user_id)
    if user_id is not None and is_system_owner(user_id):
        return PLAN_ULTRA
    return str(econ.get("os_plan") or PLAN_FREE).lower()


def get_plan_label(econ: dict) -> str:
    plan = get_plan(econ)
    return f"{PLAN_EMOJI.get(plan, '')} {PLAN_LABELS.get(plan, 'KUMAR FREE')}".strip()


def owns_pro_or_higher(econ: dict) -> bool:
    return plan_rank(get_plan(econ)) >= plan_rank(PLAN_PRO)


def set_plan(econ: dict, plan: str, *, by_admin: bool = False, admin_id: int | None = None) -> None:
    plan = str(plan or PLAN_FREE).lower()
    if plan not in (PLAN_FREE, PLAN_PRO, PLAN_ULTRA):
        raise ValueError(f"Unknown OS plan: {plan}")
    ensure_os_fields(econ)
    old = get_plan(econ)
    if econ.get("os_role") == ROLE_OWNER and plan != PLAN_ULTRA:
        raise ValueError("Тариф OWNER защищён.")
    if old == plan:
        if by_admin and plan == PLAN_ULTRA:
            econ.pop("newyear_2026_ultra", None)
        return
    econ.pop("newyear_2026_ultra", None)
    econ["os_plan"] = plan
    econ["os_plan_ts"] = _now()
    if plan != PLAN_ULTRA and econ.get("os_theme") == "aurora_ultra":
        econ["os_theme"] = "kumar_dark"
    # Revoke plan-gated OS 4.0 app and automation capabilities immediately on downgrade.
    try:
        from kumar_os_modules_v4 import APP_CATALOG, SYSTEM_APPS
        from kumar_os_plans import plan_rank
        econ["os_installed_apps"] = [a for a in econ.get("os_installed_apps", [])
            if a in SYSTEM_APPS or (a in APP_CATALOG and plan_rank(plan) >= plan_rank(APP_CATALOG[a]["required_plan"]))]
        econ["os_app_order"] = [a for a in econ.get("os_app_order", []) if a in econ["os_installed_apps"]]
        limit = {PLAN_FREE: 1, PLAN_PRO: 3, PLAN_ULTRA: 999}.get(plan, 1)
        active_rules = [r for r in econ.get("os_automations_v4", []) if r.get("enabled")]
        for rule in active_rules[limit:]: rule["enabled"] = False
        if plan == PLAN_FREE and econ.get("os_role") not in ("admin", "owner"):
            econ["os_custom_shortcuts"] = []
    except Exception:
        pass

    defaults = default_modules_for_plan(plan)
    modules = econ["os_modules"]
    for mid, default_val in defaults.items():
        if mid not in modules:
            modules[mid] = default_val
    for mid in list(modules.keys()):
        if mid in MODULES and not can_use_module(plan, mid):
            modules[mid] = False

    notify(econ, "plan", f"Тариф изменён с {old.upper()} на {plan.upper()}." )
    tag = "admin" if by_admin else "system"
    log_action(econ, f"plan:{old}->{plan}:{tag}")
    _purchase_log(econ, {
        "event": "plan_set",
        "from": old,
        "to": plan,
        "by_admin": by_admin,
        "admin_id": admin_id,
        "ts": _now(),
    })


# ------------------------------------------------------------------
# Unified access control
# ------------------------------------------------------------------

def has_os_access(econ: dict, feature_id: str, user_id: int | None = None) -> bool:
    """Single entry point for feature gates.

    feature_id may be a FEATURES key or a MODULES key.
    System OWNER always has access.
    """
    ensure_os_fields(econ, user_id)
    if user_id is not None and is_system_owner(user_id):
        return True
    plan = get_plan(econ, user_id)
    if feature_id in FEATURES:
        return has_feature(plan, feature_id)
    if feature_id in MODULES:
        return can_use_module(plan, feature_id)
    return False


def check_access(econ: dict, feature_id: str, user_id: int | None = None) -> bool:
    """Alias kept for existing callers."""
    return has_os_access(econ, feature_id, user_id)


def check_module(econ: dict, module_id: str) -> bool:
    ensure_os_fields(econ)
    if not can_use_module(get_plan(econ), module_id):
        return False
    return bool(econ.get("os_modules", {}).get(module_id, False))


def set_module(econ: dict, module_id: str, enabled: bool, user_id: int | None = None) -> tuple[bool, str]:
    ensure_os_fields(econ, user_id)
    if module_id not in MODULES:
        return False, "Неизвестный модуль."
    if not module_is_toggleable(module_id):
        return False, "Модуль в разработке."
    owner = user_id is not None and is_system_owner(user_id)
    if not owner and not can_use_module(get_plan(econ, user_id), module_id):
        return False, "Модуль недоступен на текущем тарифе."
    if enabled and not owner:
        limits = profile_limits(econ)
        on = sum(1 for k, v in (econ.get("os_modules") or {}).items() if v and k != module_id)
        cap = int(limits.get("max_modules_on", 3))
        if on >= cap:
            return False, f"Лимит активных модулей: {cap}."
    if econ["os_modules"].get(module_id) == bool(enabled):
        return True, "Уже установлено."
    econ["os_modules"][module_id] = bool(enabled)
    notify(econ, "module", MODULES[module_id]["title"] + (" включён" if enabled else " выключен"))
    econ["os_stats"]["module_toggles"] = int(econ["os_stats"].get("module_toggles", 0)) + 1
    log_action(econ, f"module:{module_id}:{'on' if enabled else 'off'}")
    return True, "OK"


# ------------------------------------------------------------------
# Secure PRO purchase
# ------------------------------------------------------------------

class PurchaseError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


async def purchase_pro(user_id: int, econ: dict) -> dict:
    """Atomically buy PRO.

    Returns dict with keys: balance_before, balance_after, plan.
    Raises PurchaseError on any rejection.
    Uses per-user asyncio.Lock + re-checks inside the critical section.
    Money is moved only via kumar_tx.debit (writes economy ledger).
    """
    from kumar_tx import debit, TxError

    lock = await _user_lock(user_id)
    async with lock:
        ensure_os_fields(econ, user_id)
        if is_system_owner(user_id):
            enforce_owner_plan(econ, user_id)
            raise PurchaseError("already_owned", "OWNER уже имеет ULTRA. Оплата не требуется.")
        plan = get_plan(econ, user_id)

        # Already owns PRO or ULTRA — never charge again
        if plan_rank(plan) >= plan_rank(PLAN_PRO):
            raise PurchaseError("already_owned", "PRO или выше уже активен.")

        bal = int(econ.get("balance") or 0)
        if bal < 0:
            # sanitize; still reject
            econ["balance"] = 0
            bal = 0
        if bal < PRO_PRICE:
            raise PurchaseError(
                "insufficient",
                f"Недостаточно напасов. Нужно {PRO_PRICE:,}, есть {bal:,}.",
            )

        balance_before = bal
        try:
            debit(
                econ,
                PRO_PRICE,
                reason="KUMAR OS · покупка PRO",
                now=_now(),
            )
        except TxError as e:
            raise PurchaseError("tx_failed", str(e)) from e

        # Re-check plan was not changed by another coroutine mid-flight
        if plan_rank(get_plan(econ)) >= plan_rank(PLAN_PRO):
            # Extremely unlikely under lock; refund defensively
            from kumar_tx import credit
            credit(econ, PRO_PRICE, reason="KUMAR OS · откат двойной покупки PRO", now=_now())
            raise PurchaseError("already_owned", "PRO уже был активирован.")

        set_plan(econ, PLAN_PRO, by_admin=False)
        _purchase_log(econ, {
            "event": "purchase_pro",
            "price": PRO_PRICE,
            "balance_before": balance_before,
            "balance_after": int(econ.get("balance") or 0),
            "ts": _now(),
        })
        log_action(econ, "bought_pro", extra={"price": PRO_PRICE})

        return {
            "balance_before": balance_before,
            "balance_after": int(econ.get("balance") or 0),
            "plan": PLAN_PRO,
            "price": PRO_PRICE,
        }


# ------------------------------------------------------------------
# Admin plan management
# ------------------------------------------------------------------

async def admin_set_plan(
    target_econ: dict,
    plan: str,
    *,
    admin_id: int,
    target_id: int,
) -> tuple[str, str]:
    """Set plan without charging. Returns (old_plan, new_plan)."""
    ok, msg = can_modify_target_plan(admin_id, target_id, plan)
    if not ok:
        raise ValueError(msg)
    lock = await _user_lock(target_id)
    async with lock:
        ensure_os_fields(target_econ, target_id)
        old = get_plan(target_econ, target_id)
        if is_system_owner(target_id):
            set_plan(target_econ, PLAN_ULTRA, by_admin=True, admin_id=admin_id)
            return old, PLAN_ULTRA
        set_plan(target_econ, plan, by_admin=True, admin_id=admin_id)
        return old, get_plan(target_econ, target_id)


def get_purchase_log(econ: dict, limit: int = 20) -> list[dict]:
    ensure_os_fields(econ)
    log = econ.get("os_purchase_log") or []
    return list(log)[-limit:]


def _purchase_log(econ: dict, entry: dict) -> None:
    ensure_os_fields(econ)
    log = econ["os_purchase_log"]
    log.append(entry)
    if len(log) > 50:
        del log[:-50]


# ------------------------------------------------------------------
# History / settings / autos / stats (unchanged API)
# ------------------------------------------------------------------

def log_action(econ: dict, action: str, *, extra: dict | None = None) -> None:
    ensure_os_fields(econ)
    entry: dict[str, Any] = {"ts": _now(), "action": str(action)[:120]}
    if extra and isinstance(extra, dict):
        safe = {k: v for k, v in extra.items() if isinstance(v, (str, int, float, bool, type(None)))}
        if safe:
            entry["extra"] = safe
    history = econ["os_history"]
    history.append(entry)
    if len(history) > MAX_HISTORY:
        del history[:-MAX_HISTORY]


def record_open(econ: dict) -> None:
    ensure_os_fields(econ)
    stats = econ["os_stats"]
    stats["opens"] = int(stats.get("opens", 0)) + 1
    stats["last_open_ts"] = _now()
    log_action(econ, "os_opened")


def get_history(econ: dict, limit: int = 15) -> list[dict]:
    ensure_os_fields(econ)
    return list(econ.get("os_history") or [])[-limit:]


def get_settings(econ: dict) -> dict:
    ensure_os_fields(econ)
    return dict(econ.get("os_settings") or {})


def update_setting(econ: dict, key: str, value: Any) -> tuple[bool, str]:
    ensure_os_fields(econ)
    allowed = {
        "notify_os": (bool,),
        "compact_mode": (bool,),
        "ai_style": (str,),
        "primary_model": (str,),
        "backup_model": (str,),
        "auto_failover": (bool,),
        "memory_enabled": (bool,),
    }
    if key not in allowed:
        return False, "Неизвестная настройка."
    if not isinstance(value, allowed[key]):
        return False, "Неверный тип."
    if key == "ai_style" and value not in ("default", "short", "detailed"):
        return False, "Стили: default, short, detailed."
    # PRO gates for advanced AI settings
    if key in ("primary_model", "backup_model", "auto_failover") and not has_os_access(econ, "advanced_ai"):
        return False, "Нужен PRO."
    econ["os_settings"][key] = value
    log_action(econ, f"setting:{key}={value}")
    return True, "OK"


def list_available_modules(econ: dict) -> list[tuple[str, dict, bool, bool]]:
    ensure_os_fields(econ)
    plan = get_plan(econ)
    modules = econ.get("os_modules") or {}
    result = []
    for mid, meta in MODULES.items():
        allowed = can_use_module(plan, mid)
        enabled = bool(modules.get(mid, False)) if allowed else False
        result.append((mid, meta, allowed, enabled))
    return result


def list_features(econ: dict) -> list[tuple[str, dict, bool]]:
    plan = get_plan(econ)
    return [(fid, meta, has_feature(plan, fid)) for fid, meta in FEATURES.items()]


def add_automation(
    econ: dict,
    name: str,
    *,
    trigger_type: str,
    trigger_value: str = "",
    condition_type: str = "always",
    condition_value: str = "",
    action_type: str = "notify",
    action_value: str = "",
    account_uid: int | None = None,
    edit_id: str | None = None,
) -> tuple[bool, str]:
    """Create structured automation scenario."""
    ensure_os_fields(econ)
    if not has_os_access(econ, "automation_builder"):
        return False, "Нужен PRO."
    if not check_module(econ, "autopilot"):
        return False, "Включите модуль AutoPilot."

    limits = profile_limits(econ)
    cap = int(limits.get("max_automations", 2))
    autos = econ["os_automations"]
    original = next((a for a in autos if a.get("id")==edit_id), None) if edit_id else None
    if edit_id and not original:
        return False, "Сценарий удалён."
    if not original and len(autos) >= cap:
        return False, f"Лимит сценариев: {cap}."

    if trigger_type in ("keyword","chat") and not str(trigger_value or "").strip():
        return False, "Укажи ключевое слово или чат."
    if condition_type in ("text_match","keyword","chat") and not str(condition_value or "").strip():
        return False, "Укажи значение условия."
    if trigger_type not in TRIGGERS:
        return False, "Неизвестный триггер."
    if condition_type not in CONDITIONS:
        return False, "Неизвестное условие."
    if action_type not in ACTIONS:
        return False, "Неизвестное действие."
    if condition_type == "ai_check" and not limits.get("automation_ai_condition"):
        return False, "ИИ-условие доступно с PRO."
    if account_uid and not limits.get("account_binding"):
        return False, "Привязка аккаунта доступна с PRO."

    name = str(name or "").strip()[:40] or "Сценарий"
    auto = {
        "id": uuid4().hex[:12],
        "name": name,
        "trigger": {"type": trigger_type, "value": str(trigger_value or "")[:120]},
        "condition": {"type": condition_type, "value": str(condition_value or "")[:120]},
        "action": {"type": action_type, "value": str(action_value or "")[:120]},
        "account_uid": int(account_uid) if account_uid else None,
        "enabled": True,
        "created_ts": _now(),
        "runs": 0,
        "last_run_ts": 0.0,
        "run_log": [],
    }
    if original:
        original.update({k:auto[k] for k in ("name","trigger","condition","action")})
        log_action(econ, f"automation_edit:{name}")
    else:
        autos.append(auto)
        log_action(econ, f"automation_add:{name}")
    return True, "OK"


def update_automation(econ: dict, auto_id: str, **fields) -> tuple[bool, str]:
    ensure_os_fields(econ)
    for a in econ.get("os_automations") or []:
        if a.get("id") != auto_id:
            continue
        if "name" in fields and fields["name"]:
            a["name"] = str(fields["name"])[:40]
        if "enabled" in fields:
            a["enabled"] = bool(fields["enabled"])
        if "trigger_type" in fields and fields["trigger_type"] in TRIGGERS:
            a.setdefault("trigger", {})["type"] = fields["trigger_type"]
        if "trigger_value" in fields:
            a.setdefault("trigger", {})["value"] = str(fields["trigger_value"])[:120]
        if "condition_type" in fields and fields["condition_type"] in CONDITIONS:
            a.setdefault("condition", {})["type"] = fields["condition_type"]
        if "condition_value" in fields:
            a.setdefault("condition", {})["value"] = str(fields["condition_value"])[:120]
        if "action_type" in fields and fields["action_type"] in ACTIONS:
            a.setdefault("action", {})["type"] = fields["action_type"]
        if "action_value" in fields:
            a.setdefault("action", {})["value"] = str(fields["action_value"])[:120]
        log_action(econ, f"automation_edit:{auto_id}")
        return True, "OK"
    return False, "Не найдено."


def record_automation_run(econ: dict, auto_id: str, note: str = "") -> None:
    ensure_os_fields(econ)
    for a in econ.get("os_automations") or []:
        if a.get("id") != auto_id:
            continue
        a["runs"] = int(a.get("runs") or 0) + 1
        a["last_run_ts"] = _now()
        log = a.setdefault("run_log", [])
        log.append({"ts": _now(), "note": str(note)[:80]})
        if len(log) > 20:
            del log[:-20]
        econ["os_stats"]["automations_run"] = int(econ["os_stats"].get("automations_run", 0)) + 1
        return


def toggle_automation(econ: dict, auto_id: str, enabled: bool) -> tuple[bool, str]:
    ensure_os_fields(econ)
    for a in econ.get("os_automations") or []:
        if a.get("id") == auto_id:
            a["enabled"] = bool(enabled)
            log_action(econ, f"automation_toggle:{auto_id}")
            return True, "OK"
    return False, "Не найдено."


def delete_automation(econ: dict, auto_id: str) -> tuple[bool, str]:
    ensure_os_fields(econ)
    autos = econ.get("os_automations") or []
    for i, a in enumerate(autos):
        if a.get("id") == auto_id:
            autos.pop(i)
            log_action(econ, f"automation_del:{auto_id}")
            return True, "OK"
    return False, "Не найдено."


def get_stats_summary(econ: dict) -> dict:
    ensure_os_fields(econ)
    stats = dict(econ.get("os_stats") or {})
    stats["plan"] = get_plan(econ)
    stats["plan_label"] = get_plan_label(econ)
    stats["plan_since"] = float(econ.get("os_plan_ts") or 0)
    stats["modules_on"] = sum(1 for v in (econ.get("os_modules") or {}).values() if v)
    stats["history_len"] = len(econ.get("os_history") or [])
    stats["automations"] = len(econ.get("os_automations") or [])
    return stats
